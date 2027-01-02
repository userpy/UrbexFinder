from fastapi.testclient import TestClient
from sqlalchemy import text


def test_admin_feature_switch_persists_and_gates_all_renovation_endpoints(app, admin):
    assert admin.get('/api/admin/features').json() == {'renovation': True}
    result = admin.put('/api/admin/features/renovation', json={'enabled': False})
    assert result.status_code == 200 and result.json() == {'renovation': False}
    # A separate anonymous browser sees the persisted setting.
    with TestClient(app) as visitor:
        assert visitor.get('/api/features').json() == {'renovation': False}
        for path in ('buildings', 'geojson', 'statistics', 'events', 'buildings/1', 'buildings/1/history'):
            response = visitor.get('/api/renovation/' + path)
            assert response.status_code == 404
            assert 'отключён' in response.json()['detail']
    with app.state.engine.connect() as connection:
        assert connection.scalar(text("SELECT enabled FROM web_feature_settings WHERE key='renovation'")) is False
        assert connection.scalar(text("SELECT count(*) FROM web_audit WHERE action='feature.update' AND target='features:renovation'")) == 1
    assert admin.put('/api/admin/features/renovation', json={'enabled': True}).json() == {'renovation': True}
    assert admin.get('/api/renovation/events').status_code == 200


def test_feature_switch_requires_admin_and_csrf(app, admin):
    with TestClient(app, headers={'Origin': 'http://localhost:3100'}) as visitor:
        assert visitor.get('/api/features').status_code == 200
        assert visitor.get('/api/admin/features').status_code == 401
        assert visitor.put('/api/admin/features/renovation', json={'enabled': False}).status_code == 401
    assert admin.put('/api/admin/features/renovation', json={'enabled': False}, headers={'X-CSRF-Token': ''}).status_code == 403
    assert admin.get('/api/features').json() == {'renovation': True}


def test_feature_switch_rejects_moderator(moderator):
    assert moderator.get('/api/admin/features').status_code == 403
    assert moderator.put('/api/admin/features/renovation', json={'enabled': False}).status_code == 403
    assert moderator.get('/api/features').json() == {'renovation': True}


def test_feature_switch_validates_input(admin):
    for data in ({}, {'enabled': 'false'}, {'enabled': 0}, {'enabled': None}, {'enabled': False, 'extra': True}):
        assert admin.put('/api/admin/features/renovation', json=data).status_code == 422
    assert admin.put('/api/admin/features/nonexistent', json={'enabled': False}).status_code == 404
    assert admin.get('/api/features').json() == {'renovation': True}


def test_feature_switch_from_localhost_with_tunnel_as_primary_origin(app, admin):
    app.state.config.origin = 'https://tunnel.example'
    app.state.config.additional_origins = ['http://localhost:3100']
    result = admin.put('/api/admin/features/renovation', json={'enabled': False})
    assert result.status_code == 200 and result.json() == {'renovation': False}
    assert admin.get('/api/features').json() == {'renovation': False}
    assert admin.get('/api/renovation/events').status_code == 404
    # Additional origins still require the authenticated user's CSRF token.
    assert admin.put('/api/admin/features/renovation', json={'enabled': True},
                     headers={'X-CSRF-Token': ''}).status_code == 403
    assert admin.put('/api/admin/features/renovation', json={'enabled': True},
                     headers={'Origin': 'https://tunnel.example'}).json() == {'renovation': True}
    for origin in ('https://evil.invalid', 'http://localhost:3101', 'http://localhost:3100.evil.invalid',
                   'http://127.0.0.1:3100', 'null'):
        result = admin.put('/api/admin/features/renovation', json={'enabled': False},
                           headers={'Origin': origin, 'X-Forwarded-Host': 'localhost:3100'})
        assert result.status_code == 403
        assert result.json()['detail'] == 'Недопустимый источник запроса'
    assert admin.get('/api/features').json() == {'renovation': True}
