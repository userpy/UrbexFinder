from hashlib import sha256
from io import BytesIO
from threading import Event
import httpx
import pytest
from PIL import Image
from botocore.exceptions import ClientError
from infrastructure.storage.external_images import ExternalImages, supported, download
from infrastructure.storage.s3 import S3Storage
from domain.rules import DomainError

URL = 'https://avatars.mds.yandex.net/get-altay/123/photo/XXL_height'
PHOTO = {'image_url': URL, 'source_url': 'https://yandex.ru/maps/org/camp/123/', 'title': 'Лагерь'}


class Storage:
    def __init__(self):
        self.objects = {}
        self.writes = 0

    def exists(self, key):
        return key in self.objects

    def put(self, key, data):
        self.objects[key] = data
        self.writes += 1

    def get(self, key):
        if key not in self.objects:
            raise ClientError({'Error': {'Code': 'NoSuchKey'}}, 'GetObject')
        return self.objects[key]


@pytest.mark.parametrize('host', [
    'i.ytimg.com', 'pic.rutube.ru', 'swalker.org', 'www.swalker.ru',
    'caves.ru', 'urbexstalker.com',
])
def test_provider_image_origins_are_supported_without_allowing_lookalikes(host):
    assert supported(f'https://{host}/photo.jpg')
    assert not supported(f'https://{host}.evil.test/photo.jpg')
    assert not supported(f'https://{host}@127.0.0.1/photo.jpg')


def test_async_copy_deduplicates_and_preserves_provenance():
    gate = Event()
    storage = Storage()
    cache = ExternalImages(storage, lambda url: gate.wait(5) and b'jpeg')
    try:
        photos = cache.photos([PHOTO, PHOTO])
        assert photos[0]['image_url'] == photos[1]['image_url']
        assert photos[0]['source_url'] == PHOTO['source_url']
        assert photos[0]['original_image_url'] == URL
        assert PHOTO['image_url'] == URL
        assert storage.writes == 0
        gate.set()
        digest = photos[0]['image_url'].rsplit('/', 1)[-1]
        assert cache.content(digest) == b'jpeg'
        assert storage.writes == 1
    finally:
        gate.set()
        cache.close()


def test_restart_reads_s3_without_redownloading():
    storage = Storage()
    digest = sha256(URL.encode()).hexdigest()
    storage.objects[ExternalImages.key(digest)] = b'saved'
    def unexpected(url):
        pytest.fail('Already stored image was downloaded again')
    cache = ExternalImages(storage, unexpected)
    try:
        assert cache.content(digest) == b'saved'
        cache.photos([PHOTO])
        assert cache.content(digest) == b'saved'
        assert storage.writes == 0
    finally:
        cache.close()


def test_wikimapia_preview_is_available_when_original_fails_and_original_can_recover():
    full = 'https://photos.wikimapia.org/p/00/00/75/53/57_big.jpg'
    thumb = full.replace('_big', '_75')
    photo = {'image_url': full, 'thumbnail_url': thumb, 'source_url': 'https://wikimapia.org/123/ru/'}
    storage = Storage()
    def fetch(url):
        if url == full:
            raise httpx.ConnectTimeout('Original unavailable')
        assert url == thumb
        return b'preview'
    cache = ExternalImages(storage, fetch)
    try:
        result = cache.photos([photo])[0]
        assert result['image_url'] != result['thumbnail_url']
        assert result['original_thumbnail_url'] == thumb
        assert result['source_url'] == photo['source_url']
        thumb_digest = result['thumbnail_url'].rsplit('/', 1)[-1]
        full_digest = result['image_url'].rsplit('/', 1)[-1]
        assert cache.content(thumb_digest) == b'preview'
        with pytest.raises(DomainError) as exc:
            cache.content(full_digest)
        assert exc.value.status == 503
        assert not storage.exists(cache.key(full_digest))
    finally:
        cache.close()
    restarted = ExternalImages(storage, lambda url: b'original' if url == full else pytest.fail('Preview re-fetched'))
    try:
        assert restarted.photos([photo])[0]['image_url'] == result['image_url']
        assert restarted.content(full_digest) == b'original'
        assert restarted.content(thumb_digest) == b'preview'
    finally:
        restarted.close()


@pytest.mark.parametrize('thumb', [
    'https://photos.wikimapia.org/p/00/00/75/53/58_75.jpg',
    'https://photos.wikimapia.org.evil.test/p/00/00/75/53/57_75.jpg',
    'https://geocaching.su/photos/areas/123.jpg',
])
def test_wikimapia_preview_cannot_use_another_photo_or_origin(thumb):
    full = 'https://photos.wikimapia.org/p/00/00/75/53/57_big.jpg'
    fetched = []
    cache = ExternalImages(Storage(), lambda url: fetched.append(url) or b'original')
    try:
        result = cache.photos([{'image_url': full, 'thumbnail_url': thumb}])[0]
        assert result['thumbnail_url'] == result['image_url']
        assert cache.content(result['image_url'].rsplit('/', 1)[-1]) == b'original'
        assert fetched == [full]
    finally:
        cache.close()


