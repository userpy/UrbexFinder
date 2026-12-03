"""Source relevance filters: names, geography, structure types and junk pages."""

import infrastructure.osint.providers.urls as _providers_urls
import infrastructure.osint.search.catalogs as _search_catalogs
import infrastructure.osint.search.queries as _search_queries
import infrastructure.osint.sources.identity as _sources_identity
import infrastructure.osint.sources.links as _sources_links
import re as _re
import urllib.parse as _urllib_parse


_TOKEN_STOP = frozenset({
    'это', 'или', 'для', 'при', 'под', 'над', 'без', 'как', 'что',
    'the', 'and', 'for', 'with', 'from', 'near',
})
_GENERIC_PLACE_TOKENS = frozenset({
    'заброшенный', 'заброшенная', 'заброшенное', 'заброшенные', 'заброшенн',
    'заброшка', 'заброшки', 'коттедж', 'коттеджа', 'коттеджи',
    'дом', 'дома', 'здание', 'объект', 'место', 'фото',
    'корпус', 'корпуса', 'корпусов', 'корпусах', 'корпусе', 'корпусом',
    'недостроенный', 'недостроенная', 'недострой',
    'лагерь', 'усадьба', 'территория', 'улица', 'город', 'район',
    'область', 'россия', 'федеральный', 'округ', 'центральный',
    'ангар', 'ангара', 'ангары', 'склад', 'цех', 'завод', 'фабрика',
    'база', 'базы', 'отдых', 'отдыха', 'оздоров', 'санаторий', 'пансионат',
    'турбаза', 'гостиница', 'отель', 'курорт',
    # Building types — «Церковь в Буняково» must not match every church hit.
    'церковь', 'церкви', 'храм', 'храма', 'часовня', 'собор', 'собора',
    'монастырь', 'монастыря', 'замок', 'замка', 'дворец', 'дворца',
    'войсковая', 'войсковой', 'войсковое', 'войсковые',
    'воинская', 'воинской', 'воинское', 'воинские',
    'часть', 'части', 'гарнизон', 'гарнизона', 'полигон', 'полигона',
    # Icon dedications — «Казанской … Матери» is not the city of Kazan,
    # and must not identify a specific church without a settlement cue.
    'казанской', 'казанская', 'казанский', 'казанское', 'казански',
    # Do NOT put смоленская/владимирская here — they are real oblast labels
    # and stripping them makes Urban3P «(Владимирская область)» look foreign.
    'покровской', 'покровская', 'никольской', 'никольская',
    'успенской', 'успенская', 'троицкой', 'троицкая',
    'преображения', 'преображенская', 'преображенской', 'преображенский',
    'спаса', 'господня', 'господнего', 'вознесения', 'рождества',
    'иконы', 'божией', 'божьей', 'матери', 'пресвятой', 'богородицы',
    'православный', 'православная', 'православное',
    'культура', 'архитектура',
    # Poetic geocache titles («Спите спокойно, верные сыны Отечества») must
    # not match every WWII page that only shares the word «Отечества».
    'спите', 'спокойно', 'верные', 'верный', 'сыны', 'сынов',
    'отечества', 'отечество',
    'защитников', 'защитники', 'героев', 'герои', 'героям',
    'памяти', 'память', 'павшим', 'павшие', 'вечная', 'вечной',
})
_LOCATION_SYNONYMS = {
    'московская': ('московская', 'подмосковье', 'подмосковья', 'подмосковный', 'москва'),
    'москва': ('москва', 'московская', 'подмосковье', 'подмосковья'),
    # «под Тулой» / «Туле» must match a place tagged «Тульская область».
    'тульская': ('тульская', 'тула', 'тулой', 'туле', 'тульской'),
    'тула': ('тула', 'тульская', 'тулой', 'туле', 'тульской'),
}
_COARSE_LOCATION_TOKENS = frozenset({
    'московская', 'подмосковье', 'подмосковья', 'подмосковный', 'москва',
    'ленинградская', 'петербург', 'питер',
    'тульская', 'тула', 'калужская', 'рязанская', 'тверская', 'владимирская',
    'ярославская', 'смоленская', 'орловская', 'брянская', 'липецкая',
})
_STRUCTURE_TYPE_TOKENS = frozenset({
    'ангар', 'ангара', 'ангары', 'склад', 'цех', 'завод', 'фабрика',
    'коттедж', 'коттеджа', 'дом', 'дома', 'здание',
    'корпус', 'корпуса', 'корпусов', 'корпусах', 'корпусе', 'корпусом',
    'база', 'базы', 'отдых', 'отдыха',
    'войсковая', 'войсковой', 'воинская', 'воинской',
    'часть', 'части', 'гарнизон', 'полигон',
})
_MILITARY_PLACE_RE = _re.compile(
    r'(?:\bв\s*/\s*ч\b|\bвч\b|войсков\w*\s+част|воинск\w*\s+част)',
    _re.IGNORECASE,
)
_UNIT_NUMBER_RE = _re.compile(r'\b(\d{4,6})\b')
_FOREIGN_GEO = (
    # Moscow / MO — truncated titles like «Огонёк (Московск…» lack «область».
    'московск', 'москва', 'подмосков',
    'сочи', 'краснодар', 'адыге', 'соузг', 'алтай', 'байкал',
    # «казань» — not bare «казан» (that false-hits icon dedication «Казанской»).
    'брянск', 'воронеж', 'казань', 'казани', 'казанью', 'вахитовск', 'самар', 'ростов',
    'екатеринбург', 'свердловск', 'свердл', 'сверд',
    'новосибирск', 'калининград', 'владивосток',
    'тюмен', 'ярославл', 'тула', 'рязан', 'твер', 'смоленск', 'псков', 'курск',
    'белгород', 'нижегород', 'новгород', 'novgorod', 'великий новгород',
    'ильине улице', 'на ильине', 'ruwiki.ru',
    'владимир', 'владимирск', 'иванов', 'костром',
    'калуж', 'орлов', 'липецк', 'тамбов', 'пенз', 'ульянов', 'саратов',
    'волгоград', 'астрахан', 'оренбург', 'перм', 'челябинск', 'курган',
    'омск', 'томск', 'кемеров', 'красноярск', 'иркутск', 'бурят',
    'якут', 'хабаровск', 'примор', 'сахалин', 'камчат', 'мурманск', 'архангельск',
    'вологод', 'карел', 'коми', 'ставропол', 'дагестан', 'чечен', 'крым',
    'севастопол', 'башкир', 'татарстан', 'удмурт', 'чуваш', 'марий',
    'мордов', 'удмурти', 'чуваши', 'марий эл',
    'шачино', 'зубова',
    # Cities often omitted when only the republic stem is listed.
    'ижевск', 'уфа', 'чебоксар', 'йошкар', 'сыктывкар', 'набережн',
    'тольятти', 'барнаул', 'магнитогорск', 'нижнекамск',
    # NW / Spb — many camps share names like «Волна» with MO sites.
    'ленинградск', 'ленинград', 'ленобласт', 'петербург', 'петроград',
    'питер', 'спб', 'кронштадт', 'выборг',
    # Far-north / other settlements often in «в/ч …» video titles.
    'африканд', 'хибин', 'кировск', 'апатит', 'североморск', 'полирн',
    'заполярн', 'кольск', 'мончегорск', 'кандалакш', 'печенг',
    # Ukraine / near abroad — same toponyms as MO villages («Воскресенки»).
    'киев', 'київ', 'києв', 'kyiv', 'kiev',
    'украин', 'україн', 'ukraine',
    'харьков', 'харків', 'одесс', 'львов', 'львів', 'днепр', 'дніпр',
    'запорож', 'запоріж', 'донець', 'донецк', 'луган', 'крымск',
    'минск', 'беларус', 'белорусс', 'казахстан', 'алматы', 'ташкент',
)
_COMMON_PLACE_NAMES = frozenset({
    'восток', 'запад', 'север', 'юг', 'атлант', 'заря', 'орленок', 'орлёнок',
    'смена', 'дружба', 'радуга', 'восход', 'сокол', 'олимп', 'спартак',
    'динамо', 'энергия', 'родина', 'победа', 'юность', 'изумрудный', 'изумруд',
    'березки', 'берёзки', 'березка', 'берёзка', 'сосенки', 'дубки', 'елочки',
    'ёлочки', 'рощин', 'лесной', 'лесная', 'речной', 'озерн',
    'волна', 'маяк', 'горизонт', 'рассвет', 'чайка', 'орёл', 'орел',
    'дзержинец', 'дзержинский', 'дзержинская',
    'огонек', 'огонёк',
    'сосновый', 'сосновая', 'сосновое',
    'воскресенки', 'воскресенка', 'воскресенск',
    'пушкино', 'пушкинский', 'пушкинская', 'пушкинское',
    'пионерский', 'пионер', 'детский', 'оздоровительный',
    'база', 'базы', 'отдых', 'отдыха', 'турбаза',
})
_NAME_FILLER_TOKENS = frozenset({
    'пионерский', 'пионер', 'детский', 'оздоровительный',
    'база', 'базы', 'отдых', 'отдыха', 'турбаза',
    'лагерь', 'лагеря',
})
_TOKEN_RE = _re.compile(r'[0-9a-zа-яё]{3,}', _re.IGNORECASE)
_REGION_LABEL_RE = _re.compile(
    r'([а-яё]{4,})\s+(?:област\w*|кра[йя]\w*|республик\w*|округа?\b)',
    _re.IGNORECASE,
)
_REGION_LABEL_NOISE = frozenset({
    'российская', 'российский', 'федеральная', 'федеральный', 'автономная',
    'автономный', 'центральный', 'южный', 'северный', 'западный', 'восточный',
    # «городской округ Пушкинский» is a district form, not an oblast name.
    'городской', 'городская', 'муниципальный', 'муниципальная',
    'административный', 'административная',
})
_MILITARY_OFFTOPIC_TERMS = (
    'музей', 'museum', 'экспозиц', 'мемориальн', 'выставк',
    'бжрк', 'боевой железнодорож',
)
_CAMP_STRUCTURE_MARKERS = (
    'лагер', 'пионерлагер', 'детлагер', 'оздоровлагер',
)
_FACTORY_STRUCTURE_MARKERS = (
    'завод', 'фабрика', 'комбинат', 'мануфактур',
)


