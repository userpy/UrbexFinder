from copy import deepcopy
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from domain.rules import DomainError
from infrastructure.osint.reports.timeline import history_observations, place_timeline
from infrastructure.osint.reports.verification import _refilter_report, _verify_report
from infrastructure.osint.sources.identity import source_key

PLACE = {'id': 42, 'name': 'Лагерь Гайдаровец', 'latitude': 56.15, 'longitude': 37.08}
URL = 'https://example.org/history'
TODAY = date(2026, 12, 16)


def source(text, url=URL, **extra):
    return {'url': url, 'title': PLACE['name'], 'snippet': text, 'page_identity': {
        'source_key': source_key(url), 'title': PLACE['name'],
        'latitude': PLACE['latitude'], 'longitude': PLACE['longitude'],
    }, **extra}


def test_history_orders_events_and_keeps_original_evidence():
    report = _verify_report({'items': [source(
        'В 2005 году лагерь закрыли. Лагерь построен в 1958 году. '
        '12 июня 1960 года лагерь открыли. В 2011 году произошёл пожар.'
    )]}, PLACE)
    events = report['timeline']
    assert [event['date'] for event in events] == ['1958', '12.06.1960', '2005', '2011']
    assert [event['kind'] for event in events] == ['construction', 'opening', 'closure', 'fire']
    assert events[0]['excerpt'] == 'Лагерь построен в 1958 году.'
    assert events[0]['sources'] == [{'url': URL, 'title': PLACE['name']}]
    for _ in range(3):
        report = _refilter_report(report, PLACE)
        assert report['timeline'] == events


@pytest.mark.parametrize(('text', 'label', 'precision', 'start', 'end'), [
    ('15.06.1962 лагерь открыли.', '15.06.1962', 'day', '1962-06-15', '1962-06-15'),
    ('Лагерь закрыли 2001-02-03.', '03.02.2001', 'day', '2001-02-03', '2001-02-03'),
    ('В 1958–1960 годах лагерь строили.', '1958–1960', 'range', '1958-01-01', '1960-12-31'),
    ('В 1990-х лагерь закрыли.', '1990-е', 'decade', '1990-01-01', '1999-12-31'),
    ('Около 1995 года лагерь закрыли.', 'Около 1995', 'year', '1995-01-01', '1995-12-31'),
    ('В начале 1990-х лагерь закрыли.', 'В начале 1990-х', 'decade', '1990-01-01', '1999-12-31'),
])
def test_dates_preserve_precision(text, label, precision, start, end):
    event, = place_timeline([source(text)], today=TODAY)
    assert (event['date'], event['precision'], event['date_start'], event['date_end']) == (label, precision, start, end)
    assert event['approximate'] == label.startswith(('Около', 'В начале'))


@pytest.mark.parametrize('text', [
    'Лагерь закрыли.', 'Материал опубликован в 2010 году.',
    'В 2001 году лагерь не закрыли.', 'В 2001 году лагерь закрыли?',
    'Возможно, в 2001 году лагерь закрыли.', 'В 2001 году планировали закрыть лагерь.',
    'После 2001 года лагерь закрыли.', 'До 2001 года лагерь закрыли.',
    '31.02.2001 лагерь закрыли.', 'В 2001–1990 годах лагерь закрыли.',
    'В 2099 году лагерь закрыли.',
    'Лагерь построен в 1960 и закрыт в 2001 году.',  # Ambiguous date/event pairing.
])
def test_missing_ambiguous_invalid_planned_and_negated_dates_are_not_events(text):
    assert place_timeline([source(text, published_at='2010-03-15')], today=TODAY) == []


def test_distinct_dated_clauses_stay_attached_to_their_own_events():
    events = place_timeline([source('В 1960 году лагерь открыли, а в 2001 году закрыли.')])
    assert [(event['date'], event['kind']) for event in events] == [('1960', 'opening'), ('2001', 'closure')]


def test_primary_page_text_is_used_only_for_its_own_source():
    item = source('')
    item['page_identity']['text'] = 'В 1987 году лагерь открыли.'
    assert len(place_timeline([item])) == 1
    item['page_identity']['source_key'] = 'example.org:other'
    assert place_timeline([item]) == []
    item['query'] = 'В 1987 году лагерь открыли.'
    assert place_timeline([item]) == []


