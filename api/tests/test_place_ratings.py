import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from conftest import register, PLACE
from test_elasticsearch import insert


def test_rating_create_replace_remove_and_live_totals(client):
    user = register(client)
    place = insert(client.app, 'Оцениваемое место')
    path = f'/api/places/{place}/rating'
    assert client.get(path).json() == dict(rating_avg=0, rating_count=0, user_rating=None)
    for score in (5, 2, 2):
        response = client.put(path, json={'score': score})
        assert response.status_code == 200, response.text
        assert response.json() == dict(rating_avg=score, rating_count=1, user_rating=score)
        assert client.get(f'/api/places/{place}').json()['rating_avg'] == score
        assert client.get('/api/places').json()['items'][0]['rating_avg'] == score
        with client.app.state.engine.connect() as c:
            row = c.execute(text('SELECT user_id,web_user_id,score FROM place_ratings WHERE place_id=:id'), {'id': place}).one()
            assert tuple(row) == (None, user['id'], score)
            assert c.scalar(text('SELECT rating_count FROM places WHERE id=:id'), {'id': place}) == 1
    for _ in range(2):
        assert client.delete(path).json() == dict(rating_avg=0, rating_count=0, user_rating=None)
    assert client.get('/api/places').json()['items'][0]['rating_count'] == 0
    with client.app.state.engine.connect() as c:
        assert tuple(c.execute(text('SELECT rating_avg,rating_count,rating_score FROM places WHERE id=:id'), {'id': place}).one()) == (0, 0, 0)


def test_rating_users_are_isolated_and_guests_cannot_write(client):
    user = register(client)
    place = insert(client.app, 'Общее место')
    path = f'/api/places/{place}/rating'
    client.put(path, json={'score': 5})
    with TestClient(client.app, base_url='http://localhost:3100', headers={'Origin': 'http://localhost:3100'}) as other:
        assert other.get(path).json() == dict(rating_avg=5, rating_count=1, user_rating=None)
        assert other.put(path, json={'score': 3}).status_code == 401
        assert other.delete(path).status_code == 401
        register(other, 'other@example.com')
        assert other.put(path, json={'score': 3}).json() == dict(rating_avg=4, rating_count=2, user_rating=3)
        assert other.delete(path).json() == dict(rating_avg=5, rating_count=1, user_rating=None)
    assert client.get(path).json()['user_rating'] == 5
    assert client.put(path, json={'score': 1, 'user_id': user['id']}).status_code == 422
    csrf = client.headers.pop('X-CSRF-Token')
    assert client.put(path, json={'score': 1}).status_code == 403
    assert client.delete(path).status_code == 403
    client.headers['X-CSRF-Token'] = csrf
    with client.app.state.engine.begin() as c:
        c.execute(text('UPDATE web_users SET blocked=true WHERE id=:id'), {'id': user['id']})
    assert client.put(path, json={'score': 1}).status_code == 401
    assert client.delete(path).status_code == 401


@pytest.mark.parametrize('score', [0, 6, -1, 1.5, True, '5', None])
def test_rating_validation(client, score):
    register(client)
    place = insert(client.app, 'Место')
    assert client.put(f'/api/places/{place}/rating', json={'score': score}).status_code == 422


def test_rating_requires_visible_published_place(client):
    register(client)
    place = client.post('/api/places', json=PLACE).json()['id']
    assert client.put(f'/api/places/{place}/rating', json={'score': 5}).status_code == 400
    assert client.put('/api/places/999999/rating', json={'score': 5}).status_code == 404
    assert client.delete('/api/places/999999/rating').status_code == 404
    with TestClient(client.app, base_url='http://localhost:3100', headers={'Origin': 'http://localhost:3100'}) as other:
        register(other, 'other@example.com')
        assert other.get(f'/api/places/{place}/rating').status_code == 404
        assert other.put(f'/api/places/{place}/rating', json={'score': 5}).status_code == 404


def test_telegram_identity_reuses_bot_rating(client):
    user = register(client)
    place = insert(client.app, 'Место из бота')
    telegram_id = 9000000123
    with client.app.state.engine.begin() as c:
        c.execute(text('UPDATE web_users SET telegram_id=:tg WHERE id=:id'), {'tg': telegram_id, 'id': user['id']})
        c.execute(text('INSERT INTO place_ratings(place_id,user_id,score) VALUES (:id,:tg,4)'), {'id': place, 'tg': telegram_id})
    path = f'/api/places/{place}/rating'
    assert client.get(path).json()['user_rating'] == 4
    assert client.put(path, json={'score': 5}).json() == dict(rating_avg=5, rating_count=1, user_rating=5)
    with client.app.state.engine.connect() as c:
        assert tuple(c.execute(text('SELECT user_id,web_user_id,score FROM place_ratings WHERE place_id=:id'), {'id': place}).one()) == (telegram_id, None, 5)
    assert client.delete(path).json()['rating_count'] == 0


def test_web_and_telegram_authors_with_same_number_do_not_collide(client):
    user = register(client)
    place = insert(client.app, 'Общий рейтинг')
    with client.app.state.engine.begin() as c:
        c.execute(text('INSERT INTO place_ratings(place_id,user_id,score) VALUES (:id,:user,1)'), {'id': place, 'user': user['id']})
    path = f'/api/places/{place}/rating'
    assert client.put(path, json={'score': 5}).json() == dict(rating_avg=3, rating_count=2, user_rating=5)
    with client.app.state.engine.connect() as c:
        assert tuple(c.execute(text('SELECT rating_avg,rating_count FROM places WHERE id=:id'), {'id': place}).one()) == (3, 2)
    assert client.delete(path).json() == dict(rating_avg=1, rating_count=1, user_rating=None)
