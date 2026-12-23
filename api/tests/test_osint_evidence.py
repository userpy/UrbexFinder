import infrastructure.osint.search.ranking as _search_ranking
from concurrent.futures import Future, ThreadPoolExecutor
from copy import deepcopy
from threading import Event
from time import monotonic

import httpx
import pytest

import infrastructure.osint.sources.evidence as evidence
from infrastructure.osint.sources.identity import source_key, verify_source
from infrastructure.osint.search.scopes import DISCOVERY_SCOPES, evidence_url_allowed


PLACE = {'name': 'Лагерь Восток', 'latitude': 55.9, 'longitude': 36.8}


def candidates(count, *, offset=0):
    return [{'url': f'https://caves.ru/object/{i}', 'title': PLACE['name']}
            for i in range(offset, offset + count)]


def identity(url, **extra):
    return {'source_key': source_key(url), 'title': PLACE['name'],
            'latitude': PLACE['latitude'], 'longitude': PLACE['longitude'], **extra}


@pytest.fixture
def fetcher(monkeypatch):
    """Deterministic completions; exercise real batching and verification."""
    calls = []

    class ImmediatePool:
        def submit(self, function, url):
            future = Future()
            try:
                future.set_result(function(url))
            except Exception as exc:
                future.set_exception(exc)
            return future

    monkeypatch.setattr(evidence, '_EVIDENCE_POOL', ImmediatePool())

    def install(handler):
        def fetch(url):
            calls.append(url)
            return handler(url)
        monkeypatch.setattr(evidence, '_fetch', fetch)
        return calls

    return install


def test_next_batch_is_checked_when_first_four_do_not_confirm(fetcher):
    calls = fetcher(lambda url: None if int(url.rsplit('/', 1)[-1]) < 4 else identity(url))
    original = candidates(12)
    saved = deepcopy(original)
    rows = evidence.enrich_candidates(PLACE, original, [])
    assert len(calls) == 8
    assert sum(verify_source(PLACE, row).status == 'accepted' for row in rows) == 4
    assert original == saved


def test_enough_sources_stop_after_first_batch(fetcher):
    calls = fetcher(identity)
    evidence.enrich_candidates(PLACE, candidates(12), [])
    assert len(calls) == 4


def test_already_verified_sources_skip_unneeded_page_requests(fetcher):
    calls = fetcher(identity)
    accepted = [dict(row, page_identity=identity(row['url'])) for row in candidates(3)]
    evidence.enrich_candidates(PLACE, accepted + candidates(4, offset=3), [])
    assert calls == []


def test_shared_page_limit_and_deduplication_across_passes(fetcher):
    calls = fetcher(lambda url: None)
    budget = evidence.EvidenceBudget()
    evidence.enrich_candidates(PLACE, candidates(8), [], budget=budget)
    evidence.enrich_candidates(PLACE, candidates(20), [], budget=budget)
    assert len(calls) == len(set(calls)) == 12
    assert budget.remaining_pages == 0


def test_duplicates_get_one_fetch_and_shared_evidence(fetcher):
    calls = fetcher(identity)
    row = candidates(1)[0]
    duplicate = dict(row, url=row['url'] + '?utm_source=search')
    rows = evidence.enrich_candidates(PLACE, [row, duplicate], [])
    assert calls == [row['url']]
    assert all(verify_source(PLACE, row).status == 'accepted' for row in rows)


def test_failures_and_geo_conflicts_do_not_stop_later_candidates(fetcher):
    def fetch(url):
        index = int(url.rsplit('/', 1)[-1])
        if index < 2:
            raise httpx.ConnectError('offline')
        return identity(url, latitude=60) if index < 4 else identity(url)

    calls = fetcher(fetch)
    rows = evidence.enrich_candidates(PLACE, candidates(8), [])
    assert len(calls) == 8
    assert all(verify_source(PLACE, row).status != 'accepted' for row in rows[:4])
    assert all(verify_source(PLACE, row).status == 'accepted' for row in rows[4:])


