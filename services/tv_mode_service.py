"""TV mode persistence for continuous video shows.

A show is an ordered list of Library video assets played at full length by the
frontend player. Mutations bump the show revision so a running stream can apply
live edits at the next video boundary.
"""
from __future__ import annotations

import json
import os
import sqlite3
import time
import uuid
from datetime import datetime
from typing import Any, Optional

from services.database_service import get_db
from services.generation_service import get_asset_by_id
from services.video_frame_service import IMAGES_FOLDER, VIDEOS_FOLDER, probe_video

DEFAULT_SETTINGS = {
    "loop": True,
    "logo_enabled": False,
    "logo_asset_id": "",
    "logo_filename": "",
    "logo_transparent_filename": "",
    "logo_opacity": 0.7,
    "logo_position": "bottom-right",
    "logo_x": 95,
    "logo_y": 95,
    "logo_size": 10,
}

LOGO_POSITIONS = (
    "top-left",
    "top-center",
    "top-right",
    "center-left",
    "center",
    "center-right",
    "bottom-left",
    "bottom-center",
    "bottom-right",
)
LOGO_POSITION_COORDS = {
    "top-left": (5, 5),
    "top-center": (50, 5),
    "top-right": (95, 5),
    "center-left": (5, 50),
    "center": (50, 50),
    "center-right": (95, 50),
    "bottom-left": (5, 95),
    "bottom-center": (50, 95),
    "bottom-right": (95, 95),
}
DEFAULT_LOGO_POSITION = "bottom-right"
CAPTION_MAX_LENGTH = 200
LOGO_SIZE_MIN = 1
LOGO_SIZE_MAX = 100
LOGO_COORD_MIN = -25.0
LOGO_COORD_MAX = 125.0
LOGO_ALPHA_THRESHOLD = 8
VIDEO_EXTENSIONS = (".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v", ".wmv", ".flv")
IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")
TV_ROLES = ("normal", "pause", "fault")
CHANNEL_MODES = ("off_air", "normal", "pause", "fault")
CHANNEL_STATE_ID = 1


