import uuid
import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery, FSInputFile
from aiogram.fsm.context import FSMContext
from sqlalchemy import select, func, update, case
from sqlalchemy.orm import selectinload

from app.core.db import get_session
from app.core.config import settings
from app.core.logging import trace_id_var
from app.models.user import User, UserRole
from app.models.order import Order, OrderStatus, OrderMessage, OrderEvent
from app.models.payment import Payment, PaymentStatus
from app.models.callback import ProcessedCallback
from app.models.outbox import OutboxMessage
from app.services.user_service import UserService
from app.services.order_service import OrderService
from app.services.payment_service import PaymentService
from app.services.stats_service import StatsService
from app.services.settings_service import SettingsService
from app.utils.file_utils import get_order_folder
from app.bots.common import safe_edit_message, safe_edit_message_by_id
from app.bots.master.keyboards import build_order_keyboard, build_chat_keyboard, build_confirm_complete_keyboard
from app.bots.master import bot as master_bot
from app.bots.client import bot as client_bot
from app.api.websocket import manager
from app.bots.master.states import MasterStates, AdminStates  # <-- добавлен импорт
from aiogram.types import (
    Message, CallbackQuery, FSInputFile, ErrorEvent,
    InlineKeyboardMarkup, InlineKeyboardButton
)

router = Router()
logger = logging.getLogger(__name__)

# ------------------- Вспомогательные функции -------------------

async def is_master_or_admin(telegram_id: int) -> bool:
    async with get_session() as session:
        user = await session.scalar(select(User).where(User.telegram_id == telegram_id))
        return user and user.role in (UserRole.MASTER, UserRole.ADMIN)

async def get_order_card_text(order: Order) -> str:
    items_count = len(order.items) if order.items else 0
    price_info = f"{order.price} ₽" if order.price else "не назначена"

    status_emoji = {
        OrderStatus.NEW: "🆕",
        OrderStatus.PRICE_NEGOTIATION: "💬",
        OrderStatus.WAITING_PRICE_CONFIRMATION: "⏳",
        OrderStatus.WAITING_PAYMENT: "💳",
        OrderStatus.PAYMENT_SENT: "🔥",
        OrderStatus.IN_PROGRESS: "🔧",
        OrderStatus.COMPLETED: "✅",
        OrderStatus.CANCELLED: "❌"
    }.get(order.status, "📦")

    text = (
        f"{status_emoji} <b>Заказ #{order.id}</b>\n"
        f"━━━━━━━━━━━━━━━━━━\n\n"
        f"📅 <b>Создан:</b> {order.created_at.strftime('%d.%m.%Y %H:%M')}\n"
        f"📱 <b>Устройств:</b> {items_count}\n"
        f"💰 <b>Цена:</b> {price_info}\n"
        f"📊 <b>Статус:</b> {order.status.value}\n"
    )

    if order.price_confirmed:
        text += "✅ <b>Цена подтверждена клиентом</b>\n"

    if order.assigned_master_id and order.master:
        text += f"\n👨‍🔧 <b>Мастер:</b> {order.master.telegram_id}\n"

    if order.last_client_message_at and (
        not order.last_master_message_at or
        order.last_client_message_at > order.last_master_message_at
    ):
        text += "\n🔔 <b>Клиент ждёт ответа</b>\n"

    text += "\n━━━━━━━━━━━━━━━━━━"
    return text

async def get_chat_history_text(order: Order, limit: int = 7) -> str:
    if not order.messages:
        return "💬 <b>История сообщений пуста.</b>"

    messages = sorted(order.messages, key=lambda m: m.created_at, reverse=True)[:limit]

    lines = []
    for msg in reversed(messages):
        if msg.sender_id is None:
            sender = "🌐 <b>Сайт</b>"
        else:
            sender = "👤 <b>Клиент</b>" if msg.sender_id == order.client_id else "👨‍🔧 <b>Мастер</b>"
        time_str = msg.created_at.strftime("%H:%M")
        lines.append(f"{sender} <code>{time_str}</code>\n{msg.text}\n")

    return "💬 <b>Чат по заказу</b>\n━━━━━━━━━━━━━━━━━━\n\n" + "\n".join(lines)

async def refresh_order_card(bot, chat_id: int, message_id: int, order_id: int, section: str, page: int):
    async with get_session() as session:
        order = await OrderService.get_order_with_items(session, order_id)
        if not order:
            return
        text = await get_order_card_text(order)
        kb = build_order_keyboard(order, section, page)
    await safe_edit_message_by_id(bot, chat_id, message_id, text, kb)

