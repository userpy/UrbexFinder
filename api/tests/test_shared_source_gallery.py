from unittest.mock import AsyncMock
from copy import deepcopy
from threading import Event
from types import SimpleNamespace
import json

import pytest
from fastapi.testclient import TestClient

from domain.rules import DomainError
from infrastructure.osint.photos import collection, source_gallery
from infrastructure.osint.sources.identity import source_key
from infrastructure.osint.reports.verification import _verify_report
from test_source_gallery_cache import Storage


SOURCES = [
    ('wikimapia', 'https://wikimapia.org/20150549/ru/', 'https://photos.wikimapia.org/p/00/01/72/97/20_big.jpg'),
    ('urban3p', 'https://urban3p.ru/object123', 'https://img04.urban3p.ru/up/o/123/1.jpg'),
    ('swalker', 'https://swalker.ru/123-salyut.html', 'https://swalker.ru/uploads/1.jpg'),
    ('dzen', 'https://dzen.ru/a/abcdefg', 'https://s3.dzeninfra.ru/1.jpg'),
    ('yandex_maps', 'https://yandex.ru/maps/org/salyut/12345/', 'https://avatars.mds.yandex.net/get-altay/1/1/orig'),
    ('youtube', 'https://www.youtube.com/watch?v=abcdefghijk', 'https://i.ytimg.com/vi/abcdefghijk/hqdefault.jpg'),
    ('rutube', 'https://rutube.ru/video/' + 'a' * 32 + '/', 'https://pic.rutube.ru/video/1.jpg'),
    ('planetadorog', 'https://planetadorog.ru/t/salyut/', 'https://planetadorog.ru/img/1.jpg'),
]
PLACE = {'id': 725, 'name': 'Пионерский лагерь Салют', 'latitude': 55.735447,
         'longitude': 36.573889, 'description': ''}


def report_fixture():
    photos = []
    for engine, url, image in SOURCES:
        photos.append({
            'engine': engine, 'source_url': url, 'query': url, 'image_url': image,
            'title': PLACE['name'], 'gallery_scope': 'primary',
            'page_identity': {'source_key': source_key(url), 'title': PLACE['name'],
                              'latitude': PLACE['latitude'], 'longitude': PLACE['longitude']},
        })
    report = _verify_report({'photos': photos}, PLACE)
    assert len(report['photos']) == len(SOURCES)
    return report


@pytest.mark.parametrize('first', ['gallery', 'report'])
def test_http_gallery_and_report_share_discovery_and_images(monkeypatch, first):
    from bootstrap import main
    from bootstrap.config import Settings
    from presentation.http import context

    stored = []
    builds = []
    payload = report_fixture()

    def get_report(*args, **kwargs):
        if not stored:
            builds.append(args[3]['id'])
            stored.append(deepcopy(payload))
        kwargs['runtime'].publish(stored[0], 'photos')
        return deepcopy(stored[0])

    monkeypatch.setattr(main, 'get_or_build_osint_report', get_report)
    monkeypatch.setattr(main, 'load_osint_report', lambda *args: deepcopy(stored[0]) if stored else None)
    monkeypatch.setattr(main, 'check_description_region', lambda *args: None)
    monkeypatch.setattr(source_gallery, '_linked_photos', lambda *a, **k: pytest.fail('Separate gallery path used'))
    app = main.create_app(Settings(environment='test', elasticsearch_url=''), Storage())
    app.dependency_overrides[context] = lambda: (
        SimpleNamespace(places=SimpleNamespace(place=AsyncMock(return_value=PLACE))),
        SimpleNamespace(throttle=AsyncMock(return_value=None)), None,
    )
    app.state.external_images.fetch = lambda url: b'jpeg'
    paths = {'gallery': '/api/places/725/source-photos', 'report': '/api/places/725/osint-report'}
    with TestClient(app) as client:
        results = {}
        for kind in [first, 'report' if first == 'gallery' else 'gallery']:
            response = client.get(paths[kind])
            assert response.status_code == 200
            results[kind] = response.json()
        assert results['gallery']['items'] == results['report']['photos']
        assert {p['engine'] for p in results['gallery']['items']} == {s[0] for s in SOURCES}
        for photo in results['gallery']['items']:
            assert photo['image_url'].startswith('/api/source-images/')
            assert client.get(photo['image_url']).content == b'jpeg'
        events = [json.loads(line) for line in client.get(
            paths['report'], headers={'Accept': 'application/x-ndjson'},
        ).text.splitlines()]
        snapshots = [event['report']['photos'] for event in events if 'report' in event]
        assert snapshots
        assert all(photos == results['gallery']['items'] for photos in snapshots)
    assert builds == [725]


