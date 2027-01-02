from .ports import Repository, PhotoStorage
from datetime import datetime, timezone
from domain.rules import DomainError, can_read, moderation_decision
from asyncio import to_thread
from .kml import parse_kml
from .catalog_import import parse_catalog
from domain.features import DEFAULT_FEATURES


class ModerationService:
    def __init__(self, repo: Repository, storage: PhotoStorage | None = None, places=None):
        self.repo, self.storage, self.places = repo, storage, places

    async def features(self, actor):
        actor.require('admin')
        return await self.repo.features()

    async def set_feature(self, actor, key, enabled):
        actor.require('admin')
        if key not in DEFAULT_FEATURES:
            raise DomainError('Функция не найдена', 404)
        await self.repo.set_feature(key, enabled)
        await self.repo.audit(actor.id, 'feature.update', f'features:{key}',
                              'Включено' if enabled else 'Выключено')
        return await self.repo.features()

    async def renovation_sync_settings(self, actor):
        actor.require('admin')
        return await self.repo.renovation_sync_settings()

    async def set_renovation_sync_interval(self, actor, interval_minutes):
        actor.require('admin')
        await self.repo.set_renovation_sync_interval(interval_minutes)
        await self.repo.audit(
            actor.id, 'renovation.schedule.update', 'renovation_sync_settings',
            f'{interval_minutes}m',
        )
        return await self.repo.renovation_sync_settings()

    async def import_kml(self, actor, category_id, data):
        actor.require('moderator', 'admin')
        category = await self.repo.get('categories', category_id, lock=True)
        if not category['active']:
            raise DomainError('Категория недоступна для выбора')
        parsed = await to_thread(parse_kml, data)
        values = [dict(point, category_id=category['id'], category=category['name'],
                       author_id=actor.id, status='published') for point in parsed['points']]
        imported = await self.repo.import_places(values)
        result = dict(category_id=category_id, total=parsed['total'], imported=imported,
                      duplicates=len(values) - imported, invalid=parsed['invalid'],
                      unsupported=parsed['unsupported'])
        import json
        await self.repo.audit(actor.id, 'places.import_kml', f'categories:{category_id}',
                              json.dumps(result, ensure_ascii=False))
        return result

    async def import_catalog(self, actor, format, data):
        actor.require('moderator', 'admin')
        parsed = await to_thread(parse_catalog, data, format)
        categories = await self.repo.resolve_import_categories(
            sorted({point['category'] for point in parsed['points']})
        )
        values = [dict(point, category_id=categories[point['category']]['id'],
                       author_id=actor.id, status='published') for point in parsed['points']]
        imported = await self.repo.import_places(values)
        result = dict(total=parsed['total'], imported=imported, duplicates=len(values) - imported,
                      invalid=parsed['invalid'], unsupported=parsed['unsupported'],
                      categories=len(categories))
        import json
        await self.repo.audit(actor.id, f'places.import_{format}', 'places',
                              json.dumps(result, ensure_ascii=False))
        return result

    async def moderate(self, actor, kind, id, status, reason):
        actor.require('moderator', 'admin')
        moderation_decision(status, reason)
        await self.repo.get(kind, id, lock=True)
        result = await self.repo.update(kind, id, dict(status=status, reason=reason.strip()))
        if kind == 'places':
            result = await self.repo.update(kind, id, {'updated_at': datetime.now(timezone.utc)})
        await self.repo.audit(actor.id, status, f'{kind}:{id}', reason)
        return result

    async def admin_list(self, actor, kind, page, status=None, place_id=None, q="",
                         activity_day=None, tz_offset_minutes=0):
        actor.require('admin') if kind in {'users', 'audit', 'activity', 'categories'} else actor.require('moderator', 'admin')
        filters = {'status': status} if status and kind in {'places', 'photos', 'reviews', 'reports'} else {}
        if place_id is not None:
            if kind != 'photos':
                raise DomainError('Фильтр места доступен только для фотографий')
            filters['place_id'] = place_id
        if kind == 'places' and q.strip(): filters['q'] = q.strip()
        if kind == 'users': filters['deleted'] = False
        if kind == 'activity' and activity_day is not None:
            filters.update(day=activity_day, tz_offset_minutes=tz_offset_minutes)
        result = await self.repo.list(kind, filters, page)
        if kind == 'users':
            for u in result['items']:
                u.pop('password_hash')
        return result

    async def delete_activity(self, actor, activity_id=None):
        actor.require('admin')
        deleted = await self.repo.delete_user_activity(activity_id)
        if activity_id is not None and deleted == 0:
            raise DomainError('Запись журнала не найдена', 404)
        action = 'activity.delete' if activity_id is not None else 'activity.clear'
        target = f'activity:{activity_id}' if activity_id is not None else 'activity'
        await self.repo.audit(actor.id, action, target, f'Удалено записей: {deleted}')
        return {'deleted': deleted}

    async def category(self, actor, data, id=None):
        actor.require('admin')
        result = await self.repo.update('categories', id, data) if id else await self.repo.add('categories', data)
        await self.repo.audit(actor.id, 'category.update', f"categories:{result['id']}", str(data))
        return result


    async def delete_category(self, actor, id):
        actor.require('admin')
        category = await self.repo.get('categories', id, lock=True)
        if await self.repo.category_in_use(id):
            raise DomainError('Категория используется местами. Сначала смените их категорию.', 409)
        await self.repo.delete('categories', {'id': id})
        await self.repo.audit(actor.id, 'category.delete', f'categories:{id}', category['name'])
        return {'ok': True}

    async def edit_description(self, actor, id, description, expected_description):
        actor.require('moderator', 'admin')
        place = await self.repo.get('places', id, lock=True)
        if expected_description is not None and (place['description'] or '') != expected_description:
            raise DomainError('Описание уже изменено. Откройте карточку заново перед сохранением.', 409)
        result = await self.repo.update('places', id, dict(description=description, updated_at=datetime.now(timezone.utc)))
        import json
        await self.repo.audit(actor.id, 'description.update', f'places:{id}',
                        json.dumps({'before':place['description'], 'after':description}, ensure_ascii=False))
        return result

    async def edit_place(self, actor, id, data):
        actor.require('moderator', 'admin')
        place = await self.repo.get('places', id, lock=True)
        if place['updated_at'] != data['expected_updated_at']:
            raise DomainError('Место уже изменено. Откройте карточку заново перед сохранением.', 409)
        if data.get('name') is not None and len(data['name'].strip()) < 3:
            raise DomainError('Название должно содержать не менее 3 символов')
        address = data['address']
        values = dict(description=data['description'], latitude=data['latitude'], longitude=data['longitude'],
                      full_address=address, region=address[:200], updated_at=datetime.now(timezone.utc))
        if data.get('category_id') is not None:
            category = await self.repo.get('categories', data['category_id'])
            if not category['active'] and data['category_id'] != place['category_id']:
                raise DomainError('Категория недоступна для выбора')
            values.update(category_id=category['id'], category=category['name'])
        if data.get('name') is not None: values['name'] = data['name'].strip()
        result = await self.repo.update('places', id, values)
        import json
        await self.repo.audit(actor.id, 'place.update', f'places:{id}', json.dumps(
            {'before':{k:place.get(k) for k in values}, 'after':values}, default=str, ensure_ascii=False))
        return result
