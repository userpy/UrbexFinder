"""Conservative historical-name and organization claims from report sources."""

import re

import infrastructure.osint.sources.profile as _sources_profile


_ALIAS_PATTERNS = (
    re.compile(r"\b(?:ранее\s+)?(?:известен|известна|известно)\s+как\s+[«\"]?([^»\".!?;\n,]{2,100})", re.I),
    re.compile(r"\b(?:ранее|прежде)\s+(?:называл(?:ся|ась|ось|ись)|именовал(?:ся|ась|ось|ись))\s+[«\"]?([^»\".!?;\n,]{2,100})", re.I),
    re.compile(r"\b(?:прежнее|бывшее|историческое)\s+название\s*[:—-]?\s*[«\"]?([^»\".!?;\n,]{2,100})", re.I),
    re.compile(r"\bтакже\s+называ(?:ется|лся|лась|лось|лись)\s+[«\"]?([^»\".!?;\n,]{2,100})", re.I),
)
_OWNERSHIP_PATTERN = re.compile(
    r"\b(?:принадлеж\w*|собственник\w*|владельц\w*|в\s+собственност\w*|"
    r"на\s+баланс\w*|передан\w*\s+(?:в|на)|закреплён\w*\s+за|закреплен\w*\s+за|"
    r"эксплуатир\w*|управля\w*)\b",
    re.I,
)
_FORMER_PATTERN = re.compile(
    r"\b(?:ранее|прежде|бывш\w*|до\s+(?:19|20)\d{2}|принадлежал[аио]?|"
    r"находил\w*ся\s+на\s+баланс\w*|был\w*\s+(?:в\s+)?собственност\w*)\b",
    re.I,
)
_CURRENT_PATTERN = re.compile(
    r"\b(?:сейчас|ныне|в\s+настоящее\s+время|принадлежит|является\s+собственност\w*|"
    r"находится\s+на\s+баланс\w*)\b",
    re.I,
)


def _sentences(value: object) -> list[str]:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return [
        part.strip()
        for part in re.split(
            r"(?<=[.!?])\s+|,\s*(?=(?:сейчас|ныне|в\s+настоящее\s+время|ранее|прежде|до\s+(?:19|20)\d{2})\b)|\s*\|\s*",
            text,
            flags=re.I,
        )
        if part.strip()
    ]


def _claim_excerpt(sentence: str) -> str:
    return sentence[:360].rstrip()


def place_facts(place: dict, items: list[dict]) -> dict:
    """Return source-linked claims; do not infer facts from search queries."""
    alternate_names = [
        {"name": name, "source": "card", "source_title": "Карточка места", "source_url": ""}
        for name in _sources_profile.explicit_aliases(place)
    ]
    seen_names = {item["name"].casefold() for item in alternate_names}
    organizations = []
    seen_claims = set()

    for item in items:
        url = str(item.get("url") or "")
        title = str(item.get("title") or "Источник")
        for sentence in _sentences(f"{title}. {item.get('snippet') or ''}"):
            for pattern in _ALIAS_PATTERNS:
                match = pattern.search(sentence)
                if not match:
                    continue
                name = match.group(1).strip(" \t\r\n«»\"'—-:;,.()")
                key = name.casefold()
                if len(name) >= 2 and key not in seen_names and url:
                    seen_names.add(key)
                    alternate_names.append({
                        "name": name,
                        "source": "report",
                        "source_title": title,
                        "source_url": url,
                        "excerpt": _claim_excerpt(sentence),
                    })
                break

            if not _OWNERSHIP_PATTERN.search(sentence) or not url:
                continue
            claim_key = (url, sentence.casefold())
            if claim_key in seen_claims:
                continue
            seen_claims.add(claim_key)
            relationship = "former" if _FORMER_PATTERN.search(sentence) else (
                "current" if _CURRENT_PATTERN.search(sentence) else "unspecified"
            )
            organizations.append({
                "relationship": relationship,
                "source_title": title,
                "source_url": url,
                "excerpt": _claim_excerpt(sentence),
            })

    return {"alternate_names": alternate_names[:30], "organizations": organizations[:20]}