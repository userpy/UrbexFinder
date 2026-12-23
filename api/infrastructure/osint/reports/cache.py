"""Serve cached reports, recover missing galleries and retain stale results on errors."""

import domain.rules as _domain_rules
import infrastructure.osint.limits as _limits
import infrastructure.osint.providers.generic as _providers_generic
import infrastructure.osint.providers.instagram as _providers_instagram
import infrastructure.osint.providers.urban3p as _providers_urban3p
import infrastructure.osint.providers.urls as _providers_urls
import infrastructure.osint.providers.vk as _providers_vk
import infrastructure.osint.providers.wikimapia as _providers_wikimapia
import infrastructure.osint.providers.wikimapia_discovery as _wikimapia_discovery
import infrastructure.osint.providers.yandex_maps as _providers_yandex_maps
import infrastructure.osint.report_runtime as _report_runtime
import infrastructure.osint.reports.assembly as _reports_assembly
import infrastructure.osint.reports.repository as _reports_repository
import infrastructure.osint.reports.verification as _reports_verification
import infrastructure.osint.sources.evidence as _sources_evidence
import infrastructure.osint.sources.identity as _sources_identity
import infrastructure.osint.sources.links as _sources_links
import infrastructure.osint.sources.merge as _sources_merge
import time as _time
import urllib.parse as _urllib_parse


def get_or_build_osint_report(
    engine,
    url: str,
    origin: str,
    place: dict,
    *,
    vk_token: str = '',
    semantic_url: str = '',
    refresh: bool = False,
    runtime: _report_runtime.ReportRuntime | None = None,
) -> dict:
    """Serve a persisted report when present; otherwise build and store it."""
    runtime = runtime or _report_runtime.ReportRuntime()
    stored = _reports_repository.load_osint_report(engine, int(place['id']))
    saved = _reports_verification._refilter_report(stored, place) if stored is not None else None
    publish = runtime.on_update

    def retain_evidence(report):
        if not saved:
            return report
        # Current source evidence takes precedence, including explicit conflicts.
        # A new search can miss a previously verified page, even when it finishes
        # successfully. Keep those sources (also reports without photos) until
        # new evidence for that same source supersedes them.
        current_keys = {_sources_identity.source_key(row.get('url'))
                        for row in [*report.get('items', []), *report.get('source_candidates', [])]}
        current_keys.update(_sources_identity.source_key(row['candidate'].get('url'))
                            for row in report.get('verification', {}).get('sources', []))
        parents = [item for item in _reports_verification._verified_items(saved)
                   if _sources_identity.source_key(item.get('url')) not in current_keys]
        return _reports_verification._verify_report(dict(
            report, items=[*report.get('items', []), *parents],
            photos=[*report.get('photos', []), *saved.get('photos', [])],
        ), place)

    if publish:
        runtime.on_update = lambda event: publish(dict(event, report=retain_evidence(event['report'])))
    try:
        return _get_or_build_osint_report(
            engine, url, origin, place, vk_token=vk_token, semantic_url=semantic_url,
            refresh=refresh, runtime=runtime, stored=stored, retain_evidence=retain_evidence,
        )
    finally:
        runtime.on_update = publish


