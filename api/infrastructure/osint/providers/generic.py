"""Public-page galleries, including Wikimapia and geocaching sources."""
from __future__ import annotations

import httpx as _httpx
import infrastructure.osint.providers.common as _providers_common
import infrastructure.osint.providers.urls as _providers_urls
import infrastructure.osint.providers.wikimapia as _providers_wikimapia
import infrastructure.osint.sources.identity as _sources_identity
import infrastructure.osint.sources.links as _sources_links
import infrastructure.osint.sources.parsing as _sources_parsing
import re as _re
import urllib.parse as _urllib_parse


_MAX_GENERIC_PHOTOS = 12
_MAX_GENERIC_PER_PAGE = 6
_GENERIC_BROWSER_HEADERS = {
    'User-Agent': (
        'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
        '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
    ),
    'Accept': 'text/html,application/xhtml+xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'ru-RU,ru;q=0.9,en;q=0.8',
}
_GENERIC_IMG_RE = _re.compile(
    r'<img\b[^>]*?\bsrc=["\']([^"\']+)["\']',
    _re.IGNORECASE | _re.DOTALL,
)
_GENERIC_TITLE_RE = _re.compile(
    r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']'
    r'|<title[^>]*>(.*?)</title>',
    _re.IGNORECASE | _re.DOTALL,
)
_GENERIC_ARTICLE_RE = _re.compile(
    r'itemprop=["\']articleBody["\'][^>]*>(.*?)(?:</div>\s*<div\b|</article>|</section>)',
    _re.IGNORECASE | _re.DOTALL,
)
_GENERIC_SKIP_FRAGMENTS = (
    'logo', 'favicon', 'sprite', 'emoji', 'icon', 'arrow', 'loader',
    'avatar', 'button', 'badge', 'pixel', 'tracker', 'spinner',
    '/media/system/', '/components/', '/templates/', '/modules/',
    'yandex.ru/watch', 'mc.yandex', 'counter', 'captcha',
    '1x1', 'blank.', 'spacer', 'placeholder',
)
_GENERIC_CONTENT_HINTS = (
    '/images/stories/', '/photos/', '/photo/', '/uploads/',
    '/wp-content/uploads/', '/media/', '/gallery/', '/content/',
    '/files/', '/img/', '/images/',
)


def _generic_engine_for(url: str) -> str:
    host = (_urllib_parse.urlparse(url).hostname or '').casefold()
    if _providers_wikimapia.is_object_url(url):
        return 'wikimapia'
    if host in {'geocaching.su', 'www.geocaching.su', 'geocaching.ru', 'www.geocaching.ru'}:
        return 'geocache'
    if 'planetadorog' in host:
        return 'planetadorog'
    if host == 'caves.ru' or host.endswith('.caves.ru'):
        return 'caves'
    if 'urbexstalker' in host:
        return 'urbexstalker'
    if host == 'urban-explorer.ru' or host.endswith('.urban-explorer.ru'):
        return 'urban_explorer'
    if host == 'stalkeri.com' or host.endswith('.stalkeri.com'):
        return 'stalkeri'
    if host == 'minstroyrf.gov.ru' or host.endswith('.minstroyrf.gov.ru'):
        return 'minstroyrf'
    if host in {'watertowers.ru', 'www.watertowers.ru'}:
        return 'watertowers'
    if host in {'altertravel.ru', 'www.altertravel.ru', 'api.altertravel.ru'}:
        return 'altertravel'
    if 'swalker' in host:
        return 'swalker'
    return 'web_page'


def _generic_image_ok(url: str) -> bool:
    lower = url.casefold()
    if not lower.startswith(('http://', 'https://')):
        return False
    if any(skip in lower for skip in _GENERIC_SKIP_FRAGMENTS):
        return False
    path = (_urllib_parse.urlparse(url).path or '').casefold()
    if path.endswith(('.svg', '.gif', '.ico', '.webp.svg')):
        return False
    if _re.search(r'\.(jpe?g|png|webp)(\?|$)', lower):
        return True
    # Some CMSes omit extension but put photos under clear paths.
    return any(hint in lower for hint in _GENERIC_CONTENT_HINTS)