def _is_urbex_site_url(url: str) -> bool:
    host = _host_of(url)
    if not host:
        return False
    return any(host == domain or host.endswith('.' + domain) for domain in _search_catalogs._URBEX_SITE_DOMAINS)


def _is_military_place_name(name: str) -> bool:
    return bool(_MILITARY_PLACE_RE.search(name or ''))


def _unit_numbers(text: str) -> set[str]:
    return set(_UNIT_NUMBER_RE.findall(text or ''))


def _significant_tokens(text: str) -> set[str]:
    tokens = set()
    for match in _TOKEN_RE.finditer(text or ''):
        token = match.group(0).casefold()
        if token in _TOKEN_STOP or token.isdigit():
            continue
        tokens.add(token)
    return tokens


def _distinctive_tokens(text: str) -> set[str]:
    return {
        token for token in _significant_tokens(text)
        if token not in _GENERIC_PLACE_TOKENS and len(token) >= 4
    }


def _location_tokens(place: dict) -> set[str]:
    region = (place.get('region') or '').strip()
    address = (place.get('full_address') or '').strip()
    blob = f'{region} {address}'
    tokens = _distinctive_tokens(blob)
    # Keep short region labels («Москва») even if they look generic.
    # Do not re-import church dedications / building types from the address
    # line («Церковь Преображения Господня, …, Тверская область»).
    for token in _significant_tokens(region):
        if token in {'россия', 'область', 'район', 'округ', 'край', 'город'}:
            continue
        if (
            token in _GENERIC_PLACE_TOKENS
            or token in _STRUCTURE_TYPE_TOKENS
            or token in _NAME_FILLER_TOKENS
        ):
            continue
        if len(token) >= 4 or token in {'москва', 'сочи'}:
            tokens.add(token)
    for token in _significant_tokens(address):
        if (
            token in _GENERIC_PLACE_TOKENS
            or token in _STRUCTURE_TYPE_TOKENS
            or token in _NAME_FILLER_TOKENS
        ):
            continue
        if token in {'россия', 'область', 'район', 'округ', 'край', 'город', 'улица'}:
            continue
        if len(token) >= 4 or token in {'москва', 'сочи'}:
            tokens.add(token)
    expanded = set(tokens)
    for token in tokens:
        for alias in _LOCATION_SYNONYMS.get(token, ()):
            expanded.add(alias)
    return expanded


