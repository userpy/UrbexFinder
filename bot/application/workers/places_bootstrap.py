"""Начальное заполнение и индексация каталога через переданные зависимости."""

from dataclasses import dataclass
from typing import Any, Literal

from loguru import logger

from application.ports import CatalogImporter, CatalogIndexer


@dataclass(frozen=True)
class BootstrapOptions:
    seed_places: bool
    kmz_path: str
    csv_path: str
    seed_places_source: Literal["kmz", "csv", "both"] = "kmz"
    places_csv_path: str = "geo_data/places.csv"


def requested_seed(message: dict[str, Any], options: BootstrapOptions) -> bool:
    should_seed_places = message.get("seed_places", options.seed_places)
    if not isinstance(should_seed_places, bool):
        raise ValueError("seed_places must be a boolean.")
    return should_seed_places


async def handle_places_bootstrap(
    message: dict[str, Any],
    *,
    options: BootstrapOptions,
    importer: CatalogImporter,
    indexer: CatalogIndexer,
) -> None:
    should_seed_places = requested_seed(message, options)

    logger.info("Places bootstrap started, seed_places={}.", should_seed_places)
    source = options.seed_places_source
    if should_seed_places and source in {"kmz", "both"}:
        await importer.seed_kml(options.kmz_path)
    if should_seed_places and source in {"csv", "both"}:
        await importer.seed_csv(options.places_csv_path)
    if source in {"kmz", "both"}:
        await importer.deduplicate()
        await importer.update_addresses(options.csv_path)
    await indexer.reindex()
    logger.info("Places bootstrap completed")
