"""Urban3P object and blog galleries, page identity and transport fallbacks."""
from __future__ import annotations

import httpx as _httpx
import infrastructure.osint.providers.common as _providers_common
import infrastructure.osint.providers.generic as _providers_generic
import infrastructure.osint.providers.urls as _providers_urls
import infrastructure.osint.sources.identity as _sources_identity
import infrastructure.osint.sources.parsing as _sources_parsing
import re as _re
import urllib.parse as _urllib_parse


_MAX_URBAN3P_PHOTOS = 12
_URBAN3P_GALLERY_RE = _re.compile(
    r'(?:https?:)?//(?P<host>img\d*\.urban3p\.ru)/up/o/(?P<oid>\d+)/gallery/(?P<pid>\d+)(?:_p)?\.jpg',
    _re.IGNORECASE,
)
_URBAN3P_COVER_RE = _re.compile(
    r'(?:https?:)?//(?P<host>img\d*\.urban3p\.ru)/up/o/(?P<oid>\d+)/photo\.jpg',
    _re.IGNORECASE,
)
_URBAN3P_TITLE_RE = _re.compile(
    r'<h1[^>]*>(.*?)</h1>',
    _re.IGNORECASE | _re.DOTALL,
)
_URBAN3P_DOC_TITLE_RE = _re.compile(
    r'<title[^>]*>(.*?)</title>',
    _re.IGNORECASE | _re.DOTALL,
)
_URBAN3P_LOCATION_RE = _re.compile(
    r'Месторасположение:</?\w*>\s*<[^>]+>([^<]{3,120})',
    _re.IGNORECASE | _re.DOTALL,
)
_URBAN3P_BLOG_BODY_RE = _re.compile(
    r'class=["\'][^"\']*blogText[^"\']*["\'][^>]*>(.*?)'
    r'(?:class=["\'][^"\']*comment|id=["\']comments|id=["\']textComment)',
    _re.IGNORECASE | _re.DOTALL,
)
_URBAN3P_BLOG_IMG_SKIP = (
    'avatar', 'blank.gif', 'no_video', '/img/db/', '/img/touch',
    'favicon', 'sprite', 'lvl1.png', 'yatablo',
)
_URBAN3P_BROWSER_HEADERS = {
    'User-Agent': (
        'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
        '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
    ),
    'Accept': 'text/html,application/xhtml+xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'ru-RU,ru;q=0.9,en;q=0.8',
}


def _urban3p_object_url(oid: str) -> str:
    return f'https://urban3p.ru/object{oid}'


def _urban3p_blog_url(bid: str) -> str:
    return f'https://urban3p.ru/blogs/{bid}'


def _normalize_urban3p_image(url: str) -> str | None:
    text = str(url or '').strip().replace('\\/', '/')
    if text.startswith('//'):
        text = 'https:' + text
    parsed = _providers_common._http_url(text)
    if not parsed:
        return None
    lower = parsed.casefold()
    if 'avatar' in lower or 'no_video' in lower or '/img/db/' in lower:
        return None
    # Prefer full gallery image over *_p.jpg thumbnails.
    parsed = _re.sub(r'(_p)(\.jpe?g)(?:\?.*)?$', r'\2', parsed, flags=_re.IGNORECASE)
    if not _re.search(r'urban3p\.ru/.+\.(?:jpe?g|png|webp)(?:\?|$)', parsed, _re.I):
        return None
    if '/up/o/' not in parsed.casefold():
        return None
    return parsed


