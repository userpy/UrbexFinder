import concurrent.futures as _concurrent_futures
import httpx as _httpx
import infrastructure.osint.limits as _limits
import infrastructure.osint.photos.collection as _photos_collection
import infrastructure.osint.providers.urban3p as _providers_urban3p
import infrastructure.osint.providers.vk as _providers_vk
import infrastructure.osint.providers.wikimapia_discovery as _wikimapia_discovery
import infrastructure.osint.reports.assembly as _reports_assembly
import infrastructure.osint.search.client as _search_client
import infrastructure.osint.search.queries as _search_queries
import infrastructure.osint.sources.evidence as _sources_evidence
import time as _time
import httpx
import pytest
from threading import Event

from domain.rules import DomainError

from infrastructure.osint.sources.identity import source_key
from infrastructure.osint.sources.evidence import enrich_candidates as real_enrich_candidates
from infrastructure.osint.report_runtime import ReportRuntime, report_events


PLACE = {
    'id': 1,
    'name': 'Завод Северный ветер',
    'aliases': ['Завод Полярная звезда'],
    'full_address': 'город Истра, Московская область',
    'latitude': 55.9,
    'longitude': 36.8,
}


def hit(path, title=PLACE['name']):
    return {'title': title, 'url': f'https://example.org/{path}', 'score': 1}


@pytest.fixture
def search_backend(monkeypatch):
    calls = []
    handler = lambda params: []

    def install(callback):
        nonlocal handler
        handler = callback
        return calls

    def get(url, *, params, **kwargs):
        calls.append(dict(params))
        return httpx.Response(200, json={'results': handler(params)}, request=httpx.Request('GET', url))

    _search_client.clear_search_cache()
    monkeypatch.setattr(_search_client, '_last_request', 0)
    monkeypatch.setattr(_search_client, '_REQUEST_SPACING', 0)
    monkeypatch.setattr(_httpx, 'get', get)
    monkeypatch.setattr(_sources_evidence, 'enrich_candidates', lambda place, rows, refs, **kwargs: rows)
    monkeypatch.setattr(_photos_collection, 'description_photos_for_links', lambda *args, **kwargs: [])
    monkeypatch.setattr(_providers_vk, 'vk_sources_for_links', lambda *args, **kwargs: [])
    monkeypatch.setattr(_wikimapia_discovery, 'discover_photos', lambda *args: [])
    monkeypatch.setattr(_sources_evidence, 'wikipedia_photos_for_sources', lambda *args, **kwargs: [])
    monkeypatch.setattr(_providers_urban3p, 'urban3p_photos_for_links', lambda *args, **kwargs: [])
    monkeypatch.setattr(_photos_collection, 'site_photos_for_links', lambda *args, **kwargs: [])
    yield install
    _search_client.clear_search_cache()


def build(place=PLACE):
    return _reports_assembly._build_osint_report('https://search.example', 'https://urbex.example', place)


@pytest.mark.parametrize('slow_stage', ['urban3p', 'site'])
def test_completed_gallery_survives_later_provider_timeout(search_backend, monkeypatch, slow_stage):
    place = {
        'id': 3331, 'name': 'Гостиница «Трудовые резервы»',
        'full_address': 'проезд Досфлота, Москва',
        'latitude': 55.8463, 'longitude': 37.4579,
    }
    source = {'title': place['name'], 'url': 'https://urban3p.ru/object707', 'score': 1}
    photo = {
        'title': place['name'], 'source_url': source['url'], 'query': source['url'],
        'image_url': 'https://img04.urban3p.ru/up/o/707/gallery/752471.jpg',
        'engine': 'urban3p', 'score': 12.5,
    }
    unrelated = dict(photo, source_url='https://urban3p.ru/object999',
                     query='https://urban3p.ru/object999', image_url='https://img04.urban3p.ru/other.jpg')
    search_backend(lambda p: [source] if p['categories'] == 'general' else [])
    release, finished, entered = Event(), Event(), Event()

    def blocked(*args, **kwargs):
        entered.set()
        release.wait(2)
        finished.set()
        return []

    monkeypatch.setattr(_photos_collection, 'description_photos_for_links',
                        lambda *args, **kwargs: [photo, unrelated] if slow_stage == 'urban3p' else [])
    monkeypatch.setattr(_providers_urban3p, 'urban3p_photos_for_links',
                        blocked if slow_stage == 'urban3p' else lambda *args, **kwargs: [photo, unrelated])
    monkeypatch.setattr(_photos_collection, 'site_photos_for_links', blocked)
    runtime = ReportRuntime(seconds=0.3)
    try:
        events = list(report_events(lambda runtime: _reports_assembly.build_osint_report(
            'https://search.example', '', place, runtime=runtime,
        ), runtime=runtime))
        assert entered.is_set()
        assert events[-1]['type'] == 'complete'
        report = events[-1]['report']
        assert report['partial'] is True
        assert report['photos_total'] == 1
        assert report['photos'] == [photo]
        assert any(event.get('phase') == 'photos' and event['report']['photos'] == [photo]
                   for event in events)
    finally:
        release.set()
        assert finished.wait(1)


