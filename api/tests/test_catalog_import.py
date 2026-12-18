from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED

import pytest
from sqlalchemy import text

from application.catalog_import import parse_catalog
from application.kml import MAX_KML_BYTES
from conftest import register
from domain.rules import DomainError
from test_kml_import import kml, point


def kmz(document, filename='doc.kml'):
    stream = BytesIO()
    with ZipFile(stream, 'w', compression=ZIP_DEFLATED) as archive:
        archive.writestr(filename, document)
    return stream.getvalue()


CSV = 'name,latitude,longitude,category\nБашня,55,37,Новая категория\n'


def upload(client, format='csv', data=None, filename=None):
    if data is None:
        data = CSV.encode() if format == 'csv' else kmz(kml(
            '<Folder><name>Новая категория</name>' + point(coordinates='37,55') + '</Folder>'
        ))
    return client.post(f'/api/admin/places/import-{format}', files={
        'file': (filename or f'places.{format}', data, 'application/octet-stream'),
    })


def test_csv_reuses_export_columns_bom_delimiter_and_ignores_foreign_state():
    parsed = parse_catalog(('\ufeffname;lat;lon;category;address;id;status;rating_avg\n'
                            'Башня;55,5;37,25; Архитектура ;Москва;99;rejected;5\n'
                            'Завод;56;38;;;;;\n').encode(), 'csv')
    first, second = parsed['points']
    assert first['category'] == 'Архитектура'
    assert first['full_address'] == first['region'] == 'Москва'
    assert float(first['latitude']) == 55.5
    assert float(first['longitude']) == 37.25
    assert second['category'] == 'Другое'
    assert not {'id', 'status', 'rating_avg'} & first.keys()


def test_kmz_uses_nearest_named_folder_without_duplicate_nested_points():
    parsed = parse_catalog(kmz(kml(
        '<Folder><name>Заводы</name>' + point('Завод') +
        '<Folder><name>Башни</name>' + point('Башня') + '</Folder>' +
        '<Folder>' + point('Цех') + '</Folder></Folder>' + point('Без папки')
    )), 'kmz')
    assert [item['category'] for item in parsed['points']] == ['Заводы', 'Башни', 'Заводы', 'Другое']
    assert parsed['total'] == 4


def test_kmz_prefers_primary_document():
    stream = BytesIO()
    with ZipFile(stream, 'w') as archive:
        archive.writestr('other.kml', kml(point('Другой')))
        archive.writestr('doc.kml', kml(point('Основной')))
    assert parse_catalog(stream.getvalue(), 'kmz')['points'][0]['name'] == 'Основной'


@pytest.mark.parametrize(('format', 'data'), [
    ('csv', b'name,latitude,longitude\n'),
    ('csv', b'name,latitude\nTower,55\n'),
    ('csv', b'name,lat,lon\nTower,NaN,37\n'),
    ('csv', CSV.encode() + b'Broken,91,37,Other\n'),
    ('csv', b'\xff'),
    ('csv', ('name,lat,lon\n' + 'Tower,55,37\n' * 5001).encode()),
    ('kmz', b'not a zip'),
    ('kmz', kmz(b'not kml', 'readme.txt')),
    ('kmz', kmz(b' ' * (MAX_KML_BYTES + 1))),
    ('kmz', kmz(b'<!DOCTYPE kml [<!ENTITY x "secret">]><kml>&x;</kml>')),
])
def test_bad_files_are_rejected(format, data):
    with pytest.raises(DomainError):
        parse_catalog(data, format)


@pytest.mark.parametrize('format', ['csv', 'kmz'])
def test_upload_creates_categories_publishes_and_skips_duplicates(moderator, format):
    response = upload(moderator, format)
    assert response.status_code == 200, response.text
    assert response.json() == dict(total=1, imported=1, duplicates=0, invalid=0, unsupported=0, categories=1)
    assert upload(moderator, format).json()['duplicates'] == 1
    with moderator.app.state.engine.connect() as connection:
        row = connection.execute(text('''SELECT p.name, p.status, p.category, c.name AS category_name
            FROM places p JOIN web_categories c ON c.id=p.category_id''')).mappings().one()
        assert row['name'] == 'Башня'
        assert row['status'] == 'published'
        assert row['category'] == row['category_name'] == 'Новая категория'
        assert connection.scalar(text('SELECT count(*) FROM web_audit WHERE action=:action'),
                                 {'action': f'places.import_{format}'}) == 2
    assert moderator.get('/api/places?q=Башня').json()['total'] == 1


@pytest.mark.parametrize('format', ['csv', 'kmz'])
def test_upload_access_and_extension(client, moderator, admin, format):
    assert upload(client, format).status_code == 401
    register(client)
    assert upload(client, format).status_code == 403
    assert upload(admin, format).status_code == 200
    assert upload(moderator, format, filename='wrong.txt').status_code == 400
    assert upload(moderator, format, data=b' ' * (MAX_KML_BYTES + 1)).status_code == 413
    moderator.headers.pop('X-CSRF-Token')
    assert upload(moderator, format).status_code == 403


def test_inactive_category_aborts_import_and_new_categories(admin):
    assert admin.put('/api/admin/categories/2', json={'name': 'Архитектура', 'active': False}).status_code == 200
    response = upload(admin, data=(CSV + 'Дом,56,38,Архитектура\n').encode())
    assert response.status_code == 400
    with admin.app.state.engine.connect() as connection:
        assert connection.scalar(text('SELECT count(*) FROM places')) == 0
        assert connection.scalar(text("SELECT count(*) FROM web_categories WHERE name='Новая категория'")) == 0


@pytest.mark.parametrize('format', ['csv', 'kmz'])
def test_failed_audit_rolls_back_places_and_categories(moderator, monkeypatch, format):
    async def fail(*args, **kwargs):
        raise DomainError('Ошибка аудита', 503)
    monkeypatch.setattr('infrastructure.repository.sql.SqlRepository.audit', fail)
    assert upload(moderator, format).status_code == 503
    with moderator.app.state.engine.connect() as connection:
        assert connection.scalar(text('SELECT count(*) FROM places')) == 0
        assert connection.scalar(text("SELECT count(*) FROM web_categories WHERE name='Новая категория'")) == 0


def test_invalid_csv_row_does_not_import_previous_rows(moderator):
    response = upload(moderator, data=(CSV + 'Ошибка,NaN,37,Другое\n').encode())
    assert response.status_code == 400
    with moderator.app.state.engine.connect() as connection:
        assert connection.scalar(text('SELECT count(*) FROM places')) == 0


def test_existing_category_is_reused_and_cross_format_duplicates_are_skipped(moderator):
    assert upload(moderator, data=CSV.replace('Новая категория', 'Архитектура').encode()).status_code == 200
    assert upload(moderator, 'kmz').json()['imported'] == 0
    with moderator.app.state.engine.connect() as connection:
        assert connection.scalar(text("SELECT category_id FROM places WHERE name='Башня'")) == 2
