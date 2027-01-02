from typing import Annotated, Literal
from datetime import date
from starlette.concurrency import run_in_threadpool
import json
from fastapi import APIRouter, BackgroundTasks, Depends, Request, Response, UploadFile, Query, Form
from fastapi.responses import StreamingResponse
from domain.rules import DomainError
from application.users import public_user
from application.kml import MAX_KML_BYTES
from infrastructure.renovation.celery_app import RENOVATION_SYNC_TASK, app as renovation_celery_app
from .schemas import Register, Login, TelegramMiniAppAuth, PlaceInput, Search, ReviewInput, ReportInput, Decision, UserUpdate, CategoryInput, DescriptionUpdate, AdminPlaceUpdate, ItineraryInput
from .schemas import RatingInput, FeatureUpdate, RenovationSyncSettingsUpdate

router = APIRouter(prefix='/api')


async def context(request: Request):
    async with request.app.state.request_context(request) as ctx:
        yield ctx


# Commit before sending headers, including for streaming responses.
Ctx = Annotated[tuple, Depends(context, scope='function')]


def signed(ctx):
    if ctx[2] is None:
        raise DomainError('Войдите в аккаунт', 401)
    return ctx[2]


def publish_renovation_sync():
    renovation_celery_app.send_task(RENOVATION_SYNC_TASK, mandatory=True)


async def session_response(auth, user, request, response, action):
    token, csrf = await auth.start(
        user,
        request.cookies.get('urbex_session')
    )
    await auth.repo.user_activity(
        user['id'], user.get('telegram_id'), user.get('username') or user.get('email'), user.get('name'),
        action, 'website',
    )

    secure = auth.config.secure_cookie

    response.set_cookie(
        key='urbex_session',
        value=token,
        httponly=True,
        secure=secure,
        samesite='none' if secure else 'lax',
        max_age=auth.config.session_hours * 3600,
        path='/',
    )

    return {
        'user': public_user(user),
        'csrf': csrf,
    }


@router.get('/health')
async def health(request: Request):
    await request.app.state.check_database()
    return {'status': 'ok'}


@router.get('/auth/me')
async def me(ctx: Ctx):
    return {'user': ctx[4], 'csrf': ctx[3]}


@router.post('/auth/register', status_code=201)
async def register(data: Register, request: Request, response: Response, ctx: Ctx):
    auth = ctx[1]
    await auth.throttle('register:'+request.client.host)
    return await session_response(auth, await auth.register(data.model_dump()), request, response, 'Регистрация')


@router.post('/auth/login')
async def login(data: Login, request: Request, response: Response, ctx: Ctx):
    return await session_response(ctx[1], await ctx[1].login(data.email, data.password, request.client.host), request, response, 'Вход')


@router.post('/auth/logout')
async def logout(request: Request, response: Response, ctx: Ctx):
    signed(ctx)
    await ctx[1].logout(request.cookies.get('urbex_session'))
    response.delete_cookie('urbex_session', path='/')
    return {'ok': True}


@router.post('/auth/revoke-all')
async def revoke(ctx: Ctx, response: Response):
    await ctx[1].revoke_all(signed(ctx))
    response.delete_cookie('urbex_session', path='/')
    return {'ok': True}


@router.get('/categories')
async def categories(ctx: Ctx, page: int = Query(1, ge=1)):
    return await ctx[0].categories(page)


@router.get('/search/locations')
async def locations(ctx: Ctx, q: str = Query('', max_length=200)):
    return await ctx[0].places.locations(q)


@router.get('/places')
async def places(ctx: Ctx, params: Annotated[Search, Query()]):
    return await ctx[0].places.search(params.filters())


@router.get('/search/suggestions')
async def suggestions(ctx: Ctx, q: str = Query('', max_length=200)):
    return await ctx[0].places.suggestions(q)


@router.get('/map')
async def map_points(ctx: Ctx, params: Annotated[Search, Query()]):
    if not params.bbox:
        raise DomainError('Для карты требуется bbox', 422)
    return await ctx[0].places.map(params.filters(), params.zoom)


@router.get('/places/{id}/favorite')
async def favorite_state(id: int, ctx: Ctx):
    return await ctx[0].places.favorite_state(signed(ctx), id)


