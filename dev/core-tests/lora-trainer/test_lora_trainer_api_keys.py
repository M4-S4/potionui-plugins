import importlib
import sys
from types import SimpleNamespace

import pytest

from src.platform.security.api_scopes import ApiScope, required_scopes
from src.platform.version import POTIONUI_VERSION
from test_lora_trainer_support import PLUGIN_ROOT, forget_plugin_modules

READ_METHODS = {"GET", "HEAD"}


@pytest.fixture
def backend():
    path = list(sys.path)
    forget_plugin_modules()
    sys.path.insert(0, str(PLUGIN_ROOT))
    importlib.invalidate_caches()
    try:
        yield SimpleNamespace(api=importlib.import_module("backend.api"), compat=importlib.import_module("backend.compat"))
    finally:
        forget_plugin_modules()
        sys.path[:] = path


def test_an_api_key_needs_the_read_scope_to_read_and_the_content_scope_to_write_on_every_route(backend):
    routes = backend.api.router.routes
    assert routes
    for route in routes:
        for method in route.methods:
            wanted = ApiScope.READ if method in READ_METHODS else ApiScope.CONTENT
            assert required_scopes(route, method) == {wanted}, f"{method} {route.path}"


def test_the_core_these_tests_run_on_is_a_version_the_plugin_opens_training_on(backend):
    status = backend.compat.training_availability(backend.compat.core_version(SimpleNamespace(version=POTIONUI_VERSION)), False)
    assert status.available is True, status.reason
