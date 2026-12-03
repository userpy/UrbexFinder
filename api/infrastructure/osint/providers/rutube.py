"""Rutube video thumbnails from oEmbed and public-page metadata."""
from __future__ import annotations

import httpx as _httpx
import infrastructure.osint.providers.common as _providers_common
import infrastructure.osint.providers.generic as _providers_generic
import infrastructure.osint.providers.urls as _providers_urls


_MAX_RUTUBE_PHOTOS = 12


def _rutube_thumbnail(video_id: str) -> tuple[str | None, str]:
    """Return (thumbnail_url, title) via Rutube API."""
    try:
        with _httpx.Client(
            timeout=12.0,
            follow_redirects=True,
            headers=_providers_generic._GENERIC_BROWSER_HEADERS,
        ) as client:
            response = client.get(f'https://rutube.ru/api/video/{video_id}/')
            if response.status_code >= 400:
                return None, ''
            data = response.json() if response.content else {}
            if not isinstance(data, dict):
                return None, ''
            thumb = _providers_common._http_url(data.get('thumbnail_url') or data.get('poster_url'))
            title = str(data.get('title') or '').strip()
            return thumb, title
    except (_httpx.HTTPError, ValueError, TypeError):
        _providers_common._log.warning('Rutube API fetch failed for %s', video_id)
        return None, ''


def rutube_photos_for_links(
    links: list[dict],
    limit: int = _MAX_RUTUBE_PHOTOS,
) -> list[dict]:
    """Fetch Rutube video posters for video links."""
    if limit <= 0:
        return []
    photos: list[dict] = []
    seen: set[str] = set()
    for link in links:
        if len(photos) >= limit:
            break
        url = str(link.get('url') or '')
        video_id = _providers_urls._rutube_video_id(url)
        if not video_id or video_id in seen:
            continue
        seen.add(video_id)
        image, api_title = _rutube_thumbnail(video_id)
        if not image:
            continue
        title = (
            str(link.get('title') or '').strip()
            or api_title
            or 'Видео на Rutube'
        )[:300]
        source = f'https://rutube.ru/video/{video_id}/'
        photos.append({
            'title': title,
            'image_url': image,
            'thumbnail_url': image,
            'source_url': source,
            'engine': 'rutube',
            'score': 11.5,
            'query': url,
        })
    return photos
