"""Catalog file readers shared by the website and startup imports."""
import csv
from decimal import Decimal, InvalidOperation
from pathlib import Path
import zipfile


def read_places(path):
    with Path(path).open(encoding='utf-8-sig', newline='') as stream:
        yield from read_places_stream(stream)


def read_places_stream(stream):
    csv.field_size_limit(10 * 1024 * 1024)
    header = stream.readline()
    stream.seek(0)
    reader = csv.DictReader(stream, delimiter=';' if header.count(';') > header.count(',') else ',')
    fields = set(reader.fieldnames or [])
    if 'name' not in fields or not ({'latitude','longitude'} <= fields or {'lat','lon'} <= fields):
        raise ValueError('CSV requires name, latitude, longitude (or lat, lon) columns')
    for row in reader:
        line = reader.line_num
        try:
            name = (row.get('name') or '').strip()
            lat = Decimal((row.get('latitude') or row.get('lat') or '').strip().replace(',','.'))
            lon = Decimal((row.get('longitude') or row.get('lon') or '').strip().replace(',','.'))
            if not name or not lat.is_finite() or not lon.is_finite() or not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError('name or coordinates')
            yield dict(name=name, description=row.get('description') or '', type=row.get('type') or 'Point',
                       latitude=lat.quantize(Decimal('.000001')), longitude=lon.quantize(Decimal('.000001')),
                       category=(row.get('category') or 'Другое').strip() or 'Другое',
                       full_address=(row.get('full_address') or row.get('address') or '').strip())
        except (InvalidOperation, ValueError) as error:
            raise ValueError(f'Invalid CSV record at line {line}: {error}') from error


def read_kmz(source, max_kml_bytes=None):
    """Read the primary KML in memory, without extracting archive paths."""
    with zipfile.ZipFile(source) as archive:
        entries = [info for info in archive.infolist()
                   if not info.is_dir() and info.filename.lower().endswith('.kml')]
        if not entries:
            raise ValueError('В KMZ не найден файл KML')
        entry = next((info for info in entries if info.filename.lower() == 'doc.kml'), entries[0])
        if max_kml_bytes is not None and entry.file_size > max_kml_bytes:
            raise ValueError('Размер KML внутри KMZ не должен превышать 10 МБ')
        with archive.open(entry) as stream:
            data = stream.read() if max_kml_bytes is None else stream.read(max_kml_bytes + 1)
        if max_kml_bytes is not None and len(data) > max_kml_bytes:
            raise ValueError('Размер KML внутри KMZ не должен превышать 10 МБ')
        return data
