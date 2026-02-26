import uuid
import logging
import json
from datetime import datetime, timezone

from aiogram import Router, F
from aiogram.filters import Command
from aiogram.types import Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.fsm.context import FSMContext
from sqlalchemy import select, func

from app.core.db import get_session
from app.core.config import settings
from app.core.logging import trace_id_var
from app.models.user import User, UserRole, ClientProfile
from app.models.order import Order, OrderStatus, OrderItem, OrderMessage
from app.models.payment import Payment
from app.models.outbox import OutboxMessage
from app.services.user_service import UserService
from app.services.order_service import OrderService
from app.services.payment_service import PaymentService
from app.services.settings_service import SettingsService
from app.utils.file_utils import download_photo, get_items_folder, get_payment_folder, delete_order_folder
from app.bots.common import safe_edit_message
from app.bots.client.states import ClientStates
from app.bots.client import bot as client_bot
# Импорт master_bot удалён – все уведомления теперь через outbox
from app.api.websocket import manager

router = Router()
logger = logging.getLogger(__name__)

@router.message(Command("start"))
async def client_start(message: Message, state: FSMContext):
    trace_id = uuid.uuid4().hex[:8]
    trace_id_var.set(trace_id)
    logger.info("Client /start", extra={"user": message.from_user.id})

    async with get_session() as session:
        user = await UserService.get_or_create_user(session, message.from_user.id, UserRole.CLIENT)
        profile = await session.get(ClientProfile, user.id)
        if profile and profile.is_blocked:
            await message.answer("Ваш аккаунт заблокирован. Обратитесь в поддержку.")
            return

        active_order = await OrderService.get_active_order(session, user.id)

        if active_order:
            logger.debug(f"[{trace_id}] Active order found: {active_order.id} status {active_order.status}")

            if active_order.status == OrderStatus.NEW:
                await state.set_state(ClientStates.WAITING_ADD_MORE)
                await message.answer(
                    f"У вас уже есть активный заказ #{active_order.id}\n"
                    f"Хотите добавить ещё устройство или продолжить?",
                    reply_markup=InlineKeyboardMarkup(
                        inline_keyboard=[
                            [
                                InlineKeyboardButton(text="Добавить ещё", callback_data="add_more"),
                                InlineKeyboardButton(text="Продолжить", callback_data="continue_order")
                            ]
                        ]
                    )
                )
                await state.update_data(order_id=active_order.id)

            elif active_order.status == OrderStatus.PRICE_NEGOTIATION:
                await state.set_state(ClientStates.PRICE_NEGOTIATION)
                await state.update_data(order_id=active_order.id)
                await message.answer("Чат с мастером открыт. Вы можете общаться и уточнять детали.")

            elif active_order.status == OrderStatus.WAITING_PRICE_CONFIRMATION:
                await state.set_state(ClientStates.WAITING_PRICE_CONFIRMATION)
                await state.update_data(order_id=active_order.id)
                price = active_order.price or "не указана"
                keyboard = InlineKeyboardMarkup(
                    inline_keyboard=[
                        [
                            InlineKeyboardButton(text="✅ Подтвердить", callback_data=f"confirm_price:{active_order.id}"),
                            InlineKeyboardButton(text="❌ Отказаться", callback_data=f"decline_price:{active_order.id}")
                        ]
                    ]
                )
                await message.answer(f"💰 Мастер предложил цену: {price}₽\nПодтверждаете?", reply_markup=keyboard)

            elif active_order.status == OrderStatus.WAITING_PAYMENT:
                card, name = await SettingsService.get_payment_details(session)
                if not card or not name:
                    text = "Реквизиты для оплаты ещё не настроены. Обратитесь в поддержку."
                else:
                    text = f"Переведите оплату на карту:\n{card}\n{name}\n\nПосле оплаты отправьте чек."
                await message.answer(text)
                await state.set_state(ClientStates.WAITING_PAYMENT_PROOF)
                await state.update_data(order_id=active_order.id)

            elif active_order.status == OrderStatus.PAYMENT_SENT:
                await state.set_state(ClientStates.CHAT)
                await state.update_data(order_id=active_order.id)
                await message.answer("Ожидайте подтверждения оплаты. Как только оплата будет подтверждена, вы сможете общаться с мастером.")

            elif active_order.status == OrderStatus.IN_PROGRESS:
                await state.set_state(ClientStates.CHAT)
                await state.update_data(order_id=active_order.id)
                await message.answer("Вы можете общаться с мастером в этом чате.")

            else:
                await state.clear()
                await message.answer("Начните новый заказ с /start")
        else:
            order = await OrderService.create_order(
                session=session,
                client_id=user.id,
                actor=user
            )
            await session.commit()  # Критически важно: сохраняем заказ
            await state.update_data(order_id=order.id)
            await message.answer(
                f"Создан новый заказ #{order.id}\n"
                f"Введите модель устройства:"
            )
            await state.set_state(ClientStates.WAITING_MODEL)


