import asyncio
import logging
from datetime import datetime, timedelta, timezone
from sqlalchemy import select, update, delete
from sqlalchemy.orm import selectinload

from app.core.db import AsyncSessionLocal
from app.models.order import Order, OrderStatus
from app.models.callback import ProcessedCallback
from app.models.user import User
from app.services.user_service import UserService
from app.bots.master import bot as master_bot
from apscheduler.schedulers.asyncio import AsyncIOScheduler

logger = logging.getLogger(__name__)

async def reminder_job():
    logger.debug("Reminder job started")
    async with AsyncSessionLocal() as session:
        stmt = (
            select(Order)
            .options(selectinload(Order.payment), selectinload(Order.master))
            .where(
                Order.status.in_([
                    OrderStatus.PRICE_NEGOTIATION,
                    OrderStatus.WAITING_PRICE_CONFIRMATION,
                    OrderStatus.IN_PROGRESS,
                    OrderStatus.PAYMENT_SENT
                ]),
                Order.assigned_master_id.is_not(None)
            )
        )
        orders = await session.scalars(stmt)

        for order in orders:
            if order.status in (OrderStatus.PRICE_NEGOTIATION, OrderStatus.WAITING_PRICE_CONFIRMATION, OrderStatus.IN_PROGRESS):
                if order.last_client_message_at and (
                    order.last_master_message_at is None or
                    order.last_client_message_at > order.last_master_message_at
                ):
                    delta = datetime.now(timezone.utc) - order.last_client_message_at

                    if delta > timedelta(minutes=5) and order.reminder_count < 5:
                        stmt_upd = (
                            update(Order)
                            .where(Order.id == order.id)
                            .values(reminder_count=Order.reminder_count + 1)
                            .returning(Order.id)
                        )
                        result = await session.execute(stmt_upd)
                        if result.scalar_one_or_none():
                            try:
                                await master_bot.send_message(
                                    order.master.telegram_id,
                                    f"⏰ Напоминание по заказу #{order.id} (клиент ждёт ответа)"
                                )
                            except Exception as e:
                                logger.error(f"Reminder send error: {e}")

                    if delta > timedelta(minutes=20) and not order.escalated:
                        stmt_upd = (
                            update(Order)
                            .where(Order.id == order.id, Order.escalated == False)
                            .values(escalated=True)
                            .returning(Order.id)
                        )
                        if await session.scalar(stmt_upd):
                            admins = await UserService.get_admins(session)
                            for admin in admins:
                                try:
                                    await master_bot.send_message(
                                        admin.telegram_id,
                                        f"⚠️ Заказ #{order.id} игнорируется более 20 минут мастером {order.assigned_master_id}"
                                    )
                                except Exception as e:
                                    logger.error(f"Escalation error: {e}")
                            await session.execute(
                                update(User)
                                .where(User.id == order.assigned_master_id)
                                .values(ignored_orders_count=User.ignored_orders_count + 1)
                            )

            if order.status == OrderStatus.PAYMENT_SENT and order.payment:
                if order.payment.created_at < datetime.now(timezone.utc) - timedelta(hours=24):
                    admins = await UserService.get_admins(session)
                    for admin in admins:
                        try:
                            await master_bot.send_message(
                                admin.telegram_id,
                                f"⚠️ Заказ #{order.id} в статусе PAYMENT_SENT более 24 часов. Проверьте платёж."
                            )
                        except Exception as e:
                            logger.error(f"Admin notification error: {e}")
        await session.commit()
    logger.debug("Reminder job finished")

async def clean_old_callbacks():
    async with AsyncSessionLocal() as session:
        await session.execute(
            delete(ProcessedCallback).where(
                ProcessedCallback.created_at < datetime.now(timezone.utc) - timedelta(days=7)
            )
        )
        await session.commit()
    logger.info("Old callbacks cleaned")

async def run_scheduler():
    scheduler = AsyncIOScheduler()
    scheduler.add_job(reminder_job, "interval", minutes=1)
    scheduler.add_job(clean_old_callbacks, "interval", days=1)
    scheduler.start()
    try:
        await asyncio.Event().wait()
    except (KeyboardInterrupt, SystemExit):
        scheduler.shutdown()

if __name__ == "__main__":
    asyncio.run(run_scheduler())