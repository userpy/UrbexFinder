"""Public HTML only for RenRadar; normalized feeds are operator-approved exports."""
import asyncio
import json
import re
from datetime import datetime
from urllib.parse import urlparse
from urllib.robotparser import RobotFileParser
from xml.etree import ElementTree
from zoneinfo import ZoneInfo
from selectolax.parser import HTMLParser
from .records import Observation

USER_AGENT = 'UrbexFinder-Renovation/1.0'
MAX_BYTES = 20 * 1024 * 1024
MONTHS = ['января', 'февраля', 'марта', 'апреля', 'мая', 'июня', 'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря']
# Deliberately do not translate "В программе реновации" into "planned":
# membership alone does not establish whether resettlement has already started.
STATUSES = {
    'Запланировано расселение': ('planned', False),
    'Идёт расселение': ('in_progress', False),
    'Идет расселение': ('in_progress', False),
    'Идёт переселение': ('in_progress', False),
    'Дом расселён': ('completed', False),
    'Дом расселен': ('completed', False),
    'Расселён': ('completed', False),
    'Полностью расселён': ('completed', False),
    'Дом снесён': ('completed', True),
}


def parse_renradar(html, url):
    tree = HTMLParser(html)
    heading = tree.css_first('main h1')
    facts = {}
    for node in tree.css('.facts > div'):
        label, value = node.css_first('.fact__label'), node.css_first('.fact__value')
        if label and value:
            facts[label.text(strip=True)] = value.text(separator=' ', strip=True)
    if not heading or not {'Статус', 'Тип объекта'} <= facts.keys():
        raise ValueError('RenRadar page schema changed')
    if facts['Тип объекта'] != 'Дом в программе':
        return None
    if facts['Статус'] not in STATUSES:
        return None
    status, demolished = STATUSES[facts['Статус']]
    verified = re.fullmatch(r'(\d{1,2}) (\w+) (\d{4}) г\.', facts.get('Данные сверены', ''))
    if not verified or verified[2] not in MONTHS:
        raise ValueError('Missing source verification date')
    verified_at = datetime(int(verified[3]), MONTHS.index(verified[2]) + 1, int(verified[1]), tzinfo=ZoneInfo('Europe/Moscow'))
    main = tree.css_first('main')
    coordinates = re.search(r'Координаты дома:\s*([\d.]+)\s*,\s*([\d.]+)', main.text(separator=' ', strip=True))
    source_link = next((a.attributes['href'] for a in main.css('a[href]')
                        if urlparse(a.attributes['href']).hostname == 'fr.mos.ru'), None)
    if not source_link:
        raise ValueError('Missing primary source attribution')
    return Observation(source='renradar', source_id=url.rsplit('/', 1)[-1],
        address=heading.text(strip=True), district=facts.get('Округ', ''), area=facts.get('Район', ''),
        latitude=float(coordinates[1]) if coordinates else None,
        longitude=float(coordinates[2]) if coordinates else None,
        status=status, demolished=demolished, planned_period=facts.get('Сроки переселения'),
        source_url=url, original_url=source_link, coordinates_source_url=url if coordinates else None,
        evidence=facts['Статус'], source_verified_at=verified_at)


async def download(client, url):
    async with client.stream('GET', url) as response:
        response.raise_for_status()
        chunks, size = [], 0
        async for chunk in response.aiter_bytes():
            size += len(chunk)
            if size > MAX_BYTES:
                raise ValueError('Source exceeds the download size limit')
            chunks.append(chunk)
        return b''.join(chunks).decode('utf-8-sig')


class JsonFeed:
    name = 'verified_feed'

    def __init__(self, url):
        self.url = url

    async def collect(self, client):
        data = json.loads(await download(client, self.url))
        if not isinstance(data, dict) or data.get('version') != 1 or not isinstance(data.get('items'), list):
            raise ValueError('Expected version=1 and items array')
        if not 1 <= len(data['items']) <= 20000:
            raise ValueError('Empty or oversized source snapshot')
        return [Observation.model_validate(item) for item in data['items']], 0


class RenRadar:
    name = 'renradar'
    base = 'https://renradar.ru'

    def __init__(self, delay=1.1):
        self.delay = max(1.1, delay)

    async def collect(self, client):
        robots = RobotFileParser()
        robots.parse((await download(client, self.base + '/robots.txt')).splitlines())
        delay = max(self.delay, robots.crawl_delay(USER_AGENT) or 0)

        async def public_page(url):
            if urlparse(url).netloc != 'renradar.ru' or not robots.can_fetch(USER_AGENT, url):
                raise ValueError('Source URL is not allowed by robots.txt')
            await asyncio.sleep(delay)
            return await download(client, url)

        # Discover identities from the declared public sitemap, never by enumeration
        # or undocumented /api endpoints. Fail closed if its shape changes.
        sitemap = ElementTree.fromstring(await public_page(self.base + '/sitemap.xml'))
        if not sitemap.tag.endswith('urlset'):
            raise ValueError('RenRadar sitemap schema changed')
        urls = sorted({node.text for node in sitemap.iter() if node.tag.endswith('loc') and node.text
                       and re.fullmatch(r'https://renradar\.ru/dom/\d+', node.text)})
        if not 1 <= len(urls) <= 15000:
            raise ValueError('Empty or oversized house sitemap')
        records, skipped = [], 0
        for url in urls:
            record = parse_renradar(await public_page(url), url)
            if record is None:
                skipped += 1
            else:
                records.append(record)
        if not records:
            raise ValueError('No explicitly confirmed statuses in the source')
        return records, skipped
