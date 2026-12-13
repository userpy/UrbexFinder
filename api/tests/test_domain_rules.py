import pytest

from domain.rules import Actor, can_read


@pytest.mark.parametrize("status,count,visible", [
    ("published", 9, True), ("published", 10, False),
    ("pending", 0, False), ("rejected", 0, False),
])
def test_public_visibility_uses_shared_catalog_rules(status, count, visible):
    item = {"status": status, "nonexistent_reports_count": count, "author_id": 7}
    assert bool(can_read(item, None)) is visible
    assert bool(can_read(item, Actor(8, "reader"))) is visible
    assert can_read(item, Actor(7, "reader"))
    assert can_read(item, Actor(8, "moderator"))
    assert can_read(item, Actor(8, "admin"))
