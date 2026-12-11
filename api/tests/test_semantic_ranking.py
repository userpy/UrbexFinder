import httpx
from concurrent.futures import Future

import infrastructure.osint.sources.evidence as osint_evidence
from infrastructure.search.semantic_ranking import rank_candidates
from infrastructure.osint.sources.identity import verify_source


class _Response:
    def __init__(self, scores):
        self._scores = scores

    def raise_for_status(self):
        return None

    def json(self):
        return {'scores': self._scores}


class _Client:
    scores = []

    def __init__(self, **_kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def post(self, _url, json):
        assert json['query']
        assert len(json['documents']) == len(self.scores)
        return _Response(self.scores)


def test_rank_candidates_uses_reranker_then_embedding_scores(monkeypatch):
    candidates = [
        {'title': 'First', 'url': 'https://example.test/first', 'snippet': 'one'},
        {'title': 'Second', 'url': 'https://example.test/second', 'snippet': 'two'},
    ]
    _Client.scores = [
        {'embedding_score': 0.9, 'reranker_score': 0.2},
        {'embedding_score': 0.4, 'reranker_score': 0.8},
    ]
    monkeypatch.setattr(httpx, 'Client', _Client)

    result = rank_candidates(
        'http://semantic:8100',
        {'name': 'Abandoned place', 'full_address': 'Moscow'},
        candidates,
    )

    assert [row['title'] for row in result] == ['Second', 'First']
    assert result[0]['reranker_score'] == 0.8
    assert result[1]['embedding_score'] == 0.9
    assert candidates[0] == {
        'title': 'First', 'url': 'https://example.test/first', 'snippet': 'one',
    }


def test_rank_candidates_falls_back_to_search_order_on_service_error(monkeypatch):
    class FailedClient(_Client):
        def post(self, *_args, **_kwargs):
            raise httpx.ConnectError('offline')

    monkeypatch.setattr(httpx, 'Client', FailedClient)
    candidates = [
        {'title': 'First', 'url': 'https://example.test/first'},
        {'title': 'Second', 'url': 'https://example.test/second'},
    ]

    assert rank_candidates('http://semantic:8100', {'name': 'Place'}, candidates) is candidates


def test_enrichment_fetch_order_uses_semantic_rank(monkeypatch):
    fetched = []

    class OrderedPool:
        def submit(self, function, url):
            future = Future()
            future.set_result(function(url))
            return future

    def fake_fetch(url):
        fetched.append(url)
        return None

    monkeypatch.setattr(osint_evidence, '_fetch', fake_fetch)
    monkeypatch.setattr(osint_evidence, '_EVIDENCE_POOL', OrderedPool())
    place = {'name': 'Unknown place'}
    candidates = [
        {'title': f'Candidate {index}', 'url': f'https://wikimapia.org/{index}',
         'reranker_score': score}
        for index, score in enumerate((0.2, 0.9, 0.4, 0.3))
    ]

    osint_evidence.enrich_candidates(place, candidates, [])

    assert fetched == [
        'https://wikimapia.org/1',
        'https://wikimapia.org/2',
        'https://wikimapia.org/3',
        'https://wikimapia.org/0',
    ]


def test_semantic_score_does_not_confirm_source_identity():
    place = {'name': 'Abandoned hospital', 'full_address': 'Moscow'}
    candidate = {
        'title': 'Abandoned hospital in Moscow',
        'url': 'https://example.test/hospital',
        'reranker_score': 1.0,
        'embedding_score': 1.0,
    }

    assert verify_source(place, candidate).status == 'unconfirmed'


def test_cpu_ranking_longer_than_three_seconds_reaches_report(monkeypatch):
    import json
    import threading
    import time
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from infrastructure.osint.report_runtime import ReportRuntime
    from infrastructure.osint.search import ranking

    class SlowRankingHandler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def do_POST(self):
            request = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            time.sleep(3.2)
            payload = json.dumps({'scores': [
                {'embedding_score': 0.8, 'reranker_score': 0.9}
                for _ in request['documents']
            ]}).encode()
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(payload)))
            self.end_headers()
            try:
                self.wfile.write(payload)
            except BrokenPipeError:
                pass  # A regressed timeout closes the client before this reply.

    server = ThreadingHTTPServer(('127.0.0.1', 0), SlowRankingHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(ranking._sources_filtering, '_is_junk_source', lambda row: False)
    monkeypatch.setattr(ranking._sources_evidence, 'enrich_candidates', lambda place, rows, refs, **kwargs: rows)
    try:
        runtime = ReportRuntime(seconds=10)
        candidates = [{'title': 'Old factory', 'url': 'https://example.test/factory'}]
        result = ranking._enrich_search_results(
            {'name': 'Old factory'}, f'http://127.0.0.1:{server.server_port}',
            [candidates], [], [], budget=None, runtime=runtime,
        )
        assert result[0]['reranker_score'] == 0.9
        assert runtime.stage_timings[0]['status'] == 'ok'
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
