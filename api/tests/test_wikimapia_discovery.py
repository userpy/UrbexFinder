from copy import deepcopy

import pytest

from domain.rules import DomainError
import infrastructure.osint.providers.wikimapia_discovery as discovery
from infrastructure.osint.photos.source_gallery import source_photos
from infrastructure.osint.providers.wikimapia_map import _parse_tile
from test_wikimapia_map import OGONEK_POINT, OGONEK_TILE, POOL_POINT, POOL_TILE


PLACE = {
    'id': 730, 'name': 'Детский оздоровительный лагерь «Сатурн»',
    'description': None, 'latitude': 55.656389, 'longitude': 38.133056,
    'full_address': 'Капустино, Московская область',
    'category': 'Заброшенные пионерские лагеря',
}
URL = 'https://wikimapia.org/9686676/ru/'
OGONEK = {
    'id': 42, 'name': 'Лагерь Огонёк',
    'latitude': OGONEK_POINT[0], 'longitude': OGONEK_POINT[1],
    'full_address': 'Алексино, Московская область',
}


def photo(url=URL, **identity):
    return {
        'engine': 'wikimapia', 'source_url': url, 'query': url,
        'image_url': 'https://photos.wikimapia.org/p/00/02/23/70/06_big.jpg',
        'page_identity': {
            'source_key': discovery.source_key(url), 'title': PLACE['name'],
            'latitude': 55.6565614, 'longitude': 38.1333008, **identity,
        },
    }


@pytest.fixture(autouse=True)
def reset_cache(monkeypatch):
    discovery._cache.clear()
    monkeypatch.setattr(discovery, 'nearby_places', lambda place: [])
    yield
    discovery._cache.clear()


def test_card_without_description_or_report_discovers_gallery_and_keeps_description(monkeypatch):
    searches, galleries = [], []
    def search(url, origin, query):
        searches.append((url, origin, query))
        return [{'url': URL, 'title': PLACE['name']}]
    monkeypatch.setattr(discovery, '_search', search)
    monkeypatch.setattr(discovery, 'wikimapia_photos_for_links',
                        lambda links, limit: galleries.append(links) or [photo()])
    place = deepcopy(PLACE)
    for _ in range(2):
        assert source_photos(place, search_url='http://search', origin='http://app') == [photo()]
    assert place == PLACE
    assert len(searches) == len(galleries) == 1
    assert searches[0][:2] == ('http://search', 'http://app')
    assert 'site:wikimapia.org' in searches[0][2]
    assert 'Капустино' in searches[0][2]


def test_distant_namesake_is_skipped_and_later_nearby_object_is_used(monkeypatch):
    distant = 'https://wikimapia.org/10477858/ru/'
    monkeypatch.setattr(discovery, '_search', lambda *a: [
        {'url': distant, 'title': PLACE['name']},
        {'url': URL, 'title': PLACE['name']},
    ])
    monkeypatch.setattr(discovery, 'wikimapia_photos_for_links', lambda links, limit: [
        photo(distant, latitude=54.8, longitude=39.8) if links[0]['url'] == distant else photo(),
    ])
    assert discovery.discover_photos(PLACE, 'http://search', '') == [photo()]


@pytest.mark.parametrize('broken_metadata', [False, True])
def test_ogonek_inside_outline_recovers_gallery_and_survives_cached_rechecks(monkeypatch, broken_metadata):
    import json
    from infrastructure.osint.reports.verification import _refilter_report

    row = _parse_tile(OGONEK_TILE, OGONEK_POINT)[0]
    identity = {'source_key': row['source_key']} if broken_metadata else {
        'source_key': row['source_key'],
        'title': 'Заброшенный пионерлагерь «Огонек» (Алексино)',
        'latitude': 55.9292742, 'longitude': 36.9656521,
    }
    images = [dict(photo(row['url']), image_url=f'https://photos.wikimapia.org/p/{path}_big.jpg',
                   page_identity=deepcopy(identity)) for path in ('00/03/10/91/37', '00/03/43/95/79')]
    monkeypatch.setattr(discovery, 'nearby_places', lambda place: [row])
    monkeypatch.setattr(discovery, 'wikimapia_photos_for_links', lambda *args: deepcopy(images))
    monkeypatch.setattr(discovery, '_search', lambda *args: pytest.fail('Map outline is sufficient'))
    original = deepcopy(OGONEK)
    photos = source_photos(OGONEK, search_url='http://search')
    assert OGONEK == original
    assert len(photos) == 2
    assert all(p['match_method'] == 'name_footprint' for p in photos)
    assert all(p['page_identity']['wikimapia_geometry'] == row['wikimapia_geometry'] for p in photos)
    report = {'items': [], 'photos': photos}
    for _ in range(3):
        report = _refilter_report(json.loads(json.dumps(report)), OGONEK)
        assert report['confirmed_total'] == 1
        assert report['photos_total'] == 2
        assert 'footprint' in report['verification']['sources'][0]['evidence']
    outside = dict(OGONEK, latitude=55.9279, longitude=36.9618)
    assert _refilter_report(report, outside)['photos'] == []


