import json
import os
import re
import shutil
import uuid
from datetime import datetime
import sqlite3
from typing import Optional
from services.database_service import get_db


def _db_row_to_asset(r: sqlite3.Row) -> dict:
    """Convert a DB row to an asset dict matching the JSON schema."""
    import json as _json
    meta = {}
    try:
        raw_meta = r["metadata"]
        if raw_meta:
            meta = _json.loads(raw_meta)
    except Exception:
        meta = {}
    dur = r["duration"] if r["duration"] is not None else None
    if dur is not None:
        meta["duration"] = dur
    return {
        "id": r["id"],
        "type": r["type"],
        "prompt": r["prompt"] or "",
        "filename": r["filename"] or "",
        "width": r["width"] or 0,
        "height": r["height"] or 0,
        "aspect_ratio": r["aspect_ratio"] or "3:2",
        "created": r["created"] or datetime.now().isoformat(),
        "last_updated": r["last_updated"] or datetime.now().isoformat(),
        "parent_id": r["parent_id"],
        "derived_from": [],
        "metadata": meta,
        "children": [],
        "favorite": bool(r["favorite"]),
        "character": bool(r["character"]),
        "voice": bool(r["voice"]),
        "ident": bool(r["ident"]),
        "transmission": bool(r["transmission"])
    }


