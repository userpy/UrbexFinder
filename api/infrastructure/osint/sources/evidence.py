"""Bounded primary-page enrichment for known public catalog sites."""
from concurrent.futures import ThreadPoolExecutor, wait
from collections import OrderedDict
from dataclasses import dataclass, field
from contextvars import ContextVar
from html import unescape
import logging
import re
from threading import Lock
from time import monotonic
from urllib.parse import quote, unquote, urlparse
import httpx
from infrastructure.osint.sources.identity import extract_page_identity, source_key, verify_source
from infrastructure.osint.sources.profile import build_place_profile
from infrastructure.osint.search.scopes import MIN_CONFIRMED_SOURCES, evidence_url_allowed

_cache = OrderedDict()
_lock = Lock()
_log = logging.getLogger(__name__)
_EVIDENCE_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix='urbex-evidence')
_BATCH_SIZE = 4
_FETCH_TRACE = ContextVar('osint_fetch_trace', default=None)


def _observed_fetch(url):
    trace = {}
    token = _FETCH_TRACE.set(trace)
    started = monotonic()
    try:
        identity = _fetch(url)
        return identity, dict(trace, elapsed_ms=round((monotonic() - started) * 1000, 2))
    finally:
        _FETCH_TRACE.reset(token)


@dataclass
class EvidenceBudget:
    """Page and waiting-time allowance shared by discovery passes in one report."""
    remaining_pages: int = 12
    remaining_seconds: float = 8.0
    deadline: float | None = None
    attempted_keys: set[str] = field(default_factory=set)
    accepted_keys: set[str] = field(default_factory=set)
    page_events: list[dict] = field(default_factory=list)


def _fetch(url):
    # Exact allowlist, no redirects/credentials/ports: arbitrary search results
    # cannot make this fetcher follow a redirect into the internal network.
    trace = _FETCH_TRACE.get()
    trace = trace if trace is not None else {}
    if not evidence_url_allowed(url):
        trace['transport'] = 'unsupported'
        return None
    parsed = urlparse(url)
    key = source_key(url)
    with _lock:
        cached = _cache.get(key)
        if cached and cached[0] > monotonic():
            trace['transport'] = 'cache'
            return cached[1]
    evidence = None
    from infrastructure.osint.providers.wikimapia import is_object_url, fetch_html
    if is_object_url(url):
        trace['transport'] = 'wikimapia'
        html = fetch_html(url)
        if not html:
            trace['error'] = 'page_unavailable'
        evidence = extract_page_identity(html, url) if html else None
        with _lock:
            _cache[key] = (monotonic() + (900 if evidence else 60), evidence)
            _cache.move_to_end(key)
            while len(_cache) > 128: _cache.popitem(last=False)
        return evidence
    if parsed.hostname.removeprefix('www.') in {'ru.wikipedia.org', 'en.wikipedia.org'}:
        trace['transport'] = 'wikipedia_api'
        evidence = _fetch_wikipedia(url)
        if evidence is None:
            trace['error'] = 'page_unavailable'
        with _lock:
            _cache[key] = (monotonic() + (900 if evidence else 60), evidence)
            _cache.move_to_end(key)
            while len(_cache) > 128: _cache.popitem(last=False)
        return evidence
    try:
        trace['transport'] = 'http'
        with httpx.Client(timeout=httpx.Timeout(3, connect=2), follow_redirects=False) as client:
            with client.stream('GET', url) as response:
                trace['http_status'] = response.status_code
                if response.status_code == 200 and 'text/html' in response.headers.get('content-type', ''):
                    body = bytearray()
                    started = monotonic()
                    for chunk in response.iter_bytes():
                        body.extend(chunk)
                        if len(body) > 1_000_000 or monotonic() - started > 3:
                            trace['error'] = 'body_limit'
                            break
                    else:
                        evidence = extract_page_identity(body.decode(response.encoding or 'utf-8', errors='replace'), url)
                else:
                    trace['error'] = 'http_status' if response.status_code != 200 else 'not_html'
    except (httpx.HTTPError, ValueError, UnicodeError) as exc:
        trace['error'] = type(exc).__name__
    with _lock:
        _cache[key] = (monotonic() + (900 if evidence else 60), evidence)
        _cache.move_to_end(key)
        while len(_cache) > 128: _cache.popitem(last=False)
    return evidence


