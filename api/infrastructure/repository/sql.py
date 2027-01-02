from starlette.concurrency import run_in_threadpool
from urbex_shared.catalog import published_filter
from urbex_shared.domain import MIN_RATINGS_TO_REPORT_NONEXISTENT, can_report_nonexistent, hidden_by_reports
from decimal import Decimal
from datetime import datetime, time, timedelta, timezone
import json
from sqlalchemy.ext.asyncio import async_object_session
from sqlalchemy import select, func, delete, text, Numeric, bindparam, Integer, case, or_, insert, tuple_
from sqlalchemy.dialects.postgresql import ARRAY, insert as pg_insert
from domain.rules import DomainError
from infrastructure.db.locations import component_filter, resolve_locations
from infrastructure.db.models import MODELS, Place, Favorite, Category, Itinerary
from infrastructure.db.models import FeatureSetting
from infrastructure.renovation.models import RenovationSyncSettings, SyncState
from infrastructure.features import read_features


async def serialize(obj):
    values = {c.name: getattr(obj, c.name) for c in obj.__table__.columns}
    if isinstance(obj, Itinerary):
        values.pop('share_token', None)
    if isinstance(obj, Place) and obj.category_id:
        session = async_object_session(obj)
        category = await session.get(Category, obj.category_id) if session else None
        if category:
            values.update(category=category.name, category_icon=category.icon)
    return {key: float(value) if isinstance(value, Decimal) else value for key, value in values.items()}


