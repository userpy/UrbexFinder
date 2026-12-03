"""Image relevance and junk filters shared by report construction."""

import infrastructure.osint.sources.filtering as _sources_filtering
import infrastructure.osint.sources.links as _sources_links
import re as _re
import urllib.parse as _urllib_parse


_IMAGE_JUNK_HOSTS = (
    'pinterest.', 'pinimg.', 'pin.it',
    'tenor.com', 'giphy.com', 'imgflip.com',
    'deviantart.com', 'artstation.com',
    'steamcommunity.com', 'steamstatic.com', 'store.steampowered.com',
    'roblox.com', 'rbxcdn.com',
    'fandom.com', 'wikia.com',
    # Classifieds / realty — flood generic names like «заброшенный коттедж».
    'avito.ru', 'avito.st', 'cian.ru', 'cdn-cian.ru', 'youla.ru',
    'domclick.ru', 'mirkvartir.ru', 'realty.', 'n1.ru', 'move.ru',
    'sob.ru', 'jcat.ru', 'restate.ru',
    # Wire / news agencies — drown place searches with geopolitics.
    'tass.ru', 'tass.com', 'ria.ru', 'rbc.ru', 'lenta.ru', 'interfax.',
    'gazeta.ru', 'kommersant.ru', 'iz.ru', 'vedomosti.ru', 'forbes.ru',
    'bbc.', 'reuters.', 'cnn.', 'unian.', 'eurointegration.', 'pravda.com',
    'meduza.io', 'currenttime.tv', 'svoboda.org', 'dw.com',
)
_IMAGE_JUNK_TERMS = (
    'backrooms', 'creepypasta', 'liminal space', 'liminalspace',
    'roblox', 'minecraft', 'fortnite', 'gmod', 'garry\'s mod',
    'half-life', 'half life', 'source engine', 'unreal engine',
    'horror game', 'indie game', 'gameplay', 'fan art', 'fanart',
    'wallpaper', 'i can see you', 'found footage game',
    'scp-', 'scp foundation', 'call of duty', 'resident evil',
    'как оформить', 'недостроенный дом', 'недострой',
    'продам', 'продаётся', 'продается', 'объявление', 'м/кв', 'м²',
    ' сот.', ' сот ', 'уч.', 'лот ',
    # News / unrelated hangars often drown «заброшенный ангар».
    'полыхает', 'пожарные', 'тушили', 'загоревш', 'горит ангар',
    'space shuttle', 'шаттл', 'байконур', 'космодром', 'бурран',
    # Active tourism / realty noise for «база отдыха …».
    'купить ', 'купитe ', 'продажа', 'продать', ' в москве', 'га и ',
    ' квт', 'термальн', 'топ 15', 'топ-15', 'топ 10', 'лучших баз',
    'лучшие базы', 'снять номер', 'бронирован', 'цена от', 'путевк',
    # Weapons / air-defense PR — drowns «войсковая часть» image search.
    'воздушно-космическ', 'воздушно космическ', 'систем воздушно',
    'производитель систем', 'алмаз-антей', 'алмаз антей',
    'зрк ', ' зрк', 'с-300', 'с-400', 'с-500', 'с 300', 'с 400',
    'пусковая установ', 'пусковых установ', 'пусковую установ',
    'зенитн', 'ракетн комплекс', 'ракетной комплекс', 'ракетный комплекс',
    'индия формирует', 'единую систему', 'пво на базе', 'триумф»',
    'фапси', 'день фапси', 'фсб день', 'день вкс',
    # Agency / geopolitics noise (ТАСС logo thumbnails, etc.).
    ' агентство тасс', 'агентства тасс', 'тасс виключ', 'тасс исключ',
    'ріа новин', 'риа новости', 'european association',
    'європейськ', 'европейск', 'асоціац', 'ассоциац',
    'информационн агент', 'інформаційн агент',
)


def _is_junk_photo(item: dict) -> bool:
    if _sources_filtering._is_generic_shelter_article(item):
        return True
    # MediaWiki interface graphics are not photographs of the object.
    for key in ('image_url', 'thumbnail_url'):
        path = _urllib_parse.unquote(_urllib_parse.urlparse(str(item.get(key) or '')).path).casefold()
        if _re.search(r'(?:^|/|\d+px-)(?:commons-logo|wikipedia-logo|disambig|ambox|question_book|question_book-new|dialog-warning|edit-clear)(?:[_.-]|$)', path):
            return True
    blob = ' '.join(
        str(item.get(key) or '')
        for key in ('title', 'source_url', 'image_url', 'thumbnail_url')
    ).casefold()
    if any(term in blob for term in _IMAGE_JUNK_TERMS):
        return True
    for url in (item.get('source_url'), item.get('image_url'), item.get('thumbnail_url')):
        host = _sources_filtering._host_of(str(url or ''))
        if host and any(junk in host or host.endswith(junk.rstrip('.')) for junk in _IMAGE_JUNK_HOSTS):
            return True
    return False


def _filter_photos(photos: list[dict], place: dict) -> list[dict]:
    description_urls = {
        item['url'].rstrip('/')
        for item in _sources_links.links_from_description(str(place.get('description') or ''))
    }
    return [
        photo for photo in photos
        if not _is_junk_photo(photo)
        and (
            ((photo.get('engine') in {'geocache', 'wikimapia'} or
              (photo.get('engine') == 'vk' and photo.get('scope') == 'album'))
             and str(photo.get('source_url') or '').rstrip('/') in description_urls)
            or _sources_filtering._matches_place(photo, place, ('title', 'source_url', 'image_url'))
        )
    ]