@router.get('/places/{id}')
async def place(id: int, ctx: Ctx):
    return await ctx[0].places.place(id, ctx[2], include_rating=True)


@router.get('/places/{id}/rating')
async def rating_state(id: int, ctx: Ctx):
    place = await ctx[0].places.place(id, ctx[2], include_rating=True)
    return {key: place[key] for key in ('rating_avg', 'rating_count', 'user_rating')}


@router.put('/places/{id}/rating')
async def rate_place(id: int, data: RatingInput, ctx: Ctx):
    return await ctx[0].places.rating(signed(ctx), id, data.score)


@router.delete('/places/{id}/rating')
async def remove_rating(id: int, ctx: Ctx):
    return await ctx[0].places.rating(signed(ctx), id, None)


@router.get('/places/{id}/nonexistent-report')
async def nonexistent_report_state(id: int, ctx: Ctx):
    return await ctx[0].places.nonexistent_state(id, ctx[2])


@router.put('/places/{id}/nonexistent-report')
async def report_nonexistent_place(id: int, ctx: Ctx):
    return await ctx[0].places.nonexistent_report(signed(ctx), id, True)


@router.delete('/places/{id}/nonexistent-report')
async def remove_nonexistent_report(id: int, ctx: Ctx):
    return await ctx[0].places.nonexistent_report(signed(ctx), id, False)


@router.post('/places', status_code=201)
async def submit(data: PlaceInput, ctx: Ctx):
    return await ctx[0].places.submit(signed(ctx), data.model_dump(exclude_unset=True))


@router.put('/places/{id}')
async def resubmit(id: int, data: PlaceInput, ctx: Ctx):
    return await ctx[0].places.submit(signed(ctx), data.model_dump(exclude_unset=True), id)


@router.delete('/places/{id}')
async def delete_own_place(id: int, ctx: Ctx):
    return await ctx[0].places.remove_own(signed(ctx), id)


@router.get('/me/{kind}')
async def personal(kind: Literal['places', 'photos', 'reviews', 'reports', 'favorites'], ctx: Ctx, page: int = Query(1, ge=1), pending_only: bool = False, status: Literal['pending', 'published'] | None = None):
    actor = signed(ctx)
    return await ctx[0].personal(actor, kind, page, pending_only=pending_only, status=status)


@router.put('/places/{id}/favorite')
async def favorite(id: int, ctx: Ctx):
    return await ctx[0].places.favorite(signed(ctx), id, True)


@router.delete('/places/{id}/favorite')
async def unfavorite(id: int, ctx: Ctx):
    return await ctx[0].places.favorite(signed(ctx), id, False)


@router.get('/places/{id}/itinerary')
async def active_place_state(ctx: Ctx, id: int):
    return await ctx[0].itineraries.active_place_state(signed(ctx), id)


@router.get('/places/{id}/osint-report')
async def osint_report(
    id: int,
    request: Request,
    ctx: Ctx,
    refresh: bool = Query(False),
):
    # Web→API often shares one Docker network IP; keep a higher ceiling than login.
    await ctx[1].throttle(f'osint:{request.client.host if request.client else "unknown"}', limit=60)
    place = await ctx[0].places.place(id, ctx[2])
    if 'application/x-ndjson' in request.headers.get('accept', ''):
        events = request.app.state.osint_report_events(place, refresh=refresh)
        return StreamingResponse(
            (json.dumps(event, ensure_ascii=False) + '\n' for event in events),
            media_type='application/x-ndjson',
            headers={'Cache-Control': 'no-store', 'X-Accel-Buffering': 'no'},
        )
    return await run_in_threadpool(request.app.state.osint_report, place, refresh=refresh)


@router.get('/places/{id}/timeline')
async def place_timeline(id: int, request: Request, ctx: Ctx):
    place = await ctx[0].places.place(id, ctx[2])
    return await run_in_threadpool(request.app.state.place_timeline, place)


@router.get('/places/{id}/source-photos')
async def source_photos(id: int, request: Request, ctx: Ctx):
    place = await ctx[0].places.place(id, ctx[2])
    if result := getattr(request.app.state, 'source_photo_result', None):
        return await run_in_threadpool(result, place)
    photos = await run_in_threadpool(request.app.state.source_photos, place)
    return {'items': photos, 'total': len(photos)}


