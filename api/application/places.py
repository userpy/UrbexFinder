from .ports import Repository, PhotoStorage
from datetime import datetime, timezone
from uuid import uuid4
from domain.rules import DomainError, can_read, moderation_decision
from urbex_shared.domain import hidden_by_reports


class PlacesService:
    def __init__(self, repo: Repository, storage: PhotoStorage | None = None, places=None):
        self.repo, self.storage, self.places = repo, storage, places

    async def place(self, id, actor=None, include_rating=False):
        p = await self.repo.get('places', id)
        if not can_read(p, actor):
            # Reporters can reopen a place hidden by votes to withdraw their own mark.
            reported = (actor and p['status'] == 'published'
                        and hidden_by_reports(p.get('nonexistent_reports_count', 0))
                        and (await self.repo.nonexistent_state(id, actor.id))['user_reported'])
            if not reported:
                raise DomainError('Объект не найден', 404)
        # Reasons are only useful to the submitting user and moderation staff.
        if not actor or (actor.id != p['author_id'] and actor.role == 'user'):
            p.pop('reason', None)
        if include_rating:
            p.update(await self.repo.rating_state(id, actor.id if actor else None))
        return p

    async def nonexistent_state(self, id, actor=None):
        await self.place(id, actor)
        return await self.repo.nonexistent_state(id, actor.id if actor else None)

    async def nonexistent_report(self, actor, id, enabled):
        place = await self.place(id, actor)
        state = await self.repo.nonexistent_state(id, actor.id)
        if enabled:
            if place['status'] != 'published':
                raise DomainError('Место ещё не опубликовано')
            if not state['user_reported'] and not state['can_report']:
                raise DomainError(f"Сначала оцените не менее {state['min_ratings']} мест", 403)
        await self.repo.set_nonexistent_report(id, actor.id, enabled)
        return await self.repo.nonexistent_state(id, actor.id)

    async def rating(self, actor, id, score):
        place = await self.place(id, actor)
        if score is not None and place['status'] != 'published':
            raise DomainError('Место ещё не опубликовано')
        await self.repo.set_rating(id, actor.id, score)
        return await self.repo.rating_state(id, actor.id)

    async def submit(self, actor, data, id=None):
        category = await self.repo.get('categories', data['category_id'])
        if not category['active']:
            raise DomainError('Категория недоступна')
        values = dict(data, status='pending', reason='', updated_at=datetime.now(timezone.utc))
        if id:
            old = await self.repo.get('places', id, lock=True)
            if old['author_id'] != actor.id:
                raise DomainError('Можно редактировать только свои заявки', 403)
            if old['status'] not in {'changes_requested', 'rejected'}:
                raise DomainError('Редактирование доступно после возврата заявки', 409)
            return await self.repo.update('places', id, values)
        return await self.repo.add('places', dict(values, author_id=actor.id))

    async def remove_own(self, actor, id):
        place = await self.repo.get('places', id, lock=True)
        if place['author_id'] != actor.id:
            raise DomainError('Место не найдено', 404)
        # Keep references from routes and reviews intact, as for moderation deletion.
        await self.repo.update('places', id, {
            'status': 'rejected', 'reason': 'Удалено автором',
            'updated_at': datetime.now(timezone.utc),
        })
        await self.repo.audit(actor.id, 'place.delete', f'places:{id}', 'Удалено автором')
        return {'ok': True}

    async def related(self, kind, id, actor, page=1, source=None):
        await self.place(id, actor)
        filters = {'place_id': id, 'status': 'published'}
        if kind == 'photos' and actor:
            filters.pop('status')
            filters['visible_to'] = actor.id
            filters['staff'] = actor.role in {'admin', 'moderator'}
        if kind == 'reviews' and source: filters['source'] = source
        return await self.repo.list(kind, filters, page)

    async def favorite(self, actor, id, enabled):
        p = await self.place(id, actor)
        if p['status'] != 'published':
            raise DomainError('Место ещё не опубликовано')
        await self.repo.get('users', actor.id, lock=True)
        filters = dict(user_id=actor.id, place_id=id)
        await self.repo.delete('favorites', filters)
        if enabled:
            await self.repo.add('favorites', filters)
        return {'saved': enabled}

    async def photo(self, actor, id, jpeg):
        await self.place(id, actor)
        await self.repo.get('places', id, lock=True)
        if sum([(await self.repo.list('photos', {'place_id': id, 'status': status}))['total']
               for status in ('pending', 'published')]) >= 20:
            raise DomainError('Для места допускается до 20 фотографий', 409)
        key = f'photos/{uuid4().hex}.jpg'
        await self.storage.put(key, jpeg)
        return await self.repo.add('photos', dict(place_id=id, author_id=actor.id, object_key=key, status='published'))

    async def delete_photo(self, actor, id):
        photo = await self.repo.get('photos', id, lock=True)
        await self.repo.get('places', photo['place_id'], lock=True)
        staff = actor.role in {'admin', 'moderator'}
        if not staff and photo.get('author_id') != actor.id:
            raise DomainError('Можно удалять только свои фотографии', 403)
        await self.repo.update('photos', id, {'status': 'rejected', 'reason': 'Удалено пользователем'})
        await self.repo.audit(actor.id, 'photo.delete', f'photos:{id}', 'Удалено пользователем')
        if photo.get('object_key'):
            await self.repo.enqueue_event('places.photo.s3.delete', {
                'message_id': str(uuid4()),
                'photo_id': id,
                'place_id': photo['place_id'],
                'object_key': photo['object_key'],
                'deleted_by': actor.id,
            })
        return {'ok': True}

    async def photo_bytes(self, id, actor):
        photo = await self.repo.get('photos', id)
        await self.place(photo['place_id'], actor)
        if not can_read(photo, actor):
            raise DomainError('Фотография не найдена', 404)
        if photo.get('file_id'):
            return await self.storage.get_telegram(photo['file_id'])
        return await self.storage.get(photo['object_key'])

    async def favorite_state(self, actor, id):
        await self.place(id, actor)
        return {"saved": bool((await self.repo.list("favorites", {"user_id": actor.id, "place_id": id}))["total"])}

    async def search(self, filters):
        return await self.repo.search(filters)

    async def map(self, filters, zoom):
        return await self.repo.map(filters, zoom)

    async def locations(self, query):
        return await self.repo.locations(query)

    async def suggestions(self, query):
        return await self.repo.suggestions(query)
