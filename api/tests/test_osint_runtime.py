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


def test_streaming_http_keeps_access_checks_and_json_compatibility():
    app = FastAPI()
    app.include_router(router)
    checked = []
    def place(place_id, actor):
        checked.append((place_id, actor))
        return {'id': place_id}
    app.dependency_overrides[context] = lambda: (
        SimpleNamespace(places=SimpleNamespace(place=place)),
        SimpleNamespace(throttle=lambda *args, **kwargs: None), None,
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
