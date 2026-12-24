from aiogram.types import ReplyKeyboardMarkup
from aiogram.utils.keyboard import ReplyKeyboardBuilder
from infrastructure.db.PgDb import AsyncDatabase
from aiogram.types import Message
from presentation.handlers.enums.places import Places
from presentation.handlers.enums.help import Help

async def get_help_btn(message : Message, db: AsyncDatabase) -> ReplyKeyboardMarkup:
    kb = ReplyKeyboardBuilder()
    kb.button(text=Places.ABANDONED_PLACES.value)
    kb.button(text=Help.COMMAND.value)
    kb.adjust(2)
    return kb.as_markup(resize_keyboard=True)