@router.message(Command("cancel"))
async def client_cancel_order(message: Message, state: FSMContext):
    trace_id = uuid.uuid4().hex[:8]
    trace_id_var.set(trace_id)
    logger.info("Client /cancel", extra={"user": message.from_user.id})

    async with get_session() as session:
        user = await session.scalar(select(User).where(User.telegram_id == message.from_user.id))
        if not user:
            await message.answer("Вы не зарегистрированы.")
            return
        active_order = await OrderService.get_active_order(session, user.id)
        if not active_order:
            await message.answer("У вас нет активного заказа.")
            return
        if active_order.status in (OrderStatus.COMPLETED, OrderStatus.CANCELLED):
            await message.answer("Заказ уже завершён или отменён.")
            return

        keyboard = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(text="Да, отменить", callback_data=f"confirm_cancel:{active_order.id}"),
                    InlineKeyboardButton(text="Нет", callback_data="cancel_cancel")
                ]
            ]
        )
        await message.answer("Вы уверены, что хотите отменить заказ?", reply_markup=keyboard)


@router.callback_query(F.data.startswith("confirm_cancel:"))
async def confirm_cancel_order(callback: CallbackQuery, state: FSMContext):
    trace_id = uuid.uuid4().hex[:8]
    trace_id_var.set(trace_id)
    order_id = int(callback.data.split(":")[1])

    async with get_session() as session:
        # Используем атомарный переход с блокировкой
        try:
            user = await session.scalar(select(User).where(User.telegram_id == callback.from_user.id))
            await OrderStateManager.transition(session, order_id, OrderStatus.CANCELLED, actor=user)
            await session.commit()
        except ValueError as e:
            await callback.answer(str(e), show_alert=True)
            return

    await delete_order_folder(order_id)
    await state.clear()
    await safe_edit_message(callback.message, "✅ Заказ отменён.")
    await callback.answer()


@router.callback_query(F.data == "cancel_cancel")
async def cancel_cancel(callback: CallbackQuery):
    await safe_edit_message(callback.message, "Отмена отклонена.")
    await callback.answer()


@router.message(ClientStates.WAITING_MODEL)
async def receive_model(message: Message, state: FSMContext):
    trace_id = uuid.uuid4().hex[:8]
    trace_id_var.set(trace_id)
    await state.update_data(model=message.text)
    await message.answer("Отправьте фото экрана блокировки")
    await state.set_state(ClientStates.WAITING_PHOTO)