def test_wikimapia_medik_description_supplies_construction_year():
    from infrastructure.osint.sources.identity import extract_page_identity

    url = 'https://wikimapia.org/1919850/ru/'
    html = '''<h1>Заброшенный дом культуры «Медик» Центральной клинической больницы</h1>
    <meta property="og:url" content="http://wikimapia.org/1919850/ru/medik">
    <meta property="place:location:latitude" content="55.743128">
    <meta property="place:location:longitude" content="37.3970183">
    <div id="place-description" class="placeinfo-row">
      Трёхэтажное здание.<br>Построено в <b>1962</b> году.
      <script>В 1999 году здание сгорело.</script>
      <div class="comments">В 2005 году здание закрыли.</div>
    </div>
    <div id="nearby">В 1970 году открыли соседнюю больницу.</div>
    <div id="comments">В 2011 году произошёл пожар.</div>'''
    identity = extract_page_identity(html, url)
    assert identity['text'] == 'Трёхэтажное здание. Построено в 1962 году.'
    place = {'name': 'Заброшенный Дом культуры', 'latitude': 55.74312, 'longitude': 37.39691}
    report = _verify_report({'items': [{'url': url, 'page_identity': identity}]}, place)
    event, = report['timeline']
    assert (event['date'], event['kind'], event['excerpt']) == (
        '1962', 'construction', 'Построено в 1962 году.',
    )
    assert event['sources'] == [{'url': url, 'title': identity['title']}]
    assert _refilter_report(report, place)['timeline'] == report['timeline']
    foreign_html = html.replace('http://wikimapia.org/1919850/', 'http://wikimapia.org/999/')
    assert extract_page_identity(foreign_html, url)['text'] == ''
    assert extract_page_identity(html, 'https://example.org/place')['text'] == ''


def test_wikimapia_1967_construction_description_supplies_timeline_year():
    from infrastructure.osint.sources.identity import extract_page_identity

    url = 'https://wikimapia.org/123456/ru/'
    html = '''<h1>Гостиница «Трудовые резервы»</h1>
    <meta property="og:url" content="https://wikimapia.org/123456/ru/">
    <meta property="place:location:latitude" content="55.84630">
    <meta property="place:location:longitude" content="37.45790">
    <div id="place-description">
      Пятиэтажное кирпичное здание.
      Построено в <b>1967</b> году.
      Снесено в феврале 2021 года.
    </div>'''
    identity = extract_page_identity(html, url)
    place = {'name': 'Гостиница «Трудовые резервы»',
             'latitude': 55.84630, 'longitude': 37.45790}
    report = _verify_report({'items': [{'url': url, 'page_identity': identity}]}, place)

    events = {(event['kind'], event['date']) for event in report['timeline']}
    assert events == {('construction', '1967'), ('demolition', '2021')}
    construction = next(event for event in report['timeline'] if event['kind'] == 'construction')
    assert construction['excerpt'] == 'Построено в 1967 году.'


def test_card_description_supplies_missing_source_timeline_date():
    place = dict(PLACE, description='Пятиэтажное кирпичное здание. Построено в 1967 году.')
    item = source('Описание источника без дат.')
    events = place_timeline([item], place=place, today=TODAY)
    construction, = events
    assert (construction['date'], construction['kind'], construction['excerpt']) == (
        '1967', 'construction', 'Построено в 1967 году.',
    )


def test_duplicate_evidence_combines_sources_and_conflicting_dates_remain_visible():
    first = source('В 1987 году лагерь открыли.')
    rows = [first, deepcopy(first), source(first['snippet'], 'https://example.org/second'),
            source('В 1988 году лагерь открыли.', 'https://example.org/third')]
    before = deepcopy(rows)
    events = place_timeline(rows)
    assert len(events) == 2
    assert len(events[0]['sources']) == 2
    assert len(events[1]['sources']) == 1
    assert rows == before


def test_rejected_source_and_old_timeline_cannot_supply_history():
    correct = source('В 1960 году лагерь открыли.')
    wrong = source('В 2001 году лагерь закрыли.', 'https://example.org/other')
    wrong['page_identity']['latitude'] = 58
    report = _verify_report({'items': [correct, wrong], 'timeline': [{'date': 'Fake'}]}, PLACE)
    assert [event['date'] for event in report['timeline']] == ['1960']
    assert place_timeline([dict(correct, verified=False)]) == []
    assert place_timeline([dict(correct, verification_status='probable')]) == []