def _extract_generic_image_urls(html: str, page_url: str, *, parsed_gallery=None) -> list[str]:
    if _providers_wikimapia.is_object_url(page_url):
        return _providers_wikimapia.gallery_urls(html, page_url)
    if _generic_engine_for(page_url) == 'altertravel':
        photos: list[str] = []
        for raw in _re.findall(r'''(?:href|src)\s*=\s*["']([^"']+)["']''', html or '', _re.IGNORECASE):
            image = _urllib_parse.urljoin(page_url, raw)
            parsed = _urllib_parse.urlparse(image)
            host = (parsed.hostname or '').casefold()
            if (parsed.scheme not in {'http', 'https'} or host != 'api.altertravel.ru'
                    or '/storage/' not in parsed.path or not _re.search(r'\.(?:jpe?g|png|webp)(?:\?|$)', parsed.path, _re.I)):
                continue
            if image not in photos:
                photos.append(image)
        photos.sort(key=lambda value: (0 if '-full.' in value else 1, len(value)))
        return photos
    if _generic_engine_for(page_url) == 'geocache':
        # Cache galleries contain full-size links and thumbnail <img> tags.
        # Ignore UI icons and notebook/user images outside the area gallery.
        photos = []
        for raw in _re.findall(r'''(?:href|src)\s*=\s*["']([^"']+)["']''', html or '', _re.IGNORECASE):
            image = _urllib_parse.urljoin(page_url, raw)
            parsed = _urllib_parse.urlparse(image)
            if (parsed.scheme not in {'http', 'https'}
                    or _generic_engine_for(image) != 'geocache'
                    or not _re.fullmatch(r'/photos/areas/(?:thumbnails/)?\d+\.(?:jpe?g|png|webp)', parsed.path, _re.IGNORECASE)):
                continue
            image = image.replace('/areas/thumbnails/', '/areas/')
            if image not in photos:
                photos.append(image)
        return photos
    scoped, images = parsed_gallery if parsed_gallery is not None else _sources_identity.primary_gallery(html, page_url)
    if scoped:
        return [image for image in images if _generic_image_ok(image)]
    found: list[str] = []
    seen: set[str] = set()

    def add(raw: object) -> None:
        text = str(raw or '').strip()
        if not text or text.startswith(('data:', 'javascript:')):
            return
        absolute = _urllib_parse.urljoin(page_url, text.replace('\\/', '/'))
        url = _providers_common._http_url(absolute)
        if not url or not _generic_image_ok(url):
            return
        key = url.rstrip('/').casefold()
        if key in seen:
            return
        seen.add(key)
        found.append(url)

    for match in _providers_common._OG_IMAGE_RE.finditer(html or ''):
        add(match.group(1) or match.group(2))

    article = ''
    article_match = _GENERIC_ARTICLE_RE.search(html or '')
    if article_match:
        article = article_match.group(1) or ''
    scan = article or (html or '')
    for match in _GENERIC_IMG_RE.finditer(scan):
        add(match.group(1))

    # Prefer content-looking paths first (stories/photos over random CDN).
    found.sort(
        key=lambda u: (
            0 if any(h in u.casefold() for h in _GENERIC_CONTENT_HINTS) else 1,
            len(u),
        ),
    )
    return found


def _generic_title_from_html(html: str) -> str:
    match = _GENERIC_TITLE_RE.search(html or '')
    if not match:
        return ''
    title = match.group(1) or match.group(2) or ''
    title = _re.sub(r'<[^>]+>', '', title)
    title = _re.sub(r'\s+', ' ', title).strip()
    return title[:300]


def _fetch_generic_html(url: str) -> str:
    parsed = _urllib_parse.urlparse(url)
    if parsed.scheme == 'http' and parsed.hostname in {'podmoskovnye.ru', 'www.podmoskovnye.ru'}:
        url = parsed._replace(scheme='https').geturl()
    if _providers_wikimapia.is_object_url(url):
        return _providers_wikimapia.fetch_html(url)
    try:
        with _httpx.Client(
            timeout=_httpx.Timeout(15.0, connect=5.0),
            transport=_httpx.HTTPTransport(retries=1),
            follow_redirects=True,
            headers=_GENERIC_BROWSER_HEADERS,
        ) as client:
            response = client.get(url)
            if response.status_code >= 400:
                return ''
            text = response.text or ''
            if len(text) < 400:
                return ''
            return text
    except _httpx.HTTPError:
        _providers_common._log.warning('Generic page fetch failed for %s', url)
        return ''


_MAX_GENERIC_PAGES = 5


def generic_page_photos_for_links(
    links: list[dict],
    limit: int = _MAX_GENERIC_PHOTOS,
    *,
    max_pages: int = _MAX_GENERIC_PAGES,
) -> list[dict]:
    """Soft-scrape article images from ordinary http(s) links (Планета дорог, caves, web)."""
    if limit <= 0:
        return []
    photos: list[dict] = []
    seen: set[str] = set()
    seen_pages: set[str] = set()
    pages_fetched = 0
    for link in links:
        if len(photos) >= limit or pages_fetched >= max_pages:
            break
        url = str(link.get('url') or '')
        if not url or _providers_urls._is_specialized_photo_url(url) or _sources_links.is_direct_image_url(url):
            continue
        page_key = url.rstrip('/').casefold()
        if page_key in seen_pages:
            continue
        seen_pages.add(page_key)
        html = _fetch_generic_html(url)
        pages_fetched += 1
        if not html:
            continue
        title = (
            (_generic_title_from_html(html) if _generic_engine_for(url) in {'geocache', 'wikimapia'} else '')
            or str(link.get('title') or '').strip()
            or _generic_title_from_html(html)
            or 'Фото со страницы'
        )[:300]
        engine = _generic_engine_for(url)
        page_identity, primary_scope, gallery_images = _sources_parsing.parse_page(html, url, _sources_identity.source_key)
        page_identity = _providers_wikimapia.enrich_identity(page_identity, html, url)
        thumbnails = ({photo['image_url']: photo['thumbnail_url']
                       for photo in _providers_wikimapia.gallery_images(html, url)} if engine == 'wikimapia' else {})
        page_count = 0
        page_limit = limit if engine == 'wikimapia' else _MAX_GENERIC_PER_PAGE
        for image in _extract_generic_image_urls(html, url, parsed_gallery=(primary_scope, gallery_images)):
            if len(photos) >= limit or page_count >= page_limit:
                break
            key = image.rstrip('/').casefold()
            if key in seen:
                continue
            seen.add(key)
            photos.append({
                'title': title,
                'image_url': image,
                'thumbnail_url': thumbnails.get(image, image),
                'source_url': url[:2000],
                'engine': engine,
                'gallery_scope': 'primary' if primary_scope else 'unknown',
                'page_identity': page_identity,
                'score': 10.5 if engine == 'web_page' else 11.0,
                'query': url,
            })
            page_count += 1
    return photos


def wikimapia_photos_for_links(links: list[dict], limit: int = 12) -> list[dict]:
    """Give object galleries their own page budget, independent of other sites."""
    return generic_page_photos_for_links(
        [link for link in links if _providers_wikimapia.is_object_url(str(link.get('url') or ''))],
        limit,
    )
