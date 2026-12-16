"""Bounded query generation from place names, aliases and geography."""

import dataclasses as _dataclasses
import infrastructure.osint.limits as _limits
import infrastructure.osint.search.catalogs as _search_catalogs
import infrastructure.osint.search.scopes as _search_scopes
import infrastructure.osint.sources.profile as _sources_profile
import re as _re
import typing as _typing


OSINTQueryStrategy = _typing.Literal['exact', 'local', 'alias', 'site', 'organizations', 'coordinates', 'fallback', 'images']
_QG_SITES: tuple[str, ...] = _search_scopes.DISCOVERY_SCOPES
_QG_MAX_QUERY_LENGTH = 200
_QG_MAX_TEXT_QUERIES = _limits._MAX_QUERIES
_QG_MAX_IMAGE_QUERIES = 3


@_dataclasses.dataclass(frozen=True)
class OSINTSearchQuery:
    strategy: OSINTQueryStrategy
    query: str
    priority: int


_QG_NEGATIVE_IMAGES = ('-pinterest', '-roblox', '-minecraft', '-avito', '-cian', '-wallpaper')


def _qg_names(place: dict) -> tuple[str, list[str]]:
    profile = _sources_profile.build_place_profile(place)
    return profile.search_name, list(profile.search_aliases)


def _qg_location(place: dict) -> tuple[str, str]:
    profile = _sources_profile.build_place_profile(place)
    return profile.settlement, profile.region


def _qg_coordinate_string(place: dict) -> str:
    return _sources_profile.build_place_profile(place).coordinate_query


def _qg_compose(*parts: str, limit: int = _QG_MAX_QUERY_LENGTH) -> str:
    """Add only whole terms; never truncate a search operator mid-expression."""
    words = []
    length = 0
    for raw in parts:
        term = _sources_profile.search_text(raw, max_len=160) if not raw.startswith('site:') else raw
        if not term:
            continue
        new_length = length + len(term) + (1 if words else 0)
        if new_length > limit:
            continue
        words.append(term)
        length = new_length
    return ' '.join(words)


def _qg_site_queries(name: str, location: str = '') -> list[str]:
    """Batch discovery sites into bounded SearXNG queries.

    There are more sources than the per-report search budget. Urban3P/Swalker
    are always included, while other domains rotate deterministically across
    objects; otherwise sites appended to _QG_SITES would never be queried.
    Search engines may vary in their handling of grouped site: operators.
    """
    # Reserve room for a complete site operator and at least 32 name characters.
    # Keep geography when shortening long names; otherwise common place names
    # retrieve unrelated objects from other regions.
    subject_limit = _QG_MAX_QUERY_LENGTH - max(len(f'site:{site}') for site in _QG_SITES) - 3
    location = _qg_compose(*location.split(), limit=subject_limit - 33)
    name_limit = min(72, subject_limit - len(location) - (1 if location else 0))
    short_name = _qg_compose(*name.split(), limit=name_limit) or _sources_profile.search_text(name, max_len=name_limit)
    subject = ' '.join(part for part in (short_name, location) if part)
    # Rotation has no Python hash-randomization and is repeatable for a place.
    core = _QG_SITES[:2]
    other = _QG_SITES[2:]
    offset = sum(ord(char) for char in name.casefold()) % len(other) if other else 0
    sites = core + other[offset:] + other[:offset]

    queries: list[str] = []
    batch: list[str] = []
    for site in sites:
        operator = f'site:{site}'
        proposed = ' OR '.join((*batch, operator))
        if batch and len(f'{subject} ({proposed})') > _QG_MAX_QUERY_LENGTH:
            queries.append(f"{subject} ({' OR '.join(batch)})")
            batch = [operator]
        else:
            batch.append(operator)
    if batch:
        queries.append(f"{subject} ({' OR '.join(batch)})")
    return queries


def _qg_organization_query(name: str, location: str) -> str:
    """Reserve space for both geography and the affiliation question."""
    prefix = 'Какой организации принадлежал'
    suffix = 'нынешний собственник'
    location = _qg_compose(*location.split(), limit=80)
    name_limit = _QG_MAX_QUERY_LENGTH - len(prefix) - len(suffix) - len(location) - 3
    name = (_qg_compose(*name.split(), limit=name_limit)
            or _sources_profile.search_text(name, max_len=name_limit))
    return _qg_compose(prefix, name, location, suffix)


