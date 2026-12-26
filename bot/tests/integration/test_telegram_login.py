from hashlib import sha256
from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
from sqlalchemy import text
from presentation.handlers.telegram_login import website_login, confirm_website_login


@pytest.mark.asyncio
async def test_confirmation_requires_claiming_user(database):
    async with database.engine.begin() as c:
        await c.execute(text('DELETE FROM web_telegram_logins'))
        id = (await c.execute(text("INSERT INTO web_telegram_logins(browser_hash,link_hash,code,expires_at) VALUES ('browser',:hash,'123456',now()+interval '5 minutes') RETURNING id"), {'hash':sha256(b'nonce').hexdigest()})).scalar_one()
    message = SimpleNamespace(chat=SimpleNamespace(type='private'), text='/start login_nonce', from_user=SimpleNamespace(id=12345678901,full_name='Test',username='test_nick'), answer=AsyncMock(),edit_text=AsyncMock())
    await website_login(message, database)
    assert '123456' in message.answer.call_args.args[0]
    callback = SimpleNamespace(message=message, data=f'web_login:yes:{id}',from_user=SimpleNamespace(id=999,full_name='Updated name',username='updated_nick'),answer=AsyncMock())
    await confirm_website_login(callback, database)
    assert callback.answer.call_args.kwargs['show_alert']
    async with database.engine.begin() as c:
        assert not (await c.execute(text('SELECT confirmed FROM web_telegram_logins WHERE id=:id'), {'id':id})).scalar_one()
    callback.from_user.id = 12345678901
    await confirm_website_login(callback, database)
    async with database.engine.begin() as c:
        row = (await c.execute(text('SELECT confirmed, display_name, username FROM web_telegram_logins WHERE id=:id'), {'id':id})).mappings().one()
        assert row['confirmed']
        assert row['display_name'] == 'Updated name'
        assert row['username'] == 'updated_nick'
    message.edit_text.assert_awaited_once()


@pytest.mark.asyncio
async def test_bot_updates_website_profile_without_changing_permissions(database):
    await database.users.add_user('Old name', 12345678901)
    async with database.engine.begin() as c:
        await c.execute(text("UPDATE users SET role_id=3 WHERE user_id=12345678901"))
        await c.execute(text("INSERT INTO web_users (telegram_id,name,password_hash,role,blocked) VALUES (12345678901,'Old name','unused','moderator',true) ON CONFLICT (telegram_id) DO UPDATE SET name=excluded.name, username=NULL, role=excluded.role, blocked=excluded.blocked, deleted=false"))
    from presentation.middleware.db_middleware import DBMiddleware
    handler = AsyncMock()
    user = SimpleNamespace(id=12345678901, full_name='New name', username='new_nick', is_bot=False)
    middleware = DBMiddleware(database)
    for username in ('new_nick', None):
        user.username = username
        await middleware(handler, SimpleNamespace(), {'event_from_user': user})
        bot_user = await database.users.get_user(user.id)
        assert bot_user['name'] == 'New name' and bot_user['username'] == username
        async with database.engine.connect() as c:
            assert await c.scalar(text('SELECT role_id FROM users WHERE user_id=12345678901')) == 3
            web_user = (await c.execute(text('SELECT name,username,role,blocked FROM web_users WHERE telegram_id=12345678901'))).mappings().one()
            assert web_user['name'] == 'New name' and web_user['username'] == username
            assert web_user['role'] == 'moderator' and web_user['blocked']
    assert handler.await_count == 2
