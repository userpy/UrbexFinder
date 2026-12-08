"""Recognize provider URLs and extract object IDs without network requests."""
from __future__ import annotations

import infrastructure.osint.providers.instagram as _providers_instagram
import re as _re
import urllib.parse as _urllib_parse


_VK_HOSTS = frozenset({'vk.com', 'www.vk.com', 'm.vk.com', 'vk.ru', 'www.vk.ru', 'm.vk.ru'})
_DZEN_HOSTS = frozenset({
    'dzen.ru', 'www.dzen.ru', 'zen.yandex.ru', 'www.zen.yandex.ru',
})
_YMAPS_HOST_SUFFIXES = (
    'yandex.ru', 'yandex.com', 'yandex.by', 'yandex.kz', 'yandex.uz',
)
_URBAN3P_HOSTS = frozenset({'urban3p.ru', 'www.urban3p.ru', 'urban3p.com', 'www.urban3p.com'})
_URBAN3P_OBJECT_RE = _re.compile(
    r'(?:https?:)?//(?:www\.)?urban3p\.(?:ru|com)/object(?P<oid>\d+)\b',
    _re.IGNORECASE,
)
_URBAN3P_BLOG_RE = _re.compile(
    r'(?:https?:)?//(?:www\.)?urban3p\.(?:ru|com)/blogs/(?P<bid>\d+)\b',
    _re.IGNORECASE,
)
_URBAN3P_CDN_OBJECT_RE = _re.compile(
    r'(?:https?:)?//(?:img\d*\.)?urban3p\.ru/up/o/(?P<oid>\d+)/',
    _re.IGNORECASE,
)
_YMAPS_ORG_RE = _re.compile(
    r'/maps/org/(?P<slug>[^/]+)/(?P<oid>\d+)',
    _re.IGNORECASE,
)


def is_vk_group_url(url: str) -> bool:
    if not _is_vk_url(url):
        return False
    path = _vk_path(url)
    return bool(path) and '/' not in path and not _re.match(
        r'(?:album|photo|wall|video|topic)-?\d+_', path,
    )


def _is_vk_url(url: str) -> bool:
    host = (_urllib_parse.urlparse(url).hostname or '').casefold()
    return host in _VK_HOSTS or host.endswith('.vk.com') or host.endswith('.vk.ru')


def _is_dzen_url(url: str) -> bool:
    host = (_urllib_parse.urlparse(url).hostname or '').casefold()
    return host in _DZEN_HOSTS or host.endswith('.dzen.ru') or host.endswith('.zen.yandex.ru')


def _is_urban3p_url(url: str) -> bool:
    host = (_urllib_parse.urlparse(url).hostname or '').casefold()
    return host in _URBAN3P_HOSTS or host.endswith('.urban3p.ru')


def _urban3p_object_id(url: str) -> str | None:
    """Object id from /objectN, gallery CDN, or cover photo URLs."""
    text = url or ''
    match = _URBAN3P_OBJECT_RE.search(text)
    if match:
        return match.group('oid')
    match = _URBAN3P_CDN_OBJECT_RE.search(text)
    return match.group('oid') if match else None


def _urban3p_blog_id(url: str) -> str | None:
    match = _URBAN3P_BLOG_RE.search(url or '')
    return match.group('bid') if match else None


def _is_ymaps_host(host: str) -> bool:
    host = (host or '').casefold()
    if not host:
        return False
    return any(host == suffix or host.endswith('.' + suffix) for suffix in _YMAPS_HOST_SUFFIXES)


def _is_ymaps_url(url: str) -> bool:
    parsed = _urllib_parse.urlparse(url)
    host = (parsed.hostname or '').casefold()
    if not _is_ymaps_host(host):
        return False
    path = (parsed.path or '').casefold()
    return '/maps/' in path or host.startswith('maps.')


def _ymaps_org_from_url(url: str) -> tuple[str, str] | None:
    """Return (slug, org_id) for /maps/org/... links."""
    parsed = _urllib_parse.urlparse(url)
    match = _YMAPS_ORG_RE.search(_urllib_parse.unquote(parsed.path or ''))
    if match:
        return match.group('slug'), match.group('oid')
    query = _urllib_parse.unquote(parsed.query or '')
    oid_match = _re.search(r'(?:^|[&?])oid=(\d+)', query, _re.IGNORECASE)
    if oid_match and _is_ymaps_url(url):
        return 'org', oid_match.group(1)
    return None


