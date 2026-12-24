import re

from aiogram import F, Router
from aiogram.types import (
    CallbackQuery,
    Message,
)
from aiogram.filters import Command, StateFilter
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.context import FSMContext
from aiogram.enums import ParseMode

from presentation.handlers.keyboards.help import get_help_btn
from presentation.handlers.enums.resources import Resources
from presentation.places_view import PlacesView
from infrastructure.db.PgDb import AsyncDatabase
from infrastructure.db.EasticSearch import ElasticPlacesIndexer
from presentation.handlers.enums.places import Places as PlacesText  # Enum с текстами кнопок
from infrastructure.core.logger_config import setup_logger
from infrastructure.core.error_handler import catch_handler_errors
from presentation.events import track_handler, log_event

logger = setup_logger()
PAGE_SIZE = 4

router = Router()


# FSM для состояния просмотра промышленных и заброшенных мест
class PlacesState(StatesGroup):
    industrial_and_abandoned_places = State()
    awaiting_social_input = State()


# Хэндлер команды / кнопки "Покинутые места"
@router.message(F.text == PlacesText.ABANDONED_PLACES.value)
@router.message(Command("industrial_and_abandoned_places"))
@catch_handler_errors()
@track_handler
async def cmd_industrial_and_abandoned_places(
    message: Message, state: FSMContext, db: AsyncDatabase
):
    logger.info(f"[Handler] {message.from_user.id} ({message.from_user.username}):"
                f" {message.text}")
    await state.clear()
    start_slice = 0
    await state.update_data(callback_data=f"num_back_{start_slice}")

    # Получаем срез всех мест
    await PlacesView.get_all_places_slice(
        message=message,
        page_offset=start_slice,
        message_answer=PlacesText.MESSAGE_ANSVER.value,
        db=db,
        state=state,
        line_count=PAGE_SIZE
    )

    # Устанавливаем FSM-состояние
    await state.set_state(PlacesState.industrial_and_abandoned_places)

    await message.answer(
        text=PlacesText.MESSAGE_VIEW_PLACES.value,
        reply_markup=await get_help_btn(message=message, db=db),
        parse_mode=ParseMode.HTML
    )

# Обработка геолокации
@router.message(F.location)
@catch_handler_errors()
@track_handler
async def location(
    message: Message, state: FSMContext, db: AsyncDatabase, elastic: ElasticPlacesIndexer
):
    if await state.get_state() != PlacesState.industrial_and_abandoned_places.state:
        await state.clear()
    await state.set_state(PlacesState.industrial_and_abandoned_places)
    await state.update_data(location={"latitude": message.location.latitude, "longitude": message.location.longitude})
    info = await state.get_data()
    search_info = info.get("search")
    # При установке геолокации начинаем с первой страницы.
    start_slice = 0
    await state.update_data(callback_data="num_back_0")

    if search_info:
        await PlacesView.search_places_slice(
            message=message,
            search=search_info,
            page_offset=start_slice,
            message_answer=PlacesText.MESSAGE_ANSVER.value,
            db=db,
            elastic=elastic,
            state=state,
            line_count=PAGE_SIZE
        )
    else:
        await PlacesView.get_all_places_slice(
            message=message,
            page_offset=start_slice,
            message_answer=PlacesText.MESSAGE_ANSVER.value,
            db=db,
            state=state,
            line_count=PAGE_SIZE
        )

    await message.answer(
        text=PlacesText.MESSAGE_LOCATION.value,
        reply_markup=await get_help_btn(message=message, db=db),
        parse_mode=ParseMode.HTML
    )

# Отмена просмотра мест и выход в главное меню
@router.message(StateFilter(PlacesState.industrial_and_abandoned_places), F.text == PlacesText.CANCEL_PLACES_VIEW.value)
@catch_handler_errors()
@track_handler
async def cancel_view_places(message: Message, state: FSMContext, db: AsyncDatabase):
    logger.info(f"[Handler] {message.from_user.id} ({message.from_user.username}):"
                f" {message.text}")
    await message.answer(
        parse_mode=ParseMode.HTML,
        text=PlacesText.MESSAGE_CANCEL.value,
        reply_markup=await get_help_btn(message=message, db=db)
    )
    await state.clear()

# Отмена поиска
@router.message(StateFilter(PlacesState.industrial_and_abandoned_places), F.text == PlacesText.DROP_SEARCH_MODE.value)
@catch_handler_errors()
@track_handler
async def cancel_search(message: Message, state: FSMContext, db: AsyncDatabase):
    logger.info(f"[Handler] {message.from_user.id} ({message.from_user.username}):"
                f" {message.text}")
    start_slice = 0
    data = await state.get_data()
    data.pop("search", None)
    data.pop("places_ids", None)
    await state.set_data(data)

    await PlacesView.get_all_places_slice(
        message=message,
        page_offset=start_slice,
        message_answer=PlacesText.MESSAGE_ANSVER.value,
        db=db,
        state=state,
        line_count=PAGE_SIZE
    )

    await message.answer(
        parse_mode=ParseMode.HTML,
        text=PlacesText.MESSAGE_CANCEL_SEARCH.value,
        reply_markup=await get_help_btn(message=message, db=db)
    )

