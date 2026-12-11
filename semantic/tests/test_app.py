import asyncio
import threading
import unittest
from contextlib import asynccontextmanager
from unittest.mock import Mock, patch

import httpx

import app as semantic


PAYLOAD = {'query': 'factory', 'documents': ['first', 'second']}


def models():
    embedder, reranker = Mock(), Mock()
    embedder.encode.return_value = {'dense_vecs': [[1, 0], [0.8, 0.6], [0, 1]]}
    reranker.compute_score.return_value = [0.9, 0.2]
    return embedder, reranker


@asynccontextmanager
async def running_app(embedder=None, reranker=None):
    if embedder is None:
        embedder, reranker = models()
    app = semantic.create_app()
    with patch.object(semantic, 'load_models', return_value=(embedder, reranker)):
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://semantic') as client:
                yield app, client


class SemanticTests(unittest.IsolatedAsyncioTestCase):
    async def test_unloaded_service_and_validation(self):
        app = semantic.create_app()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://semantic') as client:
            self.assertEqual((await client.get('/health')).json(), {'status': 'loading'})
            self.assertEqual((await client.post('/rank', json=PAYLOAD)).status_code, 503)
            for payload in [
                {'query': '', 'documents': ['text']},
                {'query': 'q', 'documents': []},
                {'query': 'q', 'documents': [' ']},
                {'query': 'q', 'documents': ['x' * 2001]},
                {'query': 'q', 'documents': ['text'] * 33},
            ]:
                with self.subTest(payload=payload):
                    self.assertEqual((await client.post('/rank', json=payload)).status_code, 422)

    async def test_ranking_preserves_scores_and_single_document_shape(self):
        embedder, reranker = models()
        async with running_app(embedder, reranker) as (_, client):
            self.assertEqual((await client.get('/health')).json(), {'status': 'ok'})
            response = await client.post('/rank', json=PAYLOAD)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), {'scores': [
                {'embedding_score': 0.8, 'reranker_score': 0.9},
                {'embedding_score': 0.0, 'reranker_score': 0.2},
            ]})
            reranker.compute_score.assert_called_with(
                [['factory', 'first'], ['factory', 'second']], batch_size=8, normalize=True,
            )
            embedder.encode.return_value = {'dense_vecs': [[1, 0], [0.8, 0.6]]}
            reranker.compute_score.return_value = 0.9
            response = await client.post('/rank', json={'query': 'factory', 'documents': ['first']})
            self.assertEqual(response.json(), {'scores': [{'embedding_score': 0.8, 'reranker_score': 0.9}]})

    async def test_loading_runs_off_event_loop_and_releases_resources(self):
        loop_thread = threading.get_ident()
        started, release = threading.Event(), threading.Event()
        app = semantic.create_app()
        worker_threads = []

        def load():
            worker_threads.append(threading.get_ident())
            started.set()
            release.wait(5)
            return models()

        with patch.object(semantic, 'load_models', side_effect=load):
            lifespan = app.router.lifespan_context(app)
            startup = asyncio.create_task(lifespan.__aenter__())
            try:
                self.assertTrue(await asyncio.to_thread(started.wait, 5))
                self.assertFalse(startup.done(), 'Loading blocked the event loop')
                self.assertFalse(app.state.ready)
                self.assertNotEqual(worker_threads, [loop_thread])
            finally:
                release.set()
                await startup
                await lifespan.__aexit__(None, None, None)
        self.assertFalse(app.state.ready)
        self.assertFalse(hasattr(app.state, 'executor'))
        self.assertFalse(hasattr(app.state, 'embedder'))

    async def test_health_remains_responsive_and_inference_is_serialized(self):
        started, release = threading.Event(), threading.Event()
        embedder, reranker = models()
        encoded = embedder.encode.return_value
        calls = []

        def encode(*args, **kwargs):
            calls.append(threading.get_ident())
            started.set()
            release.wait(5)
            return encoded

        embedder.encode.side_effect = encode
        async with running_app(embedder, reranker) as (_, client):
            tasks = [asyncio.create_task(client.post('/rank', json=PAYLOAD)) for _ in range(3)]
            try:
                self.assertTrue(await asyncio.to_thread(started.wait, 5))
                self.assertEqual((await client.get('/health')).json(), {'status': 'ok'})
                self.assertEqual(len(calls), 1)
                self.assertTrue(all(not task.done() for task in tasks))
            finally:
                release.set()
                responses = await asyncio.gather(*tasks)
            self.assertTrue(all(response.status_code == 200 for response in responses))
            self.assertEqual(len(calls), 3)
            self.assertEqual(len(set(calls)), 1)
            self.assertNotEqual(calls[0], threading.get_ident())

    async def test_cancelled_running_request_does_not_allow_parallel_model_access(self):
        started, release = threading.Event(), threading.Event()
        embedder, reranker = models()
        encoded = embedder.encode.return_value
        calls = []

        def encode(*args, **kwargs):
            calls.append(1)
            started.set()
            release.wait(5)
            return encoded

        embedder.encode.side_effect = encode
        async with running_app(embedder, reranker) as (_, client):
            first = asyncio.create_task(client.post('/rank', json=PAYLOAD))
            second = None
            try:
                self.assertTrue(await asyncio.to_thread(started.wait, 5))
                first.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await first
                second = asyncio.create_task(client.post('/rank', json=PAYLOAD))
                await asyncio.sleep(0)
                self.assertEqual((await client.get('/health')).status_code, 200)
                self.assertEqual(len(calls), 1)
                self.assertFalse(second.done())
            finally:
                release.set()
                await asyncio.gather(first, *([second] if second else []), return_exceptions=True)
            self.assertEqual(second.result().status_code, 200)
            self.assertEqual(len(calls), 2)

    async def test_inference_errors_keep_worker_available(self):
        embedder, reranker = models()
        async with running_app(embedder, reranker) as (_, client):
            for error in (KeyError('key'), TypeError('type'), ValueError('value'), RuntimeError('runtime')):
                with self.subTest(error=type(error)):
                    embedder.encode.side_effect = error
                    response = await client.post('/rank', json=PAYLOAD)
                    self.assertEqual(response.status_code, 500)
                    self.assertEqual(response.json(), {'detail': 'Semantic ranking failed'})
            embedder.encode.side_effect = None
            self.assertEqual((await client.post('/rank', json=PAYLOAD)).status_code, 200)
            reranker.compute_score.return_value = [0.9]
            self.assertEqual((await client.post('/rank', json=PAYLOAD)).status_code, 500)

    async def test_startup_failure_cleans_up_executor(self):
        app = semantic.create_app()
        with patch.object(semantic, 'load_models', side_effect=RuntimeError('load failed')):
            with self.assertRaisesRegex(RuntimeError, 'load failed'):
                async with app.router.lifespan_context(app):
                    self.fail('Startup should fail')
        self.assertFalse(app.state.ready)
        self.assertFalse(hasattr(app.state, 'executor'))

    async def test_shutdown_waits_for_running_inference_and_cancels_queue(self):
        started, release, shutdown_started = threading.Event(), threading.Event(), threading.Event()
        embedder, reranker = models()
        encoded = embedder.encode.return_value

        def encode(*args, **kwargs):
            started.set()
            release.wait(5)
            return encoded

        embedder.encode.side_effect = encode
        lifecycle = running_app(embedder, reranker)
        app, client = await lifecycle.__aenter__()
        first = asyncio.create_task(client.post('/rank', json=PAYLOAD))
        queued = closing = None
        original_shutdown = app.state.executor.shutdown

        def shutdown(**kwargs):
            shutdown_started.set()
            return original_shutdown(**kwargs)

        try:
            self.assertTrue(await asyncio.to_thread(started.wait, 5))
            first.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await first
            queued = asyncio.create_task(client.post('/rank', json=PAYLOAD))
            await asyncio.sleep(0)
            with patch.object(app.state.executor, 'shutdown', side_effect=shutdown):
                closing = asyncio.create_task(lifecycle.__aexit__(None, None, None))
                self.assertTrue(await asyncio.to_thread(shutdown_started.wait, 5))
                self.assertFalse(app.state.ready)
                self.assertFalse(closing.done(), 'Shutdown blocked the event loop')
                with self.assertRaises(asyncio.CancelledError):
                    await queued
        finally:
            release.set()
            await asyncio.gather(first, *([queued] if queued else []), return_exceptions=True)
            if closing is not None:
                await closing
            else:
                await lifecycle.__aexit__(None, None, None)
        self.assertEqual(embedder.encode.call_count, 1)
        self.assertFalse(hasattr(app.state, 'embedder'))
