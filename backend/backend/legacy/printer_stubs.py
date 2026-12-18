"""Stub responses for the other /v3/hub/* endpoints the printer calls.

Return `code=0, msg="ok", data={}` for anything benign so the printer
is happy and keeps running. Over time, replace each stub with real
behavior as features land.
"""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Request

from .models import HubBaseResp

log = logging.getLogger(__name__)
router = APIRouter()

# Endpoints observed in maker_app_sample strings. All default to code=0,
# empty data. Overrides can be added one at a time.
STUB_PATHS = [
    "/v3/hub/query_device_info",
    "/v3/hub/get_hub_params",
    "/v3/hub/upload_hub_params",
    "/v3/hub/update_hub_info",
    "/v3/hub/bind_fdm",
    "/v3/hub/bind_hub_fast",
    "/v3/hub/unbind_accessories",
    "/v3/hub/get_p2p_connectinfo",
    "/v3/hub/acl_flow",
    "/v3/hub/cms/get_print_stop_reason",
    "/v3/hub/news_center/get_error_code_config",
    "/v3/hub/feedback/quick_create",
    "/v3/hub/complete_task_image",
    "/v3/hub/cloud/get_uptoken_general",
    "/v3/hub/logging/get_up_token",
    "/v3/hub/logging/upload_events",
    "/v3/hub/logging/upload_log",
    "/v3/hub/maker_diary/add",
    "/v3/hub/upload_ai_alert",
    "/v3/hub/upload_maker_part",
    "/v3/hub/upload_model_layer",
    "/v3/hub/start_fdm_task",
    "/v3/hub/stop_fdm_task",
    "/v3/hub/start_cloud_slice",
    "/v3/hub/stop_cloud_slice",
    "/v3/hub/get_cloud_slice_progress",
    "/v3/apppush/device_notification",
    "/v3/apppush/hub/read_news",
    "/v3/apppush/hub/upload_news",
]


async def _stub(request: Request) -> HubBaseResp:
    body: Any = None
    if request.headers.get("content-length") not in (None, "0"):
        try:
            body = await request.json()
        except Exception:
            body = await request.body()
    log.info("stub %s %s body=%s", request.method, request.url.path, body)
    return HubBaseResp(code=0, msg="ok", data={})


for _p in STUB_PATHS:
    # Register the SAME handler for GET+POST on each path.
    router.add_api_route(_p, _stub, methods=["GET", "POST"], response_model=HubBaseResp)