class TvError(Exception):
    """Base error carrying an HTTP status for router responses."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


# === Small helpers ===

def _now() -> str:
    return datetime.utcnow().isoformat()


def _parse_json(value: Any, default):
    if value is None:
        return default
    if isinstance(value, (dict, list)):
        return value
    try:
        return json.loads(value)
    except Exception:
        return default


def _as_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _to_float(value: Any, default: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _to_int(value: Any, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _to_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        if value == 1:
            return True
        if value == 0:
            return False
        return default
    text = _as_text(value).lower()
    if text in ("true", "1"):
        return True
    if text in ("false", "0"):
        return False
    return default


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _normalize_role(value: Any) -> str:
    role = _as_text(value).lower()
    return role if role in TV_ROLES else "normal"


def _caption(value: Any) -> str:
    return _as_text(value)[:CAPTION_MAX_LENGTH]


def _is_video(asset: dict) -> bool:
    if (asset.get("type") or "").lower() == "video":
        return True
    filename = _as_text(asset.get("filename")).lower()
    return filename.endswith(VIDEO_EXTENSIONS)


def _is_image(asset: dict) -> bool:
    if (asset.get("type") or "").lower() == "image":
        return True
    filename = _as_text(asset.get("filename")).lower()
    return filename.endswith(IMAGE_EXTENSIONS)


def _transparent_logo_filename(asset_id: str) -> str:
    return f"tv-logo-{_as_text(asset_id)}.png"


def _logo_alpha(image):
    from PIL import ImageChops

    span = 255 - LOGO_ALPHA_THRESHOLD
    lut = [
        max(0, min(255, int((value - LOGO_ALPHA_THRESHOLD) * 255 / span)))
        for value in range(256)
    ]
    alpha = image.convert("L").point(lut)
    if "A" in image.getbands():
        alpha = ImageChops.multiply(alpha, image.getchannel("A"))
    return alpha


def ensure_transparent_logo(asset_id: str, source_filename: str) -> str:
    """Return the white-on-transparent logo filename, generating it when stale."""
    asset_id = _as_text(asset_id)
    source_filename = _as_text(source_filename)
    if not asset_id or not source_filename:
        return ""
    source_path = os.path.join(IMAGES_FOLDER, source_filename)
    out_filename = _transparent_logo_filename(asset_id)
    out_path = os.path.join(IMAGES_FOLDER, out_filename)
    try:
        source_mtime = os.path.getmtime(source_path)
    except OSError:
        return ""
    try:
        if os.path.exists(out_path) and os.path.getmtime(out_path) >= source_mtime:
            return out_filename
    except OSError:
        pass
    try:
        from PIL import Image

        with Image.open(source_path) as source:
            rgba = source.convert("RGBA")
        alpha = _logo_alpha(rgba)
        transparent = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
        transparent.putalpha(alpha)
        os.makedirs(IMAGES_FOLDER, exist_ok=True)
        transparent.save(out_path, "PNG")
        return out_filename
    except Exception:
        try:
            if os.path.exists(out_path):
                os.remove(out_path)
        except OSError:
            pass
        return ""


def normalize_settings(raw) -> dict:
    """Merge settings onto defaults and clamp/validate user values."""
    data = raw if isinstance(raw, dict) else {}
    position = _as_text(data.get("logo_position")).lower() or DEFAULT_LOGO_POSITION
    if position not in LOGO_POSITIONS:
        position = DEFAULT_LOGO_POSITION
    default_x, default_y = LOGO_POSITION_COORDS[position]
    logo_x = default_x
    logo_y = default_y
    if data.get("logo_x") is not None:
        logo_x = _clamp(
            _to_float(data.get("logo_x"), default_x), LOGO_COORD_MIN, LOGO_COORD_MAX
        )
    if data.get("logo_y") is not None:
        logo_y = _clamp(
            _to_float(data.get("logo_y"), default_y), LOGO_COORD_MIN, LOGO_COORD_MAX
        )
    return {
        "loop": _to_bool(data.get("loop"), True),
        "logo_enabled": _to_bool(data.get("logo_enabled"), False),
        "logo_asset_id": _as_text(data.get("logo_asset_id")),
        "logo_filename": _as_text(data.get("logo_filename")),
        "logo_transparent_filename": _as_text(
            data.get("logo_transparent_filename")
        ),
        "logo_opacity": _clamp(
            _to_float(data.get("logo_opacity"), 0.7), 0.0, 1.0
        ),
        "logo_position": position,
        "logo_x": logo_x,
        "logo_y": logo_y,
        "logo_size": _clamp(
            _to_float(data.get("logo_size"), 10), LOGO_SIZE_MIN, LOGO_SIZE_MAX
        ),
    }


# === Serialization ===

def _resolve_logo(conn, settings: dict) -> dict:
    """Resolve the logo filename from its asset id for the given settings."""
    logo_asset_id = _as_text(settings.get("logo_asset_id"))
    if not logo_asset_id:
        settings["logo_transparent_filename"] = ""
        return settings
    row = conn.execute(
        "SELECT filename FROM generations WHERE id = ?", (logo_asset_id,)
    ).fetchone()
    filename = _as_text(row["filename"]) if row else ""
    if not filename:
        settings["logo_asset_id"] = ""
        settings["logo_filename"] = ""
        settings["logo_transparent_filename"] = ""
        settings["logo_enabled"] = False
        return settings
    settings["logo_asset_id"] = logo_asset_id
    settings["logo_filename"] = filename
    settings["logo_transparent_filename"] = ensure_transparent_logo(
        logo_asset_id, filename
    )
    return settings


def _show_dict(row) -> dict:
    data = dict(row)
    data["role"] = _normalize_role(data.get("role"))
    data["settings"] = normalize_settings(_parse_json(data.get("settings"), {}))
    data["revision"] = _to_int(data.get("revision"), 0)
    data["item_count"] = _to_int(data.get("item_count"), 0)
    data["total_duration"] = _to_float(data.get("total_duration"), 0.0)
    return data


def _item_dict(row) -> dict:
    data = dict(row)
    asset_id = data.get("asset_id") or ""
    stored_filename = data.get("filename") or ""
    gen_filename = data.get("gen_filename") or ""
    filename = gen_filename or stored_filename
    prompt = data.get("gen_prompt") or ""
    metadata = _parse_json(data.get("gen_metadata"), {})
    name = ""
    if isinstance(metadata, dict):
        name = _as_text(metadata.get("name"))
    if not name:
        name = prompt or os.path.splitext(os.path.basename(filename))[0]
    asset_exists = (
        bool(data.get("gen_id"))
        and bool(filename)
        and os.path.exists(os.path.join(VIDEOS_FOLDER, filename))
    )
    return {
        "id": data.get("id") or "",
        "show_id": data.get("show_id") or "",
        "item_number": _to_int(data.get("item_number"), 0),
        "asset_id": asset_id,
        "filename": filename,
        "duration": _to_float(data.get("duration"), 0.0),
        "start_caption": data.get("start_caption") or "",
        "end_caption": data.get("end_caption") or "",
        "start_subcaption": data.get("start_subcaption") or "",
        "end_subcaption": data.get("end_subcaption") or "",
        "created": data.get("created") or "",
        "last_updated": data.get("last_updated") or "",
        "name": name,
        "prompt": prompt,
        "type": data.get("gen_type") or ("video" if asset_id else ""),
        "asset_type": data.get("gen_type") or ("video" if asset_id else ""),
        "asset_exists": asset_exists,
    }


# === Queries ===

_ITEM_SELECT = (
    "SELECT i.*, g.id AS gen_id, g.filename AS gen_filename, "
    "g.prompt AS gen_prompt, g.type AS gen_type, g.metadata AS gen_metadata "
    "FROM tv_show_items i LEFT JOIN generations g ON g.id = i.asset_id "
)

_SHOW_SELECT = (
    "SELECT s.*, "
    "(SELECT COUNT(*) FROM tv_show_items i WHERE i.show_id = s.id) AS item_count, "
    "(SELECT COALESCE(SUM(i.duration), 0) FROM tv_show_items i "
    "WHERE i.show_id = s.id) AS total_duration "
    "FROM tv_shows s "
)


def _get_show_row(conn, show_id: str):
    return conn.execute(_SHOW_SELECT + "WHERE s.id = ?", (show_id,)).fetchone()


def _get_items(conn, show_id: str) -> list[dict]:
    rows = conn.execute(
        _ITEM_SELECT + "WHERE i.show_id = ? ORDER BY i.item_number ASC",
        (show_id,),
    ).fetchall()
    return [_item_dict(r) for r in rows]


def _get_item(conn, item_id: str) -> Optional[dict]:
    row = conn.execute(_ITEM_SELECT + "WHERE i.id = ?", (item_id,)).fetchone()
    return _item_dict(row) if row else None


def _bump_revision(conn, show_id: str, now: str) -> None:
    conn.execute(
        "UPDATE tv_shows SET revision = revision + 1, last_updated = ? WHERE id = ?",
        (now, show_id),
    )


def _renumber_items(conn, show_id: str) -> None:
    rows = conn.execute(
        "SELECT id FROM tv_show_items WHERE show_id = ? ORDER BY item_number ASC",
        (show_id,),
    ).fetchall()
    for index, row in enumerate(rows, start=1):
        conn.execute(
            "UPDATE tv_show_items SET item_number = ? WHERE id = ?",
            (-index, row["id"]),
        )
    for index, row in enumerate(rows, start=1):
        conn.execute(
            "UPDATE tv_show_items SET item_number = ? WHERE id = ?",
            (index, row["id"]),
        )


# === Show CRUD ===

def list_shows() -> list[dict]:
    """Return every TV show, newest-created first."""
    conn = get_db()
    rows = conn.execute(
        _SHOW_SELECT + "ORDER BY s.created DESC, s.title ASC"
    ).fetchall()
    shows = []
    for row in rows:
        show = _show_dict(row)
        show["settings"] = _resolve_logo(conn, show["settings"])
        shows.append(show)
    conn.close()
    return shows


def create_show(title: str) -> dict:
    """Create a TV show with default settings."""
    show_id = str(uuid.uuid4())
    now = _now()
    title = _as_text(title) or "Untitled TV Show"
    settings = normalize_settings(DEFAULT_SETTINGS)
    conn = get_db()
    conn.execute(
        "INSERT INTO tv_shows (id, title, role, settings, revision, created, last_updated) "
        "VALUES (?, ?, 'normal', ?, 0, ?, ?)",
        (show_id, title, json.dumps(settings), now, now),
    )
    conn.commit()
    row = _get_show_row(conn, show_id)
    conn.close()
    return _show_dict(row)


def get_show(show_id: str) -> Optional[dict]:
    """Return a show with its ordered items."""
    conn = get_db()
    row = _get_show_row(conn, show_id)
    if not row:
        conn.close()
        return None
    items = _get_items(conn, show_id)
    show = _show_dict(row)
    show["settings"] = _resolve_logo(conn, show["settings"])
    conn.close()
    show["item_count"] = len(items)
    show["total_duration"] = round(sum(item["duration"] for item in items), 3)
    return {"show": show, "items": items}


def get_state(show_id: str) -> Optional[dict]:
    """Return the lightweight polling payload for a running stream."""
    conn = get_db()
    row = conn.execute(
        "SELECT id, revision, settings, last_updated FROM tv_shows WHERE id = ?",
        (show_id,),
    ).fetchone()
    if not row:
        conn.close()
        return None
    item_rows = conn.execute(
        "SELECT id FROM tv_show_items WHERE show_id = ? ORDER BY item_number ASC",
        (show_id,),
    ).fetchall()
    settings = normalize_settings(_parse_json(row["settings"], {}))
    settings = _resolve_logo(conn, settings)
    conn.close()
    return {
        "revision": _to_int(row["revision"], 0),
        "settings": settings,
        "item_ids": [r["id"] for r in item_rows],
        "last_updated": row["last_updated"] or "",
    }


def update_show(show_id: str, data: dict) -> Optional[dict]:
    """Update a show's title and/or settings, bumping the revision."""
    data = data or {}
    conn = get_db()
    row = conn.execute(
        "SELECT * FROM tv_shows WHERE id = ?", (show_id,)
    ).fetchone()
    if not row:
        conn.close()
        return None

    fields: list[str] = []
    values: list = []
    if "role" in data:
        role = _as_text(data.get("role")).lower()
        if role not in TV_ROLES:
            conn.close()
            raise TvError("Role must be normal, pause or fault")
        if role in ("pause", "fault"):
            conn.execute(
                "UPDATE tv_shows SET role = 'normal', revision = revision + 1, "
                "last_updated = ? WHERE role = ? AND id != ?",
                (_now(), role, show_id),
            )
        fields.append("role = ?")
        values.append(role)
    if "title" in data:
        fields.append("title = ?")
        values.append(_as_text(data.get("title")) or "Untitled TV Show")
    if "settings" in data and isinstance(data.get("settings"), dict):
        incoming = data["settings"]
        current = normalize_settings(_parse_json(row["settings"], {}))
        merged = dict(current)
        merged.update(incoming)
        if "logo_position" in incoming:
            if "logo_x" not in incoming:
                merged.pop("logo_x", None)
            if "logo_y" not in incoming:
                merged.pop("logo_y", None)
        settings = normalize_settings(merged)
        if "logo_asset_id" in incoming:
            logo_asset_id = settings.get("logo_asset_id") or ""
            if logo_asset_id:
                asset = get_asset_by_id(logo_asset_id)
                if not asset:
                    conn.close()
                    raise TvError("Logo asset not found", 404)
                if not _is_image(asset):
                    conn.close()
                    raise TvError("Logo asset must be an image")
                filename = _as_text(asset.get("filename"))
                if not filename or not os.path.exists(
                    os.path.join(IMAGES_FOLDER, filename)
                ):
                    conn.close()
                    raise TvError("Logo file missing", 404)
                settings["logo_asset_id"] = logo_asset_id
                settings["logo_filename"] = filename
                settings["logo_transparent_filename"] = ensure_transparent_logo(
                    logo_asset_id, filename
                )
            else:
                settings["logo_asset_id"] = ""
                settings["logo_filename"] = ""
                settings["logo_transparent_filename"] = ""
        else:
            settings = _resolve_logo(conn, settings)
        fields.append("settings = ?")
        values.append(json.dumps(settings))

    if not fields:
        row = _get_show_row(conn, show_id)
        conn.close()
        return _show_dict(row) if row else None

    fields.append("revision = revision + 1")
    fields.append("last_updated = ?")
    values.append(_now())
    values.append(show_id)
    conn.execute(
        f"UPDATE tv_shows SET {', '.join(fields)} WHERE id = ?", values
    )
    conn.commit()
    row = _get_show_row(conn, show_id)
    conn.close()
    return _show_dict(row) if row else None