# ------------------- Команда /start -------------------

async def show_crm_main(target: Message | CallbackQuery):
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🆕 Новые заказы", callback_data="crm:new:0")],
        [InlineKeyboardButton(text="🔄 В работе", callback_data="crm:active:0")],
        [InlineKeyboardButton(text="📊 Статистика", callback_data="crm:stats")],
        [InlineKeyboardButton(text="⚙️ Админка", callback_data="crm:admin")]
    ])
    text = "🛠 <b>CRM Панель мастера</b>\n\nВыберите раздел:"
    if isinstance(target, CallbackQuery):
        await safe_edit_message(target.message, text, kb)
    else:
        await target.answer(text, reply_markup=kb)

@router.message(Command("start"))
async def master_start(message: Message):
    if not await is_master_or_admin(message.from_user.id):
        await message.answer("У вас нет доступа к этому боту.")
        return
    await show_crm_main(message)

# ------------------- Главное меню -------------------

@router.callback_query(F.data == "crm:main")
async def crm_main(callback: CallbackQuery):
    await show_crm_main(callback)

# ------------------- Админка -------------------

@router.callback_query(F.data.startswith("crm:admin"))
async def crm_admin(callback: CallbackQuery):
    async with get_session() as session:
        user = await session.scalar(select(User).where(User.telegram_id == callback.from_user.id))
        if not user or user.role != UserRole.ADMIN:
            await callback.answer("У вас нет прав администратора", show_alert=True)
            return

    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="💳 Установить карту", callback_data="crm:setcard")],
        [InlineKeyboardButton(text="👤 Установить имя", callback_data="crm:setname")],
        [InlineKeyboardButton(text="📊 Статистика", callback_data="crm:stats")],
        [InlineKeyboardButton(text="🔙 Назад", callback_data="crm:main")]
    ])
    await safe_edit_message(callback.message, "⚙️ <b>Админ панель</b>\n\nВыберите действие:", kb)
    await callback.answer()

@router.callback_query(F.data == "crm:setcard")
async def crm_setcard_start(callback: CallbackQuery, state: FSMContext):
    async with get_session() as session:
        user = await session.scalar(select(User).where(User.telegram_id == callback.from_user.id))
        if not user or user.role != UserRole.ADMIN:
            await callback.answer("Нет доступа", show_alert=True)
            return
    await state.set_state(AdminStates.WAITING_CARD)
    await safe_edit_message(callback.message, "Введите номер карты для оплаты:")
    await callback.answer()

@router.message(AdminStates.WAITING_CARD)
async def crm_setcard_receive(message: Message, state: FSMContext):
    trace_id = uuid.uuid4().hex[:8]
    trace_id_var.set(trace_id)
    card = message.text.strip()
    if not card:
        await message.answer("Номер карты не может быть пустым.")
        return

    async with get_session() as session:
        await SettingsService.set_setting(session, "payment_card", card)
        await session.commit()

    await message.answer(f"✅ Карта установлена: {card}")
    await state.clear()
    await show_crm_main(message)

@router.callback_query(F.data == "crm:setname")
async def crm_setname_start(callback: CallbackQuery, state: FSMContext):
    async with get_session() as session:
        user = await session.scalar(select(User).where(User.telegram_id == callback.from_user.id))
        if not user or user.role != UserRole.ADMIN:
            await callback.answer("Нет доступа", show_alert=True)
            return
    await state.set_state(AdminStates.WAITING_NAME)
    await safe_edit_message(callback.message, "Введите имя получателя для карты:")
    await callback.answer()

@router.message(AdminStates.WAITING_NAME)
async def crm_setname_receive(message: Message, state: FSMContext):
    trace_id = uuid.uuid4().hex[:8]
    trace_id_var.set(trace_id)
    name = message.text.strip()
    if not name:
        await message.answer("Имя не может быть пустым.")
        return

    async with get_session() as session:
        await SettingsService.set_setting(session, "payment_name", name)
        await session.commit()

    await message.answer(f"✅ Имя получателя установлено: {name}")
    await state.clear()
    await show_crm_main(message)

# ------------------- Списки заказов -------------------

