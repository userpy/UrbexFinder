import infrastructure.osint.reports.assembly as _reports_assembly
import infrastructure.osint.reports.cache as _reports_cache
import infrastructure.osint.reports.repository as _reports_repository
import json

import httpx
import pytest

from domain.rules import DomainError
import infrastructure.osint.providers.instagram as instagram
import infrastructure.osint.photos.source_gallery as sources
from infrastructure.osint.sources.links import links_from_description
from infrastructure.osint.photos.collection import site_photos_for_links
from infrastructure.osint.sources.identity import source_key, verify_report
from infrastructure.storage.external_images import supported

URL = 'https://www.instagram.com/p/AbC_123/'
IMAGE = 'https://scontent.cdninstagram.com/photo.jpg?sig=KeepCase'
PLACE = {'id': 42, 'name': 'Завод', 'description': URL}


def document(node):
    return '<script type="application/json">' + json.dumps({'data': node}) + '</script>'


def post_html():
    return document({'shortcode': 'AbC_123', 'display_url': IMAGE})


@pytest.mark.parametrize('url', [URL, URL + '?igsh=abc', 'https://instagr.am/p/AbC_123/',
                              'https://m.instagram.com/p/AbC_123'])
def test_post_canonicalization(url):
    assert instagram.post_url(url) == URL
    assert source_key(url) == 'instagram:AbC_123'
    assert links_from_description(url)[0]['category'] == 'instagram'


@pytest.mark.parametrize('url', ['https://instagram.com/user/', 'https://instagram.com/stories/user/1/',
    'https://instagram.com.evil.test/p/AbC_123/', 'https://evil.test/p/AbC_123/',
    'https://user@instagram.com/p/AbC_123/', 'https://instagram.com:8443/p/AbC_123/',
    'https://instagram.com/p/AbC_123/../../accounts/login/'])
def test_unsupported_links_never_fetch(monkeypatch, url):
    monkeypatch.setattr(instagram, '_fetch_html', lambda _: pytest.fail('Unexpected fetch'))
    assert instagram.instagram_photos_for_links([{'url': url}]) == []


def test_carousel_is_scoped_to_post_and_keeps_case_and_signed_urls():
    other = 'https://scontent.fbcdn.net/second.jpg?sig=X&expires=123'
    html = document({'shortcode': 'AbC_123', 'edge_media_to_caption': {
        'edges': [{'node': {'text': 'Завод в Подольске'}}]},
        'edge_sidecar_to_children': {'edges': [
            {'node': {'display_url': IMAGE}}, {'node': {'display_url': other, 'is_video': True}},
            {'node': {'display_url': IMAGE}}]},
        'recommendations': [{'shortcode': 'foreign', 'display_url': 'https://scontent.fbcdn.net/unrelated.jpg'}],
        'owner': {'profile_pic_url': 'https://scontent.fbcdn.net/avatar.jpg'}})
    photos = instagram.parse_photos(html, URL)
    assert [photo['image_url'] for photo in photos] == [IMAGE, other]
    assert 'видео' in photos[1]['title']
    assert photos[0]['page_identity']['title'] == 'Завод в Подольске'
    assert len(instagram.parse_photos(html, URL, 1)) == 1
    assert instagram.parse_photos(html, URL, 0) == []
    assert instagram.parse_photos(html, URL.replace('AbC', 'abc')) == []
    assert len(links_from_description(URL + ' ' + URL.replace('AbC', 'abc'))) == 2


def test_og_requires_exact_publication_and_rejects_foreign_image_hosts():
    html = f'<meta content="{URL}" property="og:url"><meta property="og:image" content="{IMAGE}">'
    assert instagram.parse_photos(html, URL)[0]['image_url'] == IMAGE
    assert instagram.parse_photos(html.replace(URL, 'https://www.instagram.com/accounts/login/'), URL) == []
    assert instagram.parse_photos(html.replace('scontent.cdninstagram.com', 'cdninstagram.com.evil.test'), URL) == []


def test_image_versions_and_publication_limit(monkeypatch):
    calls = []
    def fetch(url):
        calls.append(url)
        code = url.rstrip('/').split('/')[-1]
        return document({'code': code, 'caption': {'text': 'Объект'},
                         'image_versions2': {'candidates': [{'url': IMAGE + code}]}})
    monkeypatch.setattr(instagram, '_fetch_html', fetch)
    links = [{'url': URL}, {'url': URL + '?igsh=abc'},
             {'url': URL.replace('AbC_123', 'Second')}, {'url': URL.replace('AbC_123', 'Third')}]
    assert len(instagram.instagram_photos_for_links(links)) == 2
    assert len(calls) == 2


