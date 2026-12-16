# UrbexFinder

Проект для поиска и исследования мест: Telegram-бот и веб-приложение с картой,
общим каталогом, фотографиями, отзывами и маршрутами. Бот и сайт используют
единую базу PostgreSQL/PostGIS. Фоновый воркер загружает места из KMZ/KML и CSV
и обновляет поисковый индекс.

Администратор и модератор могут загрузить `.kml` на сайте: **Управление →
Импорт KML**, выбрать доступную категорию и нажать «Загрузить и опубликовать».
Все подходящие точки из файла публикуются в выбранной категории; названия папок
KML её не меняют. Сохраняются название, описание, координаты и адрес, если он есть.
Лимиты: 10 МБ и 5000 меток. Линии, полигоны и некорректные точки пропускаются;
итог показывает число добавленных и пропущенных записей. Повторы определяются
по точному названию и координатам с точностью до шести знаков, в том числе среди
существующих мест во всех категориях. Существующие места не изменяются.
Импорт и запись в журнал действий сохраняются одной транзакцией.
API: `POST /api/admin/places/import-kml`, multipart-поля `file` и `category_id`,
авторизация и CSRF-токен обязательны. Новые миграции для импорта не требуются.

## Технологический стек

| Компонент | Технологии | Назначение |
|---|---|---|
| Telegram-бот | Python 3.11 в Docker, aiogram 3 | Асинхронная обработка сообщений через long polling, поиск и просмотр мест, взаимодействие с пользователями. |
| Backend API | FastAPI, Uvicorn, Pydantic Settings | HTTP API веб-приложения и конфигурация серверной части. |
| Веб-интерфейс | Next.js, React, TypeScript, Tailwind CSS | Страницы каталога, личного кабинета и управления местами. |
| Карта | MapLibre GL | Отображение мест на интерактивной карте. |
| База данных | PostgreSQL 15, PostGIS | Общие данные пользователей, мест и географические координаты. |
| Доступ к БД и миграции | SQLAlchemy, asyncpg, Psycopg 3, psycopg2, Alembic | Асинхронный доступ бота и API к БД, версионирование схемы. Миграциями управляет API. |
| Поиск | Elasticsearch | Поиск мест по названию, описанию, категории и адресу. |
| OSINT-отчёт | SearXNG (XNG) | Подробный отчёт по месту из открытых источников (кнопка в карточке). |
| Семантическое ранжирование | BGE-M3, BGE-Reranker-v2-M3 | Локальная сортировка кандидатов OSINT; не заменяет географическую проверку источников. |
| Фотографии | MinIO, boto3 | S3-совместимое объектное хранилище фотографий для веб/API-части. |
| Фоновые задачи | RabbitMQ, Celery, Celery Beat | Импорт мест, удаление дубликатов, дополнение адресов и индексация; повторные попытки и dead-letter queue для неудачных задач. |
| Логирование | Loguru, Grafana Loki, Grafana | Логи сайта, бота и воркера, их сбор и просмотр. |
| Инфраструктура | Docker, Docker Compose, Poetry | Сборка, запуск сервисов и управление зависимостями бота. |
| Тестирование | pytest, pytest-asyncio, Node.js test runner, Playwright | Модульные, интеграционные и браузерные тесты. |

## Архитектура

Для OSINT-отчётов API запрашивает Bing, Wikipedia, Google и Яндекс;
для изображений — Bing Images, Google Images и Яндекс Картинки.
Google и Яндекс включены в `searxng/settings.yml`; список запрашиваемых
движков задаётся в `_engines_for()` в `api/infrastructure/osint/search/client.py`.
Доступность зависит от сети сервера: отдельные движки могут возвращать
отказ в доступе или таймаут, поэтому выдача может быть частичной.
Поиск выполняется в два прохода: сначала название с географией, основная группа
каталогов и отдельный запрос о принадлежности организации, затем, если подтверждено меньше трёх уникальных источников, — варианты
названия, другие каталоги и координаты. Для запроса, уже давшего результаты,
во втором проходе также проверяется вторая страница выдачи. Всего допускается
до семи текстовых запросов и трёх запросов изображений. Общий бюджет отчёта —
26 секунд, включая поиск, ранжирование, чтение страниц и галерей, работу с кэшем
и проверку региона. Ранжирование ограничено тремя секундами, проверка региона —
двумя; все этапы используют оставшееся время общего бюджета. В `search_diagnostics`
сохраняются причина расширения поиска, номер прохода (`pass`) и страницы (`pageno`)
для каждого запроса. При сбое второго прохода результаты первого сохраняются.

Запрос о принадлежности содержит название места, населённый пункт и регион
(при отсутствии адреса — доступные координаты), например:
«Какой организации принадлежал Пионерский лагерь Гайдаровец Пешки Московская область нынешний собственник».
В разделе отчёта «Названия/организации» показываются цитаты только из источников,
прошедших проверку привязки к месту. По явным формулировкам различаются собственность,
ведомственная принадлежность, управление/эксплуатация и аренда. Смешанные или
неясные формулировки остаются без уточнения типа связи. Период берётся из текста
цитаты; отметка «На момент публикации» не подтверждает актуального владельца.
Дата источника из поисковой выдачи сохраняется отдельно; если её нет, это явно
указывается. Вопросительные заголовки не считаются сведениями о принадлежности.
Для запуска нового запроса в уже сохранённом отчёте нажмите «Обновить отчёт».

Клиент запрашивает `Accept: application/x-ndjson` на прежнем адресе отчёта:
API передаёт сохранённый отчёт, найденные источники и готовые фотографии по мере
готовности, затем событие `complete` или `error`. Без этого заголовка возвращается
обычный JSON. При обновлении интерфейс оставляет прежние данные видимыми.
По истечении бюджета возвращается последний доступный результат с `partial=true`;
без готовых данных — ошибка таймаута. Начатые внешние запросы могут завершиться
позже, но не изменяют уже переданный результат. Частичные сохранённые отчёты
повторно проверяются через пять минут; ручное обновление доступно сразу.
Кандидаты дополнительно ранжируются локальными BGE-M3 и BGE-Reranker-v2-M3 в
сервисе `semantic`; адреса мест и результаты поиска не отправляются внешним
inference-провайдерам. При запуске модели загружаются из Hugging Face в папку
`./data/semantic_models`, версии зафиксированы в Compose-файлах. На CPU первая
загрузка и запуск моделей могут занять несколько минут. Если сервис недоступен,
API сохраняет исходный порядок поиска; допуск источника по-прежнему определяется
проверкой соответствия места и географии. После изменения настроек выполните
`docker compose restart searxng semantic api`.
HTTP-обработчики `semantic` асинхронные; загрузка моделей и расчёты выполняются
последовательно в отдельном потоке, поэтому ранжирование не блокирует `/health`.
Описание выполнения и тестов — в [semantic/README.md](semantic/README.md).
Сохранённые отчёты обновляются кнопкой «Обновить отчёт» в карточке места.
Mail.ru не подключён: в используемом SearXNG нет готового движка.

Код разделён на доменный слой, прикладные сценарии и адаптеры инфраструктуры.
Telegram-интерфейс находится в `bot`, HTTP API — в `api`, веб-интерфейс —
в `frontend`. Пакет `shared` содержит общие элементы каталога для бота и API.

Бот отправляет Celery-задачу стартовой синхронизации через RabbitMQ.
`worker` с двумя процессами выполняет импорт, индексацию, удаление фото из S3
и публикацию событий outbox из общей очереди `urbexfinder.tasks`. `celery-beat` ставит периодические задачи в очереди.
PostgreSQL хранит данные каталога,
Elasticsearch обеспечивает поиск, MinIO хранит фотографии. Перед запуском
бота и воркера одноразовые контейнеры применяют миграции БД и создают очереди.

## Запуск и конфигурация

Локальный сайт в Docker доступен по адресу `http://localhost:3100`.
Production Compose публикует frontend на порту 80 хоста.

Если Telegram-бот уже работает на сервере с тем же `TOKEN`, местный сервис `bot`
нужно оставить остановленным: два long-polling процесса получают
`TelegramConflictError`. Сайт, API, `worker` и `celery-beat` можно запускать локально
отдельно. Для одновременного запуска местного бота используйте токен другого бота.

В репозитории три файла Docker Compose и два файла настроек:

- `docker-compose.yml` — локальный сайт, Telegram-бот и их сервисы.
- `docker-compose.prod.yml` — самостоятельный production-стек, без монтирования исходников.
- `docker-compose.test.yml` — изолированные тесты API, бота, браузера и миграций.
- `.env` — локальные настройки всех компонентов и секреты (не входит в Git).
- `.env.example` — единый шаблон; копировать только при первом запуске, не поверх заполненного `.env`.

Локальный Compose подключает исходники `api`, `bot` и общего пакета
`shared/urbex_shared` с хоста. Изменения общего пакета доступны после перезапуска
сервиса без пересборки образов. При изменении зависимостей, а также для production,
нужна пересборка через `docker compose up -d --build` с соответствующим Compose-файлом.

API, миграции и инициализация хранилища читают общий `.env` через `env_file`.
Бот и `worker` также получают настройки приложения через `env_file`.
В локальном Compose `environment` дополнительно задаёт `PYTHONPATH=/shared`
для импорта общего пакета с хоста. API, бот и worker напрямую читают общие
`URBEX_ELASTICSEARCH_URL/USER/PASSWORD` из `.env`.
У `web` остаются только две явно передаваемые переменные: `API_INTERNAL_URL`
из `.env` (`http://api:8000`, обращение напрямую к сервису в Docker-сети)
и `EXPORT_PUBLIC_ORIGIN` из адреса сайта.
Полный `.env` с серверными секретами в контейнер `web` не передаётся.
Адреса БД, MinIO, SearXNG и semantic задаются в нём; имена `db`, `minio`,
`searxng`, `semantic` относятся к Docker-сети. `URBEX_DATABASE_URL` собирается
из `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`; Telegram-токен может ссылаться
на `TOKEN`, а ключ VK задаётся напрямую в `URBEX_VK_ACCESS_TOKEN`.
Production Compose переопределяет только режим
`production`, Secure cookie и Origin из `URBEX_PROD_ORIGIN`.
После изменения `.env` пересоздайте нужные контейнеры через `docker compose up -d`
(например, `docker compose up -d --no-deps api`); обычный `restart` окружение не обновляет.
Для этих сервисов путь `env_file` указан явно: `./.env`; один лишь `--env-file`
не переключает файл окружения контейнера. Переменные shell для прямой передачи
в контейнер также нужно явно указать через `environment` или `docker compose run -e`.

```bash
# Сайт и бот полностью в Docker
sudo bash scripts/prepare-data-dirs.sh local
docker compose up -d --build
# API в Docker, frontend с горячей перезагрузкой
docker compose up -d --build api
API_INTERNAL_URL=http://127.0.0.1:58000 npm --prefix frontend run dev
# Production: задайте URBEX_PROD_ORIGIN и production-пароли в .env
sudo bash scripts/prepare-data-dirs.sh prod
docker compose -f docker-compose.prod.yml up -d --build
```