@router.get('/source-images/{digest}')
async def source_image(digest: str, request: Request):
    from fastapi.responses import JSONResponse
    try:
        data = await run_in_threadpool(request.app.state.external_images.content, digest)
    except DomainError as exc:
        return JSONResponse({'detail': exc.message}, status_code=exc.status, headers={
            'Cache-Control': 'no-store', 'Retry-After': '3',
        })
    return Response(data, media_type='image/jpeg', headers={
        'Cache-Control': 'public, max-age=86400', 'X-Content-Type-Options': 'nosniff',
    })


@router.get('/osint/urban3p/{host}/{oid}/{kind}/{filename}')
async def urban3p_image(host: str, oid: int, kind: str, filename: str, request: Request):
    data = await run_in_threadpool(request.app.state.urban3p_image, host, oid, kind, filename)
    return Response(data, media_type='image/jpeg', headers={
        'Cache-Control': 'public, max-age=3600', 'X-Content-Type-Options': 'nosniff',
    })


@router.get('/places/{id}/{kind}')
async def related(id: int, kind: Literal['reviews', 'photos'], ctx: Ctx, page: int = Query(1, ge=1), source: Literal['telegram', 'website'] | None = None):
    return await ctx[0].places.related(kind, id, ctx[2], page, source)


@router.put('/places/{id}/reviews')
async def review(id: int, data: ReviewInput, ctx: Ctx):
    return await ctx[0].reviews.review(signed(ctx), id, data.model_dump())


@router.post('/places/{id}/photos', status_code=201)
async def photo(id: int, file: UploadFile, request: Request, ctx: Ctx):
    actor = signed(ctx)
    data = await file.read(request.app.state.max_photo_bytes + 1)
    return await ctx[0].places.photo(actor, id, await run_in_threadpool(request.app.state.sanitize_photo, data))


@router.delete('/photos/{id}')
async def delete_own_photo(id: int, ctx: Ctx):
    return await ctx[0].places.delete_photo(signed(ctx), id)


@router.get('/photos/{id}/content')
async def content(id: int, ctx: Ctx):
    return Response(await ctx[0].places.photo_bytes(id, ctx[2]), media_type='image/jpeg',
                    headers={'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'})


@router.post('/reports', status_code=201)
async def report(data: ReportInput, ctx: Ctx):
    return await ctx[0].reviews.report(signed(ctx), data.model_dump())


@router.get('/features')
async def features(ctx: Ctx, response: Response):
    response.headers['Cache-Control'] = 'no-store'
    return await ctx[0].repo.features()


@router.get('/admin/features')
async def admin_features(ctx: Ctx, response: Response):
    response.headers['Cache-Control'] = 'no-store'
    return await ctx[0].moderation.features(signed(ctx))


@router.put('/admin/features/{key}')
async def set_feature(key: str, data: FeatureUpdate, ctx: Ctx):
    return await ctx[0].moderation.set_feature(signed(ctx), key, data.enabled)


@router.get('/admin/renovation-sync')
async def admin_renovation_sync(ctx: Ctx, response: Response):
    response.headers['Cache-Control'] = 'no-store'
    return await ctx[0].moderation.renovation_sync_settings(signed(ctx))


@router.put('/admin/renovation-sync')
async def set_admin_renovation_sync(
    data: RenovationSyncSettingsUpdate, background_tasks: BackgroundTasks, ctx: Ctx
):
    result = await ctx[0].moderation.set_renovation_sync_interval(
        signed(ctx), data.interval_minutes
    )
    background_tasks.add_task(publish_renovation_sync)
    return result


@router.get('/admin/{kind}')
async def admin_list(kind: Literal['places','photos','reviews','reports','users','categories','audit','activity'], ctx: Ctx,
               page: int = Query(1, ge=1), status: str | None = None, place_id: int | None = Query(None, gt=0),
               q: str = Query("", max_length=200), day: date | None = None,
               tz_offset_minutes: int = Query(0, ge=-840, le=840)):
    return await ctx[0].moderation.admin_list(
        signed(ctx), kind, page, status, place_id, q, day, tz_offset_minutes,
    )


@router.delete('/admin/activity')
async def clear_activity(ctx: Ctx):
    return await ctx[0].moderation.delete_activity(signed(ctx))


