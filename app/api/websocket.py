from fastapi import WebSocket, WebSocketDisconnect, Query
from typing import Dict, List
import json
import asyncio
import logging
from datetime import datetime, timezone

from app.core.security import verify_access_token as verify_token
from app.core.db import AsyncSessionLocal
from app.services.order_service import OrderService
from app.services.user_service import UserService
from app.models.user import UserRole

logger = logging.getLogger(__name__)

class ConnectionManager:
    def __init__(self):
        self.active_connections: Dict[int, List[WebSocket]] = {}
        self.global_connections: List[WebSocket] = []

    async def connect(self, websocket: WebSocket, order_id: int):
        await websocket.accept()
        if order_id not in self.active_connections:
            self.active_connections[order_id] = []
        self.active_connections[order_id].append(websocket)

    def disconnect(self, websocket: WebSocket, order_id: int):
        if order_id in self.active_connections:
            try:
                self.active_connections[order_id].remove(websocket)
                if not self.active_connections[order_id]:
                    del self.active_connections[order_id]
            except ValueError:
                pass

    async def broadcast(self, message: str, order_id: int):
        if order_id not in self.active_connections:
            return
        for conn in self.active_connections[order_id][:]:
            try:
                await conn.send_text(message)
            except Exception:
                self.disconnect(conn, order_id)

    async def connect_global(self, websocket: WebSocket):
        await websocket.accept()
        self.global_connections.append(websocket)

    def disconnect_global(self, websocket: WebSocket):
        if websocket in self.global_connections:
            self.global_connections.remove(websocket)

    async def broadcast_global(self, message: str):
        for conn in self.global_connections[:]:
            try:
                await conn.send_text(message)
            except Exception:
                self.disconnect_global(conn)

manager = ConnectionManager()

async def websocket_endpoint(websocket: WebSocket, order_id: int, token: str = Query(...)):
    # Проверка JWT
    payload = await verify_token(token)
    if not payload:
        await websocket.close(code=1008, reason="Invalid token")
        return
    user_id = int(payload.get("sub"))
    if not user_id:
        await websocket.close(code=1008, reason="Invalid token")
        return

    # Проверка прав доступа к заказу
    async with AsyncSessionLocal() as db:
        order = await OrderService.get_order(db, order_id)  # нужен метод get_order
        if not order or (order.assigned_master_id != user_id and not await UserService.is_admin(db, user_id)):
            await websocket.close(code=1008, reason="Forbidden")
            return

    await manager.connect(websocket, order_id)
    try:
        while True:
            data = await websocket.receive_text()
            # Обработка входящего сообщения от мастера
            try:
                payload = json.loads(data)
                text = payload.get("text", "").strip()
            except:
                text = data.strip()
            if not text:
                continue

            # Сохраняем сообщение в БД и отправляем клиенту
            async with AsyncSessionLocal() as db:
                from app.models.order import OrderMessage
                msg = OrderMessage(order_id=order_id, sender_id=user_id, text=text)
                db.add(msg)
                order.last_master_message_at = datetime.now(timezone.utc)
                await db.commit()

            # Рассылка всем в комнате
            await manager.broadcast(json.dumps({
                "type": "message",
                "sender": "master",
                "text": text,
                "timestamp": datetime.now(timezone.utc).isoformat()
            }), order_id)

            # Отправка клиенту в Telegram (асинхронно)
            asyncio.create_task(send_telegram_message(order.client.telegram_id, text))

    except WebSocketDisconnect:
        manager.disconnect(websocket, order_id)
    except Exception as e:
        logger.exception("WebSocket error")
        manager.disconnect(websocket, order_id)

async def send_telegram_message(chat_id: int, text: str):
    from app.bots.client import bot as client_bot
    try:
        await client_bot.send_message(chat_id, f"💬 Мастер (с сайта):\n{text}")
    except Exception as e:
        logger.error(f"Failed to send Telegram message to {chat_id}: {e}")