"""Recheck source identity and assemble verified and related-source views."""

import infrastructure.osint.limits as _limits
import infrastructure.osint.photos.filtering as _photos_filtering
import infrastructure.osint.providers.wikimapia as _providers_wikimapia
import infrastructure.osint.reports.assessment as _reports_assessment
import infrastructure.osint.reports.diagnostics as _reports_diagnostics
import infrastructure.osint.reports.facts as _reports_facts
from infrastructure.osint.reports.timeline import history_observations, place_timeline
import infrastructure.osint.search.queries as _search_queries
import infrastructure.osint.sources.filtering as _sources_filtering
import infrastructure.osint.sources.identity as _sources_identity
import infrastructure.osint.sources.links as _sources_links
import infrastructure.osint.sources.merge as _sources_merge
import re as _re


_REVIEW_COMMERCE_HOSTS = frozenset({
    'ozon.ru', 'www.ozon.ru', 'wildberries.ru', 'www.wildberries.ru',
    'market.yandex.ru', 'aliexpress.ru', 'www.aliexpress.ru',
})
_REVIEW_GENERIC_ACRONYMS = frozenset({
    'СНТ', 'ДНТ', 'ДОЛ', 'СНП', 'ДПК', 'ГСК', 'ЖК', 'СМИ', 'РФ',
})


def _review_normalize(value: object) -> str:
    """Normalize human-readable text for a conservative lexical check."""
    value = str(value or '').casefold().replace('ё', 'е')
    return ' ' + _re.sub(r'[^0-9a-zа-я]+', ' ', value).strip() + ' '


def _review_contains_phrase(haystack: str, needle: str) -> bool:
    text = _review_normalize(needle).strip()
    return bool(text) and f' {text} ' in _review_normalize(haystack)


def _contextual_relevance(place: dict, item: dict) -> dict | None:
    """Find review-worthy *unconfirmed* search hits using independent cues.

    Two cues must come from the source's human-readable title/snippet:
    (1) the object's distinctive name/acronym; (2) the card's locality.
    The search query/URL alone is NEVER considered proof.
    """
    url = str(item.get('url') or '')
    if not url.startswith(('https://', 'http://')) or _sources_filtering._is_junk_source(item):
        return None
    host = _sources_filtering._host_of(url)
    if host in _REVIEW_COMMERCE_HOSTS:
        return None

    title = str(item.get('title') or '')
    snippet = str(item.get('snippet') or '')
    evidence = f'{title} {snippet}'
    locality, _ = _search_queries._qg_location(place)
    if not locality or len(_review_normalize(locality).strip()) < 5:
        return None
    if not _review_contains_phrase(evidence, locality):
        return None

    primary, aliases = _search_queries._qg_names(place)
    names = [primary, *aliases]
    # Exact distinct acronyms are high-signal ('СНУР'), but common structure
    # abbreviations ('ДОЛ', 'СНТ') are not sufficient.
    acronyms = {
        match.group(0) for name in names
        for match in _re.finditer(r'(?<![A-Za-zА-ЯЁа-яё])[A-ZА-ЯЁ]{3,9}(?![A-Za-zА-ЯЁа-яё])', name)
        if match.group(0) not in _REVIEW_GENERIC_ACRONYMS
    }
    for acronym in sorted(acronyms, key=len, reverse=True):
        if _review_contains_phrase(evidence, acronym):
            return {
                'evidence': f'Упоминаются {acronym} и {locality}',
                'relevance': 'probable',
            }

    # Otherwise, require a distinctive proper-name word other than locality,
    # building category, or common camp labels. Bare locality + "сталкеры"
    # does not identify one particular structure.
    locality_tokens = set(_review_normalize(locality).split())
    cue_tokens = set()
    for name in names:
        cue_tokens.update(_sources_filtering._unique_name_tokens(name))
    cue_tokens = {
        word for word in cue_tokens
        if len(word) >= 5 and word not in locality_tokens
        and word not in _sources_filtering._GENERIC_PLACE_TOKENS
        and word not in _sources_filtering._COMMON_PLACE_NAMES
    }
    for cue in sorted(cue_tokens, key=len, reverse=True):
        if _review_contains_phrase(evidence, cue):
            return {
                'evidence': f'Совпадают «{cue}» и населённый пункт {locality}',
                'relevance': 'probable',
            }
    return None


