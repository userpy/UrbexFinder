from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from elasticsearch import ConnectionError

from infrastructure.db.EasticSearch import ElasticPlacesIndexer


def indexer_with_results(*responses):
    indexer = ElasticPlacesIndexer.__new__(ElasticPlacesIndexer)
    indexer.index = 'urbex_test_places'
    indexer.es = SimpleNamespace(
        open_point_in_time=AsyncMock(return_value={'id': 'initial'}),
        search=AsyncMock(side_effect=responses),
        close_point_in_time=AsyncMock(),
    )
    return indexer


async def test_search_reads_beyond_1000_with_stable_cursor_and_closes_latest_pit():
    hits = [{'_id': str(n), 'sort': [2, n, n]} for n in range(1, 1001)]
    indexer = indexer_with_results(
        {'pit_id': 'second', 'hits': {'hits': hits}},
        {'pit_id': 'third', 'hits': {'hits': [{'_id': '1001', 'sort': [1, 1001, 1001]}]}},
    )
    assert await indexer.search_place_ids('завод Тула') == list(range(1, 1002))
    second = indexer.es.search.await_args_list[1].kwargs['body']
    assert second['search_after'] == hits[-1]['sort']
    assert second['pit']['id'] == 'second'
    indexer.es.close_point_in_time.assert_awaited_once_with(body={'id': 'third'})


@pytest.mark.parametrize('failure', [
    {'timed_out': True, 'hits': {'hits': []}},
    {'_shards': {'failed': 1}, 'hits': {'hits': []}},
])
async def test_incomplete_results_are_not_returned_and_pit_is_closed(failure):
    indexer = indexer_with_results(failure)
    with pytest.raises(RuntimeError, match='Поиск временно недоступен'):
        await indexer.search_place_ids('башня')
    indexer.es.close_point_in_time.assert_awaited_once()


async def test_pit_cleanup_does_not_mask_search_failure():
    indexer = indexer_with_results(ValueError('search failed'))
    indexer.es.close_point_in_time.side_effect = ConnectionError('N/A', 'close failed')
    with pytest.raises(ValueError, match='search failed'):
        await indexer.search_place_ids('башня')


async def test_blank_query_does_not_open_pit():
    indexer = indexer_with_results()
    assert await indexer.search_place_ids('  ') == []
    indexer.es.open_point_in_time.assert_not_awaited()