def test_wikimapia_closure_comment_stays_separate_from_primary_history():
    from infrastructure.osint.sources.identity import extract_page_identity

    url = 'https://wikimapia.org/1919850/ru/'
    html = '''<h1>Дом культуры «Медик»</h1>
    <meta property="og:url" content="https://wikimapia.org/1919850/ru/">
    <meta property="place:location:latitude" content="55.743128">
    <meta property="place:location:longitude" content="37.3970183">
    <div id="place-description">Построено в 1962 году.</div>
    <div id="comments"><ul>
      <li class="comment" id="comment-1">
        <a id="comment-creator-1">Hey! (гость)</a>
        <div id="comment-content-1">Сейчас закрыт, вероятно на ремонт.
          Служил избирательным участком.</div>
        <span id="comment-date-1">14 лет назад | <a>reply</a></span>
      </li>
      <li class="comment deleted" id="comment-2"><div id="comment-content-2">Закрыт в 2000 году.</div></li>
      <li class="comment" id="comment-3"><div id="comment-content-3">Красивое здание.</div></li>
    </ul></div>
    <li class="comment" id="comment-9"><div id="comment-content-9">Закрыт в 2001 году.</div></li>'''
    identity = extract_page_identity(html, url)
    assert identity['text'] == 'Построено в 1962 году.'
    assert [comment['id'] for comment in identity['wikimapia_comments']] == ['1', '3']
    assert identity['wikimapia_comments'][0]['age'] == '14 лет назад'
    assert identity['wikimapia_comments_version'] == 1
    place = {'name': 'Дом культуры «Медик»', 'latitude': 55.74312, 'longitude': 37.39691}
    report = _verify_report({'items': [{'url': url, 'page_identity': identity}]}, place)
    assert [event['date'] for event in report['timeline']] == ['1962']
    observation, = report['history_observations']
    assert observation == {
        'id': 'wikimapia.org:1919850:comment:1', 'kind': 'closure', 'evidence_type': 'comment',
        'title': 'Упоминание закрытия', 'excerpt': 'Сейчас закрыт, вероятно на ремонт.',
        'author': 'Hey! (гость)', 'source_title': 'Дом культуры «Медик»',
        'source_url': url + '#comment-1',
        'date': str(date.today().year - 14),
        'date_start': f'{date.today().year - 14}-01-01',
        'date_end': f'{date.today().year - 14}-12-31',
        'precision': 'year', 'approximate': True, 'date_basis': 'comment_age',
    }
    assert _refilter_report(report, place)['history_observations'] == [observation]
    assert '14' not in str(observation)
    foreign_html = html.replace('content="https://wikimapia.org/1919850/ru/"',
                                'content="https://wikimapia.org/999/ru/"')
    assert 'wikimapia_comments' not in extract_page_identity(foreign_html, url)
    identity['latitude'] = 58
    assert _verify_report({'items': [{'url': url, 'page_identity': identity}]}, place)['history_observations'] == []


def test_comment_date_never_becomes_closure_date_and_wrong_sources_are_ignored():
    item = source('', 'https://wikimapia.org/1919850/ru/')
    item['page_identity']['wikimapia_comments'] = [{
        'id': '1', 'author': 'Посетитель', 'text': 'Ворота закрыты, следы свежие.',
        'age': '5 years ago',
    }]
    assert place_timeline([item]) == []
    observation, = history_observations([item, deepcopy(item)], today=TODAY)
    assert observation['excerpt'] == 'Ворота закрыты, следы свежие.'
    assert (observation['date'], observation['date_basis'], observation['approximate']) == (
        '2021', 'comment_age', True,
    )
    assert observation['date_start'] == '2021-01-01'
    assert 'age' not in observation
    assert history_observations([dict(item, verified=False)]) == []
    assert history_observations([dict(item, verification_status='probable')]) == []
    item['page_identity']['source_key'] = 'wikimapia.org:999'
    assert history_observations([item]) == []


