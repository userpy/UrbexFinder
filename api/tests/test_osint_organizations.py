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


def test_medik_primary_title_supplies_affiliation_without_claiming_ownership():
    from infrastructure.osint.reports.verification import _refilter_report

    url = 'https://wikimapia.org/1919850/ru/'
    title = 'Заброшенный дом культуры «Медик» Центральной клинической больницы (Москва)'
    place = {'name': 'Заброшенный Дом культуры', 'latitude': 55.74312, 'longitude': 37.39691}
    item = {'url': url, 'title': 'Дом культуры', 'page_identity': {
        'source_key': source_key(url), 'title': title,
        'latitude': 55.743128, 'longitude': 37.3970183,
        'text': 'Трёхэтажное здание. Построено в 1962 году.',
    }}
    report = _verify_report({'items': [item]}, place)
    claim, = report['place_facts']['organizations']
    assert claim == {
        'kind': 'affiliation', 'relationship': 'unspecified',
        'source_title': title, 'source_url': url, 'source_date': None, 'excerpt': title,
    }
    assert report['timeline'][0]['date'] == '1962'
    assert _refilter_report(report, place)['place_facts'] == report['place_facts']
    item['page_identity']['latitude'] = 58
    assert _verify_report({'items': [item]}, place)['place_facts']['organizations'] == []


@pytest.mark.parametrize('title', [
    'Дом культуры «Рассвет» завода «Салют»',
    'ДК Центральной клинической больницы',
    'Пионерский лагерь «Орбита» авиационного завода',
])
def test_primary_venue_titles_with_direct_organization_genitive(title):
    url = 'https://example.org/place'
    facts = place_facts(PLACE, [{'url': url, 'page_identity': {
        'source_key': source_key(url), 'title': title,
    }}])
    claim, = facts['organizations']
    assert claim['kind'] == 'affiliation'
    assert claim['relationship'] == 'unspecified'


@pytest.mark.parametrize('title', [
    'Дом культуры «Медик» рядом с Центральной клинической больницей',
    'Дом культуры «Медик» напротив Центральной клинической больницы',
    'Дом культуры «Медик» у Центральной клинической больницы',
    'Дом культуры «Медик» имени врача Центральной клинической больницы',
    'Дом культуры «Музей завода»',
    'Дом культуры «Медик» и здание Центральной клинической больницы',
    'Дом культуры «Медик» Центральной клинической больницы?',
    'Возможно, дом культуры «Медик» Центральной клинической больницы',
])
def test_nearby_organizations_dedications_and_uncertain_titles_are_not_affiliation(title):
    url = 'https://example.org/place'
    assert place_facts(PLACE, [{'url': url, 'page_identity': {
        'source_key': source_key(url), 'title': title,
    }}])['organizations'] == []


def test_nominal_affiliation_requires_same_source_primary_title():
    title = 'Дом культуры «Медик» Центральной клинической больницы'
    url = 'https://example.org/place'
    for metadata in [
        {'title': title}, {'snippet': title}, {'query': title},
        {'page_identity': {'source_key': 'example.org:/other', 'title': title}},
    ]:
        assert place_facts(PLACE, [{'url': url, **metadata}])['organizations'] == []


def test_explicit_affiliation_in_primary_page_text_is_used_once_for_its_source():
    url = 'https://example.org/place'
    text = 'Лагерь принадлежал заводу «Салют».'
    item = {'url': url, 'page_identity': {
        'source_key': source_key(url), 'text': text,
    }}
    claim, = place_facts(PLACE, [item])['organizations']
    assert (claim['kind'], claim['relationship'], claim['excerpt']) == ('affiliation', 'former', text)
    assert place_facts(PLACE, [dict(item, snippet=text)])['organizations'] == [claim]
    item['page_identity']['source_key'] = 'example.org:/other'
    assert place_facts(PLACE, [item])['organizations'] == []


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
