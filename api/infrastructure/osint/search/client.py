"""SearXNG transport, shared rate limiting, response cache and concurrent requests."""

import collections as _collections
import concurrent.futures as _concurrent_futures
import domain.rules as _domain_rules
import httpx as _httpx
import infrastructure.osint.limits as _limits
import logging as _logging
import threading as _threading
import time as _time


_log = _logging.getLogger(__name__)
_lock = _threading.Lock()  # protects cache and the shared rate limiter only
_last_request = 0.0
_SEARCH_POOL = _concurrent_futures.ThreadPoolExecutor(max_workers=4, thread_name_prefix='urbex-searxng')
_REQUEST_SPACING = 0.25
_CACHE_SIZE = 256
_SEARCH_CACHE_TTL_SECONDS = 15 * 60
_search_cache: _collections.OrderedDict[tuple[str, str, str, str, int], tuple[float, tuple[dict, ...]]] = _collections.OrderedDict()


def _http_url(value: object) -> str | None:
    text = str(value or '').strip()
    if text.startswith(('http://', 'https://')):
        return text[:2000]
    return None


def _engines_for(category: str) -> str:
    # Keep aligned with searxng/settings.yml; use regular Google, not CSE.
    if category == 'images':
        return 'bing images,google images,yandex images'
    return 'bing,wikipedia,google,yandex'


def _cache_get(key: tuple[str, str, str, str, int]) -> tuple[dict, ...] | None:
    now = _time.monotonic()
    with _lock:
        entry = _search_cache.get(key)
        if entry is None:
            return None
        expires_at, value = entry
        if expires_at <= now:
            del _search_cache[key]
            return None
        _search_cache.move_to_end(key)
        return value


def _cache_put(key: tuple[str, str, str, str, int], value: tuple[dict, ...]) -> None:
    # Cache positive results only: a transient empty SearXNG response is not evidence.
    if not value:
        return
    with _lock:
        _search_cache[key] = (_time.monotonic() + _SEARCH_CACHE_TTL_SECONDS, value)
        _search_cache.move_to_end(key)
        while len(_search_cache) > _CACHE_SIZE:
            _search_cache.popitem(last=False)


def clear_search_cache() -> None:
    with _lock:
        _search_cache.clear()


def _search(url: str, origin: str, query: str, category: str = 'general',
            pageno: int = 1) -> tuple[dict, ...]:
    global _last_request
    cache_key = (url, origin, query, category, pageno)
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    # Reserve a start time while locked; NEVER sleep or perform I/O under this lock.
    # Allows concurrent searches while limiting bursts against our SearXNG instance.
    timeout = 15.0 if category == 'images' else 12.0
    with _lock:
        scheduled = max(_time.monotonic(), _last_request + _REQUEST_SPACING)
        _last_request = scheduled
    pause = scheduled - _time.monotonic()
    if pause > 0:
        _time.sleep(pause)
    try:
        response = _httpx.get(
            url.rstrip('/') + '/search',
            params={
                'q': query,
                'format': 'json',
                'language': 'ru',
                'categories': category,
                'engines': _engines_for(category),
                'pageno': pageno,
            },
            headers={'User-Agent': f'UrbexFinder/1.0 ({origin})'},
            timeout=timeout,
            follow_redirects=False,
        )
        response.raise_for_status()
        payload = response.json()
    except (_httpx.HTTPError, ValueError) as exc:
        raise _domain_rules.DomainError('Не удалось получить данные из открытых источников. Повторите попытку позже.', 502) from exc
    results = payload.get('results') if isinstance(payload, dict) else None
    if not isinstance(results, list):
        return ()
    parsed = _parse_images(results, query) if category == 'images' else _parse_general(results, query)
    _cache_put(cache_key, parsed)
    return parsed


def _search_soft(url: str, origin: str, query: str, category: str) -> tuple[dict, ...]:
    try:
        return _search(url, origin, query, category)
    except _domain_rules.DomainError:
        _log.warning('OSINT %s search failed for %r', category, query)
        return ()