def delete_show(show_id: str) -> bool:
    """Delete a show and all of its items."""
    conn = get_db()
    row = conn.execute(
        "SELECT id FROM tv_shows WHERE id = ?", (show_id,)
    ).fetchone()
    if not row:
        conn.close()
        return False
    conn.execute("DELETE FROM tv_show_items WHERE show_id = ?", (show_id,))
    conn.execute("DELETE FROM tv_shows WHERE id = ?", (show_id,))
    conn.commit()
    conn.close()
    return True


# === Channel state ===

def _ensure_channel_row(conn):
    cur = conn.execute(
        "INSERT OR IGNORE INTO tv_channel_state (id) VALUES (?)",
        (CHANNEL_STATE_ID,),
    )
    if cur.rowcount:
        conn.commit()
    return conn.execute(
        "SELECT * FROM tv_channel_state WHERE id = ?", (CHANNEL_STATE_ID,)
    ).fetchone()


def _first_item(conn, show_id: str) -> Optional[dict]:
    row = conn.execute(
        _ITEM_SELECT + "WHERE i.show_id = ? ORDER BY i.item_number ASC LIMIT 1",
        (show_id,),
    ).fetchone()
    return _item_dict(row) if row else None


def _role_show_id(conn, role: str) -> str:
    row = conn.execute(
        "SELECT id FROM tv_shows WHERE role = ? "
        "ORDER BY created DESC, title ASC LIMIT 1",
        (role,),
    ).fetchone()
    return _as_text(row["id"]) if row else ""


