"""TV mode endpoints for continuous video shows."""
import os

from fastapi import APIRouter, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse

from services.tv_mode_service import (
    TvError,
    add_items,
    continue_channel,
    create_show,
    delete_item,
    delete_show,
    fault_channel,
    get_channel_state,
    get_show,
    get_state,
    list_shows,
    pause_channel,
    reorder_items,
    start_channel,
    stop_channel,
    update_item,
    update_show,
)

router = APIRouter()

HLS_FOLDER = "hls"
HLS_CONTENT_TYPE = "application/vnd.apple.mpegurl"


def _stable_playlist(session_id: str, started_at: float, text: str) -> str:
    base = int(started_at * 10)
    output: list[str] = []
    has_discontinuity = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#EXT-X-MEDIA-SEQUENCE:"):
            try:
                sequence = int(stripped.split(":", 1)[1])
            except ValueError:
                sequence = 0
            output.append(f"#EXT-X-MEDIA-SEQUENCE:{base + sequence}")
            output.append(f"#EXT-X-DISCONTINUITY-SEQUENCE:{base}")
            has_discontinuity = True
        elif stripped.startswith("#EXT-X-DISCONTINUITY-SEQUENCE"):
            continue
        elif stripped.startswith("#"):
            output.append(line)
        elif stripped:
            output.append(f"/hls/{session_id}/{stripped}")
        else:
            output.append(line)
    if not has_discontinuity:
        output.insert(1, f"#EXT-X-DISCONTINUITY-SEQUENCE:{base}")
    return "\n".join(output) + "\n"


def _error(exc: Exception, default_status: int = 500) -> JSONResponse:
    if isinstance(exc, TvError):
        return JSONResponse({"error": str(exc)}, status_code=exc.status_code)
    return JSONResponse({"error": str(exc)}, status_code=default_status)


async def _body(request: Request) -> dict:
    try:
        data = await request.json()
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


# === Channel ===

@router.get("/tv/channel")
async def get_tv_channel():
    """Return the persistent channel state derived from its UTC anchor."""
    return get_channel_state()


@router.get("/tv/hls/channel.m3u8")
async def get_tv_channel_hls():
    """Serve the active session playlist under one stable channel URL."""
    channel = get_channel_state().get("channel") or {}
    session_id = (channel.get("hls_session_id") or "").strip()
    if not session_id:
        return JSONResponse({"error": "No active HLS session"}, status_code=404)
    started_at = float(channel.get("hls_started_at") or 0.0)
    path = os.path.join(HLS_FOLDER, session_id, "index.m3u8")
    try:
        with open(path, "r", encoding="utf-8") as handle:
            text = handle.read()
    except OSError:
        return JSONResponse({"error": "HLS playlist not available"}, status_code=404)
    return Response(
        content=_stable_playlist(session_id, started_at, text),
        media_type=HLS_CONTENT_TYPE,
        headers={"Cache-Control": "no-cache"},
    )


@router.post("/tv/channel/start")
async def start_tv_channel(request: Request):
    """Start a normal show from its first item."""
    data = await _body(request)
    try:
        return start_channel(data.get("show_id") or "")
    except Exception as exc:
        return _error(exc)


@router.post("/tv/channel/continue")
async def continue_tv_channel(request: Request):
    """Resume the saved normal position at a fresh anchor."""
    await _body(request)
    try:
        return continue_channel()
    except Exception as exc:
        return _error(exc)


@router.post("/tv/channel/stop")
async def stop_tv_channel():
    """Go off air, saving the normal playhead."""
    try:
        return stop_channel()
    except Exception as exc:
        return _error(exc)


@router.post("/tv/channel/pause")
async def pause_tv_channel():
    """Toggle the pause show."""
    try:
        return pause_channel()
    except Exception as exc:
        return _error(exc)


@router.post("/tv/channel/fault")
async def fault_tv_channel():
    """Toggle the fault show."""
    try:
        return fault_channel()
    except Exception as exc:
        return _error(exc)


# === Shows ===

@router.get("/tv/shows")
async def get_tv_shows():
    """List TV shows, newest-created first."""
    return {"shows": list_shows()}


@router.post("/tv/shows")
async def create_tv_show(request: Request):
    """Create a new TV show."""
    data = await _body(request)
    try:
        show = create_show(data.get("title") or "Untitled TV Show")
    except Exception as exc:
        return _error(exc)
    return {"show": show}


@router.get("/tv/shows/{show_id}")
async def get_tv_show(show_id: str):
    """Return a show with its ordered items."""
    show = get_show(show_id)
    if not show:
        return JSONResponse({"error": "TV show not found"}, status_code=404)
    return show


@router.get("/tv/shows/{show_id}/state")
async def get_tv_show_state(show_id: str):
    """Return the lightweight polling payload for a running stream."""
    state = get_state(show_id)
    if not state:
        return JSONResponse({"error": "TV show not found"}, status_code=404)
    return state


@router.patch("/tv/shows/{show_id}")
async def update_tv_show(show_id: str, request: Request):
    """Update a show's title and/or settings."""
    data = await _body(request)
    try:
        show = update_show(show_id, data)
    except Exception as exc:
        return _error(exc)
    if not show:
        return JSONResponse({"error": "TV show not found"}, status_code=404)
    return {"show": show}


@router.delete("/tv/shows/{show_id}")
async def delete_tv_show(show_id: str):
    """Delete a show and all of its items."""
    if not delete_show(show_id):
        return JSONResponse({"error": "TV show not found"}, status_code=404)
    return {"success": True}


# === Items ===

@router.post("/tv/shows/{show_id}/items")
async def add_tv_show_items(show_id: str, request: Request):
    """Append one or more Library video assets to a show."""
    data = await _body(request)
    asset_ids = data.get("asset_ids")
    if isinstance(asset_ids, list):
        asset_ids = list(asset_ids)
    else:
        asset_ids = []
    single = data.get("asset_id")
    if isinstance(single, str) and single.strip() and single not in asset_ids:
        asset_ids.append(single)
    try:
        items = await run_in_threadpool(add_items, show_id, asset_ids)
    except Exception as exc:
        return _error(exc)
    if items is None:
        return JSONResponse({"error": "TV show not found"}, status_code=404)
    return {"items": items}


@router.patch("/tv/items/{item_id}")
async def update_tv_item(item_id: str, request: Request):
    """Update an item's start/end captions."""
    data = await _body(request)
    try:
        item = update_item(item_id, data)
    except Exception as exc:
        return _error(exc)
    if not item:
        return JSONResponse({"error": "TV item not found"}, status_code=404)
    return {"item": item}


@router.delete("/tv/items/{item_id}")
async def delete_tv_item(item_id: str):
    """Delete an item and renumber the remaining ones."""
    if not delete_item(item_id):
        return JSONResponse({"error": "TV item not found"}, status_code=404)
    return {"success": True}


@router.post("/tv/shows/{show_id}/reorder")
async def reorder_tv_show_items(show_id: str, request: Request):
    """Reorder a show's items with a full permutation of item IDs."""
    data = await _body(request)
    try:
        reorder_items(show_id, data.get("item_ids") or [])
    except Exception as exc:
        return _error(exc)
    return {"success": True}