@router.callback_query(F.data.startswith("crm:new:"))
async def crm_new_orders(callback: CallbackQuery):
    trace_id = uuid.uuid4().hex[:8]
    trace_id_var.set(trace_id)
    page = int(callback.data.split(":")[2])
    per_page = 5

    async with get_session() as session:
        orders = await OrderService.get_new_orders(session, page, per_page)
        next_orders = await OrderService.get_new_orders(session, page+1, per_page)

    buttons = []
    for order in orders:
        buttons.append([
            InlineKeyboardButton(
                text=f"🆕 #{order.id} • {len(order.items)} шт • {order.price or 'без цены'} ₽",
                callback_data=f"crm:view:{order.id}:new:{page}"
            )
        ])

    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="⬅", callback_data=f"crm:new:{page-1}"))
    nav.append(InlineKeyboardButton(text="🔄 Обновить", callback_data=f"crm:new:{page}"))
    if next_orders:
        nav.append(InlineKeyboardButton(text="➡", callback_data=f"crm:new:{page+1}"))

    if nav:
        buttons.append(nav)

    buttons.append([InlineKeyboardButton(text="🏠 Главное меню", callback_data="crm:main")])

    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    await safe_edit_message(callback.message, f"🆕 <b>Новые заказы</b> (страница {page})", kb)
    await callback.answer()

@router.callback_query(F.data.startswith("crm:active:"))
async def crm_active_orders(callback: CallbackQuery):
    trace_id = uuid.uuid4().hex[:8]
    trace_id_var.set(trace_id)
    page = int(callback.data.split(":")[2])
    per_page = 5

    async with get_session() as session:
        master = await session.scalar(select(User).where(User.telegram_id == callback.from_user.id))
        if not master:
            await callback.answer("Ошибка: мастер не найден", show_alert=True)
            return
        orders = await OrderService.get_active_orders(session, master.id, page, per_page)
        next_orders = await OrderService.get_active_orders(session, master.id, page+1, per_page)

    buttons = []
    for order in orders:
        emoji = {
            OrderStatus.PRICE_NEGOTIATION: "💬",
            OrderStatus.WAITING_PRICE_CONFIRMATION: "⏳",
            OrderStatus.WAITING_PAYMENT: "💳",
            OrderStatus.PAYMENT_SENT: "🔥",
            OrderStatus.IN_PROGRESS: "🔧"
        }.get(order.status, "🔄")
        buttons.append([
            InlineKeyboardButton(
                text=f"{emoji} #{order.id} • {order.price or '—'} ₽",
                callback_data=f"crm:view:{order.id}:active:{page}"
            )
        ])

    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="⬅", callback_data=f"crm:active:{page-1}"))
    nav.append(InlineKeyboardButton(text="🔄 Обновить", callback_data=f"crm:active:{page}"))
    if next_orders:
        nav.append(InlineKeyboardButton(text="➡", callback_data=f"crm:active:{page+1}"))

    if nav:
        buttons.append(nav)

    buttons.append([InlineKeyboardButton(text="🏠 Главное меню", callback_data="crm:main")])

    kb = InlineKeyboardMarkup(inline_keyboard=buttons)
    await safe_edit_message(callback.message, f"🔄 <b>Активные заказы</b> (страница {page})", kb)
    await callback.answer()

@router.callback_query(F.data.startswith("crm:stats"))
async def crm_stats(callback: CallbackQuery):
    trace_id = uuid.uuid4().hex[:8]
    trace_id_var.set(trace_id)
    async with get_session() as session:
        data = await StatsService.get_stats(session)
    text = (
        "📊 <b>Статистика сервиса</b>\n"
        "━━━━━━━━━━━━━━━━━━\n\n"
        f"📦 Всего заказов: <b>{data['total']}</b>\n"
        f"🔥 Активных: <b>{data['active']}</b>\n"
        f"✅ Завершено: <b>{data['completed']}</b>\n"
        f"❌ Отменено: <b>{data['cancelled']}</b>\n\n"
        "👨‍🔧 <b>Мастера:</b>\n"
    )
    for m in data["masters"]:
        text += f"  • {m['telegram_id']}: активных {m['active']}, завершено {m['completed']}, игноров {m['ignored']}\n"
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🏠 Назад", callback_data="crm:main")]])
    await safe_edit_message(callback.message, text, kb)
    await callback.answer()

# ------------------- Просмотр заказа -------------------

