"""Funnel events without message text, media contents or coordinates."""
import inspect
import re
from functools import wraps

from sqlalchemy import text

from infrastructure.core.logger_config import setup_logger

logger = setup_logger()


def log_event(event, user_id, result, place_id=None):
    logger.info("[Handler] event={} user_id={} place_id={} result={}",
                event, user_id, place_id, result)


async def _persist_activity(db, update, action, result):
    user = getattr(update, "from_user", None)
    engine = getattr(db, "engine", None)
    if user is None or engine is None:
        return
    try:
        async with engine.begin() as connection:
            await connection.execute(text('''
                INSERT INTO web_user_activity
                    (telegram_id, nickname, name, action, source, result)
                VALUES (:telegram_id, :nickname, :name, :action, 'bot', :result)
            '''), {
                'telegram_id': user.id,
                'nickname': getattr(user, 'username', None),
                'name': getattr(user, 'full_name', None),
                'action': action[:200],
                'result': result,
            })
    except Exception:
        logger.exception("Could not persist bot activity for user_id={}", user.id)


def track_handler(handler):
    signature = inspect.signature(handler)

    @wraps(handler)
    async def wrapped(*args, **kwargs):
        values = signature.bind(*args, **kwargs).arguments
        update = values.get("callback") or values.get("message")
        user_id = update.from_user.id
        place_id = None
        data = getattr(update, "data", None)
        if isinstance(data, str) and not data.startswith("num_"):
            match = re.search(r"_([0-9]{1,10})(?:_|$)", data)
            if match:
                place_id = int(match[1])
        elif handler.__name__ in {"save_review", "save_photo"}:
            place_id = (await values["state"].get_data()).get("social_place_id")
        log_event(handler.__name__, user_id, "started", place_id)
        try:
            result = await handler(*args, **kwargs)
        except Exception:
            log_event(handler.__name__, user_id, "error", place_id)
            await _persist_activity(values.get("db"), update, handler.__name__, "error")
            raise
        # Completion is not proof of persistence; writes emit separate outcome events.
        log_event(handler.__name__, user_id, "completed", place_id)
        await _persist_activity(values.get("db"), update, handler.__name__, "completed")
        return result

    return wrapped