def _vk_path(url: str) -> str:
    path = _urllib_parse.unquote(_urllib_parse.urlparse(url).path or '').strip('/')
    return path.split('?', 1)[0]


_URBAN_EXPLORER_HOSTS = frozenset({'urban-explorer.ru', 'www.urban-explorer.ru'})
_STALKERI_HOSTS = frozenset({'stalkeri.com', 'www.stalkeri.com'})
_MINSTROY_HOSTS = frozenset({'minstroyrf.gov.ru', 'www.minstroyrf.gov.ru'})
_WATERTOWERS_HOSTS = frozenset({'watertowers.ru', 'www.watertowers.ru'})
_ALTERTRAVEL_HOSTS = frozenset({'altertravel.ru', 'www.altertravel.ru', 'api.altertravel.ru'})


def _is_stalkeri_url(url: str) -> bool:
    host = (_urllib_parse.urlparse(url).hostname or '').casefold()
    return host in _STALKERI_HOSTS


def _is_minstroy_url(url: str) -> bool:
    host = (_urllib_parse.urlparse(url).hostname or '').casefold()
    return host in _MINSTROY_HOSTS


def _is_watertowers_url(url: str) -> bool:
    host = (_urllib_parse.urlparse(url).hostname or '').casefold()
    return host in _WATERTOWERS_HOSTS


def _is_altertravel_url(url: str) -> bool:
    host = (_urllib_parse.urlparse(url).hostname or '').casefold()
    return host in _ALTERTRAVEL_HOSTS


def _is_urban_explorer_url(url: str) -> bool:
    host = (_urllib_parse.urlparse(url).hostname or '').casefold()
    return host in _URBAN_EXPLORER_HOSTS


_SWALKER_HOSTS = frozenset({'swalker.ru', 'www.swalker.ru', 'swalker.org', 'www.swalker.org'})


def _is_swalker_url(url: str) -> bool:
    host = (_urllib_parse.urlparse(url).hostname or '').casefold()
    return host in _SWALKER_HOSTS or host.endswith('.swalker.ru') or host.endswith('.swalker.org')


_GEOCACHE_HOSTS = frozenset({
    'geocaching.su', 'www.geocaching.su',
    'geocaching.ru', 'www.geocaching.ru',
    'geocaching.com', 'www.geocaching.com',
    'opencaching.pl', 'www.opencaching.pl',
})


def _is_geocache_url(url: str) -> bool:
    host = (_urllib_parse.urlparse(url).hostname or '').casefold()
    if not host:
        return False
    return any(host == domain or host.endswith('.' + domain) for domain in _GEOCACHE_HOSTS)


_YOUTUBE_ID_RE = _re.compile(
    r'(?:youtube\.com/(?:watch\?(?:[^#]*&)?v=|embed/|shorts/|live/)|youtu\.be/)'
    r'(?P<id>[A-Za-z0-9_-]{6,})',
    _re.IGNORECASE,
)
_RUTUBE_ID_RE = _re.compile(
    r'rutube\.ru/(?:video|play/embed)/(?P<id>[0-9a-f]{32})',
    _re.IGNORECASE,
)


def _is_youtube_url(url: str) -> bool:
    host = (_urllib_parse.urlparse(url).hostname or '').casefold()
    return host in {'youtube.com', 'www.youtube.com', 'm.youtube.com', 'youtu.be', 'www.youtu.be'} or host.endswith('.youtube.com')


def _is_rutube_url(url: str) -> bool:
    host = (_urllib_parse.urlparse(url).hostname or '').casefold()
    return host in {'rutube.ru', 'www.rutube.ru', 'm.rutube.ru'} or host.endswith('.rutube.ru')


def _youtube_video_id(url: str) -> str | None:
    match = _YOUTUBE_ID_RE.search(url or '')
    return match.group('id') if match else None


def _rutube_video_id(url: str) -> str | None:
    match = _RUTUBE_ID_RE.search(url or '')
    return match.group('id') if match else None


def _is_specialized_photo_url(url: str) -> bool:
    return (
        _is_vk_url(url)
        or (_urllib_parse.urlparse(url).hostname or '').lower() in _providers_instagram.HOSTS
        or _is_dzen_url(url)
        or _is_urban3p_url(url)
        or _is_ymaps_url(url)
        or _is_swalker_url(url)
        or _is_urban_explorer_url(url)
        or _is_youtube_url(url)
        or _is_rutube_url(url)
    )