@router.callback_query(F.data.startswith("crm:view:"))
async def crm_view_order(callback: CallbackQuery, state: FSMContext):
    trace_id = uuid.uuid4().hex[:8]
    trace_id_var.set(trace_id)
    parts = callback.data.split(":")
    order_id = int(parts[2])
    section = parts[3]
    page = int(parts[4])

    async with get_session() as session:
        order = await OrderService.get_order_with_items(session, order_id)
        if not order:
            await callback.answer("Заказ не найден", show_alert=True)
            return
        if order.status != OrderStatus.NEW:
            master = await session.scalar(select(User).where(User.telegram_id == callback.from_user.id))
            if not master or order.assigned_master_id != master.id:
                await callback.answer("Это не ваш заказ", show_alert=True)
                return

        text = await get_order_card_text(order)
        kb = build_order_keyboard(order, section, page)
        await state.update_data(crm_message_id=callback.message.message_id)
        await safe_edit_message(callback.message, text, kb)
    await callback.answer()

@router.callback_query(F.data.startswith("crm:photo:"))
async def crm_show_photo(callback: CallbackQuery):
    trace_id = uuid.uuid4().hex[:8]
    trace_id_var.set(trace_id)
    parts = callback.data.split(":")
    order_id = int(parts[2])
    section = parts[3]
    page = int(parts[4])

    async with get_session() as session:
        master = await session.scalar(select(User).where(User.telegram_id == callback.from_user.id))
        if not master or master.role not in (UserRole.MASTER, UserRole.ADMIN):
            await callback.answer("Нет доступа", show_alert=True)
            return

        order = await OrderService.get_order_with_items(session, order_id)
        if not order or not order.items:
            await callback.answer("Фото не найдены", show_alert=True)
            return

        if order.status != OrderStatus.NEW and order.assigned_master_id != master.id:
            await callback.answer("Это не ваш заказ", show_alert=True)
            return

        item = order.items[0]
        photo_path = Path(item.photo_path)
        if not photo_path.exists():
            await callback.answer("Файл фото отсутствует", show_alert=True)
            return

        photo = FSInputFile(photo_path)
        await callback.message.answer_photo(
            photo,
            caption=f"📸 Фото экрана блокировки для заказа #{order.id}\nМодель: {item.model_name}"
        )
    await callback.answer()

# ------------------- Чат -------------------

@router.callback_query(F.data.startswith("crm:chat:"))
async def crm_show_chat(callback: CallbackQuery, state: FSMContext):
    trace_id = uuid.uuid4().hex[:8]
    trace_id_var.set(trace_id)
    parts = callback.data.split(":")
    order_id = int(parts[2])
    section = parts[3]
    page = int(parts[4])

    async with get_session() as session:
        master = await session.scalar(select(User).where(User.telegram_id == callback.from_user.id))
        if not master or master.role not in (UserRole.MASTER, UserRole.ADMIN):
            await callback.answer("Нет доступа", show_alert=True)
            return

        order = await OrderService.get_order_with_items(session, order_id)
        if not order:
            await callback.answer("Заказ не найден", show_alert=True)
            return
        if order.status != OrderStatus.NEW and order.assigned_master_id != master.id:
            await callback.answer("Это не ваш заказ", show_alert=True)
            return

        history = await get_chat_history_text(order)
        kb = build_chat_keyboard(order, section, page)
        await state.update_data(crm_message_id=callback.message.message_id)
        await safe_edit_message(callback.message, history, kb)
    await callback.answer()

@router.callback_query(F.data.startswith("crm:refresh_chat:"))
async def crm_refresh_chat(callback: CallbackQuery, state: FSMContext):
    await crm_show_chat(callback, state)