def _item_text_blob(item: dict, keys: tuple[str, ...]) -> str:
    return ' '.join(str(item.get(key) or '') for key in keys).casefold()


def _region_stem(token: str) -> str:
    text = (token or '').casefold()
    for suffix in (
        'ская', 'ской', 'ские', 'ский', 'ского', 'скому', 'ским', 'ском',
        'ная', 'ной', 'ный', 'ного', 'ному', 'ным', 'ном',
    ):
        if text.endswith(suffix) and len(text) - len(suffix) >= 4:
            return text[:-len(suffix)]
    return text


def _location_covers(word: str, location_tokens: set[str]) -> bool:
    """True when word (e.g. ленинградская) belongs to the place's region."""
    stem = _region_stem(word)
    if not stem:
        return False
    for token in location_tokens:
        token_stem = _region_stem(token)
        if (
            stem == token_stem
            or stem in token
            or token in stem
            or stem in token_stem
            or token_stem in stem
        ):
            return True
        for alias in _LOCATION_SYNONYMS.get(token, ()):
            alias_stem = _region_stem(alias)
            if stem == alias_stem or stem in alias or alias in stem:
                return True
    return False


def _location_owns_geo_hint(hint: str, location_tokens: set[str]) -> bool:
    """True when the hint names our region/city — not a longer lookalike.

    «казан» must not be covered by icon dedication «казанской»;
    «московск» may be covered by «московская».
    """
    hint = (hint or '').casefold()
    if not hint:
        return False
    for token in location_tokens:
        if hint == token or token == hint:
            return True
        # Dedication / generic place words in the address are not geo ownership.
        if token in _GENERIC_PLACE_TOKENS:
            continue
        if hint in token or token in hint:
            shorter, longer = (hint, token) if len(hint) <= len(token) else (token, hint)
            # Allow short inflection/suffix growth (московск→московская), not
            # city stem inside an unrelated longer adjective (казан→казанской).
            if longer.startswith(shorter) and len(longer) - len(shorter) <= 4:
                return True
            if shorter in longer and len(longer) - len(shorter) <= 2:
                return True
        for alias in _LOCATION_SYNONYMS.get(token, ()):
            if hint == alias or alias.startswith(hint) or hint.startswith(alias):
                if abs(len(alias) - len(hint)) <= 4:
                    return True
    return False


