"""Keep the synchronous S3/Telegram SDK outside the request event loop."""
from starlette.concurrency import run_in_threadpool


class AsyncPhotoStorage:
    def __init__(self, storage):
        self.storage = storage

    async def put(self, key: str, data: bytes) -> None:
        await run_in_threadpool(self.storage.put, key, data)

    async def get(self, key: str) -> bytes:
        return await run_in_threadpool(self.storage.get, key)

    async def get_telegram(self, file_id: str) -> bytes:
        return await run_in_threadpool(self.storage.get_telegram, file_id)
