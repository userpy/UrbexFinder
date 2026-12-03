"""VK API and public-page extraction for source descriptions and photographs."""
from __future__ import annotations

import httpx as _httpx
import infrastructure.osint.providers.common as _providers_common
import infrastructure.osint.providers.urls as _providers_urls
import infrastructure.osint.providers.vk_album as _providers_vk_album
import re as _re
import urllib.parse as _urllib_parse


_VK_API = 'https://api.vk.com/method'
_VK_VERSION = '5.199'
_MAX_VK_PHOTOS = 12
_MAX_VK_SOURCES = 8
_MAX_VK_WALL_POSTS = 5
_VK_BROWSER_HEADERS = {
    'User-Agent': (
        'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
        '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
    ),
    'Accept': 'text/html,application/xhtml+xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'ru-RU,ru;q=0.9,en;q=0.8',
}
_VK_JSON_URL_RE = _re.compile(
    r'"url"\s*:\s*"(https:(?:\\/|/){2}(?:sun\d+-[\w.-]+|[\w.-]+)\.(?:userapi\.com|vkuserphoto\.ru)(?:\\/|/)[^"]+)"',
    _re.IGNORECASE,
)
_VK_DESC_RE = _re.compile(r'"description"\s*:\s*"((?:\\.|[^"\\]){8,800})"')
_VK_TEXT_RE = _re.compile(r'"text"\s*:\s*"((?:\\.|[^"\\]){20,1200})"')
_VK_NAME_RE = _re.compile(r'"name"\s*:\s*"((?:\\.|[^"\\]){2,200})"')
_VK_IMG_SKIP = (
    'emoji', 'sticker', 'deactivated', 'camera_50', 'camera_100',
    'gift', 'icon', 'logo', 'composite_activity',
)


def _vk_call(token: str, method: str, **params) -> dict | list | None:
    try:
        response = _httpx.get(
            f'{_VK_API}/{method}',
            params={**params, 'access_token': token, 'v': _VK_VERSION},
            timeout=12.0,
            follow_redirects=False,
        )
        response.raise_for_status()
        payload = response.json()
    except (_httpx.HTTPError, ValueError, TypeError):
        _providers_common._log.warning('VK API %s failed', method)
        return None
    if not isinstance(payload, dict):
        return None
    if payload.get('error'):
        _providers_common._log.warning('VK API %s error: %s', method, payload['error'].get('error_msg'))
        return None
    return payload.get('response')


def _best_size_url(photo: dict) -> str | None:
    sizes = photo.get('sizes')
    if isinstance(sizes, list) and sizes:
        best = max(
            (row for row in sizes if isinstance(row, dict) and row.get('url')),
            key=lambda row: int(row.get('width') or 0) * int(row.get('height') or 0),
            default=None,
        )
        if best:
            return _providers_common._http_url(best.get('url'))
    for key in ('photo_2560', 'photo_1280', 'photo_807', 'photo_604', 'photo_130'):
        url = _providers_common._http_url(photo.get(key))
        if url:
            return url
    return None


def _photo_item(photo: dict, query: str) -> dict | None:
    image = _best_size_url(photo)
    if not image:
        return None
    owner = photo.get('owner_id')
    photo_id = photo.get('id')
    source = (
        f'https://vk.com/photo{owner}_{photo_id}'
        if owner is not None and photo_id is not None
        else image
    )
    title = str(photo.get('text') or '').strip() or 'Фото из VK'
    return {
        'title': title[:300],
        'image_url': image,
        'thumbnail_url': image,
        'source_url': source[:2000],
        'engine': 'vk',
        'score': 12.0,
        'query': query,
    }


def _parse_owner_album(path: str) -> tuple[int, str | int] | None:
    # album-123_456 / album123_456
    match = _re.fullmatch(r'album(-?\d+)_(\d+)', path)
    if match:
        return int(match.group(1)), int(match.group(2))
    return None


