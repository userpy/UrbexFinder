from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock
from urllib.parse import parse_qs, urlparse

import pytest
from aiogram import Bot, Dispatcher
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.fsm.storage.base import StorageKey
from aiogram.types import Message, Update, User, Chat, MessageEntity, Location

from presentation.handlers import start, places, places_social
from presentation.handlers.keyboards.help import get_help_btn
from presentation.places_view import PlacesView
from presentation.events import track_handler


def state_context():
    return FSMContext(MemoryStorage(), StorageKey(bot_id=1, chat_id=1001, user_id=1001))


def message_stub(text='/start'):
    return SimpleNamespace(text=text, from_user=SimpleNamespace(id=1001, full_name='Test'), answer=AsyncMock())


@pytest.mark.parametrize('role', [None, 'admin'])
async def test_main_menu_contains_only_places_and_help(role):
    db = SimpleNamespace(users=SimpleNamespace(get_user_role=AsyncMock(return_value=role)))
    kb = await get_help_btn(message_stub(), db)
    assert [[b.text for b in row] for row in kb.keyboard] == [['🏭 Покинутые места', '💡 Помощь']]


@pytest.mark.parametrize('payload', ['place_0', 'place_-1', 'place_abc', 'place_2147483648', 'place_1 extra'])
async def test_invalid_place_link_does_not_query_database(payload):
    message = message_stub()
    db = SimpleNamespace(places=SimpleNamespace(get_place_by_id=AsyncMock()),
                         users=SimpleNamespace(get_user_role=AsyncMock(return_value=None)))
    state = state_context()
    await state.set_state(places.PlacesState.awaiting_social_input)
    await places.open_place(message, state, db, payload)
    assert await state.get_state() is None
    assert 'Некорректная ссылка' in message.answer.call_args.args[0]
    db.places.get_place_by_id.assert_not_awaited()


async def test_card_share_uses_current_bot_username_and_missing_card_has_no_share():
    bot = SimpleNamespace(me=AsyncMock(return_value=SimpleNamespace(username='test_urbex_bot')))
    repo = SimpleNamespace(get_place_by_id=AsyncMock(return_value={'id': 42, 'name': 'Башня & завод'}),
                           get_reviews_count=AsyncMock(return_value=0),
                           get_place_photos_count=AsyncMock(return_value=0))
    _, kb = await PlacesView._get_place_view_payload(SimpleNamespace(places=repo), 42, 'num_back_0', None, None, bot)
    share = next(b for row in kb.inline_keyboard for b in row if b.text == 'Поделиться')
    query = parse_qs(urlparse(share.url).query)
    assert query['url'] == ['https://t.me/test_urbex_bot?start=place_42']
    assert query['text'] == ['Башня & завод']
    repo.get_place_by_id.return_value = None
    text, kb = await PlacesView._get_place_view_payload(SimpleNamespace(places=repo), 42, 'num_back_0', None, None, bot)
    assert 'не найдено' in text
    assert len(kb.inline_keyboard) == 1
    assert kb.inline_keyboard[0][0].callback_data == 'num_back_0'