@router.message(
    ClientStates.WAITING_PHOTO,
    F.content_type.in_(["photo", "document"])
)
async def receive_photo(message: Message, state: FSMContext):
    trace_id = uuid.uuid4().hex[:8]
    trace_id_var.set(trace_id)
    logger.info(f"[{trace_id}] Client sent media for order", extra={"user": message.from_user.id})

    # Определяем file_id и размер
    file_id = None
    if message.photo:
        file_id = message.photo[-1].file_id
        file_size = message.photo[-1].file_size
    elif message.document and message.document.mime_type and message.document.mime_type.startswith("image/"):
        file_id = message.document.file_id
        file_size = message.document.file_size
    else:
        await message.answer("Пожалуйста, отправьте изображение (фото или файл с расширением .jpg/.png).")
        return

    if file_size > settings.MAX_FILE_SIZE_BYTES:
        await message.answer(
            f"Файл слишком большой. Максимальный размер {settings.MAX_FILE_SIZE_MB} МБ."
        )
        return

    data = await state.get_data()
    model = data.get("model")
    order_id = data.get("order_id")

    logger.warning(f"[{trace_id}] FSM data before photo: {data}")

    async with get_session() as session:
        user = await session.scalar(select(User).where(User.telegram_id == message.from_user.id))
        if not user:
            await message.answer("Ошибка пользователя. Начните заново с /start")
            await state.clear()
            return

        # Поиск заказа
        order = None
        if order_id:
            order = await session.get(Order, order_id)

        if order and order.client_id != user.id:
            logger.error(f"[{trace_id}] Order {order_id} belongs to another client")
            order = None

        if not order:
            logger.warning(f"[{trace_id}] order_id {order_id} invalid, trying active order")
            active_order = await OrderService.get_active_order(session, user.id)
            if active_order:
                order = active_order
                order_id = order.id
                await state.update_data(order_id=order_id)
            else:
                await message.answer("Активный заказ не найден. Начните заново с /start")
                await state.clear()
                return

        if order.status != OrderStatus.NEW:
            await message.answer("Этот заказ уже обрабатывается. Нельзя добавить фото.")
            await state.clear()
            return

        items_count = await session.scalar(
            select(func.count(OrderItem.id)).where(OrderItem.order_id == order_id)
        )
        if items_count >= settings.MAX_ITEMS_PER_ORDER:
            await message.answer(
                f"Нельзя добавить больше {settings.MAX_ITEMS_PER_ORDER} устройств. "
                f"Нажмите «Продолжить»."
            )
            await state.set_state(ClientStates.WAITING_ADD_MORE)
            return

        if not model:
            await message.answer("Модель устройства не указана. Введите модель заново.")
            await state.set_state(ClientStates.WAITING_MODEL)
            return

        # Сохраняем файл
        items_folder = get_items_folder(order_id)
        filename = f"{uuid.uuid4().hex}.jpg"
        file_path = items_folder / filename

        logger.info(f"[{trace_id}] Starting download file for order {order_id}")
        await download_photo(client_bot, file_id, file_path)
        logger.info(f"[{trace_id}] File downloaded successfully")

        relative_path = f"/storage/orders/{order_id}/items/{filename}"
        item = OrderItem(
            order_id=order_id,
            model_name=model,
            photo_path=relative_path
        )
        session.add(item)
        await session.commit()
        logger.info(f"[{trace_id}] Item saved to order {order_id}")

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="Добавить ещё", callback_data="add_more"),
                InlineKeyboardButton(text="Продолжить", callback_data="continue_order")
            ]
        ]
    )
    await message.answer("✅ Устройство добавлено.", reply_markup=keyboard)
    await state.set_state(ClientStates.WAITING_ADD_MORE)


@router.callback_query(F.data == "add_more")
async def add_more(callback: CallbackQuery, state: FSMContext):
    await callback.message.answer("Введите модель следующего устройства:")
    await state.set_state(ClientStates.WAITING_MODEL)
    await callback.answer()


@router.callback_query(F.data == "continue_order")
async def continue_order(callback: CallbackQuery, state: FSMContext):
    trace_id = uuid.uuid4().hex[:8]
    trace_id_var.set(trace_id)
    data = await state.get_data()
    order_id = data.get("order_id")

    async with get_session() as session:
        order = await session.get(Order, order_id)
        if not order:
            await callback.message.answer("Заказ не найден. Начните заново с /start")
            await state.clear()
            return

        if order.status != OrderStatus.NEW:
            await callback.message.answer("Этот заказ уже обрабатывается.")
            return

        masters = await UserService.get_masters_and_admins(session)

        for master in masters:
            outbox = OutboxMessage(
                event_type="new_order_notification",
                payload={
                    "master_telegram_id": master.telegram_id,
                    "order_id": order_id
                }
            )
            session.add(outbox)

        await session.commit()  # фиксируем outbox-сообщения

    await callback.message.answer("✅ Заказ передан мастерам. Ожидайте, когда один из них примет его.")
    await state.set_state(ClientStates.WAITING_FOR_MASTER)
    await callback.answer()


@router.message(ClientStates.WAITING_FOR_MASTER)
async def handle_message_waiting_for_master(message: Message, state: FSMContext):
    trace_id = uuid.uuid4().hex[:8]
    trace_id_var.set(trace_id)
    data = await state.get_data()
    order_id = data.get("order_id")

    async with get_session() as session:
        order = await session.get(Order, order_id)
        if not order:
            await message.answer("Заказ не найден. Начните заново с /start")
            await state.clear()
            return

        if order.status == OrderStatus.PRICE_NEGOTIATION:
            await state.set_state(ClientStates.PRICE_NEGOTIATION)
            await message.answer("Чат с мастером открыт. Вы можете общаться.")
        elif order.status == OrderStatus.WAITING_PRICE_CONFIRMATION:
            await state.set_state(ClientStates.WAITING_PRICE_CONFIRMATION)
            await message.answer("Ожидайте подтверждение цены.")
        elif order.status == OrderStatus.WAITING_PAYMENT:
            await state.set_state(ClientStates.WAITING_PAYMENT_PROOF)
            card, name = await SettingsService.get_payment_details(session)
            if not card or not name:
                text = "Реквизиты для оплаты временно недоступны."
            else:
                text = f"Переведите оплату на карту:\n{card}\n{name}\n\nПосле оплаты отправьте чек."
            await message.answer(text)
        elif order.status == OrderStatus.PAYMENT_SENT:
            await state.set_state(ClientStates.CHAT)
            await message.answer("Ожидайте подтверждения оплаты.")
        elif order.status == OrderStatus.IN_PROGRESS:
            await state.set_state(ClientStates.CHAT)
            await message.answer("Вы можете общаться с мастером.")
        else:
            await message.answer("Ожидайте, пока мастер примет заказ.")


