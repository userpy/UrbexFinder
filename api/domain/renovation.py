"""Conservative address matching and explicit resettlement statuses."""
import math
import re
import unicodedata
from enum import StrEnum


class RenovationStatus(StrEnum):
    unknown = 'unknown'
    planned = 'planned'
    in_progress = 'in_progress'
    completed = 'completed'


def normalize_address(address: str) -> str:
    value = unicodedata.normalize('NFKC', address).casefold().replace('ё', 'е')
    value = re.sub(r'^\s*(?:город\s+|г\.?\s*)?москва\s*[,;]?\s*', '', value)
    for short, full in [('ул', 'улица'), ('д', 'дом'), ('к', 'корпус'), ('корп', 'корпус'),
                        ('стр', 'строение'), ('пер', 'переулок'), ('пр-т', 'проспект'),
                        ('просп', 'проспект'), ('ш', 'шоссе'), ('б-р', 'бульвар')]:
        value = re.sub(rf'(?<!\w){short}\.?(?=\s|\d|$)', full + ' ', value)
    value = re.sub(r'[,;.]+', ' ', value)
    value = re.sub(r'\b(дом|корпус|строение)\s*(?=\d)', r'\1 ', value)
    value = re.sub(r'\s+', ' ', value).strip()
    # Street type may precede or follow the street name; preserve house suffixes.
    match = re.fullmatch(r'(улица|переулок|проспект|шоссе|бульвар) (.+?)( дом .+)', value)
    if match:
        value = f'{match[2]} {match[1]}{match[3]}'
    return value


def parse_bbox(value: str | None):
    if value is None:
        return None
    try:
        west, south, east, north = (float(part) for part in value.split(','))
    except (ValueError, TypeError):
        raise ValueError('bbox: west,south,east,north') from None
    if not all(math.isfinite(x) for x in (west, south, east, north)) or not (
        -180 <= west <= 180 and -180 <= east <= 180 and -90 <= south < north <= 90
    ) or west == east:
        raise ValueError('Некорректные границы bbox')
    return west, south, east, north
