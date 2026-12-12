import infrastructure.osint.providers.generic as _providers_generic
import infrastructure.osint.reports.verification as _reports_verification
import infrastructure.osint.sources.links as _sources_links
import pytest


from infrastructure.osint.sources.identity import primary_gallery, catalog_gallery_matches

PAGE = 'http://podmoskovnye.ru/usadba/ysadbi-rossii-po-oblastyam-i-regionam/135-yaroslavskaya/209-shill'
PHOTO = 'http://podmoskovnye.ru/images/stories/photos/yaroslavskaya/shill/Главный%20дом..jpg'


@pytest.mark.parametrize('attributes', ['itemprop="articleBody"', 'class="item-page"', 'class="entry-content"'])
def test_cms_article_is_a_gallery_but_sidebar_is_not(attributes):
    html = f'''<div class="header"><img src="/logo.jpg"></div>
    <div {attributes}><p>Фото июнь 2013.</p><img src="{PHOTO}">
    <aside><img src="/nearby.jpg"></aside><div class="comments"><img src="/avatar.jpg"></div>
    </div><footer><img src="/footer.jpg"></footer>'''
    assert primary_gallery(html, PAGE) == (True, [PHOTO])


def test_old_parsed_shill_gallery_is_recovered_without_search_or_network():
    photo = {'title': 'Шилля усадьба', 'source_url': PAGE, 'image_url': PHOTO,
             'query': PAGE, 'engine': 'web_page', 'gallery_scope': 'unknown'}
    place = {'name': 'Шилля усадьба', 'description': f'Информация об усадьбе ({PAGE})'}
    payload = {'items': [], 'photos': [], 'verification': {'photos': [
        {'candidate': photo, 'status': 'unconfirmed', 'reasons': ['Old rule']}
    ]}}
    result = _reports_verification._refilter_report(payload, place)
    assert result['photos'] == [photo]
    assert result['items'][0]['url'] == PAGE
    assert result['verification']['photos'][0]['status'] == 'accepted'
    assert _sources_links.links_from_description(place['description'])[0]['title'] == PAGE


@pytest.mark.parametrize('image', [
    PHOTO.replace('/shill/', '/other/'),
    PHOTO.replace('/yaroslavskaya/', '/tverskaya/'),
    PHOTO.replace('podmoskovnye.ru/', 'podmoskovnye.ru.evil.example/'),
    'http://podmoskovnye.ru/images/logo.jpg',
    PHOTO.replace('/shill/', '/shill/../other/'),
])
def test_catalog_directory_does_not_accept_neighbours_or_foreign_hosts(image):
    assert not catalog_gallery_matches({'source_url': PAGE, 'image_url': image})


def test_catalog_image_alone_does_not_bypass_source_or_scraper_provenance():
    photo = {'title': 'Шилля усадьба', 'source_url': PAGE, 'image_url': PHOTO,
             'query': 'усадьба Шилля', 'engine': 'bing images'}
    place = {'name': 'Шилля усадьба', 'description': PAGE}
    assert _reports_verification._refilter_report({'photos': [photo]}, place)['photos'] == []
    photo.update(query=PAGE, engine='web_page')
    assert _reports_verification._refilter_report({'photos': [photo]}, {'name': 'Шилля усадьба'})['photos'] == []


def test_main_gallery_recovers_only_verified_estate_photos_from_saved_report(monkeypatch):
    import infrastructure.osint.photos.source_gallery as sources
    monkeypatch.setattr(sources, 'generic_page_photos_for_links',
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError('No network needed')))
    photo = {'title': 'Шилля усадьба', 'source_url': PAGE, 'image_url': PHOTO,
             'query': PAGE, 'engine': 'web_page', 'gallery_scope': 'unknown'}
    wrong = dict(photo, image_url=PHOTO.replace('/shill/', '/other/'))
    report = {'photos': [], 'verification': {'photos': [
        {'candidate': p, 'status': 'unconfirmed'} for p in [wrong, photo]
    ]}}
    assert sources.source_photos({'name': 'Шилля усадьба', 'description': PAGE}, report) == [photo]


