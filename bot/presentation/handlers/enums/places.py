from enum import Enum

class Places(Enum):
    ABANDONED_PLACES = "🏭 Покинутые места"
    CANCEL_PLACES_VIEW = "↩️ Просмотр мест"
    DROP_SEARCH_MODE = "❌ Поиск"
    MESSAGE_ANSVER = "Заброшенные и покинутые места, Cписок мест:"
    LOCATION = {
        "text": "📍 Места рядом",
        "request_location": True
    }
    DROP_LOCATION = "❌ Геопозиция"
    MESSAGE_LOCATION = \
        "🌐 Геопозиция сохранена! Теперь расстояние до мест будет отображаться относительно вашего положения."

    MESSAGE_CANCEL = "Режим просмотра мест <b>отменён</b>❎"
    MESSAGE_VIEW_PLACES = "Введите название или описание места для поиска. Кнопки главного меню доступны ниже."
    MESSAGE_CANCEL_LOCATION = "Геолоцирование отменино ❎"
    MESSAGE_CANCEL_SEARCH = "Поиск мест отменён ❎"
    