def _item_duration(item: dict) -> float:
    return max(0.0, _to_float(item.get("duration"), 0.0))


def _compute_item_at(items: list[dict], start_index: int, position: float, loop: bool):
    if not items:
        return None, 0.0
    start_index = max(0, min(start_index, len(items) - 1))
    if loop:
        ordered = items[start_index:] + items[:start_index]
    else:
        ordered = items[start_index:]
    playable = [item for item in ordered if _item_duration(item) > 0]
    if not playable:
        return None, 0.0
    total = sum(_item_duration(item) for item in playable)
    if loop:
        position = position % total if total > 0 else 0.0
    elif position >= total:
        return None, 0.0
    for item in playable:
        duration = _item_duration(item)
        if position < duration:
            return item, position
        position -= duration
    if loop:
        return playable[0], 0.0
    return None, 0.0


def _compute_playhead(conn, row, now: float):
    mode = _as_text(row["mode"]).lower()
    if mode not in ("normal", "pause", "fault"):
        return None, None, 0.0
    show_id = _as_text(row["active_show_id"])
    if not show_id:
        return None, None, 0.0
    show_row = _get_show_row(conn, show_id)
    if not show_row:
        return None, None, 0.0
    items = _get_items(conn, show_id)
    if not items:
        return None, None, 0.0

    anchor_at = _to_float(row["active_anchor_at"], 0.0)
    anchor_offset = _to_float(row["active_anchor_offset"], 0.0)
    elapsed = now - anchor_at if anchor_at > 0 else 0.0
    position = anchor_offset + max(0.0, elapsed)

    start_index = 0
    active_item_id = _as_text(row["active_item_id"])
    if active_item_id:
        for index, item in enumerate(items):
            if item["id"] == active_item_id:
                start_index = index
                break
        else:
            active_item_id = ""
    if not active_item_id:
        active_number = _to_int(row["active_item_number"], 0)
        if active_number:
            for index, item in enumerate(items):
                if item["item_number"] == active_number:
                    start_index = index
                    break

    show = _show_dict(show_row)
    show["settings"] = _resolve_logo(conn, show["settings"])
    loop = bool(show["settings"].get("loop")) if mode == "normal" else True
    item, offset = _compute_item_at(items, start_index, position, loop)
    return show, item, offset


