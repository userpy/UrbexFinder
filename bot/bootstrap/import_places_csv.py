"""Explicit CSV import; independent of startup seeding and external geocoding."""

import argparse
import asyncio

from bootstrap.dependencies import database
from infrastructure.core.settings import get_app_settings
from infrastructure.services.catalog_import import seed_places_from_csv


async def run():
    parser = argparse.ArgumentParser()
    parser.add_argument('--path')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    settings = get_app_settings()
    async with database(settings) as db:
        await seed_places_from_csv(db, args.path or settings.places_csv_path, args.dry_run)


if __name__ == '__main__':
    asyncio.run(run())
