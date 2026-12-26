# middlewares/db_middleware.py
from aiogram import BaseMiddleware
from aiogram.types import TelegramObject

class DBMiddleware(BaseMiddleware):
    def __init__(self, db):
        super().__init__()
        self.db = db

    async def __call__(self, handler, event: TelegramObject, data: dict):
        user = data.get('event_from_user')
        if user is not None and not user.is_bot:
            await self.db.users.sync_telegram_profile(user.id, user.full_name, user.username)
        data['db'] = self.db  # добавляем объект БД в data
        return await handler(event, data)