def _channel_dict(conn, row, now: float) -> dict:
    mode = _as_text(row["mode"]).lower()
    if mode not in CHANNEL_MODES:
        mode = "off_air"
    show = None
    item = None
    offset = 0.0
    if mode != "off_air":
        show, item, offset = _compute_playhead(conn, row, now)
        if not item:
            mode = "off_air"
            show = None
            offset = 0.0
    resume_show_id = _as_text(row["resume_show_id"])
    resume_valid = _to_int(row["resume_valid"], 0)
    return {
        "mode": mode,
        "version": _to_int(row["version"], 0),
        "server_time": now,
        "show": show,
        "item": item,
        "offset_seconds": round(float(offset), 3),
        "resume_available": bool(resume_valid) and bool(resume_show_id),
        "resume_show_id": resume_show_id,
        "resume_item_id": _as_text(row["resume_item_id"]),
        "resume_offset": round(_to_float(row["resume_offset"], 0.0), 3),
        "pause_show_id": _role_show_id(conn, "pause"),
        "fault_show_id": _role_show_id(conn, "fault"),
        "hls_url": _as_text(row["hls_url"]),
        "hls_session_id": _as_text(row["hls_session_id"]),
        "hls_item_id": _as_text(row["hls_item_id"]),
        "hls_mode": _as_text(row["hls_mode"]),
        "hls_started_at": round(_to_float(row["hls_started_at"], 0.0), 3),
    }


def _contract(conn, now: Optional[float] = None) -> dict:
    row = _ensure_channel_row(conn)
    return {
        "success": True,
        "channel": _channel_dict(conn, row, time.time() if now is None else now),
    }


def _hls_clear_updates() -> dict:
    return {
        "hls_session_id": "",
        "hls_item_id": "",
        "hls_mode": "",
        "hls_url": "",
        "hls_started_at": 0.0,
    }


def _update_channel(conn, updates: dict) -> None:
    fields = [f"{key} = ?" for key in updates]
    values = list(updates.values())
    if not fields:
        fields.append("mode = mode")
    conn.execute(
        f"UPDATE tv_channel_state SET {', '.join(fields)}, "
        "version = version + 1, updated_at = ? WHERE id = ?",
        values + [_now(), CHANNEL_STATE_ID],
    )


def _resume_updates(conn, row, now: float) -> dict:
    if not _to_int(row["resume_valid"], 0) or not _as_text(row["resume_show_id"]):
        raise TvError("No resume available")
    show_id = _as_text(row["resume_show_id"])
    if not _get_show_row(conn, show_id):
        raise TvError("Resume show not found", 404)
    return {
        "mode": "normal",
        "active_show_id": show_id,
        "active_item_id": _as_text(row["resume_item_id"]),
        "active_item_number": _to_int(row["resume_item_number"], 0),
        "active_anchor_at": now,
        "active_anchor_offset": _to_float(row["resume_offset"], 0.0),
        "resume_show_id": "",
        "resume_item_id": "",
        "resume_item_number": 0,
        "resume_offset": 0.0,
        "resume_valid": 0,
    }


