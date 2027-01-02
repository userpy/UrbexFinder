from datetime import datetime, timezone
from sqlalchemy import select
from domain.renovation import normalize_address
from .models import Building, SourceRecord, History
from .records import Observation


async def apply_observations(session, records, *, checked_at=None):
    """Caller holds the global importer lock and transaction; no deletion on absence.

    Conflicting identity or unapproved regressions fail the batch, preserving the
    last good snapshot. An explicit, newer correction may reverse a status.
    """
    checked_at = checked_at or datetime.now(timezone.utc)
    imported = 0
    seen = set()
    rank = {'unknown': -1, 'planned': 0, 'in_progress': 1, 'completed': 2}
    for record in records:
        record = Observation.model_validate(record.model_dump())
        if record.latitude is None:
            raise ValueError('Coordinates not resolved')
        identity = (record.source, record.source_id)
        if identity in seen:
            raise ValueError('Duplicate source identity within a batch')
        seen.add(identity)
        normalized = normalize_address(record.address)
        # MosMap omits locality in some addresses: identical street/house text
        # may describe distinct buildings. Its stable ID is the identity key.
        if record.source == 'mosmap':
            normalized += f' [mosmap:{record.source_id}]'
        ref = await session.scalar(select(SourceRecord).where(SourceRecord.source == record.source, SourceRecord.source_id == record.source_id))
        by_address = await session.scalar(select(Building).where(Building.normalized_address == normalized))
        building = await session.get(Building, ref.building_id) if ref else by_address
        if ref and by_address and building.id != by_address.id:
            raise ValueError('Source ID and normalized address identify different buildings')
        # A map colour must never replace confirmed facts, even if fetched later.
        if building and record.status_is_inferred and not building.status_is_inferred:
            continue
        replacing_estimate = building and building.status_is_inferred and not record.status_is_inferred
        map_estimate = building and building.status_is_inferred and record.status_is_inferred and record.source == 'mosmap'
        if building and building.normalized_address != normalized and not record.correction and not map_estimate:
            raise ValueError('Source ID changed address; explicit correction required')
        if building and not record.correction and not replacing_estimate and (building.district != record.district or building.area != record.area):
            raise ValueError('Matching address has a different district or area; explicit correction required')
        if building and not replacing_estimate and record.source_verified_at < building.source_verified_at:
            # Old snapshots must not refresh the displayed verification date.
            continue
        if building and record.correction and record.source_verified_at <= building.source_verified_at:
            raise ValueError('Correction requires a newer source verification timestamp')
        payload = record.model_dump(mode='json')
        if building and not replacing_estimate and record.source_verified_at == building.source_verified_at and (
            building.status != record.status or building.demolished != record.demolished
        ):
            raise ValueError('Conflicting facts with the same verification timestamp')
        if building and not building.status_is_inferred and not record.correction and (
            rank[record.status] < rank[building.status] or (building.demolished and not record.demolished)
        ):
            raise ValueError('Status regression requires explicit correction')
        previous_status = building.status if building else None
        previous_demolished = building.demolished if building else None
        previous_inferred = building.status_is_inferred if building else None
        if building is None:
            building = Building()
            session.add(building)
        values = {key: payload[key] for key in ('address', 'latitude', 'longitude', 'district', 'area',
                  'status', 'status_is_inferred', 'demolished', 'source', 'source_url', 'original_url', 'evidence', 'coordinates_source_url')}
        values.update(normalized_address=normalized, source_verified_at=record.source_verified_at, last_checked_at=checked_at)
        # Missing optional metadata is not evidence that an earlier fact was revoked.
        for key in ('planned_period', 'completed_at'):
            value = getattr(record, key)
            if value is not None or record.correction or previous_status is None:
                values[key] = value
        if record.status != 'completed':
            values['completed_at'] = None
        for key, value in values.items():
            setattr(building, key, value)
        await session.flush()
        if (previous_status != record.status or previous_demolished != record.demolished
                or previous_inferred != record.status_is_inferred):
            session.add(History(building_id=building.id, previous_status=previous_status,
                status=record.status, status_is_inferred=record.status_is_inferred,
                previous_demolished=previous_demolished, demolished=record.demolished,
                source=record.source, source_url=str(record.source_url), original_url=str(record.original_url),
                evidence=record.evidence, source_verified_at=record.source_verified_at, detected_at=checked_at))
        if ref is None:
            ref = SourceRecord(source=record.source, source_id=record.source_id, building_id=building.id)
            session.add(ref)
        ref.source_verified_at = record.source_verified_at
        ref.last_checked_at = checked_at
        ref.payload = payload
        imported += 1
    await session.flush()
    return imported