def test_shared_gallery_rechecks_saved_photos_on_search_failure():
    payload = report_fixture()
    wrong = deepcopy(payload['photos'][0])
    wrong['source_url'] = wrong['query'] = 'https://wikimapia.org/99999/ru/'
    wrong['image_url'] = wrong['image_url'].replace('20_big', '21_big')
    wrong['page_identity'] = dict(wrong['page_identity'], source_key='wikimapia.org:99999', latitude=57)
    payload['photos'].append(wrong)

    def unavailable(place):
        raise DomainError('Search unavailable', 503)

    photos = source_gallery.source_photos(PLACE, payload, report_loader=unavailable)
    assert len(photos) == len(SOURCES)
    assert wrong['image_url'] not in {p['image_url'] for p in photos}
    with pytest.raises(DomainError):
        source_gallery.source_photos(PLACE, report_loader=unavailable)


@pytest.fixture
def providers(monkeypatch):
    families = [
        (collection._providers_generic, 'wikimapia_photos_for_links'),
        (collection._providers_vk, 'vk_photos_for_links'),
        (collection._providers_instagram, 'instagram_photos_for_links'),
        (collection._providers_urban3p, 'urban3p_photos_for_links'),
        (collection._providers_swalker, 'swalker_photos_for_links'),
        (collection._providers_dzen, 'dzen_photos_for_links'),
        (collection._providers_yandex_maps, 'yandex_maps_photos_for_links'),
        (collection._providers_youtube, 'youtube_photos_for_links'),
        (collection._providers_rutube, 'rutube_photos_for_links'),
        (collection._providers_generic, 'generic_page_photos_for_links'),
    ]
    for module, name in families:
        monkeypatch.setattr(module, name, lambda *args: [])
    return families


@pytest.mark.parametrize('entry', [collection.site_photos_for_links, collection.description_photos_for_links])
def test_found_and_description_links_use_maps_and_dzen(entry, providers, monkeypatch):
    links = [{'url': url} for _, url, _ in SOURCES]
    for module, name in providers:
        def photos(*args, provider=name):
            expected = links[1:] if provider == 'generic_page_photos_for_links' else links
            assert expected in args
            return [{'image_url': f'https://example.org/{provider}.jpg', 'engine': provider}]
        monkeypatch.setattr(module, name, photos)
    result = entry(links, limit=12)
    assert {photo['engine'] for photo in result} == {name for _, name in providers}


@pytest.mark.parametrize('failure', ['error', 'timeout'])
def test_one_provider_does_not_hide_other_galleries(providers, monkeypatch, failure):
    release, finished = Event(), Event()

    def unavailable(*args):
        if failure == 'timeout':
            release.wait(2)
        finished.set()
        raise RuntimeError('Source unavailable')

    monkeypatch.setattr(collection._providers_urban3p, 'urban3p_photos_for_links', unavailable)
    monkeypatch.setattr(collection._providers_dzen, 'dzen_photos_for_links',
                        lambda *args: [{'image_url': 'https://s3.dzeninfra.ru/1.jpg'}])
    try:
        result = collection.site_photos_for_links([{'url': 'https://dzen.ru/a/abc'}], timeout=0.1)
        assert result == [{'image_url': 'https://s3.dzeninfra.ru/1.jpg'}]
    finally:
        release.set()
        assert finished.wait(1)
