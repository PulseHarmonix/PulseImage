"""Frame-accurate video trim endpoints.

Provides source info, rendered previews and final saved trims. Kept ranges are
frame-accurate: ``start_frame`` inclusive, ``end_frame`` exclusive.
"""
from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from services.video_trim_service import (
    VideoTrimError,
    get_trim_info,
    render_trim,
)

router = APIRouter()


def _error(exc: Exception, default_status: int = 500) -> JSONResponse:
    if isinstance(exc, VideoTrimError):
        return JSONResponse({"success": False, "error": str(exc)}, status_code=exc.status_code)
    return JSONResponse({"success": False, "error": str(exc)}, status_code=default_status)


async def _body(request: Request) -> dict:
    try:
        data = await request.json()
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


@router.post("/video-trim/info")
async def video_trim_info(request: Request):
    """Return source video details and a duration timecode."""
    data = await _body(request)
    asset_id = data.get("asset_id")
    if not asset_id:
        return JSONResponse({"success": False, "error": "asset_id required"}, status_code=400)

    try:
        result = await run_in_threadpool(get_trim_info, asset_id)
    except Exception as exc:
        return _error(exc)

    return {"success": True, **result}


@router.post("/video-trim/preview")
async def video_trim_preview(request: Request):
    """Render a preview MP4 for the kept ranges."""
    data = await _body(request)
    asset_id = data.get("asset_id")
    ranges = data.get("ranges")
    mode = data.get("mode")
    if not asset_id or not isinstance(ranges, list) or not ranges:
        return JSONResponse(
            {"success": False, "error": "asset_id and ranges required"}, status_code=400
        )

    try:
        result = await run_in_threadpool(render_trim, asset_id, ranges, mode, True)
    except Exception as exc:
        return _error(exc)

    return {"success": True, **result}


@router.post("/video-trim/save")
async def video_trim_save(request: Request):
    """Render the kept ranges and save them as a new video asset."""
    data = await _body(request)
    asset_id = data.get("asset_id")
    ranges = data.get("ranges")
    mode = data.get("mode")
    if not asset_id or not isinstance(ranges, list) or not ranges:
        return JSONResponse(
            {"success": False, "error": "asset_id and ranges required"}, status_code=400
        )

    try:
        result = await run_in_threadpool(render_trim, asset_id, ranges, mode, False)
    except Exception as exc:
        return _error(exc)

    return {"success": True, **result}
