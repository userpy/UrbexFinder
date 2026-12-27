import pytest
from sqlalchemy import text


@pytest.mark.parametrize('source', ['website', 'bot'])
def test_activity_uses_bot_nickname_when_website_profile_has_none(client, admin, app, source):
    user = client.post('/api/auth/register', json={
        'email': 'legacy-telegram@example.com',
        'name': 'Исследователь',
        'password': 'test-password-12345',
    }).json()['user']
    telegram_id = 12345678902
    with app.state.engine.begin() as connection:
        connection.execute(text('''
            UPDATE web_users SET telegram_id=:telegram_id, username=NULL, email=NULL WHERE id=:id
        '''), dict(id=user['id'], telegram_id=telegram_id))
        connection.execute(text('''
            INSERT INTO users (user_id, name, username, role_id)
            VALUES (:telegram_id, 'Исследователь', 'explorer', 1)
            ON CONFLICT (user_id) DO UPDATE SET username=excluded.username
        '''), dict(telegram_id=telegram_id))
        activity_id = connection.execute(text('''
            INSERT INTO web_user_activity (user_id, telegram_id, action, source, result)
            VALUES (:user_id, :telegram_id, 'legacy-profile', :source, 'completed')
            RETURNING id
        '''), dict(user_id=user['id'] if source == 'website' else None,
                   telegram_id=telegram_id if source == 'bot' else None,
                   source=source)).scalar_one()

    response = admin.get('/api/admin/activity')
    assert response.status_code == 200
    item = next(row for row in response.json()['items'] if row['id'] == activity_id)
    assert item['telegram_id'] == telegram_id
    assert item['user_id'] == user['id']
    assert item['nickname'] == 'explorer'


def test_activity_is_admin_only_and_includes_site_registration(client, admin):
    user = client.post('/api/auth/register', json={
        'email': 'activity@example.com',
        'name': 'Проверочный пользователь',
        'password': 'test-password-12345',
    }).json()['user']

    denied = client.get('/api/admin/activity')
    assert denied.status_code == 403

    response = admin.get('/api/admin/activity')
    assert response.status_code == 200
    item = next(row for row in response.json()['items'] if row['user_id'] == user['id'])
    assert item['nickname'] == 'activity@example.com'
    assert item['name'] == 'Проверочный пользователь'
    assert item['action'] == 'Регистрация'
    assert item['source'] == 'website'
    assert item['result'] == 'completed'


def test_activity_date_filter_uses_local_day_bounds(admin, app):
    with app.state.engine.begin() as connection:
        before_midnight_utc = connection.execute(text('''
            INSERT INTO web_user_activity (action, source, result, created_at)
            VALUES ('local-day-start', 'website', 'completed', '2026-01-10 23:30:00+00')
            RETURNING id
        ''')).scalar_one()
        after_midnight_local = connection.execute(text('''
            INSERT INTO web_user_activity (action, source, result, created_at)
            VALUES ('next-local-day', 'website', 'completed', '2026-01-11 21:01:00+00')
            RETURNING id
        ''')).scalar_one()

    response = admin.get('/api/admin/activity?day=2026-01-11&tz_offset_minutes=-180')
    assert response.status_code == 200
    ids = {row['id'] for row in response.json()['items']}
    assert before_midnight_utc in ids
    assert after_midnight_local not in ids


def test_admin_can_delete_one_or_all_activity_and_records_admin_audit(client, admin, app):
    registration = client.post('/api/auth/register', json={
        'email': 'activity-reader@example.com',
        'name': 'Проверочный читатель',
        'password': 'test-password-12345',
    })
    assert registration.status_code == 201
    client.headers['X-CSRF-Token'] = registration.json()['csrf']

    with app.state.engine.begin() as connection:
        activity_id = connection.execute(text('''
            INSERT INTO web_user_activity (action, source, result)
            VALUES ('remove-me', 'website', 'completed')
            RETURNING id
        ''')).scalar_one()

    assert client.delete(f'/api/admin/activity/{activity_id}').status_code == 403
    assert client.delete('/api/admin/activity').status_code == 403
    removed = admin.delete(f'/api/admin/activity/{activity_id}')
    assert removed.status_code == 200
    assert removed.json() == {'deleted': 1}
    assert admin.delete(f'/api/admin/activity/{activity_id}').status_code == 404

    cleared = admin.delete('/api/admin/activity')
    assert cleared.status_code == 200
    assert cleared.json()['deleted'] >= 1
    with app.state.engine.connect() as connection:
        assert connection.scalar(text('SELECT count(*) FROM web_user_activity')) == 0
        audit_actions = set(connection.execute(text(
            "SELECT action FROM web_audit WHERE action IN ('activity.delete', 'activity.clear')"
        )).scalars())
    assert audit_actions == {'activity.delete', 'activity.clear'}
