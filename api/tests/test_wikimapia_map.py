import httpx
import pytest

from domain.rules import DomainError
import infrastructure.osint.providers.wikimapia_map as maps

POINT = (56.145, 37.4074)
PATH = '/z1/itiles/030/231/010/122/312.xy'
NEIGHBOR_PATH = '/z1/itiles/030/231/010/122/330.xy'
TILE = ('0302310101223|0|7\n'
        '123|100|374065000,374075000,561445000,561455000|14|516|'
        '!Узел связи\x1f Communication centre|1|polygon\n'
        '999|100|404065000,404075000,561445000,561455000|14|516|'
        '!Узел связи|1|polygon\n')

# Public Wikimapia object 6945798: the card point is inside its outline,
# but 139 m from the bounding-box centre used in the page metadata.
OGONEK_POINT = (55.92987, 36.963688)
OGONEK_TILE = (
    '0302310100122|0|7\n'
    '6945798|3587|369617307,369695735,559278798,559306687|9|23024,44740,63630,46534|'
    '!Заброшенный пионерлагерь «Огонек»|1|'
    r'{|_oeAg~utiBjPnRvQfJn\n[kNhb@ajAnLgk@yc@ivBvWysCpy@whAgAkLklAfs@s}ApyEf_@'
    '\n'
)

POOL_POINT = (55.981474, 37.116084)
POOL_TILE = (
    '030231010031001|0|7\n'
    '24748355|384|371158691,371163443,559812901,559816946|13|81168,46533,46534,624|'
    '!Крытый плавательный бассейн|1|'
    'y|jxeAofzwiBuRKInDsCAAtAwC?AlDvB??tBtC@InFdSH\n'
)


def test_building_detail_finds_goluboye_pool_missing_from_coarse_tile(monkeypatch):
    calls = []

    def fetch(path):
        calls.append(path)
        if path == '/z1/itiles/030/231/010/031/001.xy':
            return POOL_TILE.encode()
        return b'0302310100310|0|7\n'

    monkeypatch.setattr(maps, '_fetch_tile', fetch)
    rows = maps.nearby_places(dict(zip(('latitude', 'longitude'), POOL_POINT)))
    assert [row['source_key'] for row in rows] == ['wikimapia.org:24748355']
    assert rows[0]['distance'] < 3
    assert len(calls) <= 4


def mock_transport(monkeypatch, respond):
    monkeypatch.setattr(httpx, 'HTTPTransport', lambda **kwargs: httpx.MockTransport(respond))


def test_tile_address_and_nearby_primary_metadata():
    assert maps._tile_paths(*POINT) == [PATH, NEIGHBOR_PATH]
    rows = maps._parse_tile(TILE, POINT)
    assert len(rows) == 1
    assert rows[0]['source_key'] == 'wikimapia.org:123'
    assert rows[0]['url'] == 'https://wikimapia.org/123/ru/'
    assert rows[0]['title'] == 'Узел связи'
    assert rows[0]['latitude'] == pytest.approx(56.145)
    assert rows[0]['longitude'] == pytest.approx(37.407)
    assert rows[0]['distance'] < 30


def test_ogonek_outline_keeps_point_inside_camp_beyond_centre_radius():
    rows = maps._parse_tile(OGONEK_TILE, OGONEK_POINT)
    assert len(rows) == 1
    assert rows[0]['source_key'] == 'wikimapia.org:6945798'
    assert 138 < rows[0]['distance'] < 140
    geometry = rows[0]['wikimapia_geometry']
    assert geometry['source_key'] == rows[0]['source_key']
    assert len(geometry['polygon']) == 13
    assert geometry['polygon'][0] == [36.962782, 55.930356]
    # Inside the bounding rectangle, but outside the actual camp outline.
    assert maps._parse_tile(OGONEK_TILE, (55.9279, 36.9618)) == []


@pytest.mark.parametrize('encoded', ['', '_', '\uffff', '?' * 8000, '~' * 40, '???'])
def test_invalid_outline_never_expands_discovery_radius(encoded):
    header, row, _ = OGONEK_TILE.split('\n')
    fields = row.split('|', 7)
    fields[7] = encoded
    assert maps._parse_tile(header + '\n' + '|'.join(fields), OGONEK_POINT) == []


def test_degenerate_or_out_of_bounds_outline_is_not_containment():
    from infrastructure.osint.providers.wikimapia_geometry import contains_point, decode_polygon

    encoded = OGONEK_TILE.split('\n')[1].split('|', 7)[7].encode()
    assert decode_polygon(encoded, (0, 1, 0, 1)) == []
    assert not contains_point((0, 0), [[0, 0], [1, 1], [2, 2]])
    assert not contains_point((0, 0), [[0, 0], [1, float('nan')], [2, 0]])
    assert contains_point((0, 0), [[0, 0], [1, 0], [1, 1], [0, 1]])


