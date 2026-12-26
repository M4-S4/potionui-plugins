import importlib
import sys
from types import SimpleNamespace

import pytest

from src.platform.security.api_scopes import ApiScope, required_scopes
from src.platform.version import POTIONUI_VERSION
from test_lora_trainer_support import PLUGIN_ID, PLUGIN_ROOT, forget_plugin_modules

READ_METHODS = {"GET", "HEAD"}
RUN_ACTIONS = {
    "/runs", "/runs/{run_id}/stop", "/runs/{run_id}/cancel", "/runs/{run_id}/resume", "/runs/{run_id}/finish", "/runs/{run_id}/extend", "/runs/{run_id}/load-test",
    "/runs/{run_id}/checkpoint", "/runs/{run_id}/sample", "/runs/{run_id}/periods",
    "/runs/{run_id}/checkpoints/{checkpoint_id}/samples",
}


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


def wanted_scope(prefix, route, method):
    if method in READ_METHODS:
        return ApiScope.READ
    if route.path.removeprefix(prefix) in RUN_ACTIONS:
        return ApiScope.GENERATE
    return ApiScope.CONTENT


def test_an_api_key_reads_with_the_read_scope_runs_with_the_generate_scope_and_writes_with_the_content_scope(backend):
    routes = backend.api.router.routes
    prefix = backend.api.router.prefix
    assert routes
    for route in routes:
        for method in route.methods:
            assert required_scopes(route, method) == {wanted_scope(prefix, route, method)}, f"{method} {route.path}"


def test_the_run_routes_are_declared_with_the_generate_scope_and_the_preflight_with_the_content_scope(backend):
    prefix = backend.api.router.prefix
    scopes = {(method, route.path.removeprefix(prefix)): required_scopes(route, method) for route in backend.api.router.routes for method in route.methods}

    assert {path: scopes[("POST", path)] for path in RUN_ACTIONS} == {path: {ApiScope.GENERATE} for path in RUN_ACTIONS}
    assert scopes[("POST", "/datasets/{dataset_id}/preflight")] == {ApiScope.CONTENT}
    assert scopes[("GET", "/runs/{run_id}/events")] == {ApiScope.READ}


def test_an_api_key_needs_the_read_scope_on_the_socket(backend):
    sockets = backend.api.ws_router.routes
    assert [route.path for route in sockets] == [f"/ws/plugins/{PLUGIN_ID}"]
    assert required_scopes(sockets[0], "GET") == {ApiScope.READ}


def test_the_core_these_tests_run_on_is_a_version_the_plugin_opens_training_on(backend):
    status = backend.compat.training_availability(backend.compat.core_version(SimpleNamespace(version=POTIONUI_VERSION)), False)
    assert status.available is True, status.reason
