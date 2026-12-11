from unittest.mock import AsyncMock
import infrastructure.osint.photos.collection as _photos_collection
import infrastructure.osint.providers.vk as _providers_vk
import infrastructure.osint.reports.assembly as _reports_assembly
import infrastructure.osint.reports.cache as _reports_cache
import infrastructure.osint.reports.repository as _reports_repository
import infrastructure.osint.search.client as _search_client
from copy import deepcopy
from threading import Event
from time import monotonic
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from domain.rules import DomainError

from infrastructure.osint.report_runtime import ReportRuntime, report_events
from presentation.http import router, context


def test_slow_stage_uses_remaining_budget_and_keeps_inputs_unchanged():
    release = Event()
    finished = Event()
    data = {'items': ['original']}

    def slow(value):
        release.wait(2)
        value['items'].append('late')
        finished.set()
        return value

    runtime = ReportRuntime(seconds=0.05)
    started = monotonic()
    try:
        assert runtime.run('gallery', slow, data, default=[]) == []
        assert monotonic() - started < 0.5
        assert runtime.run('next', lambda: pytest.fail('Expired stage ran'), default=[]) == []
    finally:
        release.set()
        assert finished.wait(1)
    assert data == {'items': ['original']}
    assert runtime.annotate({})['partial'] is True


def test_outer_deadline_returns_last_snapshot_even_if_operation_blocks():
    release = Event()
    finished = Event()
    runtime = ReportRuntime(seconds=0.06)

    def operation(runtime):
        runtime.publish({'items': [{'title': 'Источник'}], 'total': 1}, 'sources')
        release.wait(2)
        finished.set()
        return {'items': [], 'total': 0}

    try:
        started = monotonic()
        events = list(report_events(operation, runtime=runtime))
        assert monotonic() - started < 0.5
        assert events[-1]['type'] == 'complete'
        assert events[-1]['report']['total'] == 1
        assert events[-1]['report']['partial'] is True
        assert runtime.cancelled.is_set()
    finally:
        release.set()
        assert finished.wait(1)


def test_outer_timeout_without_data_returns_error():
    release = Event()
    try:
        events = list(report_events(lambda runtime: release.wait(1), runtime=ReportRuntime(seconds=0.03)))
        assert events[-1]['type'] == 'error'
        assert events[-1]['status'] == 504
    finally:
        release.set()


def test_closing_stream_cancels_runtime():
    release = Event()
    runtime = ReportRuntime(seconds=1)
    stream = report_events(lambda runtime: release.wait(1), runtime=runtime)
    try:
        assert next(stream)['type'] == 'progress'
        stream.close()
        assert runtime.cancelled.is_set()
    finally:
        release.set()


def test_error_event_preserves_previously_published_report():
    def operation(runtime):
        runtime.publish({'items': ['saved'], 'cached': True}, 'cached')
        raise DomainError('Источник недоступен', 502)
    events = list(report_events(operation))
    assert events[1]['report']['items'] == ['saved']
    assert events[-1] == {'type': 'error', 'status': 502, 'detail': 'Источник недоступен'}


def test_sources_are_published_before_description_photos(monkeypatch):
    stages = []
    monkeypatch.setattr(_providers_vk, 'vk_sources_for_links', lambda *args, **kwargs: [])
    monkeypatch.setattr(_photos_collection, 'description_photos_for_links',
                        lambda *args, **kwargs: stages.append('gallery') or [])
    runtime = ReportRuntime(on_update=lambda event: stages.append(event['phase']))
    report = _reports_assembly.build_osint_report('', '', {
        'id': 1, 'name': 'Завод Северный ветер', 'description': 'https://urban3p.ru/object1',
    }, runtime=runtime)
    assert stages == ['sources', 'gallery']
    assert report['total'] == 1


def test_refresh_publishes_saved_report_before_rebuilding_and_does_not_save_failure(monkeypatch):
    stored = {'items': [], 'photos': [], 'place_id': 1, 'cached': True}
    events = []
    monkeypatch.setattr(_reports_repository, 'load_osint_report', lambda *args: deepcopy(stored))
    def build(*args, **kwargs):
        assert events and events[0]['phase'] == 'cached'
        raise DomainError('offline', 502)
    monkeypatch.setattr(_reports_assembly, 'build_osint_report', build)
    monkeypatch.setattr(_reports_repository, 'save_osint_report', lambda *args: pytest.fail('Failed refresh persisted'))
    with pytest.raises(DomainError):
        _reports_cache.get_or_build_osint_report(None, 'https://search', '', {'id': 1},
                                          refresh=True, runtime=ReportRuntime(on_update=events.append))