def test_ogonek_dated_comment_visits_keep_precision_authors_and_original_quotes():
    item = source('', 'https://wikimapia.org/6945798/ru/')
    visit = 'В 1997 году отдыхал там, выгнали домой в середине срока за нарушение дисциплины.'
    condition = ('20.05.2020 Остовы зданий. Крыш нет,в зданиях растет лес. '
                 'Корпус около главных ворот отреставрирован,кто-то обитает. Смотреть нечего.')
    item['page_identity']['wikimapia_comments'] = [
        {'id': '5', 'author': 'MAKAROVVV', 'text': condition, 'published_at': '2019-01-01'},
        {'id': '4', 'author': 'Михаил (гость)', 'text': visit, 'age': '8 years ago'},
        {'id': '2', 'author': 'Kaoru_Tomiko', 'text': 'семь лет назад я там отдыхала в лагере'},
    ]
    report = _verify_report({'items': [item]}, PLACE)
    events = report['timeline']
    assert [(e['date'], e['precision'], e['kind']) for e in events] == [
        ('1997', 'year', 'visit'), ('20.05.2020', 'day', 'condition_observation'),
    ]
    assert [e['date_start'] for e in events] == ['1997-01-01', '2020-05-20']
    assert [e['excerpt'] for e in events] == [visit, condition]
    assert [e['author'] for e in events] == ['Михаил (гость)', 'MAKAROVVV']
    assert all(e['evidence_type'] == 'comment' for e in events)
    assert [e['sources'][0]['url'] for e in events] == [item['url'] + '#comment-4', item['url'] + '#comment-5']
    assert place_timeline([item, deepcopy(item)]) == events
    assert _refilter_report(report, PLACE)['timeline'] == events
    for invalid in [dict(item, verified=False), dict(item, verification_status='probable')]:
        assert place_timeline([invalid]) == []
    item['page_identity']['source_key'] = 'wikimapia.org:999'
    assert place_timeline([item]) == []


def test_wikimapia_repair_comment_is_captured_as_dated_condition_observation():
    url = 'https://wikimapia.org/19921484/ru/'
    comment = (
        '20.05.2020 Здание школы в состоянии вялотекущего ремонта. '
        'Посмотреть только снаружи на саму архитектуру,внутри пустота и следы ремонта. '
        '2 жилых дома частично обитаемы. Остальные здания заброшены и не используются.'
    )
    item = {
        'url': url, 'title': 'Учебно-оздоровительный центр «Истра» - Полевшина',
        'page_identity': {
            'source_key': source_key(url),
            'title': 'Учебно-оздоровительный центр «Истра» (Полевшина)',
            'wikimapia_comments': [{
                'id': '2', 'author': 'MAKAROVVV', 'text': comment,
            }],
        },
    }

    event, = place_timeline([item], today=TODAY)

    assert (event['date'], event['precision'], event['kind'], event['title']) == (
        '20.05.2020', 'day', 'condition_observation', 'Состояние на момент посещения',
    )
    assert event['excerpt'] == comment
    assert event['author'] == 'MAKAROVVV'
    assert event['sources'] == [{'url': url + '#comment-2',
                                 'title': 'Учебно-оздоровительный центр «Истра» (Полевшина)'}]


def test_dated_comment_with_year_suffix_and_time_spent_at_object_is_history():
    item = source('', 'https://wikimapia.org/6945798/ru/')
    text = (
        'Почти весь 1985-й год провёл в нём за коммутатором. '
        'После возвращения с БД днём спать не давал.'
    )
    item['page_identity']['wikimapia_comments'] = [{
        'id': '4242', 'author': 'Nestor17', 'text': text, 'age': '7 years ago',
    }]

    event, = place_timeline([item], today=TODAY)

    assert (event['date'], event['precision'], event['kind'], event['title']) == (
        '1985', 'year', 'presence', 'Воспоминание о пребывании',
    )
    assert event['excerpt'] == text
    assert event['author'] == 'Nestor17'
    assert event['sources'][0]['url'] == item['url'] + '#comment-4242'


@pytest.mark.parametrize('age', ['5 years ago', '5 лет назад'])
def test_undated_visit_comment_age_supplies_only_approximate_publication_year(age):
    item = source('', 'https://wikimapia.org/6945798/ru/')
    item['page_identity']['wikimapia_comments'] = [{
        'id': '9', 'author': 'Ivan Andreevich (guest)',
        'text': 'Было здорово оказаться там туманным апрельским утром.',
        'age': age,
    }]

    event, = place_timeline([item], today=TODAY)

    assert (event['date'], event['date_start'], event['date_end']) == (
        '2021', '2021-01-01', '2021-12-31',
    )
    assert event['precision'] == 'year'
    assert event['approximate'] is True
    assert event['date_basis'] == 'comment_age'
    assert event['title'] == 'Воспоминание о посещении'
    assert event['excerpt'] == item['page_identity']['wikimapia_comments'][0]['text']


def test_undated_visit_comment_age_ignores_reply_link_text():
    item = source('', 'https://wikimapia.org/6945798/ru/')
    item['page_identity']['wikimapia_comments'] = [{
        'id': '9', 'text': 'Было здорово оказаться там.',
        'age': '5 years ago | reply',
    }]
    event, = place_timeline([item], today=TODAY)
    assert (event['date'], event['date_basis']) == ('2021', 'comment_age')