def _has_foreign_geo(blob: str, location_tokens: set[str]) -> bool:
    for hint in _FOREIGN_GEO:
        # City stems must start a word: Новокузьминская is not Минск.
        if not _re.search(r'(?<!\w)' + _re.escape(hint), blob):
            continue
        # Hint is part of our own location (e.g. place in Sochi).
        if _location_owns_geo_hint(hint, location_tokens):
            continue
        return True
    # Titles often spell the wrong oblast explicitly even when the stem
    # is missing from _FOREIGN_GEO («Ленинградская область», «Томская…»).
    for match in _REGION_LABEL_RE.finditer(blob):
        region_word = match.group(1).casefold()
        if region_word in _REGION_LABEL_NOISE:
            continue
        if _location_covers(region_word, location_tokens):
            continue
        return True
    return False


def _host_of(url: str) -> str:
    try:
        return (_urllib_parse.urlparse(url).hostname or '').casefold()
    except ValueError:
        return ''


def _blob_has_any(blob: str, tokens: set[str]) -> bool:
    if not tokens:
        return False
    ranked = sorted(tokens, key=len, reverse=True)[:8]
    for token in ranked:
        if token in blob:
            return True
        # Light morphology: Мытищи ↔ Мытищ / Истринский ↔ Истра.
        if len(token) >= 5 and token[:-1] in blob:
            return True
        if len(token) >= 6 and token[: max(4, len(token) - 2)] in blob:
            return True
    return False


def _unique_name_tokens(name: str) -> set[str]:
    """Tokens that can identify a place without a region (АЗЛК / Жохово)."""
    tokens = {
        token for token in _distinctive_tokens(name)
        if token not in _COMMON_PLACE_NAMES
        and token not in _STRUCTURE_TYPE_TOKENS
        and token not in _NAME_FILLER_TOKENS
    }
    acronyms = {
        match.group(0).casefold() for match in _TOKEN_RE.finditer(name)
        if match.group(0).isupper() and 3 <= len(match.group(0)) <= 6
        and match.group(0).casefold() not in (
            _GENERIC_PLACE_TOKENS | _STRUCTURE_TYPE_TOKENS | _NAME_FILLER_TOKENS | _TOKEN_STOP
        )
    }
    if acronyms:
        return acronyms
    if len(tokens) <= 1:
        return tokens
    # Prefer the longest token(s): toponym «жохово» over leftover noise.
    ranked = sorted(tokens, key=len, reverse=True)
    longest = len(ranked[0])
    strong = {token for token in ranked if len(token) >= max(5, longest - 1)}
    return strong or {ranked[0]}