def generate_osint_queries(place: dict, *, max_queries: int = _QG_MAX_TEXT_QUERIES,
                     image: bool = False) -> list[OSINTSearchQuery]:
    """Return prioritized *diverse* queries. Defaults work with SearXNG JSON API."""
    if max_queries <= 0:
        return []
    profile = _sources_profile.build_place_profile(place)
    name, aliases = profile.search_name, profile.search_aliases
    settlement, region = profile.settlement, profile.region
    coords = profile.coordinate_query
    location = _qg_compose(settlement, region) if settlement.casefold() != region.casefold() else region
    candidates: list[OSINTSearchQuery] = []

    def add(strategy: OSINTQueryStrategy, priority: int, *parts: str) -> None:
        q = _qg_compose(*parts)
        if q:
            candidates.append(OSINTSearchQuery(strategy, q, priority))

    if image:
        if name:
            add('images', 100, name, settlement, 'фото')
            for alias in aliases[:2]:
                add('images', 90, alias, location, 'фото')
            add('images', 85, name, region, 'фото')
            if coords:
                add('images', 65, name, coords, 'фото')
            for site in _QG_SITES[:2]:
                add('images', 70, name, f'site:{site}', 'фото')
        elif coords:
            add('images', 70, coords, 'фото')
        elif location:
            add('images', 50, location, 'фото')
        # Postfilter junk hosts as well: engine support for negative terms varies.
        enriched = []
        for item in candidates:
            suffix = []
            for negative in _QG_NEGATIVE_IMAGES:
                if len(item.query) + sum(len(x) + 1 for x in suffix) + len(negative) + 1 <= _QG_MAX_QUERY_LENGTH:
                    suffix.append(negative)
            enriched.append(OSINTSearchQuery(item.strategy, ' '.join([item.query] + suffix), item.priority))
        candidates = enriched
    else:
        if name:
            add('exact', 110, name, settlement or region)
            candidates.append(OSINTSearchQuery(
                'organizations', _qg_organization_query(name, location or coords), 105,
            ))
            for index, query in enumerate(_qg_site_queries(name, location)):
                candidates.append(OSINTSearchQuery('site', query, 100 - index))
            for alias in aliases[:5]:
                add('alias', 95, alias, settlement or region)
            if settlement and region:
                add('local', 90, name, location)
            if coords:
                add('coordinates', 75, name, coords)
                add('coordinates', 67, coords)
            add('fallback', 30, name)
        else:
            if coords:
                add('coordinates', 80, coords)
            if location:
                add('local', 60, location)

    # Keep a dedicated affiliation query alongside identity and catalog search.
    order = (['images'] if image else
             ['exact', 'site', 'organizations', 'alias', 'site', 'local', 'site', 'coordinates', 'fallback'])
    by_strategy: dict[str, list[OSINTSearchQuery]] = {}
    seen: set[str] = set()
    for item in candidates:
        key = item.query.casefold()
        if key in seen:
            continue
        seen.add(key)
        by_strategy.setdefault(item.strategy, []).append(item)
    for bucket in by_strategy.values():
        bucket.sort(key=lambda row: -row.priority)
    chosen: list[OSINTSearchQuery] = []
    for strategy in order:
        bucket = by_strategy.get(strategy, [])
        if bucket and len(chosen) < max_queries:
            chosen.append(bucket.pop(0))
    remaining = sorted((x for bucket in by_strategy.values() for x in bucket),
                       key=lambda row: -row.priority)
    chosen.extend(remaining[:max(0, max_queries - len(chosen))])
    return chosen[:max_queries]


def _search_passes(place: dict) -> tuple[list[str], list[str]]:
    """Start with local identity and core catalogs; reserve alternatives for expansion."""
    candidates = generate_osint_queries(place, max_queries=32)
    if not candidates:
        return [], []
    primary = next((item for strategy in ('local', 'exact', 'coordinates')
                    for item in candidates if item.strategy == strategy), candidates[0])
    initial = [primary.query]
    sites = [item.query for item in candidates if item.strategy == 'site']
    if sites:
        initial.append(sites[0])
    # Always ask about affiliation, even when the identity queries already
    # produce enough sources and the second pass will not run.
    organizations = next((item.query for item in candidates if item.strategy == 'organizations'), None)
    if organizations:
        initial.append(organizations)
    remaining = [item for item in candidates if item.query not in initial
                 and item.strategy not in {'exact', 'local'}]
    expansion = []
    for strategy in ('alias', 'site', 'coordinates', 'alias', 'site', 'coordinates', 'fallback'):
        item = next((item for item in remaining if item.strategy == strategy), None)
        if item is not None:
            expansion.append(item.query)
            remaining.remove(item)
    expansion.extend(item.query for item in remaining)
    return initial, expansion