def test_partial_reports_have_shorter_cache_lifetime():
    assert _reports_repository._report_is_stale({'partial': True, 'search_completed_at': 100}, now=401)
    assert not _reports_repository._report_is_stale({'search_completed_at': 100}, now=401)


@pytest.mark.parametrize('outcome', ['timeout', 'partial', 'complete', 'conflict'])
def test_refresh_keeps_verified_saved_photos_until_gallery_finishes(monkeypatch, outcome):
    place = {'id': 3331, 'name': 'Гостиница «Трудовые резервы»',
             'latitude': 55.8463, 'longitude': 37.4579}
    source = {'title': place['name'], 'url': 'https://urban3p.ru/object707', 'score': 1}
    photo = {'title': place['name'], 'source_url': source['url'], 'query': source['url'],
             'image_url': 'https://img04.urban3p.ru/up/o/707/gallery/752471.jpg',
             'engine': 'urban3p', 'score': 12.5}
    stored = {'place_id': place['id'], 'items': [source], 'photos': [photo]}
    saved = []
    release, finished = Event(), Event()
    monkeypatch.setattr(_reports_repository, 'load_osint_report', lambda *args: deepcopy(stored))
    monkeypatch.setattr(_reports_repository, 'save_osint_report',
                        lambda engine, place_id, report: saved.append(deepcopy(report)) or report)

    def build(*args, runtime, **kwargs):
        items = []
        if outcome == 'conflict':
            items = [dict(source, page_identity={
                'source_key': 'urban3p.ru:707', 'title': place['name'],
                'latitude': 59.9, 'longitude': 30.3,
            })]
        report = {'place_id': place['id'], 'items': items, 'photos': [], 'photos_total': 0}
        runtime.publish(report, 'sources')
        if outcome == 'timeout':
            release.wait(2)
            finished.set()
        if outcome != 'complete':
            runtime.incomplete.add('site_photos')
        return report

    monkeypatch.setattr(_reports_assembly, 'build_osint_report', build)
    try:
        events = list(report_events(lambda runtime: _reports_cache.get_or_build_osint_report(
            None, 'https://search', '', place, refresh=True, runtime=runtime,
        ), runtime=ReportRuntime(seconds=0.15)))
        assert events[-1]['type'] == 'complete'
        report = events[-1]['report']
        assert report['photos'] == ([] if outcome == 'conflict' else [photo])
        if outcome == 'partial':
            assert saved[-1]['photos'] == [photo]
        elif outcome == 'timeout':
            assert not saved
        if outcome != 'complete':
            assert report['partial'] is True
    finally:
        release.set()
        if outcome == 'timeout':
            assert finished.wait(1)


@pytest.mark.parametrize('with_photo', [False, True])
@pytest.mark.parametrize('refresh', [False, True])
def test_lastochka_refresh_keeps_urban3p_when_search_only_rediscovers_wikimapia(
    monkeypatch, with_photo, refresh,
):
    # Synthetic catalog URLs: the regression is replacement of an already
    # verified source when the new search happens to return another catalog.
    place = {'id': 3227, 'name': 'Бывший п/л «Ласточка»',
             'latitude': 55.8321, 'longitude': 37.2135,
             'full_address': 'городской округ Красногорск, Московская область'}
    urban = {'title': 'Пионерский лагерь «Ласточка»', 'url': 'https://urban3p.ru/object123'}
    wiki = {'title': place['name'], 'url': 'https://wikimapia.org/123/ru/'}
    photo = {'title': urban['title'], 'source_url': urban['url'], 'query': urban['url'],
             'image_url': 'https://img04.urban3p.ru/up/o/123/gallery/1.jpg', 'engine': 'urban3p'}
    stored = {'place_id': place['id'], 'items': [urban], 'photos': [photo] if with_photo else []}
    persisted, events = [], []
    monkeypatch.setattr(_reports_repository, 'load_osint_report', lambda *args: deepcopy(stored))
    monkeypatch.setattr(_reports_repository, 'save_osint_report',
                        lambda engine, place_id, report: persisted.append(deepcopy(report)) or report)

    def build(*args, runtime, **kwargs):
        report = {'place_id': place['id'], 'items': [wiki], 'photos': []}
        runtime.publish(report, 'sources')
        return report

    monkeypatch.setattr(_reports_assembly, 'build_osint_report', build)
    result = _reports_cache.get_or_build_osint_report(
        None, 'https://search', '', place, refresh=refresh,
        runtime=ReportRuntime(on_update=events.append),
    )
    for report in [*(event['report'] for event in events), result, persisted[-1]]:
        assert urban['url'] in {item['url'] for item in report['items']}
        assert report['photos'] == stored['photos']
    assert result['confirmed_total'] == 2
    assert wiki['url'] in {item['url'] for item in result['items']}
    assert stored['items'] == [urban]


