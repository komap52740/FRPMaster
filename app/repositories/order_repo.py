from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update
from sqlalchemy.orm import selectinload
from typing import Optional

from app.models.order import Order

class OrderRepo:
    @staticmethod
    async def get(session: AsyncSession, order_id: int) -> Optional[Order]:
        return await session.get(Order, order_id)

    @staticmethod
    async def get_with_items(session: AsyncSession, order_id: int) -> Optional[Order]:
        result = await session.execute(
            select(Order)
            .options(
                selectinload(Order.items),
                selectinload(Order.master),
                selectinload(Order.client),
                selectinload(Order.messages),
                selectinload(Order.payment)
            )
            .where(Order.id == order_id)
        )
        return result.scalar_one_or_none()

    @staticmethod
    async def assign_master(session: AsyncSession, order_id: int, master_id: int) -> bool:
        result = await session.execute(
            update(Order)
            .where(
                Order.id == order_id,
                Order.status == "NEW",
                Order.assigned_master_id.is_(None)
            )
            .values(assigned_master_id=master_id)
            .returning(Order.id)
        )
        return result.scalar_one_or_none() is not None