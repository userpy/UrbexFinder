from copy import deepcopy
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from domain.rules import DomainError
from infrastructure.osint.reports.timeline import place_timeline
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
        'items': [], 'total': 0, 'has_report': False, 'partial': False,
    }
    # Legacy reports gain events when read, without a migration or search.
    report.pop('timeline')
    save_osint_report(client.app.state.engine, first, report)
    assert client.get(f'/api/places/{first}/timeline').json()['items'] == stored['timeline']
