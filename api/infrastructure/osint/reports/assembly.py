"""Build reports with adaptive discovery, verified sources and gallery enrichment."""

import domain.rules as _domain_rules
import infrastructure.osint.limits as _limits
import infrastructure.osint.photos.collection as _photos_collection
import infrastructure.osint.photos.filtering as _photos_filtering
import infrastructure.osint.providers.urban3p as _providers_urban3p
import infrastructure.osint.providers.vk as _providers_vk
import infrastructure.osint.providers.wikimapia_discovery as _wikimapia_discovery
import infrastructure.osint.report_runtime as _report_runtime
import infrastructure.osint.reports.assessment as _reports_assessment
import infrastructure.osint.reports.verification as _reports_verification
import infrastructure.osint.search.catalogs as _search_catalogs
import infrastructure.osint.search.client as _search_client
import infrastructure.osint.search.queries as _search_queries
import infrastructure.osint.search.ranking as _search_ranking
import infrastructure.osint.sources.evidence as _sources_evidence
import infrastructure.osint.sources.filtering as _sources_filtering
import infrastructure.osint.sources.identity as _sources_identity
import infrastructure.osint.sources.links as _sources_links
import infrastructure.osint.sources.merge as _sources_merge
import time as _time


def _build_osint_report(
    url: str,
    origin: str,
    place: dict,
    *,
    vk_token: str = '',
    semantic_url: str = '',
    runtime: _report_runtime.ReportRuntime | None = None,
) -> dict:
    runtime = runtime or _report_runtime.ReportRuntime()
    description_links = _sources_links.links_from_description(str(place.get('description') or ''))
    photo_links = list(description_links)
    vk_sources = runtime.run('vk_sources', _providers_vk.vk_sources_for_links, vk_token, description_links,
                             limit=_limits._MAX_RESULTS, default=[], max_seconds=3)
    description_links = [link for link in description_links
                         if not _sources_links.is_direct_image_url(link['url'])]

    if not url:
        if description_links or photo_links or vk_sources:
            merged = _sources_merge._merge(
                [tuple(vk_sources), tuple(description_links)],
                'url',
                _limits._MAX_RESULTS,
            )
            report = {
                'place_id': place['id'],
                'place_name': place.get('name'),
                'queries': [],
                'image_queries': [],
                'source': 'description',
                'total': len(merged),
                'items': merged,
                'photos': [],
                'photos_total': 0,
                'assessment': _reports_assessment.assess_osint_items(merged),
            }
            runtime.publish(_reports_verification._verify_report(report, place), 'sources')
            photos = runtime.run('description_photos', _photos_collection.description_photos_for_links,
                                 photo_links, vk_token=vk_token, limit=_limits._MAX_PHOTOS, place=place,
                                 default=[])[:_limits._MAX_PHOTOS]
            return runtime.annotate(dict(report, photos=photos, photos_total=len(photos)))
        raise _domain_rules.DomainError('Сервис поиска по открытым источникам не настроен', 503)
    queries, expansion_queries = _search_queries._search_passes(place)
    if not queries:
        raise _domain_rules.DomainError('Недостаточно данных места для поиска', 422)
    image_queries = (_search_queries._image_queries_for(place) or queries[:1])[:_limits._MAX_IMAGE_QUERIES]

    # Explicit sources must get a photo budget before web search/ranking can
    # exhaust the report deadline. Publish verified photos immediately and
    # retain them in every later snapshot, including partial search results.
    curated_photos = None
    if photo_links:
        curated_photos = runtime.run(
            'description_photos', _photos_collection.description_photos_for_links,
            photo_links, vk_token=vk_token, limit=_limits._MAX_PHOTOS, place=place,
            default=[], max_seconds=10,
        )
        early = _reports_verification._verify_report({
            'place_id': place['id'], 'place_name': place.get('name'),
            'source': 'description', 'queries': [],
            'items': [*description_links, *vk_sources], 'photos': curated_photos,
            'cached': False,
        }, place)
        curated_photos = early['photos']
        if curated_photos:
            runtime.publish(early, 'photos')

    # Text search can miss the nearby Wikimapia object entirely (especially
    # with imported addresses). Use the same name/coordinate-checked map
    # discovery as the card gallery, without extra search-engine queries.
    discovered_photos = runtime.run(
        'wikimapia_discovery', _wikimapia_discovery.discover_photos,
        place, '', origin, default=[], max_seconds=4,
    ) if _sources_identity.coordinates(place) else []
    discovered_sources = []
    discovered_keys = set()
    for photo in discovered_photos:
        identity = photo.get('page_identity') or {}
        url = str(photo.get('source_url') or '')
        key = str(identity.get('source_key') or _sources_identity.source_key(url))
        if not url or key in discovered_keys:
            continue
        discovered_keys.add(key)
        discovered_sources.append({
            'url': url,
            'title': str(identity.get('title') or photo.get('title') or ''),
            'snippet': '',
            'engine': 'wikimapia',
            'score': 11.0,
            'query': url,
            'page_identity': identity,
            'verification_status': 'accepted',
            'verified': True,
        })
    discovered_report = {
        'place_id': place['id'], 'place_name': place.get('name'),
        'source': 'wikimapia', 'queries': [], 'items': discovered_sources,
        'confirmed_items': discovered_sources,
        'photos': [*(curated_photos or []), *discovered_photos],
        'photos_total': len(curated_photos or []) + len(discovered_photos),
        'cached': False,
    }
    if discovered_photos:
        runtime.publish(discovered_report, 'photos')

    # Both passes share the existing soft discovery deadline. Time spent
    # verifying the first pass also reduces the budget available for expansion.
    deadline = min(runtime.deadline, _time.monotonic() + _limits._SEARCH_DEADLINE)
    evidence_budget = _sources_evidence.EvidenceBudget(deadline=deadline, page_events=runtime.pipeline.page_events)
    search_started = _time.monotonic()
    general_batches, image_batches, search_diagnostics = _search_client._search_many(
        url, origin, queries, image_queries, timeout=min(_limits._SEARCH_DEADLINE, runtime.remaining),
    )
    runtime.pipeline.retrieved(general_batches, image_batches, pass_number=1,
                               elapsed_ms=(_time.monotonic() - search_started) * 1000)

    references = [link['url'] for link in description_links]
    photo_candidates = _sources_merge._merge_round_robin(image_batches, 'image_url', _limits._MAX_PHOTOS * 2)
    source_candidates = discovered_sources + _search_ranking._enrich_search_results(
        place, semantic_url, general_batches, photo_candidates, references,
        budget=evidence_budget, runtime=runtime,
    )
    confirmed = _search_ranking._accepted_sources(place, [*description_links, *vk_sources, *source_candidates], references)
    confirmed_count = len({_sources_identity.source_key(item.get('url')) for item in confirmed})
    search_diagnostics.update({
        'passes': 1,
        'confirmed_after_first_pass': confirmed_count,
        'expansion_reason': 'enough_sources',
    })
    if confirmed_count < _limits._MIN_CONFIRMED_SOURCES:
        # Paginate only a productive text query; empty/failed searches get new
        # hypotheses instead of another page of the same unsuccessful query.
        next_page = next((detail['query'] for detail in search_diagnostics['queries']
                          if detail['category'] == 'general' and detail['status'] == 'ok'
                          and detail['results'] > 0), None)
        slots = _limits._MAX_QUERIES - len(queries)
        extra_queries = expansion_queries[:max(0, slots - int(next_page is not None))]
        pages = [1] * len(extra_queries)
        if next_page is not None and slots > 0:
            extra_queries.append(next_page)
            pages.append(2)
        remaining = min(runtime.remaining, deadline - _time.monotonic())
        if remaining <= 0:
            search_diagnostics['expansion_reason'] = 'budget_exhausted'
        elif not extra_queries:
            search_diagnostics['expansion_reason'] = 'no_queries'
        else:
            search_started = _time.monotonic()
            extra_batches, _, extra_diagnostics = _search_client._search_many(
                url, origin, extra_queries, [], pages=pages, timeout=remaining, pass_number=2,
            )
            runtime.pipeline.retrieved(extra_batches, [], pass_number=2,
                                       elapsed_ms=(_time.monotonic() - search_started) * 1000)
            queries.extend(extra_queries)
            for key in ('requested', 'successful', 'failed_or_timed_out', 'pending_at_deadline'):
                search_diagnostics[key] += extra_diagnostics[key]
            search_diagnostics['queries'].extend(extra_diagnostics['queries'])
            # Retain general-then-images ordering for existing report consumers.
            search_diagnostics['queries'].sort(key=lambda detail: detail['category'] == 'images')
            search_diagnostics.update({'passes': 2, 'expansion_reason': 'few_confirmed_sources'})
            known_keys = {_sources_identity.source_key(item.get('url')) for item in source_candidates}
            source_candidates.extend(_search_ranking._enrich_search_results(
                place, semantic_url, extra_batches, [], references,
                budget=evidence_budget, runtime=runtime, known_keys=known_keys,
            ))

    # Only verified pages can seed gallery extraction or secondary VK fetching.
    searched = _search_ranking._accepted_sources(place, source_candidates, references)
    # Only images whose landing-page identity was VERIFIED can reach the gallery.
    # Raw search-engine thumbnails alone are not proof of the depicted place.
    accepted_keys = {_sources_identity.source_key(item.get('url')) for item in searched
                     if item.get('url')}
    verified_image_photos = [photo for photo in photo_candidates
                            if photo.get('source_url')
                            and _sources_identity.source_key(photo['source_url']) in accepted_keys
                            and not _photos_filtering._is_junk_photo(photo)]
    # Wikipedia lead photos are used only after their article passes identity
    # checks and Commons reports an open license with attribution.
    searched_photos = (curated_photos or []) + discovered_photos + _sources_evidence.wikipedia_photos_for_sources(searched, _limits._MAX_PHOTOS)
    # Description / VK wall are curated — prepend and skip geo filter.
    # Also enrich VK links found by SearXNG (same soft-fail helpers).
    vk_from_search = runtime.run('vk_sources', _providers_vk.vk_sources_for_links,
        vk_token,
        [row for row in searched if str(row.get('url') or '')],
        limit=_limits._MAX_RESULTS, default=[], max_seconds=3,
    )
    merged = _sources_merge._merge(
        [tuple(vk_sources), tuple(vk_from_search), tuple(description_links),
         tuple(discovered_sources), tuple(searched)],
        'url',
        _limits._MAX_RESULTS,
    )
    snapshot = {
        'place_id': place['id'], 'place_name': place.get('name'),
        'source': 'searxng', 'queries': queries, 'image_queries': image_queries,
        'items': merged, 'total': len(merged), 'photos': searched_photos, 'photos_total': len(searched_photos),
        'source_candidates': source_candidates, 'photo_candidates': photo_candidates,
        'search_diagnostics': search_diagnostics, 'cached': False,
    }
    runtime.publish(_reports_verification._verify_report(snapshot, place), 'sources')

    def merge_verified_photos(*batches):
        # Unconfirmed thumbnails must not consume the gallery limit and push
        # already verified photos out before the final verification pass.
        flattened = [photo for batch in batches for photo in batch]
        independent = [
            photo for photo in flattened
            if photo.get('match_method') == 'name_coordinates'
            or (photo.get('page_identity') or {}).get('match_method') == 'name_coordinates'
        ]
        checked = _reports_verification._verify_report(dict(
            snapshot,
            photos=[photo for photo in flattened if photo not in independent],
            photo_candidates=[],
        ), place)
        accepted = {row['candidate']['image_url']: row['candidate']
                    for row in checked['verification']['photos'] if row['status'] == 'accepted'}
        verified = []
        seen = set()
        for photo in [*independent, *(accepted.values())]:
            key = photo.get('image_url')
            if key and key not in seen:
                seen.add(key)
                verified.append(photo)
        return verified[:_limits._MAX_PHOTOS]

    def publish_photos(*batches):
        # The outer deadline returns the last published snapshot. Publish each
        # completed gallery before another provider can consume the remaining
        # budget, and recheck provenance just as for the final report.
        photos = merge_verified_photos(*batches)
        if photos:
            runtime.publish(_reports_verification._verify_report(
                dict(snapshot, photos=photos, photos_total=len(photos)), place,
            ), 'photos')

    publish_photos(searched_photos, verified_image_photos)
    if curated_photos is None:
        curated_photos = runtime.run('description_photos', _photos_collection.description_photos_for_links,
                                     photo_links, vk_token=vk_token, limit=_limits._MAX_PHOTOS, place=place,
                                     default=[])
    publish_photos(curated_photos, searched_photos, verified_image_photos)
    # Always scrape Urban3P/Swalker/… galleries — Yandex/Maps curated hits
    # must not consume the whole photo budget before catalog pages run.
    _SITE_GALLERY_RESERVE = 6
    catalog_budget = max(_SITE_GALLERY_RESERVE, min(_limits._MAX_PHOTOS, (_limits._MAX_PHOTOS * 2) // 3))
    # Seed Urban3P object URLs from image CDN hits when general search omitted them.
    scrape_links = list(merged)
    seen_scrape = {
        str(item.get('url') or '').rstrip('/').casefold()
        for item in scrape_links
    }
    for photo in searched_photos:
        for raw in (photo.get('source_url'), photo.get('image_url')):
            text = str(raw or '')
            if 'urban3p' not in text.casefold():
                continue
            key = text.rstrip('/').casefold()
            if key in seen_scrape:
                continue
            seen_scrape.add(key)
            scrape_links.append({
                'url': text,
                'title': str(photo.get('title') or ''),
            })
    # Pull Urban3P object galleries with their own reserve — site_photos
    # round-robin otherwise shares the budget with YouTube/Rutube thumbs.
    urban_budget = min(8, _limits._MAX_PHOTOS)
    urban_from_search = runtime.run('urban3p_photos', _providers_urban3p.urban3p_photos_for_links,
                                    scrape_links, urban_budget, default=[])
    publish_photos(urban_from_search, curated_photos, searched_photos, verified_image_photos)
    other_budget = max(0, catalog_budget - min(len(urban_from_search), _SITE_GALLERY_RESERVE))
    # The STALK_ZKTMO map forbids copying map content without written consent.
    # Treat its pages as search evidence only; never auto-extract its galleries.
    gallery_links = [item for item in scrape_links
                     if _sources_filtering._host_of(str(item.get('url') or '')) != 'map-stalk-zktmo.ru'
                     and not _sources_filtering._host_of(str(item.get('url') or '')).endswith('.map-stalk-zktmo.ru')]
    site_from_search = runtime.run('site_photos', _photos_collection.site_photos_for_links,
        gallery_links, limit=other_budget, vk_token=vk_token, default=[],
    ) if other_budget else []
    # Interleave Urban3P with Maps/web so one family cannot fill all slots.
    photos = merge_verified_photos(
        urban_from_search, site_from_search, curated_photos, searched_photos, verified_image_photos,
    )
    publish_photos(photos)
    if not merged and photos:
        # Photos already filtered; still re-check promoted landing pages.
        merged = _sources_merge._sources_from_photos(photos)
    if not merged and not photos and not search_diagnostics['successful']:
        # Search outage is different from a valid search with no matching place.
        # Never promote an unverified raw search result into the report.
        raise _domain_rules.DomainError('Не удалось получить данные из открытых источников. Повторите попытку позже.', 502)

    # Curated first, then known urbex catalogs, then the rest of the web.
    def _source_rank(item: dict, *, url_key: str) -> int:
        engine = str(item.get('engine') or '')
        if engine in (
            'description', 'vk', 'dzen', 'yandex_maps', 'urban3p', 'swalker',
            'youtube', 'rutube', 'planetadorog', 'caves', 'urbexstalker', 'urban_explorer',
            'stalkeri', 'minstroyrf', 'web_page',
            'description_page', 'wikimapia',
        ):
            return 0
        url = str(item.get(url_key) or item.get('source_url') or item.get('url') or '')
        if _sources_filtering._is_urbex_site_url(url) or engine in _search_catalogs._URBEX_SITE_DOMAINS:
            return 1
        return 2

    merged.sort(key=lambda item: (
        _source_rank(item, url_key='url'),
        -(item.get('reranker_score') or 0),
        -(item.get('embedding_score') or 0),
        -(item['score'] or 0),
        item['title'],
    ))
    photos.sort(key=lambda item: (
        _source_rank(item, url_key='source_url'),
        -(item['score'] or 0),
        item['title'],
    ))
    return runtime.annotate({
        'place_id': place['id'],
        'place_name': place.get('name'),
        'queries': queries,
        'image_queries': image_queries,
        'source': 'searxng',
        'source_candidates': source_candidates,
        'photo_candidates': photo_candidates,
        'search_diagnostics': search_diagnostics,
        'search_completed_at': _time.time(),
        'total': len(merged),
        'items': merged,
        'photos': photos,
        'photos_total': len(photos),
        'assessment': _reports_assessment.assess_osint_items(merged),
    })


def build_osint_report(
    url: str,
    origin: str,
    place: dict,
    *,
    vk_token: str = '',
    semantic_url: str = '',
    runtime: _report_runtime.ReportRuntime | None = None,
) -> dict:
    return _reports_verification._verify_report(
        _build_osint_report(
            url, origin, place, vk_token=vk_token, semantic_url=semantic_url, runtime=runtime,
        ),
        place,
    )