def _fetch_wikipedia(url):
    parsed = urlparse(url)
    if parsed.path.startswith('/wiki/'):
        title = unquote(parsed.path[len('/wiki/'):]).replace('_', ' ').strip()
    else:
        return None
    if not title or ':' in title or len(title) > 200:
        return None
    host = parsed.hostname.removeprefix('www.')
    headers = {'User-Agent': 'UrbexFinder/1.0 (place photo verification)'}
    try:
        with httpx.Client(timeout=httpx.Timeout(5, connect=3), follow_redirects=False,
                          headers=headers) as client:
            response = client.get(
                f'https://{host}/w/api.php',
                params={
                    'action': 'query', 'format': 'json',
                    'prop': 'coordinates|pageimages|extracts',
                    'titles': title, 'colimit': 1, 'piprop': 'original',
                    'exintro': 1, 'explaintext': 1,
                },
            )
            response.raise_for_status()
            pages = response.json().get('query', {}).get('pages', {})
            page = next(iter(pages.values()), {})
            if not page or page.get('missing') is not None or page.get('ns') != 0:
                return None
            image_url = page.get('original', {}).get('source', '')
            image_parts = urlparse(image_url)
            if (image_parts.scheme != 'https' or image_parts.hostname != 'upload.wikimedia.org'
                    or not re.fullmatch(r'/wikipedia/commons/.+\.(?:jpe?g|png|webp)', image_parts.path, re.I)):
                return {
                    'source_key': source_key(url), 'title': page.get('title', ''),
                    'text': page.get('extract', ''),
                    **_wikipedia_coordinates(page),
                }

            filename = unquote(image_parts.path.rsplit('/', 1)[-1])
            commons = client.get(
                'https://commons.wikimedia.org/w/api.php',
                params={
                    'action': 'query', 'format': 'json',
                    'prop': 'imageinfo', 'iiprop': 'url|extmetadata',
                    'titles': f'File:{filename}',
                },
            )
            commons.raise_for_status()
            commons_pages = commons.json().get('query', {}).get('pages', {})
            file_info = next(iter(commons_pages.values()), {}).get('imageinfo', [{}])[0]
            metadata = file_info.get('extmetadata', {})
            license_name = _metadata_text(metadata.get('LicenseShortName', {}).get('value', ''))
            if not _open_commons_license(license_name):
                image_url = ''
            coordinates = _wikipedia_coordinates(page)
            image = None
            if image_url:
                file_title = f'File:{filename.replace(" ", "_")}'
                image = {
                    'image_url': image_url,
                    'title': _metadata_text(metadata.get('ImageDescription', {}).get('value', ''))
                             or page.get('title', ''),
                    'attribution': ' · '.join(part for part in (
                        'Wikimedia Commons',
                        _metadata_text(metadata.get('Artist', {}).get('value', '')),
                        license_name,
                    ) if part),
                    'license_url': metadata.get('LicenseUrl', {}).get('value', ''),
                    'source_url': f'https://commons.wikimedia.org/wiki/{quote(file_title, safe=":/()")}',
                }
            return {
                'source_key': source_key(url),
                'title': page.get('title', ''),
                'text': page.get('extract', ''),
                **coordinates,
                **({'wikipedia_image': image} if image else {}),
            }
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return None


def _wikipedia_coordinates(page):
    coords = (page.get('coordinates') or [{}])[0]
    result = {}
    for field in ('lat', 'lon'):
        try:
            result['latitude' if field == 'lat' else 'longitude'] = float(coords[field])
        except (KeyError, TypeError, ValueError):
            pass
    return result


def _metadata_text(value):
    return re.sub(r'\s+', ' ', unescape(re.sub(r'<[^>]*>', ' ', str(value or '')))).strip()


def _open_commons_license(value):
    license_name = value.strip().casefold()
    return (license_name in {'cc0', 'public domain'}
            or bool(re.fullmatch(r'cc by(?:-sa)?(?:\s+\d+(?:\.\d+)*)?', license_name)))


def wikipedia_photos_for_sources(sources, limit=12):
    photos = []
    seen = set()
    for source in sources:
        identity = source.get('page_identity') or {}
        image = identity.get('wikipedia_image') or {}
        image_url = image.get('image_url')
        source_url = source.get('url')
        key = source_key(source_url)
        if not image_url or not key or image_url in seen or len(photos) >= limit:
            continue
        seen.add(image_url)
        photos.append({
            'title': image.get('title') or identity.get('title') or source.get('title') or 'Фото объекта',
            'image_url': image_url,
            'thumbnail_url': image_url,
            'source_url': source_url,
            'image_source_url': image.get('source_url'),
            'engine': 'web_page',
            'gallery_scope': 'primary',
            'query': source_url,
            'page_identity': identity,
            'attribution': image.get('attribution'),
            'license_url': image.get('license_url'),
            'score': 15.0,
        })
    return photos


