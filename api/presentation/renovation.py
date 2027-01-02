from typing import Annotated
from fastapi import APIRouter, Depends, Query, Request
from domain.renovation import RenovationStatus, parse_bbox
from domain.rules import DomainError

async def require_enabled(request: Request):
    if not await request.app.state.renovation.enabled():
        raise DomainError('Раздел «Выселенки» отключён администратором', 404)


router = APIRouter(prefix='/api/renovation', tags=['renovation'], dependencies=[Depends(require_enabled)])


def filters(
    status: Annotated[list[RenovationStatus] | None, Query()] = None,
    district: Annotated[str | None, Query(max_length=100)] = None,
    area: Annotated[str | None, Query(max_length=150)] = None,
    q: Annotated[str | None, Query(max_length=250)] = None,
    bbox: Annotated[str | None, Query(max_length=150)] = None,
    include_demolished: bool = False,
):
    try:
        bounds = parse_bbox(bbox)
    except ValueError as exc:
        raise DomainError(str(exc), 422) from exc
    return {'status': status, 'district': district, 'area': area, 'q': q,
            'bbox': bounds, 'include_demolished': include_demolished}


Filters = Annotated[dict, Depends(filters)]
Limit = Annotated[int, Query(ge=1, le=1000)]
Offset = Annotated[int, Query(ge=0, le=1000000)]


@router.get('/buildings')
async def buildings(request: Request, filters: Filters, limit: Limit = 100, offset: Offset = 0):
    return await request.app.state.renovation.buildings(filters, limit, offset)


@router.get('/geojson')
async def geojson(request: Request, filters: Filters, limit: Limit = 1000, offset: Offset = 0):
    result = await request.app.state.renovation.buildings(filters, limit, offset)
    return {'type': 'FeatureCollection', 'total': result['total'], 'limit': limit, 'offset': offset,
            'features': [{'type': 'Feature', 'id': row['id'],
                          'geometry': {'type': 'Point', 'coordinates': [row['longitude'], row['latitude']]},
                          'properties': row} for row in result['items']]}


@router.get('/statistics')
async def statistics(request: Request, filters: Filters):
    return await request.app.state.renovation.statistics(filters)


@router.get('/events')
async def events(request: Request, limit: Limit = 20, offset: Offset = 0):
    return await request.app.state.renovation.events(limit, offset)


@router.get('/buildings/{building_id}')
async def building(request: Request, building_id: int):
    return await request.app.state.renovation.building(building_id)


@router.get('/buildings/{building_id}/history')
async def history(request: Request, building_id: int, limit: Limit = 100, offset: Offset = 0):
    return await request.app.state.renovation.history(building_id, limit, offset)