@router.message(ClientStates.PRICE_NEGOTIATION)
@router.message(ClientStates.CHAT)
async def client_chat_handler(message: Message, state: FSMContext):
    trace_id = uuid.uuid4().hex[:8]
    trace_id_var.set(trace_id)
    data = await state.get_data()
    order_id = data.get("order_id")
    if not order_id:
        await message.answer("Ошибка: заказ не найден.")
        return

    async with get_session() as session:
        order = await session.get(Order, order_id)
        if not order:
            await state.clear()
            await message.answer("Заказ не найден. Начните заново с /start")
            return

        allowed_statuses = [OrderStatus.PRICE_NEGOTIATION, OrderStatus.IN_PROGRESS]
        if order.status not in allowed_statuses:
            await state.clear()
            await message.answer("Статус заказа изменился. Начните заново с /start")
            return

        user = await session.scalar(select(User).where(User.telegram_id == message.from_user.id))
        if not user:
            return

        # Сохраняем сообщение и ставим задачу на уведомление мастера через outbox
        msg = OrderMessage(
            order_id=order.id,
            sender_id=user.id,
            text=message.text
        )
        session.add(msg)
        order.last_client_message_at = datetime.now(timezone.utc)

        if order.assigned_master_id:
            outbox = OutboxMessage(
                event_type="notify_master",
                payload={
                    "master_id": order.assigned_master_id,
                    "order_id": order.id,
                    "text": message.text
                }
            )
            session.add(outbox)

        await session.commit()

        # Трансляция на сайт (можно оставить синхронно)
        await manager.broadcast(json.dumps({
            "type": "message",
            "sender": "client",
            "text": message.text,
            "timestamp": msg.created_at.isoformat()
        }), order.id)


@router.callback_query(F.data.startswith("confirm_price:"))
async def confirm_price(callback: CallbackQuery, state: FSMContext):
    trace_id = uuid.uuid4().hex[:8]
    trace_id_var.set(trace_id)
    order_id = int(callback.data.split(":")[1])

    async with get_session() as session:
        # Сначала проверяем принадлежность и статус
        order = await OrderService.get_order_with_items(session, order_id)
        if not order or order.client.telegram_id != callback.from_user.id:
            await callback.answer("Заказ не найден или не принадлежит вам.")
            return
        if order.status != OrderStatus.WAITING_PRICE_CONFIRMATION:
            await callback.answer("Цена уже была обработана.")
            return

        user = await session.scalar(select(User).where(User.telegram_id == callback.from_user.id))
        master_id = order.assigned_master_id

        # Выполняем переход статуса и добавляем outbox (без вложенной транзакции)
        await OrderStateManager.transition(session, order_id, OrderStatus.WAITING_PAYMENT, actor=user)
        if master_id:
            outbox = OutboxMessage(
                event_type="notify_master",
                payload={
                    "master_id": master_id,
                    "order_id": order_id,
                    "text": f"✅ Клиент подтвердил цену по заказу #{order_id}. Ожидайте оплату."
                }
            )
            session.add(outbox)

        await session.commit()

    # Отдельно получаем платёжные реквизиты (не в транзакции)
    async with get_session() as session:
        card, name = await SettingsService.get_payment_details(session)

    if not card or not name:
        text = "Реквизиты для оплаты ещё не настроены. Обратитесь в поддержку."
    else:
        text = f"💰 Цена подтверждена. Переведите оплату на карту:\n{card}\n{name}\n\nПосле оплаты отправьте чек."

    await safe_edit_message(callback.message, text)
    await state.set_state(ClientStates.WAITING_PAYMENT_PROOF)
    await state.update_data(order_id=order_id)