def _attach_relevance_review(report: dict, payload: dict, place: dict) -> dict:
    """Expose probable matches separately without bypassing verify_report().

    The frontend can show `related_sources` as a third, non-confirmed
    category. Entries are *not* part of `items` or `photos`.
    """
    # Identity v20 already did the full audit (including explicit geo conflicts).
    # Never broaden its decisions with the older, title/snippet-only fallback.
    if (report.get('verification') or {}).get('version', 0) >= 20:
        report['related_sources'] = list(report.get('related_sources') or [])[:20]
        report['related_total'] = len(report['related_sources'])
        return report
    accepted = {
        _sources_identity.source_key(item.get('url')) for item in report.get('items', [])
        if item.get('url')
    }
    raw_candidates = list(payload.get('source_candidates') or [])
    for source in (payload, report):
        for row in (source.get('verification') or {}).get('sources', []):
            if row.get('status') == 'accepted':
                continue
            candidate = row.get('candidate') or {}
            if candidate:
                raw_candidates.append(candidate)
    reviewed: list[dict] = list(report.get('related_sources') or [])[:20]
    seen: set[str] = {
        _sources_identity.source_key(item.get('url')) for item in reviewed if item.get('url')
    }
    # Never re-label a verifier-rejected candidate as probable.
    rejected = {
        _sources_identity.source_key(row['candidate'].get('url') or row['candidate'].get('source_url'))
        for row in (report.get('verification') or {}).get('sources', [])
        if row.get('status') == 'rejected' and isinstance(row.get('candidate'), dict)
    }
    for item in raw_candidates:
        if len(reviewed) >= 20:
            break
        url = str(item.get('url') or '')
        key = _sources_identity.source_key(url) if url else ''
        if not key or key in accepted or key in seen or key in rejected:
            continue
        seen.add(key)
        match = _contextual_relevance(place, item)
        if not match:
            continue
        reviewed.append({
            'url': url,
            'title': str(item.get('title') or ''),
            'snippet': str(item.get('snippet') or ''),
            'status': 'needs_geographic_confirmation',
            'reason': 'Похоже на нужный объект, но точная геопривязка пока не подтверждена',
            **match,
        })
        if len(reviewed) >= 20:
            break
    report['related_sources'] = reviewed
    report['related_total'] = len(reviewed)
    return report


def _verified_items(report: dict) -> list[dict]:
    """Only identity-confirmed sources can drive gallery fetches or assessments."""
    confirmed = report.get('confirmed_items')
    if isinstance(confirmed, list):
        return list(confirmed)
    # Backward compatibility with old cached reports without a verified flag.
    return [item for item in (report.get('items') or [])
            if item.get('verification_status', 'accepted') == 'accepted']


