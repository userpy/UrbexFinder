"""Conservative historical-name and organization claims from report sources."""

import re

import infrastructure.osint.reports.assessment as _reports_assessment
import infrastructure.osint.sources.profile as _sources_profile


_ALIAS_PATTERNS = (
    re.compile(r"\b(?:ранее\s+)?(?:известен|известна|известно)\s+как\s+[«\"]?([^»\".!?;\n,]{2,100})", re.I),
    re.compile(r"\b(?:ранее|прежде)\s+(?:называл(?:ся|ась|ось|ись)|именовал(?:ся|ась|ось|ись))\s+[«\"]?([^»\".!?;\n,]{2,100})", re.I),
    re.compile(r"\b(?:прежнее|бывшее|историческое)\s+название\s*[:—-]?\s*[«\"]?([^»\".!?;\n,]{2,100})", re.I),
    re.compile(r"\bтакже\s+называ(?:ется|лся|лась|лось|лись)\s+[«\"]?([^»\".!?;\n,]{2,100})", re.I),
)
_OWNERSHIP_PATTERN = re.compile(
    r"\b(?:принадлеж\w*|собственник\w*|владелец|владельц\w*|в\s+собственност\w*|"
    r"(?:является|был\w*)\s+собственност\w*|"
    r"на\s+баланс\w*|передан\w*\s+(?:в|на)|закреплён\w*\s+за|закреплен\w*\s+за|"
    r"в\s+ведении|подведомствен\w*|ведомственн\w*\s+принадлежност\w*|"
    r"эксплуатир\w*|управля\w*|оператор\w*|арендатор\w*|арендует|в\s+аренд\w*)\b",
    re.I,
)
_FORMER_PATTERN = re.compile(
    r"\b(?:ранее|прежде|бывш\w*|до\s+(?:19|20)\d{2}|принадлежал[аио]?|"
    r"в\s+советск\w*\s+(?:время|период)|"
    r"находил\w*ся\s+на\s+баланс\w*|был\w*\s+(?:в\s+)?(?:собственност\w*|ведении|аренде))\b",
    re.I,
)
_CURRENT_PATTERN = re.compile(
    r"\b(?:сейчас|ныне|в\s+настоящее\s+время|принадлежит|является\s+собственност\w*|"
    r"находится\s+на\s+баланс\w*)\b",
    re.I,
)
_ORGANIZATION_KINDS = {
    "ownership": re.compile(r"\b(?:собственник\w*|владелец|владельц\w*|собственност\w*)\b", re.I),
    "affiliation": re.compile(r"\b(?:на\s+баланс\w*|в\s+ведении|подведомствен\w*|ведомственн\w*\s+принадлежност\w*)\b", re.I),
    "operator": re.compile(r"\b(?:эксплуатир\w*|управля\w*|оператор\w*)\b", re.I),
    "tenant": re.compile(r"\b(?:арендатор\w*|арендует|в\s+аренд\w*)\b", re.I),
}
_QUESTION_PATTERN = re.compile(r"\b(?:какой\s+организации|кому\s+принадлеж|кто\s+(?:владелец|собственник))", re.I)
_UNCERTAIN_PATTERN = re.compile(
    r"\b(?:неизвест\w*|не\s+(?:извест\w*|установлен\w*|подтвержд[её]н\w*|принадлеж\w*)|"
    r"возможно|вероятно|предположительно|по\s+слухам)\b", re.I,
)


def _organization_kind(sentence: str) -> str:
    kinds = [kind for kind, pattern in _ORGANIZATION_KINDS.items() if pattern.search(sentence)]
    if len(kinds) == 1:
        return kinds[0]
    # «Принадлежал заводу» alone does not establish a property right.
    if not kinds and re.search(r"\bпринадлеж\w*", sentence, re.I):
        return "affiliation"
    return "unspecified"


def _source_date(item: dict) -> str | None:
    for key in ("published_at", "published_date", "publication_date", "published", "date", "pubdate", "created_at", "timestamp"):
        raw = item.get(key)
        if isinstance(raw, str) and re.fullmatch(r"(?:19|20)\d{2}", raw.strip()):
            return raw.strip()
        parsed = _reports_assessment._date_from_value(raw)
        if parsed:
            return parsed.date().isoformat()
    return None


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

            if (not _OWNERSHIP_PATTERN.search(sentence) or not url
                    or '?' in sentence or _QUESTION_PATTERN.search(sentence)
                    or _UNCERTAIN_PATTERN.search(sentence)):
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
                "kind": _organization_kind(sentence),
                "source_title": title,
                "source_url": url,
                "source_date": _source_date(item),
                "excerpt": _claim_excerpt(sentence),
            })

    return {"alternate_names": alternate_names[:30], "organizations": organizations[:20]}
