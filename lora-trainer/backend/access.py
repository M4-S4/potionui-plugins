from src.plugin_api import AccountType, User
from src.plugin_api import groups as api_groups

from . import settings


def is_admin(user: User) -> bool:
    return user.account_type == AccountType.ADMIN


def can_train(user: User) -> bool:
    if is_admin(user):
        return True
    group_id = settings.allowed_group()
    if group_id is None:
        return False
    return any(group["id"] == group_id for group in api_groups.get_user_groups(user.id))


def can_see(user: User, owner_id: str) -> bool:
    return user.id == owner_id or is_admin(user)
