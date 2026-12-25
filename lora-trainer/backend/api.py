from dataclasses import replace

from fastapi import APIRouter, Depends, Request, WebSocket

from src.plugin_api import User, get_current_active_user
from src.plugin_api.identity import ApiScope, key_access, key_scope

from . import PLUGIN_ID, PLUGIN_VERSION, access, compat, gpu_guard, preflight, routes_captions, routes_datasets, routes_results, routes_runs, ws
from .recipes import RECIPES

router = APIRouter(
    prefix=f"/api/plugins/{PLUGIN_ID}",
    tags=[PLUGIN_ID],
    dependencies=[key_access(read=ApiScope.READ, write=ApiScope.CONTENT)],
)


@router.get("/status")
async def status(request: Request, current_user: User = Depends(get_current_active_user)):
    training = compat.training_status(request.app)
    if training.available and not gpu_guard.has_card():
        training = replace(training, available=False, reason=preflight.NO_GPU, families=())
    return {
        "success": True,
        "data": {
            "plugin": PLUGIN_ID,
            "version": PLUGIN_VERSION,
            "core_version": training.core_version,
            "can_train": access.can_train(current_user),
            "training": {"available": training.available, "reason": training.reason, "families": list(training.families)},
            "recipes": [recipe.shown() for recipe in RECIPES.values()],
        },
    }


router.include_router(routes_datasets.router)
router.include_router(routes_captions.router)
router.include_router(routes_runs.router)
router.include_router(routes_results.router)

ws_router = APIRouter()


@ws_router.websocket(ws.SOCKET_PATH, dependencies=[key_scope(ApiScope.READ)])
async def socket(websocket: WebSocket):
    await ws.serve(websocket)
