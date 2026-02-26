from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.exceptions import TelegramBadRequest
import logging

logger = logging.getLogger(__name__)

async def safe_edit_message(message, text: str, keyboard: InlineKeyboardMarkup = None):
    """Безопасное редактирование сообщения (игнорирует ошибку 'message is not modified')."""
    try:
        await message.edit_text(text, reply_markup=keyboard)
    except TelegramBadRequest as e:
        if "message is not modified" not in str(e):
            raise

async def safe_edit_message_by_id(bot, chat_id: int, message_id: int, text: str, keyboard: InlineKeyboardMarkup = None):
    """Безопасное редактирование сообщения по ID."""
    try:
        await bot.edit_message_text(text, chat_id=chat_id, message_id=message_id, reply_markup=keyboard)
    except TelegramBadRequest as e:
        if "message is not modified" not in str(e):
            raise