"""Candidate enrichment and ranking within the shared evidence budget."""

import infrastructure.osint.limits as _limits
import infrastructure.osint.report_runtime as _report_runtime
import infrastructure.osint.sources.evidence as _sources_evidence
import infrastructure.osint.sources.filtering as _sources_filtering
import infrastructure.osint.sources.identity as _sources_identity
import infrastructure.osint.sources.merge as _sources_merge
import infrastructure.search.semantic_ranking as _infrastructure_search_semantic_ranking


def _enrich_search_results(place, semantic_url, batches, photos, references, *, budget,
                           runtime=None, known_keys=()):
    # Give new results their own candidate budget, so duplicates from the first
    # pass cannot crowd out second-page hits or trigger repeated page fetches.
    fresh_batches = [tuple(row for row in batch if _sources_identity.source_key(row.get('url')) not in known_keys)
                     for batch in batches]
    diverse_sources = _sources_merge._merge_round_robin(fresh_batches, 'url', _limits._MAX_RESULTS * 3)
    pool = _sources_merge._merge_round_robin(
        [diverse_sources, _sources_merge._sources_from_photos(photos)], 'url', _limits._MAX_RESULTS * 3,
    )
    if runtime is not None:
        runtime.pipeline.selected(pool)
    if semantic_url and pool:
        runtime = runtime or _report_runtime.ReportRuntime()
        pool = runtime.run('ranking', _infrastructure_search_semantic_ranking.rank_candidates, semantic_url, place, pool,
                           default=pool, max_seconds=_infrastructure_search_semantic_ranking.RANKING_SECONDS)
    # Listing pages remain available for the audit, but must not consume the
    # page budget or satisfy the adaptive stopping threshold.
    candidates = [row for row in pool if not _sources_filtering._is_junk_source(row)]
    junk = [row for row in pool if _sources_filtering._is_junk_source(row)]
    return _sources_evidence.enrich_candidates(place, candidates, references, budget=budget) + junk


def _accepted_sources(place, candidates, references):
    return [item for item in candidates
            if not _sources_filtering._is_junk_source(item)
            and _sources_identity.verify_source(place, item, references).status == 'accepted']
