"""Bounded KML point import; XML never resolves external resources."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import xml.etree.ElementTree as ET

from domain.rules import DomainError

MAX_KML_BYTES = 10 * 1024 * 1024
MAX_KML_PLACEMARKS = 5000


class KmlTreeBuilder(ET.TreeBuilder):
    def __init__(self):
        super().__init__()
        self.depth = 0
        self.elements = 0

    def doctype(self, name, pubid, system):
        raise DomainError('KML не должен содержать DTD или объявления сущностей')

    def start(self, tag, attrs):
        self.depth += 1
        self.elements += 1
        if self.depth > 64 or self.elements > 100000:
            raise DomainError('Слишком сложная структура KML')
        return super().start(tag, attrs)

    def end(self, tag):
        self.depth -= 1
        return super().end(tag)


def parse_kml(data: bytes, *, with_categories=False) -> dict:
    if len(data) > MAX_KML_BYTES:
        raise DomainError('Размер KML не должен превышать 10 МБ', 413)
    try:
        root = ET.fromstring(data, parser=ET.XMLParser(target=KmlTreeBuilder()))
    except (ET.ParseError, ValueError, LookupError) as exc:
        raise DomainError('Не удалось прочитать KML: некорректный XML') from exc
    namespaces = ('', '{http://www.opengis.net/kml/2.2}', '{http://earth.google.com/kml/2.1}')
    namespace = next((ns for ns in namespaces if root.tag == ns + 'kml'), None)
    if namespace is None:
        raise DomainError('Файл должен содержать документ KML')
    placemarks = list(root.iter(namespace + 'Placemark'))
    if len(placemarks) > MAX_KML_PLACEMARKS:
        raise DomainError('В одном KML допускается не более 5000 меток')
    categories = {}
    if with_categories:
        def collect_categories(element, category='Другое'):
            if element.tag == namespace + 'Folder':
                category = (element.findtext(namespace + 'name') or '').strip() or category
            if element.tag == namespace + 'Placemark':
                categories[element] = category
            for child in element:
                collect_categories(child, category)
        collect_categories(root)
    points = []
    unsupported = invalid = 0
    for placemark in placemarks:
        # A polygon/route is not a place. Accept a single Point, including
        # a Point wrapped in MultiGeometry, without taking a route's first vertex.
        geometries = list(placemark.iter(namespace + 'Point'))
        if len(geometries) != 1 or any(
            next(placemark.iter(namespace + kind), None) is not None
            for kind in ('LineString', 'Polygon', 'Model', 'Track', 'MultiTrack')
        ):
            unsupported += 1
            continue
        name = (placemark.findtext(namespace + 'name') or '').strip()
        description = (placemark.findtext(namespace + 'description') or '').strip()
        address = (placemark.findtext(namespace + 'address') or '').strip()
        coordinates = (geometries[0].findtext(namespace + 'coordinates') or '').strip().split()
        try:
            if len(coordinates) != 1:
                raise ValueError()
            parts = coordinates[0].split(',')
            if len(parts) not in (2, 3):
                raise ValueError()
            longitude, latitude = (Decimal(part) for part in parts[:2])
            if not (longitude.is_finite() and latitude.is_finite()
                    and -180 <= longitude <= 180 and -90 <= latitude <= 90):
                raise ValueError()
            if not name or len(name) > 200 or len(description) > 20000 or len(address) > 2000:
                raise ValueError()
            points.append(dict(
                name=name, description=description, full_address=address or None,
                region=address[:200] or 'Не указан', type='Point',
                latitude=latitude.quantize(Decimal('0.000001'), rounding=ROUND_HALF_UP),
                longitude=longitude.quantize(Decimal('0.000001'), rounding=ROUND_HALF_UP),
            ))
            if with_categories:
                category = categories[placemark]
                if len(category) > 100:
                    raise DomainError('Название категории в KMZ не должно превышать 100 символов')
                points[-1]['category'] = category
        except (ValueError, InvalidOperation):
            invalid += 1
    if not points:
        raise DomainError('В KML нет подходящих точек с названием и корректными координатами')
    return dict(points=points, total=len(placemarks), invalid=invalid, unsupported=unsupported)