def enrich_candidates(place, candidates, reference_urls, *, budget: EvidenceBudget | None = None):
    """Verify ranked candidates in batches until enough sources or a shared limit."""
    budget = budget if budget is not None else EvidenceBudget()
    started = monotonic()
    deadline = started + budget.remaining_seconds
    if budget.deadline is not None:
        deadline = min(deadline, budget.deadline)
    profile = build_place_profile(place, reference_urls=reference_urls)
    rows = [dict(row) for row in candidates]
    from infrastructure.osint.providers.wikimapia import has_current_comment_metadata, is_object_url

    def update_status(row):
        key = source_key(row.get('url'))
        decision = verify_source(place, row, profile=profile)
        if decision.status == 'accepted':
            budget.accepted_keys.add(key)
        return decision.status

    grouped = {}
    for row in rows:
        key = source_key(row.get('url'))
        grouped.setdefault(key, []).append(row)
    budget.accepted_keys.difference_update(grouped)
    pending = {}
    mandatory = set()
    for row in rows:
        url = str(row.get('url') or '')
        status = update_status(row)
        key = source_key(url)
        if not evidence_url_allowed(url) or key in budget.attempted_keys or status == 'rejected':
            continue
        identity = row.get('page_identity') or {}
        if not isinstance(identity, dict) or identity.get('source_key') != key:
            identity = {}
        missing_coordinates = (
            is_object_url(url)
            and (identity.get('latitude') is None or identity.get('longitude') is None)
        )
        missing_history = is_object_url(url) and not has_current_comment_metadata(identity)
        if (missing_coordinates or missing_history) and status == 'accepted':
            mandatory.add(key)
        if status == 'unconfirmed' or missing_coordinates or missing_history:
            pending[key] = grouped[key]

    def priority(key):
        row = pending[key][0]
        score = row.get('reranker_score')
        if isinstance(score, (int, float)):
            return (key not in mandatory, 0, -score, not profile.matches_name(row.get('title', '')))
        return (key not in mandatory, 1, 0, not profile.matches_name(row.get('title', '')))

    queue = sorted(pending, key=priority)
    try:
        while queue and budget.remaining_pages > 0 and monotonic() < deadline:
            eligible = ([key for key in queue if key in mandatory]
                        if len(budget.accepted_keys) >= MIN_CONFIRMED_SOURCES else queue)
            if not eligible:
                break
            size = min(_BATCH_SIZE, budget.remaining_pages)
            batch = eligible[:size]
            queue = [key for key in queue if key not in batch]
            budget.remaining_pages -= len(batch)
            budget.attempted_keys.update(batch)
            batch_started = monotonic()
            futures = {_EVIDENCE_POOL.submit(_observed_fetch, pending[key][0]['url']): key for key in batch}
            done, unfinished = wait(futures, timeout=max(0.0, deadline - monotonic()))
            elapsed_ms = round((monotonic() - batch_started) * 1000, 2)
            for future in unfinished:
                cancelled = future.cancel()
                budget.page_events.append({'source_key': futures[future],
                                           'status': 'cancelled' if cancelled else 'timeout',
                                           'elapsed_ms': elapsed_ms})
            for future in done:
                key = futures[future]
                try:
                    evidence, fetch_details = future.result()
                except Exception:
                    budget.page_events.append({'source_key': key, 'status': 'error', 'elapsed_ms': elapsed_ms})
                    _log.warning('OSINT page verification failed for %s', key, exc_info=True)
                    continue
                found = isinstance(evidence, dict) and evidence.get('source_key') == key
                budget.page_events.append({'source_key': key,
                                           'status': 'identity_found' if found else 'no_identity',
                                           'elapsed_ms': fetch_details.pop('elapsed_ms'),
                                           'fetch': fetch_details})
                if found:
                    budget.accepted_keys.discard(key)
                    for row in pending[key]:
                        row['page_identity'] = evidence
                        update_status(row)
            if unfinished:
                break
    finally:
        # A shared pool avoids waiting for timed-out HTTP calls on context exit.
        # Running fetches may finish/cache later, but never mutate returned rows.
        budget.remaining_seconds = max(0.0, budget.remaining_seconds - (monotonic() - started))
    return rows