@pytest.mark.parametrize('status', [302, 403, 429, 500])
def test_http_failures_and_redirects_do_not_break_gallery(monkeypatch, status):
    real_client = httpx.Client
    calls = []
    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(status, headers={'location': 'http://127.0.0.1/private'})
    monkeypatch.setattr(instagram.httpx, 'Client', lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    assert instagram.instagram_photos_for_links([{'url': URL}]) == []
    assert calls == [URL]


def test_http_success_and_size_limit(monkeypatch):
    real_client = httpx.Client
    body = post_html()
    def handler(request):
        return httpx.Response(200, headers={'content-type': 'text/html'}, text=body)
    monkeypatch.setattr(instagram.httpx, 'Client', lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    assert instagram.instagram_photos_for_links([{'url': URL}])[0]['image_url'] == IMAGE
    body = ' ' * 2_000_001
    assert instagram.instagram_photos_for_links([{'url': URL}]) == []


def test_verification_requires_post_membership_and_confirmed_source():
    photo = instagram.parse_photos(post_html(), URL)[0]
    assert verify_report({'photos': [photo]}, PLACE, [URL])['photos'] == [photo]
    assert verify_report({'photos': [photo]}, {'name': 'Другое место'}, [])['photos'] == []
    for changed in ({'gallery_source_key': 'instagram:Other'}, {'gallery_scope': ''},
                    {'image_url': 'https://evil.test/photo.jpg'}, {'query': URL.replace('AbC', 'xyz')}):
        assert verify_report({'photos': [dict(photo, **changed)]}, PLACE, [URL])['photos'] == []


def test_linked_gallery_loads_caches_and_reuses_saved_photos(monkeypatch):
    sources._cache.clear()
    calls = []
    monkeypatch.setattr(instagram, '_fetch_html', lambda url: calls.append(url) or post_html())
    monkeypatch.setattr(sources, 'discover_photos', lambda *args: [])
    photos = sources.source_photos(PLACE)
    assert photos[0]['image_url'] == IMAGE
    assert sources.source_photos(PLACE) == photos
    assert sources.source_photos(PLACE, {'photos': photos}) == photos
    assert calls == [URL]
    assert site_photos_for_links(links_from_description(URL))[0]['engine'] == 'instagram'


def test_cached_report_recovers_new_instagram_photos(monkeypatch):
    monkeypatch.setattr(instagram, '_fetch_html', lambda _: post_html())
    monkeypatch.setattr(_reports_repository, 'load_osint_report', lambda *args: {'items': [], 'photos': []})
    monkeypatch.setattr(_reports_repository, 'save_osint_report', lambda engine, place_id, report: report)
    report = _reports_cache.get_or_build_osint_report(None, '', '', PLACE)
    assert report['photos'][0]['engine'] == 'instagram'
    assert report['instagram_photos_checked_at'] > 0


def test_new_report_loads_instagram_without_search_configuration(monkeypatch):
    monkeypatch.setattr(instagram, '_fetch_html', lambda _: post_html())
    report = _reports_assembly.build_osint_report('', '', PLACE)
    assert report['photos'][0]['image_url'] == IMAGE
    assert report['items'][0]['url'] == URL


def test_unavailable_instagram_preserves_other_gallery_and_retries_briefly(monkeypatch):
    sources._cache.clear()
    monkeypatch.setattr(instagram, '_fetch_html', lambda _: '')
    monkeypatch.setattr(sources, 'discover_photos', lambda *args: [])
    with pytest.raises(DomainError, match='Не удалось загрузить'):
        sources.source_photos(PLACE)
    assert next(iter(sources._cache.values()))[1] is None
    source = 'https://photos.wikimapia.org/p/00/01/08/76/88_big.jpg'
    photos = sources.source_photos(dict(PLACE, description=URL + ' ' + source))
    assert photos[0]['image_url'] == source


@pytest.mark.parametrize('url,allowed', [(IMAGE, True), ('https://scontent.fbcdn.net/photo.jpg', True),
    ('http://scontent.cdninstagram.com/photo.jpg', False), ('https://fbcdn.net.evil.test/photo.jpg', False),
    ('https://user@scontent.fbcdn.net/photo.jpg', False), ('https://scontent.fbcdn.net:9000/photo.jpg', False)])
def test_instagram_images_use_existing_safe_storage_pipeline(url, allowed):
    assert supported(url) is allowed