def _get_or_build_osint_report(
    engine, url, origin, place, *, vk_token, semantic_url, refresh, runtime, stored, retain_evidence,
) -> dict:
    place_id = int(place['id'])
    if stored is not None:
        runtime.publish(_reports_verification._refilter_report(stored, place), 'cached')

    def persist(report):
        report = runtime.annotate(report)
        report = retain_evidence(report)
        if runtime.remaining <= 0:
            return _reports_repository._report_for_response(report, cached=False, updated_at=None)
        return _reports_repository.save_osint_report(engine, place_id, report)
    # Only use the stored result without searching when the full search is fresh.
    # Explicit refresh=True always performs a new search.
    if not refresh and stored is not None and (not url or not _reports_repository._report_is_stale(stored)):
        filtered = _reports_verification._refilter_report(stored, place)
        # Legacy empty estate galleries need an explicit retry too. Do this
        # before discovery so unrelated search work cannot consume its budget.
        estate_parents = {_sources_identity.source_key(photo.get('source_url'))
                          for photo in filtered['photos']}
        missing_estates = [
            link for link in _sources_links.links_from_description(str(place.get('description') or ''))
            if (_urllib_parse.urlparse(link['url']).hostname or '').lower() in {
                'podmoskovnye.ru', 'www.podmoskovnye.ru',
            } and not _sources_links.is_direct_image_url(link['url'])
            and _sources_identity.source_key(link['url']) not in estate_parents
        ]
        if missing_estates and _time.time() - stored.get('estate_photos_checked_at', 0) >= 300:
            recovered = runtime.run('description_photos', _providers_generic.generic_page_photos_for_links,
                                    missing_estates, limit=_limits._MAX_PHOTOS, default=[])
            filtered['estate_photos_checked_at'] = _time.time()
            filtered['photos'] = _sources_merge._merge(
                [tuple(recovered), tuple(filtered['photos'])], 'image_url', _limits._MAX_PHOTOS,
            )
            return persist(_reports_verification._verify_report(filtered, place))
        # Older reports may contain no Wikimapia candidate at all. Recover the
        # nearby object's gallery independently of search-engine coverage.
        if (not any(photo.get('engine') == 'wikimapia' for photo in filtered['photos'])
                and _sources_identity.coordinates(place)
                and _time.time() - stored.get('wikimapia_discovery_checked_at', 0) >= 300):
            recovered = runtime.run(
                'wikimapia_discovery', _wikimapia_discovery.discover_photos,
                place, '', origin, default=[], max_seconds=4,
            )
            filtered['wikimapia_discovery_checked_at'] = _time.time()
            gallery = _reports_verification._verify_report({'photos': recovered}, place)
            if gallery['photos']:
                # Put the verified gallery parent ahead of old search audits;
                # otherwise the 60-source verification cap can omit it.
                filtered['items'] = _sources_merge._merge(
                    [tuple(_reports_verification._verified_items(gallery)), tuple(filtered['items'])],
                    'url', _limits._MAX_RESULTS,
                )
                filtered['photos'] = _sources_merge._merge_round_robin(
                    [gallery['photos'], filtered['photos']], 'image_url', _limits._MAX_PHOTOS,
                )
                filtered = _reports_verification._verify_report(filtered, place)
                runtime.publish(filtered, 'photos')
                return persist(filtered)
        missing_identity = []
        for row in filtered.get('verification', {}).get('sources', []):
            candidate = row.get('candidate') or {}
            identity = candidate.get('page_identity') or {}
            if (_providers_wikimapia.is_object_url(str(candidate.get('url') or ''))
                    and (row.get('status') == 'unconfirmed'
                         or identity.get('latitude') is None
                         or identity.get('longitude') is None
                         or not str(identity.get('text') or '').strip()
                         or not _providers_wikimapia.has_current_comment_metadata(identity))):
                missing_identity.append(candidate)
        if missing_identity and _time.time() - stored.get('wikimapia_identity_checked_at', 0) >= 300:
            references = [link['url'] for link in _sources_links.links_from_description(str(place.get('description') or ''))]
            recovered_sources = _sources_evidence.enrich_candidates(place, missing_identity, references,
                                                   budget=_sources_evidence.EvidenceBudget(deadline=runtime.deadline,
                                                                         page_events=runtime.pipeline.page_events))
            filtered['items'] = recovered_sources + filtered['items']
            filtered = _reports_verification._refilter_report(filtered, place)
            filtered['wikimapia_identity_checked_at'] = _time.time()
        gallery_urls = {photo.get('source_url') for photo in filtered['photos']
                        if photo.get('engine') == 'wikimapia'}
        missing_wikimapia = [
            link for link in _reports_verification._verified_items(filtered)
            if _providers_wikimapia.is_object_url(str(link.get('url') or ''))
            and link['url'] not in gallery_urls
        ]
        if missing_wikimapia and _time.time() - stored.get('wikimapia_checked_at', 0) >= 300:
            recovered = runtime.run('wikimapia_photos', _providers_generic.wikimapia_photos_for_links,
                                     missing_wikimapia, _limits._MAX_PHOTOS, default=[])
            filtered['wikimapia_checked_at'] = _time.time()
            filtered['photos'] = _sources_merge._merge(
                [tuple(recovered), tuple(filtered['photos'])], 'image_url', _limits._MAX_PHOTOS,
            )
            filtered['photos_total'] = len(filtered['photos'])
            return persist(_reports_verification._verify_report(filtered, place))
        instagram_parents = {_sources_identity.source_key(photo.get('source_url')) for photo in filtered['photos']
                             if photo.get('engine') == 'instagram'}
        missing_instagram = [link for link in _sources_links.links_from_description(str(place.get('description') or ''))
                             if _providers_instagram.post_url(link['url'])
                             and _sources_identity.source_key(link['url']) not in instagram_parents]
        if missing_instagram and _time.time() - stored.get('instagram_photos_checked_at', 0) >= 300:
            recovered = runtime.run('instagram_photos', _providers_instagram.instagram_photos_for_links,
                                    missing_instagram, _limits._MAX_PHOTOS, default=[])
            filtered['instagram_photos_checked_at'] = _time.time()
            filtered['photos'] = _sources_merge._merge([tuple(recovered), tuple(filtered['photos'])], 'image_url', _limits._MAX_PHOTOS)
            return persist(_reports_verification._verify_report(filtered, place))
        vk_parents = {_sources_identity.source_key(photo.get('source_url')) for photo in filtered['photos']
                      if photo.get('engine') == 'vk'}
        missing_vk = [link for link in _sources_links.links_from_description(str(place.get('description') or ''))
                      if _providers_urls.is_vk_group_url(link['url']) and _sources_identity.source_key(link['url']) not in vk_parents]
        if missing_vk and _time.time() - stored.get('vk_photos_checked_at', 0) >= 300:
            recovered = runtime.run('vk_photos', _providers_vk.vk_photos_for_links,
                                     vk_token, missing_vk, _limits._MAX_PHOTOS, default=[])
            filtered['vk_photos_checked_at'] = _time.time()
            filtered['photos'] = _sources_merge._merge([tuple(recovered), tuple(filtered['photos'])], 'image_url', _limits._MAX_PHOTOS)
            return persist(_reports_verification._verify_report(filtered, place))
        urban_parents = {_sources_identity.source_key(photo.get('source_url')) for photo in filtered['photos']
                         if photo.get('engine') == 'urban3p'}
        missing_urban = [link for link in _sources_links.links_from_description(str(place.get('description') or ''))
                         if link.get('category') == 'urban3p'
                         and _sources_identity.source_key(link['url']) not in urban_parents]
        if missing_urban and _time.time() - stored.get('urban3p_photos_checked_at', 0) >= 300:
            recovered = runtime.run('urban3p_photos', _providers_urban3p.urban3p_photos_for_links,
                                     missing_urban, _limits._MAX_PHOTOS, default=[])
            filtered['urban3p_photos_checked_at'] = _time.time()
            filtered['photos'] = _sources_merge._merge([tuple(recovered), tuple(filtered['photos'])], 'image_url', _limits._MAX_PHOTOS)
            return persist(_reports_verification._verify_report(filtered, place))
        # A transient source failure must not freeze an empty gallery forever.
        # Retry missing description galleries, at most once per five minutes.
        gallery_sources = {
            str(photo.get('source_url') or '').rstrip('/')
            for photo in filtered.get('photos', [])
            if photo.get('engine') == 'geocache'
        }
        missing = [
            link for link in _sources_links.links_from_description(str(place.get('description') or ''))
            if (_urllib_parse.urlparse(link['url']).hostname or '').lower() in {
                'geocaching.su', 'www.geocaching.su', 'geocaching.ru', 'www.geocaching.ru',
            } and link['url'].rstrip('/') not in gallery_sources
        ]
        if missing and _time.time() - stored.get('geocache_photos_checked_at', 0) >= 300:
            recovered = runtime.run('description_photos', _providers_generic.generic_page_photos_for_links,
                                     missing, limit=_limits._MAX_PHOTOS, default=[])
            filtered['geocache_photos_checked_at'] = _time.time()
            filtered['photos'] = _sources_merge._merge(
                [tuple(recovered), tuple(filtered.get('photos', []))],
                'image_url', _limits._MAX_PHOTOS,
            )
            filtered['photos_total'] = len(filtered['photos'])
            return persist(_reports_verification._verify_report(filtered, place))
        # Re-read confirmed Yandex organizations whose legacy search thumbnails
        # lack gallery provenance. Keep failures under a five-minute cooldown.
        yandex_parents = {_sources_identity.source_key(photo.get('source_url')) for photo in filtered['photos']
                          if photo.get('engine') == 'yandex_maps'}
        missing_yandex = [item for item in _reports_verification._verified_items(filtered)
                          if _sources_identity.source_key(item.get('url')).startswith('yandex_maps:')
                          and _sources_identity.source_key(item.get('url')) not in yandex_parents][:2]
        if missing_yandex and _time.time() - stored.get('yandex_photos_checked_at', 0) >= 300:
            recovered = runtime.run('yandex_photos', _providers_yandex_maps.yandex_maps_photos_for_links,
                                     missing_yandex, _limits._MAX_PHOTOS, default=[])
            filtered['yandex_photos_checked_at'] = _time.time()
            filtered['photos'] = _sources_merge._merge([tuple(recovered), tuple(filtered['photos'])], 'image_url', _limits._MAX_PHOTOS)
            return persist(_reports_verification._verify_report(filtered, place))
        # Persist tightened filters so junk does not return next time.
        if (
            filtered.get('verification') != stored.get('verification')
            or filtered.get('wikimapia_discovery_checked_at') != stored.get('wikimapia_discovery_checked_at')
            or filtered.get('wikimapia_identity_checked_at') != stored.get('wikimapia_identity_checked_at')
            or filtered.get('items') != stored.get('items')
            or filtered.get('total') != stored.get('total')
            or filtered.get('photos_total') != stored.get('photos_total')
            or filtered.get('photos') != stored.get('photos')
            or filtered.get('timeline') != stored.get('timeline')
            or filtered.get('history_observations') != stored.get('history_observations')
        ):
            return persist(_reports_verification._verify_report(filtered, place))
        return runtime.annotate(filtered)
    try:
        report = _reports_assembly.build_osint_report(
            url, origin, place, vk_token=vk_token, semantic_url=semantic_url, runtime=runtime,
        )
    except _domain_rules.DomainError as exc:
        # Stale-while-error: do not blank out a previously verified report on a
        # temporary SearXNG failure. Caller can display stale=True explicitly.
        status = (getattr(exc, 'status_code', None)
                  or getattr(exc, 'status', None)
                  or getattr(exc, 'code', None))
        if not refresh and stored is not None and status in (502, 503):
            fallback = _reports_verification._refilter_report(stored, place)
            fallback['stale'] = True
            return fallback
        raise
    # Merge missing verified sources in persist(), including an empty search.
    # Returning the old report wholesale here would resurrect sources that the
    # current audit explicitly rejected and bypass its contradictory evidence.
    return persist(report)
