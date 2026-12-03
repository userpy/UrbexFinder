"""Collect and combine provider galleries within per-family photo budgets."""
from __future__ import annotations

import infrastructure.osint.providers.dzen as _providers_dzen
import infrastructure.osint.providers.generic as _providers_generic
import infrastructure.osint.providers.instagram as _providers_instagram
import infrastructure.osint.providers.rutube as _providers_rutube
import infrastructure.osint.providers.swalker as _providers_swalker
import infrastructure.osint.providers.urban3p as _providers_urban3p
import infrastructure.osint.providers.vk as _providers_vk
import infrastructure.osint.providers.wikimapia as _providers_wikimapia
import infrastructure.osint.providers.yandex_maps as _providers_yandex_maps
import infrastructure.osint.providers.youtube as _providers_youtube


def site_photos_for_links(
    links: list[dict],
    limit: int = _providers_vk._MAX_VK_PHOTOS,
    *,
    vk_token: str = '',
) -> list[dict]:
    """VK + Urban3P + Swalker + YouTube + Rutube + Планета/caves/web galleries."""
    if limit <= 0:
        return []
    # Fetch each family with its own budget, then round-robin so one report
    # cannot crowd out YouTube/Rutube/Планета/VK.
    family_limit = max(limit, 4)
    buckets = [
        _providers_generic.wikimapia_photos_for_links(links, family_limit),
        _providers_vk.vk_photos_for_links(vk_token, links, family_limit),
        _providers_instagram.instagram_photos_for_links(links, family_limit),
        _providers_urban3p.urban3p_photos_for_links(links, family_limit),
        _providers_swalker.swalker_photos_for_links(links, family_limit),
        _providers_youtube.youtube_photos_for_links(links, family_limit),
        _providers_rutube.rutube_photos_for_links(links, family_limit),
        _providers_generic.generic_page_photos_for_links(
            [link for link in links if not _providers_wikimapia.is_object_url(str(link.get('url') or ''))],
            family_limit,
        ),
    ]
    photos: list[dict] = []
    seen: set[str] = set()
    index = 0
    while len(photos) < limit and any(buckets):
        bucket = buckets[index % len(buckets)]
        index += 1
        if not bucket:
            continue
        item = bucket.pop(0)
        key = str(item.get('image_url') or '').rstrip('/').casefold()
        if not key or key in seen:
            continue
        seen.add(key)
        photos.append(item)
    return photos


def description_photos_for_links(
    links: list[dict],
    *,
    vk_token: str = '',
    limit: int = _providers_vk._MAX_VK_PHOTOS,
    place: dict | None = None,
) -> list[dict]:
    """VK + Dzen + Maps + site/web/video photos from description links."""
    photos: list[dict] = []
    seen: set[str] = set()

    def absorb(batch: list[dict]) -> None:
        for item in batch:
            if len(photos) >= limit:
                return
            key = str(item.get('image_url') or '').rstrip('/').casefold()
            if not key or key in seen:
                continue
            seen.add(key)
            photos.append(item)

    absorb(_providers_wikimapia.direct_photos(links))
    absorb(_providers_dzen.dzen_photos_for_links(links, limit))
    if len(photos) < limit:
        absorb(_providers_yandex_maps.yandex_maps_photos_for_links(links, limit - len(photos)))
    # Reserve room for Urban3P/Swalker galleries before Maps org photos fill the budget.
    site_reserve = min(6, max(0, limit - len(photos)))
    maps_budget = max(0, limit - len(photos) - site_reserve)
    if place is not None and maps_budget > 0:
        absorb(_providers_yandex_maps.yandex_maps_photos_for_place(place, maps_budget))
    if len(photos) < limit:
        absorb(site_photos_for_links(
            links, limit - len(photos), vk_token=vk_token,
        ))
    return photos
