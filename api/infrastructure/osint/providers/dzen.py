"""Dzen article photographs from publicly accessible pages."""
from __future__ import annotations

import httpx as _httpx
import infrastructure.osint.providers.common as _providers_common
import infrastructure.osint.providers.urls as _providers_urls
import re as _re


_MAX_DZEN_PHOTOS = 12
_DZEN_CDN_RE = _re.compile(
    r'https://(?:avatars\.mds\.yandex\.net|s3\.dzeninfra\.ru)/[^"\\\s<>]+',
    _re.IGNORECASE,
)
_DZEN_SKIP_FRAGMENTS = (
    'illustrations/404', 'favicon', 'logo', 'sprite', 'emoji', 'stub',
    'avatar/get', '/safe_image',
)


def _dzen_image_ok(url: str) -> bool:
    lower = url.casefold()
    if not lower.startswith('https://'):
        return False
    if any(skip in lower for skip in _DZEN_SKIP_FRAGMENTS):
        return False
    if not any(cdn in lower for cdn in (
        'avatars.mds.yandex.net', 's3.dzeninfra.ru', 'avatars.dzeninfra.ru',
    )):
        # Allow generic https images from og:image on dzen pages.
        if 'dzen' not in lower and 'yandex' not in lower:
            return bool(_re.search(r'\.(jpe?g|png|webp)(\?|$)', lower))
    return True


def _extract_dzen_image_urls(html: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()

    def add(raw: object) -> None:
        url = _providers_common._http_url(str(raw or '').replace('\\/', '/').replace('\\u002F', '/'))
        if not url or not _dzen_image_ok(url):
            return
        key = url.rstrip('/').casefold()
        if key in seen:
            return
        seen.add(key)
        found.append(url)

    for match in _providers_common._OG_IMAGE_RE.finditer(html or ''):
        add(match.group(1) or match.group(2))
    for match in _DZEN_CDN_RE.finditer(html or ''):
        add(match.group(0))
    for match in _re.finditer(r'"(?:image_url|url|contentUrl|originalUrl)"\s*:\s*"([^"]+)"', html or ''):
        add(match.group(1))
    return found


def _fetch_dzen_html(url: str) -> str:
    headers = {
        'User-Agent': (
            'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
            '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
        ),
        'Accept': 'text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8',
        'Accept-Language': 'ru-RU,ru;q=0.9',
    }
    try:
        # Do not follow Yandex SSO redirects — keep the first useful body.
        with _httpx.Client(timeout=15.0, follow_redirects=False, headers=headers) as client:
            response = client.get(url)
            hops = 0
            while response.is_redirect and hops < 5:
                location = response.headers.get('location') or ''
                if 'sso.passport.yandex' in location or 'sso.dzen.ru' in location:
                    break
                response = client.get(_httpx.URL(url).join(location))
                hops += 1
                url = str(response.url)
            if response.status_code >= 400:
                return ''
            text = response.text or ''
            if 'sso.passport.yandex' in text and 'avatars.mds.yandex.net' not in text:
                return ''
            if not _extract_dzen_image_urls(text) and len(text) < 1200:
                return ''
            return text
    except _httpx.HTTPError:
        _providers_common._log.warning('Dzen fetch failed for %s', url)
        return ''


def dzen_photos_for_links(links: list[dict], limit: int = _MAX_DZEN_PHOTOS) -> list[dict]:
    """Soft-scrape article images from Dzen links in the description."""
    if limit <= 0:
        return []
    photos: list[dict] = []
    seen: set[str] = set()
    for link in links:
        if len(photos) >= limit:
            break
        url = str(link.get('url') or '')
        if not _providers_urls._is_dzen_url(url):
            continue
        html = _fetch_dzen_html(url)
        if not html:
            continue
        title = str(link.get('title') or 'Фото из Дзена')[:300]
        for image in _extract_dzen_image_urls(html):
            if len(photos) >= limit:
                break
            key = image.rstrip('/').casefold()
            if key in seen:
                continue
            seen.add(key)
            photos.append({
                'title': title,
                'image_url': image,
                'thumbnail_url': image,
                'source_url': url[:2000],
                'engine': 'dzen',
                'score': 11.0,
                'query': url,
            })
    return photos