def _save_resume_updates(conn, row, now: float) -> dict:
    show, item, offset = _compute_playhead(conn, row, now)
    if show and item:
        return {
            "resume_show_id": show["id"],
            "resume_item_id": item["id"],
            "resume_item_number": item["item_number"],
            "resume_offset": offset,
            "resume_valid": 1,
        }
    return {
        "resume_show_id": "",
        "resume_item_id": "",
        "resume_item_number": 0,
        "resume_offset": 0.0,
        "resume_valid": 0,
    }


def _role_show_updates(conn, role: str, now: float) -> dict:
    show_id = _role_show_id(conn, role)
    if not show_id:
        raise TvError(f"No {role} show configured")
    item = _first_item(conn, show_id)
    if not item:
        raise TvError(f"{role.title()} show has no items")
    return {
        "mode": role,
        "active_show_id": show_id,
        "active_item_id": item["id"],
        "active_item_number": item["item_number"],
        "active_anchor_at": now,
        "active_anchor_offset": 0.0,
    }


def get_channel_state() -> dict:
    """Return the server-authoritative channel state derived from its anchor."""
    conn = get_db()
    try:
        row = _ensure_channel_row(conn)
        return _contract(conn, time.time())
    finally:
        conn.close()


def set_channel_hls(
    session_id: str, item_id: str, mode: str, url: str, started_at: float
) -> None:
    """Store the active baked HLS session for the current channel item."""
    conn = get_db()
    try:
        _ensure_channel_row(conn)
        conn.execute(
            "UPDATE tv_channel_state SET hls_session_id = ?, hls_item_id = ?, "
            "hls_mode = ?, hls_url = ?, hls_started_at = ? WHERE id = ?",
            (
                _as_text(session_id),
                _as_text(item_id),
                _as_text(mode),
                _as_text(url),
                _to_float(started_at, 0.0),
                CHANNEL_STATE_ID,
            ),
        )
        conn.commit()
    finally:
        conn.close()


def clear_channel_hls() -> None:
    """Drop the active HLS session so viewers wait for the next one."""
    conn = get_db()
    try:
        _ensure_channel_row(conn)
        conn.execute(
            "UPDATE tv_channel_state SET hls_session_id = '', hls_item_id = '', "
            "hls_mode = '', hls_url = '', hls_started_at = 0 WHERE id = ?",
            (CHANNEL_STATE_ID,),
        )
        conn.commit()
    finally:
        conn.close()


def start_channel(show_id: str) -> dict:
    """Start a normal show from its first item at offset zero."""
    show_id = _as_text(show_id)
    conn = get_db()
    try:
        _ensure_channel_row(conn)
        if not show_id:
            raise TvError("show_id is required")
        show_row = _get_show_row(conn, show_id)
        if not show_row:
            raise TvError("TV show not found", 404)
        if _normalize_role(show_row["role"]) != "normal":
            raise TvError("Only normal shows can be started")
        item = _first_item(conn, show_id)
        if not item:
            raise TvError("TV show has no items")
        now = time.time()
        updates = {
            "mode": "normal",
            "active_show_id": show_id,
            "active_item_id": item["id"],
            "active_item_number": item["item_number"],
            "active_anchor_at": now,
            "active_anchor_offset": 0.0,
            "resume_show_id": "",
            "resume_item_id": "",
            "resume_item_number": 0,
            "resume_offset": 0.0,
            "resume_valid": 0,
        }
        updates.update(_hls_clear_updates())
        _update_channel(conn, updates)
        conn.commit()
        return _contract(conn, now)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def continue_channel(show_id: str = "") -> dict:
    """Resume the saved normal position at a fresh anchor."""
    conn = get_db()
    try:
        row = _ensure_channel_row(conn)
        now = time.time()
        updates = _resume_updates(conn, row, now)
        updates.update(_hls_clear_updates())
        _update_channel(conn, updates)
        conn.commit()
        return _contract(conn, now)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def stop_channel() -> dict:
    """Go off air, saving the normal playhead for a later continue."""
    conn = get_db()
    try:
        row = _ensure_channel_row(conn)
        now = time.time()
        mode = _as_text(row["mode"]).lower()
        updates = {
            "mode": "off_air",
            "active_show_id": "",
            "active_item_id": "",
            "active_item_number": 0,
            "active_anchor_at": 0.0,
            "active_anchor_offset": 0.0,
        }
        if mode == "normal":
            updates.update(_save_resume_updates(conn, row, now))
        updates.update(_hls_clear_updates())
        _update_channel(conn, updates)
        conn.commit()
        return _contract(conn, now)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def pause_channel() -> dict:
    """Toggle the pause show while preserving the normal resume position."""
    conn = get_db()
    try:
        row = _ensure_channel_row(conn)
        now = time.time()
        mode = _as_text(row["mode"]).lower()
        if mode == "normal":
            updates = _save_resume_updates(conn, row, now)
            updates.update(_role_show_updates(conn, "pause", now))
        elif mode == "pause":
            updates = _resume_updates(conn, row, now)
        elif mode == "fault":
            updates = _role_show_updates(conn, "pause", now)
        else:
            raise TvError("Channel is off air")
        updates.update(_hls_clear_updates())
        _update_channel(conn, updates)
        conn.commit()
        return _contract(conn, now)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def fault_channel() -> dict:
    """Toggle the fault show while preserving the normal resume position."""
    conn = get_db()
    try:
        row = _ensure_channel_row(conn)
        now = time.time()
        mode = _as_text(row["mode"]).lower()
        if mode == "fault":
            updates = _resume_updates(conn, row, now)
        elif mode == "normal":
            updates = _save_resume_updates(conn, row, now)
            updates.update(_role_show_updates(conn, "fault", now))
        elif mode == "pause":
            updates = _role_show_updates(conn, "fault", now)
        else:
            raise TvError("Channel is off air")
        updates.update(_hls_clear_updates())
        _update_channel(conn, updates)
        conn.commit()
        return _contract(conn, now)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# === Item CRUD ===

