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
