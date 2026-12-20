# Архитектура UrbexFinder

Схема текущей реализации по исходному коду и Docker Compose. Сайт и Telegram-бот
работают с общим каталогом в PostgreSQL/PostGIS. API и бот — отдельные приложения;
фоновые процессы используют код из `bot/`.

## Сервисы и данные

Стрелки обозначают обращения и передачу задач; ответы подразумеваются.
OSINT — внутренний модуль API, остальные блоки внутри Docker Compose — сервисы.

```mermaid
flowchart TB
    browser["Браузер<br/>React · MapLibre"]
    telegram["Telegram Bot API"]

    subgraph stack["Docker Compose"]
        web["web · Next.js<br/>Страницы, API-прокси, экспорт"]
        bot["bot · aiogram<br/>Telegram-обработчики"]
        subgraph backend["api · FastAPI"]
            api["HTTP API<br/>Каталог, пользователи, отзывы,<br/>фото, маршруты, модерация"]
            osint["Модуль OSINT<br/>Источники, проверка, история, отчёт"]
        end
        db[("PostgreSQL / PostGIS<br/>Общий каталог, аккаунты,<br/>маршруты, отчёты, outbox")]
        es[("Elasticsearch<br/>Поисковые индексы")]
        s3[("MinIO / S3<br/>Фотографии и кэш изображений")]
        beat["Celery Beat<br/>Периодические задания"]
        mq["RabbitMQ<br/>Очередь задач и dead-letter queue"]
        worker["Celery Worker<br/>Импорт, индексация,<br/>outbox, удаление фото"]
        search["SearXNG<br/>Метапоиск"]
        semantic["semantic<br/>BGE-M3 + BGE-Reranker"]
    end

    sources["Внешние поисковики,<br/>сайты и фотогалереи"]
    geocoder["Геокодер<br/>Координаты → адрес"]

    browser --> web
    web -->|"/api/*"| api
    bot <-->|"long polling / сообщения"| telegram
    api -->|"Маршруты, фото, интеграция"| telegram
    api --> db
    bot --> db
    api -->|"Поиск и синхронизация"| es
    bot -->|"Поиск"| es
    api --> s3
    bot -->|"Стартовая синхронизация"| mq
    beat --> mq
    mq --> worker
    worker -->|"Импорт и чтение outbox"| db
    worker -->|"Индексация"| es
    worker -->|"Удаление фото"| s3
    worker -->|"Публикация outbox"| mq
    api --> osint
    osint --> search
    search --> sources
    osint -->|"Чтение страниц и галерей"| sources
    osint -->|"Ранжирование кандидатов"| semantic
    osint -->|"Кэш отчётов"| db
    api --> geocoder

    classDef service fill:#e8f0fe,stroke:#4263eb,color:#172554
    classDef data fill:#e6fcf5,stroke:#099268,color:#064e3b
    classDef external fill:#fff4e6,stroke:#f08c00,color:#7c2d12
    class web,bot,api,osint,beat,mq,worker,search,semantic service
    class db,es,s3 data
    class browser,telegram,sources,geocoder external
```

PostgreSQL — источник истины о местах и их видимости. Elasticsearch возвращает
кандидатов поиска, а API применяет окончательные фильтры и пагинацию в БД.
API также обрабатывает поисковый outbox перед текстовым поиском.

События удаления фотографий записываются в БД вместе с изменениями данных.
Worker публикует сохранённые события в RabbitMQ и выполняет удаление в S3.
Celery Beat запускает периодическую синхронизацию каталога и публикацию outbox.
Стартовый импорт из KMZ/KML/CSV выполняется воркером; административный KML-импорт
с сайта выполняется непосредственно API.

OSINT собирается внутри API: SearXNG находит кандидатов, `semantic` ранжирует их,
а модуль OSINT читает источники и проверяет соответствие месту. Отчёты сохраняются
в PostgreSQL; изображения кэшируются через слой хранения API в MinIO.
Frontend получает прогресс и результаты потоком NDJSON либо обычным JSON.

## Организация кода

Схема показывает направление зависимостей слоёв. `bootstrap` собирает приложения
и подключает конкретные адаптеры к прикладным интерфейсам.

```mermaid
flowchart LR
    subgraph frontend["frontend/"]
        app["app<br/>Маршруты Next.js"] --> views["src/views<br/>Экраны"]
        views --> widgets["src/widgets<br/>Карта, карточка, формы"]
        widgets --> entities["src/entities<br/>Место, сессия"]
        entities --> fshared["src/shared<br/>HTTP-клиент, UI, утилиты"]
        views --> fshared
        widgets --> fshared
    end

    subgraph python["api/ и bot/ — каждый со своими слоями"]
        presentation["presentation<br/>HTTP / Telegram"] --> application["application<br/>Сценарии и порты"]
        application --> domain["domain<br/>Правила предметной области"]
        infra["infrastructure<br/>БД, поиск, S3, интеграции"] -->|"Реализует порты"| application
        bootstrap["bootstrap<br/>Сборка зависимостей"] --> presentation
        bootstrap --> application
        bootstrap --> infra
    end

    common["shared/urbex_shared<br/>Общие правила и схема каталога"]
    domain -->|"domain.py"| common
    infra -->|"catalog.py"| common
```

Это общая структура слоёв, а не полный граф импортов. В боте некоторые
presentation-модули напрямую используют инфраструктуру. Доменный и прикладной
слои ограничены архитектурными тестами; у API также проверяется presentation.
Общий Python-пакет `shared/urbex_shared` и `frontend/src/shared` независимы.

## Эксплуатация

```mermaid
flowchart LR
    web["Next.js"] -->|"Логи"| loki["Grafana Loki"]
    bot["Бот и фоновые процессы"] -->|"Loguru"| loki
    grafana["Grafana"] -->|"Запрос логов"| loki
    migrations["migrations<br/>Alembic из образа API"] --> db[("PostgreSQL / PostGIS")]
    storage["storage-init"] --> s3[("MinIO")]
    topology["celery-topology"] --> mq["RabbitMQ"]
```

Миграции, подготовка хранилища и создание очередей выполняются одноразовыми
контейнерами. Основные сервисы запускаются с зависимостями, описанными в Compose.

## Опорные файлы

- [Локальный стек](docker-compose.yml), [production-стек](docker-compose.prod.yml).
- [Проксирование Next.js](frontend/next.config.mjs), [HTTP-клиент](frontend/src/shared/api/index.ts).
- [Сборка API](api/bootstrap/main.py), [зависимости запроса](api/bootstrap/dependencies.py).
- [Запуск бота](bot/main.py), [сборка фоновых операций](bot/bootstrap/workers.py).
- [Задачи и расписание Celery](bot/infrastructure/messaging/celery_app.py).
- [Синхронизация поиска API](api/infrastructure/search/elasticsearch.py).
- [Общий пакет](shared/README.md), [семантическое ранжирование](semantic/README.md).