def add_items(show_id: str, asset_ids) -> Optional[list[dict]]:
    """Append Library video assets to a show at its full length."""
    if isinstance(asset_ids, str):
        asset_ids = [asset_ids]
    ids: list[str] = []
    for value in asset_ids or []:
        text = _as_text(value)
        if text:
            ids.append(text)

    conn = get_db()
    try:
        show = conn.execute(
            "SELECT id FROM tv_shows WHERE id = ?", (show_id,)
        ).fetchone()
        if not show:
            return None

        row = conn.execute(
            "SELECT COALESCE(MAX(item_number), 0) AS n FROM tv_show_items "
            "WHERE show_id = ?",
            (show_id,),
        ).fetchone()
        next_number = _to_int(row["n"], 0) + 1

        prepared: list[tuple[str, str, dict]] = []
        for asset_id in ids:
            asset = get_asset_by_id(asset_id)
            if not asset:
                raise TvError(f"Asset not found: {asset_id}", 404)
            if not _is_video(asset):
                raise TvError(f"Asset is not a video: {asset_id}")
            filename = _as_text(asset.get("filename"))
            if not filename:
                raise TvError(f"Asset has no filename: {asset_id}")
            if not os.path.exists(os.path.join(VIDEOS_FOLDER, filename)):
                raise TvError(f"Asset file missing: {asset_id}", 404)
            prepared.append((asset_id, filename, asset))

        now = _now()
        inserted: list[str] = []
        for asset_id, filename, asset in prepared:
            duration = 0.0
            try:
                info = probe_video(filename)
                duration = _to_float(info.get("duration"), 0.0)
            except Exception:
                duration = 0.0
            if not duration:
                metadata = asset.get("metadata") or {}
                if isinstance(metadata, dict):
                    duration = _to_float(metadata.get("duration"), 0.0)
            item_id = str(uuid.uuid4())
            conn.execute(
                "INSERT INTO tv_show_items "
                "(id, show_id, item_number, asset_id, filename, duration, "
                "start_caption, end_caption, created, last_updated) "
                "VALUES (?, ?, ?, ?, ?, ?, '', '', ?, ?)",
                (
                    item_id,
                    show_id,
                    next_number,
                    asset_id,
                    filename,
                    duration,
                    now,
                    now,
                ),
            )
            inserted.append(item_id)
            next_number += 1

        if not inserted:
            return []

        _bump_revision(conn, show_id, now)
        conn.commit()
        placeholders = ", ".join("?" for _ in inserted)
        rows = conn.execute(
            _ITEM_SELECT + f"WHERE i.id IN ({placeholders}) ORDER BY i.item_number ASC",
            inserted,
        ).fetchall()
        return [_item_dict(r) for r in rows]
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def update_item(item_id: str, data: dict) -> Optional[dict]:
    """Update an item's start/end captions, bumping its show revision."""
    data = data or {}
    conn = get_db()
    row = conn.execute(
        "SELECT * FROM tv_show_items WHERE id = ?", (item_id,)
    ).fetchone()
    if not row:
        conn.close()
        return None

    fields: list[str] = []
    values: list = []
    for key in ("start_caption", "end_caption", "start_subcaption", "end_subcaption"):
        if key in data:
            fields.append(f"{key} = ?")
            values.append(_caption(data.get(key)))

    now = _now()
    if fields:
        fields.append("last_updated = ?")
        values.append(now)
        values.append(item_id)
        conn.execute(
            f"UPDATE tv_show_items SET {', '.join(fields)} WHERE id = ?", values
        )
        _bump_revision(conn, row["show_id"], now)
        conn.commit()

    item = _get_item(conn, item_id)
    conn.close()
    return item


