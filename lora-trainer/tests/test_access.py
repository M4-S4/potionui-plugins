from types import SimpleNamespace

import pytest

from backend import PLUGIN_ID, access

TRAINERS = "group-trainers"
OTHERS = "group-others"
ADMIN = "admin-1"
MEMBER = "member-1"
OUTSIDER = "outsider-1"
MEMBERSHIPS = {
    ADMIN: [],
    MEMBER: [OTHERS, TRAINERS],
    OUTSIDER: [OTHERS],
}


@pytest.fixture
def make_user():
    from src.plugin_api import AccountType, User

    def make(user_id, admin=False):
        return User(
            id=user_id,
            username=f"name-{user_id}",
            email=f"{user_id}@test.com",
            password_hash="hash",
            account_type=AccountType.ADMIN if admin else AccountType.USER,
        )

    return make


@pytest.fixture
def allowed_group(monkeypatch):
    import src.plugin_api
    import src.plugin_api.groups

    def user_groups(user_id):
        return [{"id": group_id, "name": group_id, "is_system": False, "content_policy": None} for group_id in MEMBERSHIPS.get(user_id, [])]

    monkeypatch.setattr(src.plugin_api.groups, "get_user_groups", user_groups)

    def configure(group_id):
        rows = {} if group_id is None else {"allowed_group": SimpleNamespace(setting_value=group_id)}
        monkeypatch.setattr(
            src.plugin_api, "PluginRepository",
            lambda: SimpleNamespace(get_plugin_setting=lambda plugin_id, key: rows.get(key) if plugin_id == PLUGIN_ID else None),
        )

    return configure


def test_an_admin_can_train_with_or_without_an_allowed_group(make_user, allowed_group):
    admin = make_user(ADMIN, admin=True)

    allowed_group(TRAINERS)
    assert access.can_train(admin) is True
    allowed_group(None)
    assert access.can_train(admin) is True


def test_a_member_of_the_allowed_group_can_train(make_user, allowed_group):
    allowed_group(TRAINERS)

    assert access.can_train(make_user(MEMBER)) is True


def test_a_user_outside_the_allowed_group_cannot_train(make_user, allowed_group):
    allowed_group(TRAINERS)

    assert access.can_train(make_user(OUTSIDER)) is False


def test_without_an_allowed_group_only_admins_can_train(make_user, allowed_group):
    allowed_group(None)

    assert access.can_train(make_user(MEMBER)) is False
    assert access.can_train(make_user(OUTSIDER)) is False
    assert access.can_train(make_user(ADMIN, admin=True)) is True


def test_an_owner_and_an_admin_can_see_an_object_and_nobody_else(make_user):
    owner = make_user(MEMBER)

    assert access.can_see(owner, MEMBER) is True
    assert access.can_see(make_user(ADMIN, admin=True), MEMBER) is True
    assert access.can_see(make_user(OUTSIDER), MEMBER) is False