def _normalize_urban3p_blog_image(url: str, page_url: str = '') -> str | None:
    """Blog reports often host photos on VK CDN, not img*.urban3p.ru."""
    text = str(url or '').strip().replace('\\/', '/')
    if not text or text.startswith(('data:', 'javascript:')):
        return None
    if text.startswith('//'):
        text = 'https:' + text
    absolute = _urllib_parse.urljoin(page_url or 'https://urban3p.ru/', text)
    parsed = _providers_common._http_url(absolute)
    if not parsed:
        return None
    lower = parsed.casefold()
    if any(skip in lower for skip in _URBAN3P_BLOG_IMG_SKIP):
        return None
    if not _re.search(r'\.(jpe?g|png|webp)(\?|$)', lower):
        return None
    host = (_urllib_parse.urlparse(parsed).hostname or '').casefold()
    if 'userapi.com' in host or host.endswith('.vkuservideo.net'):
        return parsed
    if host.endswith('urban3p.ru'):
        if '/up/o/' in lower:
            return _normalize_urban3p_image(parsed)
        if '/uploaded/' in lower and 'avatar' not in lower:
            return parsed
    return None


def _extract_urban3p_image_urls(html: str, oid: str | None = None) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()

    def add(raw: str) -> None:
        url = _normalize_urban3p_image(raw)
        if not url:
            return
        if oid and f'/up/o/{oid}/' not in url.casefold():
            return
        key = url.rstrip('/').casefold()
        if key in seen:
            return
        seen.add(key)
        found.append(url)

    for match in _URBAN3P_GALLERY_RE.finditer(html or ''):
        host = match.group('host')
        obj = match.group('oid')
        pid = match.group('pid')
        add(f'https://{host}/up/o/{obj}/gallery/{pid}.jpg')
    for match in _URBAN3P_COVER_RE.finditer(html or ''):
        host = match.group('host')
        obj = match.group('oid')
        add(f'https://{host}/up/o/{obj}/photo.jpg')
    return found