@pytest.mark.parametrize('changes', [
    {'title': 'Пионерский лагерь «Дружба»'},
    {'title': 'Завод «Огонек»'},
    {'latitude': 55.932},
    {'source_key': 'wikimapia.org:999'},
    {'address': 'Алексино, Тульская область'},
    {'wikimapia_geometry': {'source_key': 'wikimapia.org:999', 'polygon': []}},
])
def test_ogonek_outline_never_overrides_conflicting_page_evidence(monkeypatch, changes):
    row = _parse_tile(OGONEK_TILE, OGONEK_POINT)[0]
    image = photo(**dict(row, **changes))
    monkeypatch.setattr(discovery, 'nearby_places', lambda place: [row])
    monkeypatch.setattr(discovery, 'wikimapia_photos_for_links', lambda *args: [image])
    assert discovery.discover_photos(OGONEK, '', '') == []


def test_cached_outline_is_not_reused_for_point_outside_camp():
    from infrastructure.osint.reports.verification import _refilter_report

    row = _parse_tile(OGONEK_TILE, OGONEK_POINT)[0]
    image = photo(**row)
    outside = dict(OGONEK, latitude=55.9279, longitude=36.9618)
    assert _refilter_report({'photos': [image]}, outside)['photos'] == []


@pytest.mark.parametrize('identity', [
    {'latitude': None},
    {'source_key': 'wikimapia.org:999'},
    {'latitude': 55.658258, 'longitude': 38.131464},  # neighbouring camp
    {'title': 'Пионерский лагерь имени Лени Голикова'},
    {'title': 'Завод «Сатурн»'},
])
def test_search_title_cannot_override_primary_page_identity(monkeypatch, identity):
    monkeypatch.setattr(discovery, '_search', lambda *a: [{'url': URL, 'title': PLACE['name']}])
    monkeypatch.setattr(discovery, 'wikimapia_photos_for_links', lambda *a: [photo(**identity)])
    assert discovery.discover_photos(PLACE, 'http://search', '') == []


def test_unrelated_hosts_and_map_pages_are_not_fetched(monkeypatch):
    monkeypatch.setattr(discovery, '_search', lambda *a: [
        {'url': url, 'title': PLACE['name']} for url in (
            'https://wikimapia.org.evil.test/9686676',
            'https://wikimapia.org/street/9686676', 'https://example.com/camp',
        )
    ])
    monkeypatch.setattr(discovery, 'wikimapia_photos_for_links',
                        lambda *a: pytest.fail('Non-object page fetched'))
    assert discovery.discover_photos(PLACE, 'http://search', '') == []


@pytest.mark.parametrize('search_failure', [True, False])
def test_transient_search_or_gallery_failure_retries_after_short_cooldown(monkeypatch, search_failure):
    now = [100]
    calls = []
    monkeypatch.setattr(discovery, 'monotonic', lambda: now[0])
    def search(*args):
        calls.append(1)
        if search_failure and now[0] == 100:
            raise DomainError('Search unavailable', 502)
        return [{'url': URL, 'title': PLACE['name']}]
    monkeypatch.setattr(discovery, '_search', search)
    monkeypatch.setattr(discovery, 'wikimapia_photos_for_links',
                        lambda *a: [] if now[0] == 100 else [photo()])
    for _ in range(2):
        with pytest.raises(DomainError) as exc:
            discovery.discover_photos(PLACE, 'http://search', '')
        assert exc.value.status == 502
    attempts = len(discovery._search_queries(PLACE))
    assert calls == [1] * attempts
    now[0] += 31
    assert discovery.discover_photos(PLACE, 'http://search', '') == [photo()]
    assert calls == [1] * (attempts + 1)


