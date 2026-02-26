from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import update
from fastapi import HTTPException
from app.models import Order, OrderState
from app.repositories.order import OrderRepository
from app.services.audit import AuditService

class OrderService:
    def __init__(self, repo: OrderRepository, audit: AuditService):
        self.repo = repo
        self.audit = audit

    async def assign_master(self, order_id: int, master_id: int, db: AsyncSession, current_user_id: int):
        async with db.begin():  # Явная транзакция
            # SELECT FOR UPDATE — блокирует строку от параллельных изменений
            order = await db.execute(
                select(Order)
                .where(Order.id == order_id)
                .with_for_update()
            )
            order = order.scalar_one_or_none()

            if not order:
                raise HTTPException(404, "Заказ не найден")
            if order.state != OrderState.WAITING_PAYMENT:
                raise HTTPException(400, "Заказ не в состоянии ожидания оплаты")

            if order.master_id:
                raise HTTPException(409, "Заказ уже взят другим мастером")

            order.master_id = master_id
            order.state = OrderState.IN_PROGRESS
            order.updated_at = func.now()

            await self.audit.log(
                order_id=order.id,
                action="assign_master",
                user_id=current_user_id,
                details={"master_id": master_id},
                db=db
            )

        # После коммита отправляем обновление по WebSocket
        await self.ws_manager.broadcast(order.id, {"status": "assigned", "master_id": master_id})
        return order

    async def change_status(self, order_id: int, new_state: OrderState, db: AsyncSession, current_user_id: int):
        async with db.begin():
            order = await db.execute(
                select(Order)
                .where(Order.id == order_id)
                .with_for_update()
            )
            order = order.scalar_one_or_none()

            if not order:
                raise HTTPException(404, "Заказ не найден")

            # Проверка допустимого перехода (используй OrderStateManager)
            if not OrderStateManager.is_transition_allowed(order.state, new_state):
                raise HTTPException(400, f"Недопустимый переход из {order.state} в {new_state}")

            old_state = order.state
            order.state = new_state
            order.updated_at = func.now()

            await self.audit.log(
                order_id=order.id,
                action="change_status",
                user_id=current_user_id,
                details={"old_state": old_state, "new_state": new_state},
                db=db
            )

        await self.ws_manager.broadcast(order.id, {"status": new_state.value})
        return order
