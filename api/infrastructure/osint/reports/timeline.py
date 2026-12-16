"""Dated historical claims from identity-verified report sources.

Publication timestamps, search queries and undated claims never supply event
dates. Ambiguous sentences are omitted rather than assigned a guessed year.
"""
from datetime import date
from hashlib import sha256
import re

from infrastructure.osint.sources.identity import source_key

_MONTHS = dict(zip(
    ('января', 'февраля', 'марта', 'апреля', 'мая', 'июня',
     'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря'), range(1, 13),
))
_YEAR = r'(?:1\d{3}|20\d{2})'
_DATE = re.compile(
    rf'(?<![\w/])(?:\d{{1,2}}\.\d{{1,2}}\.{_YEAR}'
    rf'|{_YEAR}-\d{{2}}-\d{{2}}'
    rf'|\d{{1,2}}\s+(?:{"|".join(_MONTHS)})\s+{_YEAR}'
    rf'|{_YEAR}\s*[–—-]\s*{_YEAR}'
    rf'|{_YEAR}(?:-х)?)\b', re.I,
)
_EVENTS = (
    ('fire', 'Пожар', r'\b(?:пожар|сгорел[аои]?|горел[аои]?)\b'),
    ('demolition', 'Снос', r'\b(?:снес[её]н\w*|снесли|снос\w*|демонтирован\w*|разобран\w*)\b'),
    ('restoration', 'Восстановление', r'\b(?:реставр\w*|реконстру\w*|восстановлен\w*|восстановили)\b'),
    ('closure', 'Закрытие', r'\b(?:закры[лт]\w*|прекрати[лв]\w*\s+(?:работу|деятельность)|остановлено\s+производство)\b'),
    ('abandonment', 'Запустение', r'\b(?:заброшен\w*|покинут\w*|опустел\w*)\b'),
    ('opening', 'Открытие', r'\b(?:откры[лт]\w*|основан\w*|введ[её]н\w*\s+в\s+эксплуатацию|начал\w*\s+работу)\b'),
    ('construction', 'Строительство', r'\b(?:построен\w*|построили|строил\w*|возвед[её]н\w*|строительств\w*)\b'),
    ('renaming', 'Переименование', r'\b(?:переименован\w*|переименовали|получил\w*\s+название)\b'),
    ('ownership', 'Смена принадлежности', r'\b(?:передан\w*|продан\w*|выкуплен\w*|национализирован\w*|приватизирован\w*)\b'),
)
_PATTERNS = [(kind, title, re.compile(pattern, re.I)) for kind, title, pattern in _EVENTS]
_UNCERTAIN = re.compile(
    r'\?|\b(?:не|возможно|вероятно|предположительно|якобы|слух\w*|'
    r'планир\w*|запланир\w*|намеч\w*|проект\w*|будет|будут|должен|должна|'
    r'намерен\w*|ожида\w*)\b', re.I,
)


def _event_date(match, sentence, today):
    raw = match.group()
    before = sentence[:match.start()]
    # "До 1990" or "после 1990" is a bound, not a dated event.
    if re.search(r'\b(?:до|после|ранее|позднее|к)\s*$', before, re.I):
        return None
    try:
        precision = 'year'
        if re.fullmatch(r'\d{1,2}\.\d{1,2}\.\d{4}', raw):
            day, month, year = map(int, raw.split('.'))
            start = end = date(year, month, day)
            precision = 'day'
        elif re.fullmatch(r'\d{4}-\d{2}-\d{2}', raw):
            start = end = date.fromisoformat(raw)
            precision = 'day'
        elif month := re.search('|'.join(_MONTHS), raw, re.I):
            numbers = re.findall(r'\d+', raw)
            start = end = date(int(numbers[1]), _MONTHS[month.group().lower()], int(numbers[0]))
            precision = 'day'
        else:
            years = [int(n) for n in re.findall(r'\d{4}', raw)]
            start = date(years[0], 1, 1)
            end = date(years[-1], 12, 31)
            if raw.endswith('-х'):
                if years[0] % 10:
                    return None
                end = date(years[0] + 9, 12, 31)
                precision = 'decade'
            elif len(years) == 2:
                precision = 'range'
        if start > end or start > today:
            return None
        qualifier = re.search(r'\b(около|примерно|(?:в\s+)?(?:начале|середине|конце))\s*$', before, re.I)
        approximate = qualifier is not None
        label = (start.strftime('%d.%m.%Y') if precision == 'day' else
                 f'{start.year}–{end.year}' if precision == 'range' else
                 f'{start.year}-е' if precision == 'decade' else str(start.year))
        if qualifier:
            label = qualifier[1].capitalize() + ' ' + raw
        return dict(date=label, date_start=start.isoformat(), date_end=end.isoformat(),
                    precision=precision, approximate=approximate)
    except (ValueError, IndexError):
        return None


def _sentences(text):
    # Keep dots in numeric dates and abbreviations such as "1990 г.".
    text = re.sub(r'[^\S\n]+', ' ', str(text or ''))
    for sentence in re.split(r'(?<!\bг\.)(?<=[.!?;])\s+(?=[А-ЯЁA-Z0-9])|\n+', text):
        if _UNCERTAIN.search(sentence):
            continue
        # Distinct dated clauses can describe separate events in one sentence.
        for clause in re.split(r',\s*(?:а\s+|но\s+)?(?=(?:в|с)\s+(?:1\d{3}|20\d{2})\b)', sentence, flags=re.I):
            clause = clause.strip(' ;')
            if 10 <= len(clause) <= 600:
                yield clause


def place_timeline(items: list[dict], *, today: date | None = None) -> list[dict]:
    """Caller supplies only verified sources; preserve each claim's evidence."""
    today = today or date.today()
    events = {}
    for item in items[:60]:
        url = str(item.get('url') or '')
        key = source_key(url)
        if not key or item.get('verified') is False or item.get('verification_status', 'accepted') != 'accepted':
            continue
        identity = item.get('page_identity') or {}
        primary = identity if identity.get('source_key') == key else {}
        title = str(primary.get('title') or item.get('title') or 'Источник')
        texts = [primary.get('text'), item.get('snippet'), title]
        for text in texts:
            for sentence in _sentences(str(text or '')[:8000]):
                dates = list(_DATE.finditer(sentence))
                if len(dates) != 1 or _UNCERTAIN.search(sentence):
                    continue
                dated = _event_date(dates[0], sentence, today)
                if not dated:
                    continue
                matches = [(kind, label) for kind, label, pattern in _PATTERNS if pattern.search(sentence)]
                if not matches:
                    continue
                # One evidence sentence remains one event even if it says
                # "built and opened"; do not invent a second date or claim.
                kind, label = matches[0] if len(matches) == 1 else ('history', 'Событие')
                normalized = re.sub(r'\W+', ' ', sentence.casefold().replace('ё', 'е')).strip()
                event_key = (dated['date_start'], dated['date_end'], kind, normalized)
                if event_key not in events:
                    events[event_key] = dict(
                        id=sha256(repr(event_key).encode()).hexdigest()[:20],
                        **dated, kind=kind, title=label, excerpt=sentence, sources=[],
                    )
                sources = events[event_key]['sources']
                if not any(source_key(source['url']) == key for source in sources):
                    sources.append({'url': url, 'title': title[:300]})
    return sorted(events.values(), key=lambda row: (row['date_start'], row['date_end'], row['id']))[:60]