class SqlRepository:
    def __init__(self, session, search=None):
        self.session = session
        self.text_search = search
        self._text_matches = {}

    async def features(self):
        return await read_features(self.session)

    async def set_feature(self, key, enabled):
        await self.session.execute(pg_insert(FeatureSetting).values(key=key, enabled=enabled)
                                  .on_conflict_do_update(index_elements=['key'], set_={'enabled': enabled}))

    async def renovation_sync_settings(self):
        settings = await self.session.get(RenovationSyncSettings, 1)
        last_started_at = await self.session.scalar(select(func.max(SyncState.last_attempt_at)))
        return {
            'interval_minutes': settings.interval_minutes if settings else 1440,
            'last_started_at': last_started_at,
        }

    async def set_renovation_sync_interval(self, interval_minutes):
        await self.session.execute(
            pg_insert(RenovationSyncSettings)
            .values(id=1, interval_minutes=interval_minutes)
            .on_conflict_do_update(
                index_elements=['id'], set_={'interval_minutes': interval_minutes}
            )
        )

    async def nonexistent_state(self, place_id, user_id=None):
        count = await self.session.scalar(text(
            'SELECT nonexistent_reports_count FROM places WHERE id=:place_id'
        ), {'place_id': place_id})
        reported, ratings_count = False, 0
        if user_id is not None:
            user = await self.get('users', user_id)
            column = 'user_id' if user['telegram_id'] is not None else 'web_user_id'
            author = user['telegram_id'] if user['telegram_id'] is not None else user_id
            params = dict(place_id=place_id, author=author)
            reported = bool(await self.session.scalar(text(f'''
                SELECT EXISTS(SELECT 1 FROM place_nonexistent_reports
                              WHERE place_id=:place_id AND {column}=:author)
            '''), params))
            ratings_count = await self.session.scalar(text(
                f'SELECT count(*) FROM place_ratings WHERE {column}=:author'
            ), params)
        return dict(count=count or 0, user_reported=reported,
                    can_report=user_id is not None and can_report_nonexistent(ratings_count),
                    ratings_count=ratings_count, min_ratings=MIN_RATINGS_TO_REPORT_NONEXISTENT,
                    hidden=hidden_by_reports(count or 0))

    async def set_nonexistent_report(self, place_id, user_id, enabled):
        user = await self.get('users', user_id)
        column = 'user_id' if user['telegram_id'] is not None else 'web_user_id'
        author = user['telegram_id'] if user['telegram_id'] is not None else user_id
        params = dict(place_id=place_id, author=author)
        # Match the bot's write order: report first, then atomic counter update.
        # A duplicate request must never change the shared counter twice.
        if enabled:
            changed = await self.session.scalar(text(f'''
                INSERT INTO place_nonexistent_reports (place_id, {column}) VALUES (:place_id, :author)
                ON CONFLICT (place_id, {column}) DO NOTHING RETURNING id
            '''), params)
        else:
            changed = await self.session.scalar(text(f'''
                DELETE FROM place_nonexistent_reports WHERE place_id=:place_id AND {column}=:author
                RETURNING id
            '''), params)
        if changed is not None:
            await self.session.execute(text('''
                UPDATE places SET nonexistent_reports_count=greatest(0, nonexistent_reports_count+:delta)
                WHERE id=:place_id
            '''), dict(place_id=place_id, delta=1 if enabled else -1))

    async def rating_state(self, place_id, user_id=None):
        row = (await self.session.execute(text('''
            SELECT coalesce(round(avg(score), 2), 0) AS rating_avg, count(*) AS rating_count
            FROM (
                SELECT score FROM place_ratings WHERE place_id=:place_id
                UNION ALL
                SELECT score FROM web_reviews WHERE place_id=:place_id AND status='published'
            ) ratings
        '''), {'place_id': place_id})).mappings().one()
        score = None
        if user_id is not None:
            score = await self.session.scalar(text('''
                SELECT r.score FROM place_ratings r JOIN web_users u ON u.id=:user_id
                WHERE r.place_id=:place_id AND (
                    (u.telegram_id IS NOT NULL AND r.user_id=u.telegram_id)
                    OR (u.telegram_id IS NULL AND r.web_user_id=u.id)
                )
            '''), {'place_id': place_id, 'user_id': user_id})
        return dict(rating_avg=float(row['rating_avg']), rating_count=row['rating_count'], user_rating=score)

    async def set_rating(self, place_id, user_id, score):
        # The same place lock is used by the bot, so its cached totals stay consistent.
        await self.get('places', place_id, lock=True)
        user = await self.get('users', user_id)
        column = 'user_id' if user['telegram_id'] is not None else 'web_user_id'
        author = user['telegram_id'] if user['telegram_id'] is not None else user_id
        params = dict(place_id=place_id, author=author, score=score)
        if score is None:
            await self.session.execute(text(
                f'DELETE FROM place_ratings WHERE place_id=:place_id AND {column}=:author'
            ), params)
        else:
            await self.session.execute(text(f'''
                INSERT INTO place_ratings (place_id, {column}, score) VALUES (:place_id, :author, :score)
                ON CONFLICT (place_id, {column}) DO UPDATE SET score=excluded.score
            '''), params)
        await self.session.execute(text('''
            UPDATE places SET rating_avg=stats.average, rating_count=stats.count,
                rating_score=CASE WHEN stats.count=0 THEN 0 ELSE
                    stats.count::numeric/(stats.count+10)*stats.average
                    + 10.0/(stats.count+10)*(SELECT avg(score) FROM place_ratings) END
            FROM (SELECT coalesce(avg(score),0) AS average, count(*) AS count
                  FROM place_ratings WHERE place_id=:place_id) stats
            WHERE places.id=:place_id
        '''), {'place_id': place_id})

    async def enqueue_event(self, routing_key, message):
        # The request commits this insert together with the photo update.
        await self.session.execute(text(
            "INSERT INTO photo_event_outbox (routing_key, payload) "
            "VALUES (:routing_key, CAST(:payload AS jsonb))"
        ), {'routing_key': routing_key, 'payload': json.dumps(message)})

    async def clear_active_itineraries(self, author_id):
        await self.session.execute(text('UPDATE web_itineraries SET active=false WHERE author_id=:id AND active'), {'id': author_id})
        self.session.expire_all()

    async def telegram_user(self, telegram_id, name, password_hash, username=None):
        await self.session.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('telegram_auth:' || CAST(:id AS text),0))"), {'id':telegram_id})
        users=(await self.list('users',{'telegram_id':telegram_id}))['items']
        profile = dict(name=name or 'Telegram', username=username or None)
        # Bot and website accounts keep the same Telegram identity, preserving roles.
        await self.session.execute(text('UPDATE users SET name=:name, username=:username WHERE user_id=:id'),
                                   dict(profile, id=telegram_id))
        if users:
            return await self.update('users', users[0]['id'], profile)
        return await self.add('users', dict(telegram_id=telegram_id, email=None,
            **profile, password_hash=password_hash, role='user'))

    async def get(self, kind, id, lock=False):
        if kind == 'reviews' and id < 0:
            row = (await self.session.execute(text("SELECT -id AS id,place_id,NULL::integer AS author_id,user_name AS author_name,text,NULL::integer AS score,status,reason,created_at,'telegram' AS source FROM place_reviews WHERE id=:id" + (' FOR UPDATE' if lock else '')), {'id':-id})).mappings().first()
            if row is None:raise DomainError('Отзыв не найден',404)
            return dict(row)
        if kind == 'photos' and id < 0:
            photo = (await self.session.execute(text("SELECT -id AS id, place_id, NULL::integer AS author_id, status, reason, file_id FROM place_photos WHERE id=:id"), {'id': -id})).mappings().first()
            if photo is None:
                raise DomainError('Фотография не найдена', 404)
            return dict(photo)
        model = MODELS[kind]
        q = select(model).where(model.id == id)
        if lock:
            q = q.with_for_update()
        obj = await self.session.scalar(q)
        if obj is None:
            raise DomainError('Объект не найден', 404)
        return await serialize(obj)

    async def itinerary_share_token(self, id):
        return await self.session.scalar(select(Itinerary.share_token).where(Itinerary.id == id))

    async def itinerary_by_share_token(self, token):
        obj = await self.session.scalar(select(Itinerary).where(Itinerary.share_token == token))
        return await serialize(obj) if obj is not None else None

    async def add(self, kind, values):
        if kind == "telegram_logins":
            await self.session.execute(text("DELETE FROM web_telegram_logins WHERE expires_at < now()"))
        obj = MODELS[kind](**values)
        self.session.add(obj)
        await self.session.flush()
        return await serialize(obj)

    async def import_places(self, values):
        # Serialize catalog uploads so simultaneous imports cannot create duplicates.
        # Keep the lock and inserts in the request transaction, including audit.
        await self.session.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('kml_import', 0))"))
        unique = {}
        for value in values:
            unique.setdefault((value['name'], value['latitude'], value['longitude']), value)
        existing = set((await self.session.execute(
            select(Place.name, Place.latitude, Place.longitude).where(
                tuple_(Place.name, Place.latitude, Place.longitude).in_(list(unique))
            )
        )).tuples().all())
        new_places = [v for key, v in unique.items() if key not in existing]
        if new_places:
            await self.session.execute(insert(Place), new_places)
        return len(new_places)

    async def resolve_import_categories(self, names):
        await self.session.execute(pg_insert(Category).values(
            [{'name': name} for name in sorted(set(names))]
        ).on_conflict_do_nothing(index_elements=['name']))
        rows = (await self.session.scalars(
            select(Category).where(Category.name.in_(names)).order_by(Category.name).with_for_update()
        )).all()
        for category in rows:
            if not category.active:
                raise DomainError(f'Категория «{category.name}» недоступна для импорта')
        return {category.name: {'id': category.id, 'name': category.name} for category in rows}

    async def update(self, kind, id, values):
        if kind == 'reviews' and id < 0:
            if not set(values) <= {'status','reason'}:raise ValueError('Unsupported review update')
            await self.session.execute(text('UPDATE place_reviews SET '+','.join(f'{k}=:{k}' for k in values)+' WHERE id=:id'),dict(values,id=-id))
            return await self.get(kind,id)
        if kind == 'photos' and id < 0:
            if not set(values) <= {'status', 'reason'}:
                raise ValueError('Unsupported Telegram photo update')
            assignments = ','.join(f'{key}=:{key}' for key in values)
            await self.session.execute(text('UPDATE place_photos SET '+assignments+' WHERE id=:photo_id'), dict(values, photo_id=-id))
            photo = await self.get(kind, id)
            photo.pop('file_id', None)
            return photo
        obj = await self.session.get(MODELS[kind], id)
        if obj is None:
            raise DomainError('Объект не найден', 404)
        for k, v in values.items():
            setattr(obj, k, v)
        await self.session.flush()
        return await serialize(obj)

    async def list(self, kind, filters, page=1):
        if kind == 'activity':
            params = {'offset': (page - 1) * 30}
            where = ''
            if day := filters.get('day'):
                zone = timezone(timedelta(minutes=-filters.get('tz_offset_minutes', 0)))
                params.update(
                    day_start=datetime.combine(day, time.min, tzinfo=zone).astimezone(timezone.utc),
                    day_end=datetime.combine(day + timedelta(days=1), time.min, tzinfo=zone).astimezone(timezone.utc),
                )
                where = ' WHERE a.created_at >= :day_start AND a.created_at < :day_end'
            total = await self.session.scalar(
                text('SELECT count(*) FROM web_user_activity a' + where),
                {key: value for key, value in params.items() if key != 'offset'},
            )
            rows = (await self.session.execute(text('''
                SELECT a.id, COALESCE(a.user_id, u.id, a.telegram_id) AS user_id,
                    CASE WHEN u.telegram_id IS NOT NULL THEN COALESCE(u.username, b.username)
                         WHEN u.id IS NOT NULL THEN u.email
                         WHEN b.id IS NOT NULL THEN b.username ELSE a.nickname END AS nickname,
                    COALESCE(u.telegram_id, a.telegram_id) AS telegram_id,
                    COALESCE(u.name, b.name, a.name) AS name, a.action, a.source, a.result, a.created_at
                FROM web_user_activity a
                LEFT JOIN web_users u ON u.id = a.user_id
                    OR (a.user_id IS NULL AND u.telegram_id = a.telegram_id)
                LEFT JOIN users b ON b.user_id = COALESCE(u.telegram_id, a.telegram_id)
                ''' + where + '''
                ORDER BY a.created_at DESC, a.id DESC
                LIMIT 30 OFFSET :offset
            '''), params)).mappings()
            return {'items': [dict(row) for row in rows], 'total': total, 'page': page}
        if kind == 'reviews':
            query = """SELECT id,place_id,author_id,NULL::text AS author_name,text,score,status,reason,created_at,'website' AS source FROM web_reviews
                UNION ALL SELECT -id,place_id,NULL::integer,user_name,text,NULL::integer,status,reason,created_at,'telegram' FROM place_reviews"""
            if not set(filters) <= {'place_id','author_id','status','source'}:raise ValueError('Unsupported review filter')
            where = ' AND '.join(f'{k}=:{k}' for k in filters) or 'true'
            where += " AND NOT (status='rejected' AND COALESCE(reason, '')='Удалено модератором')"
            params=dict(filters,offset=(page-1)*30)
            total=await self.session.scalar(text('SELECT count(*) FROM ('+query+') r WHERE '+where),params)
            rows=(await self.session.execute(text('SELECT * FROM ('+query+') r WHERE '+where+' ORDER BY created_at DESC,id DESC LIMIT 30 OFFSET :offset'),params)).mappings()
            return {'items':[dict(r) for r in rows],'total':total,'page':page}
        if kind == 'photos':
            query = """SELECT id, place_id, author_id, status, reason, created_at FROM web_photos
                UNION ALL SELECT -id, place_id, NULL::integer, status, reason, created_at FROM place_photos"""
            filters = dict(filters)
            visible_to = filters.pop('visible_to', None)
            staff = filters.pop('staff', False)
            allowed = {'place_id', 'author_id', 'status'}
            if not set(filters) <= allowed:
                raise ValueError('Unsupported photo filter')
            where = ' AND '.join(f'{key}=:{key}' for key in filters) or 'true'
            params = dict(filters, offset=(page-1)*30)
            if visible_to is not None:
                where += " AND (status='published' OR (status='pending' AND (:staff OR author_id=:visible_to)))"
                params.update(visible_to=visible_to, staff=staff)
            total = await self.session.scalar(text('SELECT count(*) FROM ('+query+') photos WHERE '+where), params)
            items = (await self.session.execute(text('SELECT * FROM ('+query+') photos WHERE '+where+' ORDER BY created_at DESC, id DESC LIMIT 30 OFFSET :offset'), params)).mappings().all()
            return {'items': [dict(row) for row in items], 'total': total, 'page': page}
        if kind == 'places' and filters.get('q'):
            filters = dict(filters)
            query = filters.pop('q')
            matches = await self.search_matches({'q': query})
            document = func.to_tsvector('russian', func.concat_ws(' ', Place.name, Place.description, Place.full_address, Place.region))
            fulltext = document.op('@@')(func.plainto_tsquery('russian', query))
            conditions = [getattr(Place, k) == v for k, v in filters.items()]
            conditions.append(or_(matches.c.id.is_not(None), fulltext))
            conditions.append(~((Place.status == 'rejected') & (func.coalesce(Place.reason, '') == 'Удалено модератором')))
            source = select(Place).outerjoin(matches, Place.id == matches.c.id).where(*conditions)
            total = await self.session.scalar(select(func.count()).select_from(source.subquery()))
            rows = await self.session.scalars(source.order_by(matches.c.rank.asc().nulls_last(), Place.id.desc()).limit(30).offset((page-1)*30))
            return {'items': [await serialize(row) for row in rows], 'total': total, 'page': page}
        model = MODELS[kind]
        conditions = [getattr(model, k) == v for k, v in filters.items()]
        if kind == 'places':
            conditions.append(~((Place.status == 'rejected') & (func.coalesce(Place.reason, '') == 'Удалено модератором')))
        total = await self.session.scalar(select(func.count()).select_from(model).where(*conditions))
        ordering = [model.active.desc(), model.id.desc()] if kind == "itineraries" else [model.id.desc()]
        rows = await self.session.scalars(select(model).where(*conditions).order_by(*ordering).limit(30).offset((page-1)*30))
        return {'items': [await serialize(r) for r in rows], 'total': total, 'page': page}

    async def category_in_use(self, id):
        # Include hidden and soft-deleted places, which still reference the category.
        return await self.session.scalar(select(Place.id).where(Place.category_id == id).limit(1)) is not None

    async def delete(self, kind, filters):
        model = MODELS[kind]
        await self.session.execute(delete(model).where(*[getattr(model, k) == v for k, v in filters.items()]))

    def search_conditions(self, filters):
        p = dict(filters)
        conditions = [published_filter(Place)]
        if p.get('locality'):
            conditions.append(component_filter(p['locality']))
        if p.get('locality_bbox'):
            w,s,e,n = p['locality_bbox']
            conditions.extend([Place.longitude.between(w,e), Place.latitude.between(s,n)])
        for k in ('category_id', 'condition', 'region'):
            if p.get(k):
                conditions.append(getattr(Place, k) == p[k])
        if p.get('bbox'):
            west, south, east, north = p['bbox']
            if west <= east:
                conditions.append(text('geom && ST_MakeEnvelope(:west,:south,:east,:north,4326)').bindparams(west=west,south=south,east=east,north=north))
            else:
                conditions.append(text('(geom && ST_MakeEnvelope(:west,:south,180,:north,4326) OR geom && ST_MakeEnvelope(-180,:south,:east,:north,4326))').bindparams(west=west,south=south,east=east,north=north))
        if p.get('near_lon') is not None:
            conditions.append(text('ST_DWithin(geom::geography, ST_SetSRID(ST_MakePoint(:lon,:lat),4326)::geography, :radius)').bindparams(lon=p['near_lon'],lat=p['near_lat'],radius=p['radius_km']*1000))
        if p.get('favorite_user'):
            conditions.append(Place.id.in_(select(Favorite.place_id).where(Favorite.user_id == p['favorite_user'])))
        return conditions

    async def locations(self, query):
        return await resolve_locations(self.session, query)

    async def suggestions(self, query):
        if len(query.strip()) < 2:
            return {'items': []}
        if self.text_search is None:
            raise DomainError('Поисковый сервис не настроен', 503)
        batches = self.text_search.id_batches(query, 'name', autocomplete=True, page_size=50)
        items = []
        try:
            while len(items) < 5:
                ids = await run_in_threadpool(next, batches, None)
                if not ids:
                    break
                matches = func.unnest(bindparam('suggestion_ids', ids, type_=ARRAY(Integer))).table_valued(
                    'id', with_ordinality='rank').render_derived(name='suggestion_matches')
                rows = (await self.session.execute(
                    select(Place.id, Place.name, Place.region, Place.full_address)
                    .join(matches, Place.id == matches.c.id)
                    .where(*self.search_conditions({}))
                    .order_by(matches.c.rank).limit(5 - len(items))
                )).mappings()
                items.extend(dict(row) for row in rows)
        finally:
            await run_in_threadpool(batches.close)
        return {'items': items}

    async def search_matches(self, filters):
        query = filters.get('q', '').strip()
        if not query:
            return None
        if self.text_search is None:
            raise DomainError('Поисковый сервис не настроен', 503)
        key = (query, filters.get('search_in', 'all'))
        if key not in self._text_matches:
            self._text_matches[key] = await run_in_threadpool(self.text_search.ids, query, key[1])
        # An array parameter and an ordinal relation keep ordering efficient even
        # for large result sets; no truncation to 1000 or 10000 matches.
        return func.unnest(bindparam('search_ids', self._text_matches[key], type_=ARRAY(Integer))).table_valued(
            'id', with_ordinality='rank').render_derived(name='search_matches')

    async def search(self, filters):
        p = dict(filters)
        conditions = self.search_conditions(p)
        matches = await self.search_matches(p)
        count_query = select(func.count()).select_from(Place)
        # Apply category priority before LIMIT/OFFSET, across the entire result
        # set. Keep ES relevance (or newest first) within each category group.
        category_name = func.lower(func.trim(func.coalesce(Category.name, Place.category, '')))
        geocaching_last = case((category_name.in_(['geocaching', 'геокешинг', 'геокэшинг']), 1), else_=0)
        rows_query = select(Place).outerjoin(Category, Place.category_id == Category.id).order_by(geocaching_last)
        if matches is not None:
            count_query = count_query.join(matches, Place.id == matches.c.id)
            rows_query = rows_query.join(matches, Place.id == matches.c.id).order_by(matches.c.rank)
        else:
            rows_query = rows_query.order_by(Place.id.desc())
        total = await self.session.scalar(count_query.where(*conditions))
        page, limit = p.get('page', 1), p.get('limit', 30)
        rows = await self.session.scalars(rows_query.where(*conditions).limit(limit).offset((page-1)*limit))
        items = [await serialize(r) for r in rows]
        if items:
            stats = (await self.session.execute(text("""
                SELECT p.id,
                    (SELECT count(*) FROM place_ratings r WHERE r.place_id=p.id) AS telegram_rating_count,
                    (SELECT coalesce(sum(score),0) FROM place_ratings r WHERE r.place_id=p.id) AS telegram_rating_sum,
                    (SELECT count(*) FROM place_reviews r WHERE r.place_id=p.id AND r.status='published') AS reviews_count,
                    (SELECT count(*) FROM web_photos f WHERE f.place_id=p.id AND f.status='published')
                    + (SELECT count(*) FROM place_photos f WHERE f.place_id=p.id AND f.status='published') AS photos_count,
                    (SELECT count(*) FROM web_reviews r WHERE r.place_id=p.id AND r.status='published') AS web_rating_count,
                    (SELECT coalesce(sum(score),0) FROM web_reviews r WHERE r.place_id=p.id AND r.status='published') AS web_rating_sum
                FROM places p WHERE p.id = ANY(:ids)
            """), {'ids': [p['id'] for p in items]})).mappings()
            by_id = {r['id']: r for r in stats}
            for item in items:
                stat = by_id[item['id']]
                count = stat['telegram_rating_count'] + stat['web_rating_count']
                average = ((stat['telegram_rating_sum'] + stat['web_rating_sum']) / count) if count else 0
                item.update(reviews_count=stat['reviews_count'], photos_count=stat['photos_count'],
                            rating_count=count, rating_avg=round(float(average), 2))
        return {'items': items, 'total': total, 'page': page}

    async def audit(self, actor, action, target, detail):
        await self.add('audit', dict(actor_id=actor, action=action, target=target, detail=detail))

    async def user_activity(self, user_id, telegram_id, nickname, name, action, source, result='completed'):
        await self.session.execute(text('''
            INSERT INTO web_user_activity
                (user_id, telegram_id, nickname, name, action, source, result)
            VALUES (:user_id, :telegram_id, :nickname, :name, :action, :source, :result)
        '''), {
            'user_id': user_id,
            'telegram_id': telegram_id,
            'nickname': nickname,
            'name': name,
            'action': action[:200],
            'source': source,
            'result': result,
        })

    async def delete_user_activity(self, activity_id=None):
        statement = delete(MODELS['activity'])
        if activity_id is not None:
            statement = statement.where(MODELS['activity'].id == activity_id)
        result = await self.session.execute(statement)
        return result.rowcount or 0

    async def rate_attempt(self, key):
        # Failed logins must count even when the request transaction rolls back.
        async with self.session.bind.begin() as conn:
            await conn.execute(text('DELETE FROM web_login_attempts WHERE expires_at < now()'))
            return (await conn.execute(text("""INSERT INTO web_login_attempts(key, attempts, expires_at)
                VALUES (:key,1,now()+interval '15 minutes') ON CONFLICT(key) DO UPDATE SET
                attempts=web_login_attempts.attempts+1 RETURNING attempts"""), {'key': key})).scalar_one()

    async def map(self, filters, zoom):
        if not filters.get('cluster', True):
            query = select(Place.id, Place.longitude, Place.latitude,
                           Category.name.label('category'), Category.icon.label('category_icon')) \
                .outerjoin(Category, Place.category_id == Category.id).where(*self.search_conditions(filters))
            matches = await self.search_matches(filters)
            if matches is not None:
                query = query.join(matches, Place.id == matches.c.id)
            features = [
                {'type': 'Feature', 'geometry': {'type': 'Point',
                 'coordinates': [float(row.longitude), float(row.latitude)]},
                 'properties': {'id': row.id, 'category': row.category or 'Другое', 'category_icon': row.category_icon}}
                for row in await self.session.execute(query.order_by(Place.id))
            ]
            return {'type': 'FeatureCollection', 'features': features, 'total': len(features)}
        west, south, east, north = filters['bbox']
        width = east - west if west <= east else east + 360 - west
        # Adapt the grid to the viewport, bounding the response to at most 49x49 cells.
        # Aggregation happens in PostgreSQL, never by downloading all place records.
        step = max(360 / 2 ** (zoom + 3), width / 48, (north - south) / 48, 0.000001)
        longitude = Place.longitude if west <= east else func.mod(Place.longitude.cast(Numeric) + 360, 360)
        x = func.floor((longitude - west) / step)
        y = func.floor((Place.latitude - south) / step)
        query = select(
            func.count().label('count'), func.min(Place.id).label('id'),
            func.min(Category.name).label('category'),
            func.min(Category.icon).label('category_icon'),
            func.avg(longitude).label('lon'), func.avg(Place.latitude).label('lat'),
            func.min(longitude).label('west'), func.min(Place.latitude).label('south'),
            func.max(longitude).label('east'), func.max(Place.latitude).label('north'),
        ).outerjoin(Category, Place.category_id == Category.id).where(*self.search_conditions(filters)).group_by(x, y).order_by(x, y)
        matches = await self.search_matches(filters)
        if matches is not None:
            query = query.join(matches, Place.id == matches.c.id)
        features, total = [], 0
        for row in (await self.session.execute(query)).mappings():
            count = row['count']
            total += count
            lon = float(row['lon'])
            properties = {'id': row['id'], 'category': row['category'] or 'Другое', 'category_icon': row['category_icon']} if count == 1 else {
                'cluster': True, 'point_count': count, 'point_count_abbreviated': str(count),
                'west': float(row['west']), 'south': float(row['south']),
                'east': float(row['east']), 'north': float(row['north']),
            }
            features.append({'type': 'Feature', 'geometry': {'type': 'Point',
                'coordinates': [lon if lon <= 180 else lon - 360, float(row['lat'])]}, 'properties': properties})
        return {'type': 'FeatureCollection', 'features': features, 'total': total}
