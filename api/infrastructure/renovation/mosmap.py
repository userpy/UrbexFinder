"""Import old houses from the map; colour-derived statuses remain estimates."""
import json
import re
from datetime import datetime, timezone
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr

from .records import Observation
from .sources import download

MOSMAP_URL = 'https://marker.mosmap.ru/api/get_objects.php?url=renovation'
COLOR_STATUSES = {
    '33FF00': 'completed',
    '007700': 'completed',
    'E1A408': 'in_progress',
    'A22826': 'planned',
}


class MapPoint(BaseModel):
    model_config = ConfigDict(extra='ignore', str_strip_whitespace=True)
    id: StrictInt = Field(gt=0)
    name: StrictStr = Field(min_length=5, max_length=500)
    icon: StrictStr = Field(min_length=1)
    color: str = Field(pattern=r'^(?:[0-9a-fA-F]{6}|[0-9a-fA-F]{8})$')
    crd: tuple[
        Annotated[float, Field(strict=True, ge=54.9, le=56.5, allow_inf_nan=False)],
        Annotated[float, Field(strict=True, ge=36.7, le=38.3, allow_inf_nan=False)],
    ]


def parse_mosmap(data, *, checked_at=None):
    if (not isinstance(data, dict) or not isinstance(data.get('points'), list)
            or type(data.get('all-points')) is not int
            or data['all-points'] != len(data['points'])
            or not 1 <= len(data['points']) <= 10000):
        raise ValueError('Empty or invalid MosMap snapshot')
    checked_at = checked_at or datetime.now(timezone.utc)
    records, seen, skipped = [], set(), 0
    for raw in data['points']:
        point = MapPoint.model_validate(raw)
        if point.id in seen:
            raise ValueError('Duplicate MosMap ID')
        seen.add(point.id)
        if point.icon != 'shield-home':
            skipped += 1
            continue
        color = point.color[:6].upper()
        status = COLOR_STATUSES.get(color, 'unknown')
        # MosMap uses "Street,12"; make the house marker explicit for matching.
        address = re.sub(r',\s*(?=\d)', ', дом ', point.name, count=1)
        records.append(Observation(
            source='mosmap', source_id=str(point.id), address=address,
            latitude=point.crd[0], longitude=point.crd[1],
            district='Не указан', area='Не указан',
            status=status, status_is_inferred=True, demolished=False,
            source_url=MOSMAP_URL, original_url=MOSMAP_URL,
            coordinates_source_url=MOSMAP_URL,
            evidence=f'Предположение по цвету MosMap #{color}; статус расселения не подтверждён источником.',
            source_verified_at=checked_at,
        ))
    if not records:
        raise ValueError('No old houses in MosMap snapshot')
    return records, skipped


class MosMap:
    name = 'mosmap'

    async def collect(self, client):
        return parse_mosmap(json.loads(await download(client, MOSMAP_URL)))