def _parse_owner_photo(path: str) -> tuple[int, int] | None:
    match = _re.fullmatch(r'photo(-?\d+)_(\d+)', path)
    if match:
        return int(match.group(1)), int(match.group(2))
    return None


def _parse_club_id(path: str) -> int | None:
    for prefix in ('club', 'public', 'event'):
        if path.startswith(prefix) and path[len(prefix):].isdigit():
            return int(path[len(prefix):])
    return None


def _resolve_screen_name(token: str, screen_name: str) -> int | None:
    data = _vk_call(token, 'utils.resolveScreenName', screen_name=screen_name)
    if not isinstance(data, dict):
        return None
    object_id = data.get('object_id')
    kind = data.get('type')
    if not isinstance(object_id, int):
        return None
    if kind in ('group', 'page', 'event'):
        return -object_id
    if kind == 'user':
        return object_id
    return None


def _owner_from_vk_url(token: str, url: str) -> tuple[int, str | int] | None:
    """Return (owner_id, album_id) for photos.get, or None."""
    path = _providers_urls._vk_path(url)
    if not path:
        return None
    album = _parse_owner_album(path)
    if album:
        return album
    club = _parse_club_id(path.split('/')[0])
    if club:
        return -club, 'wall'
    # wall-123_456 — still use wall album of the owner
    wall = _re.fullmatch(r'wall(-?\d+)_\d+', path)
    if wall:
        return int(wall.group(1)), 'wall'
    # Single path segment screen name (skip reserved)
    segment = path.split('/')[0]
    if segment and not segment.startswith(('album', 'photo', 'wall', 'video', 'topic')):
        owner = _resolve_screen_name(token, segment)
        if owner is not None:
            return owner, 'wall'
    return None


def _photos_get(token: str, owner_id: int, album_id: str | int, count: int) -> list[dict]:
    data = _vk_call(
        token,
        'photos.get',
        owner_id=owner_id,
        album_id=album_id,
        count=count,
        rev=1,
        photo_sizes=1,
    )
    if not isinstance(data, dict):
        return []
    items = data.get('items') or []
    return [row for row in items if isinstance(row, dict)]


def _photos_get_by_id(token: str, owner_id: int, photo_id: int) -> list[dict]:
    data = _vk_call(token, 'photos.getById', photos=f'{owner_id}_{photo_id}', photo_sizes=1)
    if isinstance(data, list):
        return [row for row in data if isinstance(row, dict)]
    return []


def _vk_public_page_url(url: str) -> str:
    """Prefer vk.ru for anonymous public pages."""
    parsed = _urllib_parse.urlparse(url)
    path = parsed.path or '/'
    host = 'vk.ru'
    return f'https://{host}{path}'


def _vk_unescape(text: str) -> str:
    value = (text or '').replace('\\/', '/').replace('\\"', '"').replace('\\n', '\n')
    if '\\u' in value:
        try:
            return value.encode('utf-8').decode('unicode_escape')
        except UnicodeDecodeError:
            return value
    return value


def _fetch_vk_html(url: str) -> str:
    page = _vk_public_page_url(url)
    try:
        with _httpx.Client(
            timeout=18.0,
            follow_redirects=True,
            headers=_VK_BROWSER_HEADERS,
        ) as client:
            response = client.get(page)
            if response.status_code >= 400:
                return ''
            text = response.text or ''
            if len(text) < 800:
                return ''
            if 'что-то пошло не так' in text.casefold() and 'userapi.com' not in text:
                return ''
            return text
    except _httpx.HTTPError:
        _providers_common._log.warning('VK HTML fetch failed for %s', page)
        return ''


def _vk_image_ok(url: str) -> bool:
    lower = url.casefold()
    if not lower.startswith('https://'):
        return False
    host = (_urllib_parse.urlparse(url).hostname or '').lower()
    if not any(host == domain or host.endswith('.' + domain)
               for domain in ('userapi.com', 'vkuserphoto.ru')):
        return False
    if any(skip in lower for skip in _VK_IMG_SKIP):
        return False
    if not _re.search(r'\.(jpe?g|png|webp)(\?|$)', lower):
        return False
    return True


