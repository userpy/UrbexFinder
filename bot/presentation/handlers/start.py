from aiogram import Router
from aiogram.fsm.context import FSMContext
from aiogram.filters import Command
from aiogram.types import Message
from aiogram.enums import ParseMode
from presentation.handlers.keyboards.help import get_help_btn
from infrastructure.services.template_renderer import TemplateRenderer
from infrastructure.db.PgDb import AsyncDatabase
from infrastructure.core.error_handler import catch_handler_errors
from presentation.events import track_handler
from presentation.handlers.places import open_place

router = Router()
@router.message(Command("start"))
@catch_handler_errors()
@track_handler
async def cmd_start(message: Message, db: AsyncDatabase, state: FSMContext):
    await db.users.add_user(name=message.from_user.full_name, user_id=message.from_user.id)
    await state.clear()
    parts = (message.text or "").split(maxsplit=1)
    if len(parts) == 2 and parts[1].startswith("place_"):
        await open_place(message, state, db, parts[1])
        return
    renderer = TemplateRenderer()
    rendered_html = renderer.render(template_name="start.html",
                                    params={"full_name": message.from_user.full_name})
    await message.answer(
        rendered_html,
        parse_mode=ParseMode.HTML,
        reply_markup= await get_help_btn(message=message, db=db)
    )
