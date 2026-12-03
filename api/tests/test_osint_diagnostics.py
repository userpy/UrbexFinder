import infrastructure.osint.reports.assembly as _reports_assembly
import infrastructure.osint.reports.verification as _reports_verification
from copy import deepcopy

import httpx

import infrastructure.osint.sources.evidence as evidence

from infrastructure.osint.reports.diagnostics import PipelineDiagnostics, with_verification_diagnostics
from infrastructure.osint.report_runtime import ReportRuntime
from test_osint_search_passes import search_backend, PLACE, hit


def test_retrieval_counts_canonical_duplicates_and_selection_across_passes():
    diagnostics = PipelineDiagnostics()
    diagnostics.retrieved([
        (hit('one'), hit('one?utm_source=test'), hit('two')),
    ], [(dict(image_url='https://img.example/a.jpg', source_url='https://example.org/one'),)],
        pass_number=1, elapsed_ms=10)
    diagnostics.retrieved([(hit('two'), hit('three'))], [], pass_number=2, elapsed_ms=20)
    diagnostics.selected([hit('one'), hit('two')])
    result = diagnostics.snapshot()['retrieval']
    assert result['text_hits'] == 5
    assert result['image_hits'] == 1
    assert result['source_hits'] == 6
    assert result['unique_sources'] == 3
    assert result['duplicates'] == 3
    assert result['selected_sources'] == 2
    assert result['not_selected'] == 1
    assert [row['elapsed_ms'] for row in result['passes']] == [10, 20]


def test_verification_reasons_and_missing_audits_are_counted_without_mutation():
    report = {
        'pipeline_diagnostics': {'retrieval': {'selected_source_keys': ['example.org:/one', 'example.org:/two']}},
        'verification': {'sources': [
            {'candidate': hit('one'), 'status': 'rejected', 'reasons': ['Другой регион', 'Другой регион']},
            {'candidate': hit('three'), 'status': 'unconfirmed', 'reasons': ['Нет координат']},
        ], 'photos': []},
    }
    original = deepcopy(report)
    result = with_verification_diagnostics(report)['pipeline_diagnostics']['verification']['sources']
    assert result['evaluated'] == 2
    assert result['rejected'] == result['unconfirmed'] == 1
    assert result['reasons']['rejected'] == {'Другой регион': 1}
    assert result['selected_not_evaluated'] == 1
    assert report == original


def test_full_report_contains_retrieval_and_verification_diagnostics(search_backend):
    search_backend(lambda p: [hit(str(i)) for i in range(3)] if p['categories'] == 'general' else [])
    report = _reports_assembly.build_osint_report('https://search.example', '', PLACE)
    diagnostics = report['pipeline_diagnostics']
    assert diagnostics['retrieval']['text_hits'] == 6
    assert diagnostics['retrieval']['unique_sources'] == 3
    assert diagnostics['retrieval']['duplicates'] == 3
    assert diagnostics['verification']['sources']['accepted'] == 3
    assert diagnostics['verification']['sources']['selected_not_evaluated'] == 0
    assert diagnostics['request']['elapsed_ms'] >= 0


def test_legacy_reports_do_not_invent_retrieval_counts():
    report = _reports_verification._verify_report({'items': [hit('one')]}, PLACE)
    assert 'retrieval' not in report['pipeline_diagnostics']
    assert report['pipeline_diagnostics']['verification']['sources']['accepted'] == 1


def test_page_diagnostics_distinguish_http_failure_and_cached_identity(monkeypatch):
    real_client = httpx.Client
    html = '<h1>Лагерь Восток</h1><article>История лагеря</article>'
    def handler(request):
        return httpx.Response(403) if request.url.path.endswith('blocked') else httpx.Response(
            200, text=html, headers={'content-type': 'text/html'},
        )
    monkeypatch.setattr(evidence.httpx, 'Client', lambda **kwargs: real_client(
        transport=httpx.MockTransport(handler), **kwargs,
    ))
    place = {'name': 'Лагерь Восток'}
    blocked = {'url': 'https://caves.ru/diagnostic-test-blocked', 'title': place['name']}
    allowed = {'url': 'https://caves.ru/diagnostic-test-allowed', 'title': place['name']}
    evidence._cache.clear()
    first = evidence.EvidenceBudget()
    evidence.enrich_candidates(place, [blocked, allowed], [], budget=first)
    by_key = {row['source_key']: row for row in first.page_events}
    failed = by_key['caves.ru:/diagnostic-test-blocked']
    assert failed['fetch']['http_status'] == 403
    assert failed['fetch']['error'] == 'http_status'
    second = evidence.EvidenceBudget()
    evidence.enrich_candidates(place, [allowed], [], budget=second)
    assert second.page_events[0]['fetch']['transport'] == 'cache'
    diagnostics = PipelineDiagnostics(page_events=first.page_events + second.page_events).snapshot()
    assert diagnostics['pages']['attempted'] == 3
    assert diagnostics['pages']['fetch_errors'] == diagnostics['pages']['cache_hits'] == 1
    evidence._cache.clear()


def test_runtime_timings_and_published_diagnostics_are_snapshots():
    events = []
    runtime = ReportRuntime(on_update=events.append)
    assert runtime.run('gallery', lambda: ['photo']) == ['photo']
    runtime.publish({'items': []}, 'sources')
    runtime.run('second', lambda: None)
    stages = events[0]['report']['pipeline_diagnostics']['request']['stages']
    assert len(stages) == 1 and stages[0]['stage'] == 'gallery'
    assert stages[0]['status'] == 'ok' and stages[0]['elapsed_ms'] >= 0