@router.callback_query(F.data.startswith("decline_price:"))
async def decline_price(callback: CallbackQuery, state: FSMContext):
    trace_id = uuid.uuid4().hex[:8]
    trace_id_var.set(trace_id)
    order_id = int(callback.data.split(":")[1])

    async with get_session() as session:
        order = await OrderService.get_order_with_items(session, order_id)
        if not order or order.client.telegram_id != callback.from_user.id:
            await callback.answer("Заказ не найден или не принадлежит вам.")
            return
        if order.status != OrderStatus.WAITING_PRICE_CONFIRMATION:
            await callback.answer("Цена уже была обработана.")
            return

        user = await session.scalar(select(User).where(User.telegram_id == callback.from_user.id))
        master_id = order.assigned_master_id

        order.price = None
        order.price_confirmed = False
        await OrderStateManager.transition(session, order_id, OrderStatus.PRICE_NEGOTIATION, actor=user)
        if master_id:
            outbox = OutboxMessage(
                event_type="notify_master",
                payload={
                    "master_id": master_id,
                    "order_id": order_id,
                    "text": f"❌ Клиент отклонил цену по заказу #{order_id}. Обсудите детали заново."
                }
            )
            session.add(outbox)

        await session.commit()

    await safe_edit_message(callback.message, "❌ Вы отказались от цены. Мастер может предложить другую.")
    await state.set_state(ClientStates.PRICE_NEGOTIATION)


@router.message(ClientStates.WAITING_PAYMENT_PROOF, F.content_type.in_(["photo", "document"]))
async def receive_payment(message: Message, state: FSMContext):
    trace_id = uuid.uuid4().hex[:8]
    trace_id_var.set(trace_id)
    logger.info("Client payment proof", extra={"user": message.from_user.id})

    if message.photo:
        file_size = message.photo[-1].file_size
        file_id = message.photo[-1].file_id
    elif message.document and message.document.mime_type and message.document.mime_type.startswith("image/"):
        file_size = message.document.file_size
        file_id = message.document.file_id
    else:
        await message.answer("Пожалуйста, отправьте изображение чека (фото или файл с расширением .jpg/.png).")
        return

    if file_size > settings.MAX_FILE_SIZE_BYTES:
        await message.answer(f"Файл слишком большой. Максимальный размер {settings.MAX_FILE_SIZE_MB} МБ.")
        return

    data = await state.get_data()
    order_id = data.get("order_id")

    async with get_session() as session:
        # Блокируем заказ для проверки
        result = await session.execute(
            select(Order).where(Order.id == order_id).with_for_update()
        )
        order = result.scalar_one_or_none()
        if not order:
            await message.answer("Заказ не найден.")
            return
        if order.status != OrderStatus.WAITING_PAYMENT:
            await message.answer("Заказ не в статусе ожидания оплаты.")
            return
        if not order.price_confirmed:
            await message.answer("Цена не была подтверждена. Обратитесь к мастеру.")
            return

        payment_folder = get_payment_folder(order_id)
        filename = f"proof_{uuid.uuid4().hex}.jpg"
        file_path = payment_folder / filename
        await download_photo(client_bot, file_id, file_path)

        relative_path = f"/storage/orders/{order_id}/payment/{filename}"
        payment = await PaymentService.create_payment(session, order_id, relative_path)

        user = await session.scalar(select(User).where(User.telegram_id == message.from_user.id))
        # Переход статуса и outbox (без вложенной транзакции)
        await OrderStateManager.transition(session, order_id, OrderStatus.PAYMENT_SENT, actor=user)
        outbox = OutboxMessage(
            event_type="payment_received",
            payload={"order_id": order.id}
        )
        session.add(outbox)

        await session.commit()

    await message.answer("Чек отправлен. Ожидайте подтверждения.")
    await state.set_state(ClientStates.CHAT)


# Глобальный fallback-хендлер (самый последний)
@router.message()
async def fallback_handler(message: Message, state: FSMContext):
    current_state = await state.get_state()
    if current_state is not None:
        if current_state == ClientStates.WAITING_PHOTO:
            await message.answer("Пожалуйста, отправьте фото или файл с изображением.")
        elif current_state == ClientStates.WAITING_MODEL:
            await message.answer("Пожалуйста, введите модель устройства.")
        elif current_state == ClientStates.WAITING_ADD_MORE:
            await message.answer("Используйте кнопки ниже или введите команду /start для нового заказа.")
        else:
            await message.answer("Неизвестная команда. Если хотите начать заново, используйте /start")
    else:
        await message.answer("Используйте /start для создания заказа.")