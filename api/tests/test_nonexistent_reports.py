from fastapi.testclient import TestClient
from sqlalchemy import text

from conftest import register, PLACE
from test_elasticsearch import insert


def qualify(app, user_id, telegram_id=None, count=10):
    with app.state.engine.begin() as c:
        if telegram_id is not None:
            c.execute(text('UPDATE web_users SET telegram_id=:tg WHERE id=:id'),
                      {'tg': telegram_id, 'id': user_id})
        places = c.execute(text('''
            INSERT INTO places(name, description, status, latitude, longitude, category_id)
            SELECT 'Оценённое место ' || n, '', 'published', 55.75, 37.62, 1
            FROM generate_series(1, :count) n RETURNING id
        '''), {'count': count}).scalars().all()
        column = 'user_id' if telegram_id is not None else 'web_user_id'
        c.execute(text(f'INSERT INTO place_ratings(place_id, {column}, score) VALUES (:id, :author, 5)'),
                  [{'id': id, 'author': telegram_id if telegram_id is not None else user_id} for id in places])


def test_report_requires_ten_rated_places_and_is_reversible(client):
    user = register(client)
    place = insert(client.app, 'Пропавший объект')
    path = f'/api/places/{place}/nonexistent-report'
    state = client.get(path).json()
    assert state == dict(count=0, user_reported=False, can_report=False,
                         ratings_count=0, min_ratings=10, hidden=False)
    qualify(client.app, user['id'], count=9)
    assert client.put(path).status_code == 403
    assert client.get(path).json()['ratings_count'] == 9
    assert client.put(f'/api/places/{place}/rating', json={'score': 4}).status_code == 200
    for _ in range(2):
        response = client.put(path)
        assert response.status_code == 200, response.text
        assert response.json() == dict(count=1, user_reported=True, can_report=True,
                                       ratings_count=10, min_ratings=10, hidden=False)
    assert client.get(path).json()['user_reported']
    with client.app.state.engine.connect() as c:
        assert tuple(c.execute(text('SELECT user_id,web_user_id FROM place_nonexistent_reports')).one()) == (None, user['id'])
        assert c.scalar(text('SELECT nonexistent_reports_count FROM places WHERE id=:id'), {'id': place}) == 1
    # Losing eligibility must not prevent withdrawing an existing report.
    client.delete(f'/api/places/{place}/rating')
    assert not client.get(path).json()['can_report']
    for _ in range(2):
        response = client.delete(path)
        assert response.status_code == 200, response.text
        assert response.json()['count'] == 0
        assert not response.json()['user_reported']


def test_report_ownership_csrf_and_blocked_users(client):
    user = register(client)
    qualify(client.app, user['id'])
    place = insert(client.app, 'Общий объект')
    path = f'/api/places/{place}/nonexistent-report'
    assert client.put(path).status_code == 200
    with TestClient(client.app, base_url='http://localhost:3100', headers={'Origin': 'http://localhost:3100'}) as other:
        assert other.get(path).json()['count'] == 1
        assert not other.get(path).json()['user_reported']
        assert other.put(path).status_code == 401
        assert other.delete(path).status_code == 401
        register(other, 'other@example.com')
        assert other.delete(path).json()['count'] == 1
        assert other.put(path).status_code == 403
    assert client.get(path).json()['user_reported']
    csrf = client.headers.pop('X-CSRF-Token')
    assert client.put(path).status_code == 403
    assert client.delete(path).status_code == 403
    client.headers['X-CSRF-Token'] = csrf
    with client.app.state.engine.begin() as c:
        c.execute(text('UPDATE web_users SET blocked=true WHERE id=:id'), {'id': user['id']})
    assert client.put(path).status_code == 401
    assert client.delete(path).status_code == 401


def test_hidden_place_can_be_reopened_by_reporter_and_restored(client):
    user = register(client)
    qualify(client.app, user['id'])
    place = insert(client.app, 'Пропавший объект')
    path = f'/api/places/{place}/nonexistent-report'
    with client.app.state.engine.begin() as c:
        c.execute(text('INSERT INTO place_nonexistent_reports(place_id,user_id) SELECT :id,n FROM generate_series(100,108) n'), {'id': place})
        c.execute(text('UPDATE places SET nonexistent_reports_count=9 WHERE id=:id'), {'id': place})
    assert client.put(path).json()['hidden']
    assert client.get(f'/api/places/{place}').status_code == 200
    assert client.get(path).json()['user_reported']
    assert client.get('/api/places', params={'q': 'Пропавший объект'}).json()['total'] == 0
    with TestClient(client.app, base_url='http://localhost:3100') as guest:
        assert guest.get(f'/api/places/{place}').status_code == 404
        assert guest.get(path).status_code == 404
    response = client.delete(path)
    assert response.status_code == 200, response.text
    assert response.json()['count'] == 9
    assert not response.json()['hidden']
    assert client.get('/api/places', params={'q': 'Пропавший объект'}).json()['total'] == 1
    with TestClient(client.app, base_url='http://localhost:3100') as guest:
        assert guest.get(f'/api/places/{place}').status_code == 200


def test_telegram_report_and_ratings_are_shared_with_bot(client):
    user = register(client)
    telegram_id = 9000000123
    qualify(client.app, user['id'], telegram_id)
    place = insert(client.app, 'Объект из бота')
    path = f'/api/places/{place}/nonexistent-report'
    with client.app.state.engine.begin() as c:
        c.execute(text('INSERT INTO place_nonexistent_reports(place_id,user_id) VALUES (:id,:tg)'), {'id': place, 'tg': telegram_id})
        c.execute(text('UPDATE places SET nonexistent_reports_count=1 WHERE id=:id'), {'id': place})
    assert client.get(path).json()['user_reported']
    assert client.put(path).json()['count'] == 1
    assert client.delete(path).json()['count'] == 0
    assert client.put(path).json()['count'] == 1
    with client.app.state.engine.connect() as c:
        assert tuple(c.execute(text('SELECT user_id,web_user_id FROM place_nonexistent_reports')).one()) == (telegram_id, None)


def test_web_and_telegram_ids_do_not_collide(client):
    user = register(client)
    qualify(client.app, user['id'])
    place = insert(client.app, 'Разные авторы')
    path = f'/api/places/{place}/nonexistent-report'
    with client.app.state.engine.begin() as c:
        c.execute(text('INSERT INTO place_nonexistent_reports(place_id,user_id) VALUES (:id,:user)'), {'id': place, 'user': user['id']})
        c.execute(text('UPDATE places SET nonexistent_reports_count=1 WHERE id=:id'), {'id': place})
    assert not client.get(path).json()['user_reported']
    assert client.put(path).json()['count'] == 2
    assert client.delete(path).json()['count'] == 1


def test_reports_require_existing_published_place(client):
    user = register(client)
    qualify(client.app, user['id'])
    place = client.post('/api/places', json=PLACE).json()['id']
    assert client.put(f'/api/places/{place}/nonexistent-report').status_code == 400
    with TestClient(client.app, base_url='http://localhost:3100', headers={'Origin': 'http://localhost:3100'}) as other:
        register(other, 'other@example.com')
        assert other.get(f'/api/places/{place}/nonexistent-report').status_code == 404
        assert other.put(f'/api/places/{place}/nonexistent-report').status_code == 404
    for method in (client.get, client.put, client.delete):
        assert method('/api/places/999999/nonexistent-report').status_code == 404
