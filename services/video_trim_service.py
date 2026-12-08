"""Frame-accurate video trimming for Pulse Image.

Renders trims by re-encoding with ffmpeg: each kept frame range is trimmed
(``start_frame`` inclusive, ``end_frame`` exclusive), reset to zero and
concatenated, preserving the source audio track when present.
"""
from __future__ import annotations

import glob
import os
import shutil
import subprocess
import time
import uuid
from fractions import Fraction

from services.generation_service import get_asset_by_id, save_generation
from services.music_video_service import format_segment_timecode
from services.video_audio_service import probe_video_audio, VideoAudioError
from services.video_frame_service import probe_video, VideoFrameError

VIDEOS_FOLDER = "videos"
DEFAULT_FPS = 24.0
PREVIEW_MAX_AGE_SECONDS = 2 * 60 * 60

PREVIEW_PRESET = "veryfast"
PREVIEW_CRF = "28"
FINAL_PRESET = "medium"
FINAL_CRF = "18"


class VideoTrimError(Exception):
    """Base error carrying an HTTP status for router responses."""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.status_code = status_code


def _find_binary(name: str) -> str | None:
    """Locate an ffmpeg-family binary on PATH (handles the .exe suffix on Windows)."""
    path = shutil.which(name)
    if not path and os.name == "nt":
        path = shutil.which(f"{name}.exe")
    return path


def _video_path(filename: str) -> str:
    return os.path.join(VIDEOS_FOLDER, os.path.basename(filename))


def _fps_arg(fps: float) -> str:
    """Return a sensible rational fps for ffmpeg output."""
    try:
        frac = Fraction(float(fps)).limit_denominator(1001)
        if frac.numerator > 0 and frac.denominator > 0:
            return f"{frac.numerator}/{frac.denominator}"
    except (TypeError, ValueError, ZeroDivisionError):
        pass
    return "24/1"


def _remove(path: str) -> None:
    try:
        if os.path.isfile(path):
            os.remove(path)
    except OSError:
        pass


def _get_video_asset(asset_id: str) -> dict:
    asset = get_asset_by_id(asset_id)
    if not asset:
        raise VideoTrimError("Asset not found", status_code=404)
    filename = str(asset.get("filename") or "")
    if asset.get("type") != "video" and not filename.lower().endswith(".mp4"):
        raise VideoTrimError("Asset is not a video", status_code=400)
    if not filename:
        raise VideoTrimError("Asset has no filename", status_code=400)
    return asset


def _normalize_ranges(ranges, frame_count: int) -> list[dict]:
    """Clamp ranges to the frame count and drop empty/inverted entries."""
    if not isinstance(ranges, list) or not ranges:
        raise VideoTrimError("ranges must be a non-empty list", status_code=400)

    cleaned: list[dict] = []
    for item in ranges:
        if not isinstance(item, dict):
            raise VideoTrimError("Each range must be an object", status_code=400)
        try:
            start = int(item.get("start_frame"))
            end = int(item.get("end_frame"))
        except (TypeError, ValueError):
            raise VideoTrimError("start_frame and end_frame must be integers", status_code=400)

        start = max(0, min(start, frame_count))
        end = max(0, min(end, frame_count))
        if end <= start:
            continue
        cleaned.append({"start_frame": start, "end_frame": end})

    if not cleaned:
        raise VideoTrimError("No valid ranges to keep", status_code=400)
    return cleaned


