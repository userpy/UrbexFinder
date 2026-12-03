"""Regression for object27273: Urban3P's object markup and cached galleries."""
from infrastructure.osint import osint_description as parser
from infrastructure.osint.osint_identity import extract_page_identity
from infrastructure.osint.service import _verify_report

URL = 'https://urban3p.ru/object27273'
PLACE = {'id': 755, 'name': 'Пионерский лагерь "Рубин"',
         'latitude': 55.452506, 'longitude': 35.921388,
         'full_address': 'Большие Парфёнки, Можайский муниципальный округ, Московская область'}
# Minimal synthetic content using the live page's DOM structure and object ID.
HTML = '''<title>Пионерлагерь «Рубин» (Московская область)</title>
<div class="object-content"><div class="object-main-info">
  <div class="object-card"><h1>Пионерлагерь «Рубин»</h1>
    <dl class="geolocation adr"><dt>Месторасположение:</dt>
      <dd><span class="region">Московская область</span>, Россия</dd></dl>
  </div>
  <div class="object-text"><div class="content"><h3>Описание</h3>
    <div id="descContent" class="description">Лагерь закрыт. На территории сохранились корпуса.</div>
  </div></div>
  <div id="attendList">Профиль посетителя: другой объект</div>
</div>
<a href="https://img04.urban3p.ru/up/o/27273/gallery/816312.jpg">Фото</a>
<img src="https://img04.urban3p.ru/up/o/27273/gallery/816312_p.jpg">
<div class="related"><h1>Другой лагерь</h1><p>Другой регион</p></div></div>'''


def test_urban3p_description_and_location_are_scoped_to_object():
    identity = extract_page_identity(HTML, URL)
    assert identity['title'] == 'Пионерлагерь «Рубин»'
    assert identity['text'] == 'Лагерь закрыт. На территории сохранились корпуса.'
    assert identity['address'] == 'Московская область , Россия'
    assert 'посетителя' not in identity['text']
    assert 'Другой' not in identity['text']
    assert extract_page_identity(HTML, 'https://example.org/object27273')['text'] == ''


def test_rubin_gallery_supplies_primary_page_information_to_report(monkeypatch):
    monkeypatch.setattr(parser, '_fetch_urban3p_html', lambda url: HTML)
    photos = parser.urban3p_photos_for_links([{'url': URL}], 12)
    assert len(photos) == 1
    assert photos[0]['image_url'].endswith('/27273/gallery/816312.jpg')
    report = _verify_report({'photos': photos}, PLACE)
    assert report['photos'] == photos
    assert report['confirmed_items'][0]['url'] == URL
    assert report['items'][0]['snippet'] == 'Лагерь закрыт. На территории сохранились корпуса.'


def test_primary_urban3p_location_still_rejects_another_region(monkeypatch):
    monkeypatch.setattr(parser, '_fetch_urban3p_html', lambda url: HTML.replace('Московская', 'Тверская'))
    photos = parser.urban3p_photos_for_links([{'url': URL}], 12)
    report = _verify_report({'photos': photos}, PLACE)
    assert report['photos'] == []
    assert report['confirmed_items'] == []