@router.callback_query(F.data.startswith("crm:quick:"))
async def crm_quick_reply(callback: CallbackQuery, state: FSMContext):
    trace_id = uuid.uuid4().hex[:8]
    trace_id_var.set(trace_id)
    parts = callback.data.split(":")
    if len(parts) != 6:
        await callback.answer("Неверный формат данных", show_alert=True)
        return
    quick_type = parts[2]
    order_id = int(parts[3])
    section = parts[4]
    page = int(parts[5])

    quick_responses = {
        "ok": "✅ Принято, спасибо!",
        "price": "💰 Стоимость работы составит ...",
        "wait": "⏳ Ожидайте, скоро уточню детали.",
        "question": "❓ Уточните, пожалуйста, вопрос."
    }
    text = quick_responses.get(quick_type, "✅ Готово!")

    async with get_session() as session:
        # Блокируем заказ для проверки принадлежности
        result = await session.execute(
            select(Order).where(Order.id == order_id).with_for_update()
        )
        order = result.scalar_one_or_none()
        if not order:
            await callback.answer("Заказ не найден", show_alert=True)
            return

        master = await session.scalar(select(User).where(User.telegram_id == callback.from_user.id))
        if not master or order.assigned_master_id != master.id:
            await callback.answer("Это не ваш заказ", show_alert=True)
            return

        # Сохраняем сообщение и ставим outbox на уведомление клиента
        async with session.begin():
            msg = OrderMessage(
                order_id=order.id,
                sender_id=master.id,
                text=text
            )
            session.add(msg)
            order.last_master_message_at = datetime.now(timezone.utc)

            outbox = OutboxMessage(
                event_type="notify_client",
                payload={
                    "client_id": order.client.telegram_id,
                    "text": f"👨‍🔧 Мастер:\n{text}"
                }
            )
            session.add(outbox)

    await callback.answer("✅ Ответ поставлен в очередь")
    await crm_show_chat(callback, state)

@router.callback_query(F.data.startswith("crm:message:"))
async def crm_start_message(callback: CallbackQuery, state: FSMContext):
    parts = callback.data.split(":")
    order_id = int(parts[2])
    section = parts[3]
    page = int(parts[4])
    await state.update_data(msg_order_id=order_id, msg_section=section, msg_page=page)
    await state.set_state(MasterStates.WAITING_MESSAGE)
    await safe_edit_message(callback.message, "Введите сообщение для клиента (или отправьте /cancel для отмены):")
    await callback.answer()

@router.message(MasterStates.WAITING_MESSAGE)
async def receive_custom_message(message: Message, state: FSMContext):
    trace_id = uuid.uuid4().hex[:8]
    trace_id_var.set(trace_id)
    data = await state.get_data()
    order_id = data.get("msg_order_id")
    section = data.get("msg_section")
    page = data.get("msg_page")
    text = message.text.strip()
    if not text:
        await message.answer("Сообщение не может быть пустым.")
        return

    async with get_session() as session:
        # Блокируем заказ
        result = await session.execute(
            select(Order).where(Order.id == order_id).with_for_update()
        )
        order = result.scalar_one_or_none()
        if not order:
            await message.answer("Заказ не найден.")
            await state.clear()
            return

        master = await session.scalar(select(User).where(User.telegram_id == message.from_user.id))
        if not master or order.assigned_master_id != master.id:
            await message.answer("Это не ваш заказ.")
            await state.clear()
            return

        # Сохраняем сообщение и ставим outbox
        async with session.begin():
            msg = OrderMessage(
                order_id=order.id,
                sender_id=master.id,
                text=text
            )
            session.add(msg)
            order.last_master_message_at = datetime.now(timezone.utc)

            outbox = OutboxMessage(
                event_type="notify_client",
                payload={
                    "client_id": order.client.telegram_id,
                    "text": f"👨‍🔧 Мастер:\n{text}"
                }
            )
            session.add(outbox)

    await message.answer("✅ Сообщение поставлено в очередь на отправку.")
    await state.clear()
    await refresh_order_card(master_bot, message.chat.id, data.get("crm_message_id"), order_id, section, page)

# ------------------- Действия с заказами -------------------

@router.callback_query(F.data.startswith("crm:take:"))
async def crm_take_order(callback: CallbackQuery):
    trace_id = uuid.uuid4().hex[:8]
    trace_id_var.set(trace_id)
    parts = callback.data.split(":")
    order_id = int(parts[2])
    section = parts[3]
    page = int(parts[4])

    async with get_session() as session:
        master = await session.scalar(select(User).where(User.telegram_id == callback.from_user.id))
        if not master or master.role not in (UserRole.MASTER, UserRole.ADMIN):
            await callback.answer("Нет доступа", show_alert=True)
            return

        # Проверка лимита активных заказов
        active_count = await session.scalar(
            select(func.count(Order.id))
            .where(
                Order.assigned_master_id == master.id,
                Order.status.in_([
                    OrderStatus.PRICE_NEGOTIATION,
                    OrderStatus.WAITING_PRICE_CONFIRMATION,
                    OrderStatus.WAITING_PAYMENT,
                    OrderStatus.PAYMENT_SENT,
                    OrderStatus.IN_PROGRESS
                ])
            )
        )
        if active_count >= settings.MAX_ACTIVE_ORDERS_PER_MASTER:
            await callback.answer("У вас максимальное количество активных заказов", show_alert=True)
            return

        # Атомарное назначение мастера с блокировкой
        try:
            order = await OrderService.assign_master(session, order_id, master.id)
        except ValueError:
            await callback.answer("Заказ уже взят другим мастером", show_alert=True)
            return

        # Меняем статус на PRICE_NEGOTIATION
        async with session.begin():
            await OrderStateManager.transition(session, order_id, OrderStatus.PRICE_NEGOTIATION, actor=master)

    await callback.answer("Заказ принят", show_alert=True)
    await refresh_order_card(callback.bot, callback.message.chat.id, callback.message.message_id, order_id, section, page)

