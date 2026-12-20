import shutil

import pytest
from backend import tables
from PIL import Image

from .conftest import store_settings

TRAINERS = "group-trainers"
OWNER = "owner-1"
OTHER = "other-1"
OUTSIDER = "outsider-1"
ADMIN = "admin-1"
MEMBERS = (OWNER, OTHER)
RED = (255, 0, 0)
LIBRARY_KIND = "library"


def make_user(user_id, admin=False):
    from src.plugin_api import AccountType, User

    return User(
        id=user_id,
        username=f"name-{user_id}",
        email=f"{user_id}@test.com",
        password_hash="hash",
        account_type=AccountType.ADMIN if admin else AccountType.USER,
    )


class FakeLibrary:
    def __init__(self, directory):
        self.directory = directory
        self.entries = {}

    def image(self, owner_id, name, image_format="PNG", size=(16, 16), color=RED):
        self.directory.mkdir(parents=True, exist_ok=True)
        path = self.directory / name
        Image.new("RGB", size, color).save(path, format=image_format)
        return self.register(owner_id, name, "image")

    def file(self, owner_id, name, content, media_type):
        self.directory.mkdir(parents=True, exist_ok=True)
        (self.directory / name).write_bytes(content)
        return self.register(owner_id, name, media_type)

    def register(self, owner_id, name, media_type):
        self.entries[name] = (owner_id, self.directory / name, media_type)
        return {"kind": LIBRARY_KIND, "item_id": name}

    def delete(self, ref):
        self.entries[ref["item_id"]][1].unlink()

    def resolve(self, user, ref):
        from src.plugin_api.media import MediaRefError

        if not isinstance(ref, dict) or set(ref) != {"kind", "item_id"} or ref["kind"] != LIBRARY_KIND:
            raise MediaRefError("invalid_ref", "Unsupported media reference")
        owner_id, path, media_type = self.entries.get(ref["item_id"], (None, None, None))
        if owner_id is None or owner_id != getattr(user, "id", None) or not path.is_file():
            raise MediaRefError("not_found", "The referenced media is not available")
        return {"value": f"uploads/{path.name}", "media_type": media_type, "original_filename": path.name, "origin": None}

    def copy(self, user, ref, target):
        self.resolve(user, ref)
        shutil.copyfile(self.entries[ref["item_id"]][1], target)


@pytest.fixture
def library(tmp_path, monkeypatch):
    from src.plugin_api import media

    fake = FakeLibrary(tmp_path / "library")
    monkeypatch.setattr(media, "resolve_media_ref", fake.resolve)
    monkeypatch.setattr(media, "copy_media_file", fake.copy)
    monkeypatch.setattr(media, "detect_faces", lambda images, min_score=0.5: [[] for _image in images])
    return fake


@pytest.fixture
def trainers(monkeypatch, plugin_db, roots):
    import src.plugin_api.groups

    def user_groups(user_id):
        return [{"id": TRAINERS, "name": TRAINERS, "is_system": False, "content_policy": None}] if user_id in MEMBERS else []

    store_settings(monkeypatch, {"allowed_group": TRAINERS})
    monkeypatch.setattr(src.plugin_api.groups, "get_user_groups", user_groups)
    tables.create_tables()
    return plugin_db