def _oblast_tokens_from_place(place: dict) -> set[str]:
    """Tokens that only mean the oblast/krai label itself."""
    blob = f"{place.get('region') or ''} {place.get('full_address') or ''}".casefold()
    found: set[str] = set()
    for match in _REGION_LABEL_RE.finditer(blob):
        word = match.group(1).casefold()
        found.add(word)
        found.add(_region_stem(word))
    return found


def _fine_location_tokens(place: dict) -> set[str]:
    """Settlement/district cues — not just «Московская / Тульская область»."""
    oblast = _oblast_tokens_from_place(place)
    return {
        token for token in _location_tokens(place)
        if token not in _COARSE_LOCATION_TOKENS
        and token not in oblast
        and _region_stem(token) not in oblast
    }


_RELIGIOUS_NAME_MARKERS = frozenset({
    'церковь', 'церкви', 'храм', 'храма', 'часовня', 'собор', 'собора',
    'монастырь', 'монастыря',
    'казанской', 'казанская', 'преображения', 'преображенская',
    'покровской', 'покровская', 'никольской', 'никольская',
    'успенской', 'успенская', 'успения', 'троицкой', 'троицкая',
    'смоленской', 'смоленская', 'владимирской', 'владимирская',
    'спаса', 'господня', 'иконы', 'божией', 'божьей', 'богородицы',
    'вознесения', 'рождества', 'покрова', 'николая', 'димитрия',
})
_SETTLEMENT_IN_TITLE_RE = _re.compile(
    r'(?:^|[^\w])в\s+([а-яё]{4,})(?:\s|,|\)|/|$)',
    _re.IGNORECASE,
)
_SETTLEMENT_PREPOSITION_NOISE = frozenset({
    'области', 'районе', 'округе', 'городе', 'селе', 'деревне', 'поселке',
    'посёлке', 'центре', 'россии', 'честь', 'имя', 'годы', 'году',
    'руинах', 'аварийном', 'состоянии',
})


def _is_religious_dedication_name(name: str) -> bool:
    """True for «Церковь Спаса Преображения» / «Казанской иконы…»."""
    return bool(_significant_tokens(name) & _RELIGIOUS_NAME_MARKERS)


def _has_other_settlement(blob: str, fine_location: set[str]) -> bool:
    """True when the hit names another village («в Соснице») not on our card."""
    if not fine_location:
        return False
    for match in _SETTLEMENT_IN_TITLE_RE.finditer(blob):
        word = match.group(1).casefold()
        if word in _SETTLEMENT_PREPOSITION_NOISE or word in _GENERIC_PLACE_TOKENS:
            continue
        if _blob_has_any(word, fine_location):
            continue
        # Morphology: «Соснице» vs settlement token «сосница» if we had it —
        # here we only accept overlap with OUR fine tokens.
        if any(
            word.startswith(token[: max(4, len(token) - 2)])
            or token.startswith(word[: max(4, len(word) - 2)])
            for token in fine_location
            if len(token) >= 4 and len(word) >= 4
        ):
            continue
        return True
    return False


def _is_structure_only_name(name: str) -> bool:
    """True for «Заброшенный ангар» / «коттедж», false for «лагерь Атлант»."""
    tokens = _significant_tokens(name) - _TOKEN_STOP
    tokens = {
        token for token in tokens
        if not token.startswith('заброшен') and token not in {
            'недостроенный', 'недостроенная', 'недострой', 'бывший', 'бывшая',
        }
    }
    if not tokens:
        return True
    named = tokens - _STRUCTURE_TYPE_TOKENS - _GENERIC_PLACE_TOKENS
    # «Войсковая часть» without a unique toponym is structure-only,
    # even when a unit number is present (numbers handled separately).
    if _is_military_place_name(name) and not named:
        return True
    return not named


def _has_any_marker(text: str, markers: tuple[str, ...]) -> bool:
    blob = (text or '').casefold()
    return any(marker in blob for marker in markers)