def test_description_link_overrides_conflicting_identity_and_recovers_gallery():
    from infrastructure.osint.sources.identity import source_key
    photo = {'title': 'Шилля усадьба', 'source_url': PAGE, 'image_url': PHOTO,
             'query': PAGE, 'engine': 'web_page', 'gallery_scope': 'primary',
             'page_identity': {'source_key': source_key(PAGE), 'title': 'Шилля усадьба',
                               'address': 'Ярославская область', 'latitude': 57, 'longitude': 39}}
    place = {'name': 'Завод', 'full_address': 'Московская область',
             'latitude': 55, 'longitude': 37,
             'description': PAGE.replace('http://', 'https://www.')}
    report = {'photos': [], 'verification': {'photos': [
        {'candidate': photo, 'status': 'rejected', 'reasons': ['Не совпадает тип объекта']}
    ]}}
    result = _reports_verification._refilter_report(report, place)
    assert result['photos'] == [photo]
    assert result['verification']['sources'][0]['status'] == 'accepted'
    assert result['verification']['sources'][0]['evidence'] == ['reference']
    assert _reports_verification._refilter_report(report, dict(place, description=''))['photos'] == []


def test_description_link_does_not_confirm_other_estates_or_lookalike_hosts():
    from infrastructure.osint.sources.identity import verify_source
    place = {'name': 'Завод'}
    assert verify_source(place, {'url': PAGE, 'title': 'Усадьба'},
                         [PAGE.replace('209-shill', '210-other')]).status == 'rejected'
    fake = PAGE.replace('podmoskovnye.ru', 'podmoskovnye.ru.evil.example')
    assert verify_source(place, {'url': fake, 'title': 'Усадьба'}, [fake]).status == 'rejected'


def test_gantry_sidebar_layout_class_does_not_remove_article(monkeypatch):
    page = 'http://podmoskovnye.ru/usadba/podmoskovnaya/article/63-leninskii/298-bogorodskoe'
    image = 'http://podmoskovnye.ru/images/stories/photos/2_podmoskov/bogorodskoe/bogorodskoe.jpg'
    html = f'''<body class="gantry site g-rightsidebar"><div class="item-page">
        <h1>Богородское</h1><div itemprop="articleBody"><img src="{image}"></div></div>
        <aside><img src="/images/other.jpg"></aside></body>'''
    assert primary_gallery(html, page) == (True, [image])
    monkeypatch.setattr(_providers_generic, '_fetch_generic_html', lambda _: html)
    photos = _providers_generic.generic_page_photos_for_links([{'url': page}])
    report = _reports_verification._refilter_report({'photos': photos}, {'name': 'Богородское', 'description': page})
    assert [p['image_url'] for p in report['photos']] == [image]


def test_old_http_article_is_fetched_over_https(monkeypatch):
    import httpx
    calls = []
    original = httpx.Client
    def respond(request):
        calls.append(str(request.url))
        return httpx.Response(200, text='<html>' + 'x' * 500 + '</html>')
    monkeypatch.setattr(httpx, 'Client', lambda **kwargs: original(
        **{**kwargs, 'transport': httpx.MockTransport(respond)}))
    assert _providers_generic._fetch_generic_html(PAGE)
    assert calls == [PAGE.replace('http:', 'https:')]


ROZHDESTVENO_URL = 'http://podmoskovnye.ru/usadba/podmoskovnaya/58-istrinskii/679-usadba-rozhdestveno'
ROZHDESTVENO = {
    'id': 436, 'name': 'Рождествено', 'description': f'Информация об усадьбе {ROZHDESTVENO_URL}',
    'latitude': 55.84702, 'longitude': 37.03610,
    'full_address': 'Рождествено, муниципальный округ Истра, Московская область',
}


def estate_photos(monkeypatch):
    # Minimal Joomla article structure from the reported source. Sidebar
    # pictures must not be promoted alongside the actual estate gallery.
    html = '''<html><head><title>Усадьба Рождествено</title></head><body>
        <div class="item-page"><h1>Усадьба Рождествено</h1><div itemprop="articleBody">
        <img src="/images/stories/photos/2_podmoskov/rozhdestveno/usadba-rozhdestveno-1.jpg">
        </div></div><aside><img src="/images/another-estate.jpg"></aside></body></html>'''
    monkeypatch.setattr(_providers_generic, '_fetch_generic_html', lambda _: html)
    photos = _providers_generic.generic_page_photos_for_links([{'url': ROZHDESTVENO_URL}])
    assert len(photos) == 1
    return photos