def _search_capture(url: str, origin: str, query: str, category: str,
                    pageno: int = 1) -> tuple[tuple[dict, ...], bool]:
    """Empty successful response is distinct from a failed transport request."""
    try:
        return _search(url, origin, query, category, pageno), True
    except _domain_rules.DomainError:
        _log.warning('OSINT %s search failed for %r', category, query)
        return (), False
    except Exception:
        _log.exception('Unexpected OSINT %s search error for %r', category, query)
        return (), False


def _search_many(
    url: str, origin: str, queries: list[str], image_queries: list[str],
    *, pages: list[int] | None = None, timeout: float = _limits._SEARCH_DEADLINE, pass_number: int = 1,
) -> tuple[list[tuple[dict, ...]], list[tuple[dict, ...]], dict]:
    """Parallel, limited global worker pool; results stay in original query order.

    This is a soft timeout: pending futures are cancelled if not yet running;
    running HTTP calls finish at their own request timeouts.
    """
    jobs = [('general', q, page) for q, page in zip(queries, pages or [1] * len(queries), strict=True)]
    jobs += [('images', q, 1) for q in image_queries]
    if timeout <= 0:
        return ([()] * len(queries), [()] * len(image_queries), {
            'requested': len(jobs), 'successful': 0, 'failed_or_timed_out': len(jobs),
            'pending_at_deadline': 0,
            'queries': [{'category': category, 'query': query, 'pageno': page,
                         'pass': pass_number, 'status': 'timeout', 'results': 0}
                        for category, query, page in jobs],
        })
    futures = [_SEARCH_POOL.submit(_search_capture, url, origin, query, category, page)
               for category, query, page in jobs]
    done, pending = _concurrent_futures.wait(futures, timeout=max(0.0, timeout))
    batches: list[tuple[dict, ...]] = []
    query_details: list[dict] = []
    success = 0
    for (category, query, page), future in zip(jobs, futures, strict=True):
        if future in done:
            batch, ok = future.result()
            status = 'ok' if ok else 'error'
            success += int(ok)
            batches.append(batch)
        else:
            future.cancel()
            batch = ()
            status = 'timeout'
            batches.append(batch)
        query_details.append({
            'category': category,
            'query': query,
            'pageno': page,
            'pass': pass_number,
            'status': status,
            'results': len(batch),
        })
    _log.info('OSINT search: %d/%d completed successfully, %d pending at deadline',
              success, len(jobs), len(pending))
    return (batches[:len(queries)], batches[len(queries):], {
        'requested': len(jobs),
        'successful': success,
        'failed_or_timed_out': len(jobs) - success,
        'pending_at_deadline': len(pending),
        'queries': query_details,
    })


def _parse_general(results: list, query: str) -> tuple[dict, ...]:
    items = []
    for row in results:
        if not isinstance(row, dict):
            continue
        title = str(row.get('title') or '').strip()
        link = _http_url(row.get('url'))
        if not title or not link:
            continue
        items.append({
            'title': title[:300],
            'url': link,
            'snippet': str(row.get('content') or '').strip()[:600],
            'engine': str(row.get('engine') or '').strip()[:80] or None,
            'category': str(row.get('category') or '').strip()[:40] or None,
            'score': float(row['score']) if isinstance(row.get('score'), (int, float)) else None,
            'query': query,
            'published_at': next((
                row[key].strip()[:80]
                for key in ('publishedDate', 'published_at', 'published_date', 'date')
                if isinstance(row.get(key), str) and row[key].strip()
            ), None),
        })
    return tuple(items)


def _parse_images(results: list, query: str) -> tuple[dict, ...]:
    items = []
    for row in results:
        if not isinstance(row, dict):
            continue
        image = _http_url(row.get('img_src')) or _http_url(row.get('thumbnail_src'))
        thumbnail = _http_url(row.get('thumbnail_src')) or image
        source = _http_url(row.get('url')) or _http_url(row.get('source')) or image
        if not image or not source:
            continue
        title = str(row.get('title') or '').strip() or 'Фото из открытых источников'
        items.append({
            'title': title[:300],
            'image_url': image,
            'thumbnail_url': thumbnail,
            'source_url': source,
            'engine': str(row.get('engine') or '').strip()[:80] or None,
            'score': float(row['score']) if isinstance(row.get('score'), (int, float)) else None,
            'query': query,
        })
    return tuple(items)
