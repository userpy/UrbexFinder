import infrastructure.osint.photos.collection as _photos_collection
import infrastructure.osint.providers.urban_explorer as _urban_explorer
from infrastructure.osint.providers.urls import _is_specialized_photo_url
from infrastructure.osint.sources.links import links_from_description


def test_urban_explorer_object_url_is_recognized_and_link_is_classified():
    url = 'https://urban-explorer.ru/object/1796314682853'
    assert _urban_explorer.is_urban_explorer_url(url)
    assert _urban_explorer.object_id(url) == '1796314682853'
    assert _is_specialized_photo_url(url)
    assert links_from_description(f'[Объект]({url})')[0]['category'] == 'urban_explorer'


def test_urban_explorer_object_payload_returns_full_gallery(monkeypatch):
    url = 'https://urban-explorer.ru/object/1796314682853'
    payload = {
        '_urban_explorer_kind': 'object',
        'name': 'Убежище завода «УВМ»',
        'location': 'Орел',
        'exactCoordinates': '53.006027, 36.132910',
        'mainImage': '/uploads/wm_main.jpg',
        'images': ['/uploads/wm_one.jpg', '/uploads/wm_two.png', '/uploads/wm_main.jpg'],
    }
    monkeypatch.setattr(_urban_explorer, '_fetch_payload', lambda _: payload)

    photos = _urban_explorer.urban_explorer_photos_for_links([{'url': url, 'title': 'Убежище'}])

    assert [photo['image_url'] for photo in photos] == [
        'https://urban-explorer.ru/uploads/wm_main.jpg',
        'https://urban-explorer.ru/uploads/wm_one.jpg',
        'https://urban-explorer.ru/uploads/wm_two.png',
    ]
    assert all(photo['engine'] == 'urban_explorer' for photo in photos)
    assert all(photo['source_url'] == url for photo in photos)
    assert photos[0]['page_identity']['latitude'] == '53.006027'
    assert photos[0]['page_identity']['longitude'] == '36.132910'


def test_urban_explorer_post_payload_extracts_bbcode_images(monkeypatch):
    url = 'https://urban-explorer.ru/post/1795382167929'
    payload = {
        '_urban_explorer_kind': 'post',
        'title': 'Топленный модник',
        'content': '[img]https://urban-explorer.ru/uploads/one.jpg[/img]\n[img]/uploads/two.webp[/img]',
    }
    monkeypatch.setattr(_urban_explorer, '_fetch_payload', lambda _: payload)

    photos = _urban_explorer.urban_explorer_photos_for_links([{'url': url}])

    assert [photo['image_url'] for photo in photos] == [
        'https://urban-explorer.ru/uploads/one.jpg',
        'https://urban-explorer.ru/uploads/two.webp',
    ]
    assert all(photo['gallery_scope'] == 'post' for photo in photos)


def test_collection_adds_urban_explorer_family(monkeypatch):
    url = 'https://urban-explorer.ru/object/1796314682853'
    photo = {
        'title': 'Убежище',
        'image_url': 'https://urban-explorer.ru/uploads/wm_one.jpg',
        'source_url': url,
        'engine': 'urban_explorer',
    }
    monkeypatch.setattr(
        _urban_explorer,
        'urban_explorer_photos_for_links',
        lambda links, limit: [photo] if links and links[0]['url'] == url else [],
    )

    photos = _photos_collection.site_photos_for_links([{'url': url, 'title': 'Убежище'}], limit=4)

    assert photo in photos