def test_cached_photos_are_not_reused_after_coordinates_change(monkeypatch):
    monkeypatch.setattr(discovery, '_search', lambda *a: [{'url': URL, 'title': PLACE['name']}])
    monkeypatch.setattr(discovery, 'wikimapia_photos_for_links', lambda *a: [photo()])
    assert discovery.discover_photos(PLACE, 'http://search', '') == [photo()]
    assert discovery.discover_photos(dict(PLACE, latitude=56), 'http://search', '') == []


def test_no_search_without_configuration_name_or_coordinates(monkeypatch):
    monkeypatch.setattr(discovery, '_search', lambda *a: pytest.fail('Unexpected search'))
    assert discovery.discover_photos(PLACE, '', '') == []
    assert discovery.discover_photos(dict(PLACE, name=''), 'http://search', '') == []
    assert discovery.discover_photos(dict(PLACE, latitude=None), 'http://search', '') == []


def test_fallback_search_uses_name_and_coordinates_without_changing_description(monkeypatch):
    searches = []
    def search(url, origin, query):
        searches.append(query)
        return [] if len(searches) == 1 else [{'url': URL, 'title': 'Сатурн…'}]
    monkeypatch.setattr(discovery, '_search', search)
    fetched = []
    monkeypatch.setattr(discovery, 'wikimapia_photos_for_links',
                        lambda links, limit: fetched.extend(links) or [photo()])
    place = deepcopy(PLACE)
    assert source_photos(place, search_url='http://search') == [photo()]
    assert place == PLACE
    assert len(searches) == 2
    assert '55.65639 38.13306' in searches[1]
    assert len(fetched) == 1


def test_search_title_need_not_contain_every_word_when_page_confirms_identity(monkeypatch):
    monkeypatch.setattr(discovery, '_search', lambda *a: [{'url': URL, 'title': '- Wikimapia'}])
    monkeypatch.setattr(discovery, 'wikimapia_photos_for_links', lambda *a: [photo()])
    assert discovery.discover_photos(PLACE, 'http://search', '') == [photo()]


def test_sanatorium_brand_suffix_matches_map_object_within_coordinate_gate(monkeypatch):
    place = {
        'id': 116,
        'name': 'Санаторий "Отрадное" МЕДСИ',
        'latitude': 55.867128,
        'longitude': 37.305237,
        'full_address': 'Конная улица, Отрадное',
    }
    identity = {
        'source_key': 'wikimapia.org:7996932',
        'url': 'https://wikimapia.org/7996932/ru/',
        'title': 'Санаторий «Отрадное-1»',
        'latitude': 55.86760595,
        'longitude': 37.30553625,
    }
    monkeypatch.setattr(discovery, 'nearby_places', lambda _place: [identity])
    fetched = []
    def galleries(links, limit):
        fetched.extend(links)
        return [{
            'engine': 'wikimapia',
            'source_url': identity['url'],
            'query': identity['url'],
            'image_url': 'https://photos.wikimapia.org/p/00/02/04/83/74_big.jpg',
            'thumbnail_url': 'https://photos.wikimapia.org/p/00/02/04/83/74_75.jpg',
            'page_identity': dict(identity),
        }]
    monkeypatch.setattr(discovery, 'wikimapia_photos_for_links', galleries)
    photos = discovery.discover_photos(place, '', '')
    assert fetched == [{'url': identity['url']}]
    assert photos


def test_simplified_name_is_verified_against_page_and_coordinates(monkeypatch):
    place = dict(PLACE, name='Полузаброшенный узел связи', category='разное')
    image = photo(title='Узел связи')
    queries = []
    def search(url, origin, query):
        queries.append(query)
        return [] if 'Полузаброшенный' in query else [{'url': URL, 'title': 'Узел связи'}]
    monkeypatch.setattr(discovery, '_search', search)
    monkeypatch.setattr(discovery, 'wikimapia_photos_for_links', lambda *a: [image])
    assert discovery.discover_photos(place, 'http://search', '') == [image]
    assert any('узел связи' in q and 'Полузаброшенный' not in q for q in queries)


