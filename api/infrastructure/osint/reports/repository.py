"""SQL persistence, response metadata and report freshness checks."""

import datetime as _datetime
import infrastructure.osint.limits as _limits
import json as _json
import sqlalchemy as _sqlalchemy
import time as _time


def _report_for_response(payload: dict, *, cached: bool, updated_at) -> dict:
    report = dict(payload)
    report['cached'] = cached
    if updated_at is not None:
        report['updated_at'] = (
            updated_at.isoformat() if hasattr(updated_at, 'isoformat') else str(updated_at)
        )
    else:
        report.pop('updated_at', None)
    return report


def load_osint_report(engine, place_id: int) -> dict | None:
    with engine.connect() as connection:
        row = connection.execute(
            _sqlalchemy.text(
                'SELECT payload, updated_at FROM web_osint_reports WHERE place_id = :place_id'
            ),
            {'place_id': place_id},
        ).mappings().first()
    if not row:
        return None
    payload = row['payload']
    if isinstance(payload, str):
        payload = _json.loads(payload)
    if not isinstance(payload, dict):
        return None
    return _report_for_response(payload, cached=True, updated_at=row['updated_at'])


def save_osint_report(engine, place_id: int, report: dict) -> dict:
    to_store = {
        key: value
        for key, value in report.items()
        if key not in ('cached', 'updated_at')
    }
    with engine.begin() as connection:
        row = connection.execute(
            _sqlalchemy.text(
                '''
                INSERT INTO web_osint_reports (place_id, payload, created_at, updated_at)
                VALUES (
                    :place_id,
                    CAST(:payload AS jsonb),
                    NOW(),
                    NOW()
                )
                ON CONFLICT (place_id) DO UPDATE
                SET payload = EXCLUDED.payload,
                    updated_at = NOW()
                RETURNING updated_at
                '''
            ),
            {
                'place_id': place_id,
                'payload': _json.dumps(to_store, ensure_ascii=False),
            },
        ).mappings().one()
    return _report_for_response(to_store, cached=False, updated_at=row['updated_at'])


def _report_is_stale(report: dict, *, now: float | None = None) -> bool:
    """Use latest full search time rather than DB updated_at from photo refreshes."""
    now = _time.time() if now is None else now
    stamp = report.get('search_completed_at')
    ttl = 300 if report.get('partial') else _limits._REPORT_TTL_SECONDS
    if isinstance(stamp, (float, int)):
        return now - stamp >= ttl
    updated = report.get('updated_at')
    if not updated:
        return True
    try:
        dt = _datetime.datetime.fromisoformat(str(updated).replace('Z', '+00:00'))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=_datetime.timezone.utc)
        return now - dt.timestamp() >= ttl
    except (TypeError, ValueError, OverflowError):
        return True