@router.callback_query(F.data.startswith("crm:setprice:"))
async def crm_setprice_start(callback: CallbackQuery, state: FSMContext):
    parts = callback.data.split(":")
    order_id = int(parts[2])
    section = parts[3]
    page = int(parts[4])
    await state.update_data(price_order_id=order_id, price_section=section, price_page=page)
    await state.set_state(MasterStates.WAITING_PRICE)
    await safe_edit_message(callback.message, "Введите цену в рублях (только число):")
    await callback.answer()

@router.message(MasterStates.WAITING_PRICE)
async def receive_price(message: Message, state: FSMContext):
    trace_id = uuid.uuid4().hex[:8]
    trace_id_var.set(trace_id)
    try:
        price = int(message.text.strip())
    except ValueError:
        await message.answer("Введите корректное число.")
        return

    data = await state.get_data()
    order_id = data.get("price_order_id")
    section = data.get("price_section")
    page = data.get("price_page")

    async with get_session() as session:
        # Блокируем заказ
        result = await session.execute(
            select(Order).where(Order.id == order_id).with_for_update()
        )
        order = result.scalar_one_or_none()
        if not order or order.status != OrderStatus.PRICE_NEGOTIATION:
            await message.answer("Заказ не в статусе согласования цены.")
            await state.clear()
            return

        master = await session.scalar(select(User).where(User.telegram_id == message.from_user.id))
        if not master or order.assigned_master_id != master.id:
            await message.answer("Это не ваш заказ.")
            await state.clear()
            return

        # В одной транзакции: установка цены, переход статуса и outbox
        async with session.begin():
            order.price = price
            await OrderStateManager.transition(session, order_id, OrderStatus.WAITING_PRICE_CONFIRMATION, actor=master)
            outbox = OutboxMessage(
                event_type="notify_client",
                payload={
                    "client_id": order.client.telegram_id,
                    "text": f"💰 Мастер предложил цену: {price}₽ по заказу #{order_id}"
                }
            )
            session.add(outbox)

    await message.answer("✅ Цена предложена.")
    await state.clear()
    await refresh_order_card(master_bot, message.chat.id, data.get("crm_message_id"), order_id, section, page)

@router.callback_query(F.data.startswith("crm:confirm_pay:"))
async def crm_confirm_payment(callback: CallbackQuery):
    trace_id = uuid.uuid4().hex[:8]
    trace_id_var.set(trace_id)
    callback_id = callback.id

    async with get_session() as session:
        # Идемпотентность
        if await session.get(ProcessedCallback, callback_id):
            await callback.answer("Это действие уже выполнено", show_alert=True)
            return
        session.add(ProcessedCallback(id=callback_id))

        parts = callback.data.split(":")
        if len(parts) >= 5:
            order_id = int(parts[2])
            section = parts[3]
            page = int(parts[4])
        else:
            order_id = int(parts[2])
            section = "active"
            page = 0

        # Блокируем платеж и заказ
        payment = await session.scalar(
            select(Payment).where(Payment.order_id == order_id).with_for_update()
        )
        if not payment:
            await callback.answer("Платёж не найден", show_alert=True)
            return

        if payment.status != PaymentStatus.PENDING:
            await callback.answer("Платёж уже обработан", show_alert=True)
            return

        payment.status = PaymentStatus.CONFIRMED
        order = payment.order
        master = await session.scalar(select(User).where(User.telegram_id == callback.from_user.id))

        async with session.begin():
            await OrderStateManager.transition(session, order_id, OrderStatus.IN_PROGRESS, actor=master)
            outbox = OutboxMessage(
                event_type="notify_client",
                payload={
                    "client_id": order.client.telegram_id,
                    "text": f"✅ Оплата по заказу #{order_id} подтверждена. Мастер приступает к работе."
                }
            )
            session.add(outbox)

    await callback.answer("Платёж подтверждён", show_alert=True)
    await refresh_order_card(callback.bot, callback.message.chat.id, callback.message.message_id, order_id, section, page)