def _structure_type_clash(place_name: str, blob: str) -> bool:
    """True when the hit is clearly another site type (camp ↔ factory)."""
    place_camp = _has_any_marker(place_name, _CAMP_STRUCTURE_MARKERS)
    place_factory = _has_any_marker(place_name, _FACTORY_STRUCTURE_MARKERS)
    item_camp = _has_any_marker(blob, _CAMP_STRUCTURE_MARKERS)
    item_factory = _has_any_marker(blob, _FACTORY_STRUCTURE_MARKERS)
    # Place is a camp (name may still mention an owner factory).
    if place_camp and item_factory and not item_camp:
        return True
    # Place is a factory / plant, not a camp.
    if place_factory and not place_camp and item_camp and not item_factory:
        return True
    return False


def _matches_military_place(
    item: dict,
    place: dict,
    *,
    location_tokens: set[str],
    fine_location: set[str],
) -> bool:
    """Military units: unit number + region, else a fine settlement cue."""
    name = str(place.get('name') or '')
    # Ignore image CDN paths — random digits there collide with unit numbers.
    text_blob = _item_text_blob(item, ('title', 'snippet', 'source_url', 'url'))
    if any(term in text_blob for term in _MILITARY_OFFTOPIC_TERMS):
        return False
    if location_tokens and _has_foreign_geo(text_blob, location_tokens):
        return False
    unit_nums = _unit_numbers(name)
    if unit_nums:
        if not any(num in text_blob for num in unit_nums):
            return False
        # «в/ч 12345» without Тула/Москва in the caption is usually another unit.
        if location_tokens and not _blob_has_any(text_blob, location_tokens):
            return False
        return True
    # Bare «войсковая часть» + only oblast → weapons-news flood; need town/district.
    if fine_location:
        return _blob_has_any(text_blob, fine_location)
    return False