def test_time_allowance_is_shared_between_passes(fetcher, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(evidence, 'monotonic', lambda: now[0])

    def fetch(url):
        now[0] += 1
        return None

    calls = fetcher(fetch)
    budget = evidence.EvidenceBudget(remaining_seconds=6)
    evidence.enrich_candidates(PLACE, candidates(4), [], budget=budget)
    assert budget.remaining_seconds == 2
    evidence.enrich_candidates(PLACE, candidates(8, offset=4), [], budget=budget)
    assert budget.remaining_seconds == 0
    evidence.enrich_candidates(PLACE, candidates(4, offset=12), [], budget=budget)
    assert len(calls) == 8


def test_expired_report_deadline_prevents_page_requests(fetcher, monkeypatch):
    calls = fetcher(identity)
    monkeypatch.setattr(evidence, 'monotonic', lambda: 100)
    evidence.enrich_candidates(PLACE, candidates(8), [], budget=evidence.EvidenceBudget(deadline=99))
    assert calls == []


def test_timeout_returns_without_waiting_for_running_fetch_or_mutating_rows(monkeypatch):
    release = Event()
    started = Event()
    pool = ThreadPoolExecutor(max_workers=1)

    def fetch(url):
        started.set()
        release.wait(2)
        return identity(url)

    monkeypatch.setattr(evidence, '_EVIDENCE_POOL', pool)
    monkeypatch.setattr(evidence, '_fetch', fetch)
    try:
        before = monotonic()
        rows = evidence.enrich_candidates(
            PLACE, candidates(4), [], budget=evidence.EvidenceBudget(remaining_seconds=0.05),
        )
        assert monotonic() - before < 1
        assert started.is_set()
        snapshot = deepcopy(rows)
    finally:
        release.set()
        pool.shutdown(wait=True, cancel_futures=True)
    assert rows == snapshot
    assert all('page_identity' not in row for row in rows)


def test_wikimapia_coordinate_checks_are_kept_even_with_enough_sources(fetcher):
    calls = fetcher(identity)
    place = dict(PLACE, name='Завод Северный ветер')
    rows = [{'url': f'https://wikimapia.org/{i}', 'title': place['name']} for i in range(3)]
    assert all(verify_source(place, row).status == 'accepted' for row in rows)
    enriched = evidence.enrich_candidates(place, rows, [])
    assert len(calls) == 3
    assert all('page_identity' in row for row in enriched)


def test_verified_wikimapia_source_without_comment_metadata_is_refetched(fetcher):
    url = 'https://wikimapia.org/123'
    place = dict(PLACE, name='Wikimapia test')
    old_identity = identity(
        url, title=place['name'],
        wikimapia_comments=[{'id': '1', 'text': 'Было здорово оказаться там.'}],
    )
    new_identity = dict(old_identity, wikimapia_comments=[{
        'id': '1', 'text': 'Было здорово оказаться там.', 'age': '5 years ago',
    }], wikimapia_comments_version=1)
    calls = fetcher(lambda _: new_identity)
    candidate = {
        'url': url, 'title': place['name'], 'page_identity': old_identity,
    }

    rows = evidence.enrich_candidates(place, [candidate], [])

    assert calls == [url]
    assert rows[0]['page_identity']['wikimapia_comments'] == new_identity['wikimapia_comments']


def test_coordinate_conflicts_resume_verification_of_remaining_candidates(fetcher):
    place = dict(PLACE, name='Завод Северный ветер')
    mandatory = [{'url': f'https://wikimapia.org/{i}', 'title': place['name']} for i in range(3)]
    extra = [dict(row, title='Неизвестный объект') for row in candidates(4)]
    calls = fetcher(lambda url: identity(
        url, title=place['name'], latitude=60 if 'wikimapia' in url else PLACE['latitude'],
    ))
    rows = evidence.enrich_candidates(place, mandatory + extra, [])
    assert len(calls) == 7
    assert all(verify_source(place, row).status == 'rejected' for row in rows[:3])
    assert all(verify_source(place, row).status == 'accepted' for row in rows[3:])


def test_listing_pages_do_not_satisfy_adaptive_threshold(fetcher):


    junk = [{'url': f'https://caves.ru/category/{i}', 'title': PLACE['name'],
             'page_identity': identity(f'https://caves.ru/category/{i}')} for i in range(3)]
    calls = fetcher(identity)
    rows = _search_ranking._enrich_search_results(
        PLACE, '', [tuple(junk + candidates(8))], [], [], budget=evidence.EvidenceBudget(),
    )
    assert len(calls) == 4
    assert all('/category/' not in url for url in calls)
    assert all(row in rows for row in junk)


@pytest.mark.parametrize('scope', DISCOVERY_SCOPES)
def test_discovery_scopes_allow_primary_page_verification(scope):
    assert evidence_url_allowed(f'https://{scope}/object/1')
    assert evidence_url_allowed(f'https://www.{scope}/object/1')


@pytest.mark.parametrize('url', [
    'http://127.0.0.1/private', 'https://caves.ru.evil.example/object',
    'https://user:pass@caves.ru/object', 'https://caves.ru:9000/object',
    'https://unknown.caves.ru/object', 'https://[broken', 'file:///etc/passwd',
    'https://yandex.ru/search', 'https://yandex.ru/maps-other',
    'https://yandex.ru/maps/../search', 'https://yandex.ru/maps/%2e%2e/search',
    'https://pikabu.ru/community/other',
])
def test_unapproved_urls_are_not_fetched(monkeypatch, url):
    monkeypatch.setattr(evidence.httpx, 'Client', lambda **kwargs: pytest.fail('Unexpected request'))
    assert not evidence_url_allowed(url)
    assert evidence._fetch(url) is None


@pytest.mark.parametrize('host', ['caves.ru', 'www.pastvu.com', 'urbexology.com'])
def test_new_catalogs_use_primary_page_parser(monkeypatch, host):
    url = f'https://{host}/object/primary-test'
    html = '''<script type="application/ld+json">{"@type":"Place","name":"Лагерь Восток",
    "geo":{"latitude":55.9,"longitude":36.8}}</script>'''
    real_client = httpx.Client
    transport = httpx.MockTransport(lambda request: httpx.Response(
        200, text=html, headers={'content-type': 'text/html'},
    ))
    monkeypatch.setattr(evidence.httpx, 'Client', lambda **kwargs: real_client(transport=transport, **kwargs))
    result = evidence._fetch(url)
    assert result['source_key'] == source_key(url)
    assert result['latitude'] == 55.9
    assert verify_source(PLACE, {'url': url, 'page_identity': result}).status == 'accepted'
