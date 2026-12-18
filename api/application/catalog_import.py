"""Web upload limits around the existing catalog file formats."""
import csv
from io import BytesIO, StringIO
import zipfile
import zlib

from urbex_shared.catalog_files import read_kmz, read_places_stream
from domain.rules import DomainError
from .kml import MAX_KML_BYTES, MAX_KML_PLACEMARKS, parse_kml


def parse_catalog(data: bytes, format: str) -> dict:
    if len(data) > MAX_KML_BYTES:
        raise DomainError('Размер файла не должен превышать 10 МБ', 413)
    if format == 'kmz':
        try:
            document = read_kmz(BytesIO(data), max_kml_bytes=MAX_KML_BYTES)
        except (ValueError, zipfile.BadZipFile, RuntimeError, NotImplementedError, OSError, EOFError, zlib.error) as exc:
            raise DomainError(f'Не удалось прочитать KMZ: {exc}') from exc
        return parse_kml(document, with_categories=True)
    if format != 'csv':
        raise DomainError('Выберите файл CSV или KMZ')
    points = []
    try:
        stream = StringIO(data.decode('utf-8-sig'), newline='')
        for point in read_places_stream(stream):
            if len(points) >= MAX_KML_PLACEMARKS:
                raise DomainError('В одном CSV допускается не более 5000 мест')
            if (len(point['name']) > 200 or len(point['description']) > 20000
                    or len(point['category']) > 100 or len(point['full_address']) > 2000
                    or len(point['type']) > 100
                    or any('\x00' in value for value in point.values() if isinstance(value, str))):
                raise DomainError(f'Недопустимые или слишком длинные поля CSV у места «{point["name"][:80]}»')
            point['region'] = (point['full_address'] or 'Не указан')[:200]
            points.append(point)
    except UnicodeDecodeError as exc:
        raise DomainError('CSV должен быть в кодировке UTF-8') from exc
    except (ValueError, csv.Error) as exc:
        raise DomainError(f'Не удалось прочитать CSV: {exc}') from exc
    if not points:
        raise DomainError('В CSV нет мест для импорта')
    return dict(points=points, total=len(points), invalid=0, unsupported=0)
