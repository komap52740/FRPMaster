import json
from datetime import datetime, timezone
from typing import List, Optional

from fastapi import HTTPException, status
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import IntegrityError

from app.models.order import Order, OrderStatus
from app.models.user import User, UserRole
from app.models.audit_log import AuditLog
from app.repositories.order_repository import OrderRepository
from app.domain.order_state_machine import can_transition


class AuditService:
    """Сервис для записи аудита."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def log(
        self,
        user_id: int,
        entity_type: str,
        entity_id: int,
        action: str,
        old_data: dict = None,
        new_data: dict = None
    ) -> None:
        record = AuditLog(
            user_id=user_id,
            entity_type=entity_type,
            entity_id=entity_id,
            action=action,
            old_value=json.dumps(old_data, ensure_ascii=False) if old_data else None,
            new_value=json.dumps(new_data, ensure_ascii=False) if new_data else None,
            created_at=datetime.now(timezone.utc)
        )
        self.db.add(record)


class OrderService:
    """Сервис для работы с заказами (бизнес-логика)."""

    # Максимальное количество активных заказов у мастера (можно вынести в настройки)
    MAX_ACTIVE_ORDERS_PER_MASTER = 5

    def __init__(self, repo: OrderRepository, audit: AuditService):
        self.repo = repo
        self.audit = audit

    @staticmethod
    async def get_active_order(session: AsyncSession, user_id: int) -> Optional[Order]:
        """
        Получить активный заказ пользователя.
        Активными считаются заказы в статусах:
        - NEW
        - PRICE_NEGOTIATION
        - WAITING_PRICE_CONFIRMATION
        - WAITING_PAYMENT
        - PAYMENT_SENT
        - IN_PROGRESS
        """
        from sqlalchemy import select
        from app.models.order import Order, OrderStatus

        result = await session.execute(
            select(Order).where(
                Order.client_id == user_id,
                Order.status.in_([
                    OrderStatus.NEW,
                    OrderStatus.PRICE_NEGOTIATION,
                    OrderStatus.WAITING_PRICE_CONFIRMATION,
                    OrderStatus.WAITING_PAYMENT,
                    OrderStatus.PAYMENT_SENT,
                    OrderStatus.IN_PROGRESS
                ])
            )
        )
        return result.scalar_one_or_none()

    async def create_order(self, client_id: int, actor: User) -> Order:
        """
        Создать новый заказ (статус NEW).
        Только для клиента или администратора.
        """
        if actor.role not in (UserRole.CLIENT, UserRole.ADMIN):
            raise HTTPException(status_code=403, detail="Forbidden")

        # Проверяем, нет ли у клиента активного заказа (можно оставить на усмотрение бизнеса)
        # Если нужно – добавим проверку через репозиторий

        order = Order(
            client_id=client_id,
            status=OrderStatus.NEW,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc)
        )
        self.repo.db.add(order)
        await self.repo.db.flush()  # получаем id

        await self.audit.log(
            user_id=actor.id,
            entity_type="order",
            entity_id=order.id,
            action="create_order",
            old_data=None,
            new_data={
                "client_id": client_id,
                "status": OrderStatus.NEW.value
            }
        )
        return order

    async def change_status(
        self,
        order_id: int,
        new_status: OrderStatus,
        actor: User
    ) -> Order:
        """Изменить статус заказа с проверкой перехода, прав и аудитом."""
        # Блокируем строку заказа для предотвращения гонок
        result = await self.repo.db.execute(
            select(Order)
            .where(Order.id == order_id)
            .with_for_update()
        )
        order = result.scalar_one_or_none()
        if not order:
            raise HTTPException(status_code=404, detail="Order not found")

        # Проверка прав на изменение
        if actor.role == UserRole.CLIENT:
            if order.client_id != actor.id:
                raise HTTPException(status_code=403, detail="Not your order")
            # Клиент может только: отменить, подтвердить цену, отказаться от цены
            allowed_for_client = {
                OrderStatus.CANCELLED,
                OrderStatus.WAITING_PAYMENT,       # подтверждение цены
                OrderStatus.PRICE_NEGOTIATION      # отказ от цены
            }
            if new_status not in allowed_for_client:
                raise HTTPException(status_code=403, detail="Action not allowed")

        elif actor.role == UserRole.MASTER:
            if order.assigned_master_id != actor.id:
                raise HTTPException(status_code=403, detail="Not your order")
            # Мастер может: предложить цену, подтвердить оплату, завершить заказ, отменить
            allowed_for_master = {
                OrderStatus.WAITING_PRICE_CONFIRMATION,  # предложить цену
                OrderStatus.IN_PROGRESS,                  # подтвердить оплату
                OrderStatus.COMPLETED,                    # завершить
                OrderStatus.CANCELLED
            }
            if new_status not in allowed_for_master:
                raise HTTPException(status_code=403, detail="Action not allowed")

        elif actor.role != UserRole.ADMIN:
            raise HTTPException(status_code=403, detail="Forbidden")

        # Проверка разрешённого перехода
        if not can_transition(order.status, new_status):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid transition from {order.status.value} to {new_status.value}"
            )

        old_data = {"status": order.status.value}
        order.status = new_status
        order.updated_at = datetime.now(timezone.utc)

        await self.repo.save(order)

        await self.audit.log(
            user_id=actor.id,
            entity_type="order",
            entity_id=order.id,
            action="status_change",
            old_data=old_data,
            new_data={"status": new_status.value}
        )

        return order

    async def assign_master(
        self,
        order_id: int,
        master_id: int,
        actor: User
    ) -> Order:
        """Назначить мастера на заказ (только из статуса NEW, с контролем нагрузки)."""
        # Блокируем строку заказа
        result = await self.repo.db.execute(
            select(Order)
            .where(Order.id == order_id)
            .with_for_update()
        )
        order = result.scalar_one_or_none()
        if not order:
            raise HTTPException(status_code=404, detail="Order not found")

        if order.status != OrderStatus.NEW:
            raise HTTPException(status_code=400, detail="Order is not NEW")

        # Проверяем, что мастер существует и активен
        master = await self.repo.db.get(User, master_id)
        if not master or master.role != UserRole.MASTER or not master.is_active:
            raise HTTPException(status_code=400, detail="Invalid master")

        # Проверяем нагрузку мастера
        active_count = await self.repo.count_active_by_master(master_id)
        if active_count >= self.MAX_ACTIVE_ORDERS_PER_MASTER:
            raise HTTPException(status_code=400, detail="Master overloaded")

        old_data = {
            "assigned_master_id": order.assigned_master_id,
            "status": order.status.value
        }

        order.assigned_master_id = master_id
        order.status = OrderStatus.PRICE_NEGOTIATION
        order.updated_at = datetime.now(timezone.utc)

        await self.repo.save(order)

        await self.audit.log(
            user_id=actor.id,
            entity_type="order",
            entity_id=order.id,
            action="assign_master",
            old_data=old_data,
            new_data={
                "assigned_master_id": master_id,
                "status": OrderStatus.PRICE_NEGOTIATION.value
            }
        )

        return order

    async def cancel_order(self, order_id: int, actor: User) -> Order:
        """Отмена заказа (переход в CANCELLED)."""
        return await self.change_status(order_id, OrderStatus.CANCELLED, actor)

    async def list_orders(self, user: User) -> List[Order]:
        """Получить список заказов в зависимости от роли пользователя."""
        if user.role == UserRole.ADMIN:
            return await self.repo.list_all()
        elif user.role == UserRole.MASTER:
            return await self.repo.list_by_master(user.id)
        elif user.role == UserRole.CLIENT:
            return await self.repo.list_by_client(user.id)
        else:
            raise HTTPException(status_code=403, detail="Forbidden")