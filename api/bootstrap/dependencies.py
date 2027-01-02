import secrets
from contextlib import asynccontextmanager
from starlette.concurrency import run_in_threadpool
from application.service import Service
from infrastructure.repository import SqlRepository
from infrastructure.security.auth import Auth
from infrastructure.storage.async_storage import AsyncPhotoStorage
from domain.rules import DomainError


@asynccontextmanager
async def request_context(request):
    if (request.method == 'GET' and request.url.path in {'/api/places', '/api/map', '/api/admin/places', '/api/search/suggestions'}
            and request.query_params.get('q', '').strip()):
        # Synchronize before acquiring the request's DB connection, avoiding
        # nested pool acquisition when many searches arrive simultaneously.
        await run_in_threadpool(request.app.state.search.sync)
    async with request.app.state.sessions.begin() as session:
        repo = SqlRepository(session, request.app.state.search)
        auth = Auth(repo, request.app.state.config)
        actor, csrf, user = await auth.resolve(request.cookies.get('urbex_session'))
        if request.method not in {'GET', 'HEAD', 'OPTIONS'}:
            if request.headers.get('origin') not in request.app.state.config.allowed_origins:
                raise DomainError('Недопустимый источник запроса', 403)
            if actor and not secrets.compare_digest(request.headers.get('x-csrf-token', ''), csrf):
                raise DomainError('Недействительный CSRF-токен', 403)
        yield Service(repo, AsyncPhotoStorage(request.app.state.storage)), auth, actor, csrf, user
        if actor is not None and request.method not in {'GET', 'HEAD', 'OPTIONS'}:
            route = request.scope.get('route')
            route_path = getattr(route, 'path', request.url.path)
            if route_path not in {'/api/admin/activity', '/api/admin/activity/{id}'}:
                await repo.user_activity(
                    actor.id, None, user.get('username') or user.get('email'), user.get('name'),
                    f'{request.method} {route_path}', 'website',
                )

