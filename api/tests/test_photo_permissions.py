from unittest.mock import Mock
from application.ports import Repository, PhotoStorage
import pytest
from application.places import PlacesService
from domain.rules import Actor, DomainError

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize('role,owner,allowed', [('user',7,True),('user',8,True),('moderator',8,True),('admin',8,True)])
async def test_upload_allows_any_member_for_published_places(role, owner, allowed):
    repo, storage = Mock(spec=Repository), Mock(spec=PhotoStorage)
    repo.get.return_value = {'author_id':owner, 'status':'published'}
    repo.list.return_value = {'total':0}
    service = PlacesService(repo, storage)
    if allowed:
        await service.photo(Actor(7,role),42,b'jpeg')
        assert repo.add.call_args.args[1]['author_id'] == 7
        assert repo.add.call_args.args[1]['status'] == 'published'
        storage.put.assert_awaited_once()
    else:
        with pytest.raises(DomainError) as error: await service.photo(Actor(7,role),42,b'jpeg')
        assert error.value.status == 403
        storage.put.assert_not_awaited()


@pytest.mark.parametrize('role,owner,photo_owner,allowed', [
    ('user',7,7,True),('user',7,8,False),('user',8,7,True),('user',8,8,False),('user',8,None,False),
    ('moderator',8,None,True),('admin',8,8,True),
])
async def test_photo_delete_permissions(role,owner,photo_owner,allowed):
    repo=Mock(spec=Repository)
    repo.get.side_effect=[{'place_id':42,'author_id':photo_owner},{'author_id':owner}]
    service=PlacesService(repo)
    if allowed:
        assert await service.delete_photo(Actor(7,role),1)=={'ok':True}
        assert repo.update.call_args.args[2]['status']=='rejected'
    else:
        with pytest.raises(DomainError) as error: await service.delete_photo(Actor(7,role),1)
        assert error.value.status==403
        repo.update.assert_not_awaited()


async def test_guest_sees_only_published_photos_and_member_gets_scoped_filter():
    repo=Mock(spec=Repository); repo.get.return_value={'status':'published','author_id':7}
    service=PlacesService(repo)
    await service.related('photos',42,None)
    repo.list.assert_awaited_with('photos',{'place_id':42,'status':'published'},1)
    await service.related('photos',42,Actor(7,'user'))
    repo.list.assert_awaited_with('photos',{'place_id':42,'visible_to':7,'staff':False},1)


async def test_upload_cannot_access_someone_elses_unpublished_place():
    repo, storage = Mock(spec=Repository), Mock(spec=PhotoStorage)
    repo.get.return_value = {'author_id': 8, 'status': 'pending'}
    service = PlacesService(repo, storage)
    with pytest.raises(DomainError) as error:
        await service.photo(Actor(7, 'user'), 42, b'jpeg')
    assert error.value.status == 404
    storage.put.assert_not_awaited()
    repo.add.assert_not_awaited()


async def test_photo_deletion_enqueues_s3_key_and_photo_metadata():
    repo = Mock(spec=Repository)
    repo.get.side_effect = [
        {'place_id': 42, 'author_id': 7, 'object_key': 'photos/test.jpg'},
        {'author_id': 7},
    ]
    await PlacesService(repo).delete_photo(Actor(7, 'user'), 12)
    routing_key, payload = repo.enqueue_event.call_args.args
    assert routing_key == 'places.photo.s3.delete'
    assert payload == {
        'message_id': payload['message_id'], 'photo_id': 12,
        'place_id': 42, 'object_key': 'photos/test.jpg', 'deleted_by': 7,
    }
    from uuid import UUID
    UUID(payload['message_id'])


async def test_telegram_photo_deletion_does_not_enqueue_s3_event():
    repo = Mock(spec=Repository)
    repo.get.side_effect = [{'place_id': 42, 'file_id': 'telegram-file'}, {}]
    await PlacesService(repo).delete_photo(Actor(7, 'admin'), -12)
    repo.enqueue_event.assert_not_awaited()


async def test_unauthorized_photo_deletion_does_not_enqueue_event():
    repo = Mock(spec=Repository)
    repo.get.side_effect = [
        {'place_id': 42, 'author_id': 8, 'object_key': 'photos/test.jpg'}, {},
    ]
    with pytest.raises(DomainError):
        await PlacesService(repo).delete_photo(Actor(7, 'user'), 12)
    repo.enqueue_event.assert_not_awaited()
