from unittest.mock import Mock
from application.ports import Repository
import pytest
from application.places import PlacesService
from domain.rules import Actor, DomainError

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize('status', ['pending', 'published'])
async def test_owner_removes_place_without_destroying_references(status):
    repo = Mock(spec=Repository)
    repo.get.return_value = {'author_id': 7, 'status': status}
    assert await PlacesService(repo).remove_own(Actor(7, 'user'), 42) == {'ok': True}
    repo.get.assert_awaited_once_with('places', 42, lock=True)
    values = repo.update.call_args.args[2]
    assert values['status'] == 'rejected'
    assert values['reason'] == 'Удалено автором'
    repo.delete.assert_not_awaited()
    repo.audit.assert_awaited_once()


@pytest.mark.parametrize('role', ['user', 'moderator', 'admin'])
async def test_owner_endpoint_rejects_other_users_places(role):
    repo = Mock(spec=Repository)
    repo.get.return_value = {'author_id': 8, 'status': 'published'}
    with pytest.raises(DomainError) as error:
        await PlacesService(repo).remove_own(Actor(7, role), 42)
    assert error.value.status == 404
    repo.update.assert_not_awaited()
    repo.audit.assert_not_awaited()
