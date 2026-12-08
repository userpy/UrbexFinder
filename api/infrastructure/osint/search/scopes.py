"""Shared discovery scopes and bounded primary-page access for OSINT sources."""
from posixpath import normpath
from urllib.parse import unquote, urlparse


# Keep the two core catalogs first; the query generator rotates the rest.
DISCOVERY_SCOPES = (
    'urban3p.ru', 'swalker.ru',
    'watertowers.ru', 'altertravel.ru',
    'caves.ru', 'planetadorog.ru', 'stalk-zktmo.ru',
    'stalkersworld.ru', 'urban-explorer.ru', 'stalkeri.com', 'map-stalk-zktmo.ru',
    'wikimapia.org', 'geocaching.su', 'geocaching.ru', 'pastvu.com',
    'pikabu.ru/community/urbex', 'openstreetmap.org', 'yandex.ru/maps',
    'urbexstalker.com', 'urbex-maps.com', 'urbexology.com',
    'zuniz.com', 'carte-urbex.com',
)
EVIDENCE_SCOPES = DISCOVERY_SCOPES + (
    'urban3p.com', 'podmoskovnye.ru', 'minstroyrf.gov.ru',
    'ru.wikipedia.org', 'en.wikipedia.org',
)
MIN_CONFIRMED_SOURCES = 3


def evidence_url_allowed(url: str) -> bool:
    """Allow known hosts (including www) and preserve path-limited scopes."""
    try:
        parsed = urlparse(url)
        if (parsed.scheme not in {'http', 'https'} or not parsed.hostname
                or parsed.username or parsed.password or parsed.port not in {None, 80, 443}):
            return False
        host = parsed.hostname.removeprefix('www.')
        request_path = normpath(unquote(parsed.path))
        for scope in EVIDENCE_SCOPES:
            allowed_host, _, path = scope.partition('/')
            if host == allowed_host and (not path or request_path == '/' + path
                                        or request_path.startswith('/' + path + '/')):
                return True
    except (ValueError, TypeError):
        pass
    return False
