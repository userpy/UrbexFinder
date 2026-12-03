"""YouTube video thumbnail extraction from source links."""
from __future__ import annotations

import infrastructure.osint.providers.urls as _providers_urls


_MAX_YOUTUBE_PHOTOS = 12


def youtube_photos_for_links(
    links: list[dict],
    limit: int = _MAX_YOUTUBE_PHOTOS,
) -> list[dict]:
    """Use public YouTube thumbnails for video links (no page scrape)."""
    if limit <= 0:
        return []
    photos: list[dict] = []
    seen: set[str] = set()
    for link in links:
        if len(photos) >= limit:
            break
        url = str(link.get('url') or '')
        video_id = _providers_urls._youtube_video_id(url)
        if not video_id or video_id in seen:
            continue
        seen.add(video_id)
        image = f'https://i.ytimg.com/vi/{video_id}/hqdefault.jpg'
        title = (str(link.get('title') or '').strip() or 'Видео на YouTube')[:300]
        photos.append({
            'title': title,
            'image_url': image,
            'thumbnail_url': image,
            'source_url': f'https://www.youtube.com/watch?v={video_id}',
            'engine': 'youtube',
            'score': 11.5,
            'query': url,
        })
    return photos
