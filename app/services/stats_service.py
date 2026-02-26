from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, case
from app.models.order import Order, OrderStatus
from app.models.user import User

class StatsService:
    @staticmethod
    async def get_stats(session: AsyncSession) -> dict:
        total = await session.scalar(select(func.count(Order.id)))
        active = await session.scalar(
            select(func.count(Order.id)).where(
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
        completed = await session.scalar(select(func.count(Order.id)).where(Order.status == OrderStatus.COMPLETED))
        cancelled = await session.scalar(select(func.count(Order.id)).where(Order.status == OrderStatus.CANCELLED))

        active_statuses = [
            OrderStatus.PRICE_NEGOTIATION,
            OrderStatus.WAITING_PRICE_CONFIRMATION,
            OrderStatus.WAITING_PAYMENT,
            OrderStatus.PAYMENT_SENT,
            OrderStatus.IN_PROGRESS
        ]
        stmt = select(
            Order.assigned_master_id,
            func.count().label('total_assigned'),
            func.sum(case((Order.status.in_(active_statuses), 1), else_=0)).label('active'),
            func.sum(case((Order.status == OrderStatus.COMPLETED, 1), else_=0)).label('completed')
        ).where(Order.assigned_master_id.isnot(None)).group_by(Order.assigned_master_id)
        rows = await session.execute(stmt)
        master_stats = []
        for row in rows:
            master = await session.get(User, row.assigned_master_id)
            if master:
                master_stats.append({
                    "telegram_id": master.telegram_id,
                    "active": row.active,
                    "completed": row.completed,
                    "ignored": master.ignored_orders_count
                })
        return {
            "total": total,
            "active": active,
            "completed": completed,
            "cancelled": cancelled,
            "masters": master_stats
        }