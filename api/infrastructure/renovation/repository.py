from sqlalchemy import select, func, or_
from domain.renovation import RenovationStatus, normalize_address
from domain.rules import DomainError
from infrastructure.features import read_features
from .models import Building, History, SourceRecord, SyncState

PUBLIC_FIELDS = ('id', 'address', 'latitude', 'longitude', 'district', 'area', 'status',
                 'planned_period', 'completed_at', 'demolished', 'source', 'source_url',
                 'original_url', 'evidence', 'coordinates_source_url', 'source_verified_at',
                 'last_checked_at', 'created_at', 'status_is_inferred')


def public_building(row):
    return {key: getattr(row, key) for key in PUBLIC_FIELDS}


def conditions(filters):
    clauses = []
    if not filters.get('include_demolished'):
        clauses.append(Building.demolished.is_(False))
    if filters.get('status'):
        clauses.append(Building.status.in_(filters['status']))
    for key in ('district', 'area'):
        if filters.get(key):
            clauses.append(getattr(Building, key) == filters[key])
    if filters.get('q'):
        clauses.append(Building.normalized_address.contains(normalize_address(filters['q']), autoescape=True))
    if filters.get('bbox'):
        w, s, e, n = filters['bbox']
        def intersects(west, east):
            return Building.location.op('&&')(func.ST_MakeEnvelope(west, s, east, n, 4326))
        clauses.append(intersects(w, e) if w < e else or_(intersects(w, 180), intersects(-180, e)))
    return clauses


class RenovationRepository:
    def __init__(self, sessions):
        self.sessions = sessions

    async def enabled(self):
        async with self.sessions() as session:
            return (await read_features(session))['renovation']

    async def buildings(self, filters, limit, offset):
        clauses = conditions(filters)
        async with self.sessions() as session:
            total = await session.scalar(select(func.count()).select_from(Building).where(*clauses))
            rows = (await session.scalars(select(Building).where(*clauses).order_by(Building.id).limit(limit).offset(offset))).all()
        return {'items': [public_building(row) for row in rows], 'total': total, 'limit': limit, 'offset': offset}

    async def building(self, building_id):
        async with self.sessions() as session:
            row = await session.get(Building, building_id)
            if row is None:
                raise DomainError('Дом не найден', 404)
            result = public_building(row)
            records = (await session.scalars(select(SourceRecord).where(SourceRecord.building_id == building_id).order_by(SourceRecord.id))).all()
            result['sources'] = [{k: getattr(r, k) for k in ('source', 'source_id', 'source_verified_at', 'last_checked_at')} for r in records]
            return result

    async def history(self, building_id, limit, offset):
        async with self.sessions() as session:
            if await session.get(Building, building_id) is None:
                raise DomainError('Дом не найден', 404)
            query = select(History).where(History.building_id == building_id)
            rows = (await session.scalars(query.order_by(History.detected_at.desc(), History.id.desc()).limit(limit).offset(offset))).all()
            total = await session.scalar(select(func.count()).select_from(History).where(History.building_id == building_id))
            return {'items': [{col.name: getattr(r, col.name) for col in History.__table__.columns} for r in rows],
                    'total': total, 'limit': limit, 'offset': offset}

    async def events(self, limit, offset):
        # Initial imports and changes of evidence alone are not status changes.
        # Keep demolished buildings here: their disappearance from the map is an event.
        clauses = (
            History.previous_status.is_not(None),
            or_(History.previous_status != History.status,
                History.previous_demolished != History.demolished),
        )
        async with self.sessions() as session:
            total = await session.scalar(select(func.count()).select_from(History).where(*clauses))
            rows = (await session.execute(
                select(History, Building.address)
                .join(Building, Building.id == History.building_id)
                .where(*clauses)
                .order_by(History.detected_at.desc(), History.id.desc())
                .limit(limit).offset(offset)
            )).all()
        return {'items': [{**{col.name: getattr(event, col.name) for col in History.__table__.columns},
                           'address': address} for event, address in rows],
                'total': total, 'limit': limit, 'offset': offset}

    async def statistics(self, filters):
        async with self.sessions() as session:
            clauses = conditions(filters)
            counts = dict((await session.execute(select(Building.status, func.count()).where(*clauses).group_by(Building.status))).all())
            oldest, newest = (await session.execute(select(func.min(Building.last_checked_at), func.max(Building.last_checked_at)).where(*clauses))).one()
            # Keep facet options stable when the viewport or a status selection changes.
            facets = (await session.execute(select(Building.district, Building.area).where(Building.demolished.is_(False)).distinct().order_by(Building.district, Building.area))).all()
            states = (await session.scalars(select(SyncState).order_by(SyncState.source))).all()
        statuses = {status.value: counts.get(status.value, 0) for status in RenovationStatus}
        return {'total': sum(statuses.values()), 'statuses': statuses,
                'oldest_checked_at': oldest, 'last_checked_at': newest,
                'districts': sorted({d for d, _ in facets}),
                'areas': [{'district': d, 'area': a} for d, a in facets],
                'sources': [{k: getattr(state, k) for k in ('source', 'last_attempt_at', 'last_success_at', 'next_attempt_at', 'error', 'imported', 'skipped')} for state in states]}
