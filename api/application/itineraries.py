from datetime import datetime
from zoneinfo import ZoneInfo
from secrets import token_urlsafe
from domain.rules import DomainError


class ItinerariesService:
    def __init__(self, repo, places):
        self.repo, self.places = repo, places

    async def owned(self, actor, id, lock=False):
        route = await self.repo.get('itineraries', id, lock=lock)
        if route['author_id'] != actor.id:
            raise DomainError('Маршрут не найден', 404)
        return route

    async def detail(self, actor, id):
        route = await self.owned(actor,id)
        items = []
        for stop in route['stops']:
            try:
                place = await self.places.place(stop['place_id'])
            except DomainError as error:
                if error.status != 404: raise
                place = None
            items.append(dict(stop,place=place))
        return dict(route,items=items)

    async def share(self, actor, id):
        await self.owned(actor, id, lock=True)
        token = await self.repo.itinerary_share_token(id)
        if token is None:
            token = token_urlsafe(32)
            await self.repo.update('itineraries', id, {'share_token': token})
        return {'token': token}

    async def shared_detail(self, token):
        route = await self.repo.itinerary_by_share_token(token)
        if route is None:
            raise DomainError('Маршрут не найден', 404)
        items = []
        for stop in route['stops']:
            try:
                place = await self.places.place(stop['place_id'])
            except DomainError as error:
                if error.status != 404:
                    raise
                place = None
            if place is not None:
                place = {
                    field: place[field]
                    for field in ('id', 'name', 'region', 'latitude', 'longitude')
                }
            items.append({
                'place_id': stop['place_id'],
                'status': stop['status'],
                'place': place,
            })
        return {
            'name': route['name'],
            'trip_date': route['trip_date'],
            'items': items,
        }

    async def save(self, actor, data, id=None):
        await self.repo.get("users", actor.id, lock=True)
        data = dict(data)
        version = data.pop('version',None)
        old = await self.owned(actor,id,lock=True) if id else None
        if old and version != old['version']:
            raise DomainError('Маршрут изменён. Откройте его заново.',409)
        previous = {s['place_id'] for s in old['stops']} if old else set()
        for stop in data['stops']:
            if stop['place_id'] not in previous:
                await self.places.place(stop['place_id'])
                await self.places.favorite(actor, stop['place_id'], True)
        data['version'] = old['version']+1 if old else 1
        if old:return await self.repo.update('itineraries',id,data)
        return await self.repo.add('itineraries',dict(data,author_id=actor.id))

    async def activate(self, actor, id, active):
        await self.repo.get('users', actor.id, lock=True)
        await self.owned(actor, id, lock=True)
        if active: await self.repo.clear_active_itineraries(actor.id)
        return await self.repo.update('itineraries', id, {'active': active})

    async def remove(self, actor, id):
        await self.repo.get('users', actor.id, lock=True)
        await self.owned(actor,id,lock=True)
        await self.repo.delete('itineraries',{'id':id,'author_id':actor.id})
        return {'ok':True}

    async def add_to_active(self, actor, place_id):
        await self.repo.get('users', actor.id, lock=True)
        await self.places.place(place_id)
        routes = (await self.repo.list('itineraries', {'author_id': actor.id, 'active': True}))['items']
        route = routes[0] if routes else None
        if route and any(s['place_id'] == place_id for s in route['stops']):
            return {'route_id': route['id'], 'name': route['name'], 'already_added': True}
        if route and len(route['stops']) >= 50:
            raise DomainError('В активном маршруте уже 50 мест. Выберите другой маршрут.', 409)
        stop = {'place_id': place_id, 'note': '', 'status': 'planned'}
        if route:
            route = await self.save(actor, dict(name=route['name'], trip_date=route['trip_date'],
                notes=route['notes'], stops=[*route['stops'], stop], version=route['version']), route['id'])
        else:
            date = datetime.now(ZoneInfo('Europe/Moscow')).strftime('%d.%m.%Y')
            route = await self.save(actor, dict(name=f'Маршрут {date}', stops=[stop]))
            await self.activate(actor, route['id'], True)
        return {'route_id': route['id'], 'name': route['name'], 'already_added': False}

    async def active_place_state(self, actor, place_id):
        routes = (await self.repo.list('itineraries', {'author_id': actor.id, 'active': True}))['items']
        route = routes[0] if routes else None
        return {'added': bool(route and any(s['place_id'] == place_id for s in route['stops']))}

    async def remove_from_active(self, actor, place_id):
        await self.repo.get('users', actor.id, lock=True)
        routes = (await self.repo.list('itineraries', {'author_id': actor.id, 'active': True}))['items']
        if routes:
            route = routes[0]
            stops = [s for s in route['stops'] if s['place_id'] != place_id]
            if len(stops) != len(route['stops']):
                await self.repo.update('itineraries', route['id'], {'stops': stops, 'version': route['version'] + 1})
        return {'added': False}
