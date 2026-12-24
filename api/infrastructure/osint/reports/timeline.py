"""Dated historical claims from identity-verified report sources.

Comment age may provide an approximate publication year, never a visit date.
Ambiguous claims are omitted rather than assigned a guessed year.
"""
from datetime import date
from hashlib import sha256
import re

from infrastructure.osint.sources.identity import source_key
from infrastructure.osint.providers.wikimapia import object_url
from urllib.parse import urlparse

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
    rf'|{_YEAR}(?:-[хй])?)\b', re.I,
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
_COMMENT_VISIT = re.compile(r'\b(?:отдыхал[аи]?|отдыхали|посетил[аи]?|побывал[аи]?)\b', re.I)
_COMMENT_VISIT_MEMORY = re.compile(r'\bоказаться\s+(?:там|здесь|в\s+(?:н[её]м|ней|них))\b', re.I)
_COMMENT_PRESENCE = re.compile(
    r'\bпров[её]л(?:а|и)?\s+(?:в\s+(?:н[её]м|ней|них|'
    r'этом\s+(?:месте|здании|бункере|лагере))|там|здесь)\b', re.I,
)
_COMMENT_AGE = re.compile(
    r'^\s*(\d{1,2})\s+(?:years?\s+ago|лет\s+назад|год(?:а)?\s+назад)'
    r'(?:\s*(?:[|·]\s*)?(?:reply|ответить)\b)?\s*$', re.I,
)
_COMMENT_CONDITION = re.compile(
    r'\b(?:остов\w*|руин\w*|разруш\w*|заколочен\w*|зарос\w*|'
    r'ремонт\w*|крыш[аи]?\s+нет|без\s+(?:крыш\w*|ст[её]кол)|'
    r'в\s+зданиях\s+раст[её]т\s+лес)\b', re.I,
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


def place_timeline(items: list[dict], *, today: date | None = None, place: dict | None = None) -> list[dict]:
    """Caller supplies only verified sources; preserve each claim's evidence."""
    today = today or date.today()
    events = {}
    for item_index, item in enumerate(items[:60]):
        url = str(item.get('url') or '')
        key = source_key(url)
        if not key or item.get('verified') is False or item.get('verification_status', 'accepted') != 'accepted':
            continue
        identity = item.get('page_identity') or {}
        primary = identity if identity.get('source_key') == key else {}
        title = str(primary.get('title') or item.get('title') or 'Источник')
        texts = [primary.get('text'), item.get('snippet'), title]
        if item_index == 0 and place:
            texts.append(place.get('description'))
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
    dated_comments = _dated_comment_visits(items, today)
    return sorted([*events.values(), *dated_comments],
                  key=lambda row: (row['date_start'], row['date_end'], row['id']))[:60]


def _comment_records(items):
    """Read comments only from accepted, same-object Wikimapia pages."""
    seen = set()
    for item in items[:60]:
        url = object_url(str(item.get('url') or ''))
        if not url or item.get('verified') is False or item.get('verification_status', 'accepted') != 'accepted':
            continue
        key = source_key(url)
        primary = item.get('page_identity') or {}
        if primary.get('source_key') != key:
            continue
        for comment in (primary.get('wikimapia_comments') or [])[:50]:
            if not isinstance(comment, dict) or not re.fullmatch(r'\d+', str(comment.get('id') or '')):
                continue
            comment_key = f'{key}:comment:{comment["id"]}'
            if comment_key in seen:
                continue
            seen.add(comment_key)
            yield {
                'id': comment_key, 'evidence_type': 'comment',
                'text': re.sub(r'\s+', ' ', str(comment.get('text') or '')).strip()[:2000],
                'author': str(comment.get('author') or 'Посетитель')[:100],
                'age': str(comment.get('age') or '')[:80],
                'source_title': str(primary.get('title') or item.get('title') or 'Wikimapia')[:300],
                'source_url': urlparse(url)._replace(fragment=f'comment-{comment["id"]}').geturl(),
            }


def _comment_age_date(age, today):
    match = _COMMENT_AGE.fullmatch(str(age or ''))
    if not match:
        return None
    years_ago = int(match[1])
    year = today.year - years_ago
    if not 1 <= years_ago <= 100 or year < 1900:
        return None
    start = date(year, 1, 1)
    end = date(year, 12, 31)
    return {
        'date': str(year), 'date_start': start.isoformat(), 'date_end': end.isoformat(),
        'precision': 'year', 'approximate': True, 'date_basis': 'comment_age',
    }


def _dated_comment_visits(items, today):
    """Use explicit visit dates or an approximate comment publication year."""
    events = []
    for comment in _comment_records(items):
        text = comment['text']
        dates = list(_DATE.finditer(text))
        if len(dates) > 1 or len(text) > 600:
            continue
        dated_sentence = re.split(r'(?<!\bг\.)(?<=[.!?])\s+(?=[А-ЯЁA-Z0-9])', text)[0]
        if _UNCERTAIN.search(dated_sentence):
            continue
        if dates:
            # A leading date scopes the short visit report; don't borrow a
            # number from a later sentence or an unrelated part of the text.
            if not re.fullmatch(r'(?:в\s+|(?:почти\s+)?(?:весь|всю|все|всё)\s+)?',
                                text[:dates[0].start()], re.I):
                continue
            dated = _event_date(dates[0], text, today)
            if not dated or dated['precision'] not in {'year', 'day'}:
                continue
            if dated['precision'] == 'year' and not re.match(
                    r'\s+(?:год(?:у|а)?\b|г\.(?=\s|$))', text[dates[0].end():], re.I):
                continue
        else:
            dated = _comment_age_date(comment['age'], today)
            if not dated:
                continue
        if _COMMENT_CONDITION.search(dated_sentence):
            kind, title = 'condition_observation', 'Состояние на момент посещения'
        elif _COMMENT_VISIT.search(dated_sentence) or _COMMENT_VISIT_MEMORY.search(dated_sentence):
            kind, title = 'visit', 'Воспоминание о посещении'
        elif _COMMENT_PRESENCE.search(dated_sentence):
            kind, title = 'presence', 'Воспоминание о пребывании'
        else:
            continue
        events.append({
            'id': comment['id'], **dated, 'kind': kind, 'title': title,
            'excerpt': text, 'evidence_type': 'comment', 'author': comment['author'],
            'sources': [{'url': comment['source_url'], 'title': comment['source_title']}],
        })
    return events


def history_observations(items: list[dict], *, today: date | None = None) -> list[dict]:
    """Quote closure comments and expose their approximate publication year."""
    today = today or date.today()
    observations = []
    closure = next(pattern for kind, _, pattern in _PATTERNS if kind == 'closure')
    for comment in _comment_records(items):
        # Preserve qualifications such as «вероятно на ремонт» in the quote.
        excerpt = next((sentence.strip() for sentence in re.split(
            r'(?<=[.!?])\s+(?=[А-ЯЁA-Z0-9])|\n+', comment['text'],
        ) if closure.search(sentence) and len(sentence.strip()) <= 600), '')
        if excerpt:
            observation = {
                **{key: value for key, value in comment.items() if key not in {'text', 'age'}},
                'kind': 'closure', 'title': 'Упоминание закрытия', 'excerpt': excerpt,
            }
            if publication_date := _comment_age_date(comment['age'], today):
                observation.update(publication_date)
            observations.append(observation)
    return observations[:20]
