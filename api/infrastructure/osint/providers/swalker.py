"""Swalker gallery extraction from public object pages."""
from __future__ import annotations

import httpx as _httpx
import infrastructure.osint.providers.common as _providers_common
import infrastructure.osint.providers.generic as _providers_generic
import infrastructure.osint.providers.urls as _providers_urls
import re as _re
import urllib.parse as _urllib_parse


_MAX_SWALKER_PHOTOS = 12
_SWALKER_UPLOAD_RE = _re.compile(
    r'(?:https?:)?(?://(?:www\.)?swalker\.(?:ru|org))?(/uploads/posts/\d{4}-\d{2}/(?:thumbs/)?'
    r'[^\"\'\s<>]+\.(?:jpe?g|png|webp))',
    _re.IGNORECASE,
)
_SWALKER_FOLDER_RE = _re.compile(r'/uploads/posts/(\d{4}-\d{2})/', _re.IGNORECASE)


def _normalize_swalker_image(url: str, page_url: str = 'https://swalker.ru/') -> str | None:
    text = str(url or '').strip().replace('\\/', '/')
    if text.startswith('//'):
        text = 'https:' + text
    absolute = _urllib_parse.urljoin(page_url, text)
    # Prefer full-size gallery files over CMS thumbs.
    absolute = _re.sub(
        r'(/uploads/posts/\d{4}-\d{2}/)thumbs/',
        r'\1',
        absolute,
        flags=_re.IGNORECASE,
    )
    parsed = _providers_common._http_url(absolute)
    if not parsed:
        return None
    lower = parsed.casefold()
    if '/uploads/posts/' not in lower:
        return None
    if not _re.search(r'\.(jpe?g|png|webp)(\?|$)', lower):
        return None
    if not _providers_urls._is_swalker_url(parsed):
        # Relative /uploads/… resolved against swalker host above.
        host = (_urllib_parse.urlparse(parsed).hostname or '').casefold()
        if 'swalker.' not in host:
            return None
    return parsed


def _extract_swalker_image_urls(html: str, page_url: str) -> list[str]:
    """Pull article gallery photos; ignore sidebar thumbs from other posts."""
    found: list[str] = []
    seen: set[str] = set()
    folders: list[str] = []

    def add(raw: object) -> None:
        url = _normalize_swalker_image(str(raw or ''), page_url)
        if not url:
            return
        key = url.rstrip('/').casefold()
        if key in seen:
            return
        seen.add(key)
        found.append(url)
        folder = _SWALKER_FOLDER_RE.search(url)
        if folder:
            folders.append(folder.group(1))

    for match in _providers_common._OG_IMAGE_RE.finditer(html or ''):
        add(match.group(1) or match.group(2))
    # Highslide / lightbox links point at full-size report photos
    # (relative /uploads/… and absolute https://swalker.ru/uploads/…).
    for match in _re.finditer(
        r'(?:href|src)=["\']([^"\']*uploads/posts/[^"\']+)["\']',
        html or '',
        _re.IGNORECASE,
    ):
        add(match.group(1))
    if len(found) <= 1:
        for match in _SWALKER_UPLOAD_RE.finditer(html or ''):
            add(match.group(1))

    if not found:
        return []
    # Keep the article folder (from og:image / first gallery), drop other posts.
    primary = folders[0] if folders else None
    if primary:
        primary_urls = [url for url in found if f'/uploads/posts/{primary}/' in url.casefold()]
        if primary_urls:
            return primary_urls
    return found


def _fetch_swalker_html(url: str) -> str:
    try:
        with _httpx.Client(
            timeout=15.0,
            follow_redirects=True,
            headers=_providers_generic._GENERIC_BROWSER_HEADERS,
        ) as client:
            response = client.get(url)
            if response.status_code >= 400:
                return ''
            text = response.text or ''
            if len(text) < 400:
                return ''
            return text
    except _httpx.HTTPError:
        _providers_common._log.warning('Swalker fetch failed for %s', url)
        return ''


def swalker_photos_for_links(
    links: list[dict],
    limit: int = _MAX_SWALKER_PHOTOS,
) -> list[dict]:
    """Soft-scrape report gallery photos from Swalker article links."""
    if limit <= 0:
        return []
    photos: list[dict] = []
    seen: set[str] = set()
    seen_pages: set[str] = set()
    for link in links:
        if len(photos) >= limit:
            break
        url = str(link.get('url') or '')
        if not url or not _providers_urls._is_swalker_url(url):
            continue
        page_key = url.rstrip('/').casefold()
        if page_key in seen_pages:
            continue
        seen_pages.add(page_key)
        html = _fetch_swalker_html(url)
        if not html:
            continue
        title = (
            str(link.get('title') or '').strip()
            or _providers_generic._generic_title_from_html(html)
            or 'Фото со Swalker'
        )[:300]
        for image in _extract_swalker_image_urls(html, url):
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
                'engine': 'swalker',
                'score': 12.0,
                'query': url,
            })
    return photos