def delete_item(item_id: str) -> bool:
    """Delete an item and renumber the remaining ones 1..n."""
    conn = get_db()
    row = conn.execute(
        "SELECT id, show_id FROM tv_show_items WHERE id = ?", (item_id,)
    ).fetchone()
    if not row:
        conn.close()
        return False
    show_id = row["show_id"]
    conn.execute("DELETE FROM tv_show_items WHERE id = ?", (item_id,))
    _renumber_items(conn, show_id)
    _bump_revision(conn, show_id, _now())
    conn.commit()
    conn.close()
    return True


def reorder_items(show_id: str, item_ids) -> bool:
    """Reorder a show's items; item_ids must be a full permutation."""
    conn = get_db()
    show = conn.execute(
        "SELECT id FROM tv_shows WHERE id = ?", (show_id,)
    ).fetchone()
    if not show:
        conn.close()
        raise TvError("TV show not found", 404)

    if not isinstance(item_ids, (list, tuple)):
        conn.close()
        raise TvError("item_ids must be a list")

    ordered = [_as_text(value) for value in item_ids]
    if any(not value for value in ordered):
        conn.close()
        raise TvError("item_ids contains an empty value")

    rows = conn.execute(
        "SELECT id FROM tv_show_items WHERE show_id = ? ORDER BY item_number ASC",
        (show_id,),
    ).fetchall()
    current = [r["id"] for r in rows]
    if len(ordered) != len(set(ordered)):
        conn.close()
        raise TvError("item_ids contains duplicates")
    if set(ordered) != set(current) or len(ordered) != len(current):
        conn.close()
        raise TvError("item_ids must be a full permutation of the show items")

    for index, item_id in enumerate(ordered, start=1):
        conn.execute(
            "UPDATE tv_show_items SET item_number = ? WHERE id = ?",
            (-index, item_id),
        )
    for index, item_id in enumerate(ordered, start=1):
        conn.execute(
            "UPDATE tv_show_items SET item_number = ? WHERE id = ?",
            (index, item_id),
        )
    _bump_revision(conn, show_id, _now())
    conn.commit()
    conn.close()
    return True


def cleanup_asset_references(asset_id: str) -> dict:
    """Remove deleted asset references from TV items and show logos."""
    asset_id = _as_text(asset_id)
    counts = {"items_deleted": 0, "logos_cleared": 0, "shows_updated": 0}
    if not asset_id:
        return counts

    conn = get_db()
    try:
        try:
            item_rows = conn.execute(
                "SELECT DISTINCT show_id FROM tv_show_items WHERE asset_id = ?",
                (asset_id,),
            ).fetchall()
            cur = conn.execute(
                "DELETE FROM tv_show_items WHERE asset_id = ?", (asset_id,)
            )
            counts["items_deleted"] = cur.rowcount if cur.rowcount > 0 else 0
        except sqlite3.OperationalError:
            return counts

        item_show_ids = {row["show_id"] for row in item_rows}
        for show_id in item_show_ids:
            _renumber_items(conn, show_id)
        logo_show_ids: set[str] = set()
        now = _now()

        try:
            show_rows = conn.execute("SELECT id, settings FROM tv_shows").fetchall()
        except sqlite3.OperationalError:
            show_rows = []

        for row in show_rows:
            settings = normalize_settings(_parse_json(row["settings"], {}))
            if settings.get("logo_asset_id") != asset_id:
                continue
            settings["logo_asset_id"] = ""
            settings["logo_filename"] = ""
            settings["logo_transparent_filename"] = ""
            conn.execute(
                "UPDATE tv_shows SET settings = ? WHERE id = ?",
                (json.dumps(settings), row["id"]),
            )
            logo_show_ids.add(row["id"])
            counts["logos_cleared"] += 1

        affected = item_show_ids | logo_show_ids
        for show_id in affected:
            _bump_revision(conn, show_id, now)
        counts["shows_updated"] = len(affected)
        conn.commit()
    except sqlite3.OperationalError:
        pass
    finally:
        conn.close()

    transparent_filename = _transparent_logo_filename(asset_id)
    if os.path.basename(transparent_filename) == transparent_filename:
        transparent_path = os.path.join(IMAGES_FOLDER, transparent_filename)
        try:
            if os.path.isfile(transparent_path):
                os.remove(transparent_path)
        except OSError:
            pass
    return counts
