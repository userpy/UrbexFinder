"""Shared search, report-cache and result-count limits."""

import infrastructure.osint.search.scopes as _search_scopes


_SEARCH_DEADLINE = 26.0  # soft retrieval budget; enrichment has its own runtime
_REPORT_TTL_SECONDS = 7 * 24 * 3600  # the HTTP-facing cache is independent
_MAX_RESULTS = 12
_MAX_PHOTOS = 12
_MAX_QUERIES = 7  # includes one dedicated organization-affiliation query
_MAX_IMAGE_QUERIES = 3
_MIN_CONFIRMED_SOURCES = _search_scopes.MIN_CONFIRMED_SOURCES
