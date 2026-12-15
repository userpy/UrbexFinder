from decimal import Decimal

import pytest
from sqlalchemy import text

from application.kml import MAX_KML_BYTES, parse_kml
from conftest import register
from domain.rules import DomainError


def point(name='Башня', coordinates='37.6200014,55.7500014,150', extra=''):
    return f'<Placemark><name>{name}</name>{extra}<Point><coordinates>{coordinates}</coordinates></Point></Placemark>'


def kml(content, namespace='http://www.opengis.net/kml/2.2'):
    return f'<kml xmlns="{namespace}"><Document>{content}</Document></kml>'.encode()


def upload(client, data=None, category=2, filename='places.kml'):
    return client.post('/api/admin/places/import-kml', data={'category_id': category},
                       files={'file': (filename, data if data is not None else kml(point()), 'application/octet-stream')})


@pytest.mark.parametrize('namespace', ['', 'http://www.opengis.net/kml/2.2', 'http://earth.google.com/kml/2.1'])
def test_nested_folders_and_point_data(namespace):
    result = parse_kml(kml('<Folder><Folder>' + point(extra=(
        '<description><![CDATA[Описание <b>башни</b> & ссылка]]></description>'
        '<address>Москва</address>'
    )) + '</Folder></Folder>', namespace))
    assert result['total'] == len(result['points']) == 1
    assert result['points'][0] == dict(name='Башня', description='Описание <b>башни</b> & ссылка',
        full_address='Москва', region='Москва', type='Point',
        longitude=Decimal('37.620001'), latitude=Decimal('55.750001'))


@pytest.mark.parametrize('coordinates', ['NaN,55', '37,Infinity', '181,55', '37,-91', 'bad', '',
                                         '37,55 38,56', '1,2,3,4'])
def test_invalid_coordinates_are_skipped(coordinates):
    result = parse_kml(kml(point() + point(coordinates=coordinates)))
    assert len(result['points']) == 1
    assert result['invalid'] == 1


def test_non_point_geometries_are_skipped():
    result = parse_kml(kml(point() + '''
      <Placemark><name>Маршрут</name><LineString><coordinates>37,55 38,56</coordinates></LineString></Placemark>
      <Placemark><name>Площадь</name><Polygon><coordinates>37,55</coordinates></Polygon></Placemark>
      <Placemark><name>Две точки</name><MultiGeometry>
        <Point><coordinates>37,55</coordinates></Point><Point><coordinates>38,56</coordinates></Point>
      </MultiGeometry></Placemark>'''))
    assert len(result['points']) == 1
    assert result['unsupported'] == 3


@pytest.mark.parametrize('data', [b'', b'<kml>', b'<html/>', kml(''), kml(point(name='')),
    b'<!DOCTYPE kml [<!ENTITY x "secret">]><kml>&x;</kml>',
    '<!DOCTYPE kml SYSTEM "file:///etc/passwd"><kml/>'.encode('utf-16'),
    kml(point() * 5001), kml('<Folder>' * 65 + point() + '</Folder>' * 65),
])
def test_invalid_documents_fail(data):
    with pytest.raises(DomainError):
        parse_kml(data)


def test_import_permissions(client, moderator, admin):
    assert upload(client).status_code == 401
    register(client)
    assert upload(client).status_code == 403
    assert upload(moderator).status_code == 200
    assert upload(admin, kml(point(name='Фабрика'))).status_code == 200


def test_import_category_publication_duplicates_and_audit(client, moderator):
    document = kml('<Folder>' + point(extra='<description>Описание башни</description>') + point()
                   + point(name='Некорректная', coordinates='NaN,55')
                   + '<Placemark><LineString/></Placemark></Folder>')
    response = upload(moderator, document)
    assert response.status_code == 200, response.text
    assert response.json() == dict(category_id=2, total=4, imported=1, duplicates=1, invalid=1, unsupported=1)
    # Even importing into another category must not overwrite an existing place.
    assert upload(moderator, document, category=3).json()['imported'] == 0
    places = client.get('/api/places?category_id=2').json()
    assert places['total'] == 1
    place = places['items'][0]
    assert place['name'] == 'Башня'
    assert place['description'] == 'Описание башни'
    assert place['category'] == 'Архитектура'
    assert place['status'] == 'published'
    assert place['longitude'] == 37.620001
    assert place['latitude'] == 55.750001
    assert client.get('/api/places?q=Башня').json()['total'] == 1
    with client.app.state.engine.connect() as c:
        assert c.scalar(text("SELECT count(*) FROM web_audit WHERE action='places.import_kml'")) == 2
        assert c.scalar(text('SELECT count(*) FROM places')) == 1


def test_invalid_uploads_do_not_change_catalog(client, moderator, admin):
    assert upload(moderator, filename='places.kmz').status_code == 400
    assert upload(moderator, b'<kml>').status_code == 400
    assert upload(moderator, category=999).status_code == 404
    assert upload(moderator, category=0).status_code == 422
    assert upload(moderator, b' ' * (MAX_KML_BYTES + 1)).status_code == 413
    assert admin.put('/api/admin/categories/2', json={'name': 'Архитектура', 'active': False}).status_code == 200
    assert upload(moderator).status_code == 400
    with client.app.state.engine.connect() as c:
        assert c.scalar(text('SELECT count(*) FROM places')) == 0
        assert c.scalar(text("SELECT count(*) FROM web_audit WHERE action='places.import_kml'")) == 0


def test_import_requires_csrf(moderator):
    moderator.headers.pop('X-CSRF-Token')
    assert upload(moderator).status_code == 403


def test_import_rolls_back_if_audit_fails(moderator, monkeypatch):
    async def fail(*args, **kwargs):
        raise DomainError('Не удалось записать импорт', 503)
    monkeypatch.setattr('infrastructure.repository.sql.SqlRepository.audit', fail)
    assert upload(moderator).status_code == 503
    with moderator.app.state.engine.connect() as c:
        assert c.scalar(text('SELECT count(*) FROM places')) == 0
