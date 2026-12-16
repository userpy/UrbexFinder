import pytest

from infrastructure.osint.reports.facts import place_facts
from infrastructure.osint.reports.verification import _verify_report
from infrastructure.osint.search.client import _parse_general
from infrastructure.osint.search.queries import _search_passes, generate_osint_queries
from infrastructure.osint.sources.identity import source_key


PLACE = {
    'id': 42,
    'name': 'Пионерский лагерь Гайдаровец',
    'full_address': 'деревня Пешки, Московская область',
    'latitude': 56.15, 'longitude': 37.08,
}


@pytest.mark.parametrize('name', [PLACE['name'], 'Пионерский лагерь Гайдаровец ' * 8])
def test_affiliation_question_preserves_geography_and_runs_in_first_pass(name):
    place = dict(PLACE, name=name)
    queries = generate_osint_queries(place)
    affiliation = [q.query for q in queries if q.strategy == 'organizations']
    assert len(affiliation) == 1
    question = affiliation[0]
    assert question.startswith('Какой организации принадлежал Пионерский лагерь Гайдаровец')
    assert 'Пешки Московская область' in question
    assert question.endswith('нынешний собственник')
    assert len(question) <= 200
    initial, expansion = _search_passes(place)
    assert question in initial
    assert question not in expansion
    assert not any(q.strategy == 'organizations' for q in generate_osint_queries(place, image=True))


def test_affiliation_question_uses_coordinates_without_address_and_requires_name():
    coords = {'latitude': 56.15, 'longitude': 37.08}
    initial, _ = _search_passes(dict(coords, name=PLACE['name']))
    assert any('Какой организации' in q and '56.15000, 37.08000' in q for q in initial)
    assert not any(q.strategy == 'organizations' for q in generate_osint_queries(coords))


@pytest.mark.parametrize(('text', 'kind', 'relationship'), [
    ('До 1990 года лагерь принадлежал заводу «Салют».', 'affiliation', 'former'),
    ('Сейчас лагерь находится на балансе администрации.', 'affiliation', 'current'),
    ('Лагерь в ведении министерства.', 'affiliation', 'unspecified'),
    ('В советское время лагерь был в ведении министерства.', 'affiliation', 'former'),
    ('Сейчас собственник территории — ООО «Лес».', 'ownership', 'current'),
    ('Лагерь является собственностью ООО «Лес».', 'ownership', 'current'),
    ('Владелец территории — ООО «Лес».', 'ownership', 'unspecified'),
    ('Сейчас лагерь эксплуатирует ООО «Отдых».', 'operator', 'current'),
    ('Арендатор территории — ООО «Отдых».', 'tenant', 'unspecified'),
    ('Лагерь передан в аренду ООО «Отдых».', 'tenant', 'unspecified'),
    ('Собственник — завод, арендатор — ООО «Отдых».', 'unspecified', 'unspecified'),
])
def test_affiliation_claims_distinguish_ownership_operation_and_rental(text, kind, relationship):
    facts = place_facts(PLACE, [{
        'url': 'https://example.org/history', 'title': 'История лагеря',
        'snippet': text, 'published_at': '2010-03-15T12:00:00Z',
    }])
    assert facts['organizations'] == [{
        'kind': kind, 'relationship': relationship,
        'source_url': 'https://example.org/history', 'source_title': 'История лагеря',
        'source_date': '2010-03-15', 'excerpt': text,
    }]


@pytest.mark.parametrize(('date', 'expected'), [(None, None), ('2020', '2020'), ('unknown', None)])
def test_claim_dates_do_not_invent_missing_precision(date, expected):
    facts = place_facts(PLACE, [{
        'url': 'https://example.org/history', 'snippet': 'Лагерь принадлежал заводу.',
        'published_at': date,
    }])
    assert facts['organizations'][0]['source_date'] == expected


def test_search_questions_queries_and_unsourced_claims_do_not_become_facts():
    facts = place_facts(PLACE, [
        {'url': 'https://example.org/question', 'title': 'Какой организации принадлежит лагерь'},
        {'url': 'https://example.org/question2', 'snippet': 'Лагерь принадлежал заводу?'},
        {'url': 'https://example.org/no-facts', 'query': 'Лагерь принадлежал заводу'},
        {'url': 'https://example.org/unknown', 'snippet': 'Нынешний собственник неизвестен.'},
        {'url': 'https://example.org/rumor', 'snippet': 'Предположительно лагерь принадлежит заводу.'},
        {'snippet': 'Лагерь принадлежал заводу.'},
    ])
    assert facts['organizations'] == []


def test_search_publication_date_reaches_verified_facts_but_wrong_region_does_not():
    rows = list(_parse_general([{
        'title': PLACE['name'], 'url': f'https://example.org/{region}',
        'content': 'Ранее лагерь принадлежал заводу «Салют».',
        'publishedDate': '2011-06-07T10:00:00Z',
    } for region in ('local', 'other')], 'Какой организации принадлежал лагерь'))
    for row, latitude in zip(rows, (PLACE['latitude'], 58)):
        row['page_identity'] = {
            'source_key': source_key(row['url']),
            'latitude': latitude, 'longitude': PLACE['longitude'],
        }
    report = _verify_report({'items': rows, 'photos': []}, PLACE)
    claims = report['place_facts']['organizations']
    assert len(claims) == 1
    assert claims[0]['source_url'] == 'https://example.org/local'
    assert claims[0]['source_date'] == '2011-06-07'