def _build_filter(ranges: list[dict], fps: float, has_audio: bool):
    """Build a filter_complex string and output labels for the kept ranges."""
    count = len(ranges)
    parts: list[str] = []

    if count > 1:
        parts.append(
            f"[0:v]split={count}" + "".join(f"[v{i}]" for i in range(count))
        )
        if has_audio:
            parts.append(
                f"[0:a]asplit={count}" + "".join(f"[a{i}]" for i in range(count))
            )

    for i, rng in enumerate(ranges):
        start = rng["start_frame"]
        end = rng["end_frame"]

        vin = f"[v{i}]" if count > 1 else "[0:v]"
        parts.append(
            f"{vin}trim=start_frame={start}:end_frame={end},"
            f"setpts=PTS-STARTPTS[vseg{i}]"
        )

        if has_audio:
            ain = f"[a{i}]" if count > 1 else "[0:a]"
            start_s = start / fps
            end_s = end / fps
            parts.append(
                f"{ain}atrim=start={start_s:.6f}:end={end_s:.6f},"
                f"asetpts=PTS-STARTPTS[aseg{i}]"
            )

    if count == 1:
        video_label = "[vseg0]"
        audio_label = "[aseg0]" if has_audio else None
    elif has_audio:
        inputs = "".join(f"[vseg{i}][aseg{i}]" for i in range(count))
        parts.append(f"{inputs}concat=n={count}:v=1:a=1[vout][aout]")
        video_label, audio_label = "[vout]", "[aout]"
    else:
        inputs = "".join(f"[vseg{i}]" for i in range(count))
        parts.append(f"{inputs}concat=n={count}:v=1:a=0[vout]")
        video_label, audio_label = "[vout]", None

    return ";".join(parts), video_label, audio_label


def _cleanup_previews() -> None:
    """Remove stale preview renders older than the retention window."""
    now = time.time()
    for path in glob.glob(os.path.join(VIDEOS_FOLDER, "trim_preview_*.mp4")):
        try:
            if now - os.path.getmtime(path) > PREVIEW_MAX_AGE_SECONDS:
                os.remove(path)
        except OSError:
            pass


def get_trim_info(asset_id: str) -> dict:
    """Return source video details plus a duration timecode."""
    asset = _get_video_asset(asset_id)
    try:
        info = probe_video(asset["filename"])
    except VideoFrameError as e:
        raise VideoTrimError(str(e), status_code=500)

    fps = info.get("fps") or DEFAULT_FPS
    duration = info.get("duration") or 0.0
    return {
        "asset_id": asset_id,
        "filename": asset["filename"],
        "prompt": asset.get("prompt") or "",
        "duration": duration,
        "fps": fps,
        "width": info.get("width") or 0,
        "height": info.get("height") or 0,
        "frame_count": info.get("frame_count") or 0,
        "duration_timecode": format_segment_timecode(duration, max(1, int(round(fps)))),
    }


def _render(asset: dict, ranges, mode, preview: bool) -> dict:
    """Render the kept ranges to a new MP4 and return render details."""
    filename = asset["filename"]
    try:
        info = probe_video(filename)
    except VideoFrameError as e:
        raise VideoTrimError(str(e), status_code=500)

    fps = info.get("fps") or DEFAULT_FPS
    if fps <= 0:
        fps = DEFAULT_FPS
    frame_count = int(info.get("frame_count") or 0)
    if frame_count <= 0:
        raise VideoTrimError("Video has no frames to trim", status_code=400)

    kept = _normalize_ranges(ranges, frame_count)

    try:
        has_audio = bool(probe_video_audio(filename).get("has_audio"))
    except VideoAudioError:
        has_audio = False

    ffmpeg = _find_binary("ffmpeg")
    if not ffmpeg:
        raise VideoTrimError("ffmpeg not found on PATH", status_code=500)

    os.makedirs(VIDEOS_FOLDER, exist_ok=True)
    if preview:
        _cleanup_previews()
        out_filename = f"trim_preview_{uuid.uuid4().hex}.mp4"
        preset, crf = PREVIEW_PRESET, PREVIEW_CRF
    else:
        out_filename = f"trim_{uuid.uuid4().hex}.mp4"
        preset, crf = FINAL_PRESET, FINAL_CRF
    out_path = os.path.join(VIDEOS_FOLDER, out_filename)

    filter_complex, video_label, audio_label = _build_filter(kept, fps, has_audio)

    cmd = [
        ffmpeg, "-y",
        "-i", _video_path(filename),
        "-filter_complex", filter_complex,
        "-map", video_label,
    ]
    if audio_label:
        cmd += ["-map", audio_label]
    cmd += [
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-preset", preset,
        "-crf", crf,
        "-movflags", "+faststart",
        "-r", _fps_arg(fps),
    ]
    if audio_label:
        cmd += ["-c:a", "aac", "-b:a", "192k"]
    cmd.append(out_path)

    timeout = 600 if preview else 1800
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except Exception as e:
        _remove(out_path)
        raise VideoTrimError(f"ffmpeg trim failed: {e}", status_code=500)

    if result.returncode != 0 or not os.path.isfile(out_path):
        _remove(out_path)
        raise VideoTrimError(
            f"ffmpeg trim failed: {(result.stderr or '')[-300:]}", status_code=500
        )

    try:
        out_info = probe_video(out_filename)
    except VideoFrameError as e:
        if not preview:
            _remove(out_path)
        raise VideoTrimError(f"Failed to probe trimmed video: {e}", status_code=500)

    total_frames = sum(r["end_frame"] - r["start_frame"] for r in kept)
    out_fps = out_info.get("fps") or fps
    return {
        "filename": out_filename,
        "duration": out_info.get("duration") or 0.0,
        "fps": out_fps,
        "frame_count": out_info.get("frame_count") or total_frames,
        "width": out_info.get("width") or info.get("width") or 0,
        "height": out_info.get("height") or info.get("height") or 0,
        "ranges": kept,
        "mode": mode,
        "has_audio": has_audio,
    }


