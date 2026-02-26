from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.db import get_db
from app.models.user import User
from app.models.order import OrderStatus
from app.repositories.order_repository import OrderRepository
from app.services.order_service import OrderService

router = APIRouter(prefix="/orders", tags=["orders"])


@router.post("/{order_id}/status")
async def change_order_status(
    order_id: int,
    new_status: OrderStatus,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Изменить статус заказа (с проверкой прав и бизнес-логикой)."""
    repo = OrderRepository(db)
    service = OrderService(repo)

    order = await service.change_status(order_id, new_status, current_user)

    # Коммитим транзакцию (заказ + аудит)
    await db.commit()
    # Обновляем объект после коммита (опционально)
    await db.refresh(order)

    return order


@router.get("/")
async def list_orders(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    """Получить список всех заказов (для администратора/мастера)."""
    repo = OrderRepository(db)
    service = OrderService(repo)
    orders = await service.list_orders()
    return orders