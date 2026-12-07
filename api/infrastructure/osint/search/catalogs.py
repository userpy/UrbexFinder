"""Catalog domains used for discovery queries and source prioritization."""




_URBEX_SITE_DOMAINS = (
    'urban3p.ru',
    'swalker.ru',
    'caves.ru',
    'planetadorog.ru',
    'stalk-zktmo.ru',
    'stalkersworld.ru',
    'urban-explorer.ru',
    'stalkeri.com',
    'minstroyrf.gov.ru',
    'map-stalk-zktmo.ru',
    'urbexstalker.com',
    'urbex-maps.com',
    'urbexology.com',
    'zuniz.com',
    'carte-urbex.com',
    'geocaching.com',
    'geocaching.ru',
    'geocaching.su',
    'opencaching.pl',
    'wikimapia.org',
    'pastvu.com',
)
_URBEX_SITE_QUERY = (
    '('
    + ' OR '.join(f'site:{domain}' for domain in _URBEX_SITE_DOMAINS)
    + ')'
)
_URBEX_SITE_TEXT = (
    '(urban3p OR swalker OR caves.ru OR planetadorog OR "планета дорог" '
    'OR stalk-zktmo OR stalkersworld OR urban-explorer OR map-stalk-zktmo '
    'OR urbexstalker OR stalkeri OR minstroyrf OR urbex-maps OR urbexology OR zuniz OR carte-urbex '
    'OR geocaching OR геокешинг OR opencaching OR wikimapia OR pastvu)'
)