def test_failed_search_does_not_prevent_successful_fallback(monkeypatch):
    calls = []
    def search(*args):
        calls.append(args)
        if len(calls) == 1:
            raise DomainError('Temporarily unavailable', 502)
        return [{'url': URL, 'title': PLACE['name']}]
    monkeypatch.setattr(discovery, '_search', search)
    monkeypatch.setattr(discovery, 'wikimapia_photos_for_links', lambda *a: [photo()])
    assert discovery.discover_photos(PLACE, 'http://search', '') == [photo()]
    assert len(calls) == 2


def test_page_fetches_are_bounded_across_fallback_queries(monkeypatch):
    calls = []
    def search(*args):
        return [{'url': f'https://wikimapia.org/{i}', 'title': PLACE['name']}
                for i in range(100, 200)]
    def fetch(links, limit):
        calls.append(links[0]['url'])
        return [photo(links[0]['url'], latitude=54, longitude=30)]
    monkeypatch.setattr(discovery, '_search', search)
    monkeypatch.setattr(discovery, 'wikimapia_photos_for_links', fetch)
    assert discovery.discover_photos(PLACE, 'http://search', '') == []
    assert len(calls) <= 8
    assert len(calls) == len(set(calls))


@pytest.mark.parametrize('search_url', ['', 'http://search'])
def test_map_finds_gallery_by_name_and_coordinates_when_page_metadata_is_broken(monkeypatch, search_url):
    place = dict(PLACE, name='Полузаброшенный узел связи у РТЦ С-25', category='разное')
    title = 'Заброшенный радиотехнический центр зенитного ракетного комплекса С-25'
    row = dict(photo()['page_identity'], url=URL, title=title)
    broken = photo(title=' ', latitude=None, longitude=None)
    monkeypatch.setattr(discovery, 'nearby_places', lambda p: [row])
    monkeypatch.setattr(discovery, '_search', lambda *a: pytest.fail('Map match needs no web search'))
    monkeypatch.setattr(discovery, 'wikimapia_photos_for_links', lambda *a: [broken])
    original = deepcopy(place)
    result = source_photos(place, search_url=search_url)
    assert place == original
    assert len(result) == 1
    assert result[0]['image_url'] == broken['image_url']
    assert result[0]['page_identity']['title'] == title
    assert result[0]['match_method'] == 'name_coordinates'


@pytest.mark.parametrize('changes', [
    {'latitude': 54, 'longitude': 30}, {'title': 'Завод «Сатурн»'},
    {'latitude': 54, 'longitude': None},
    {'source_key': 'wikimapia.org:999'},
])
def test_map_metadata_never_overwrites_conflicting_page_evidence(monkeypatch, changes):
    row = dict(photo()['page_identity'], url=URL)
    monkeypatch.setattr(discovery, 'nearby_places', lambda p: [row])
    monkeypatch.setattr(discovery, '_search', lambda *a: [])
    monkeypatch.setattr(discovery, 'wikimapia_photos_for_links', lambda *a: [photo(**changes)])
    assert discovery.discover_photos(PLACE, 'http://search', '') == []


MIRNY = dict(PLACE, name='Территория бывшего пионерского лагеря «Мирный» от завода «Красный богатырь»',
             latitude=55.741111, longitude=36.131389)
MIRNY_URL = 'https://wikimapia.org/12083779/ru/'
MIRNY_IDENTITY = dict(source_key='wikimapia.org:12083779', title='Детский лагерь отдыха «Мирный»',
                      latitude=55.7412301, longitude=36.1314796)


@pytest.mark.parametrize('broken_metadata', [False, True])
def test_map_matches_camp_name_without_requiring_former_owner(monkeypatch, broken_metadata):
    row = dict(MIRNY_IDENTITY, url=MIRNY_URL)
    image = photo(MIRNY_URL, **MIRNY_IDENTITY)
    if broken_metadata:
        image['page_identity'] = {'source_key': row['source_key']}
    monkeypatch.setattr(discovery, 'nearby_places', lambda p: [row])
    monkeypatch.setattr(discovery, '_search', lambda *a: pytest.fail('Matched map object needs no search'))
    monkeypatch.setattr(discovery, 'wikimapia_photos_for_links', lambda *a: [image])
    place = deepcopy(MIRNY)
    result = source_photos(place, search_url='http://search')
    assert len(result) == 1
    assert result[0]['source_url'] == MIRNY_URL
    assert result[0]['match_method'] == 'name_coordinates'
    assert place == MIRNY