def _verify_report(payload: dict, place: dict) -> dict:
    references = [link['url'] for link in _sources_links.links_from_description(str(place.get('description') or ''))]
    report = _sources_identity.verify_report(payload, place, references,
                           junk_source=_sources_filtering._is_junk_source, junk_photo=_photos_filtering._is_junk_photo)
    independent_photos = [
        photo for photo in (payload.get('photos') or [])
        if photo.get('match_method') == 'name_coordinates'
        or (photo.get('page_identity') or {}).get('match_method') == 'name_coordinates'
    ]
    if independent_photos:
        photos = list(report.get('photos') or [])
        seen = {photo.get('image_url') for photo in photos}
        for photo in independent_photos:
            if photo.get('image_url') not in seen:
                photos.append(photo)
                seen.add(photo.get('image_url'))
        report['photos'] = photos
        report['photos_total'] = len(photos)
    independent_sources = [
        item for item in (payload.get('items') or [])
        if item.get('engine') == 'wikimapia'
        and item.get('verification_status') == 'accepted'
        and (item.get('page_identity') or {}).get('match_method') == 'name_coordinates'
    ]
    if independent_sources:
        items = list(report.get('items') or [])
        seen_urls = {item.get('url') for item in items}
        for item in independent_sources:
            if item.get('url') not in seen_urls:
                items.append(item)
                seen_urls.add(item.get('url'))
        report['items'] = items
    report = _attach_relevance_review(report, payload, place)

    # The old frontend reads only `items` + `total` for its "Источники" tab.
    # Preserve evidence integrity: probable links are displayed, NOT verified.
    accepted = [dict(item, verification_status='accepted', verified=True)
                for item in (report.get('items') or [])]
    for item in accepted:
        identity = item.get('page_identity') or {}
        if (_sources_identity.source_key(item.get('url')).startswith('urban3p.ru:')
                and identity.get('source_key') == _sources_identity.source_key(item.get('url'))
                and identity.get('text')):
            item['snippet'] = identity['text'][:600]
    report['confirmed_items'] = accepted
    report['confirmed_total'] = len(accepted)
    report['place_facts'] = _reports_facts.place_facts(place, accepted)
    report['timeline'] = place_timeline(accepted, place=place)
    report['history_observations'] = history_observations(accepted)
    accepted_keys = {_sources_identity.source_key(item.get('url')) for item in accepted}
    related = []
    for item in report.get('related_sources') or []:
        key = _sources_identity.source_key(item.get('url'))
        if not key or key in accepted_keys:
            continue
        related.append({
            'url': item['url'],
            'title': item.get('title') or 'Потенциальный источник',
            'snippet': item.get('snippet') or '',
            'engine': item.get('engine'),
            'verification_status': 'probable',
            'verified': False,
            'verification_reason': item.get('reason') or 'Требуется проверка привязки',
            'evidence': item.get('evidence') or '',
        })
        accepted_keys.add(key)
    report['items'] = (accepted + related)[:_limits._MAX_RESULTS]
    report['total'] = len(report['items'])
    report['displayed_related_total'] = sum(
        item['verification_status'] == 'probable' for item in report['items'])
    # Critically: unverified search hits must NOT affect guard/status scoring.
    report['assessment'] = _reports_assessment.assess_osint_items(accepted)
    # A moderator-confirmed card status is authoritative for report stream
    # snapshots. This prevents cached or intermediate evidence from changing
    # "demolished" back to "abandoned" as more sources and photos arrive.
    if place.get('condition') == 'demolished':
        condition = report['assessment']['condition']
        condition.update({
            'level': 'demolished',
            'label': 'Снесён',
            'confidence': 'high',
            'conflicting_evidence': False,
            'stale': False,
        })
        report['assessment']['summary'] = (
            f"Охраняемость: {report['assessment']['security']['label']}. "
            "Состояние: Снесён."
        )
    return _reports_diagnostics.with_verification_diagnostics(report)


def _refilter_report(payload: dict, place: dict) -> dict:
    """Re-apply current geo/junk filters to a stored report."""
    report = dict(payload)
    items = list(report.get('items') or [])
    photos = list(report.get('photos') or [])
    description_links = _sources_links.links_from_description(str(place.get('description') or ''))
    filtered = items  # Identity verification below is authoritative for cached reports.
    description_links = [link for link in description_links
                         if not _sources_links.is_direct_image_url(link['url'])]
    # Description URLs are authoritative — keep them even if an older report
    # omitted them or a prior filter drop removed the row.
    report['items'] = _sources_merge._merge(
        [tuple(filtered), tuple(description_links)],
        'url',
        _limits._MAX_RESULTS,
    )
    report['photos'] = _sources_merge._merge(
        [tuple(_providers_wikimapia.direct_photos(_sources_links.links_from_description(str(place.get('description') or '')))),
         tuple(photos)], 'image_url', _limits._MAX_PHOTOS,
    )
    report['total'] = len(report['items'])
    report['photos_total'] = len(report['photos'])
    return _verify_report(report, place)