@router.delete('/admin/activity/{id}')
async def delete_activity(id: int, ctx: Ctx):
    return await ctx[0].moderation.delete_activity(signed(ctx), id)


@router.post('/admin/{kind}/{id}/decision')
async def decision(kind: Literal['places','photos','reviews','reports'], id: int, data: Decision, ctx: Ctx):
    return await ctx[0].moderation.moderate(signed(ctx), kind, id, data.status, data.reason)


@router.put('/admin/users/{id}')
async def user_update(id: int, data: UserUpdate, ctx: Ctx):
    return await ctx[1].manage_user(signed(ctx), id, data.model_dump())


@router.post('/admin/categories', status_code=201)
async def add_category(data: CategoryInput, ctx: Ctx):
    return await ctx[0].moderation.category(signed(ctx), data.model_dump())


@router.post('/admin/places/import-kml')
async def import_kml(file: UploadFile, category_id: Annotated[int, Form(gt=0)], ctx: Ctx):
    actor = signed(ctx)
    actor.require('moderator', 'admin')
    if not (file.filename or '').lower().endswith('.kml'):
        raise DomainError('Выберите файл с расширением .kml')
    data = await file.read(MAX_KML_BYTES + 1)
    return await ctx[0].moderation.import_kml(actor, category_id, data)


@router.post('/admin/places/import-{format}')
async def import_catalog(format: Literal['csv', 'kmz'], file: UploadFile, ctx: Ctx):
    actor = signed(ctx)
    actor.require('moderator', 'admin')
    if not (file.filename or '').lower().endswith('.' + format):
        raise DomainError(f'Выберите файл с расширением .{format}')
    data = await file.read(MAX_KML_BYTES + 1)
    return await ctx[0].moderation.import_catalog(actor, format, data)


@router.put('/admin/categories/{id}')
async def edit_category(id: int, data: CategoryInput, ctx: Ctx):
    return await ctx[0].moderation.category(signed(ctx), data.model_dump(), id)


@router.delete('/admin/categories/{id}')
async def delete_category(id: int, ctx: Ctx):
    return await ctx[0].moderation.delete_category(signed(ctx), id)


@router.patch('/admin/places/{id}/description')
async def edit_description(id: int, data: DescriptionUpdate, ctx: Ctx):
    return await ctx[0].moderation.edit_description(signed(ctx), id, data.description, data.expected_description)


@router.patch('/admin/places/{id}')
async def edit_place(id: int, data: AdminPlaceUpdate, ctx: Ctx):
    return await ctx[0].moderation.edit_place(signed(ctx), id, data.model_dump())


@router.get('/admin/geocode/reverse')
async def reverse_geocode(request: Request, ctx: Ctx,
                    latitude: float = Query(ge=-85, le=85, allow_inf_nan=False),
                    longitude: float = Query(ge=-180, le=180, allow_inf_nan=False)):
    signed(ctx).require('moderator', 'admin')
    return await run_in_threadpool(request.app.state.reverse_address, round(latitude,6), round(longitude,6))


@router.get('/itineraries')
async def itineraries(ctx: Ctx, page: int = Query(1,ge=1)):
    return await ctx[0].repo.list('itineraries', {'author_id':signed(ctx).id},page)

@router.get('/itineraries/shared/{token}')
async def shared_itinerary(ctx: Ctx, token: str):
    return await ctx[0].itineraries.shared_detail(token)


@router.post('/itineraries', status_code=201)
async def create_itinerary(ctx: Ctx, data: ItineraryInput):
    return await ctx[0].itineraries.save(signed(ctx),data.model_dump())

@router.post('/itineraries/{id}/share')
async def share_itinerary(ctx: Ctx, id: int):
    return await ctx[0].itineraries.share(signed(ctx), id)


@router.get('/itineraries/{id}')
async def itinerary(ctx: Ctx,id:int):
    return await ctx[0].itineraries.detail(signed(ctx),id)


@router.put('/itineraries/{id}')
async def update_itinerary(ctx: Ctx,id:int,data:ItineraryInput):
    return await ctx[0].itineraries.save(signed(ctx),data.model_dump(),id)