def test_failure_falls_back_and_retries_after_cooldown():
    storage = Storage()
    def fail(url):
        raise OSError('offline')
    cache = ExternalImages(storage, fail)
    try:
        digest = cache.photos([PHOTO])[0]['image_url'].rsplit('/', 1)[-1]
        with pytest.raises(DomainError) as exc:
            cache.content(digest)
        assert exc.value.status == 503
        url, future, _ = cache.jobs[digest]
        cache.jobs[digest] = (url, future, -1000)
        cache.fetch = lambda url: b'recovered'
        cache.photos([PHOTO])
        assert cache.content(digest) == b'recovered'
    finally:
        cache.close()


@pytest.mark.parametrize('url', ['http://127.0.0.1/test', 'http://minio:9000/x',
    'https://userapi.com.evil.org/x', 'https://eviluserapi.com/x',
    'https://vkuserphoto.ru.evil.org/x', 'https://evilvkuserphoto.ru/x',
    'https://user@sun9-16.vkuserphoto.ru/x', 'https://sun9.userapi.com:9000/x',
    'http://sun9.userapi.com/x',
    'https://avatars.mds.yandex.net.evil.org/x', 'https://user@avatars.mds.yandex.net/x',
    'https://avatars.mds.yandex.net:9000/x', 'file:///etc/passwd', '/api/photos/1/content'])
def test_disallowed_origins_are_not_queued(url):
    assert not supported(url)
    cache = ExternalImages(Storage())
    try:
        assert cache.photos([{'image_url': url}]) == []
        assert not cache.jobs
    finally:
        cache.close()


def test_rejects_invalid_object_key_and_missing_image():
    cache = ExternalImages(Storage())
    try:
        for key in ['../private', 'a' * 64]:
            with pytest.raises(DomainError) as exc:
                cache.content(key)
            assert exc.value.status == 404
    finally:
        cache.close()


@pytest.mark.parametrize('host', ['sun9-16.vkuserphoto.ru', 'sun9-51.userapi.com'])
def test_vk_album_photos_are_cached_and_keep_album_provenance(host):
    url = f'https://{host}/s/v1/ig2/camp.jpg?quality=96&cs=240x160'
    album = 'https://vk.com/album-97053640_279187521'
    fetched = []
    cache = ExternalImages(Storage(), lambda image: fetched.append(image) or b'jpeg')
    try:
        photos = cache.photos([{'image_url': url, 'source_url': album, 'engine': 'vk'}])
        assert len(photos) == 1
        assert photos[0]['source_url'] == album
        assert photos[0]['image_url'].startswith('/api/source-images/')
        assert cache.content(photos[0]['image_url'].rsplit('/', 1)[-1]) == b'jpeg'
        assert fetched == [url]
    finally:
        cache.close()


def test_fetch_sanitizes_and_rejects_redirects_and_nonimages(monkeypatch):
    image = BytesIO()
    Image.new('RGB', (4, 4)).save(image, format='PNG')
    response = httpx.Response(200, content=image.getvalue())
    original_client = httpx.Client
    monkeypatch.setattr(httpx, 'Client', lambda **kwargs: original_client(
        transport=httpx.MockTransport(lambda request: response), **kwargs))
    assert download(URL).startswith(b'\xff\xd8\xff')
    response = httpx.Response(302, headers={'location': 'http://127.0.0.1/private'})
    with pytest.raises((ValueError, httpx.HTTPStatusError)):
        download(URL)
    response = httpx.Response(200, content=b'<html>not a photo</html>')
    with pytest.raises(DomainError):
        download(URL)


def test_wikimedia_download_sends_source_headers(monkeypatch):
    image = BytesIO()
    Image.new('RGB', (4, 4)).save(image, format='PNG')
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, content=image.getvalue())

    original_client = httpx.Client
    monkeypatch.setattr(httpx, 'Client', lambda **kwargs: original_client(
        transport=httpx.MockTransport(handler), **kwargs))
    url = 'https://upload.wikimedia.org/wikipedia/commons/ermolino.jpg'
    assert download(url).startswith(b'\xff\xd8\xff')
    assert requests[0].headers['referer'] == 'https://commons.wikimedia.org/'
    assert requests[0].headers['user-agent'].startswith('UrbexFinder/')


def test_head_failure_is_not_a_cache_miss():
    storage = object.__new__(S3Storage)
    storage.bucket = 'test'
    class Client:
        def head_object(self, **kwargs):
            raise ClientError({'Error': {'Code': 'AccessDenied'}}, 'HeadObject')
    storage.client = Client()
    with pytest.raises(ClientError):
        storage.exists('external-images/v1/test.jpg')