@pytest.mark.parametrize('found', [True, False])
def test_saved_estate_gallery_retries_missing_source_with_cooldown(monkeypatch, found):
    from copy import deepcopy
    from time import time
    from infrastructure.osint.reports import cache, repository, assembly

    photos = estate_photos(monkeypatch)
    stored = {'items': [], 'photos': [], 'search_completed_at': time(),
              'wikimapia_discovery_checked_at': time()}
    monkeypatch.setattr(repository, 'load_osint_report', lambda *args: deepcopy(stored))
    def save(engine, place_id, report):
        stored.clear()
        stored.update(deepcopy(report))
        return report
    monkeypatch.setattr(repository, 'save_osint_report', save)
    monkeypatch.setattr(assembly, 'build_osint_report', lambda *a, **k: pytest.fail('Fresh search rebuilt'))
    calls = []
    monkeypatch.setattr(_providers_generic, 'generic_page_photos_for_links',
                        lambda links, **kwargs: calls.append(links) or (photos if found else []))
    for _ in range(2):
        result = cache.get_or_build_osint_report(None, 'https://search', '', ROZHDESTVENO)
        assert result['photos'] == (photos if found else [])
    assert len(calls) == 1
    assert calls[0][0]['url'] == ROZHDESTVENO_URL
    assert stored['estate_photos_checked_at'] > 0
    if not found:
        stored['estate_photos_checked_at'] = 0
        cache.get_or_build_osint_report(None, 'https://search', '', ROZHDESTVENO)
        assert len(calls) == 2


@pytest.mark.parametrize('blocked_search', [True, False])
def test_linked_estate_photos_survive_search_deadline_and_later_snapshots(monkeypatch, blocked_search):
    from threading import Event
    from infrastructure.osint.reports import assembly
    from infrastructure.osint.report_runtime import ReportRuntime, report_events

    photos = estate_photos(monkeypatch)
    release, finished = Event(), Event()
    monkeypatch.setattr(assembly._providers_vk, 'vk_sources_for_links', lambda *a, **k: [])
    monkeypatch.setattr(assembly._wikimapia_discovery, 'discover_photos', lambda *a: [])
    monkeypatch.setattr(assembly._photos_collection, 'description_photos_for_links', lambda *a, **k: photos)
    def search(*args, **kwargs):
        if blocked_search:
            release.wait(2)
        finished.set()
        return [], [], {'successful': 0, 'queries': []}
    monkeypatch.setattr(assembly._search_client, '_search_many', search)
    monkeypatch.setattr(assembly._search_ranking, '_enrich_search_results', lambda *a, **k: [])
    monkeypatch.setattr(assembly._search_queries, '_search_passes', lambda place: (['Рождествено'], []))
    monkeypatch.setattr(assembly._sources_evidence, 'wikipedia_photos_for_sources', lambda *a: [])
    monkeypatch.setattr(assembly._providers_urban3p, 'urban3p_photos_for_links', lambda *a: [])
    monkeypatch.setattr(assembly._photos_collection, 'site_photos_for_links', lambda *a, **k: [])
    try:
        events = list(report_events(lambda runtime: assembly.build_osint_report(
            'https://search', '', ROZHDESTVENO, runtime=runtime,
        ), runtime=ReportRuntime(seconds=0.15 if blocked_search else 2)))
        assert events[-1]['type'] == 'complete'
        snapshots = [event['report'] for event in events if 'report' in event]
        assert snapshots and all(report['photos'] == photos for report in snapshots)
        if blocked_search:
            assert snapshots[-1]['partial'] is True
    finally:
        release.set()
        assert finished.wait(1)


def test_wikimapia_rozhdestveno_namesake_photos_are_rejected(monkeypatch):
    url = 'https://wikimapia.org/17184089/ru/Усадьба-Рождествено'
    html = '''<html><head><title>Усадьба Рождествено</title>
        <meta property="place:location:latitude" content="59.3145295">
        <meta property="place:location:longitude" content="29.9528825">
        </head><body><h1>Усадьба Рождествено (Рождествено)</h1>
        <a href="https://photos.wikimapia.org/p/00/01/70/55/27_big.jpg">
        <img src="https://photos.wikimapia.org/p/00/01/70/55/27_75.jpg"></a></body></html>'''
    monkeypatch.setattr(_providers_generic, '_fetch_generic_html', lambda _: html)
    photos = _providers_generic.wikimapia_photos_for_links([{'url': url}])
    assert len(photos) == 1
    report = _reports_verification._refilter_report({'photos': photos}, ROZHDESTVENO)
    assert report['photos'] == []
    assert report['verification']['photos'][0]['status'] == 'rejected'
