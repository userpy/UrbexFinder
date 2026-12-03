"""Shared URL validation, metadata patterns and provider logging."""
from __future__ import annotations

import logging as _logging
import re as _re
import urllib.parse as _urllib_parse


_log = _logging.getLogger(__name__)
_OG_IMAGE_RE = _re.compile(
    r'<meta[^>]+(?:property|name)=["\'](?:og:image|twitter:image)["\'][^>]+content=["\']([^"\']+)["\']'
    r'|<meta[^>]+content=["\']([^"\']+)["\'][^>]+(?:property|name)=["\'](?:og:image|twitter:image)["\']',
    _re.IGNORECASE,
)


def _http_url(value: object) -> str | None:
    text = str(value or '').strip()
    if not text.startswith(('http://', 'https://')):
        return None
    # Trim trailing punctuation often left from prose.
    text = text.rstrip(".,!?;:)}]\"'")
    try:
        parsed = _urllib_parse.urlparse(text)
    except ValueError:
        return None
    if parsed.scheme not in ('http', 'https') or not parsed.netloc:
        return None
    return text[:2000]