def _vk_image_rank(url: str) -> tuple[int, int]:
    lower = url.casefold()
    score = 0
    if '/impg/' in lower:
        score += 8
    if '/s/v1/' in lower:
        score += 2
    if 'quality=' in lower:
        score += 1
    if _re.search(r'(?:720|960|1080|1280|2560)', lower):
        score += 4
    if 'as=32x32' in lower and not _re.search(r'(?:360|720|1080|1280)', lower):
        score -= 5
    return score, len(url)


def _extract_vk_image_urls(html: str) -> list[str]:
    best: dict[str, str] = {}
    from selectolax.parser import HTMLParser
    raw_urls = [match.group(1) for match in _VK_JSON_URL_RE.finditer(html or '')]
    for node in HTMLParser(html or '').css('img'):
        raw_urls.extend(node.attributes.get(attr, '') for attr in ('src', 'data-src', 'data-original'))
    for raw in raw_urls:
        url = _providers_common._http_url(_vk_unescape(raw))
        if not url or not _vk_image_ok(url):
            continue
        path = _urllib_parse.urlparse(url).path.casefold()
        previous = best.get(path)
        if previous is None or _vk_image_rank(url) > _vk_image_rank(previous):
            best[path] = url
    ranked = sorted(best.values(), key=_vk_image_rank, reverse=True)
    return ranked


def _extract_vk_texts(html: str) -> tuple[str, str, list[str]]:
    """Return (name, description, wall texts) from public group HTML."""
    name = ''
    for match in _VK_NAME_RE.finditer(html or ''):
        candidate = _vk_unescape(match.group(1)).strip()
        if candidate and candidate.casefold() not in {'vk', 'vkontakte'}:
            name = candidate
            break
    description = ''
    for match in _VK_DESC_RE.finditer(html or ''):
        candidate = _vk_unescape(match.group(1)).strip()
        if candidate and 'что-то пошло не так' not in candidate.casefold():
            description = candidate
            break
    posts: list[str] = []
    seen: set[str] = set()
    for match in _VK_TEXT_RE.finditer(html or ''):
        text = _vk_unescape(match.group(1)).strip()
        if not text or 'что-то пошло не так' in text.casefold():
            continue
        key = text[:120].casefold()
        if key in seen:
            continue
        seen.add(key)
        posts.append(text)
        if len(posts) >= _MAX_VK_WALL_POSTS:
            break
    return name, description, posts


def _vk_html_photos_for_url(url: str, *, title: str, limit: int, seen: set[str]) -> list[dict]:
    html = _fetch_vk_html(url)
    if not html:
        return []
    if _parse_owner_album(_providers_urls._vk_path(url)):
        album = _providers_vk_album.parse_vk_album(html, url)
        photos = []
        for image in album['photos']:
            if len(photos) >= limit:
                break
            if image in seen:
                continue
            seen.add(image)
            photos.append({
                'title': album['title'] or title or 'Фото альбома VK',
                'image_url': image, 'thumbnail_url': image,
                'source_url': url, 'engine': 'vk', 'scope': 'album',
                'score': 12.0, 'query': url,
            })
        return photos
    name, _, _ = _extract_vk_texts(html)
    label = (title or name or 'Фото из VK')[:300]
    photos: list[dict] = []
    for image in _extract_vk_image_urls(html):
        if len(photos) >= limit:
            break
        key = image.rstrip('/').casefold()
        if key in seen:
            continue
        seen.add(key)
        photos.append({
            'title': label,
            'image_url': image,
            'thumbnail_url': image,
            'source_url': _vk_public_page_url(url)[:2000],
            'engine': 'vk',
            'score': 11.0,
            'query': url,
        })
    return photos


