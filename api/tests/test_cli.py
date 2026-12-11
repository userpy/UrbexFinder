from types import SimpleNamespace

import pytest
from sqlalchemy import text

from bootstrap.cli import write_catalog
from infrastructure.security.auth import hasher


@pytest.mark.asyncio
async def test_create_admin_uses_async_repository(app, monkeypatch):
    monkeypatch.setattr('bootstrap.cli.getpass.getpass', lambda prompt: 'test-password-12345')
    await write_catalog(app.state.config, SimpleNamespace(command='create-admin', email='cli@example.com'))
    with app.state.engine.connect() as connection:
        user = connection.execute(text("SELECT role, password_hash FROM web_users WHERE email='cli@example.com'")).mappings().one()
    assert user['role'] == 'admin'
    assert hasher.verify(user['password_hash'], 'test-password-12345')


@pytest.mark.asyncio
async def test_seed_demo_is_idempotent_with_async_repository(app):
    # Keep the isolated test database, enabling only the development CLI guard.
    config = app.state.config.model_copy(update={'environment': 'development'})
    args = SimpleNamespace(command='seed-demo')
    await write_catalog(config, args)
    await write_catalog(config, args)
    with app.state.engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM places WHERE name LIKE 'ДЕМО%'")) == 3
