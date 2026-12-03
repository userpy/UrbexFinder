"""Deduplication and fair merging of source and image-result batches."""

import infrastructure.osint.limits as _limits


def _sources_from_photos(photos: list[dict]) -> list[dict]:
    """When general search is empty, still surface photo landing pages as sources."""
    items: list[dict] = []
    seen: set[str] = set()
    for photo in photos:
        url = str(photo.get('source_url') or '').rstrip('/').casefold()
        if not url or url in seen:
            continue
        seen.add(url)
        items.append({
            'title': photo.get('title') or 'Источник фото',
            'url': photo['source_url'],
            'snippet': 'Страница источника изображения из открытого поиска.',
            'engine': photo.get('engine'),
            'category': 'images',
            'score': photo.get('score'),
            'query': photo.get('query') or '',
        })
        if len(items) >= _limits._MAX_RESULTS:
            break
    return items


def _merge(results: list[tuple[dict, ...]], key_name: str, limit: int) -> list[dict]:
    merged: list[dict] = []
    seen: set[str] = set()
    for batch in results:
        for item in batch:
            key = str(item[key_name]).rstrip('/').casefold()
            if key in seen:
                continue
            seen.add(key)
            merged.append(dict(item))
            if len(merged) >= limit:
                return merged
    return merged


def _merge_round_robin(
    results: list[tuple[dict, ...] | list[dict]],
    key_name: str,
    limit: int,
) -> list[dict]:
    """Interleave batches so Urban3P galleries and web image hits both survive."""
    queues = [list(batch) for batch in results if batch]
    merged: list[dict] = []
    seen: set[str] = set()
    index = 0
    while len(merged) < limit and any(queues):
        queue = queues[index % len(queues)]
        index += 1
        if not queue:
            continue
        item = queue.pop(0)
        key = str(item.get(key_name) or '').rstrip('/').casefold()
        if not key or key in seen:
            continue
        seen.add(key)
        merged.append(dict(item))
    return merged