def _matches_place(
    item: dict,
    place: dict,
    keys: tuple[str, ...],
) -> bool:
    """Keep hits for this place; with a known region, drop other cities."""
    blob = _item_text_blob(item, keys)
    name = str(place.get('name') or '')
    name_tokens = _distinctive_tokens(name)
    unique_tokens = _unique_name_tokens(name)
    location_tokens = _location_tokens(place)
    fine_location = _fine_location_tokens(place)

    # Manor cards often contain only a toponym in their name. Use the card's
    # description/category to distinguish them from namesake housing estates.
    manor = r'\bусад(?:ьб|еб)[а-яё]*\b'
    context = _item_text_blob(place, ('name', 'description', 'category', 'category_name'))
    if _re.search(manor, context):
        housing = (
            r'\bтаунхаус[а-яё]*\b|\bкоттеджн[а-яё]*\s+пос[её]л[а-яё]*\b'
            r'|\bжил[а-яё]*\s+(?:комплекс|квартал)[а-яё]*\b|\bжк\b'
        )
        title = str(item.get('title') or '').casefold()
        evidence = _item_text_blob(item, ('title', 'snippet'))
        # A housing title is off topic even if its snippet mentions a nearby
        # manor. Conversely, a historical article may mention nearby housing.
        if _re.search(housing, title):
            return False
        if _re.search(housing, evidence) and not _re.search(manor, title):
            return False

    if _re.search(r'\b(?:бомбоубежищ|убежищ|бункер)[а-яё]*\b', name.casefold()):
        if not _matches_shelter_identity(item, place):
            return False

    # A company's headquarters is not its remote testing facility.
    if _re.search(r'\bполигон[а-яё]*\b', name.casefold()):
        evidence = _item_text_blob(item, ('title', 'snippet', 'source_url', 'url'))
        if not _re.search(r'\bполигон[а-яё]*\b', evidence):
            return False

    # The number is part of an institution's identity, not a disposable token.
    # Require the same acronym + full number in human-readable evidence;
    # unrelated dates, URL IDs and image filenames cannot establish a match.
    numbered_codes = _re.findall(
        r'(?<!\w)([A-ZА-ЯЁ]{2,10})\s*(?:[-–—]\s*№?\s*|№\s*|\s+)(\d+)(?!\w)', name,
    )
    evidence = ' '.join(str(item.get(key) or '') for key in ('title', 'snippet'))
    for code, number in numbered_codes:
        pattern = rf'(?<!\w){_re.escape(code)}\s*(?:[-–—]\s*№?\s*|№\s*|\s+){_re.escape(number)}(?!\w)'
        if not _re.search(pattern, evidence, _re.IGNORECASE):
            return False

    # Preserve compound object types: "летний" alone also matches ages
    # such as "21-летний" in biographies, which are not kindergarten hits.
    kindergarten = r'\bдетск[а-яё]*\s+сад[а-яё]*\b'
    if _re.search(kindergarten, name.casefold()) and not _re.search(kindergarten, blob):
        return False

    # Geocache names are often poetic: one shared adjective ("Забытая" /
    # "Забытое") cannot identify the object, even within the same oblast.
    description_links = _sources_links.links_from_description(str(place.get('description') or ''))
    if any(link.get('category') == 'geocache' for link in description_links):
        name_cues = name_tokens - _NAME_FILLER_TOKENS - _STRUCTURE_TYPE_TOKENS
        if len(name_cues) >= 2 and sum(
            _blob_has_any(blob, {token}) for token in name_cues
        ) < 2:
            return False

    if _structure_type_clash(name, blob):
        return False

    if _is_military_place_name(name):
        return _matches_military_place(
            item, place, location_tokens=location_tokens, fine_location=fine_location,
        )

    if location_tokens:
        if _has_foreign_geo(blob, location_tokens):
            return False
        # «Заброшенный ангар» + only oblast → too many unrelated MO hangars.
        # Dedication-only church names («Спаса Преображения») may keep
        # same-oblast catalog hits; foreign regions are already rejected above.
        if _is_structure_only_name(name):
            if fine_location and _has_other_settlement(blob, fine_location):
                return False
            if fine_location and _blob_has_any(blob, fine_location):
                return True
            if _is_religious_dedication_name(name):
                if fine_location and _has_other_settlement(blob, fine_location):
                    return False
                # Oblast-only hits must still look like the same church family,
                # not a random manor («особняк») or another dedication.
                blob_tokens = _significant_tokens(blob)
                if not (blob_tokens & _RELIGIOUS_NAME_MARKERS):
                    return False
                place_dedication = (
                    _significant_tokens(name) & _RELIGIOUS_NAME_MARKERS
                ) - {
                    'церковь', 'церкви', 'храм', 'храма', 'часовня',
                    'собор', 'собора', 'монастырь', 'монастыря',
                }
                if place_dedication and not _blob_has_any(blob, place_dedication):
                    return False
                oblast_tokens = set(_oblast_tokens_from_place(place))
                for token in location_tokens:
                    if token in _COARSE_LOCATION_TOKENS:
                        oblast_tokens.add(token)
                    for alias in _LOCATION_SYNONYMS.get(token, ()):
                        oblast_tokens.add(alias)
                if oblast_tokens and _blob_has_any(blob, oblast_tokens):
                    return True
            return False
        # Prefer rare codes (АЗЛК); otherwise keep toponym cues («Сосновый»),
        # not category fillers like «пионерский лагерь».
        place_cues = unique_tokens or {
            token for token in name_tokens
            if token not in _GENERIC_PLACE_TOKENS
            and token not in _STRUCTURE_TYPE_TOKENS
            and token not in _NAME_FILLER_TOKENS
        }
        if not place_cues:
            return _blob_has_any(blob, location_tokens)
        # Region alone is not enough — that lets ТАСС/news through.
        if not _blob_has_any(blob, place_cues):
            return False
        # Shared toponyms also need a region/district cue when we know one.
        if not unique_tokens or (place_cues & _COMMON_PLACE_NAMES):
            settlement = _search_queries._settlement_label(place)
            settlement_tokens = {
                token for token in _significant_tokens(settlement)
                if len(token) >= 4
            }
            # Prefer the locality from the card («Анашкино») over bare oblast.
            if settlement_tokens and _blob_has_any(blob, settlement_tokens):
                return True
            if settlement_tokens and not _blob_has_any(blob, location_tokens):
                return False
            return _blob_has_any(blob, location_tokens)
        return True

    if unique_tokens or name_tokens:
        return _blob_has_any(blob, unique_tokens or name_tokens)
    return False


