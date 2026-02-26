from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from app.models.payment import Payment
from app.models.order import Order

class PaymentService:
    @staticmethod
    async def create_payment(session: AsyncSession, order_id: int, proof_path: str) -> Payment:
        # Блокируем заказ, чтобы проверить статус и отсутствие платежа
        result = await session.execute(
            select(Order)
            .where(Order.id == order_id)
            .with_for_update()
        )
        order = result.scalar_one()

        if order.payment:
            raise ValueError("Payment already exists for this order")

        payment = Payment(
            order_id=order_id,
            proof_path=proof_path,
            status=PaymentStatus.PENDING
        )
        session.add(payment)
        await session.flush()
        return payment