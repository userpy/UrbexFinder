"""Bounded extraction from publicly accessible Instagram publication pages."""
from html.parser import HTMLParser
import json
import re
from time import monotonic
from urllib.parse import urlparse

import httpx

HOSTS = frozenset({'instagram.com', 'www.instagram.com', 'm.instagram.com', 'instagr.am', 'www.instagr.am'})
IMAGE_DOMAINS = ('cdninstagram.com', 'fbcdn.net')


def post_url(value):
    try:
        parsed = urlparse(str(value or ''))
        if (parsed.scheme not in {'http', 'https'} or parsed.hostname not in HOSTS
                or parsed.username or parsed.password or parsed.port not in {None, 80, 443}):
            return None
        match = re.fullmatch(r'/(p|reel|tv)/([A-Za-z0-9_-]{1,64})/?', parsed.path)
        if match:
            return f'https://www.instagram.com/{match[1]}/{match[2]}/'
    except ValueError:
        pass
    return None


def image_url(value):
    try:
        parsed = urlparse(str(value or ''))
        if (parsed.scheme == 'https' and not parsed.username and not parsed.password
                and parsed.port in {None, 443} and parsed.path not in {'', '/'}
                and any(parsed.hostname == domain or (parsed.hostname or '').endswith('.' + domain)
                        for domain in IMAGE_DOMAINS)):
            return parsed.geturl()
    except ValueError:
        pass
    return None


class _Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta = {}
        self.scripts = []
        self.script = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == 'meta':
            self.meta.setdefault(attrs.get('property') or attrs.get('name'), attrs.get('content', ''))
        if tag == 'script' and attrs.get('type') in {'application/json', 'application/ld+json'}:
            self.script = []

    def handle_data(self, data):
        if self.script is not None:
            self.script.append(data)

    def handle_endtag(self, tag):
        if tag == 'script' and self.script is not None:
            self.scripts.append(''.join(self.script))
            self.script = None


def _media_nodes(value, code, depth=0):
    if depth > 30:
        return
    if isinstance(value, dict):
        if value.get('shortcode', value.get('code')) == code:
            yield value
            return  # Do not interpret related posts within this publication as its media.
        for child in value.values():
            yield from _media_nodes(child, code, depth + 1)
    elif isinstance(value, list):
        for child in value:
            yield from _media_nodes(child, code, depth + 1)


def parse_photos(html, url, limit=12):
    from infrastructure.osint.sources.identity import source_key

    source = post_url(url)
    if not source or limit <= 0:
        return []
    page = _Page()
    page.feed(html)
    code = source.rstrip('/').split('/')[-1]
    caption = ''
    images = []
    for script in page.scripts:
        try:
            data = json.loads(script)
        except (ValueError, RecursionError):
            continue
        for node in _media_nodes(data, code):
            edges = (node.get('edge_media_to_caption') or {}).get('edges') or []
            raw_caption = node.get('caption')
            caption = (raw_caption.get('text', '') if isinstance(raw_caption, dict)
                       else raw_caption if isinstance(raw_caption, str) else '')
            if not caption and edges:
                caption = str(edges[0].get('node', {}).get('text') or '')
            children = node.get('carousel_media') or [edge.get('node', {}) for edge in
                        (node.get('edge_sidecar_to_children') or {}).get('edges', [])] or [node]
            for child in children[:12]:
                if not isinstance(child, dict):
                    continue
                candidates = (child.get('image_versions2') or {}).get('candidates') or []
                image = image_url(child.get('display_url'))
                if not image:
                    valid = [item for item in candidates if isinstance(item, dict) and image_url(item.get('url'))]
                    image = image_url(valid[0]['url']) if valid else None
                if image:
                    images.append((image, bool(child.get('is_video') or child.get('media_type') == 2)))
    # OG is safe only when the page identifies this exact post (not login/profile).
    if post_url(page.meta.get('og:url')) == source:
        caption = caption or page.meta.get('og:description') or page.meta.get('og:title', '')
        if not images and (image := image_url(page.meta.get('og:image'))):
            images.append((image, bool(page.meta.get('og:video') or '/reel/' in source or '/tv/' in source)))
    key = source_key(source)
    photos = []
    seen = set()
    for image, video in images:
        if image in seen:
            continue
        seen.add(image)
        photos.append({
            'title': ('Превью видео · Instagram' if video else 'Фото · Instagram'),
            'image_url': image, 'thumbnail_url': image, 'source_url': source,
            'engine': 'instagram', 'attribution': 'Instagram', 'query': source,
            'gallery_scope': 'primary', 'gallery_source_key': key,
            'page_identity': {'source_key': key, 'title': caption[:1000]},
        })
        if len(photos) >= min(limit, 12):
            break
    return photos


def _fetch_html(url):
    try:
        with httpx.Client(timeout=httpx.Timeout(3, connect=2), follow_redirects=False,
                          headers={'User-Agent': 'Mozilla/5.0', 'Accept': 'text/html'}) as client:
            with client.stream('GET', url) as response:
                if response.status_code != 200 or 'text/html' not in response.headers.get('content-type', ''):
                    return ''
                body = bytearray()
                started = monotonic()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > 2_000_000 or monotonic() - started > 4:
                        return ''
                return body.decode('utf-8', errors='replace')
    except httpx.HTTPError:
        return ''


def instagram_photos_for_links(links, limit=12):
    photos, seen = [], set()
    for link in links:
        if len(photos) >= limit or len(seen) >= 2:
            break
        url = post_url(link.get('url'))
        if not url or url in seen:
            continue
        seen.add(url)
        try:
            photos.extend(parse_photos(_fetch_html(url), url, limit - len(photos)))
        except (ValueError, TypeError, AttributeError, RecursionError):
            # A changed upstream document must not break other photo sources.
            continue
    return photos