def _matches_shelter_identity(item: dict, place: dict) -> bool:
    """A shelter category and a shared city cannot identify an individual site."""
    urls = {str(item.get(key) or '').rstrip('/') for key in ('url', 'source_url')}
    for link in _sources_links.links_from_description(str(place.get('description') or '')):
        if link['url'].rstrip('/') in urls:
            return True
        # Wikimapia URLs may differ in language and title but share the object ID.
        reference = _re.match(r'https?://(?:www\.)?wikimapia\.org/(\d+)(?:/|$)', link['url'])
        if reference and any(_re.match(
            rf'https?://(?:www\.)?wikimapia\.org/{reference[1]}(?:/|$)', url,
        ) for url in urls):
            return True

    evidence = _item_text_blob(item, ('title', 'snippet')).replace('ё', 'е')
    address = str(place.get('full_address') or place.get('region') or '')
    # Require the street name, not the city, district, CDN path or search query.
    street = _re.search(
        r'(?:^|,)\s*(?:улица|ул\.)\s+([^,]+)|(?:^|,)\s*([^,]+?)\s+улица\b',
        address, _re.IGNORECASE,
    )
    if street:
        tokens = _significant_tokens(street[1] or street[2])
        if tokens:
            return all(_blob_has_any(evidence, {token.replace('ё', 'е')}) for token in tokens)

    name = _re.sub(r'\((?:ru|en)\)', '', str(place.get('name') or ''), flags=_re.IGNORECASE)
    generic = {'убежище', 'убежища', 'бомбоубежище', 'бомбоубежища', 'бункер',
               'гражданской', 'обороны', 'го', 'подземное', 'стандартное'}
    name = _re.sub(r'\b(?:' + '|'.join(map(_re.escape, generic)) + r')\b', '', name,
                  flags=_re.IGNORECASE)
    cues = _unique_name_tokens(name)
    return bool(cues) and all(_blob_has_any(evidence, {cue}) for cue in cues)


def _is_generic_shelter_article(item: dict) -> bool:
    """Reject category definitions, including every image sourced from them."""
    generic_titles = {
        'убежище', 'убежище гражданской обороны', 'бомбоубежище',
        'противорадиационное укрытие', 'бункер', 'гражданская оборона',
        'bomb shelter', 'air raid shelter', 'fallout shelter',
    }
    title = str(item.get('title') or '').casefold().strip()
    title = _re.sub(r'\s*[—–|\-]\s*(?:википедия|wikipedia)\s*$', '', title).strip()
    # Search titles often append the publisher's domain, e.g. "... - fire.info".
    # Strip only a domain/publisher matching the URL, not an object address.
    parts = _re.split(r'\s+[—–|\-]\s+', title)
    if len(parts) > 1:
        publisher = parts[-1].strip().removeprefix('www.')
        hosts = {
            _host_of(str(item.get(key) or '')).removeprefix('www.')
            for key in ('source_url', 'url')
        } - {''}
        if publisher in hosts or _re.fullmatch(r'(?:[\w-]+\.)+[a-zа-я]{2,}', publisher):
            title = ' - '.join(parts[:-1]).strip()
    if title in generic_titles:
        return True
    for key in ('source_url', 'url'):
        url = str(item.get(key) or '')
        host = _host_of(url)
        if host == 'wikipedia.org' or host.endswith('.wikipedia.org'):
            page = _urllib_parse.unquote(_urllib_parse.urlparse(url).path).removeprefix('/wiki/').replace('_', ' ').casefold()
            if page in generic_titles:
                return True
    return False


def _is_junk_source(item: dict) -> bool:
    """Drop catalog listing pages that are not about one place."""
    if _is_generic_shelter_article(item):
        return True
    blob = ' '.join(
        str(item.get(key) or '')
        for key in ('title', 'snippet', 'url')
    ).casefold()
    if '/category/' in blob or '/categories/' in blob:
        return True
    if 'заброшенные усадьбы, церкви, замки' in blob:
        return True
    # Broad memorial / landmark indexes («список, карта, фото»).
    if 'список, карта, фото' in blob or 'список карта фото' in blob:
        return True
    if 'полный список рунета' in blob or 'заброшенные объекты в' in blob:
        return True
    return False


def _filter_sources(items: list[dict], place: dict) -> list[dict]:
    kept: list[dict] = []
    description_urls = {link['url'] for link in _sources_links.links_from_description(str(place.get('description') or ''))}
    for item in items:
        if _sources_links.is_direct_image_url(str(item.get('url') or '')):
            continue
        if _providers_urls.is_vk_group_url(str(item.get('url') or '')):
            if _sources_identity.source_key(item.get('url')) in {_sources_identity.source_key(url) for url in description_urls}:
                kept.append(item)
            continue
        if item.get('engine') == 'vk' and item.get('url') in description_urls:
            kept.append(item)
            continue
        # Links taken from the place description are trusted as-is.
        if str(item.get('engine') or '') == 'description':
            kept.append(item)
            continue
        if _is_junk_source(item):
            continue
        if _matches_place(item, place, ('title', 'snippet', 'url')):
            kept.append(item)
    return kept
