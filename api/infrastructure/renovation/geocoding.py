"""Optional forward geocoding against an operator-provided Nominatim instance."""
from urllib.parse import urlparse
from domain.renovation import normalize_address


async def geocode(record, client, endpoint):
    if not endpoint or urlparse(endpoint).hostname == 'nominatim.openstreetmap.org':
        raise ValueError('Batch geocoding requires an explicitly configured private/contracted service')
    response = await client.get(endpoint.rstrip('/') + '/search', params={
        'q': 'Москва, ' + record.address, 'format': 'jsonv2', 'addressdetails': 1,
        'limit': 5, 'countrycodes': 'ru', 'viewbox': '36.7,56.5,38.3,54.9', 'bounded': 1,
    })
    response.raise_for_status()
    candidates = []
    for result in response.json():
        address = result.get('address', {})
        moscow = address.get('ISO3166-2-lvl4') == 'RU-MOW' or address.get('state') == 'Москва' or address.get('city') == 'Москва'
        building_level = result.get('addresstype') in {'building', 'house'} or result.get('category', result.get('class')) == 'building'
        if not moscow or address.get('country_code') != 'ru' or not building_level:
            continue
        if not address.get('house_number') or not address.get('road'):
            continue
        candidate = f"{address['road']}, дом {address['house_number']}"
        if normalize_address(candidate) == normalize_address(record.address):
            candidates.append(result)
    if len(candidates) != 1:
        raise ValueError('No unambiguous building-level geocoding match')
    match = candidates[0]
    return record.model_copy(update={'latitude': float(match['lat']), 'longitude': float(match['lon']),
                                    'coordinates_source_url': str(response.url)})