def _vk_html_sources_for_url(url: str, *, title: str, limit: int, seen: set[str]) -> list[dict]:
    html = _fetch_vk_html(url)
    if not html:
        return []
    name, description, posts = _extract_vk_texts(html)
    page = _vk_public_page_url(url)
    items: list[dict] = []

    def add(item: dict) -> None:
        if len(items) >= limit:
            return
        key = str(item.get('url') or '').rstrip('/').casefold()
        if not key or key in seen:
            return
        seen.add(key)
        items.append(item)

    if description or name:
        add(_vk_source_item(
            title=f'VK: {(name or title or "Группа").strip()}',
            url=page,
            snippet=description or 'Публичная группа VK.',
            query=url,
            score=12.0,
        ))
    for index, text in enumerate(posts):
        if len(items) >= limit:
            break
        post_title = text.split('\n', 1)[0].strip() or 'Пост VK'
        add(_vk_source_item(
            title=post_title[:300],
            url=f'{page}#post-{index + 1}',
            snippet=text,
            query=url,
            score=11.0,
        ))
    return items


def vk_photos_for_links(token: str, links: list[dict], limit: int = _MAX_VK_PHOTOS) -> list[dict]:
    """Fetch photos for VK links via API when possible, else public HTML scrape."""
    if limit <= 0:
        return []
    photos: list[dict] = []
    seen: set[str] = set()
    for link in links:
        if len(photos) >= limit:
            break
        url = str(link.get('url') or '')
        if not _providers_urls._is_vk_url(url):
            continue
        path = _providers_urls._vk_path(url)
        rows: list[dict] = []
        group_owner = None
        if _parse_owner_album(path):
            album_photos = _vk_html_photos_for_url(
                url, title=str(link.get('title') or ''),
                limit=limit - len(photos), seen=seen,
            )
            if album_photos:
                photos.extend(album_photos)
                continue
        if token:
            single = _parse_owner_photo(path)
            if single:
                rows = _photos_get_by_id(token, single[0], single[1])
            else:
                target = _owner_from_vk_url(token, url)
                if target:
                    owner_id, album_id = target
                    if _providers_urls.is_vk_group_url(url) and owner_id < 0:
                        group_owner = owner_id
                    rows = _photos_get(token, owner_id, album_id, min(limit, _MAX_VK_PHOTOS))
        for row in rows:
            if len(photos) >= limit:
                break
            if group_owner is not None and row.get('owner_id') != group_owner:
                continue
            item = _photo_item(row, url)
            if not item:
                continue
            if group_owner is not None:
                item.update(photo_page_url=item['source_url'], source_url=url, scope='group')
            key = item['image_url'].rstrip('/').casefold()
            if key in seen:
                continue
            seen.add(key)
            photos.append(item)
        if len(photos) >= limit:
            break
        # Public groups open without login — scrape wall images when API is blocked.
        photos.extend(_vk_html_photos_for_url(
            url,
            title=str(link.get('title') or ''),
            limit=limit - len(photos),
            seen=seen,
        ))
    return photos


def _owner_id_from_vk_url(token: str, url: str) -> int | None:
    path = _providers_urls._vk_path(url)
    single = _parse_owner_photo(path)
    if single:
        return single[0]
    if token:
        target = _owner_from_vk_url(token, url)
        if target:
            return target[0]
    club = _parse_club_id(path.split('/')[0] if path else '')
    if club:
        return -club
    return None


def _groups_get_by_id(token: str, group_id: int) -> dict | None:
    data = _vk_call(
        token,
        'groups.getById',
        group_id=group_id,
        fields='description,status,activity,members_count',
    )
    if isinstance(data, list) and data and isinstance(data[0], dict):
        return data[0]
    if isinstance(data, dict):
        groups = data.get('groups')
        if isinstance(groups, list) and groups and isinstance(groups[0], dict):
            return groups[0]
    return None


def _wall_get(token: str, owner_id: int, count: int) -> list[dict]:
    data = _vk_call(
        token,
        'wall.get',
        owner_id=owner_id,
        count=count,
        filter='owner',
    )
    if not isinstance(data, dict):
        return []
    items = data.get('items') or []
    return [row for row in items if isinstance(row, dict)]


