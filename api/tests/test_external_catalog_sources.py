import infrastructure.osint.providers.generic as _providers_generic
import infrastructure.osint.providers.urls as _providers_urls
from infrastructure.osint.search.scopes import DISCOVERY_SCOPES, evidence_url_allowed
from infrastructure.osint.sources.links import links_from_description


def test_stalkeri_and_minstroy_are_discovery_and_evidence_scopes():
    assert 'stalkeri.com' in DISCOVERY_SCOPES
    assert evidence_url_allowed('https://stalkeri.com/object/example')
    assert evidence_url_allowed('https://minstroyrf.gov.ru/press/ministry/example/')


def test_watertowers_and_altertravel_are_discovery_and_evidence_scopes():
    assert 'watertowers.ru' in DISCOVERY_SCOPES
    assert 'altertravel.ru' in DISCOVERY_SCOPES
    assert evidence_url_allowed('https://watertowers.ru/vodonapornye-bashni/example')
    assert evidence_url_allowed('https://altertravel.ru/poi/631')


def test_watertowers_and_altertravel_links_are_classified():
    watertowers = 'https://watertowers.ru/vodonapornye-bashni/example'
    altertravel = 'https://altertravel.ru/poi/631'
    assert _providers_urls._is_watertowers_url(watertowers)
    assert _providers_urls._is_altertravel_url(altertravel)
    assert links_from_description(watertowers)[0]['category'] == 'watertowers'
    assert links_from_description(altertravel)[0]['category'] == 'altertravel'


def test_stalkeri_and_minstroy_links_are_classified():
    stalkeri = 'https://stalkeri.com/post/123'
    minstroyrf = 'https://minstroyrf.gov.ru/press/ministry/example/'
    assert _providers_urls._is_stalkeri_url(stalkeri)
    assert _providers_urls._is_minstroy_url(minstroyrf)
    assert links_from_description(stalkeri)[0]['category'] == 'stalkeri'
    assert links_from_description(minstroyrf)[0]['category'] == 'minstroyrf'


def test_generic_extractor_loads_article_photos_from_new_domains(monkeypatch):
    cases = (
        ('https://stalkeri.com/object/example', 'stalkeri',
         '<article><img src="/uploads/place.jpg"></article>',
         'https://stalkeri.com/uploads/place.jpg'),
        ('https://minstroyrf.gov.ru/press/ministry/example/', 'minstroyrf',
         '<main><img src="/uploads/building.jpg"></main>',
         'https://minstroyrf.gov.ru/uploads/building.jpg'),
        ('https://watertowers.ru/vodonapornye-bashni/example', 'watertowers',
         '<article><img src="/images/water/example.jpg"></article>',
         'https://watertowers.ru/images/water/example.jpg'),
        ('https://altertravel.ru/poi/631', 'altertravel',
         '<main><img src="https://api.altertravel.ru/storage/41190/conversions/631-thumb.jpg">'
         '<img src="https://api.altertravel.ru/storage/41190/conversions/631-full.jpg"></main>',
         'https://api.altertravel.ru/storage/41190/conversions/631-full.jpg'),
    )
    for page, engine, html, image in cases:
        monkeypatch.setattr(_providers_generic, '_fetch_generic_html', lambda url, html=html: html)
        assert _providers_generic._generic_engine_for(page) == engine
        photos = _providers_generic.generic_page_photos_for_links([{'url': page, 'title': engine}], limit=4)
        assert photos
        assert photos[0]['image_url'] == image
        assert photos[0]['engine'] == engine
