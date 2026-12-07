"""Photo galleries from Urban Explorer public object and post APIs."""
from __future__ import annotations

import json
import re
from urllib.parse import urljoin, urlparse

import httpx

import infrastructure.osint.providers.common as _providers_common


_MAX_URBAN_EXPLORER_PHOTOS = 12
_HOSTS = frozenset({'urban-explorer.ru', 'www.urban-explorer.ru'})
_OBJECT_RE = re.compile(r'/object/(\d+)\b', re.IGNORECASE)
_POST_RE = re.compile(r'/post/(\d+)\b', re.IGNORECASE)
_BBCODE_IMG_RE = re.compile(r'\[img(?:=[^\]]*)?\]([^\[]+)\[/img\]', re.IGNORECASE)
_HTML_IMG_RE = re.compile(r'<img\b[^>]*?\bsrc=["\']([^"\']+)["\']', re.IGNORECASE)


def is_urban_explorer_url(url: str) -> bool:
    host = (urlparse(url).hostname or '').casefold()
    return host in _HOSTS


def object_id(url: str) -> str | None:
    match = _OBJECT_RE.search(url or '')
    return match.group(1) if match else None


def post_id(url: str) -> str | None:
    match = _POST_RE.search(url or '')
    return match.group(1) if match else None


def _normalize_image(url: str, page_url: str) -> str | None:
    absolute = urljoin(page_url, str(url or '').strip().replace('\\/', '/'))
    parsed = _providers_common._http_url(absolute)
    if not parsed:
        return None
    host = (urlparse(parsed).hostname or '').casefold()
    if host not in _HOSTS:
        return None
    path = (urlparse(parsed).path or '').casefold()
    if not re.search(r'\.(?:jpe?g|png|webp)(?:$|\?)', path):
        return None
    return parsed


def _fetch_payload(url: str) -> dict | None:
    oid = object_id(url)
    pid = post_id(url)
    if oid:
        api_url = f'https://urban-explorer.ru/api/objects/{oid}'
        kind = 'object'
    elif pid:
        api_url = f'https://urban-explorer.ru/api/posts/{pid}'
        kind = 'post'
    else:
        return None
    try:
        with httpx.Client(timeout=httpx.Timeout(15.0, connect=5.0), follow_redirects=True) as client:
            response = client.get(api_url)
            if response.status_code >= 400:
                return None
            payload = response.json()
    except (httpx.HTTPError, json.JSONDecodeError, ValueError):
        _providers_common._log.warning('Urban Explorer API fetch failed for %s', api_url, exc_info=True)
        return None
    if not isinstance(payload, dict):
        return None
    payload['_urban_explorer_kind'] = kind
    return payload


def _extract_payload_images(payload: dict, page_url: str) -> tuple[list[str], str, str]:
    kind = str(payload.get('_urban_explorer_kind') or '')
    title = str(payload.get('name') or payload.get('title') or 'Фото с Urban Explorer')[:300]
    raw_images: list[str] = []
    if kind == 'object':
        raw_images.extend(payload.get('images') or [])
        if payload.get('mainImage'):
            raw_images.insert(0, payload['mainImage'])
    else:
        content = str(payload.get('content') or '')
        raw_images.extend(match.group(1) for match in _BBCODE_IMG_RE.finditer(content))
        raw_images.extend(match.group(1) for match in _HTML_IMG_RE.finditer(content))
        if payload.get('image'):
            raw_images.insert(0, payload['image'])

    found: list[str] = []
    seen: set[str] = set()
    for raw in raw_images:
        image = _normalize_image(str(raw), page_url)
        if not image:
            continue
        key = image.rstrip('/').casefold()
        if key in seen:
            continue
        seen.add(key)
        found.append(image)
    return found, title, kind


def urban_explorer_photos_for_links(
    links: list[dict],
    limit: int = _MAX_URBAN_EXPLORER_PHOTOS,
) -> list[dict]:
    """Load complete object/post galleries from Urban Explorer public APIs."""
    if limit <= 0:
        return []
    photos: list[dict] = []
    seen_pages: set[str] = set()
    seen_images: set[str] = set()
    for link in links:
        if len(photos) >= limit:
            break
        url = str(link.get('url') or '')
        if not url or not is_urban_explorer_url(url):
            continue
        if not (object_id(url) or post_id(url)):
            continue
        page_key = url.rstrip('/').casefold()
        if page_key in seen_pages:
            continue
        seen_pages.add(page_key)
        payload = _fetch_payload(url)
        if not payload:
            continue
        images, title, kind = _extract_payload_images(payload, url)
        for image in images:
            if len(photos) >= limit:
                break
            key = image.rstrip('/').casefold()
            if key in seen_images:
                continue
            seen_images.add(key)
            identity = {'title': title, 'source_key': page_key}
            if kind == 'object':
                coords = str(payload.get('exactCoordinates') or '')
                parts = [part.strip() for part in coords.split(',')]
                if len(parts) == 2:
                    identity['latitude'] = parts[0]
                    identity['longitude'] = parts[1]
            photos.append({
                'title': str(link.get('title') or '').strip() or title,
                'image_url': image,
                'thumbnail_url': image,
                'source_url': url[:2000],
                'engine': 'urban_explorer',
                'gallery_scope': kind,
                'page_identity': identity,
                'score': 12.0,
                'query': url,
            })
    return photos
