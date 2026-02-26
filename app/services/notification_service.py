import logging
from app.bots.client import bot as client_bot
from app.bots.master import bot as master_bot
from app.api.websocket import manager
import json

logger = logging.getLogger(__name__)

async def handle_outbox_event(msg):
    """Обрабатывает событие из outbox."""
    if msg.event_type == "notify_master":
        await notify_master(msg.payload["master_id"], msg.payload["order_id"])
    elif msg.event_type == "notify_client":
        await notify_client(msg.payload["client_id"], msg.payload["text"])
    elif msg.event_type == "payment_confirmed":
        await notify_client(msg.payload["client_id"], f"✅ Оплата по заказу #{msg.payload['order_id']} подтверждена.")
        # также можно уведомить мастера
    # добавьте другие типы

async def notify_master(master_id: int, order_id: int):
    try:
        await master_bot.send_message(
            master_id,
            f"🔔 Событие по заказу #{order_id}."
        )
    except Exception as e:
        logger.error(f"Failed to notify master {master_id}: {e}")
        raise

async def notify_client(client_id: int, text: str):
    try:
        await client_bot.send_message(client_id, text)
    except Exception as e:
        logger.error(f"Failed to notify client {client_id}: {e}")
        raise

# Можно добавить функции для уведомлений о платежах и т.д.