def _vk_source_item(
    *,
    title: str,
    url: str,
    snippet: str,
    query: str,
    score: float = 11.0,
) -> dict:
    return {
        'title': (title or 'VK').strip()[:300] or 'VK',
        'url': url[:2000],
        'snippet': (snippet or '').strip()[:800],
        'engine': 'vk',
        'category': 'vk',
        'score': score,
        'query': query,
    }


def vk_sources_for_links(
    token: str,
    links: list[dict],
    limit: int = _MAX_VK_SOURCES,
) -> list[dict]:
    """Pull group description + wall posts via API or public HTML scrape."""
    if limit <= 0:
        return []
    items: list[dict] = []
    seen: set[str] = set()
    seen_owners: set[int] = set()
    scraped_urls: set[str] = set()

    def add(item: dict) -> None:
        if len(items) >= limit:
            return
        key = str(item.get('url') or '').rstrip('/').casefold()
        if not key or key in seen:
            return
        seen.add(key)
        items.append(item)

    for link in links:
        if len(items) >= limit:
            break
        url = str(link.get('url') or '')
        if not _providers_urls._is_vk_url(url):
            continue
        album = _parse_owner_album(_providers_urls._vk_path(url))
        if album:
            # An object album is not evidence about the owner's whole group.
            # Never replace it with group metadata or unrelated recent posts.
            parsed = _providers_vk_album.parse_vk_album(_fetch_vk_html(url), url)
            if parsed['title']:
                add(_vk_source_item(
                    title=parsed['title'], url=url,
                    snippet=parsed['description'], query=url,
                ))
            elif token:
                owner_id, album_id = album
                data = _vk_call(token, 'photos.getAlbums', owner_id=owner_id, album_ids=album_id)
                rows = data.get('items', []) if isinstance(data, dict) else []
                for row in rows:
                    if not isinstance(row, dict) or str(row.get('id')) != str(album_id):
                        continue
                    add(_vk_source_item(
                        title=str(row.get('title') or 'Альбом VK'), url=url,
                        snippet=str(row.get('description') or ''), query=url,
                    ))
            continue
        got_api = False
        owner_id = _owner_id_from_vk_url(token, url) if token else None
        if owner_id is not None and owner_id not in seen_owners and token:
            seen_owners.add(owner_id)
            if owner_id < 0:
                group = _groups_get_by_id(token, -owner_id)
                if group:
                    got_api = True
                    name = str(group.get('name') or link.get('title') or 'Группа VK').strip()
                    description = str(group.get('description') or '').strip()
                    status = str(group.get('status') or '').strip()
                    activity = str(group.get('activity') or '').strip()
                    snippet_parts = [part for part in (description, status, activity) if part]
                    page = url if _providers_urls.is_vk_group_url(url) else f'https://vk.com/club{-owner_id}'
                    add(_vk_source_item(
                        title=f'VK: {name}',
                        url=page,
                        snippet=' '.join(snippet_parts) or 'Группа VK из описания места.',
                        query=url,
                        score=12.0,
                    ))

            for post in _wall_get(token, owner_id, _MAX_VK_WALL_POSTS):
                if len(items) >= limit:
                    break
                text = str(post.get('text') or '').strip()
                if not text:
                    continue
                got_api = True
                post_id = post.get('id')
                post_url = (
                    f'https://vk.com/wall{owner_id}_{post_id}'
                    if post_id is not None
                    else url
                )
                title = text.split('\n', 1)[0].strip() or 'Пост VK'
                add(_vk_source_item(
                    title=title[:300],
                    url=post_url,
                    snippet=text,
                    query=url,
                    score=11.0,
                ))

        if got_api or url.rstrip('/').casefold() in scraped_urls:
            continue
        scraped_urls.add(url.rstrip('/').casefold())
        for item in _vk_html_sources_for_url(
            url,
            title=str(link.get('title') or ''),
            limit=limit - len(items),
            seen=seen,
        ):
            items.append(item)
            if len(items) >= limit:
                break
    return items
