"""Funnel events without message text, media contents or coordinates."""
import inspect
import re
from functools import wraps

from infrastructure.core.logger_config import setup_logger

logger = setup_logger()


def log_event(event, user_id, result, place_id=None):
    logger.info("[Handler] event={} user_id={} place_id={} result={}",
                event, user_id, place_id, result)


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
            raise
        # Completion is not proof of persistence; writes emit separate outcome events.
        log_event(handler.__name__, user_id, "completed", place_id)
        return result

    return wrapped