# Отмена геолокации
@router.message(StateFilter(PlacesState.industrial_and_abandoned_places), F.text == PlacesText.DROP_LOCATION.value)
@catch_handler_errors()
@track_handler
async def cancel_location(
    message: Message, state: FSMContext, db: AsyncDatabase, elastic: ElasticPlacesIndexer
):
    logger.info(f"[Handler] {message.from_user.id} ({message.from_user.username}):"
                f" {message.text}")
    data = await state.get_data()
    data.pop("location", None)
    await state.set_data(data)

    info = await state.get_data()
    search_info = info.get("search")
    callback_data = info.get("callback_data")
    start_slice = int(callback_data.split("_")[2])

    if search_info:
        await PlacesView.search_places_slice(
            message=message,
            search=search_info,
            page_offset=start_slice,
            message_answer=PlacesText.MESSAGE_ANSVER.value,
            db=db,
            elastic=elastic,
            state=state,
            line_count=PAGE_SIZE
        )
    else:
        await PlacesView.get_all_places_slice(
            message=message,
            page_offset=start_slice,
            message_answer=PlacesText.MESSAGE_ANSVER.value,
            db=db,
            state=state,
            line_count=PAGE_SIZE
        )

    await message.answer(
        parse_mode=ParseMode.HTML,
        text=PlacesText.MESSAGE_CANCEL_LOCATION.value,
        reply_markup=await get_help_btn(message=message, db=db)
    )

# Пагинация
@router.callback_query(F.data.startswith("num_"), StateFilter(PlacesState.industrial_and_abandoned_places))
@catch_handler_errors()
@track_handler
async def view_places_pagination(callback: CallbackQuery, state: FSMContext, db: AsyncDatabase,
                                 elastic: ElasticPlacesIndexer):
    info = await state.get_data()
    search_info = info.get("search")
    action = callback.data.split("_")[1]
    start_slice = int(callback.data.split("_")[2])

    if action == "incr":
        start_slice += PAGE_SIZE
    elif action == "decr":
        start_slice -= PAGE_SIZE
    start_slice = max(0, start_slice)

    await state.update_data(callback_data=f"num_{action}_{start_slice}")

    if search_info:
        await PlacesView.search_places_slice(
            message=callback.message,
            search=search_info,
            page_offset=start_slice,
            message_answer=PlacesText.MESSAGE_ANSVER.value,
            db=db,
            elastic=elastic,
            state=state,
            line_count=PAGE_SIZE
        )
    else:
        await PlacesView.get_all_places_slice(
            message=callback.message,
            page_offset=start_slice,
            message_answer=PlacesText.MESSAGE_ANSVER.value,
            db=db,
            state=state,
            line_count=PAGE_SIZE
        )

    await callback.answer()

# Поиск по тексту
@router.message(StateFilter(PlacesState.industrial_and_abandoned_places),
                F.text,
                (F.text != PlacesText.CANCEL_PLACES_VIEW.value) &
                (F.text != PlacesText.DROP_SEARCH_MODE.value) &
                (~F.text.in_({Resources.COMMAND.value, Resources.COMMAND_ADD.value,
                             Resources.COMMAND_DELETE.value})) &
                (~F.text.startswith("/")))
@catch_handler_errors()
@track_handler
async def search_places(message: Message, state: FSMContext, db: AsyncDatabase,
                                                 elastic: ElasticPlacesIndexer):
    logger.info(f"[Handler] {message.from_user.id} ({message.from_user.username}):"
                f" {message.text}")
    data = await state.get_data()
    data.pop("search", None)
    data.pop("places_ids", None)
    await state.set_data(data)
    await state.update_data(search=message.text, callback_data="num_back_0")

    await message.answer(
        parse_mode=ParseMode.HTML,
        text=f"🔎 {message.text}",
        reply_markup=await get_help_btn(message=message, db=db)
    )

    await PlacesView.search_places_slice(
        message=message,
        search=message.text,
        page_offset=0,
        message_answer=PlacesText.MESSAGE_ANSVER.value,
        db=db,
        elastic=elastic,
        state=state,
        line_count=PAGE_SIZE
    )

# Direct commands also work from the main menu and during social input.
@router.message(F.text.startswith("/place_"))
@catch_handler_errors()
@track_handler
async def description_places(message: Message, state: FSMContext, db: AsyncDatabase):
    command = (message.text or "").split()[0].split("@", 1)[0].removeprefix("/")
    await open_place(message, state, db, command)


async def open_place(message: Message, state: FSMContext, db: AsyncDatabase, payload: str):
    match = re.fullmatch(r"place_([1-9][0-9]{0,9})", payload)
    if not match or int(match[1]) > 2147483647:
        log_event("place_open", message.from_user.id, "invalid_id")
        await state.clear()
        await message.answer(
            "Некорректная ссылка на место. Выберите место из списка.",
            reply_markup=await get_help_btn(message=message, db=db),
        )
        return
    place_id = int(match[1])
    if await state.get_state() != PlacesState.industrial_and_abandoned_places.state:
        await state.clear()
        await state.set_state(PlacesState.industrial_and_abandoned_places)
        await state.update_data(callback_data="num_back_0")
        await message.answer(
            "Карточка места. Можно вернуться к списку или найти места рядом.",
            reply_markup=await get_help_btn(message=message, db=db),
        )
    info = await state.get_data()
    raw_offset = info.get("callback_data") or "num_back_0"
    match = re.fullmatch(r"num_(?:back|incr|decr)_([0-9]+)", raw_offset)
    back_to_list = f"num_back_{int(match[1]) if match else 0}"
    await state.update_data(callback_data=back_to_list)
    await PlacesView.view_place_description(
        message=message, place_id=place_id, callback_data=back_to_list,
        db=db, search=info.get("search"), user_id=message.from_user.id,
    )