async def test_router_start_and_place_links_escape_social_input_and_location_works_from_home(monkeypatch):
    # Exercise real routing: /start must run before search/social text catch-all handlers.
    dp = Dispatcher()
    dp.include_routers(start.router, places.router, places_social.router)
    bot = Bot('123456:TEST_TOKEN')
    monkeypatch.setattr(bot.session, 'make_request', AsyncMock(return_value=True))
    db = SimpleNamespace(users=SimpleNamespace(add_user=AsyncMock(), get_user_role=AsyncMock(return_value=None)))
    view = AsyncMock()
    listing = AsyncMock()
    monkeypatch.setattr(PlacesView, 'view_place_description', view)
    monkeypatch.setattr(PlacesView, 'get_all_places_slice', listing)
    state = dp.fsm.get_context(bot=bot, chat_id=1001, user_id=1001)
    async def send(text=None, location=None):
        entities = [MessageEntity(type='bot_command', offset=0, length=len(text.split()[0]))] if text else None
        message = Message(message_id=1, date=datetime.now(timezone.utc),
                          chat=Chat(id=1001, type='private'), from_user=User(id=1001, is_bot=False, first_name='Test'),
                          text=text, entities=entities, location=location)
        await dp.feed_update(bot, Update(update_id=1, message=message), db=db, elastic=SimpleNamespace())
    try:
        for previous in [None, places.PlacesState.industrial_and_abandoned_places, places.PlacesState.awaiting_social_input]:
            await state.set_state(previous)
            await state.set_data({'social_place_id': 9, 'search': 'old'})
            await send('/start place_42')
            assert await state.get_state() == places.PlacesState.industrial_and_abandoned_places.state
            assert await state.get_data() == {'callback_data': 'num_back_0'}
            assert view.call_args.kwargs['place_id'] == 42
        assert db.users.add_user.await_count == 3
        await state.set_state(places.PlacesState.awaiting_social_input)
        await send('/place_43')
        assert view.call_args.kwargs['place_id'] == 43
        await send('/start')
        assert await state.get_state() is None
        sent = bot.session.make_request.call_args.args[1]
        assert 'Найдите заброшенные' in sent.text
        assert [[b.text for b in row] for row in sent.reply_markup.keyboard] == [['🏭 Покинутые места', '💡 Помощь']]
        await send(location=Location(latitude=55.75, longitude=37.62))
        listing.assert_awaited_once()
        assert await state.get_state() == places.PlacesState.industrial_and_abandoned_places.state
        assert (await state.get_data())['location'] == {'latitude': 55.75, 'longitude': 37.62}
    finally:
        await bot.session.close()
        await dp.storage.close()


async def test_event_log_records_errors_without_review_content(monkeypatch):
    events = []
    monkeypatch.setattr('presentation.events.log_event', lambda *args: events.append(args))
    @track_handler
    async def save_review(message, state):
        raise ValueError('failure')
    state = state_context()
    await state.update_data(social_place_id=42)
    with pytest.raises(ValueError):
        await save_review(message_stub('private review content'), state)
    assert events == [('save_review', 1001, 'started', 42), ('save_review', 1001, 'error', 42)]


async def test_tracked_handler_persists_action_identity_and_outcome(monkeypatch):
    persisted = AsyncMock()
    monkeypatch.setattr('presentation.events._persist_activity', persisted)

    @track_handler
    async def open_places(message, db):
        return 'ok'

    message = message_stub()
    message.from_user.username = 'test'
    db = SimpleNamespace(engine=object())
    assert await open_places(message, db) == 'ok'
    persisted.assert_awaited_once_with(db, message, 'open_places', 'completed')


@pytest.mark.parametrize('kind', ['review', 'photo'])
@pytest.mark.parametrize('saved', [False, True])
async def test_social_outcome_logs_reflect_persistence(monkeypatch, kind, saved):
    events = []
    monkeypatch.setattr(places_social, 'log_event', lambda *args: events.append(args))
    monkeypatch.setattr(PlacesView, 'view_place_description', AsyncMock())
    monkeypatch.setattr(places_social.PlaceSocialService, 'delete_chat_message_safely', AsyncMock())
    message = message_stub('private content')
    message.from_user.username = 'test'
    message.photo = [SimpleNamespace(file_id='private_file_id')]
    message.caption = 'private caption'
    state = state_context()
    await state.update_data(social_place_id=42)
    repo = SimpleNamespace(**{f'save_{kind}': AsyncMock(return_value=saved)})
    await getattr(places_social, f'save_{kind}').__wrapped__(message, state, SimpleNamespace(places=repo))
    assert events == [(f'{kind}_saved', 1001, 'success' if saved else 'rejected', 42)]