def test_queue_overflow_never_exposes_original():
    gate = Event()
    cache = ExternalImages(Storage(), lambda url: gate.wait(5) and b'jpeg')
    try:
        photos = [dict(PHOTO, image_url=URL + f'?photo={i}') for i in range(49)]
        result = cache.photos(photos)
        assert len(cache.jobs) == 49
        assert result[-1]['image_url'].startswith('/api/source-images/')
        assert cache.jobs[result[-1]['image_url'].rsplit('/', 1)[-1]][1] is None
    finally:
        gate.set()
        cache.close()


def test_http_failure_never_redirects_to_source():
    from fastapi.testclient import TestClient
    from bootstrap.main import create_app
    from bootstrap.config import Settings
    app = create_app(Settings(environment='test', elasticsearch_url=''), Storage())
    def fail(url):
        raise OSError('unreachable')
    app.state.external_images.fetch = fail
    with TestClient(app) as client:
        photo = app.state.external_images.photos([PHOTO])[0]
        response = client.get(photo['image_url'], follow_redirects=False)
        assert response.status_code == 503
        assert 'location' not in response.headers
        assert response.headers['retry-after'] == '3'
        assert response.headers['cache-control'] == 'no-store'
        assert client.get('/api/source-images/invalid').status_code == 404


@pytest.mark.parametrize('failure', ['timeout', '404', 'html', 'redirect', 'none'])
def test_urban3p_download_uses_com_only_when_ru_fails(monkeypatch, failure):
    image = BytesIO()
    Image.new('RGB', (4, 4)).save(image, format='PNG')
    calls = []
    url = 'https://img04.urban3p.ru/up/o/17147/gallery/384551.jpg?size=large'
    mirror = url.replace('.urban3p.ru/', '.urban3p.com/')

    def handler(request):
        calls.append(str(request.url))
        if request.url.host.endswith('.ru'):
            if failure == 'timeout':
                raise httpx.ConnectTimeout('offline')
            if failure == '404':
                return httpx.Response(404)
            if failure == 'html':
                return httpx.Response(200, content=b'<html>unavailable</html>')
            if failure == 'redirect':
                return httpx.Response(302, headers={'location': 'http://127.0.0.1/private'})
        return httpx.Response(200, content=image.getvalue())

    original = httpx.Client
    monkeypatch.setattr(httpx, 'Client', lambda **kwargs: original(
        transport=httpx.MockTransport(handler), **kwargs))
    assert download(url).startswith(b'\xff\xd8\xff')
    assert calls == ([url] if failure == 'none' else [url, mirror])


@pytest.mark.parametrize('url', ['https://img04.urban3p.com.evil.org/photo.jpg',
                                'https://evilurban3p.ru/photo.jpg'])
def test_urban3p_mirror_rejects_lookalike_hosts(url):
    with pytest.raises(ValueError, match='Unsupported image origin'):
        download(url)


def test_podmoskovnye_legacy_image_download_uses_https(monkeypatch):
    image = BytesIO()
    Image.new('RGB', (4, 4)).save(image, format='PNG')
    calls = []
    original = httpx.Client
    def respond(request):
        calls.append(str(request.url))
        return httpx.Response(200, content=image.getvalue())
    monkeypatch.setattr(httpx, 'Client', lambda **kwargs: original(
        transport=httpx.MockTransport(respond), **kwargs))
    url = 'http://podmoskovnye.ru/images/stories/photos/2_podmoskov/bogorodskoe/bogorodskoe.jpg'
    assert download(url).startswith(b'\xff\xd8\xff')
    assert calls == [url.replace('http:', 'https:')]


@pytest.mark.parametrize('failure', ['transient', 'persistent', '404'])
@pytest.mark.parametrize('url', [
    'https://photos.wikimapia.org/p/00/01/08/76/88_big.jpg',
    'https://podmoskovnye.ru/images/stories/photos/2_podmoskov/rozhdestveno/usadba-rozhdestveno-1.jpg',
    'https://www.podmoskovnye.ru/images/stories/photos/2_podmoskov/rozhdestveno/usadba-rozhdestveno-1.jpg',
])
def test_slow_sources_retry_connection_failure_once(monkeypatch, failure, url):
    image = BytesIO()
    Image.new('RGB', (4, 4)).save(image, format='PNG')
    calls = []
    def respond(request):
        calls.append(str(request.url))
        assert request.extensions['timeout']['connect'] == 8
        if failure == '404':
            return httpx.Response(404)
        if failure == 'persistent' or len(calls) == 1:
            raise httpx.ConnectTimeout('TLS handshake timed out')
        return httpx.Response(200, content=image.getvalue())
    original = httpx.Client
    monkeypatch.setattr(httpx, 'Client', lambda **kwargs: original(
        transport=httpx.MockTransport(respond), **kwargs))
    if failure == 'transient':
        assert download(url).startswith(b'\xff\xd8\xff')
    else:
        with pytest.raises(httpx.HTTPError):
            download(url)
    assert calls == [url] * (1 if failure == '404' else 2)