@router.delete('/itineraries/{id}')
async def delete_itinerary(ctx: Ctx,id:int):
    return await ctx[0].itineraries.remove(signed(ctx),id)


@router.post('/auth/telegram/start')
async def telegram_start(request: Request, response: Response, ctx: Ctx):
    browser, data = await ctx[1].telegram_begin(request.client.host)
    response.set_cookie('urbex_tg_login',browser,httponly=True,secure=ctx[1].config.secure_cookie,
                        samesite='strict',max_age=300,path='/api/auth/telegram')
    return data


@router.post('/auth/telegram/complete')
async def telegram_complete(request: Request, response: Response, ctx: Ctx):
    user=await ctx[1].telegram_complete(request.cookies.get('urbex_tg_login'))
    if user is None:return {'pending':True}
    response.delete_cookie('urbex_tg_login',path='/api/auth/telegram')
    return await session_response(ctx[1],user,request,response,'Вход через Telegram')


@router.post('/auth/telegram/mini-app')
async def telegram_mini_app(data: TelegramMiniAppAuth, request: Request, response: Response, ctx: Ctx):
    user=await ctx[1].telegram_mini_app(data.init_data,request.client.host)
    return await session_response(ctx[1],user,request,response,'Вход через Telegram')


@router.get('/public-config')
async def public_config(request: Request):
    username = request.app.state.config.telegram_bot_username.strip().lstrip('@')
    return {'telegram_bot_username': username,
            'telegram_bot_url': f'https://t.me/{username}' if username else None}


@router.put('/itineraries/{id}/active')
async def active_itinerary(ctx: Ctx, id: int, active: bool = True):
    return await ctx[0].itineraries.activate(signed(ctx), id, active)


@router.post('/places/{id}/itinerary')
async def add_place_to_active_itinerary(ctx: Ctx, id: int):
    return await ctx[0].itineraries.add_to_active(signed(ctx), id)


@router.delete('/places/{id}/itinerary')
async def remove_place_from_active(ctx: Ctx, id: int):
    return await ctx[0].itineraries.remove_from_active(signed(ctx), id)


@router.delete('/admin/reviews/{id}')
async def delete_review(ctx: Ctx, id: int):
    await ctx[0].moderation.moderate(signed(ctx), 'reviews', id, 'rejected', 'Удалено модератором')
    return {'ok': True}


@router.get('/geocode/reverse')
async def user_reverse_geocode(request: Request, ctx: Ctx,
                         latitude: float = Query(ge=-85, le=85, allow_inf_nan=False),
                         longitude: float = Query(ge=-180, le=180, allow_inf_nan=False)):
    signed(ctx)
    return await run_in_threadpool(request.app.state.reverse_address, round(latitude,6), round(longitude,6))


@router.delete('/admin/users/{id}')
async def delete_user(id: int, ctx: Ctx):
    return await ctx[1].delete_user(signed(ctx), id)


@router.post('/itineraries/{id}/telegram')
async def send_itinerary_telegram(id: int, request: Request, ctx: Ctx):
    actor = signed(ctx)
    route = await ctx[0].itineraries.detail(actor, id)
    user = await ctx[0].repo.get('users', actor.id)
    if not user.get('telegram_id'):
        raise DomainError('Для отправки маршрута войдите через Telegram.', 400)
    await run_in_threadpool(request.app.state.send_route, user['telegram_id'], route)
    return {'ok': True}


@router.post('/itineraries/{id}/share-message')
async def prepare_itinerary_share(id: int, request: Request, ctx: Ctx):
    actor = signed(ctx)
    route = await ctx[0].itineraries.detail(actor, id)
    user = await ctx[0].repo.get('users', actor.id)
    if not user.get('telegram_id'):
        raise DomainError('Для отправки маршрута войдите через Telegram.', 400)
    token = (await ctx[0].itineraries.share(actor, id))['token']
    url = f"{request.app.state.config.origin.rstrip('/')}/routes/share?token={token}"
    return await run_in_threadpool(request.app.state.prepare_route_share, user['telegram_id'], route, url)


@router.delete('/admin/places/{id}')
async def delete_place(id: int, ctx: Ctx):
    await ctx[0].moderation.moderate(signed(ctx), 'places', id, 'rejected', 'Удалено модератором')
    return {'ok': True}
