"""Elasticsearch 7 search contract shared by the API and Telegram bot.

Keep query expansion conservative: the user's original words always remain a
candidate, and aliases/layout corrections receive a smaller relevance boost.
"""
import re

SCHEMA_VERSION = 2
PAGE_SIZE = 1000
TEXT_FIELDS = ['name^6', 'full_address^3', 'region^2', 'category^2', 'description']
DOCUMENT_FIELDS = ('id', 'name', 'description', 'full_address', 'region', 'category')
INDEX_BODY = {
    'settings': {'number_of_shards': 1, 'number_of_replicas': 0},
    'mappings': {'dynamic': 'strict', 'properties': {
        'id': {'type': 'integer'},
        **{field: {'type': 'text', 'analyzer': 'russian'} for field in DOCUMENT_FIELDS[1:]},
        'name': {'type': 'text', 'analyzer': 'russian', 'fields': {
            'exact': {'type': 'keyword', 'normalizer': 'lowercase', 'ignore_above': 512},
            'literal': {'type': 'text', 'analyzer': 'standard'},
        }},
        'name_suggest': {'type': 'search_as_you_type', 'analyzer': 'standard'},
    }},
}

# Whole-word, query-time aliases. Editing this dictionary needs no reindex.
ALIASES = {
    'водонапорка': 'водонапорная башня',
    'спб': 'санкт петербург',
    'питер': 'санкт петербург',
    'жд': 'железнодорожный',
}
_ALIAS = re.compile(r'\b(' + '|'.join(ALIASES) + r')\b', re.IGNORECASE)
_KEYBOARD = str.maketrans("qwertyuiop[]asdfghjkl;'zxcvbnm,.", 'йцукенгшщзхъфывапролджэячсмитьбю')
_LATIN_WORD = re.compile(r"[a-z\[\];',.]+", re.IGNORECASE)


def query_variants(query: str) -> list[tuple[str, float]]:
    original = ' '.join(query.casefold().split())
    if not original:
        return []
    variants = {original: 1.0}
    corrected = _LATIN_WORD.sub(
        lambda match: match[0].translate(_KEYBOARD)
        if sum(char.isalpha() for char in match[0]) >= 3 else match[0], original,
    )
    if corrected != original:
        variants[corrected] = 0.75
    for value, boost in list(variants.items()):
        expanded = _ALIAS.sub(lambda match: ALIASES[match[0]], value)
        if expanded != value:
            variants.setdefault(expanded, boost * 0.85)
    return list(variants.items())


def search_query(query: str, search_in: str = 'all', *, autocomplete: bool = False) -> dict:
    fields = {
        'name': ['name^6'], 'address': ['full_address^3', 'region^2'],
        'description': ['description'],
    }.get(search_in, TEXT_FIELDS)
    variants = []
    for value, boost in query_variants(query):
        clauses = [
            {'multi_match': {'query': value, 'fields': fields, 'type': 'phrase', 'boost': 4}},
            {'multi_match': {'query': value, 'fields': fields, 'type': 'cross_fields',
                             'operator': 'and', 'boost': 2}},
            {'multi_match': {'query': value, 'fields': fields, 'type': 'best_fields',
                             'operator': 'and', 'fuzziness': 'AUTO', 'prefix_length': 1,
                             'max_expansions': 25, 'boost': 0.5}},
        ]
        if search_in in ('all', 'name'):
            clauses.extend([
                {'constant_score': {'filter': {'term': {'name.exact': value}}, 'boost': 100}},
                {'match_phrase': {'name.literal': {'query': value, 'boost': 8}}},
            ])
            if autocomplete:
                clauses.append({'multi_match': {
                    'query': value, 'type': 'bool_prefix', 'operator': 'and',
                    'fields': ['name_suggest', 'name_suggest._2gram', 'name_suggest._3gram'],
                    'boost': 2,
                }})
        variants.append({'dis_max': {'queries': clauses, 'boost': boost}})
    return {'dis_max': {'queries': variants}} if variants else {'match_none': {}}


def search_page(query: dict, pit: str, after=None, *, size: int = PAGE_SIZE) -> dict:
    body = {
        'size': size, '_source': False, 'track_total_hits': False,
        'pit': {'id': pit, 'keep_alive': '1m'},
        'sort': [{'_score': 'desc'}, {'id': 'asc'}], 'query': query,
    }
    if after is not None:
        body['search_after'] = after
    return body


def search_document(row) -> dict:
    document = {key: row.get(key) for key in DOCUMENT_FIELDS}
    document['name_suggest'] = row['name']
    return document
