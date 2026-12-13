"""Wire background operations to concrete adapters and own their resources."""

from application.workers.catalog_index_sync import sync_catalog_index
from application.workers.photo_event_outbox import publish_pending_photo_events
from application.workers.photo_s3_delete import handle_photo_s3_delete
from application.workers.places_bootstrap import (
    BootstrapOptions, handle_places_bootstrap, requested_seed,
)
from bootstrap.dependencies import catalog_resources, database
from infrastructure.core.settings import AppSettings
from infrastructure.db.catalog_lock import catalog_lock
from infrastructure.messaging.producer import publish_command
from infrastructure.repository.photo_event_outbox import SqlPhotoEventOutbox
from infrastructure.services.catalog_import import FileCatalogImporter
from infrastructure.storage.s3 import S3Storage


async def bootstrap_places(message: dict, *, settings: AppSettings) -> None:
    options = BootstrapOptions(
        seed_places=settings.seed_places,
        seed_places_source=settings.seed_places_source,
        kmz_path=settings.kmz_path,
        csv_path=settings.csv_path,
        places_csv_path=settings.places_csv_path,
    )
    async with catalog_lock(settings):
        # Reject malformed commands before opening the catalog's DB/search clients.
        requested_seed(message, options)
        async with catalog_resources(settings, initialize_admin=True) as (db, indexer):
            await handle_places_bootstrap(
                message, options=options, importer=FileCatalogImporter(db), indexer=indexer,
            )


async def refresh_catalog(*, settings: AppSettings) -> None:
    async with catalog_lock(settings):
        async with catalog_resources(settings) as (_, indexer):
            await sync_catalog_index(indexer)


async def delete_photo(message: dict, *, settings: AppSettings) -> None:
    await handle_photo_s3_delete(message, storage=S3Storage(settings))


async def publish_photo_outbox(*, settings: AppSettings) -> None:
    async with database(settings) as db:
        await publish_pending_photo_events(
            SqlPhotoEventOutbox(db.async_session), publish=publish_command,
        )