@pytest.mark.parametrize('refresh', [False, True])
@pytest.mark.parametrize('with_photo', [False, True])
def test_completed_source_rejection_supersedes_saved_report(monkeypatch, refresh, with_photo):
    from infrastructure.osint.reports.verification import _verify_report

    place = {'id': 3227, 'name': 'Бывший п/л «Ласточка»',
             'latitude': 55.8321, 'longitude': 37.2135}
    urban = {'title': 'Пионерский лагерь «Ласточка»', 'url': 'https://urban3p.ru/object123'}
    photo = {'title': urban['title'], 'source_url': urban['url'], 'query': urban['url'],
             'image_url': 'https://img04.urban3p.ru/up/o/123/gallery/1.jpg', 'engine': 'urban3p'}
    stored = {'items': [urban], 'photos': [photo] if with_photo else []}
    rejected = _verify_report({'items': [dict(urban, page_identity={
        'source_key': 'urban3p.ru:123', 'title': urban['title'],
        'latitude': 55.020888, 'longitude': 37.349010,  # Another Ласточка.
    })]}, place)
    assert rejected['items'] == []
    monkeypatch.setattr(_reports_repository, 'load_osint_report', lambda *args: deepcopy(stored))
    persisted = []
    monkeypatch.setattr(_reports_repository, 'save_osint_report',
                        lambda engine, place_id, report: persisted.append(report) or report)
    monkeypatch.setattr(_reports_assembly, 'build_osint_report', lambda *args, **kwargs: rejected)
    report = _reports_cache.get_or_build_osint_report(None, 'https://search', '', place, refresh=refresh)
    assert report['items'] == report['photos'] == []
    assert persisted[-1]['verification']['sources'][0]['status'] == 'rejected'


def test_streaming_http_keeps_access_checks_and_json_compatibility():
    app = FastAPI()
    app.include_router(router)
    checked = []
    def place(place_id, actor):
        checked.append((place_id, actor))
        return {'id': place_id}
    app.dependency_overrides[context] = lambda: (
        SimpleNamespace(places=SimpleNamespace(place=AsyncMock(side_effect=place))),
        SimpleNamespace(throttle=AsyncMock(return_value=None)), None,
    )
    app.state.osint_report = lambda place, refresh: {'place_id': place['id'], 'total': 0}
    app.state.osint_report_events = lambda place, refresh: iter([
        {'type': 'report', 'phase': 'sources', 'report': {'place_id': place['id'], 'total': 1}},
        {'type': 'complete', 'report': {'place_id': place['id'], 'total': 1, 'photos_total': 2}},
    ])
    with TestClient(app) as client:
        assert client.get('/api/places/1/osint-report').json()['total'] == 0
        response = client.get('/api/places/1/osint-report', headers={'Accept': 'application/x-ndjson'})
        assert response.headers['content-type'].startswith('application/x-ndjson')
        assert response.headers['x-accel-buffering'] == 'no'
        assert len(response.text.splitlines()) == 2
    assert checked == [(1, None), (1, None)]


def test_no_search_requests_are_scheduled_after_deadline(monkeypatch):
    monkeypatch.setattr(_search_client._SEARCH_POOL, 'submit', lambda *args: pytest.fail('Expired search scheduled'))
    general, images, diagnostics = _search_client._search_many('', '', ['q'], ['image'], timeout=0)
    assert general == [()] and images == [()]
    assert diagnostics['successful'] == 0
