"""Read public Wikimapia object metadata around a point, without an API key.

The site's interactive map uses /z1/itiles/{quadkey}.xy. Rows contain an
object ID, bounding box and translated names even when its HTML page is broken.
The encoded object outline can confirm a point inside a large territory;
map tiles themselves are never treated as photos.
"""
from math import asinh, cos, floor, pi, radians, tan
import re
from urllib.parse import urljoin, urlparse

import httpx

from domain.rules import DomainError
from infrastructure.osint.sources.identity import coordinates, distance
from infrastructure.osint.providers.wikimapia_geometry import contains_point, decode_polygon

_PATH = re.compile(r'/z1/itiles/(?:[0-3]{3}/)*[0-3]{1,3}\.xy')


def _tile_paths(latitude, longitude):
    # Coarser tiles omit small buildings (e.g. a pool within a holiday resort).
    # Request building detail; sparse areas can still redirect to parent tiles.
    depth = 14
    paths = set()
    dy = 100 / 111320
    dx = dy / max(cos(radians(latitude)), 0.001)
    for lat in (latitude - dy, latitude + dy):
        for lon in (longitude - dx, longitude + dx):
            lat = min(85.051128, max(-85.051128, lat))
            lon = (lon + 180) % 360 - 180
            x = floor((lon + 180) / 360 * (1 << depth))
            y = floor((1 + asinh(tan(radians(lat))) / pi) / 2 * (1 << depth))
            quad = '0' + ''.join(str(((x >> bit) & 1) + 2 * ((y >> bit) & 1))
                                 for bit in range(depth - 1, -1, -1))
            paths.add('/z1/itiles/' + '/'.join(quad[i:i+3] for i in range(0, len(quad), 3)) + '.xy')
    return sorted(paths)


def _fetch_tile(path):
    target = 'https://wikimapia.org' + path
    with httpx.Client(timeout=httpx.Timeout(8, connect=5),
                      transport=httpx.HTTPTransport(retries=1),
                      follow_redirects=False) as client:
        for _ in range(3):
            with client.stream('GET', target) as response:
                if response.is_redirect:
                    redirect = urlparse(urljoin(target, response.headers.get('location', '')))
                    if (redirect.scheme not in {'https', 'http'} or redirect.hostname != 'wikimapia.org'
                            or redirect.username or redirect.password or redirect.port not in {None, 80, 443}
                            or not _PATH.fullmatch(redirect.path)):
                        raise ValueError('Unexpected map redirect')
                    target = 'https://wikimapia.org' + redirect.path
                    continue
                response.raise_for_status()
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > 1_000_000:
                        raise ValueError('Map response too large')
                # Translation prefixes are raw language-ID bytes, not UTF-8.
                # Decode title text only after separating those prefixes.
                return bytes(body)
    raise ValueError('Too many map redirects')


def _parse_tile(body, point):
    if isinstance(body, str):
        body = body.encode('utf-8')
    lines = body.split(b'\n')
    if not lines or not re.fullmatch(rb'0[0-3]*\|[01]\|\d+', lines[0]):
        raise ValueError('Invalid map response')
    result = []
    # Split on newline only: title translations use the ASCII unit separator.
    for line in lines[1:]:
        fields = line.split(b'|', 7)
        if len(fields) < 7 or not fields[0].isdigit():
            continue
        try:
            left, right, bottom, top = (int(n) / 1e7 for n in fields[2].split(b','))
            if not (-180 <= left <= right <= 180 and -90 <= bottom <= top <= 90):
                continue
            identity = {'latitude': (bottom + top) / 2, 'longitude': (left + right) / 2}
            metres = distance(point, coordinates(identity))
            if metres > 1500:
                continue
            polygon = decode_polygon(fields[7], (left, right, bottom, top)) if len(fields) == 8 else []
            if metres > 100 and not contains_point(point, polygon):
                continue
            titles = {}
            for translation in fields[5].split(b'\x1f'):
                if len(translation) > 1:
                    try:
                        titles[translation[0] - 32] = translation[1:].decode('utf-8')
                    except UnicodeDecodeError:
                        continue
            title = titles.get(1) or titles.get(0) or next(iter(titles.values()), '')
            if not title:
                continue
            object_id = fields[0].decode('ascii')
            if polygon:
                identity['wikimapia_geometry'] = {
                    'source_key': 'wikimapia.org:' + object_id, 'polygon': polygon,
                }
            result.append(dict(identity, source_key='wikimapia.org:' + object_id,
                               url=f'https://wikimapia.org/{object_id}/ru/', title=title,
                               distance=metres))
        except (ValueError, TypeError):
            continue
    return result


def nearby_places(place):
    point = coordinates(place)
    if not point:
        return []
    rows = {}
    failed = False
    for path in _tile_paths(*point):
        try:
            for row in _parse_tile(_fetch_tile(path), point):
                rows[row['source_key']] = row
        except (httpx.HTTPError, ValueError):
            failed = True
    if failed and not rows:
        raise DomainError('Данные карты Wikimapia временно недоступны.', 502)
    return sorted(rows.values(), key=lambda row: row['distance'])[:12]