@pytest.mark.parametrize('changes', [
    {'title': 'Детский лагерь «Красный богатырь»'},
    {'title': 'Детский лагерь «Дружба»'},
    {'title': 'Завод «Мирный»'},
    {'title': 'Жилой комплекс «Мирный»'},
    {'title': 'Дом начальника лагеря'},
    {'latitude': 55.743},  # Namesake outside the 100 m search radius.
    {'latitude': None},
    {'address': 'Рыбушкино, Тульская область'},
])
def test_camp_short_name_never_overrides_identity_conflicts(changes):
    row = dict(MIRNY_IDENTITY, url=MIRNY_URL, **changes)
    assert not discovery._map_name_matches(MIRNY, row)


def test_childrens_health_town_is_matched_as_camp_by_name_and_coordinates(monkeypatch):
    place = dict(PLACE, name='Пионерский лагерь "Шошинский"', latitude=56.439019, longitude=35.560865)
    url = 'https://wikimapia.org/24186472/ru/'
    identity = dict(source_key=discovery.source_key(url),
                    title='Детский оздоровительный городок «Шошинский»',
                    latitude=56.4388737, longitude=35.5611132)
    image = photo(url, **identity)
    monkeypatch.setattr(discovery, 'nearby_places', lambda p: [dict(identity, url=url)])
    monkeypatch.setattr(discovery, 'wikimapia_photos_for_links', lambda *a: [image])
    monkeypatch.setattr(discovery, '_search', lambda *a: pytest.fail('Map already identified camp'))
    assert discovery.discover_photos(place, 'http://search', '')[0]['source_url'] == url


@pytest.mark.parametrize('title', ['Жилой городок «Шошинский»', 'Военный городок «Шошинский»',
                                  'Детский игровой городок «Шошинский»',
                                  'Детский оздоровительный городок «Другой»'])
def test_other_town_types_or_names_do_not_match_camp(title):
    place = dict(PLACE, name='Пионерский лагерь "Шошинский"', latitude=56.439019, longitude=35.560865)
    identity = dict(url=URL, source_key=discovery.source_key(URL), title=title,
                    latitude=56.4388737, longitude=35.5611132)
    assert not discovery._map_name_matches(place, identity)


POOL = {
    'id': 174, 'name': 'Заброшенный бассейн',
    'latitude': POOL_POINT[0], 'longitude': POOL_POINT[1],
    'category': 'Заброшенные усадьбы,дома отдыха,санатории',
    'full_address': 'Голубое, городской округ Солнечногорск, Московская область',
}


def test_unnamed_pool_gallery_matches_building_outline_and_survives_report_recheck(monkeypatch):
    from infrastructure.osint.reports.verification import _refilter_report

    row = _parse_tile(POOL_TILE, POOL_POINT)[0]
    # HTML has title/coordinates but only the map supplies the building outline.
    identity = {k: v for k, v in row.items() if k not in {'url', 'distance', 'wikimapia_geometry'}}
    identity['title'] = 'Крытый плавательный бассейн (Голубое)'
    image = photo(row['url'], **identity)
    monkeypatch.setattr(discovery, 'nearby_places', lambda p: [row])
    monkeypatch.setattr(discovery, 'wikimapia_photos_for_links', lambda *a: [image])
    monkeypatch.setattr(discovery, '_search', lambda *a: pytest.fail('Map identified the building'))
    original = deepcopy(POOL)
    photos = source_photos(POOL, search_url='http://search')
    assert len(photos) == 1
    assert photos[0]['page_identity']['wikimapia_geometry'] == row['wikimapia_geometry']
    assert photos[0]['match_method'] == 'type_footprint'
    report = {'photos': photos}
    for _ in range(3):
        report = _refilter_report(report, POOL)
        assert report['photos'] == photos
    assert POOL == original


@pytest.mark.parametrize('changes', [
    {'title': 'Стадион'}, {'title': 'Спортивный комплекс'},
    {'title': 'Насосная бассейна'}, {'title': 'Жилой комплекс «Бассейн»'},
    {'latitude': 55.983}, {'latitude': None},
    {'wikimapia_geometry': None},
    {'wikimapia_geometry': {'source_key': 'wikimapia.org:999',
                            'polygon': [[37, 55], [38, 55], [38, 56], [37, 56]]}},
    {'address': 'Голубое, Тульская область'},
])
def test_unnamed_pool_requires_same_building_evidence(changes):
    row = dict(_parse_tile(POOL_TILE, POOL_POINT)[0], **changes)
    assert not discovery._map_name_matches(POOL, row)