@pytest.mark.parametrize('text', [
    'Семь лет назад отдыхал в лагере.', '18 years ago. Остовы зданий.',
    'Возможно, в 1997 году отдыхал там.', 'В 1997 году не отдыхал там.',
    'В 2099 году отдыхал там.', '31.02.2020 Остовы зданий.',
    'В 1997 и 1998 году отдыхал там.', 'После 1997 года отдыхал там.',
    'В 1990-х отдыхал там.', 'В 1997 году родился. Отдыхал здесь недавно.',
    '1997 просмотров. Остовы зданий.',
])
def test_comment_visits_do_not_invent_dates_from_age_invalid_or_unrelated_numbers(text):
    item = source('', 'https://wikimapia.org/6945798/ru/')
    item['page_identity']['wikimapia_comments'] = [{'id': '1', 'text': text}]
    assert place_timeline([item], today=TODAY) == []


def test_saved_history_endpoint_returns_comments_without_starting_search(monkeypatch):
    from bootstrap import main
    from bootstrap.config import Settings
    from presentation.http import context
    from test_source_gallery_cache import Storage

    item = source('', 'https://wikimapia.org/1919850/ru/')
    item['page_identity']['wikimapia_comments'] = [{
        'id': '1', 'author': 'Hey!', 'text': 'Сейчас закрыт, вероятно на ремонт.',
    }]
    monkeypatch.setattr(main, 'load_osint_report', lambda *args: {'items': [item]})
    monkeypatch.setattr(main, 'get_or_build_osint_report', lambda *a, **k: pytest.fail('History started search'))
    app = main.create_app(Settings(environment='test', elasticsearch_url=''), Storage())
    places = SimpleNamespace(place=AsyncMock(return_value=PLACE))
    app.dependency_overrides[context] = lambda: (SimpleNamespace(places=places), None, None)
    with TestClient(app) as client:
        response = client.get('/api/places/42/timeline')
        assert response.status_code == 200
        data = response.json()
        assert data['items'] == []
        assert data['observations'] == history_observations([item])


@pytest.mark.parametrize('stored', [None, {'items': [source('В 1960 году лагерь открыли.')]}])
def test_saved_timeline_endpoint_reuses_report_without_starting_search(monkeypatch, stored):
    from bootstrap import main
    from bootstrap.config import Settings
    from presentation.http import context
    from test_source_gallery_cache import Storage

    monkeypatch.setattr(main, 'load_osint_report', lambda engine, place_id: deepcopy(stored))
    monkeypatch.setattr(main, 'get_or_build_osint_report', lambda *a, **k: pytest.fail('Read-only timeline started search'))
    app = main.create_app(Settings(environment='test', elasticsearch_url=''), Storage())
    places = SimpleNamespace(place=AsyncMock(return_value=PLACE))
    app.dependency_overrides[context] = lambda: (SimpleNamespace(places=places), None, None)
    with TestClient(app) as client:
        response = client.get('/api/places/42/timeline')
        assert response.status_code == 200
        assert response.json()['has_report'] == (stored is not None)
        assert response.json()['total'] == (1 if stored else 0)
        places.place.assert_awaited_with(42, None)
        places.place.side_effect = DomainError('Место не найдено', 404)
        assert client.get('/api/places/42/timeline').status_code == 404


def test_timeline_http_reloads_persisted_history_for_only_its_place(client):
    from infrastructure.osint.reports.repository import save_osint_report, load_osint_report
    from test_elasticsearch import insert

    first = insert(client.app, PLACE['name'])
    second = insert(client.app, 'Лагерь Орлёнок')
    place = client.get(f'/api/places/{first}').json()
    item = source('В 1960 году лагерь открыли.')
    item['page_identity'].update(latitude=place['latitude'], longitude=place['longitude'])
    report = _verify_report({'place_id': first, 'items': [item]}, place)
    save_osint_report(client.app.state.engine, first, report)
    stored = load_osint_report(client.app.state.engine, first)
    assert stored['timeline'] == report['timeline']
    for _ in range(2):
        result = client.get(f'/api/places/{first}/timeline').json()
        assert result['items'] == report['timeline']
        assert result['has_report'] is True
    assert client.get(f'/api/places/{second}/timeline').json() == {
        'items': [], 'total': 0, 'has_report': False, 'partial': False, 'observations': [],
    }
    # Legacy reports gain events when read, without a migration or search.
    report.pop('timeline')
    save_osint_report(client.app.state.engine, first, report)
    assert client.get(f'/api/places/{first}/timeline').json()['items'] == stored['timeline']