def test_sufficient_verified_sources_stop_after_primary_search(search_backend):
    calls = search_backend(lambda p: [hit(str(i)) for i in range(3)] if p['categories'] == 'general' else [])
    report = build()
    general = [p for p in calls if p['categories'] == 'general']
    assert len(general) == 3
    assert all(p['pageno'] == 1 for p in general)
    assert all('Истра Московская область' in p['q'] for p in general)
    assert any('site:urban3p.ru' in p['q'] and 'site:swalker.ru' in p['q'] for p in general)
    assert all('Полярная звезда' not in p['q'] for p in general)
    assert any('Какой организации принадлежал' in p['q'] for p in general)
    assert report['search_diagnostics']['passes'] == 1
    assert report['search_diagnostics']['confirmed_after_first_pass'] == 3
    assert report['search_diagnostics']['expansion_reason'] == 'enough_sources'
    assert report['total'] == 3


def test_sparse_search_expands_alias_catalog_coordinates_and_second_page(search_backend, monkeypatch):
    initial, _ = _search_queries._search_passes(PLACE)
    fetched = []

    def enrich(place, rows, refs, **kwargs):
        fetched.extend(source_key(row['url']) for row in rows)
        return rows

    monkeypatch.setattr(_sources_evidence, 'enrich_candidates', enrich)

    def results(p):
        if p['categories'] == 'images':
            return []
        if p['pageno'] == 2:
            return [hit('first?utm_source=duplicate'), hit('second')]
        if p['q'] not in initial:
            return [hit('alias', title='Завод Полярная звезда')]
        return [hit('first')]

    calls = search_backend(results)
    report = build()
    details = report['search_diagnostics']['queries']
    expanded = [p for p in details if p['pass'] == 2]
    assert len(expanded) == 4
    assert any('Полярная звезда' in p['query'] for p in expanded)
    assert any('site:' in p['query'] and p['query'] not in initial for p in expanded)
    assert any('55.90000' in p['query'] for p in expanded)
    assert any(p['query'] == initial[0] and p['pageno'] == 2 for p in expanded)
    assert {row['url'] for row in report['items']} == {
        'https://example.org/first', 'https://example.org/second', 'https://example.org/alias',
    }
    assert fetched.count(source_key('https://example.org/first')) == 1
    assert report['search_diagnostics']['confirmed_after_first_pass'] == 1
    assert report['search_diagnostics']['passes'] == 2
    assert report['search_diagnostics']['requested'] == len(calls)
    assert len(report['queries']) == 7
    assert len(calls) == len(report['queries']) + len(report['image_queries'])


def test_organization_query_adds_dated_claim_even_with_sufficient_general_sources(search_backend):
    def results(params):
        if params['categories'] != 'general':
            return []
        if params['q'].startswith('Какой организации принадлежал'):
            return [dict(hit('history'), content='Ранее завод принадлежал министерству.',
                         publishedDate='2012-05-10T12:00:00Z')]
        return [hit(str(i)) for i in range(3)]

    search_backend(results)
    report = _reports_assembly.build_osint_report('https://search.example', '', PLACE)
    assert report['search_diagnostics']['passes'] == 1
    claims = report['place_facts']['organizations']
    assert len(claims) == 1
    assert claims[0]['source_url'] == 'https://example.org/history'
    assert claims[0]['source_date'] == '2012-05-10'
    assert claims[0]['relationship'] == 'former'


def test_unconfirmed_or_duplicate_sources_do_not_suppress_expansion(search_backend):
    def results(p):
        if p['categories'] == 'images':
            return []
        return [hit('first'), hit('first?utm_source=duplicate'),
                hit('unrelated1', 'Другая фабрика'), hit('unrelated2', 'Другая фабрика')]

    search_backend(results)
    report = build()
    assert report['search_diagnostics']['confirmed_after_first_pass'] == 1
    assert report['search_diagnostics']['passes'] == 2
    assert all(row['title'] == PLACE['name'] for row in report['items'])


def test_empty_results_expand_without_paginating_empty_queries(search_backend):
    calls = search_backend(lambda p: [])
    report = build()
    assert report['total'] == 0
    assert report['search_diagnostics']['passes'] == 2
    assert report['search_diagnostics']['successful'] == len(calls)
    assert all(p['pageno'] == 1 for p in calls)
    assert len(report['queries']) <= 7


def test_failed_expansion_preserves_first_pass_results(search_backend):
    initial, _ = _search_queries._search_passes(PLACE)

    def results(p):
        if p['categories'] == 'images':
            return []
        if p['q'] not in initial or p['pageno'] > 1:
            raise httpx.ConnectError('offline')
        return [hit('first')]

    search_backend(results)
    report = build()
    assert [row['url'] for row in report['items']] == ['https://example.org/first']
    assert report['search_diagnostics']['failed_or_timed_out'] == 4


