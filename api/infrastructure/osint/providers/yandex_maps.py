"""Yandex Maps organization discovery and photograph galleries."""
from __future__ import annotations

import html as _html
import httpx as _httpx
import infrastructure.osint.providers.common as _providers_common
import infrastructure.osint.providers.urls as _providers_urls
import infrastructure.osint.providers.yandex_gallery as _providers_yandex_gallery
import infrastructure.osint.sources.identity as _sources_identity
import infrastructure.osint.sources.profile as _sources_profile
import re as _re
import urllib.parse as _urllib_parse


_MAX_YMAPS_PHOTOS = 12
_YMAPS_ALTAY_RE = _re.compile(
    r'https://avatars\.mds\.yandex\.net/get-altay/(?P<bucket>\d+)/(?P<photo>[0-9a-f]+)',
    _re.IGNORECASE,
)
_YMAPS_BROWSER_HEADERS = {
    'User-Agent': (
        'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
        '(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36'
    ),
    'Accept': 'text/html,application/xhtml+xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'ru-RU,ru;q=0.9,en;q=0.8',
}
_YMAPS_NAME_STOP = frozenset({
    'лагерь', 'база', 'завод', 'фабрика', 'школа', 'дом', 'усадьба', 'парк',
    'площадка', 'территория', 'пионерский', 'детский', 'заброшенный', 'бывший',
    'бывшая', 'объект', 'место', 'здание', 'корпус', 'комплекс', 'центр',
    'церковь', 'храм', 'собор', 'часовня', 'монастырь',
    'казанской', 'казанская', 'казанский', 'иконы', 'божией', 'божьей', 'матери',
    'пресвятой', 'богородицы', 'православный', 'православная',
})


def _ymaps_org_page_url(slug: str, oid: str, *, gallery: bool = True) -> str:
    path = f'/maps/org/{slug}/{oid}/'
    if gallery:
        path = f'{path}gallery/'
    return f'https://yandex.com{path}'


def _normalize_altay_url(bucket: str, photo: str, *, size: str = 'XXL_height') -> str:
    return f'https://avatars.mds.yandex.net/get-altay/{bucket}/{photo}/{size}'


def _extract_ymaps_altay_urls(html: str) -> list[str]:
    found: list[str] = []
    seen: set[str] = set()
    for match in _YMAPS_ALTAY_RE.finditer(html or ''):
        key = f"{match.group('bucket')}/{match.group('photo')}".casefold()
        if key in seen:
            continue
        seen.add(key)
        found.append(_normalize_altay_url(match.group('bucket'), match.group('photo')))
    return found


def _ymaps_org_from_html(html: str) -> tuple[str, str] | None:
    canonical = _re.search(
        r'<link[^>]+rel=["\']canonical["\'][^>]+href=["\']([^"\']+)["\']',
        html or '',
        _re.IGNORECASE,
    )
    if canonical:
        org = _providers_urls._ymaps_org_from_url(canonical.group(1))
        if org:
            return org
    match = _providers_urls._YMAPS_ORG_RE.search(html or '')
    if match:
        return match.group('slug'), match.group('oid')
    return None


