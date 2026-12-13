"""Import catalog files and maintain addresses using database adapters."""

from pathlib import Path

from loguru import logger

from infrastructure.db.PgDb import AsyncDatabase
from infrastructure.services.kmz_reader import KmzReader
from infrastructure.services.places_deduplicator import PlacesDeduplicationService

APP_DIR = Path(__file__).resolve().parents[2]


class FileCatalogImporter:
    def __init__(self, db: AsyncDatabase):
        self.db = db

    async def seed_kml(self, path: str) -> None:
        await KmzReader(db=self.db, file_path=path).read()

    async def seed_csv(self, path: str) -> None:
        await seed_places_from_csv(self.db, path)

    async def deduplicate(self) -> None:
        await PlacesDeduplicationService(db=self.db).run()

    async def update_addresses(self, path: str) -> None:
        full_address_csv = Path(path)
        if not full_address_csv.is_absolute():
            full_address_csv = APP_DIR / full_address_csv
        updated_count = await self.db.places.update_full_addresses_from_csv(full_address_csv)
        logger.info("[INFO] updated full_address from csv: {}", updated_count)
        await self.db.places.update_all_full_addresses()


async def seed_places_from_csv(db: AsyncDatabase, csv_path: str, dry_run: bool = False):
    path = Path(csv_path)
    if not path.is_absolute():
        path = APP_DIR / path
    result = await db.places.import_places_csv(path, dry_run=dry_run)
    logger.info("CSV import: {}", result)
    return result