@pytest.mark.parametrize('changes', [
    {'name': 'Бассейн «Дельфин»'},
    {'name': 'Бассейн № 2'},
    {'latitude': 55.9815, 'longitude': 37.1156},  # Nearby, outside the building.
])
def test_pool_footprint_cannot_replace_a_distinctive_name_or_containment(changes):
    row = _parse_tile(POOL_TILE, POOL_POINT)[0]
    assert not discovery._map_name_matches(dict(POOL, **changes), row)


ISTRA = {
    'id': 924, 'name': 'Учебный центр "Истра"',
    'latitude': 55.966171, 'longitude': 36.855086,
    'full_address': 'Полевшина, муниципальный округ Истра, Московская область',
    'category': 'Заброшенные пионерские лагеря',
}
# Public object metadata and outline from Wikimapia, object 19921484.
ISTRA_TILE = '0302310100033|0|7\n19921484|2832|368533587,368573070,559635308,559670736|9|44740,74363,46534|!Учебно-оздоровительный центр «Истра»|1|}ijheAovzviBuIoFvM_TuIoI_~@_TuIwZwQwEaSfAaSnUu`AwEod@pkAdzAng@go@fz@z`B~Y\n'


def istra_gallery(row):
    return [dict(photo(row['url']),
                 image_url=f'https://photos.wikimapia.org/p/{path}_big.jpg',
                 thumbnail_url=f'https://photos.wikimapia.org/p/{path}_75.jpg',
                 page_identity={
                     'source_key': row['source_key'],
                     'title': 'Учебно-оздоровительный центр «Истра» (Полевшина)',
                     'latitude': 55.9653022, 'longitude': 36.8553328,
                 }) for path in ('00/03/43/96/15', '00/07/86/01/70',
                                 '00/07/86/01/71', '00/07/86/01/72')]


def test_istra_expanded_center_name_adds_wikimapia_to_existing_vk_gallery(monkeypatch):
    import json
    import infrastructure.osint.photos.source_gallery as galleries
    from infrastructure.osint.reports.verification import _refilter_report

    row = _parse_tile(ISTRA_TILE, discovery.coordinates(ISTRA))[0]
    assert 97 < row['distance'] < 100
    images = istra_gallery(row)
    vk = {'engine': 'vk', 'image_url': 'https://sun9.userapi.com/istra.jpg',
          'source_url': 'https://vk.com/album-97053640_272511484'}
    monkeypatch.setattr(galleries, '_linked_photos', lambda *args, **kwargs: [vk])
    monkeypatch.setattr(discovery, 'nearby_places', lambda place: [row])
    monkeypatch.setattr(discovery, 'wikimapia_photos_for_links', lambda *args: deepcopy(images))
    monkeypatch.setattr(discovery, '_search', lambda *args: pytest.fail('Map identifies the centre'))
    original = deepcopy(ISTRA)
    result = source_photos(ISTRA, search_url='http://search')
    assert vk in result
    wiki = [p for p in result if p['engine'] == 'wikimapia']
    assert len(wiki) == 4
    assert {p['image_url'] for p in wiki} == {p['image_url'] for p in images}
    report = {'photos': wiki}
    for _ in range(3):
        report = _refilter_report(json.loads(json.dumps(report)), ISTRA)
        assert report['photos_total'] == 4
        assert report['confirmed_total'] == 1
    assert ISTRA == original


@pytest.mark.parametrize('changes', [
    {'title': 'Учебно-оздоровительный центр «Волна» (Полевшина)'},
    {'title': 'Учебно-оздоровительный центр «Истра 2» (Полевшина)'},
    {'title': 'Оздоровительный центр «Истра» (Полевшина)'},
    {'title': 'Жилой комплекс «Истра» (Полевшина)'},
    {'title': 'Дом директора учебно-оздоровительного центра «Истра»'},
    {'latitude': 55.963},
    {'latitude': None},
    {'address': 'Полевшина, Тульская область'},
    {'source_key': 'wikimapia.org:999'},
])
def test_training_center_name_never_overrides_missing_or_conflicting_evidence(changes):
    row = _parse_tile(ISTRA_TILE, discovery.coordinates(ISTRA))[0]
    image = istra_gallery(row)[0]
    image['page_identity'].update(changes)
    assert discovery.verify_report({'photos': [image]}, ISTRA, [])['photos'] == []
