"""Refresh search after catalog changes, including moderation."""

from application.ports import CatalogIndexer


async def sync_catalog_index(indexer: CatalogIndexer) -> None:
    """Perform one refresh; scheduling and resource ownership belong to the caller."""
    await indexer.reindex()
