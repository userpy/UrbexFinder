"""Bounded decoding and containment for Wikimapia's object outlines."""
from math import isfinite


def polygon_points(value):
    """Validate persisted [longitude, latitude] vertices as well as fresh data."""
    if not isinstance(value, (list, tuple)) or not 3 <= len(value) <= 2048:
        return []
    points = []
    for pair in value:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            return []
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in pair):
            return []
        lon, lat = pair
        if not (isfinite(lon) and isfinite(lat) and -180 <= lon <= 180 and -90 <= lat <= 90):
            return []
        points.append((lon, lat))
    # Degenerate lines must not count as territories, even on their boundary.
    area = sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(points, points[1:] + points[:1]))
    return points if abs(area) > 1e-12 else []


def decode_polygon(encoded: bytes, bounds):
    """The tile uses signed delta varints, lon first, at 1e-6 degree precision."""
    if not encoded or len(encoded) > 32768:
        return []
    offset = 0
    current = [0, 0]
    points = []
    try:
        while offset < len(encoded):
            for axis in (0, 1):
                value = shift = 0
                while True:
                    byte = encoded[offset] - 63
                    offset += 1
                    if not 0 <= byte <= 63 or shift > 30:
                        return []
                    value |= (byte & 31) << shift
                    shift += 5
                    if byte < 32:
                        break
                current[axis] += ~(value >> 1) if value & 1 else value >> 1
            points.append([v / 1e6 for v in current])
            if len(points) > 2048:
                return []
    except IndexError:
        return []
    left, right, bottom, top = bounds
    # The outline and bounding box use different precision on the live map.
    if any(not (left - 1e-5 <= lon <= right + 1e-5 and bottom - 1e-5 <= lat <= top + 1e-5)
           for lon, lat in points):
        return []
    return points if polygon_points(points) else []


def contains_point(point, polygon):
    """Ray casting against the actual outline, not merely its bounding box."""
    points = polygon_points(polygon)
    if not points or not point:
        return False
    y, x = point
    inside = False
    for (ax, ay), (bx, by) in zip(points, points[1:] + points[:1]):
        if (min(ax, bx) <= x <= max(ax, bx) and min(ay, by) <= y <= max(ay, by)
                and abs((x - ax) * (by - ay) - (y - ay) * (bx - ax)) <= 1e-14):
            return True
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
            inside = not inside
    return inside