@router.callback_query(F.data.startswith("crm:decline_pay:"))
async def crm_decline_payment(callback: CallbackQuery):
    trace_id = uuid.uuid4().hex[:8]
    trace_id_var.set(trace_id)
    callback_id = callback.id

    async with get_session() as session:
        if await session.get(ProcessedCallback, callback_id):
            await callback.answer("Это действие уже выполнено", show_alert=True)
            return
        session.add(ProcessedCallback(id=callback_id))

        parts = callback.data.split(":")
        if len(parts) >= 5:
            order_id = int(parts[2])
            section = parts[3]
            page = int(parts[4])
        else:
            order_id = int(parts[2])
            section = "active"
            page = 0

        payment = await session.scalar(
            select(Payment).where(Payment.order_id == order_id).with_for_update()
        )
        if not payment:
            await callback.answer("Платёж не найден", show_alert=True)
            return

        if payment.status != PaymentStatus.PENDING:
            await callback.answer("Платёж уже обработан", show_alert=True)
            return

        payment.status = PaymentStatus.REJECTED
        order = payment.order
        master = await session.scalar(select(User).where(User.telegram_id == callback.from_user.id))

        async with session.begin():
            await OrderStateManager.transition(session, order_id, OrderStatus.WAITING_PAYMENT, actor=master)
            outbox = OutboxMessage(
                event_type="notify_client",
                payload={
                    "client_id": order.client.telegram_id,
                    "text": f"❌ Оплата по заказу #{order_id} отклонена. Пожалуйста, свяжитесь с мастером."
                }
            )
            session.add(outbox)

    await callback.answer("Платёж отклонён", show_alert=True)
    await refresh_order_card(callback.bot, callback.message.chat.id, callback.message.message_id, order_id, section, page)

@router.callback_query(F.data.startswith("crm:complete_ask:"))
async def crm_complete_ask(callback: CallbackQuery):
    parts = callback.data.split(":")
    order_id = int(parts[2])
    section = parts[3]
    page = int(parts[4])
    kb = build_confirm_complete_keyboard(order_id, section, page)
    await safe_edit_message(callback.message, "Вы уверены, что хотите завершить заказ?", kb)
    await callback.answer()

@router.callback_query(F.data.startswith("crm:complete:"))
async def crm_complete_order(callback: CallbackQuery):
    trace_id = uuid.uuid4().hex[:8]
    trace_id_var.set(trace_id)
    parts = callback.data.split(":")
    order_id = int(parts[2])
    section = parts[3]
    page = int(parts[4])

    async with get_session() as session:
        # Блокируем заказ
        result = await session.execute(
            select(Order).where(Order.id == order_id).with_for_update()
        )
        order = result.scalar_one_or_none()
        if not order or order.status != OrderStatus.IN_PROGRESS:
            await callback.answer("Заказ не в работе", show_alert=True)
            return

        master = await session.scalar(select(User).where(User.telegram_id == callback.from_user.id))
        if not master or order.assigned_master_id != master.id:
            await callback.answer("Это не ваш заказ", show_alert=True)
            return

        async with session.begin():
            await OrderStateManager.transition(session, order_id, OrderStatus.COMPLETED, actor=master)
            master.completed_orders_count += 1
            outbox = OutboxMessage(
                event_type="notify_client",
                payload={
                    "client_id": order.client.telegram_id,
                    "text": f"✅ Заказ #{order_id} выполнен. Спасибо за обращение!"
                }
            )
            session.add(outbox)

    await callback.answer("Заказ завершён", show_alert=True)
    await refresh_order_card(callback.bot, callback.message.chat.id, callback.message.message_id, order_id, section, page)

# ------------------- Обработчик noop -------------------

@router.callback_query(F.data == "crm:noop")
async def crm_noop(callback: CallbackQuery):
    await callback.answer()

# ------------------- Обработка ошибок -------------------

@router.errors()
async def master_error_handler(event: ErrorEvent):
    logger.exception(f"Unhandled error in master bot: {event.exception}", exc_info=event.exception)
    return True