from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from app.models.order import Order, OrderStatus

def build_order_keyboard(order: Order, section: str, page: int) -> InlineKeyboardMarkup:
    buttons = []
    if order.status == OrderStatus.NEW:
        buttons.append([InlineKeyboardButton(text="🛠 Взять", callback_data=f"crm:take:{order.id}:{section}:{page}")])
    elif order.status == OrderStatus.PRICE_NEGOTIATION:
        buttons.append([InlineKeyboardButton(text="💰 Назначить цену", callback_data=f"crm:setprice:{order.id}:{section}:{page}")])
    elif order.status == OrderStatus.WAITING_PRICE_CONFIRMATION:
        buttons.append([InlineKeyboardButton(text="🔄 Ожидание подтверждения", callback_data="crm:noop")])
    elif order.status == OrderStatus.WAITING_PAYMENT:
        buttons.append([InlineKeyboardButton(text="💳 Ожидание оплаты", callback_data="crm:noop")])
    elif order.status == OrderStatus.PAYMENT_SENT:
        buttons.append([
            InlineKeyboardButton(text="✅ Подтвердить оплату", callback_data=f"crm:confirm_pay:{order.id}:{section}:{page}"),
            InlineKeyboardButton(text="❌ Отклонить", callback_data=f"crm:decline_pay:{order.id}:{section}:{page}")
        ])
    elif order.status == OrderStatus.IN_PROGRESS:
        buttons.append([
            InlineKeyboardButton(text="✅ Завершить", callback_data=f"crm:complete_ask:{order.id}:{section}:{page}")
        ])

    if order.items:
        buttons.append([InlineKeyboardButton(text="📸 Показать фото", callback_data=f"crm:photo:{order.id}:{section}:{page}")])
    if order.status != OrderStatus.NEW:
        buttons.append([
            InlineKeyboardButton(text="💬 Чат", callback_data=f"crm:chat:{order.id}:{section}:{page}"),
            InlineKeyboardButton(text="✏️ Написать", callback_data=f"crm:message:{order.id}:{section}:{page}")
        ])

    buttons.append([InlineKeyboardButton(text="⬅ Назад", callback_data=f"crm:{section}:{page}")])
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def build_chat_keyboard(order: Order, section: str, page: int) -> InlineKeyboardMarkup:
    buttons = [
        [
            InlineKeyboardButton(text="✅ Принято", callback_data=f"crm:quick:ok:{order.id}:{section}:{page}"),
            InlineKeyboardButton(text="💰 Цена?", callback_data=f"crm:quick:price:{order.id}:{section}:{page}")
        ],
        [
            InlineKeyboardButton(text="⏳ Ожидайте", callback_data=f"crm:quick:wait:{order.id}:{section}:{page}"),
            InlineKeyboardButton(text="❓ Вопрос", callback_data=f"crm:quick:question:{order.id}:{section}:{page}")
        ],
        [
            InlineKeyboardButton(text="✏️ Написать своё", callback_data=f"crm:message:{order.id}:{section}:{page}"),
            InlineKeyboardButton(text="🔄 Обновить", callback_data=f"crm:refresh_chat:{order.id}:{section}:{page}")
        ],
        [
            InlineKeyboardButton(text="🔙 Назад к заказу", callback_data=f"crm:view:{order.id}:{section}:{page}")
        ]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)

def build_confirm_complete_keyboard(order_id: int, section: str, page: int) -> InlineKeyboardMarkup:
    buttons = [
        [
            InlineKeyboardButton(text="✅ Да, завершить", callback_data=f"crm:complete:{order_id}:{section}:{page}"),
            InlineKeyboardButton(text="❌ Нет", callback_data=f"crm:view:{order_id}:{section}:{page}")
        ]
    ]
    return InlineKeyboardMarkup(inline_keyboard=buttons)