def _upsert_db(asset: dict) -> None:
    """Write a single asset into the generations table."""
    conn = get_db()
    conn.execute(
        """INSERT OR REPLACE INTO generations
           (id, type, prompt, filename, width, height, aspect_ratio, duration,
            parent_id, favorite, character, voice, ident, transmission, metadata, created, last_updated)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            asset["id"],
            asset.get("type", "image"),
            asset.get("prompt", ""),
            asset.get("filename", ""),
            asset.get("width", 0),
            asset.get("height", 0),
            asset.get("aspect_ratio", "3:2"),
            asset.get("metadata", {}).get("duration"),
            asset.get("parent_id"),
            1 if asset.get("favorite") else 0,
            1 if asset.get("character") else 0,
            1 if asset.get("voice") else 0,
            1 if asset.get("ident") else 0,
            1 if asset.get("transmission") else 0,
            json.dumps({k: v for k, v in asset.get("metadata", {}).items() if k != "duration"}),
            asset.get("created", datetime.now().isoformat()),
            datetime.now().isoformat()
        )
    )
    conn.commit()
    conn.close()


def _delete_db(asset_id: str) -> None:
    """Delete a single asset from the generations table."""
    conn = get_db()
    conn.execute("DELETE FROM generations WHERE id = ?", (asset_id,))
    conn.commit()
    conn.close()


def save_generation(
    prompt: str,
    filename: str,
    file_type: str = "image",
    aspect_ratio: str = "3:2",
    width: int = 0,
    height: int = 0,
    duration: int = None,
    parent_id: str = None,
    derived_from: list = None,
    metadata: dict = None,
    favorite: bool = False,
    character: bool = False,
    voice: bool = False,
    ident: bool = False,
    transmission: bool = False
) -> str:
    """Persist a new generation asset to the database and generate its thumbnail."""
    if derived_from is None:
        derived_from = []
    if metadata is None:
        metadata = {}

    new_asset = {
        "id": str(uuid.uuid4()),
        "type": file_type,
        "prompt": prompt,
        "filename": filename,
        "width": width,
        "height": height,
        "aspect_ratio": aspect_ratio,
        "created": datetime.now().isoformat(),
        "last_updated": datetime.now().isoformat(),
        "parent_id": parent_id,
        "derived_from": derived_from,
        "metadata": metadata,
        "children": [],
        "favorite": favorite,
        "character": character,
        "voice": voice,
        "ident": ident,
        "transmission": transmission
    }

    if duration is not None:
        new_asset["metadata"]["duration"] = duration

    _upsert_db(new_asset)

    from services.thumbnail_service import generate_thumbnail
    generate_thumbnail(new_asset)

    return new_asset["id"]


def update_generation(asset_id: str, updates: dict) -> bool:
    """Update editable fields of an existing generation asset."""
    conn = get_db()
    fields = []
    values = []

    field_map = {
        "prompt": "prompt",
        "filename": "filename",
        "type": "type",
        "width": "width",
        "height": "height",
        "aspect_ratio": "aspect_ratio",
        "parent_id": "parent_id",
        "favorite": "favorite",
        "character": "character",
        "voice": "voice",
        "ident": "ident",
        "transmission": "transmission",
    }
    for key, col in field_map.items():
        if key in updates:
            val = updates[key]
            if key in ("favorite", "character", "voice", "ident", "transmission"):
                val = 1 if val else 0
            fields.append(f"{col} = ?")
            values.append(val)

    if "metadata" in updates:
        meta = updates["metadata"]
        meta_str = json.dumps(meta) if isinstance(meta, dict) else str(meta)
        fields.append("metadata = ?")
        values.append(meta_str)
        dur = meta.get("duration") if isinstance(meta, dict) else None
        if dur is not None:
            fields.append("duration = ?")
            values.append(dur)

    if fields:
        fields.append("last_updated = datetime('now')")
        values.append(asset_id)
        conn.execute(
            f"UPDATE generations SET {', '.join(fields)} WHERE id = ?", values
        )
        conn.commit()
    conn.close()

    return True


def delete_generation(asset_id: str, cascade: bool = False) -> dict:
    """Delete asset by id, optionally cascading to children. Also deletes the disk file."""
    conn = get_db()
    ids_to_delete = {asset_id}

    if cascade:
        def collect_children(pid: str, collected: set) -> None:
            """Recursively gather all descendant IDs of a given parent."""
            rows = conn.execute("SELECT id FROM generations WHERE parent_id = ?", (pid,)).fetchall()
            for r in rows:
                cid = r["id"]
                if cid not in collected:
                    collected.add(cid)
                    collect_children(cid, collected)
        collect_children(asset_id, ids_to_delete)

    files_deleted = 0
    for gid in ids_to_delete:
        row = conn.execute("SELECT filename, type FROM generations WHERE id = ?", (gid,)).fetchone()
        if row:
            fname = row["filename"]
            if fname:
                gtype = row["type"]
                if gtype == "video" or (isinstance(fname, str) and fname.lower().endswith(".mp4")):
                    folder = "videos"
                elif gtype == "audio" or (isinstance(fname, str) and any(fname.lower().endswith(ext) for ext in [".mp3", ".wav", ".ogg", ".m4a", ".aac", ".flac", ".webm"])):
                    folder = "audio"
                else:
                    folder = "images"
                fpath = os.path.join(folder, fname)
                try:
                    if os.path.exists(fpath):
                        os.remove(fpath)
                        files_deleted += 1
                except Exception as ex:
                    print(f"Warning: could not remove file {fpath}: {ex}")
        tpath = os.path.join("thumbnails", f"{gid}.jpg")
        try:
            if os.path.exists(tpath):
                os.remove(tpath)
        except Exception as ex:
            print(f"Warning: could not remove thumbnail {tpath}: {ex}")
        # Remove cached frame thumbnails (Single Frame app)
        try:
            fdir = os.path.join("thumbnails", "frames", gid)
            if os.path.isdir(fdir):
                shutil.rmtree(fdir, ignore_errors=True)
        except Exception as ex:
            print(f"Warning: could not remove frame cache {gid}: {ex}")
        conn.execute("DELETE FROM generations WHERE id = ?", (gid,))

    conn.commit()
    conn.close()

    try:
        from services.tv_mode_service import cleanup_asset_references

        for gid in ids_to_delete:
            try:
                cleanup_asset_references(gid)
            except Exception as ex:
                print(f"Warning: could not clean up TV references for {gid}: {ex}")
    except Exception:
        pass

    return {"success": True, "deleted_count": len(ids_to_delete), "files_deleted": files_deleted}


def get_asset_by_id(asset_id: str) -> Optional[dict]:
    """Helper to find an asset by its ID."""
    conn = get_db()
    row = conn.execute(
        "SELECT * FROM generations WHERE id = ?", (asset_id,)
    ).fetchone()
    conn.close()
    if row:
        return _db_row_to_asset(row)
    return None


def load_generations() -> list[dict]:
    """Read all generations from the database."""
    conn = get_db()
    rows = conn.execute(
        "SELECT id, type, prompt, filename, width, height, aspect_ratio, duration, "
        "parent_id, favorite, character, voice, ident, transmission, metadata, created, last_updated FROM generations ORDER BY created DESC"
    ).fetchall()
    conn.close()

    result = []
    for r in rows:
        result.append(_db_row_to_asset(r))

    by_parent = {}
    for a in result:
        pid = a.get("parent_id")
        if pid:
            by_parent.setdefault(pid, []).append(a["id"])
    for a in result:
        a["children"] = by_parent.get(a["id"], [])

    return result


def reapply_segment_export_names(project_id: str) -> dict | None:
    """Re-apply model-aware export names to a project's segment generations."""
    from services.music_video_service import (
        get_project,
        project_model_key,
        offset_frames_for_model,
        segment_export_name,
    )

    project = get_project(project_id)
    if project is None:
        return None

    model_key = project_model_key(project)
    offset = offset_frames_for_model(model_key)

    conn = get_db()
    rows = conn.execute(
        "SELECT id, metadata, created FROM generations WHERE metadata LIKE '%\"music\"%'"
    ).fetchall()
    conn.close()

    updated = 0
    total = 0
    for row in rows:
        try:
            meta = json.loads(row["metadata"] or "{}")
        except Exception:
            continue
        music = meta.get("music") or {}
        if music.get("project_id") != project_id:
            continue
        total += 1

        start = float(music.get("start_time") or 0)
        character = (music.get("character") or "").strip()

        stamp = None
        old_name = meta.get("name") or ""
        last = old_name.rsplit(" - ", 1)[-1] if old_name else ""
        if re.match(r"^\d{8}-\d{6}$", last):
            stamp = last
        if not stamp:
            try:
                stamp = datetime.fromisoformat(str(row["created"])).strftime("%Y%m%d-%H%M%S")
            except Exception:
                stamp = None
        if not stamp:
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")

        new_name = segment_export_name(
            project.get("title") or "Untitled Music Video",
            start,
            character,
            offset_frames=offset,
            timestamp=stamp,
        )
        if new_name != meta.get("name"):
            meta["name"] = new_name
            meta.setdefault("music", {})["model"] = model_key
            meta["music"]["offset_frames"] = offset
            update_generation(row["id"], {"metadata": meta})
            updated += 1

    return {"updated": updated, "total": total}


def backfill_segment_export_names() -> dict:
    """Rewrite music-segment render names with the 24fps timecode start label."""
    from services.music_video_service import format_segment_timecode

    conn = get_db()
    rows = conn.execute(
        "SELECT id, metadata, created FROM generations WHERE metadata LIKE '%\"music\"%'"
    ).fetchall()
    conn.close()

    updated = 0
    skipped = 0
    for row in rows:
        try:
            meta = json.loads(row["metadata"] or "{}")
        except Exception:
            skipped += 1
            continue
        music = meta.get("music") or {}
        if "start_time" not in music:
            skipped += 1
            continue

        old_name = meta.get("name") or ""
        parts = old_name.rsplit(" - ", 3)
        if len(parts) == 4:
            title, _old_start, character, timestamp = parts
        else:
            title = old_name.split(" - ")[0] if old_name else "Untitled Music Video"
            character = (music.get("character") or "Character").strip() or "Character"
            try:
                timestamp = datetime.fromisoformat(row["created"]).strftime("%Y%m%d-%H%M%S")
            except Exception:
                timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")

        start_label = format_segment_timecode(music.get("start_time") or 0)
        new_name = " - ".join([title, start_label, character, timestamp])
        if new_name == old_name:
            continue

        meta["name"] = new_name
        meta.pop("duration", None)
        update_generation(row["id"], {"metadata": meta})
        updated += 1

    return {"updated": updated, "skipped": skipped, "total": len(rows)}
