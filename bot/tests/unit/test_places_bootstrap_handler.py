from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call

import pytest

from application.workers.places_bootstrap import BootstrapOptions, handle_places_bootstrap


@pytest.fixture
def dependencies():
    calls = Mock()
    importer = SimpleNamespace(
        seed_kml=AsyncMock(), seed_csv=AsyncMock(),
        deduplicate=AsyncMock(), update_addresses=AsyncMock(),
    )
    indexer = SimpleNamespace(reindex=AsyncMock())
    for name, operation in vars(importer).items():
        calls.attach_mock(operation, name)
    calls.attach_mock(indexer.reindex, 'reindex')
    return importer, indexer, calls


def options(**overrides):
    return BootstrapOptions(**{
        'seed_places': False,
        'kmz_path': 'geo_data/places.kmz',
        'csv_path': 'geo_data/addresses.csv',
        'places_csv_path': 'geo_data/places.csv',
        **overrides,
    })


async def test_bootstrap_rejects_non_boolean_seed_flag(dependencies):
    importer, indexer, calls = dependencies
    with pytest.raises(ValueError, match='seed_places must be a boolean'):
        await handle_places_bootstrap(
            {'seed_places': 'yes'}, options=options(), importer=importer, indexer=indexer,
        )
    assert calls.mock_calls == []


@pytest.mark.parametrize('source', ['kmz', 'csv', 'both'])
async def test_bootstrap_runs_selected_imports_before_indexing(dependencies, source):
    importer, indexer, calls = dependencies
    await handle_places_bootstrap(
        {'seed_places': True}, options=options(seed_places_source=source),
        importer=importer, indexer=indexer,
    )
    expected = []
    if source in {'kmz', 'both'}:
        expected.append(call.seed_kml('geo_data/places.kmz'))
    if source in {'csv', 'both'}:
        expected.append(call.seed_csv('geo_data/places.csv'))
    if source in {'kmz', 'both'}:
        expected.extend([call.deduplicate(), call.update_addresses('geo_data/addresses.csv')])
    assert calls.mock_calls == [*expected, call.reindex()]


async def test_bootstrap_updates_addresses_when_seeding_is_disabled(dependencies):
    importer, indexer, calls = dependencies
    await handle_places_bootstrap(
        {'seed_places': False}, options=options(seed_places=True), importer=importer, indexer=indexer,
    )
    assert calls.mock_calls == [
        call.deduplicate(), call.update_addresses('geo_data/addresses.csv'), call.reindex(),
    ]


async def test_bootstrap_uses_default_seed_flag(dependencies):
    importer, indexer, _ = dependencies
    await handle_places_bootstrap(
        {}, options=options(seed_places=True, seed_places_source='csv'),
        importer=importer, indexer=indexer,
    )
    importer.seed_csv.assert_awaited_once_with('geo_data/places.csv')
    indexer.reindex.assert_awaited_once()


async def test_bootstrap_does_not_index_after_import_failure(dependencies):
    importer, indexer, _ = dependencies
    importer.seed_csv.side_effect = RuntimeError('invalid CSV')
    with pytest.raises(RuntimeError, match='invalid CSV'):
        await handle_places_bootstrap(
            {'seed_places': True}, options=options(seed_places_source='csv'),
            importer=importer, indexer=indexer,
        )
    indexer.reindex.assert_not_awaited()
