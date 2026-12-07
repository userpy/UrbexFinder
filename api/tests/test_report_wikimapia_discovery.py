from copy import deepcopy
from threading import Event
from time import time

import pytest

from infrastructure.osint.providers import wikimapia_discovery as discovery
from infrastructure.osint.providers.wikimapia_discovery import discover_photos as real_discover_photos
from infrastructure.osint.report_runtime import ReportRuntime, report_events
from infrastructure.osint.reports import assembly, cache, repository
from test_osint_search_passes import search_backend


PLACE = {
    'id': 725, 'name': 'Заброшенный пионерлагерь «Салют»',
    'latitude': 55.735447, 'longitude': 36.573889,
    'full_address': 'Объезд поваленных деревьев, Рузский муниципальный округ, Московская область',
}
URL = 'https://wikimapia.org/20150549/ru/'
PHOTOS = [{
    'title': PLACE['name'], 'source_url': URL, 'query': URL,
    'image_url': f'https://photos.wikimapia.org/p/00/01/72/97/{n:02}_big.jpg',
    'engine': 'wikimapia', 'score': 11.0,
    'page_identity': {
        'source_key': 'wikimapia.org:20150549', 'title': PLACE['name'],
        'latitude': 55.7360613, 'longitude': 36.5741662,
    },
} for n in range(20, 27)]


MEDIK = {
    'id': 49500, 'name': 'Заброшенный Дом культуры', 'description': '',
    'latitude': 55.74312, 'longitude': 37.39691, 'category': 'Дом культуры',
    'full_address': 'Дом культуры "Медик", 9 к2, улица Академика Павлова, район Кунцево, Москва',
}
MEDIK_URL = 'https://wikimapia.org/1919850/ru/'
MEDIK_IDENTITY = {
    'source_key': 'wikimapia.org:1919850',
    'title': 'Заброшенный дом культуры «Медик» Центральной клинической больницы',
    'latitude': 55.743128, 'longitude': 37.3970183,
}


def test_culture_house_gallery_survives_shared_report_reverification(search_backend, monkeypatch):
    from infrastructure.osint.photos.source_gallery import source_photos
    from infrastructure.osint.reports.verification import _refilter_report

    search_backend(lambda params: [])
    monkeypatch.setattr(discovery, 'discover_photos', real_discover_photos)
    discovery._cache.clear()
    images = [dict(photo, source_url=MEDIK_URL, query=MEDIK_URL,
                   title=MEDIK_IDENTITY['title'], page_identity=MEDIK_IDENTITY)
              for photo in PHOTOS]
    monkeypatch.setattr(discovery, 'nearby_places', lambda place: [dict(MEDIK_IDENTITY, url=MEDIK_URL)])
    monkeypatch.setattr(discovery, 'wikimapia_photos_for_links', lambda *args: deepcopy(images))
    try:
        report = assembly.build_osint_report('https://search', '', MEDIK)
        assert report['photos_total'] == 7
        assert report['confirmed_items'][0]['url'] == MEDIK_URL
        for _ in range(2):
            report = _refilter_report(report, MEDIK)
            assert [photo['image_url'] for photo in report['photos']] == [photo['image_url'] for photo in images]
        assert source_photos(MEDIK, report_loader=lambda place: report) == report['photos']
    finally:
        discovery._cache.clear()


@pytest.mark.parametrize('changes', [
    {'latitude': 55.745},  # More than 100 m away, even with the same title.
    {'latitude': None},
    {'title': 'Дом заведующего отделением культуры'},
    {'address': 'улица Ленина, 9, Москва'},
    {'source_key': 'wikimapia.org:999'},
])
def test_culture_house_gallery_still_requires_matching_primary_evidence(changes):
    from infrastructure.osint.reports.verification import _verify_report

    photo = dict(PHOTOS[0], source_url=MEDIK_URL, query=MEDIK_URL,
                 page_identity=dict(MEDIK_IDENTITY, **changes))
    assert _verify_report({'photos': [photo]}, MEDIK)['photos'] == []


