"""Persist the latest Music Generator setup in SQLite.

The Music Generator form lives in browser storage, so the MCP server cannot
read it. Saving the submitted generation request here gives server-side tools
a durable copy of the setup that produced the latest song.
"""
from __future__ import annotations

from typing import Any

from services.database_service import get_db

STATE_ID = 1

_TEXT_FIELDS = (
    "title",
    "style",
    "lyrics",
    "planning",
)
_INT_FIELDS = (
    "max_duration",
    "acoustic_steps",
    "max_score_tokens",
    "seed",
    "top_k",
    "abc_top_k",
    "abc_penalty_window",
    "tile_frames",
)
_FLOAT_FIELDS = (
    "temperature",
    "top_p",
    "repetition_penalty",
    "guidance",
    "abc_temperature",
    "abc_top_p",
    "abc_repetition_penalty",
)
_BOOL_FIELDS = (
    "instrumental",
    "download_missing",
)


def _as_int(value: Any, fallback: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


def _as_float(value: Any, fallback: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return fallback


def save_music_generator_state(data: dict, asset_id: str = "") -> None:
    """Upsert the submitted Music Generator setup as the latest state."""
    values = {
        "asset_id": str(asset_id or ""),
        "title": str(data.get("title") or ""),
        "style": str(data.get("style") or ""),
        "lyrics": str(data.get("lyrics") or ""),
        "instrumental": 1 if data.get("instrumental") else 0,
        "planning": str(data.get("planning") or "full"),
        "max_duration": _as_int(data.get("max_duration"), 300),
        "acoustic_steps": _as_int(data.get("acoustic_steps"), 32),
        "max_score_tokens": _as_int(data.get("max_score_tokens"), 8192),
        "seed": _as_int(data.get("seed"), 0),
        "temperature": _as_float(data.get("temperature"), 1.0),
        "top_p": _as_float(data.get("top_p"), 0.95),
        "top_k": _as_int(data.get("top_k"), 100),
        "repetition_penalty": _as_float(data.get("repetition_penalty"), 1.2),
        "guidance": _as_float(data.get("guidance"), 1.0),
        "abc_temperature": _as_float(data.get("abc_temperature"), 0.7),
        "abc_top_p": _as_float(data.get("abc_top_p"), 0.9),
        "abc_top_k": _as_int(data.get("abc_top_k"), 30),
        "abc_repetition_penalty": _as_float(
            data.get("abc_repetition_penalty"), 1.005
        ),
        "abc_penalty_window": _as_int(data.get("abc_penalty_window"), 100),
        "tile_frames": _as_int(data.get("tile_frames"), 1024),
        "download_missing": 1 if data.get("download_missing", True) else 0,
    }
    columns = ["id", *values.keys(), "updated_at"]
    placeholders = ", ".join("?" for _ in ["id", *values.keys()])
    updates = ", ".join(f"{key} = excluded.{key}" for key in values)
    conn = get_db()
    try:
        conn.execute(
            f"INSERT INTO music_generator_state ({', '.join(columns)}) "
            f"VALUES ({placeholders}, datetime('now')) "
            f"ON CONFLICT(id) DO UPDATE SET {updates}, updated_at = datetime('now')",
            [STATE_ID, *values.values()],
        )
        conn.commit()
    finally:
        conn.close()


def get_music_generator_state() -> dict | None:
    """Return the latest persisted Music Generator setup, if any."""
    conn = get_db()
    try:
        row = conn.execute(
            "SELECT * FROM music_generator_state WHERE id = ?", (STATE_ID,)
        ).fetchone()
    finally:
        conn.close()
    if not row:
        return None
    state = dict(row)
    state.pop("id", None)
    state["instrumental"] = bool(state.get("instrumental"))
    state["download_missing"] = bool(state.get("download_missing"))
    return state
