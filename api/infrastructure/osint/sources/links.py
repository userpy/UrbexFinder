"""Extract and classify trusted links from place descriptions."""
from __future__ import annotations

import infrastructure.osint.providers.common as _providers_common
import infrastructure.osint.providers.instagram as _providers_instagram
import infrastructure.osint.providers.urls as _providers_urls
import infrastructure.osint.providers.wikimapia as _providers_wikimapia
import infrastructure.osint.sources.identity as _sources_identity
import re as _re
import urllib.parse as _urllib_parse


_LINK_RE = _re.compile(
    r'\[([^\]\n]+)\]\(([^\s<>]+)\)|https?://[^\s<>"\']+',
    _re.IGNORECASE,
)


def links_from_description(description: str) -> list[dict]:
    """Extract markdown and bare http(s) links from a place description."""
    text = description or ''
    items: list[dict] = []
    seen: set[str] = set()
    for match in _LINK_RE.finditer(text):
        if match.group(1) is not None:
            label = (match.group(1) or '').strip() or 'Ссылка из описания'
            raw = match.group(2) or ''
        else:
            raw = match.group(0) or ''
            label = raw
        url = _providers_common._http_url(raw)
        if not url:
            continue
        url = _providers_instagram.post_url(url) or _providers_wikimapia.object_url(url) or url
        if match.group(1) is None:
            label = url
        key = _sources_identity.source_key(url) if _providers_instagram.post_url(url) else url.rstrip('/').casefold()
        if key in seen:
            continue
        seen.add(key)
        items.append({
            'title': label[:300],
            'url': url,
            'snippet': 'Ссылка из описания места.',
            'engine': 'description',
            'category': (
                'vk' if _providers_urls._is_vk_url(url)
                else 'instagram' if _providers_instagram.post_url(url)
                else 'dzen' if _providers_urls._is_dzen_url(url)
                else 'yandex_maps' if _providers_urls._is_ymaps_url(url)
                else 'urban3p' if _providers_urls._is_urban3p_url(url)
                else 'swalker' if _providers_urls._is_swalker_url(url)
                else 'stalkeri' if _providers_urls._is_stalkeri_url(url)
                else 'minstroyrf' if _providers_urls._is_minstroy_url(url)
                else 'urban_explorer' if _providers_urls._is_urban_explorer_url(url)
                else 'watertowers' if _providers_urls._is_watertowers_url(url)
                else 'altertravel' if _providers_urls._is_altertravel_url(url)
                else 'youtube' if _providers_urls._is_youtube_url(url)
                else 'rutube' if _providers_urls._is_rutube_url(url)
                else 'geocache' if _providers_urls._is_geocache_url(url)
                else 'wikimapia' if _providers_wikimapia.is_object_url(url)
                else 'link'
            ),
            'score': 10.0,
            'query': 'description',
        })
    return items


def is_direct_image_url(url: str) -> bool:
    parsed = _urllib_parse.urlparse(url)
    return bool(_re.search(r'\.(?:jpe?g|png|webp)$', parsed.path, _re.IGNORECASE)) or (
        (parsed.hostname or '').endswith('.googleusercontent.com')
        and parsed.path.startswith('/umsh/')
    )
