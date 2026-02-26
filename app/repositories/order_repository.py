from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List, Optional

from app.models.order import Order, OrderStatus


class OrderRepository:
    """Репозиторий для работы с заказами (только SQL)."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_by_id(self, order_id: int) -> Optional[Order]:
        """Получить заказ по ID."""
        result = await self.db.execute(
            select(Order).where(Order.id == order_id)
        )
        return result.scalar_one_or_none()

    async def list_all(self) -> List[Order]:
        """Список всех заказов (для админа)."""
        result = await self.db.execute(select(Order))
        return result.scalars().all()

    async def list_by_master(self, master_id: int) -> List[Order]:
        """Список заказов, назначенных на конкретного мастера."""
        result = await self.db.execute(
            select(Order).where(Order.assigned_master_id == master_id)
        )
        return result.scalars().all()

    async def list_by_client(self, client_id: int) -> List[Order]:
        """Список заказов, принадлежащих клиенту."""
        result = await self.db.execute(
            select(Order).where(Order.client_id == client_id)
        )
        return result.scalars().all()

    async def count_active_by_master(self, master_id: int) -> int:
        """Количество активных заказов у мастера (IN_PROGRESS, WAITING_PAYMENT, PAYMENT_SENT)."""
        result = await self.db.execute(
            select(func.count())
            .select_from(Order)
            .where(
                Order.assigned_master_id == master_id,
                Order.status.in_([
                    OrderStatus.IN_PROGRESS,
                    OrderStatus.WAITING_PAYMENT,
                    OrderStatus.PAYMENT_SENT
                ])
            )
        )
        return result.scalar()

    async def save(self, order: Order) -> None:
        """Сохранить изменения заказа (без коммита)."""
        self.db.add(order)