@pytest.mark.parametrize('unconfirmed_gallery', [False, True])
def test_report_includes_map_gallery_missing_from_text_search(search_backend, monkeypatch, unconfirmed_gallery):
    calls = search_backend(lambda params: [])
    monkeypatch.setattr(discovery, 'discover_photos', lambda *args: deepcopy(PHOTOS))
    if unconfirmed_gallery:
        thumbnails = [dict(PHOTOS[0], image_url=f'https://example.org/{n}.jpg',
                           engine='bing images', query='Салют') for n in range(12)]
        monkeypatch.setattr(assembly._photos_collection, 'description_photos_for_links',
                            lambda *args, **kwargs: thumbnails)
    events = []
    report = assembly.build_osint_report('https://search', '', PLACE,
                                        runtime=ReportRuntime(on_update=events.append))
    assert calls
    assert report['photos'] == PHOTOS
    assert report['photos_total'] == 7
    assert report['confirmed_items'][0]['url'] == URL
    assert events[0]['phase'] == 'photos'
    assert events[0]['report']['photos'] == PHOTOS


def test_name_coordinates_gallery_is_kept_in_final_merge(search_backend, monkeypatch):
    search_backend(lambda params: [])
    photos = deepcopy(PHOTOS)
    for photo in photos:
        photo['match_method'] = 'name_coordinates'
    monkeypatch.setattr(discovery, 'discover_photos', lambda *args: photos)

    report = assembly.build_osint_report('https://search', '', PLACE)

    assert report['photos'] == photos
    assert report['photos_total'] == len(photos)


def test_map_gallery_survives_text_search_deadline(search_backend, monkeypatch):
    search_backend(lambda params: [])
    monkeypatch.setattr(discovery, 'discover_photos', lambda *args: deepcopy(PHOTOS))
    release, finished = Event(), Event()

    def blocked(*args, **kwargs):
        release.wait(2)
        finished.set()
        raise RuntimeError('Search did not finish')

    monkeypatch.setattr(assembly._search_client, '_search_many', blocked)
    try:
        events = list(report_events(lambda runtime: assembly.build_osint_report(
            'https://search', '', PLACE, runtime=runtime,
        ), runtime=ReportRuntime(seconds=0.15)))
        assert events[-1]['type'] == 'complete'
        assert events[-1]['report']['partial'] is True
        assert events[-1]['report']['photos'] == PHOTOS
    finally:
        release.set()
        assert finished.wait(1)


def test_discovery_cannot_promote_a_distant_namesake(search_backend, monkeypatch):
    search_backend(lambda params: [])
    wrong = deepcopy(PHOTOS)
    for photo in wrong:
        photo['page_identity']['latitude'] = 56.4
    monkeypatch.setattr(discovery, 'discover_photos', lambda *args: wrong)
    report = assembly.build_osint_report('https://search', '', PLACE)
    assert report['photos'] == []
    assert report['confirmed_items'] == []


@pytest.mark.parametrize('found', [True, False])
def test_cached_report_recovers_missing_map_gallery_with_cooldown(monkeypatch, found):
    stored = {
        'place_id': PLACE['id'], 'items': [], 'photos': [], 'search_completed_at': time(),
        'source_candidates': [{'url': f'https://example.org/{n}', 'title': 'Другой объект'}
                              for n in range(60)],
    }
    calls = []
    monkeypatch.setattr(repository, 'load_osint_report', lambda *args: deepcopy(stored))

    def save(engine, place_id, report):
        stored.clear()
        stored.update(deepcopy(report))
        return report

    monkeypatch.setattr(repository, 'save_osint_report', save)
    monkeypatch.setattr(discovery, 'discover_photos',
                        lambda *args: calls.append(args) or (deepcopy(PHOTOS) if found else []))
    monkeypatch.setattr(assembly, 'build_osint_report', lambda *a, **k: pytest.fail('Fresh report rebuilt'))
    for _ in range(2):
        report = cache.get_or_build_osint_report(None, 'https://search', '', PLACE)
        assert report['photos'] == (PHOTOS if found else [])
    assert len(calls) == 1
    assert calls[0][1] == ''  # Map lookup never adds text-search requests.
    assert stored['wikimapia_discovery_checked_at'] > 0
