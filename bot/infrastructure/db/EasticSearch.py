from elasticsearch import AsyncElasticsearch, ElasticsearchException
from elasticsearch.helpers import async_bulk, async_scan
from loguru import logger

from infrastructure.db.PgDb import AsyncDatabase
from urbex_shared.search import INDEX_BODY, PAGE_SIZE, search_document, search_page, search_query


DEFAULT_INDEX_NAME = "urbex_places_v1"
LEGACY_INDEX_NAME = "places"
BATCH_SIZE = 500



def _create_client(
    es_url,
    es_user,
    es_password,
) -> AsyncElasticsearch:
    if es_password:
        return AsyncElasticsearch(es_url, http_auth=(es_user, es_password))
    return AsyncElasticsearch(es_url)


class ElasticPlacesIndexer:
    def __init__(
        self,
        db: AsyncDatabase = None,
        es_url: str = None,
        es_user: str = None,
        es_password: str = None,
        index_name: str | None = None,
    ):
        self.db = db
        self.index = (index_name or DEFAULT_INDEX_NAME).strip() or DEFAULT_INDEX_NAME
        self.es = _create_client(es_url=es_url, es_user=es_user, es_password=es_password)

    def to_bulk_actions(self, rows):
        """Генерирует документы для bulk"""
        for row in rows:
            yield {
                "_op_type": "index",
                "_index": self.index,
                "_id": row["id"],
                "_source": search_document(row),
            }

    async def reindex(self):
        """Полная индексация всех мест из PostgreSQL в Elasticsearch.
        При необходимости создаёт индекс автоматически.
        """
        exists = await self.es.indices.exists(index=self.index)
        if not exists:
            await self.es.indices.create(index=self.index, body=INDEX_BODY)
            logger.info(f"Created index '{self.index}'")
        else:
            await self.es.indices.put_mapping(index=self.index, body=INDEX_BODY["mappings"])
            logger.info(f"Index '{self.index}' already exists")

        indexed_count = 0
        offset = 0
        pg_ids: set[int] = set()
        while True:
            rows = await self.db.places.get_places(limit=BATCH_SIZE, offset=offset)
            if not rows:
                break

            await async_bulk(self.es, self.to_bulk_actions(rows))
            pg_ids.update(row["id"] for row in rows)
            indexed_count += len(rows)
            offset += BATCH_SIZE
            logger.info(f"Indexed {indexed_count} places")

        deleted_count = await self._delete_stale_documents(pg_ids)
        logger.info(f"Deleted {deleted_count} stale places from index")
        await self._delete_legacy_index()

    async def _delete_legacy_index(self) -> None:
        """Drop the old bot-only index after switching to the shared API index."""
        if self.index == LEGACY_INDEX_NAME:
            return
        try:
            exists = await self.es.indices.exists(index=LEGACY_INDEX_NAME)
            if not exists:
                return
            await self.es.indices.delete(index=LEGACY_INDEX_NAME)
            logger.info("Deleted legacy Elasticsearch index {!r}", LEGACY_INDEX_NAME)
        except Exception as exc:
            # 404 = already gone (race with another worker); anything else is non-fatal.
            status = getattr(exc, "status_code", None) or getattr(exc, "meta", None) and getattr(exc.meta, "status", None)
            if status == 404:
                return
            logger.warning(
                "Could not delete legacy Elasticsearch index {!r}: {}",
                LEGACY_INDEX_NAME,
                exc,
            )

    async def _iter_es_ids(self):
        """Итерирует по id документов из Elasticsearch."""
        async for hit in async_scan(
            self.es,
            index=self.index,
            query={"_source": False, "query": {"match_all": {}}},
        ):
            doc_id = hit.get("_id")
            if doc_id is None:
                continue
            try:
                yield int(doc_id)
            except (TypeError, ValueError):
                continue

    async def _delete_stale_documents(self, pg_ids: set[int]) -> int:
        """Удаляет из индекса документы, которых больше нет в PostgreSQL."""
        es_ids: set[int] = set()
        async for doc_id in self._iter_es_ids():
            es_ids.add(doc_id)

        stale_ids = es_ids - pg_ids
        if not stale_ids:
            return 0

        def stale_actions():
            for stale_id in stale_ids:
                yield {
                    "_op_type": "delete",
                    "_index": self.index,
                    "_id": stale_id,
                }

        await async_bulk(self.es, stale_actions())
        return len(stale_ids)

    async def search_place_ids(self, query: str) -> list[int]:
        """Return every ranked match; PostgreSQL applies visibility and location."""
        if not query.strip():
            return []
        clause = search_query(query)
        opened = await self.es.open_point_in_time(index=self.index, keep_alive="1m")
        pit = opened["id"]
        ids, after = [], None
        try:
            while True:
                result = await self.es.search(body=search_page(clause, pit, after))
                pit = result.get("pit_id", pit)
                if result.get("timed_out") or result.get("_shards", {}).get("failed", 0):
                    raise RuntimeError("Поиск временно недоступен. Попробуйте позже.")
                hits = result["hits"]["hits"]
                if not hits:
                    break
                ids.extend(int(hit["_id"]) for hit in hits)
                after = hits[-1]["sort"]
                if len(hits) < PAGE_SIZE:
                    break
            return ids
        finally:
            try:
                await self.es.close_point_in_time(body={"id": pit})
            except ElasticsearchException:
                logger.warning("Could not close search PIT; it will expire automatically")

    async def close(self):
        """Закрывает соединение с Elasticsearch"""
        await self.es.close()