Подготовка окружения, команды проверок и очистка тестовых контейнеров описаны
в разделе [«Тесты»](#тесты).

Сайт и бот используют один сервис PostgreSQL/PostGIS `db`, одну базу и общие `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` из `.env`. Постоянные данные хранятся в `./data/pg_data`. Миграциями управляет только API. Frontend npm-скрипты читают только `API_INTERNAL_URL` и `NEXT_PUBLIC_MAP_STYLE_URL`.

Структура проекта
-----------------

- `api/` - FastAPI-приложение, миграции общей БД и тесты API.
- `api/infrastructure/db/` - ORM-модели и вспомогательные запросы к БД.
- `api/infrastructure/repository/` - реализация репозитория SQLAlchemy.
- `api/infrastructure/search/` - Elasticsearch и семантическое ранжирование.
- `api/infrastructure/storage/` - S3, обработка изображений и кеш галерей.
- `api/infrastructure/security/` - адаптер авторизации и хеширование паролей.
- `api/infrastructure/integrations/` - Telegram и геокодирование.
- `api/infrastructure/osint/` - сбор, разбор и проверка внешних источников.
- `frontend/` - веб-приложение на Next.js и браузерные тесты.
- `shared/` - общий Python-пакет каталога для API и бота.
- `bot/domain/` - доменные вспомогательные функции.
- `bot/infrastructure/models/` - модели SQLAlchemy ORM.
- `bot/application/` - прикладные фоновые операции и интерфейсы их зависимостей.
- `bot/bootstrap/` - сборка зависимостей фоновых операций и CLI импорта CSV.
- `bot/presentation/` - адаптеры фреймворка: handlers, middleware, filters.
- `bot/infrastructure/` - интеграции: БД, логирование, внешние сервисы.
- `bot/main.py` - точка входа.
- `bot/geo_data/` - KMZ/KML- и CSV-источники для наполнения мест.
- `docker-compose.yml` - полный локальный стек сайта, бота и инфраструктуры.

OSINT разделён по ответственности внутри `api/infrastructure/osint/`:

| Каталог / файл | Назначение |
|---|---|
| `service.py` | Публичные функции построения, чтения и кеширования отчёта; точка входа для API. |
| `report_runtime.py`, `limits.py` | Общий бюджет времени, прогресс выполнения и лимиты результатов. |
| `search/` | Генерация запросов, SearXNG, кеш поиска, каталоги и ранжирование кандидатов. |
| `sources/` | Профиль места, ссылки из описания, разбор страниц, доказательства, проверка принадлежности и фильтрация источников. |
| `photos/` | Объединение галерей разных источников, фильтрация фотографий и кеш галереи источников. |
| `providers/` | Instagram, VK, Urban3P, Wikimapia, Яндекс Карты, Дзен, Swalker, YouTube, Rutube и обработчик остальных веб-страниц. |
| `reports/` | Сборка, повторная проверка, оценки, диагностика, сохранение отчёта и работа с ранее сохранёнными результатами. |

`reports/assembly.py` управляет двумя проходами поиска и сборкой нового отчёта;
`reports/cache.py` — обновлением сохранённых результатов и восстановлением галерей;
`reports/repository.py` — SQL-запросами к `web_osint_reports`.
Внутренние модули импортируют зависимости напрямую, не через `service.py`.
Интеграции с сайтами добавляются в `providers/`, а общие правила отбора — в
`sources/` и `photos/`. Это разделение модулей не меняет формат API, NDJSON-прогресс,
таймауты или способ запуска: OSINT по-прежнему выполняется внутри процесса API.

Требования
----------
- Python 3.10+
- Poetry (для локальной разработки)
- Docker и Docker Compose (для полного стека)
- Node.js 22 и npm (для локального фронтенда и браузерных тестов; версия как в `frontend/Dockerfile`)

Переменные окружения
--------------------
Создайте файл `.env` в корне репозитория. Полный пример есть в `.env.example`.

Обязательные переменные приложения:
- `TOKEN` - токен Telegram-бота.
- `ADMIN_NAME` - имя администратора.
- `ADMIN_ID` - Telegram ID администратора.
- `KMZ_PATH` - путь к KMZ-файлу с местами.
- `CSV_PATH` - путь к CSV-файлу с адресами мест.
- `SEED_PLACES` - запуск первичного сидинга мест (`True`/`False`).
- `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `POSTGRES_HOST`, `POSTGRES_PORT`.
- `URBEX_ELASTICSEARCH_URL`, `URBEX_ELASTICSEARCH_USER`, `URBEX_ELASTICSEARCH_PASSWORD`.
- `RABBITMQ_USER`, `RABBITMQ_PASSWORD`, `RABBITMQ_HOST`, `RABBITMQ_PORT`.

Celery использует RabbitMQ как брокер:

- durable direct exchange: `urbexfinder`;
- единая рабочая очередь и binding/routing key: `urbexfinder.tasks`;
- все задачи (импорт, индексация, фото, outbox и тестовая команда) идут в эту очередь;
- dead-letter exchange/queue: `bot.commands.dead.exchange` / `bot.commands.dead`;
- `RABBITMQ_MAX_RETRY_ATTEMPTS` — число повторов задачи (по умолчанию 3);
- `RABBITMQ_RETRY_DELAY_MS` — задержка повтора (по умолчанию 5000 мс);
- `RABBITMQ_CONNECTION_MAX_ATTEMPTS` — лимит повторов подключения/публикации;
- `RABBITMQ_CONNECTION_RETRY_DELAY_MS` — начальная задержка повторов публикации
  и объявления очередей; затем задержка растёт до 5 секунд;
- `CELERY_PHOTO_OUTBOX_INTERVAL_SECONDS` — период опроса outbox (по умолчанию 5 с);
- `CELERY_CATALOG_SYNC_INTERVAL_SECONDS` — период индексации (по умолчанию 5000 с,
  сохранён прежний фактический интервал);
- `celery-topology` создаёт очереди и DLQ до запуска бота, worker и Beat;
- `ENQUEUE_PLACES_SYNC_ON_STARTUP` включает задачу импорта/индексации при старте бота.

Celery публикует persistent JSON-задачи с publisher confirms и `mandatory=True`:
ошибка маршрутизации не позволяет удалить событие из outbox. Workers используют
поздний ACK и prefetch multiplier=1 (до двух неподтверждённых обычных задач
при concurrency=2). Ошибки выполнения повторяются; `ValueError`/`TypeError`
и исчерпание попыток приводят к Reject и отправке в DLQ средствами RabbitMQ.
При невозможности опубликовать повтор исходная задача возвращается в очередь.
Результаты задач не сохраняются в отдельный backend; диагностика доступна в логах
и DLQ. Доставка допускает повторное выполнение. Потеря процесса worker возвращает
неподтверждённую задачу в очередь; такие аварийные доставки не ограничиваются
счётчиком обычных retries.

`worker` запускается с concurrency=2: два процесса читают одну очередь и каждый
умеет выполнять любой тип задачи. Если оба процесса заняты, остальные задачи ждут.
PostgreSQL advisory lock сериализует импорт и полную индексацию, в том числе
между этими двумя процессами.
Для одного расписания запускайте только один `celery-beat`. Планировщик добавляет
задачи после истечения интервала; импорт при старте бота выполняется отдельно.
Просроченные периодические задачи пропускаются, чтобы не накапливать старые опросы.
RabbitMQ хранит данные в `./data/rabbit_mq_data`.

### Переход на общую очередь Celery

Текущая схема: exchange `urbexfinder` → очередь `urbexfinder.tasks` → сервис
`worker` с двумя процессами. Задачи сохраняют прежние имена `places.*`.

Перед заменой Compose-файла остановите бот, прежние workers и Beat средствами
старой конфигурации. Это могут быть `places-worker`, `photos-worker`, `celery-beat`;
в версии до Celery достаточно остановить `bot` и `places-worker`. RabbitMQ и БД
оставьте запущенными. После получения нового кода выполните из корня репозитория:

```bash
docker compose build bot worker celery-beat celery-topology
docker compose run --rm --no-deps celery-topology
docker compose run --rm --no-deps worker python -m infrastructure.messaging.migrate_legacy
docker compose up -d bot worker celery-beat
```

Для production во всех командах добавьте `-f docker-compose.prod.yml` после
`docker compose`. Перенос читает сначала `bot.commands.retry`, затем `bot.commands`,
`bot.celery.places` и `bot.celery.photos`. Отсутствующие очереди пропускаются.
Старые JSON-команды преобразуются в Celery; существующие Celery-сообщения
перепубликуются в общую очередь с сохранением тела, ID, retries, ETA и срока действия.
Старое сообщение подтверждается только после подтверждения новой публикации брокером.
При сбое исходное сообщение остаётся в очереди; повторный запуск допустим, но при
аварии между публикацией и ACK возможен дубль. Неизвестная задача останавливает
перенос и остаётся в исходной очереди для разбора. DLQ скрипт не переотправляет,
старые очереди автоматически не удаляет.

Дополнительно:
- `TG_CHANNEL_ID` - ID Telegram-канала.
- `GF_SECURITY_ADMIN_USER`, `GF_SECURITY_ADMIN_PASSWORD` - учётные данные Grafana.

Примечания:
- Для Docker путь `KMZ_PATH` должен быть внутри контейнера,
  например: `geo_data/Покинутые_индустриальные_объекты.kmz`.
- При первом запуске не забудьте включить сидирование мест:
  установите `SEED_PLACES=True` в `.env`, чтобы бот загрузил места из KMZ.
- `docker-compose.yml` использует `.env` для конфигурации Postgres и Grafana.
- Elasticsearch в обычном и production Compose запускается с включенной security,
  пользователь `elastic`. Задайте непустой `URBEX_ELASTICSEARCH_PASSWORD` в `.env`
  (замените пример из `.env.example` своим случайным паролем). Этот же пароль
  используют API, бот, worker и healthcheck. При пустом значении Compose выдаст ошибку.
  После изменения настроек пересоздайте контейнеры:
  `docker compose up -d elasticsearch api bot worker`
  (для production добавьте `-f docker-compose.prod.yml` после `docker compose`).
  Если пароль пользователя `elastic` уже был установлен в существующем томе,
  смените его через API Elasticsearch или `elasticsearch-reset-password`, затем
  обновите `.env`: изменение переменной само по себе сохранённый пароль не меняет.
  Изолированный тестовый Elasticsearch по-прежнему запускается без авторизации.

Быстрый старт (Docker)
----------------------
1. Создайте `.env` в корне репозитория.
   Для первого запуска установите `SEED_PLACES=True`, чтобы загрузить места из KMZ.
2. Создайте локальную папку данных Loki для bind-mount:
   `mkdir -p loki_data`
3. Соберите и запустите сервисы:
   `docker compose up --build`
   Одноразовый сервис `migrations` дождётся готовности PostgreSQL и применит
   миграции API до запуска бота и worker.
4. Сервисы будут доступны:
   - Бот в сервисе `bot`.
   - Celery worker: сервис `worker`, два процесса для общей очереди.
   - Планировщик периодических задач: `celery-beat`.
   - RabbitMQ AMQP: `localhost:5672`, Management UI: `localhost:15672`.
   - Postgres: `localhost:5432`.
   - Elasticsearch: `http://elasticsearch:9200` внутри Docker (порт на хост не публикуется).
   - Grafana: `localhost:3000`.
   - Loki: `localhost:3110`.

Запуск только бота и фоновых задач (Docker)
------------------------------------------
```bash
docker compose up -d --build bot worker celery-beat
docker compose logs -f bot worker celery-beat
```

Compose также запустит зависимости: PostgreSQL, миграции, RabbitMQ,
`celery-topology`, Elasticsearch и Loki. Для удаления S3-фото должен быть доступен
endpoint из `URBEX_S3_ENDPOINT` (например, отдельно запущенный MinIO).
Для импорта задайте `SEED_PLACES=True`, `ENQUEUE_PLACES_SYNC_ON_STARTUP=True`
и `SEED_PLACES_SOURCE=kmz`, `csv` или `both`.

Контейнеры Docker Compose
----------------------------
Compose формирует имена контейнеров из имени проекта и сервиса (`urbexfinder-<service>-1`). Следующие сервисы бота запускаются по умолчанию; сервисы сайта описаны в `URBEXFINDER.md`.

| Контейнер (сервис) | Что делает |
|---|---|
| `web` | Next.js сайт. HTTP-запросы и ошибки приложения отправляются в Loki с меткой `job="urbex_web"`; query string не записывается, токены экспорта маскируются. |
| `bot` | Основной долгоживущий процесс Telegram-бота. Запускает `python main.py`, получает обновления Telegram через long polling, обрабатывает команды, читает и изменяет данные в PostgreSQL, ищет места через Elasticsearch и отправляет логи в Loki. При включённом `ENQUEUE_PLACES_SYNC_ON_STARTUP` публикует в RabbitMQ команду синхронизации мест. |
| `worker` | Celery worker с concurrency=2 для общей очереди `urbexfinder.tasks`: импорт, индексация, удаление S3-фото и публикация outbox. |
| `celery-beat` | Единственный планировщик периодической индексации и отправки photo outbox. |
| `migrations` | Одноразовый контейнер: после готовности PostgreSQL выполняет `python -m bootstrap.migrate` и завершается. `bot` и `worker` запускаются только после его успешного завершения. |
| `celery-topology` | Одноразовый контейнер: создаёт exchange `urbexfinder`, рабочую очередь `urbexfinder.tasks` и DLQ. Бот, worker и Beat ждут его успешного завершения. |
| `db` | PostgreSQL 15 — основное хранилище данных бота: пользователей, ролей, мест и ресурсов. Healthcheck не даёт зависимым сервисам стартовать до готовности БД. В локальном Compose порт `5432` опубликован на хост. |
| `elasticsearch` | Общий Elasticsearch 7.17.11 для бота и сайта. Единый индекс `urbex_places_v1`, данные в `./data/elasticsearch_data`. Доступ только внутри Docker. |
| `searxng` | Метапоисковик SearXNG (XNG) для OSINT-отчёта в карточке места. JSON API включён в `searxng/settings.yml`; доступ только из внутренней сети Docker. |
| `rabbitmq` (`rabbitmq`) | Брокер Celery для бота, worker и Beat. AMQP доступен на порту `5672`, web-панель управления — на `15672`. Очереди и сообщения хранятся в папке `./data/rabbit_mq_data`. |
| `loki` (`loki`) | Собирает и хранит логи приложения. Внутренний HTTP API `3100` доступен на хосте как `3110`; данные хранятся в локальной папке `./data/loki_data`. |
| `grafana` (`grafana`) | Web-интерфейс для запроса и визуализации логов из Loki. Открывается на `http://localhost:3000`, а настройки, подключённые источники и dashboards хранятся в папке `./data/grafana_data`. |

Чтобы увидеть логи сайта в Grafana Explore, выберите источник Loki и выполните
запрос `{job="urbex_web"}`. Запросы с ответами 5xx и ошибки приложения имеют
уровень `ERROR`.

Сервисы общаются по внутренней сети `telegram_bot2_default`, используя имена
сервисов (`db`, `rabbitmq`, `elasticsearch`, `loki`) как DNS-имена. Это не
контейнер: сеть создаётся `docker compose up` и удаляется
`docker compose down`. Число контейнеров зависит от активных профилей.

`docker compose down`, включая вариант с `-v`, не удаляет данные bind mounts
в общей папке `./data/`. Локальная и production-конфигурации используют
одни данные и одно имя проекта Docker — `urbexfinder`.

Папки с постоянными данными
--------------------------
Все постоянные именованные тома заменены на bind mounts. Пути считаются от
каталога Compose-файла. Перед первым запуском подготовьте права доступа:

```bash
sudo bash scripts/prepare-data-dirs.sh local
# Для production:
sudo bash scripts/prepare-data-dirs.sh prod
```

Скрипт создаёт только отсутствующие папки и задаёт владельцев для Elasticsearch,
моделей, Grafana и логов бота. Существующие данные и права не меняет.
Локальная и production-конфигурации используют одни папки сервисов прямо
в `data/`. Это два режима одного Compose-проекта `urbexfinder`: переключение
Compose-файла пересоздаёт нужные контейнеры с теми же данными. Не запускайте
эти конфигурации под разными именами проекта (`-p`): PostgreSQL и другие
хранилища не должны одновременно открывать одни файлы из двух контейнеров.
Тесты изолированы в `data/test/<имя Compose-проекта>/`. Содержимое `data/` исключено из Git и
Docker build context; только `data/.gitkeep` хранится в Git.

| Данные | Общая папка для local и production |
| --- | --- |
| PostgreSQL | `./data/pg_data` |
| Elasticsearch | `./data/elasticsearch_data` |
| MinIO | `./data/minio_data` |
| Кэш SearXNG | `./data/searxng_cache` |
| Модели | `./data/semantic_models` |
| RabbitMQ | `./data/rabbit_mq_data` |
| Grafana | `./data/grafana_data` |
| Loki | `./data/loki_data` |
| Логи бота | `./data/bot_logs` |

Тестовый Compose тоже использует bind mounts: `pg_data`, `bot_pg_data`,
`compat_pg_data`, `elasticsearch_data`, `minio_data` и `bot_logs` внутри
`data/test/${COMPOSE_PROJECT_NAME}/`. Обычные тесты используют проект
`urbexfinder-tests`, браузерные — `urbexfinder-e2e`, поэтому данные не пересекаются.
Смена имени проекта через `docker compose -p ...` выбирает отдельную папку.

**При переходе с именованных томов сначала перенесите данные.** Новые папки
не получают содержимое старых томов автоматически. Остановите все контейнеры,
использующие исходные тома, включая другие Compose-проекты, если том общий.
Копируйте данные с сохранением владельцев и прав только в пустые папки,
например для локального PostgreSQL (Docker на этом же компьютере):

```bash
docker compose stop
sudo bash scripts/prepare-data-dirs.sh local
source_dir=$(docker volume inspect urbexfinder_urbex_pg --format '{{.Mountpoint}}')
sudo cp -a "$source_dir/." ./data/pg_data/
```

Аналогично перенесите остальные используемые тома. Выберите один исходный
набор данных — локальный или production. Не копируйте обе базы в одну папку;
для объединения разных баз нужен отдельный логический импорт. Прежние
production-данные при переходе к общей папке сохранены в `backups/`.

| Общая папка в `data/` | Старый локальный том | Старый production-том |
| --- | --- | --- |
| `pg_data` | `urbexfinder_urbex_pg` | `urbexfinder-prod_urbex_pg` |
| `elasticsearch_data` | `urbexfinder_urbex_search` | `urbexfinder-prod_urbex_search` |
| `minio_data` | `urbexfinder_urbex_photos` | `urbexfinder-prod_urbex_photos` |
| `semantic_models` | `urbexfinder_urbex_semantic_models` | `urbexfinder-prod_urbex_semantic_models` |
| `rabbit_mq_data` | `telegram_bot2_rabbitmq_data` | `telegram-bot-prod_rabbitmq_data` |
| `grafana_data` | `telegram_bot2_grafana_data` | `telegram-bot-prod_grafana_data` |
| `loki_data` | Прежняя папка `./loki_data` | `telegram-bot-prod_loki_data` |
| `bot_logs` | Прежняя папка `./bot/logs` | `telegram-bot-prod_bot_logs` |

Кэш SearXNG ранее мог храниться в анонимном томе; его имя можно найти через
`docker inspect` старого контейнера в разделе `Mounts`.

Для RabbitMQ при переносе также сохраните прежнее имя узла и hostname:
задайте в `.env` общую переменную `URBEX_RABBITMQ_HOSTNAME` равной hostname
контейнера, из которого перенесены данные. Для новой установки значение
по умолчанию — `rabbitmq`.
Данные Mnesia привязаны к имени узла, и простого копирования при его изменении
недостаточно. Старые тома сохраняйте до проверки данных после запуска.

Простой запуск в production
---------------------------
Production-конфигурация находится в `docker-compose.prod.yml`. Она не
монтирует исходный код внутрь контейнеров, сохраняет постоянные данные в папках
`./data/`, общих с локальной конфигурацией, и не публикует порты PostgreSQL,
Elasticsearch, RabbitMQ AMQP и Loki. Оба Compose-файла используют один проект
`urbexfinder`; это альтернативные режимы запуска одного стека.

1. Заполните `.env` production-значениями и смените все стандартные пароли.
2. Подготовьте папки: `sudo bash scripts/prepare-data-dirs.sh prod`.
   Соберите и запустите стек:
   `docker compose -f docker-compose.prod.yml up -d --build`
3. Проверьте состояние:
   `docker compose -f docker-compose.prod.yml ps`
4. Посмотрите логи приложения:
   `docker compose -f docker-compose.prod.yml logs -f bot worker celery-beat`

Grafana (`3000`) и RabbitMQ Management (`15672`) слушают только
`127.0.0.1` сервера. Для доступа с рабочего компьютера используйте SSH-туннель
или настройте отдельный HTTPS reverse proxy с авторизацией.

Локальный запуск (Poetry)
-------------------------
1. Установите зависимости:
   `cd bot`
   `poetry install`
   Для первого запуска установите `SEED_PLACES=True` в `.env`, чтобы загрузить места из KMZ.
2. Примените миграции БД:
   `docker compose run --rm migrations`
3. Подготовьте очереди:
   `poetry run python -m infrastructure.messaging.celery_topology`
4. Запустите бота:
   `poetry run python main.py`
5. В отдельных терминалах запустите worker и планировщик:

   ```bash
   poetry run celery -A infrastructure.messaging.celery_app:app worker -l INFO -c 2 -Q urbexfinder.tasks -n urbexfinder@%h
   poetry run celery -A infrastructure.messaging.celery_app:app beat -l INFO --schedule=/tmp/urbex-celerybeat-schedule
   ```

Тесты
-----
Команды ниже выполняются из корня репозитория. Для API, бота и E2E нужен
запущенный Docker с Compose; для фронтенда — Node.js 22 и npm.

### Подготовка фронтенда

```bash
npm --prefix frontend ci
(cd frontend && npx playwright install --with-deps chromium)
```

Установка Chromium нужна для браузерных тестов. Модульным тестам, проверке типов
и линтеру достаточно npm-зависимостей; Docker и запущенный сайт для них не нужны.

### Команды проверок

Перед первым запуском подготовьте права доступа для обоих тестовых проектов:

```bash
sudo bash scripts/prepare-data-dirs.sh test
sudo bash scripts/prepare-data-dirs.sh test urbexfinder-e2e
```

Для другого имени проекта передайте его вторым аргументом скрипта.

| Проверка | Команда из корня репозитория |
|---|---|
| API: pytest с БД, Elasticsearch и S3 | `docker compose -f docker-compose.test.yml run --build --rm tests` |
| Бот: полный набор pytest | `docker compose -f docker-compose.test.yml run --build --rm bot-tests` |
| Совместимость схемы БД | `docker compose -f docker-compose.test.yml run --build --rm verify` |
| Фронтенд: модульные, затем E2E | `npm --prefix frontend test` |
| Только модульные тесты фронтенда | `npm --prefix frontend run test:unit` |
| Только браузерные тесты | `npm --prefix frontend run test:e2e` |
| Проверка TypeScript | `npm --prefix frontend run typecheck` |
| ESLint, включая запрет предупреждений | `npm --prefix frontend run lint` |

Node.js запускает `frontend/tests/*.test.mjs`, Playwright — только
`frontend/tests/*.spec.ts`. Проверка геолокации находится в
`frontend/tests/map-location.spec.ts` и запускается вместе с E2E.

Браузерный runner `frontend/scripts/run-e2e.mjs` поднимает отдельный Compose-проект
`urbexfinder-e2e`, применяет миграции, загружает тестовые данные и собирает Next.js.
Playwright запускает сайт на `http://localhost:3101`, API доступен на
`http://127.0.0.1:58001`; оба порта должны быть свободны. После прогона runner
удаляет контейнеры своего окружения, в том числе при ошибке тестов;
данные в `data/test/urbexfinder-e2e/` сохраняются. При уже собранных Docker-образах
можно использовать `URBEX_E2E_NO_BUILD=1 npm --prefix frontend run test:e2e`:
это пропускает сборку образов, но сборка Next.js выполняется заново.

E2E охватывают регистрацию, модерацию мест, карту и геолокацию, OSINT-отчёты,
галереи, маршруты и отправку ссылок. Сценарии `urbex.spec.ts` используют реальные
API, БД и хранилище для мест и маршрутов, а внешние тайлы карты, геокодирование
и Telegram SDK подменяют. Отдельные тесты отчётов и галерей используют фиксированные
ответы API, чтобы воспроизводить ошибки, задержки и частичные результаты.
При падении Playwright сохраняет снимки экрана и трассировку в
`frontend/test-results/`.

### Изоляция и очистка

API-тесты используют профиль `api`, браузерные — `e2e`, бот — `bot`,
совместимость миграций — `compat`. При `run` профиль выбранного сервиса
активируется автоматически. Проект `urbexfinder-tests` использует постоянные
папки в `data/test/urbexfinder-tests/`; рабочий `.env` не передаётся тестовым
контейнерам, production-данные к ним не подключаются. После API-тестов, тестов бота и миграций
сервисы-зависимости остаются запущенными до очистки:

```bash
docker compose -f docker-compose.test.yml --profile '*' down --volumes --remove-orphans
# Если браузерный runner был принудительно прерван до автоматической очистки:
docker compose -p urbexfinder-e2e -f docker-compose.test.yml --profile e2e down --volumes
```

`down --volumes` не удаляет файлы bind mounts. Для полностью чистого прогона
после остановки соответствующего проекта удалите только его папку, например
`sudo rm -rf -- ./data/test/urbexfinder-tests`, и снова выполните
`sudo bash scripts/prepare-data-dirs.sh test`. Для E2E используйте папку
`data/test/urbexfinder-e2e` и соответствующий аргумент скрипта. Это удаляет
только выбранные тестовые данные; рабочие каталоги не затрагиваются.

Для локальных unit-тестов бота:

```bash
cd bot
poetry install --with dev
poetry run pytest tests/unit
# Покрытие полного набора, с настроенным тестовым окружением:
poetry run pytest --cov=. --cov-report=term-missing
```

### Последний проверенный результат

На 5 декабря 2026 года: **637 API-тестов, 14 модульных тестов фронтенда
и 50 браузерных тестов прошли**. TypeScript и ESLint завершились без ошибок.
Тесты бота и совместимости миграций в этот прогон не входили.

Локальный запуск API (Poetry)
----------------------------
Локальная установка и запуск API (Python 3.13–3.14):

```bash
cd api
poetry install --with dev
poetry run uvicorn bootstrap.main:app --reload
```

Poetry также устанавливает локальный пакет `../shared`. Зависимости API фиксируются в
`api/poetry.lock`; после изменения зависимостей обновляйте его командой `poetry lock`.
Тесты запускаются через `poetry run python -m pytest` с настроенным изолированным
тестовым окружением (БД и Elasticsearch), либо через существующий Docker Compose.

HTTP-обработчики, прикладные сервисы и репозиторий API работают через `async/await`.
Каждый запрос получает отдельную SQLAlchemy `AsyncSession`; транзакция завершается
до отправки ответа и откатывается при ошибке или отмене запроса. Для запросов
используется асинхронный Psycopg 3. Существующий `URBEX_DATABASE_URL` с
`postgresql+psycopg2://` менять не нужно: драйвер подставляется при создании
асинхронного движка. Миграции и фоновые OSINT/поисковые задачи сохраняют отдельный
синхронный движок.

Синхронные интеграции (S3, Elasticsearch, Telegram, геокодер, OSINT), обработка
изображений и Argon2 выполняются вне цикла событий в пуле потоков. Это сохраняет
отзывчивость API, но не делает сами сторонние SDK асинхронными. Потоковые ответы
OSINT читают синхронный генератор через пул потоков Starlette.

Миграции базы данных (API)
--------------------------
Единственный владелец миграций — API. Все ревизии находятся в `api/migrations/versions`, включая исторические ревизии бота. Сервис `migrations` использует образ API и команду `python -m bootstrap.migrate`. Бот, worker и API ждут его успешного завершения.

```bash
docker compose run --rm migrations
# Новая ревизия создаётся только в API, изменения схемы задаются явно:
docker compose run --rm --no-deps migrations alembic revision -m "описание изменений"
```

История сайта продолжена после исторической цепочки бота. Старая `alembic_version` сохраняется как архивный маркер, активная версия — `web_alembic_version`. Миграция старой базы бота подхватывает её ревизию без повторного создания таблиц. Повторный запуск безопасен; параллельные запуски сериализуются блокировкой PostgreSQL.

Сервис `migrations` обновляет единственную базу через `URBEX_DATABASE_URL`, который Compose формирует из общих `POSTGRES_*`. Бот подключается к той же базе. Отдельного подключения для чтения рейтингов больше нет.

Локально из `api/`: `poetry run python -m bootstrap.migrate`; передайте `URBEX_DATABASE_URL` через окружение. Автоматический откат общей схемы не предусмотрен: используйте резервную копию и проверенный план восстановления.

Elasticsearch читает настройки из `.env`:
- `URBEX_ELASTICSEARCH_URL` (например: `http://elasticsearch:9200`)
- `URBEX_ELASTICSEARCH_USER` (например: `elastic`)
- `URBEX_ELASTICSEARCH_PASSWORD`

Экспорт адресов в CSV
---------------------
Для выгрузки колонок `lat,lon,full_address` используйте скрипт:
- `bash scripts/export_lat_lon_full_address.sh`

С указанием имени файла:
- `bash scripts/export_lat_lon_full_address.sh lat_lon_full_address.csv`

Экспорт всех мест в CSV
----------------------
Запустите `bash scripts/export_places.sh` при работающем сервисе `db` в Docker Compose.
Скрипт выгружает все строки и столбцы таблицы `places`, включая скрытые места и
записи без координат, в `places.csv` в корне проекта. Формат: UTF-8, разделитель
запятая, первая строка содержит названия столбцов, сортировка по `id`.

Другой путь можно передать аргументом: `bash scripts/export_places.sh /tmp/places.csv`.
Относительные пути считаются от корня проекта. Существующий файл заменяется
только после успешной выгрузки. Настройки подключения берутся из контейнера `db`.

Скачивание Geocaching в places CSV
---------------------------------
Из корня проекта запустите:

```bash
python3 scripts/import_geocaching.py
```

Скрипт скачивает все места, возвращаемые публичной картой geocaching.su для всего
мира, и создаёт `geocaching_places.csv` в текущей директории. Авторизация не нужна.
Требуются Python 3 и `curl`. Другой путь: `python3 scripts/import_geocaching.py -o /tmp/places.csv`.
Выгружаются название, координаты, тип и ссылка на карточку в `description`.
Полные описания и адреса публичная карта не возвращает. Полнота ограничена ответом
сайта: это не выгрузка его внутренней базы данных.

Также можно преобразовать ранее скачанный GPX с описаниями:

```bash
python3 scripts/import_geocaching.py caches.gpx geocaching_places.csv
```

Для локального GPX достаточно Python 3. Пути считаются от текущей
директории. Скрипт создаёт CSV в UTF-8 с полями таблицы `places`, кроме `id`
(при вставке его должна назначать база). Название и описания берутся из расширения
`cache`, если оно есть, иначе из стандартных полей GPX. Ссылка сохраняется в описании,
`category` равна `geocaching`, рейтинги и счётчик жалоб — нулю, адрес пустой.
Координаты округляются до шести знаков. При неверных координатах или пустой выгрузке
скрипт завершается с ошибкой, сохраняя прежний выходной файл.

Скрипт не записывает места в БД и не запускает индексацию.
Передать полученный CSV существующему обновлению
адресов нельзя: оно обрабатывает только `lat,lon,full_address` и не создаёт места.

Импорт CSV в таблицу places
--------------------------
Запустите при работающем сервисе `db` в Docker Compose:

```bash
python3 scripts/import_places.py
```

Выберите номер CSV из корня проекта или `bot/geo_data`, либо введите путь к другому
файлу. Можно сразу передать путь:

```bash
python3 scripts/import_places.py geocaching_places.csv
```

Для production явно укажите Compose-файл. Обе конфигурации используют
общую PostgreSQL в `data/pg_data`, поэтому импорт виден в обоих режимах. При `SEED_PLACES=False` стартовая задача также
не импортирует места. Разовая загрузка каталога и обновление поиска сайта:

```bash
docker compose -f docker-compose.prod.yml up -d db
python3 scripts/import_places.py -f docker-compose.prod.yml bot/geo_data/places.csv
docker compose -f docker-compose.prod.yml up -d api web
docker compose -f docker-compose.prod.yml exec api python -m bootstrap.cli reindex-search
```

Если используете автоматический CSV-импорт через бота, после обновления кода
пересоберите образы: `docker compose -f docker-compose.prod.yml up -d --build bot worker celery-beat celery-topology`.

CSV должен быть в UTF-8 (BOM допустим), с разделителем-запятой и заголовками
`name,latitude,longitude`. Дополнительные поля: `description,type,category,full_address`.
Колонки `id`, рейтингов и жалоб игнорируются: ID назначает база, статистика новых
мест начинается с нуля. Координаты обязательны и округляются до шести знаков.
При совпадении координат с существующим местом строка пропускается; среди повторов
в самом CSV используется первая строка. Существующие места не обновляются.

Весь файл проверяется до записи. Вставка выполняется одной транзакцией; при ошибке
БД изменения откатываются. В результате выводятся `csv_rows`, `inserted`, `skipped`.
Проверка без записи: `python3 scripts/import_places.py geocaching_places.csv --check`.
Скрипт меняет только PostgreSQL; для поиска новых мест через Elasticsearch потребуется
штатная переиндексация проекта.

Операционные заметки
--------------------
- Логи пишутся в `bot/logs/`.
- При старте бот:
  - публикует в RabbitMQ команду `places.bootstrap.requested`;
  - `worker` загружает места из KMZ;
  - worker обновляет адреса и переиндексирует Elasticsearch;
  - Celery worker отправляет ACK после успешной обработки задачи.
- Перед reverse geocoding бот пытается восстановить отсутствующие `full_address`
  из `bot/geo_data/lat_lon_full_address.csv` по координатам `lat/lon`.

## Импорт мест из CSV

Поддерживается `bot/geo_data/places.csv` в UTF-8 (в том числе BOM), с разделителем `,` или `;`. Обязательные колонки: `name,latitude,longitude` (также поддерживаются `lat,lon`). Дополнительные: `description,type,category,full_address` (или `address`). Числа с десятичной запятой должны быть корректно заключены в кавычки либо использовать `;` как разделитель.

В `.env` и `.env.example` добавлены `PLACES_CSV_PATH=geo_data/places.csv` и `SEED_PLACES_SOURCE=kmz|csv|both`. `SEED_PLACES=True` включает импорт при стартовой задаче бота; `both` сначала обрабатывает KMZ, затем CSV. После изменения настроек пересоздайте бота и worker: `docker compose up -d bot worker`. По умолчанию автоматическое заполнение остаётся выключенным. `CSV_PATH` — прежний файл дополнения адресов, это отдельная настройка.

Явный запуск CSV-импорта независимо от `SEED_PLACES`:

```bash
# Проверка без добавления мест
docker compose exec worker python -m bootstrap.import_places_csv --dry-run
# Импорт настроенного файла
docker compose exec worker python -m bootstrap.import_places_csv
# Другой файл внутри контейнера
docker compose exec worker python -m bootstrap.import_places_csv --path geo_data/another.csv
```

Совпадения координат с точностью 6 знаков пропускаются, включая дубликаты внутри CSV. Существующие карточки не перезаписываются. ID из файла, оценки, жалобы и состояния публикации не импортируются; новые ID создаёт база. Новые записи из CSV сразу получают статус `published` и доступны в поиске сайта и бота после обновления индексов. Ошибка в любой строке отменяет весь импорт; сначала исправьте указанную строку и повторите. В CSV-режиме нет автоматических запросов внешнего геокодера.

Новые места из KMZ и из `scripts/import_places.py` также публикуются сразу.
Места, добавленные через сайт, получают `pending` и проходят модерацию.
Повторный импорт не меняет статус существующих мест.

### Регистрация и вход через Telegram

На странице входа и регистрации доступна кнопка «Войти / зарегистрироваться через Telegram».
Сайт показывает одноразовый код и ссылку на бота. Пользователь нажимает «Старт»,
сверяет код и подтверждает вход в личном чате. После возвращения в тот же браузер
вход завершается автоматически. При первом входе создаётся обычный пользователь,
при следующих используется тот же Telegram ID. Аккаунты с email (включая администратора)
автоматически не объединяются с Telegram-аккаунтами.

`URBEX_TELEGRAM_BOT_USERNAME` в `.env` — имя бота без `@`; `TOKEN` — его серверный токен.
API и бот должны работать с общей базой `urbex_catalog`; перед запуском применяется
миграция `web_005`. Ссылка действует 5 минут, подтверждается только получившим её
Telegram-пользователем и завершается только браузером, создавшим запрос.
Токен бота не передаётся на сайт. Публичный HTTPS callback для этого способа не нужен.

При открытии сайта как Telegram Mini App вход выполняется автоматически: официальный
скрипт Telegram передаёт `initData` в API, API проверяет подпись токеном бота и выдаёт
обычную веб-сессию. Настройте URL Mini App в BotFather на публичный HTTPS-адрес сайта.
Для обмена Mini App используется `URBEX_TELEGRAM_BOT_TOKEN`; вход опирается на тот же
Telegram ID, поэтому повторный вход возвращает существующую учётную запись.

Ошибка «Недопустимый источник запроса» означает, что Origin запроса не совпал
с настройкой API. Для локального сайта задайте `URBEX_ORIGIN=http://localhost:3100`
и `URBEX_SECURE_COOKIE=false`, открывайте именно этот адрес: `127.0.0.1`
или другой порт имеют другой Origin. Для production задайте в `URBEX_PROD_ORIGIN`
публичный HTTPS-адрес сайта или Mini App, например `https://app.example.com`.
Адрес должен содержать протокол, без пути и параметров.
API убирает завершающий `/` у настройки и отклоняет
некорректный адрес при запуске. После смены адреса туннеля обновите также URL
в BotFather. Изменения `.env` требуют пересоздания контейнера API, простой
`restart` не обновляет его окружение.

Карточка места показывает отзывы из Telegram; формы отзыва, оценки и загрузки фото
на сайте временно скрыты. Кнопка «Добавить в маршрутный лист» сразу добавляет место в активный маршрут.
Если активного листа нет, он создаётся автоматически с текущей датой. Повторное
нажатие не создаёт дубликат места.
При сохранении новых точек маршрута они также добавляются в избранное в той же
транзакции. Удаление точки или маршрута не удаляет ранее сохранённое избранное.

Бот, worker и API используют один Elasticsearch и один индекс `urbex_places_v1`
(`URBEX_ELASTICSEARCH_INDEX`). Compose задаёт всем URL из
`URBEX_ELASTICSEARCH_URL` и авторизацию из `URBEX_ELASTICSEARCH_USER/PASSWORD`.
После полной переиндексации worker удаляет устаревший индекс `places`.
Старый том `telegram_bot2_es_data` после объединения сохранён для отката,
но действующие сервисы его не используют.

Маршрутный лист создаётся кнопкой «+ Новый маршрут» с названием по текущей дате.
Дата создания сохраняется сервером автоматически. В списке можно удалить лист
или отметить его активным; у пользователя может быть только один активный лист.
Снятие галочки оставляет список без активного маршрута. Дата поездки редактируется
отдельно и не меняет дату создания.

### Публичная ссылка на маршрут

Кнопка «Поделиться маршрутом» использует ссылку `/routes/share?token=…` для
просмотра маршрута без редактирования. Ссылка готовится при открытии маршрута;
при переключении между маршрутами интерфейс ожидает ссылку выбранного листа.
В обычном браузере кнопка копирует ссылку, в Mini App использует доступный
механизм отправки Telegram или системное меню.

Если автоматическое копирование недоступно, отправка через Telegram завершилась
ошибкой или отменена в диалоге подготовленного сообщения Telegram Desktop,
появляется поле «Ссылка на маршрут» для ручного копирования. После открытия
Telegram через обычную ссылку это поле также остаётся доступным: подтверждение
отправки от такого перехода не приходит.

### Отправка маршрута через сервер Next.js

Кнопка «В Telegram» вызывает `POST /api/itineraries/{id}/telegram` — серверный
Route Handler Next.js. Он обращается к FastAPI по `API_INTERNAL_URL`
(в Docker — `http://api:8000`) и передаёт исходный Origin, cookie сессии и
CSRF-токен. FastAPI проверяет источник, сессию и владельца маршрута и отправляет
сообщения в Telegram. Токен бота остаётся в API; автоматического повтора отправки
при сетевой ошибке нет, чтобы избежать дубликатов.

Публичный адрес сайта по-прежнему должен совпадать с `URBEX_ORIGIN` для локального
стека или `URBEX_PROD_ORIGIN` для production. Внутренний адрес `http://api:8000`
не является публичным Origin. После изменения обработчика пересоберите web:
`docker compose up -d --build --no-deps web` (для production добавьте
`-f docker-compose.prod.yml` после `compose`).

Проверки обработчика: `cd frontend && node --test tests/telegram-handler.test.mjs`.

### Проверка принадлежности OSINT-источников

Отчёт проходит единую проверку `sources/identity.py`: `verify_source` / `verify_report`
при построении и при чтении сохранённого результата. Решение имеет статус
`accepted`, `unconfirmed` или `rejected`, причины и версию правил. В JSON-поле
`verification` сохраняются исходные кандидаты, поэтому смена правил или описания
объекта пересчитывает решения, а не доверяет старому статусу. Оценка охраны и
состояния использует только принятые источники.

При повторной проверке служебные поля результата (`verification_status`,
`verified`, `verification_reason`, `evidence`) не считаются исходными доказательствами.
Это сохраняет стабильность кандидатов в кэше при неизменных данных.

Подтверждением служат исходная ссылка/идентификатор, полный адрес с типом,
точные координаты вместе с названием и типом либо несколько отличительных
признаков названия вместе с местоположением и типом. Другой адрес, номер,
регион или несовместимый тип блокирует принятие. Совпадение города и общего
названия недостаточно. Для координат сейчас используются консервативные
пороги: до 100 м как один из положительных признаков и более 1,5 км как
противоречие. Это не определяет границы больших территорий: неоднозначные
случаи остаются неподтверждёнными.

Явно указанные районы и округа сравниваются отдельно от областей и населённых
пунктов. При несовпадении района в карточке и адресе основного объекта страницы
источник остаётся `unconfirmed`, даже если название совпало. Для номерных
учреждений совпадение обозначения, например «СПТУ-23», учитывается вместе
с совместимым типом и координатами в пределах 100 м; одного номера недостаточно.

В оценке охраны сообщения о камерах или ограничениях доступа не противоречат
сообщениям о действующей охране. Достаточно весомые противоположные сведения
о наличии и отсутствии охраны оставляют итоговую оценку неопределённой.

Общий `PlaceProfile` в `api/infrastructure/osint/sources/profile.py` строится из
карточки без сетевых запросов. Он содержит исходное и альтернативные названия,
тип, адрес, населённый пункт, регион, координаты, номера объекта и переданные
ссылки из описания. Его используют генератор запросов, проверка источников,
приоритизация чтения страниц, семантическое ранжирование и поиск галерей
Яндекса/Wikimapia. Поля `aliases`, `alternative_names` и `alternate_names`
объединяются с удалением повторов; поддерживаются списки, JSON-массивы и строки
с разделителями `;`/переносами строк. Это внутренний профиль имеющихся данных,
отдельная таблица и новые поля публичного API для него не требуются.

Географический суффикс названия отделяется только при подтверждении адресом
карточки. Явно заданные альтернативные названия участвуют в сопоставлении,
но не отменяют противоречия исходному номеру, типу, адресу или координатам.
Сокращённые названия и варианты из описания служат только поисковыми запросами.
Профиль не меняет исходную карточку; сохранённые кандидаты перепроверяются
по её актуальным данным, а кэш поиска Wikimapia учитывает изменения профиля.

`sources/evidence.py` проверяет страницы пакетами по четыре: если подтверждённых
источников меньше трёх, берётся следующий пакет. На оба прохода поиска выделено
до 12 уникальных страниц и 8 секунд суммарного ожидания проверки, в пределах
общего бюджета поиска. После таймаута готовые результаты возвращаются сразу;
уже начатые запросы могут завершиться позже и обновить только кэш.
Список каталогов общий с генератором запросов (`search/scopes.py`), включая
варианты доменов с `www`; ограничения путей для Яндекс Карт и сообщества Pikabu
сохраняются. Загрузки используют ограничения размера и кэш, запрещают переходы
на произвольные домены и автоматические редиректы. Из структурированных данных берётся
только основной объект страницы, а не организация-издатель или соседние объекты.
Неизвестные форматы и недоступные страницы не подтверждают источник автоматически.
Сейчас это консервативный разбор, а не универсальное распознавание всех адресов.

### Диагностика и оценка качества поиска

Поле `pipeline_diagnostics` в JSON и потоковых снимках отчёта показывает:

- `retrieval`: число корректно разобранных текстовых/графических результатов,
  уникальных источников и повторов по каноническому URL, отобранных кандидатов
  и источников, не прошедших отбор, а также время каждого поискового прохода.
- `pages`: число поставленных на проверку страниц, найденные данные идентификации,
  пустые результаты, ошибки, таймауты и отмены. Для завершённых проверок доступны
  время, использование кэша, HTTP-статус и ошибка загрузки, если они известны.
  Обращение к кэшу тоже считается проверкой, но не новой HTTP-загрузкой.
- `verification`: подтверждённые, отклонённые и неподтверждённые источники/фото,
  частоты причин и число выбранных источников, не попавших в итоговую проверку.
  Здесь учитываются также ссылки из описания и галерей, поэтому этот счётчик
  может отличаться от числа результатов текстового поиска.
- `request`: длительность текущего запроса и отдельных этапов — ранжирования,
  загрузки галерей, проверки региона. У сохранённого отчёта исходные показатели
  поиска сохраняются; отсутствующая историческая статистика не заменяется нулями.

Для повторяемой проверки добавлены `api/evaluation/osint_cases.json` и команда:

```bash
cd api
poetry run python -m bootstrap.evaluate_osint --output /tmp/osint-current.json
poetry run python -m bootstrap.evaluate_osint --baseline evaluation/baseline-replay.json --output /tmp/osint-comparison.json
```

Набор содержит **32 контрольных сценария из существующих тестов**, с указанием
исходного теста для каждого случая. Ожидания перенесены из утверждений тестов,
включая те, с которыми текущий код расходится. Это не 32 независимо проверенных
реальных объекта: в примерах есть искусственные URL и варианты одного объекта.
По умолчанию команда проверяет сохранённых кандидатов без сети (`mode=replay`);
её время отражает только проверку правил, а не скорость интернет-поиска.
Исходный прогон сохранён в `api/evaluation/baseline-replay.json`: 9 ожидаемых
подтверждений, 1 лишнее подтверждение и 4 пропуска относительно разметки тестов
(precision 90%, recall 69,2%). Эти значения не оценивают качество на всём каталоге.

Результат содержит precision по размеченным подтверждениям, полноту по ожидаемым
источникам, согласие статусов, ложные подтверждения, пропуски, ошибки и медиану/p95
времени. Неразмеченные подтверждённые ссылки учитываются отдельно, не объявляются
ошибочными; `judged_fraction` показывает долю результата, покрытую разметкой.
Метрики без знаменателя равны `null`. Расхождения с тестовыми ожиданиями требуют
разбора, а не автоматического изменения разметки.

Для живого поиска подготовьте набор с проверенными реальными URL и
`live_ready: true`, настройте `URBEX_SEARXNG_URL` и выполните:

```bash
poetry run python -m bootstrap.evaluate_osint /path/to/labeled-cases.json --live --output /tmp/osint-live.json
```

Формат случая: `id`, `place`, список `labels` с `url` и статусом
`accepted`/`rejected`/`unconfirmed`; для replay нужен также `report` с кандидатами
и данными страниц. Живой режим не записывает отчёты в БД. Сравнение с baseline
разрешено только для одинакового набора, режима и смысла измеряемого времени.
В live измеряется сбор данных отчёта без HTTP-интерфейса и БД; сравнивать время
следует на одной машине и при сопоставимом состоянии кэшей.

Фото общего поиска остаются кандидатами. В галерею проходят изображения из
принятых страниц/альбомов и прямые ссылки из описания; принадлежность галерее
проверяется отдельно от доступности файла. Причины исключения видны в разделе
«Не включены в отчёт». Проверка сама не загружает и не хранит копии фотографий.

Общий обработчик `page_parser.py` использует Selectolax для HTML и Extruct для
JSON-LD/Microdata. Он предпочитает блок статьи перед общим `main`, исключает
навигацию, комментарии и рекомендации, поддерживает `data-src`, `data-original`,
`data-lazy-src`, `srcset` и `picture`. Относительные ссылки разрешаются относительно
страницы. Из разметки берётся только единственный основной объект разрешённого
типа Place; произвольные `@graph`, издатели и списки объектов не используются.
Извлечённые данные по-прежнему проходят проверку принадлежности источника.
Специальные обработчики Яндекс Карт, VK и других площадок сохраняются.
Для повторного извлечения со старой страницы нужно обновить отчёт: пересчёт
сохранённых решений сам по себе не скачивает её HTML заново.

### Кэш внешних фотографий в S3

Галерея карточки и подробный отчёт используют общий поиск, проверку источников
и сохранённый OSINT-отчёт. Открытие галереи запускает поиск, если свежего отчёта
ещё нет; предварительно открывать отчёт не нужно. Wikimapia, Urban3P, Swalker,
VK, Instagram, Дзен, Яндекс Карты, YouTube, Rutube и поддерживаемые веб-страницы
обрабатываются для обоих экранов. Найденные ссылки Дзен и Яндекс Карт проходят
те же обработчики галерей, что и ссылки из описания. Обработчики источников
выполняются параллельно с ограничением времени; ошибка одного не отменяет
готовые результаты остальных. Фото проходят проверку привязки к объекту.
Для общего поиска нужен `URBEX_SEARXNG_URL`. Результат галереи кэшируется на
15 минут с фоновым обновлением; изменение сохранённого отчёта меняет ключ кэша.

Фото по ссылкам из описания загружаются до общего поиска и семантического
ранжирования, чтобы их таймаут не оставлял карточку без готовых фотографий.
В сохранённых отчётах недостающие галереи podmoskovnye.ru повторно проверяются
не чаще раза в пять минут. Для файлов этого источника соединение ожидается
до восьми секунд; при ошибке подключения выполняется одна повторная попытка.

Подробный OSINT-отчёт также проверяет ближайший объект на карте Wikimapia,
даже если обычная поисковая выдача не содержит его страницы. Проверка названия,
типа и координат остаётся обязательной; готовые фото передаются до завершения
текстового поиска. На этот этап выделено до четырёх секунд из общего бюджета.
Сохранённые отчёты без фото Wikimapia повторяют поиск по карте не чаще одного
раза в пять минут; найденная галерея сохраняется вместе с отчётом.

Для протяжённых объектов учитывается также контур территории из карты Wikimapia:
точка карточки может находиться внутри лагеря, но дальше 100 метров от его центра.
Так, для «Огонька» в Алексино (55.92987, 36.963688) центр объекта 6945798 удалён
на 139 метров. Галерея принимается при совпадении названия и типа и попадании
точки в настоящий контур, а не только в его ограничивающий прямоугольник.
Контур привязан к идентификатору источника и сохраняется для повторных проверок
отчёта; противоречащие адреса и координаты страницы не переопределяются.
Без контура прежний порог поиска в 100 метров сохраняется. Изменения требуют
обновления только API; миграция БД и пересборка фронтенда не нужны.

Подтверждённые фотографии OSINT-отчётов и галерей источников автоматически
копируются в существующий приватный S3 bucket (`URBEX_S3_*`). Фронтенд получает
`/api/source-images/{sha256}`, а API отдаёт JPEG из S3. Поля `source_url`, авторство
и остальные сведения сохраняются; исходные адреса доступны в `original_image_url`
и `original_thumbnail_url`. Исходный отчёт в БД не изменяется: повторная проверка
привязки объекта продолжает работать с оригинальными доказательствами.

Если сохранённая галерея устарела, `/api/places/{id}/source-photos` возвращает
доступные фото с `refreshing: true`. Открытая карточка повторяет запрос каждые
3 секунды до завершения фонового обновления (до 30 повторов), поэтому новые фото
Urban3P и других источников появляются без закрытия карточки. Текст Urban3P
извлекается из описания самого объекта; после проверки источника его начало
отображается в отчёте вместе со ссылкой.

Instagram: добавьте в описание объекта ссылку на отдельную публичную публикацию
`https://www.instagram.com/p/SHORTCODE/`. Поддерживаются также `/reel/` и `/tv/`
(для видео загружается обложка, а не видеофайл), ссылки `instagr.am` и параметры
расшаривания. При открытии галереи или обновлении OSINT-отчёта загрузчик извлекает
фото публикации и карусели из доступного HTML/JSON; в галерее и отчёте отображаются
значок Instagram и ссылка на оригинал. Фото проходят общую проверку привязки
к источнику и копируются в S3. Профили, Stories и закрытые публикации не поддерживаются.
Логин, cookies и токен не используются: если Instagram отвечает страницей входа,
ошибкой или ограничением запросов, фото этой публикации остаются недоступными,
а остальные источники продолжают работать. Успешная загрузка любой публичной
публикации не гарантируется; проверка автоматизирована на искусственных HTML/JSON-примерах,
без обращения к живому Instagram. Новых переменных окружения
и миграций БД нет. Для значка нужно доставить изменения фронтенда вместе с API.

Загрузка выполняется в фоне внутри API: до 3 одновременно и 48 ожидающих/активных
заданий. Повторные обращения объединяются по URL. Файлы хранятся под префиксом
`external-images/v1/`; после перезапуска API существующие файлы используются без
повторного скачивания. Незавершённые задания восстанавливаются при следующем
обращении к галерее. Ошибки повторяются при новом обращении после паузы 60 секунд.
Запрос изображения ожидает копирования до 1 секунды; при ошибке или ожидании
возвращается HTTP 503 с Retry-After и Cache-Control: no-store. Фронтенд показывает
заглушку и повторяет запрос каждые 3 секунды (до 30 повторов). Браузер никогда
не перенаправляется на внешний источник. Повторные запросы запускают серверную
попытку копирования после паузы 60 секунд. При заполненной очереди выдаётся
тот же внутренний URL, а задача запускается после освобождения места.

Копируются только адреса из точного списка `HOSTS` в
`api/infrastructure/storage/external_images.py` (в том числе Яндекс, Wikimapia,
Geocaching, Urban3P и Подмосковные усадьбы), а также разрешённых HTTPS-доменов CDN
VK и Instagram (`cdninstagram.com`, `fbcdn.net` и их поддомены).
Фотографии других источников не включаются в выдаваемую галерею,
пока их домены не добавлены в список. Ссылки на страницы источников сохраняются. Перенаправления при скачивании запрещены. Изображения ограничены 8 МБ,
проверяются Pillow, уменьшаются до 2400×2400 и сохраняются как JPEG без метаданных.
Публичный доступ к bucket не требуется. API должен иметь права Head/Get/PutObject
для указанного префикса; миграция БД и изменение фронтенда не нужны.

После доставки изменений на сервер: `docker compose up -d --build --no-deps api`.
Для production compose используйте соответствующий файл конфигурации.