def render_trim(asset_id: str, ranges, mode=None, preview: bool = False) -> dict:
    """Render a trim preview or save a trimmed copy as a new library asset."""
    asset = _get_video_asset(asset_id)
    result = _render(asset, ranges, mode, preview)

    if preview:
        return {
            "filename": result["filename"],
            "url": f"/videos/{result['filename']}",
            "duration": result["duration"],
            "fps": result["fps"],
            "frame_count": result["frame_count"],
            "timecode": format_segment_timecode(
                result["duration"], max(1, int(round(result["fps"])))
            ),
        }

    return _save_trim(asset, result)


def _save_trim(asset: dict, result: dict) -> dict:
    """Persist a rendered trim as a new video asset."""
    asset_id = asset["id"]
    filename = result["filename"]
    width = result["width"]
    height = result["height"]
    duration = result["duration"]

    aspect_ratio = asset.get("aspect_ratio")
    if not aspect_ratio and width and height:
        aspect_ratio = f"{width}:{height}"

    base_name = (
        (asset.get("metadata") or {}).get("name")
        or asset.get("prompt")
        or os.path.splitext(asset.get("filename") or "video")[0]
    )
    name = f"{base_name} - Trim"

    metadata = {
        "name": name,
        "gen": {
            "mode": "video_trim",
            "source_asset_id": asset_id,
            "fps": result["fps"],
            "frame_count": result["frame_count"],
        },
        "mode": result.get("mode"),
        "source_asset_id": asset_id,
        "fps": result["fps"],
        "frame_count": result["frame_count"],
        "ranges": result["ranges"],
        "duration": duration,
    }

    try:
        new_id = save_generation(
            prompt=asset.get("prompt") or "",
            filename=filename,
            file_type="video",
            aspect_ratio=aspect_ratio or "16:9",
            width=width,
            height=height,
            duration=duration,
            parent_id=asset_id,
            derived_from=[asset_id],
            metadata=metadata,
            ident=bool(asset.get("ident")),
            transmission=bool(asset.get("transmission")),
        )
    except Exception as e:
        _remove(os.path.join(VIDEOS_FOLDER, filename))
        raise VideoTrimError(str(e), status_code=500)

    created = get_asset_by_id(new_id)
    return {
        "asset": created,
        "filename": filename,
        "duration": duration,
        "fps": result["fps"],
        "frame_count": result["frame_count"],
    }
