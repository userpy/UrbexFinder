"""Exercise the bot's real async ES7 transport against an isolated index."""
import os
from uuid import uuid4

import pytest
from elasticsearch.helpers import async_bulk

from infrastructure.db.EasticSearch import ElasticPlacesIndexer
from urbex_shared.search import INDEX_BODY

pytestmark = pytest.mark.integration


async def test_real_es7_search_ranking_expansions_and_more_than_10000_results():
    url = os.environ.get('URBEX_TEST_ELASTICSEARCH_URL')
    if not url:
        pytest.skip('Set URBEX_TEST_ELASTICSEARCH_URL to the isolated test Elasticsearch')
    indexer = ElasticPlacesIndexer(es_url=url, index_name='urbex_test_bot_search_' + uuid4().hex)
    try:
        await indexer.es.indices.create(index=indexer.index, body=INDEX_BODY)
        rows = [
            {'id': 1, 'name': 'Старый завод', 'full_address': 'Тула, улица Мира'},
            {'id': 2, 'name': 'Водонапорная башня', 'region': 'Санкт-Петербург'},
            {'id': 3, 'name': 'Factory'},
        ]
        await async_bulk(indexer.es, indexer.to_bulk_actions(rows), refresh=True)
        for query, expected in (
            ('завод Тула', 1), ('pfdjl Тула', 1), ('водонапорка СПб', 2), ('Factory', 3),
        ):
            assert (await indexer.search_place_ids(query))[0] == expected
        await async_bulk(indexer.es, indexer.to_bulk_actions(
            {'id': n, 'name': 'Тестовая башня'} for n in range(4, 10029)
        ), refresh=True)
        assert await indexer.search_place_ids('тестовая башня') == list(range(4, 10029))
        stats = await indexer.es.indices.stats(index=indexer.index, metric='search')
        assert stats['_all']['total']['search']['open_contexts'] == 0
    finally:
        try:
            await indexer.es.indices.delete(index=indexer.index, ignore=[404])
        finally:
            await indexer.close()