def test_complete_search_outage_still_raises(search_backend):
    def offline(p):
        raise httpx.ConnectError('offline')

    search_backend(offline)
    with pytest.raises(DomainError):
        build()


def test_expansion_does_not_restart_expired_budget(search_backend, monkeypatch):
    calls = search_backend(lambda p: [hit('first')] if p['categories'] == 'general' else [])
    now = [100.0]
    monkeypatch.setattr(_time, 'monotonic', lambda: now[0])

    def enrich(place, rows, refs, **kwargs):
        now[0] += _limits._SEARCH_DEADLINE + 1
        return rows

    monkeypatch.setattr(_sources_evidence, 'enrich_candidates', enrich)
    report = build()
    assert report['search_diagnostics']['passes'] == 1
    assert report['search_diagnostics']['expansion_reason'] == 'budget_exhausted'
    assert len([p for p in calls if p['categories'] == 'general']) == 3
    assert report['total'] == 1


def test_second_pass_uses_only_remaining_time(search_backend, monkeypatch):
    search_backend(lambda p: [hit('first')] if p['categories'] == 'general' else [])
    now = [100.0]
    timeouts = []
    real_wait = _concurrent_futures.wait
    monkeypatch.setattr(_time, 'monotonic', lambda: now[0])

    def wait(futures, *, timeout):
        timeouts.append(timeout)
        return real_wait(futures, timeout=timeout)

    def enrich(place, rows, refs, **kwargs):
        now[0] += 5
        return rows

    monkeypatch.setattr(_concurrent_futures, 'wait', wait)
    monkeypatch.setattr(_sources_evidence, 'enrich_candidates', enrich)
    report = build()
    assert report['search_diagnostics']['passes'] == 2
    assert timeouts == [_limits._SEARCH_DEADLINE, _limits._SEARCH_DEADLINE - 5]


def test_expanded_sources_still_require_matching_geography(search_backend, monkeypatch):
    initial, _ = _search_queries._search_passes(PLACE)

    def results(p):
        if p['categories'] == 'images':
            return []
        return [hit('first' if p['q'] in initial and p['pageno'] == 1 else 'wrong-region')]

    def enrich(place, rows, refs, **kwargs):
        return [dict(row, page_identity={
            'source_key': source_key(row['url']),
            'latitude': 58 if row['url'].endswith('wrong-region') else PLACE['latitude'],
            'longitude': PLACE['longitude'],
        }) for row in rows]

    search_backend(results)
    monkeypatch.setattr(_sources_evidence, 'enrich_candidates', enrich)
    report = build()
    assert report['search_diagnostics']['passes'] == 2
    assert any(row['url'].endswith('wrong-region') for row in report['source_candidates'])
    assert [row['url'] for row in report['items']] == ['https://example.org/first']


def test_page_number_is_part_of_search_cache_key(search_backend):
    calls = search_backend(lambda p: [hit(f"page-{p['pageno']}")])
    first = _search_client._search('https://search.example', '', 'Завод', pageno=1)
    second = _search_client._search('https://search.example', '', 'Завод', pageno=2)
    assert first[0]['url'] != second[0]['url']
    assert _search_client._search('https://search.example', '', 'Завод', pageno=1) == first
    assert _search_client._search('https://search.example', '', 'Завод', pageno=2) == second
    assert [p['pageno'] for p in calls] == [1, 2]


def test_discovery_passes_share_the_page_verification_budget(search_backend, monkeypatch):
    import infrastructure.osint.sources.evidence as osint_evidence

    initial, _ = _search_queries._search_passes(PLACE)
    fetched = []

    def results(p):
        if p['categories'] == 'images':
            return []
        offset = 0 if p['q'] in initial and p['pageno'] == 1 else 8
        return [dict(hit(str(i), 'Неизвестный объект'), url=f'https://caves.ru/object/{i}')
                for i in range(offset, offset + 8)]

    search_backend(results)
    monkeypatch.setattr(_sources_evidence, 'enrich_candidates', real_enrich_candidates)
    monkeypatch.setattr(osint_evidence, '_fetch', lambda url: fetched.append(url))
    report = build()
    assert report['search_diagnostics']['passes'] == 2
    assert len(fetched) == len(set(fetched)) == 12
    assert any(url.endswith('/8') for url in fetched)
    assert report['total'] == 0


@pytest.mark.parametrize('place', [
    {'name': 'Завод Северный ветер'},
    {'region': 'Московская область', 'latitude': 55.9, 'longitude': 36.8},
    {'latitude': 55.9, 'longitude': 36.8},
])
def test_sparse_metadata_keeps_requests_bounded_and_unique(search_backend, place):
    calls = search_backend(lambda p: [])
    report = build({'id': 1, **place})
    keys = [(p['q'], p['categories'], p['pageno']) for p in calls]
    assert len(keys) == len(set(keys))
    assert 1 <= len(report['queries']) <= 7


def test_missing_metadata_still_rejects_search(search_backend):
    calls = search_backend(lambda p: [])
    with pytest.raises(DomainError):
        build({'id': 1})
    assert calls == []
