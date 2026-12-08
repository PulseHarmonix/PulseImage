"""Server-side baked HLS broadcaster for the global PULSE TV channel.

The supervisor watches the persisted channel state and renders the active item
into a live HLS session, baking the show logo, captions and pause/fault status
directly into the video so the stream page only has to play the HLS URL.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import time
import uuid
from typing import Optional

from services import tv_mode_service

HLS_FOLDER = "hls"
VIDEOS_FOLDER = "videos"
IMAGES_FOLDER = "images"
FONT_PATH = "assets/fonts/Orbitron.ttf"
CANVAS_WIDTH = 1280
CANVAS_HEIGHT = 720
FRAME_RATE = 24
CAPTION_FADE_SECONDS = 0.4
CAPTION_WINDOW_SECONDS = 4.0
CAPTION_PAD_X = 51
CAPTION_BOTTOM = 58
CAPTION_GAP = 8
MAIN_FONT_SIZE = 41
MAIN_LINE_HEIGHT = 48
SUB_FONT_SIZE = 28
SUB_LINE_HEIGHT = 34
STATUS_MARGIN_X = 51
STATUS_MARGIN_Y = 28
STATUS_FONT_SIZE = 22
LOGO_NEGATIVE_SCALE = 4
POLL_SECONDS = 0.5
CLEANUP_INTERVAL_SECONDS = 30
CLEANUP_AGE_SECONDS = 120
MAX_BACKOFF_SECONDS = 30.0
PLAYLIST_WAIT_SECONDS = 10.0
MIN_HLS_REMAINING_SECONDS = 2.0
FFMPEG_THREADS = 3
SESSION_GRACE_SECONDS = 20.0

_current = {
    "process": None,
    "session_id": "",
    "key": "",
    "started": 0.0,
    "log": "",
    "max_runtime": 0.0,
}
_task: Optional[asyncio.Task] = None


def _log(message: str) -> None:
    print(f"[TV broadcast] {message}")


def _relative(path: str) -> str:
    return path.replace(os.sep, "/")


def _session_dir(session_id: str) -> str:
    return os.path.join(HLS_FOLDER, session_id)


def _write_text(path: str, text: str) -> str:
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)
    return _relative(path)


def _font(size: int):
    from PIL import ImageFont

    return ImageFont.truetype(FONT_PATH, size)


def _wrap_text(text: str, font, max_width: float) -> list[str]:
    if not text:
        return []
    wrapped: list[str] = []
    for paragraph in text.splitlines() or [text]:
        words = paragraph.split()
        if not words:
            continue
        current = words[0]
        for word in words[1:]:
            candidate = f"{current} {word}"
            if font.getlength(candidate) <= max_width:
                current = candidate
            else:
                wrapped.append(current)
                current = word
        wrapped.append(current)
    result: list[str] = []
    for line in wrapped:
        while font.getlength(line) > max_width and len(line) > 1:
            cut = len(line)
            while cut > 1 and font.getlength(line[:cut]) > max_width:
                cut -= 1
            result.append(line[:cut].rstrip())
            line = line[cut:].lstrip()
        result.append(line)
    return result


def _drawtext(
    textfile: str, font_size: int, x: int, y: int, alpha: str = ""
) -> str:
    parts = [
        f"fontfile={FONT_PATH}",
        f"textfile={textfile}",
        "fontcolor=white",
        f"fontsize={font_size}",
        f"x={x}",
        f"y={int(round(y))}",
        "shadowcolor=black@0.85",
        "shadowx=2",
        "shadowy=2",
    ]
    if alpha:
        parts.append(f"alpha='{alpha}'")
    return "drawtext=" + ":".join(parts)


def _caption_alpha(kind: str, duration: float, offset: float) -> str:
    window = (
        min(CAPTION_WINDOW_SECONDS, duration / 2)
        if duration > 0
        else CAPTION_WINDOW_SECONDS
    )
    if kind == "start":
        remaining = window - offset
        if remaining <= 0:
            return ""
        return (
            f"clip(({remaining:.3f}-t)/{CAPTION_FADE_SECONDS:g},0,1)"
        )
    if duration <= 0:
        return ""
    end_start = (duration - window) - offset
    return f"clip((t-({end_start:.3f}))/{CAPTION_FADE_SECONDS:g},0,1)"


def _caption_block(
    session_dir: str,
    key: str,
    caption: str,
    subcaption: str,
    alpha: str,
) -> list[str]:
    caption = (caption or "").strip()
    subcaption = (subcaption or "").strip()
    if not caption and not subcaption:
        return []
    max_width = CANVAS_WIDTH - 2 * CAPTION_PAD_X
    main_lines = _wrap_text(caption, _font(MAIN_FONT_SIZE), max_width)
    sub_lines = _wrap_text(subcaption, _font(SUB_FONT_SIZE), max_width)
    main_height = len(main_lines) * MAIN_LINE_HEIGHT
    sub_height = len(sub_lines) * SUB_LINE_HEIGHT
    y_sub = CANVAS_HEIGHT - CAPTION_BOTTOM - sub_height
    y_main = CANVAS_HEIGHT - CAPTION_BOTTOM - main_height
    if main_lines and sub_lines:
        y_main = y_sub - CAPTION_GAP - main_height
    filters: list[str] = []
    if main_lines:
        path = _write_text(
            os.path.join(session_dir, f"{key}_main.txt"), "\n".join(main_lines)
        )
        filters.append(
            _drawtext(path, MAIN_FONT_SIZE, CAPTION_PAD_X, y_main, alpha)
        )
    if sub_lines:
        path = _write_text(
            os.path.join(session_dir, f"{key}_sub.txt"), "\n".join(sub_lines)
        )
        filters.append(
            _drawtext(path, SUB_FONT_SIZE, CAPTION_PAD_X, y_sub, alpha)
        )
    return filters


def _status_filter(mode: str) -> str:
    label = "PAUSED" if mode == "pause" else "FAULT" if mode == "fault" else ""
    if not label:
        return ""
    return (
        f"drawtext=fontfile={FONT_PATH}:text={label}:fontcolor=white@0.85:"
        f"fontsize={STATUS_FONT_SIZE}:x={STATUS_MARGIN_X}:y={STATUS_MARGIN_Y}:"
        "shadowcolor=black@0.85:shadowx=2:shadowy=2"
    )


def _logo_plan(settings: dict) -> Optional[dict]:
    if not settings.get("logo_enabled"):
        return None
    filename = settings.get("logo_transparent_filename") or settings.get(
        "logo_filename"
    )
    filename = (filename or "").strip()
    if not filename:
        return None
    path = os.path.join(IMAGES_FOLDER, filename)
    if not os.path.exists(path):
        return None
    try:
        size = float(settings.get("logo_size", 10))
        opacity = float(settings.get("logo_opacity", 0.7))
        logo_x = float(settings.get("logo_x", 95))
        logo_y = float(settings.get("logo_y", 95))
    except (TypeError, ValueError):
        return None
    width = max(2, int(round(CANVAS_WIDTH * size / 100.0)))
    if logo_x < 0:
        x_expr = f"({logo_x * LOGO_NEGATIVE_SCALE / 100.0:.4f})*w"
    else:
        x_expr = f"({logo_x / 100.0:.4f})*(W-w)"
    if logo_y < 0:
        y_expr = f"({logo_y * LOGO_NEGATIVE_SCALE / 100.0:.4f})*h"
    else:
        y_expr = f"({logo_y / 100.0:.4f})*(H-h)"
    return {
        "path": path,
        "width": width,
        "opacity": max(0.0, min(1.0, opacity)),
        "x": x_expr,
        "y": y_expr,
    }


def _compose(
    session_id: str, item: dict, mode: str, settings: dict, offset: float
) -> tuple[list[str], str]:
    session_dir = _session_dir(session_id)
    os.makedirs(session_dir, exist_ok=True)
    filename = (item.get("filename") or "").strip()
    source = os.path.join(VIDEOS_FOLDER, filename)
    if not filename or not os.path.exists(source):
        raise RuntimeError(f"video file missing: {filename or '(empty)'}")
    duration = max(0.0, float(item.get("duration") or 0.0))
    offset = max(0.0, float(offset or 0.0))
    remaining = duration - offset if duration > 0 else 0.0

    chain = [
        "[0:v:0]scale=1280:720:force_original_aspect_ratio=decrease,"
        "pad=1280:720:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,"
        f"fps={FRAME_RATE}[base]"
    ]
    inputs = ["-re", "-ss", f"{offset:.3f}", "-i", source]
    current = "base"

    logo = _logo_plan(settings)
    if logo:
        inputs += ["-loop", "1", "-i", logo["path"]]
        chain.append(
            f"[1:v:0]scale={logo['width']}:-1,format=rgba,"
            f"colorchannelmixer=aa={logo['opacity']:.3f}[logo]"
        )
        chain.append(
            f"[{current}][logo]overlay=x={logo['x']}:y={logo['y']}:format=auto[withlogo]"
        )
        current = "withlogo"

    filters: list[str] = []
    filters.extend(
        _caption_block(
            session_dir,
            "start",
            item.get("start_caption", ""),
            item.get("start_subcaption", ""),
            _caption_alpha("start", duration, offset),
        )
    )
    filters.extend(
        _caption_block(
            session_dir,
            "end",
            item.get("end_caption", ""),
            item.get("end_subcaption", ""),
            _caption_alpha("end", duration, offset),
        )
    )
    status = _status_filter(mode)
    if status:
        filters.append(status)

    for index, expr in enumerate(filters):
        target = "vout" if index == len(filters) - 1 else f"v{index}"
        chain.append(f"[{current}]{expr}[{target}]")
        current = target
    if not filters:
        chain.append(f"[{current}]null[vout]")

    segment = _relative(os.path.join(session_dir, "seg_%05d.ts"))
    playlist = _relative(os.path.join(session_dir, "index.m3u8"))
    args = ["-hide_banner", "-loglevel", "warning", "-y"]
    args += [
        "-filter_threads",
        str(FFMPEG_THREADS),
        "-filter_complex_threads",
        str(FFMPEG_THREADS),
    ]
    args += inputs
    args += ["-filter_complex", ";".join(chain), "-map", "[vout]", "-map", "0:a?"]
    if duration > 0:
        args += ["-t", f"{remaining:.3f}"]
    args += [
        "-threads", str(FFMPEG_THREADS),
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-tune", "zerolatency",
        "-pix_fmt", "yuv420p",
        "-g", str(FRAME_RATE),
        "-keyint_min", str(FRAME_RATE),
        "-sc_threshold", "0",
        "-r", str(FRAME_RATE),
        "-c:a", "aac",
        "-b:a", "128k",
        "-ar", "48000",
        "-f", "hls",
        "-hls_time", "1",
        "-hls_list_size", "6",
        "-hls_flags", "delete_segments+omit_endlist+independent_segments",
        "-hls_segment_filename", segment,
        playlist,
    ]
    return args, session_dir


def _remaining_seconds(channel: dict) -> float:
    item = channel.get("item") or {}
    duration = max(0.0, float(item.get("duration") or 0.0))
    if duration <= 0:
        return 0.0
    offset = max(0.0, float(channel.get("offset_seconds") or 0.0))
    return max(0.0, duration - offset)


def _state_key(channel: dict) -> str:
    item = channel.get("item") or {}
    show = channel.get("show") or {}
    payload = {
        "mode": channel.get("mode"),
        "show_id": show.get("id"),
        "item_id": item.get("id"),
        "settings": show.get("settings") or {},
        "duration": item.get("duration"),
        "captions": [
            item.get("start_caption"),
            item.get("end_caption"),
            item.get("start_subcaption"),
            item.get("end_subcaption"),
        ],
    }
    encoded = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha1(encoded).hexdigest()


def _spawn_ffmpeg(args: list[str], log_path: str) -> subprocess.Popen:
    executable = shutil.which("ffmpeg")
    if not executable:
        raise FileNotFoundError("ffmpeg executable not found on PATH")
    with open(log_path, "wb") as log_handle:
        return subprocess.Popen(
            [executable, *args],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=log_handle,
            close_fds=True,
        )


def _log_tail(path: str, limit: int = 400) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            text = handle.read()
    except OSError:
        return ""
    text = " ".join(text.split())
    return text[-limit:]


async def _stop_current() -> None:
    process = _current["process"]
    if process is not None:
        try:
            if process.poll() is None:
                process.terminate()
                try:
                    await asyncio.to_thread(process.wait, 5.0)
                except subprocess.TimeoutExpired:
                    try:
                        process.kill()
                    except ProcessLookupError:
                        pass
                    try:
                        await asyncio.to_thread(process.wait, 2.0)
                    except subprocess.TimeoutExpired:
                        pass
        except ProcessLookupError:
            pass
    _current.update(
        {
            "process": None,
            "session_id": "",
            "key": "",
            "started": 0.0,
            "log": "",
            "max_runtime": 0.0,
        }
    )


async def _collect_exit() -> tuple[Optional[int], float, str, str]:
    process = _current["process"]
    runtime = time.monotonic() - _current["started"]
    code = process.poll() if process is not None else None
    key = _current["key"]
    log_path = _current["log"]
    tail = _log_tail(log_path)
    _current.update(
        {
            "process": None,
            "session_id": "",
            "key": "",
            "started": 0.0,
            "log": "",
            "max_runtime": 0.0,
        }
    )
    return code, runtime, key, tail


async def _start_session(channel: dict, key: str) -> None:
    session_id = uuid.uuid4().hex
    item = channel.get("item") or {}
    show = channel.get("show") or {}
    settings = show.get("settings") or {}
    mode = channel.get("mode") or "normal"
    offset = float(channel.get("offset_seconds") or 0.0)
    duration = max(0.0, float(item.get("duration") or 0.0))
    if duration > 0:
        max_runtime = max(0.0, duration - offset) + SESSION_GRACE_SECONDS
    else:
        max_runtime = 3600.0
    args, session_dir = _compose(session_id, item, mode, settings, offset)
    log_path = os.path.join(session_dir, "ffmpeg.log")
    process = await asyncio.to_thread(_spawn_ffmpeg, args, log_path)
    playlist_path = os.path.join(session_dir, "index.m3u8")
    deadline = time.monotonic() + PLAYLIST_WAIT_SECONDS
    while not os.path.exists(playlist_path):
        if process.poll() is not None:
            raise RuntimeError("ffmpeg exited before writing the HLS playlist")
        if time.monotonic() >= deadline:
            raise RuntimeError("ffmpeg did not write the HLS playlist")
        await asyncio.sleep(0.1)
    _current.update(
        {
            "process": process,
            "session_id": session_id,
            "key": key,
            "started": time.monotonic(),
            "log": log_path,
            "max_runtime": max_runtime,
        }
    )
    url = "/tv/hls/channel.m3u8"
    started_at = time.time()
    await asyncio.to_thread(
        tv_mode_service.set_channel_hls,
        session_id,
        item.get("id", ""),
        mode,
        url,
        started_at,
    )


def _cleanup_old_sessions() -> None:
    active = _current["session_id"]
    try:
        entries = os.listdir(HLS_FOLDER)
    except OSError:
        return
    cutoff = time.time() - CLEANUP_AGE_SECONDS
    for name in entries:
        if name == active:
            continue
        path = os.path.join(HLS_FOLDER, name)
        if not os.path.isdir(path):
            continue
        try:
            if os.path.getmtime(path) < cutoff:
                shutil.rmtree(path, ignore_errors=True)
        except OSError:
            pass


async def _run_supervisor() -> None:
    failures = 0
    next_attempt = 0.0
    failed_key = ""
    last_cleanup = time.monotonic()
    try:
        while True:
            try:
                state = await asyncio.to_thread(tv_mode_service.get_channel_state)
            except Exception as exc:
                _log(f"channel state read failed: {exc}")
                await asyncio.sleep(POLL_SECONDS)
                continue
            channel = state.get("channel") or {}
            mode = channel.get("mode") or "off_air"
            item = channel.get("item")

            process = _current["process"]
            if process is not None and process.poll() is not None:
                code, runtime, key, tail = await _collect_exit()
                if code != 0 or runtime < 0.25:
                    failures += 1
                    failed_key = key
                    backoff = min(
                        MAX_BACKOFF_SECONDS, float(2 ** min(failures, 5))
                    )
                    next_attempt = time.monotonic() + backoff
                    _log(
                        f"ffmpeg exited code={code} after {runtime:.1f}s; "
                        f"retry in {backoff:.0f}s {tail}"
                    )
                else:
                    failures = 0
                    next_attempt = 0.0
                    failed_key = ""
                    _log(f"playlist finished after {runtime:.1f}s")
                # HLS fields stay until a new session replaces them.

            current_process = _current["process"]
            if current_process is not None and current_process.poll() is None:
                max_runtime = _current.get("max_runtime") or 0.0
                runtime = time.monotonic() - _current["started"]
                if max_runtime > 0 and runtime > max_runtime:
                    _log(
                        f"ffmpeg exceeded max runtime {max_runtime:.1f}s "
                        f"after {runtime:.1f}s; terminating"
                    )
                    await _stop_current()

            if mode == "off_air" or not item:
                if _current["process"] is not None:
                    await _stop_current()
                if channel.get("hls_session_id") or channel.get("hls_url"):
                    try:
                        await asyncio.to_thread(tv_mode_service.clear_channel_hls)
                    except Exception as exc:
                        _log(f"clear HLS failed: {exc}")
                failures = 0
                next_attempt = 0.0
                failed_key = ""
            else:
                duration = max(0.0, float(item.get("duration") or 0.0))
                remaining = _remaining_seconds(channel)
                item_too_short = (
                    duration > 0 and remaining < MIN_HLS_REMAINING_SECONDS
                )
                key = _state_key(channel)
                if key != failed_key:
                    failures = 0
                    next_attempt = 0.0
                    failed_key = ""
                needs_restart = (
                    _current["process"] is None or key != _current["key"]
                )
                if needs_restart and time.monotonic() >= next_attempt:
                    if item_too_short:
                        if (
                            _current["process"] is not None
                            and key != _current["key"]
                        ):
                            await _stop_current()
                    else:
                        if _current["process"] is not None:
                            await _stop_current()
                        try:
                            await _start_session(channel, key)
                            failed_key = ""
                            failures = 0
                        except Exception as exc:
                            failures += 1
                            failed_key = key
                            backoff = min(
                                MAX_BACKOFF_SECONDS,
                                float(2 ** min(failures, 5)),
                            )
                            next_attempt = time.monotonic() + backoff
                            _log(
                                f"could not start HLS "
                                f"({type(exc).__name__}): {exc}; "
                                f"retry in {backoff:.0f}s"
                            )

            now_mono = time.monotonic()
            if now_mono - last_cleanup >= CLEANUP_INTERVAL_SECONDS:
                await asyncio.to_thread(_cleanup_old_sessions)
                last_cleanup = now_mono
            await asyncio.sleep(POLL_SECONDS)
    except asyncio.CancelledError:
        raise
    finally:
        await _stop_current()


async def start_broadcast_supervisor() -> None:
    """Start the background HLS supervisor when it is not already running."""
    global _task
    if _task is not None and not _task.done():
        return
    os.makedirs(HLS_FOLDER, exist_ok=True)
    _task = asyncio.create_task(_run_supervisor())


async def stop_broadcast_supervisor() -> None:
    """Stop the supervisor and kill any running ffmpeg process."""
    global _task
    task = _task
    _task = None
    if task is not None:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
    await _stop_current()