def test_map_language_markers_are_bytes_not_utf8(monkeypatch):
    # Real Moscow tiles contain language IDs >= 96, encoded as ID + 32.
    # A distant object's translations must not break the nearby gallery.
    body = TILE.encode() + (
        b'42|1|0,100,0,100|1||\x84Moscow\x1f\x81Moscow|1|p\n'
    )
    mock_transport(monkeypatch, lambda request: httpx.Response(200, content=body))
    rows = maps.nearby_places(dict(zip(('latitude', 'longitude'), POINT)))
    assert len(rows) == 1
    assert rows[0]['title'] == 'Узел связи'


def test_map_can_read_utf8_title_after_high_byte_language_marker(monkeypatch):
    body = TILE.encode().replace('!Узел связи\x1f Communication centre'.encode(),
                               b'\x84' + 'Центр связи'.encode())
    mock_transport(monkeypatch, lambda request: httpx.Response(200, content=body))
    rows = maps.nearby_places(dict(zip(('latitude', 'longitude'), POINT)))
    assert rows[0]['title'] == 'Центр связи'


def test_tile_bounds_reject_invalid_rows_and_keep_valid_objects():
    body = TILE + ('42|1|nan,3,4,5|1||!Invalid|1|p\n'
                   '43|1|9999999999,9999999999,0,1|1||!Invalid|1|p\n'
                   '44|1|374075000,374065000,561445000,561455000|1||!Reversed|1|p\n')
    assert [r['source_key'] for r in maps._parse_tile(body, POINT)] == ['wikimapia.org:123']
    with pytest.raises(ValueError):
        maps._parse_tile('<html>upstream unavailable</html>', POINT)


def test_tile_boundary_requests_both_sides():
    # The prime meridian is a tile edge. Look on both sides of the point.
    assert 2 <= len(maps._tile_paths(56, 0)) <= 4
    assert len(maps._tile_paths(56, 179.9999)) <= 4


def test_map_follows_parent_tile_redirect_without_leaving_site(monkeypatch):
    calls = []
    def respond(request):
        calls.append(str(request.url))
        if len(calls) == 1:
            return httpx.Response(301, headers={'location': '/z1/itiles/030/231/010/122.xy?old=path'})
        return httpx.Response(200, text=TILE)
    mock_transport(monkeypatch, respond)
    rows = maps.nearby_places(dict(zip(('latitude', 'longitude'), POINT)))
    assert len(rows) == 1
    assert calls == ['https://wikimapia.org' + PATH,
                     'https://wikimapia.org/z1/itiles/030/231/010/122.xy',
                     'https://wikimapia.org' + NEIGHBOR_PATH]


@pytest.mark.parametrize('target', [
    'http://127.0.0.1/private', 'https://wikimapia.org.evil.test/z1/itiles/030.xy',
    'https://wikimapia.org/api', 'https://user@wikimapia.org/z1/itiles/030.xy',
    'https://wikimapia.org:8080/z1/itiles/030.xy',
])
def test_map_rejects_redirects_outside_public_tile_endpoint(monkeypatch, target):
    calls = []
    def respond(request):
        calls.append(request)
        return httpx.Response(302, headers={'location': target})
    mock_transport(monkeypatch, respond)
    with pytest.raises(DomainError):
        maps.nearby_places(dict(zip(('latitude', 'longitude'), POINT)))
    assert [str(request.url) for request in calls] == [
        'https://wikimapia.org' + PATH, 'https://wikimapia.org' + NEIGHBOR_PATH,
    ]


@pytest.mark.parametrize('body', ['x' * 1_000_001, '<html>unavailable</html>'])
def test_map_bounds_response_size_and_reports_invalid_response(monkeypatch, body):
    mock_transport(monkeypatch, lambda request: httpx.Response(200, text=body))
    with pytest.raises(DomainError):
        maps.nearby_places(dict(zip(('latitude', 'longitude'), POINT)))


def test_invalid_coordinates_do_not_issue_requests(monkeypatch):
    monkeypatch.setattr(maps, '_fetch_tile', lambda *a: pytest.fail('Unexpected request'))
    assert maps.nearby_places({'latitude': 91, 'longitude': 37}) == []
    assert maps.nearby_places({'latitude': None, 'longitude': 37}) == []