def _extract_urban3p_blog_image_urls(html: str, page_url: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()

    def add(raw: object) -> None:
        url = _normalize_urban3p_blog_image(str(raw or ''), page_url)
        if not url:
            return
        key = url.rstrip('/').casefold()
        if key in seen:
            return
        seen.add(key)
        found.append(url)

    body_match = _URBAN3P_BLOG_BODY_RE.search(html or '')
    scan = body_match.group(1) if body_match else (html or '')
    for match in _providers_common._OG_IMAGE_RE.finditer(html or ''):
        add(match.group(1) or match.group(2))
    for match in _providers_generic._GENERIC_IMG_RE.finditer(scan):
        add(match.group(1))
    # Object galleries sometimes appear inside a report too.
    for url in _extract_urban3p_image_urls(scan):
        add(url)
    return found


def _urban3p_object_ids_in_html(html: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for match in _providers_urls._URBAN3P_OBJECT_RE.finditer(html or ''):
        oid = match.group('oid')
        if oid in seen:
            continue
        seen.add(oid)
        found.append(oid)
    for match in _providers_urls._URBAN3P_CDN_OBJECT_RE.finditer(html or ''):
        oid = match.group('oid')
        if oid in seen:
            continue
        seen.add(oid)
        found.append(oid)
    return found


def _urban3p_clean_text(value: str) -> str:
    text = _re.sub(r'<[^>]+>', '', value or '')
    return _re.sub(r'\s+', ' ', text).strip()


def _urban3p_title_from_html(html: str) -> str:
    """Prefer <title> — it usually includes «(Московская область)», unlike bare <h1>."""
    doc = _URBAN3P_DOC_TITLE_RE.search(html or '')
    if doc:
        title = _urban3p_clean_text(doc.group(1))
        if title:
            return title[:300]
    match = _URBAN3P_TITLE_RE.search(html or '')
    heading = _urban3p_clean_text(match.group(1)) if match else ''
    location = ''
    loc = _URBAN3P_LOCATION_RE.search(html or '')
    if loc:
        location = _urban3p_clean_text(loc.group(1))
    if heading and location and location.casefold() not in heading.casefold():
        return f'{heading} ({location})'[:300]
    return (heading or location)[:300]


def _urban3p_html_ok(text: str, final_url: str = '') -> str:
    body = text or ''
    if 'access/denied' in (final_url or '').casefold():
        return ''
    if len(body) < 400:
        return ''
    return body


_URBAN3P_IMPERSONATE = (
    'chrome136',
    'chrome131',
    'chrome124',
    'chrome110',
    'chrome120',
    'firefox135',
    'edge101',
)
_URBAN3P_IMG_HOSTS = ('img04', 'img03', 'img02', 'img01', 'img')


def _fetch_urban3p_html_impersonated(url: str) -> str:
    """Urban3P closes plain OpenSSL handshakes; browser TLS impersonation works."""
    try:
        from curl_cffi import requests as curl_requests
    except ImportError:
        return ''
    # Bound cold-gallery latency; the caller also tries the .com mirror.
    for impersonate in _URBAN3P_IMPERSONATE[:2]:
        try:
            response = curl_requests.get(
                url,
                impersonate=impersonate,
                timeout=3,
                headers=_URBAN3P_BROWSER_HEADERS,
                allow_redirects=True,
            )
            if int(getattr(response, 'status_code', 0) or 0) >= 400:
                continue
            html = _urban3p_html_ok(
                response.text or '',
                str(getattr(response, 'url', '') or url),
            )
            if html:
                return html
        except Exception:
            continue
    _providers_common._log.warning('Urban3P impersonated fetch failed for %s', url)
    return ''


def _fetch_urban3p_html(url: str) -> str:
    parsed = _urllib_parse.urlparse(url)
    urls = [url]
    if parsed.hostname in {'urban3p.ru', 'www.urban3p.ru'}:
        urls.append(parsed._replace(scheme='https', netloc='urban3p.com').geturl())
    for candidate in urls:
        html = _fetch_urban3p_html_impersonated(candidate)
        if html:
            return html
    for candidate in urls:
        try:
            with _httpx.Client(
                timeout=2.0,
                follow_redirects=True,
                headers=_URBAN3P_BROWSER_HEADERS,
            ) as client:
                response = client.get(candidate)
                if response.status_code >= 400:
                    continue
                html = _urban3p_html_ok(response.text or '', str(response.url))
                if html:
                    return html
        except _httpx.HTTPError:
            continue
    _providers_common._log.warning('Urban3P fetch failed for %s and its mirrors', url)
    return ''


def _urban3p_cover_urls(oid: str) -> list[str]:
    """Stable cover URL(s) when the object HTML cannot be fetched."""
    return [f'https://{host}.urban3p.ru/up/o/{oid}/photo.jpg' for host in _URBAN3P_IMG_HOSTS[:1]]


def _urban3p_append_photos(
    photos: list[dict],
    *,
    images: list[str],
    title: str,
    source_url: str,
    seen: set[str],
    limit: int,
    score: float = 12.5,
) -> None:
    for image in images:
        if len(photos) >= limit:
            return
        key = image.rstrip('/').casefold()
        if not key or key in seen:
            continue
        seen.add(key)
        photos.append({
            'title': title,
            'image_url': image,
            'thumbnail_url': image,
            'source_url': source_url,
            'engine': 'urban3p',
            'score': score,
            'query': source_url,
        })


def _urban3p_photos_from_object(
    oid: str,
    *,
    title_hint: str,
    photos: list[dict],
    seen: set[str],
    seen_objects: set[str],
    limit: int,
) -> None:
    if not oid or oid in seen_objects or len(photos) >= limit:
        return
    seen_objects.add(oid)
    page_url = _urban3p_object_url(oid)
    html = _fetch_urban3p_html(page_url)
    page_title = _urban3p_title_from_html(html) if html else ''
    hint = title_hint.strip()
    # Page <title> carries oblast; search snippets often omit it.
    if page_title and (
        not hint
        or (
            any(token in page_title.casefold() for token in ('област', 'край', 'республик', 'москов', 'мордов'))
            and not any(token in hint.casefold() for token in ('област', 'край', 'республик', 'москов', 'мордов'))
        )
    ):
        title = page_title
    else:
        title = hint or page_title or 'Фото с Urban3P'
    title = title[:300]
    need = max(0, limit - len(photos))
    images = _extract_urban3p_image_urls(html, oid) if html else []
    if not images:
        # Page TLS often flaps; cover path is enough to avoid an empty gallery.
        images = _urban3p_cover_urls(oid)
    elif need:
        images = images[: max(need, _MAX_URBAN3P_PHOTOS)]
    first_photo = len(photos)
    _urban3p_append_photos(
        photos,
        images=images,
        title=title,
        source_url=page_url,
        seen=seen,
        limit=limit,
        score=12.5,
    )
    if html:
        identity, _, _ = _sources_parsing.parse_page(html, page_url, _sources_identity.source_key)
        for photo in photos[first_photo:]:
            photo['page_identity'] = identity
            photo['gallery_scope'] = 'primary'
            photo['gallery_source_key'] = _sources_identity.source_key(page_url)


def _urban3p_photos_from_blog(
    bid: str,
    *,
    title_hint: str,
    photos: list[dict],
    seen: set[str],
    seen_blogs: set[str],
    seen_objects: set[str],
    limit: int,
) -> None:
    if not bid or bid in seen_blogs or len(photos) >= limit:
        return
    seen_blogs.add(bid)
    page_url = _urban3p_blog_url(bid)
    html = _fetch_urban3p_html(page_url)
    if not html:
        return
    title = (
        title_hint.strip()
        or _urban3p_title_from_html(html)
        or 'Фото с Urban3P'
    )[:300]
    images = _extract_urban3p_blog_image_urls(html, page_url)
    _urban3p_append_photos(
        photos,
        images=images,
        title=title,
        source_url=page_url,
        seen=seen,
        limit=limit,
        score=12.0,
    )
    # Follow object cards linked/mentioned inside the report.
    for oid in _urban3p_object_ids_in_html(html):
        if len(photos) >= limit:
            break
        _urban3p_photos_from_object(
            oid,
            title_hint=title,
            photos=photos,
            seen=seen,
            seen_objects=seen_objects,
            limit=limit,
        )


def _urban3p_link_sort_key(link: dict) -> tuple[int, int, str]:
    """Prefer local object cards over same-name camps in other regions."""
    url = str(link.get('url') or '')
    title = str(link.get('title') or '').casefold()
    rank = 0
    if _providers_urls._urban3p_object_id(url):
        rank += 2
    if _providers_urls._urban3p_blog_id(url):
        rank += 1
    if any(token in title for token in ('москов', 'подмосков', 'тульск', 'тула')):
        rank += 4
    if any(
        token in title
        for token in ('мордов', 'свердлов', 'ленинград', 'новосибир', 'казахстан')
    ):
        rank -= 6
    return (-rank, 0 if '/gallery' not in url.casefold() else 1, url)


def urban3p_photos_for_links(
    links: list[dict],
    limit: int = _MAX_URBAN3P_PHOTOS,
) -> list[dict]:
    """Soft-scrape Urban3P photos from object cards, blogs, and CDN image links."""
    if limit <= 0:
        return []
    photos: list[dict] = []
    seen: set[str] = set()
    seen_objects: set[str] = set()
    seen_blogs: set[str] = set()
    for link in sorted(links, key=_urban3p_link_sort_key):
        if len(photos) >= limit:
            break
        url = str(link.get('url') or '')
        if not url or not _providers_urls._is_urban3p_url(url):
            continue
        title_hint = str(link.get('title') or '')
        bid = _providers_urls._urban3p_blog_id(url)
        if bid:
            _urban3p_photos_from_blog(
                bid,
                title_hint=title_hint,
                photos=photos,
                seen=seen,
                seen_blogs=seen_blogs,
                seen_objects=seen_objects,
                limit=limit,
            )
            continue
        oid = _providers_urls._urban3p_object_id(url)
        if oid:
            _urban3p_photos_from_object(
                oid,
                title_hint=title_hint,
                photos=photos,
                seen=seen,
                seen_objects=seen_objects,
                limit=limit,
            )
    return photos