def _ymaps_title_from_html(html: str) -> str:
    for pattern in (
        r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']',
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:title["\']',
        r'"title"\s*:\s*"([^"\\]{2,120})"',
    ):
        match = _re.search(pattern, html or '', _re.IGNORECASE)
        if match:
            title = match.group(1).strip()
            if title:
                return title[:300]
    return ''


def _ymaps_search_result_title(html: str, oid: str) -> str:
    marker = _re.search(r'\bdata-id=["\']' + _re.escape(oid) + r'["\']', html or '')
    if not marker:
        return ''
    result = (html or '')[marker.start():marker.start() + 12000]
    for pattern in (
        r'<div[^>]*class=["\'][^"\']*search-business-snippet-view__title[^"\']*["\'][^>]*>(.*?)</div>',
        r'<a[^>]*class=["\'][^"\']*link-overlay[^"\']*["\'][^>]*aria-label=["\']([^"\']+)["\']',
    ):
        match = _re.search(pattern, result, _re.IGNORECASE | _re.DOTALL)
        if match:
            title = _html.unescape(_re.sub(r'<[^>]*>', ' ', match.group(1)))
            title = _re.sub(r'\s+', ' ', title).strip()
            if title:
                return title[:300]
    return ''


def _ymaps_name_tokens(text: str) -> set[str]:
    tokens = {
        token for token in _re.findall(r'[а-яёa-z0-9]{3,}', (text or '').casefold())
        if token not in _YMAPS_NAME_STOP
    }
    return tokens


def _ymaps_names_match(place_name: str, org_title: str) -> bool:
    place = (place_name or '').strip()
    title = (org_title or '').strip()
    if not place or not title:
        return False
    place_cf = place.casefold()
    title_cf = title.casefold()
    if place_cf in title_cf or title_cf in place_cf:
        return True
    left = _ymaps_name_tokens(place)
    right = _ymaps_name_tokens(title)
    if not left or not right:
        return False
    shared = left & right
    if not shared:
        return False
    # Require a distinctive shared token (len>=4) when the place has one.
    distinctive = {token for token in left if len(token) >= 4}
    if distinctive:
        return bool(distinctive & right)
    return bool(shared)


def _fetch_ymaps_html(url: str) -> str:
    try:
        with _httpx.Client(
            timeout=18.0,
            follow_redirects=True,
            headers=_YMAPS_BROWSER_HEADERS,
        ) as client:
            response = client.get(url)
            if response.status_code >= 400:
                return ''
            text = response.text or ''
            if len(text) < 800 and 'get-altay' not in text:
                return ''
            return text
    except _httpx.HTTPError:
        _providers_common._log.warning('Yandex Maps fetch failed for %s', url)
        return ''


def _ymaps_photos_from_org(
    slug: str,
    oid: str,
    *,
    title: str,
    source_url: str,
    limit: int,
    seen: set[str],
) -> list[dict]:
    photos: list[dict] = []
    html = _fetch_ymaps_html(_ymaps_org_page_url(slug, oid, gallery=True))
    if not html or not _extract_ymaps_altay_urls(html):
        html = _fetch_ymaps_html(_ymaps_org_page_url(slug, oid, gallery=False))
    if not html:
        return []
    gallery = _providers_yandex_gallery.org_gallery(html, oid, source_url)
    if gallery == {}:
        return []
    if gallery is not None:
        images = _extract_ymaps_altay_urls(' '.join(gallery['templates']))
        label = gallery['identity']['title'] or title or 'Фото с Яндекс.Карт'
    else:
        # Older/static pages need a matching canonical organization URL.
        canonical = _ymaps_org_from_html(html)
        if not canonical or canonical[1] != oid:
            return []
        images = _extract_ymaps_altay_urls(html)
        label = title or _ymaps_title_from_html(html) or 'Фото с Яндекс.Карт'
    for image in images:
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
            'source_url': source_url[:2000],
            'engine': 'yandex_maps',
            'score': 11.5,
            'query': source_url,
            'gallery_scope': 'organization',
            'gallery_source_key': _sources_identity.source_key(source_url),
            **({'page_identity': gallery['identity']} if gallery is not None else {}),
        })
    return photos


def yandex_maps_photos_for_links(
    links: list[dict],
    limit: int = _MAX_YMAPS_PHOTOS,
) -> list[dict]:
    """Soft-scrape org gallery photos from Yandex Maps links in the description."""
    if limit <= 0:
        return []
    photos: list[dict] = []
    seen: set[str] = set()
    for link in links:
        if len(photos) >= limit:
            break
        url = str(link.get('url') or '')
        org = _providers_urls._ymaps_org_from_url(url)
        if not org:
            continue
        slug, oid = org
        batch = _ymaps_photos_from_org(
            slug,
            oid,
            title=str(link.get('title') or ''),
            source_url=url,
            limit=limit - len(photos),
            seen=seen,
        )
        photos.extend(batch)
    return photos


def yandex_maps_photos_for_place(
    place: dict,
    limit: int = _MAX_YMAPS_PHOTOS,
) -> list[dict]:
    """Resolve org near place coords by name and soft-scrape its Maps gallery."""
    if limit <= 0:
        return []
    profile = _sources_profile.build_place_profile(place)
    name = profile.search_name
    if not profile.point:
        return []
    lat, lon = profile.point
    if not name or not _ymaps_name_tokens(name):
        return []
    query = _urllib_parse.urlencode({
        'text': name,
        'll': f'{lon},{lat}',
        'z': '15',
        'mode': 'search',
    }, quote_via=_urllib_parse.quote)
    search_url = f'https://yandex.com/maps/?{query}'
    html = _fetch_ymaps_html(search_url)
    if not html:
        return []
    org = _ymaps_org_from_html(html)
    if not org:
        return []
    slug, oid = org
    title = _ymaps_search_result_title(html, oid) or _ymaps_title_from_html(html)
    org_label = title or slug.replace('_', ' ')
    if not any(_ymaps_names_match(value, org_label) for value in (name, *profile.identity_names)):
        return []
    # Drop famous namesakes in other cities (Казань vs «Казанской» church in Ryazan).
    address_blob = ' '.join(
        str(place.get(key) or '')
        for key in ('full_address', 'region', 'name')
    ).casefold()
    org_blob = f'{org_label} {slug}'.casefold()
    for foreign_city in (
        'казань', 'вахитовск', 'москва', 'санкт-петербург', 'петербург',
        'екатеринбург', 'новосибирск',
    ):
        if foreign_city in org_blob and foreign_city not in address_blob:
            return []
    source = _ymaps_org_page_url(slug, oid, gallery=False)
    # Fetch the organization gallery; search pages also contain unrelated images.
    seen: set[str] = set()
    return _ymaps_photos_from_org(
        slug,
        oid,
        title=title or name,
        source_url=source,
        limit=limit,
        seen=seen,
    )
