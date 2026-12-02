"""Bounded report execution and progressive snapshots for HTTP consumers."""
from concurrent.futures import ThreadPoolExecutor, TimeoutError
from copy import deepcopy
from queue import Queue, Empty
from threading import BoundedSemaphore, Event
import logging
import time

from domain.rules import DomainError

REPORT_SECONDS = 26.0
_STAGES = ThreadPoolExecutor(max_workers=8, thread_name_prefix='osint-stage')
_STAGE_SLOTS = BoundedSemaphore(16)
_REPORTS = ThreadPoolExecutor(max_workers=4, thread_name_prefix='osint-report')
_REPORT_SLOTS = BoundedSemaphore(8)
_log = logging.getLogger(__name__)


class ReportRuntime:
    def __init__(self, seconds=REPORT_SECONDS, on_update=None):
        self.deadline = time.monotonic() + seconds
        self.cancelled = Event()
        self.on_update = on_update
        self.incomplete = set()

    @property
    def remaining(self):
        return 0.0 if self.cancelled.is_set() else max(0.0, self.deadline - time.monotonic())

    def run(self, stage, function, *args, default=None, max_seconds=None, **kwargs):
        timeout = self.remaining
        if max_seconds is not None:
            timeout = min(timeout, max_seconds)
        if timeout <= 0 or not _STAGE_SLOTS.acquire(blocking=False):
            self.incomplete.add(stage)
            return default
        try:
            # Late workers may update their own caches, never published snapshots.
            future = _STAGES.submit(function, *deepcopy(args), **deepcopy(kwargs))
        except Exception:
            _STAGE_SLOTS.release()
            raise
        future.add_done_callback(lambda _: _STAGE_SLOTS.release())
        try:
            return future.result(timeout=timeout)
        except TimeoutError:
            future.cancel()
        except Exception:
            _log.warning('OSINT stage failed: %s', stage, exc_info=True)
        self.incomplete.add(stage)
        return default

    def annotate(self, report):
        result = dict(report)
        if self.remaining <= 0:
            self.incomplete.add('deadline')
        if self.incomplete:
            result['partial'] = True
            result['incomplete_stages'] = sorted(self.incomplete)
        return result

    def publish(self, report, phase):
        if self.on_update and not self.cancelled.is_set():
            self.on_update({'type': 'report', 'phase': phase, 'report': deepcopy(self.annotate(report))})


def report_events(operation, *, runtime=None):
    """The outer deadline also covers DB calls and application postprocessing."""
    runtime = runtime or ReportRuntime()
    updates = Queue()
    runtime.on_update = updates.put
    if not _REPORT_SLOTS.acquire(blocking=False):
        yield {'type': 'error', 'status': 503, 'detail': 'Сервис отчётов занят. Повторите попытку позже.'}
        return

    def work():
        try:
            report = operation(runtime)
            updates.put({'type': 'complete', 'report': runtime.annotate(report)})
        except DomainError as exc:
            updates.put({'type': 'error', 'status': exc.status, 'detail': exc.message})
        except Exception:
            _log.exception('OSINT report failed')
            updates.put({'type': 'error', 'status': 502, 'detail': 'Не удалось загрузить отчёт. Повторите попытку позже.'})

    try:
        future = _REPORTS.submit(work)
    except Exception:
        _REPORT_SLOTS.release()
        raise
    future.add_done_callback(lambda _: _REPORT_SLOTS.release())
    latest = None
    phase = 'search'
    try:
        yield {'type': 'progress', 'phase': phase}
        while runtime.remaining > 0:
            try:
                event = updates.get(timeout=min(5, runtime.remaining))
            except Empty:
                continue
            if event['type'] == 'report':
                latest = event['report']
                phase = event['phase']
            yield event
            if event['type'] in {'complete', 'error'}:
                return
        # Drain snapshots completed right at the deadline, but do not wait longer.
        while not updates.empty():
            event = updates.get_nowait()
            if event['type'] == 'report':
                latest = event['report']
            elif event['type'] in {'complete', 'error'}:
                yield event
                return
        runtime.cancelled.set()
        runtime.incomplete.add('deadline')
        if latest is not None:
            yield {'type': 'complete', 'report': runtime.annotate(latest)}
        else:
            yield {'type': 'error', 'status': 504, 'detail': 'Поиск занял слишком много времени. Повторите попытку позже.'}
    finally:
        runtime.cancelled.set()
        future.cancel()