def _coords(place: dict) -> tuple[float, float] | None:
    try:
        latitude = float(place['latitude'])
        longitude = float(place['longitude'])
    except (KeyError, TypeError, ValueError):
        return None
    if not (-85 <= latitude <= 85 and -180 <= longitude <= 180):
        return None
    return latitude, longitude


_STREET_PART_RE = _re.compile(
    r'\b(?:улица|ул\.|проспект|пр-т|переулок|пер\.|шоссе|проезд|набережная|'
    r'тупик|площадь|бульвар|аллея|дорога)\b',
    _re.IGNORECASE,
)
_ADMIN_PART_RE = _re.compile(
    r'\b(?:область|край|республик\w*|федеральн\w*|район|округ|россия)\b',
    _re.IGNORECASE,
)
_PLACE_TYPE_PART_RE = _re.compile(
    r'\b(?:лагер|усадьб|завод|фабрик|школ|храм|церк|дворец|памятник|здание|'
    r'бассейн|территория)\w*\b',
    _re.IGNORECASE,
)
_COMPACT_REGION_RE = _re.compile(
    r'((?:[А-Яа-яЁёA-Za-z-]{3,}(?:\s+[А-Яа-яЁёA-Za-z-]{3,})?\s+'
    r'(?:область|край))|республика\s+[А-Яа-яЁёA-Za-z-]+|'
    r'г\.?\s*Москва|\bМосква\b)',
    _re.IGNORECASE,
)
_SITE_PREFIX_RE = _re.compile(
    r'^(?:СНТ|ДНТ|НСТ|ДОЛ|ТОС)\s*[«"\']?\s*',
    _re.IGNORECASE,
)


def _compact_region_label(place: dict) -> str:
    """«Московская область» from a long Nominatim-style address dump."""
    for field in ('region', 'full_address'):
        match = _COMPACT_REGION_RE.search(str(place.get(field) or ''))
        if match:
            return match.group(1).strip()
    region = (place.get('region') or '').strip()
    return region if region and len(region) <= 80 else ''


def _settlement_label(place: dict) -> str:
    """Locality from address/content: «Анашкино», «Лесниково», …"""
    for field in ('full_address', 'region'):
        text = str(place.get(field) or '')
        for raw in _re.split(r'\s*,\s*', text):
            part = raw.strip().strip(' «»"\'')
            if len(part) < 3:
                continue
            okrug = _re.match(r'городской\s+округ\s+(.+)$', part, _re.IGNORECASE)
            if okrug:
                name = okrug.group(1).strip(' «»"\'')
                if len(name) >= 3 and not _ADMIN_PART_RE.search(name):
                    return name[:80]
                continue
            if _STREET_PART_RE.search(part) or _ADMIN_PART_RE.search(part):
                continue
            if _PLACE_TYPE_PART_RE.search(part):
                continue
            if _re.search(r'\d{3,}', part):
                continue
            cleaned = _SITE_PREFIX_RE.sub('', part).strip(' «»"\'')
            if len(cleaned) < 3 or cleaned.isdigit():
                continue
            return cleaned[:80]
    return ''


def _search_location(place: dict) -> str:
    """Settlement + compact region for SearXNG (avoids bare oblast-only queries)."""
    settlement = _settlement_label(place)
    region = _compact_region_label(place)
    parts: list[str] = []
    if settlement:
        parts.append(settlement)
    if region:
        region_key = region.casefold()
        settlement_key = settlement.casefold()
        if region_key != settlement_key and settlement_key not in region_key:
            parts.append(region)
    if parts:
        return ' '.join(parts)[:120]
    return _short_location(place)


def _search_name(place: dict) -> str:
    return _sources_profile.build_place_profile(place).search_name


def _urbex_site_query(place: dict) -> str:
    """Restrict SearXNG to known RU urbex catalogs."""
    name = _search_name(place)
    location = _search_location(place)
    subject = ' '.join(part for part in (name, location) if part).strip()
    if not subject:
        return ''
    # Do not cut the domain expression in half (or lose its final sources).
    return f'{subject[:160]} {_search_catalogs._URBEX_SITE_QUERY}'


def _queries_for(place: dict) -> list[str]:
    """Generate diverse text queries without external generator imports."""
    return [item.query for item in generate_osint_queries(
        place, max_queries=_limits._MAX_QUERIES,
    )]


def _short_location(place: dict) -> str:
    region = _compact_region_label(place)
    if region:
        return region
    address = (place.get('full_address') or '').strip()
    if address and len(address) <= 80:
        return address
    return ''


def _image_queries_for(place: dict) -> list[str]:
    """Generate length-safe image queries without external generator imports."""
    return [item.query for item in generate_osint_queries(
        place, max_queries=_limits._MAX_IMAGE_QUERIES, image=True,
    )]
