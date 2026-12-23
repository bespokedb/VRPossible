"""NFO XML sidecar metadata parser & VR projection auto-detector.

Supports Emby, Jellyfin, and Kodi-compatible .nfo files alongside local video files.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from defusedxml import ElementTree as ET

VIDEO_EXTENSIONS = {".mp4", ".mkv", ".webm", ".mov", ".m4v", ".avi", ".ts"}
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")
SUBTITLE_EXTENSIONS = (".vtt", ".srt")


def find_subtitles_for_video(video_path: Path) -> list[dict[str, Any]]:
    """Locate sidecar .vtt and .srt subtitle files matching a video's stem."""
    stem = video_path.stem
    parent = video_path.parent
    if not parent.is_dir():
        return []
    found: list[dict[str, Any]] = []
    seen: set[Path] = set()
    try:
        for entry in sorted(parent.iterdir(), key=lambda p: p.name.lower()):
            if not entry.is_file():
                continue
            ext = entry.suffix.lower()
            if ext not in SUBTITLE_EXTENSIONS:
                continue
            if entry.stem == stem or entry.stem.startswith(f"{stem}."):
                if entry in seen:
                    continue
                seen.add(entry)
                lang_part = entry.stem[len(stem) :].lstrip(".")
                label = lang_part.upper() if lang_part else "Default"
                found.append({"path": entry, "lang": lang_part or "und", "label": f"{label} ({ext})"})
    except OSError:
        return []
    return found


def srt_to_vtt(raw_text: str) -> str:
    """Convert SubRip (.srt) text into standard WebVTT."""
    cleaned = raw_text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    if cleaned.lstrip().startswith("WEBVTT"):
        return cleaned
    converted = re.sub(
        r"(\d{2}:\d{2}:\d{2}),(\d{3})\s*-->\s*(\d{2}:\d{2}:\d{2}),(\d{3})",
        r"\1.\2 --> \3.\4",
        cleaned,
    )
    return f"WEBVTT\n\n{converted}\n"


def find_nfo_for_video(video_path: Path) -> Path | None:
    """Locate the matching .nfo file next to a video file."""
    exact = video_path.with_suffix(".nfo")
    if exact.is_file():
        return exact
    movie_nfo = video_path.parent / "movie.nfo"
    if movie_nfo.is_file():
        return movie_nfo
    return None


def find_artwork_for_video(video_path: Path) -> Path | None:
    """Locate poster/thumb/fanart artwork next to a video file."""
    stem = video_path.stem
    parent = video_path.parent
    candidates = [
        f"{stem}-poster",
        f"{stem}-thumb",
        f"{stem}-landscape",
        f"{stem}-fanart",
        stem,
        "poster",
        "folder",
        "thumb",
        "landscape",
        "fanart",
    ]
    for base in candidates:
        for ext in IMAGE_EXTENSIONS:
            candidate = parent / f"{base}{ext}"
            if candidate.is_file():
                return candidate
    return None


def _text(node: Any, tag: str) -> str:
    el = node.find(tag)
    if el is not None and el.text:
        return el.text.strip()
    return ""


def _parse_int(val: str) -> int:
    try:
        return int(float(val))
    except (ValueError, TypeError):
        return 0


def _parse_timecode_to_seconds(raw: str) -> float:
    raw = (raw or "").strip()
    if not raw:
        return 0.0
    if raw.replace(".", "", 1).isdigit():
        return float(raw)
    parts = raw.split(":")
    try:
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        if len(parts) == 2:
            return int(parts[0]) * 60 + float(parts[1])
    except ValueError:
        return 0.0
    return 0.0


def parse_nfo(nfo_path: Path) -> dict[str, Any]:
    """Parse an Emby/Jellyfin/Kodi .nfo XML file into normalized metadata."""
    try:
        tree = ET.parse(str(nfo_path))
        root = tree.getroot()
    except Exception:
        return {}

    if root is None:
        return {}

    genres = [g.text.strip() for g in root.findall("genre") if g.text and g.text.strip()]
    tags = [t.text.strip() for t in root.findall("tag") if t.text and t.text.strip()]
    studios = [s.text.strip() for s in root.findall("studio") if s.text and s.text.strip()]

    actors: list[dict[str, str]] = []
    for actor_el in root.findall("actor"):
        name = _text(actor_el, "name")
        if name:
            actors.append(
                {
                    "name": name,
                    "role": _text(actor_el, "role"),
                }
            )

    video_stream: dict[str, Any] = {}
    vid_el = root.find(".//fileinfo/streamdetails/video")
    if vid_el is not None:
        video_stream = {
            "codec": _text(vid_el, "codec").lower(),
            "width": _parse_int(_text(vid_el, "width")),
            "height": _parse_int(_text(vid_el, "height")),
            "aspect": _text(vid_el, "aspect"),
            "stereo_mode": _text(vid_el, "stereomode"),
            "duration_seconds": _parse_int(_text(vid_el, "durationinseconds")),
        }

    # Optional chapters embedded in NFO (<chapters><chapter> or <chapterinfo>)
    chapters: list[dict[str, Any]] = []
    for ch in root.findall(".//chapter"):
        title = _text(ch, "name") or _text(ch, "title") or ch.attrib.get("name", "")
        pos = (
            _text(ch, "start")
            or _text(ch, "position")
            or _text(ch, "time")
            or ch.attrib.get("start", "")
        )
        sec = _parse_timecode_to_seconds(pos)
        if title or sec > 0:
            chapters.append({"title": title or f"Chapter {len(chapters) + 1}", "start_seconds": sec})

    premiered = _text(root, "premiered") or _text(root, "releasedate") or _text(root, "aired")
    year = _parse_int(_text(root, "year"))
    if not year and len(premiered) >= 4 and premiered[:4].isdigit():
        year = int(premiered[:4])

    runtime_min = _parse_int(_text(root, "runtime"))
    duration_sec = video_stream.get("duration_seconds") or (runtime_min * 60 if runtime_min else 0)

    return {
        "title": _text(root, "title") or _text(root, "originaltitle"),
        "original_title": _text(root, "originaltitle"),
        "overview": _text(root, "plot") or _text(root, "outline"),
        "studio": studios[0] if studios else "",
        "studios": studios,
        "premiered": premiered,
        "year": year or None,
        "duration_seconds": duration_sec,
        "genres": genres,
        "tags": tags,
        "actors": actors,
        "video_stream": video_stream,
        "chapters": chapters,
    }


RESOLUTION_TIERS: tuple[tuple[int, str], ...] = (
    (7000, "8K"),
    (5400, "6K"),
    (4600, "5K"),
    (3600, "4K"),
    (2400, "2.5K"),
    (1800, "1080p"),
)

FISHEYE_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (
        ("mkx200", "mkx220", "vrca220", "rf52", "rf5.2", "fisheye200", "fisheye_200", "200_sbs", "200deg", "vr200", "f200"),
        "FISHEYE_200_SBS",
    ),
    (
        ("fisheye190", "fisheye_190", "190_sbs", "190deg", "vr190", "f190"),
        "FISHEYE_190_SBS",
    ),
    (
        ("fisheye180", "fisheye_180", "fisheye", "_f180", "f180_"),
        "FISHEYE_180_SBS",
    ),
)


def resolution_label(width: int, height: int) -> str:
    """Return human-readable VR/video resolution badge (e.g. 8K, 6K, 4K, 1080p)."""
    max_dim = max(width or 0, height or 0)
    for threshold, label in RESOLUTION_TIERS:
        if max_dim >= threshold:
            return label
    return f"{height or width}p" if max_dim > 0 else ""


def detect_vr_projection(
    filename: str,
    stereo_mode: str = "",
    width: int = 0,
    height: int = 0,
) -> str:
    """Auto-detect VR projection format from filename tokens, NFO/API stereo mode, and aspect."""
    lower = f"{filename} {stereo_mode}".lower()

    # 1. Fisheye projections (MKX200, Canon RF5.2, Equidistant Fisheye 180/190/200)
    for tokens, projection in FISHEYE_RULES:
        if any(tok in lower for tok in tokens):
            return projection

    is_tb = bool(
        re.search(r"(^|[._\-\s\[])(tb|ou|overunder|topbottom|3dv|tab|half_tb|full_tb)($|[._\-\s\]])", lower)
        or "topandbottom" in lower
        or "top_bottom" in lower
    )
    is_sbs = bool(
        re.search(r"(^|[._\-\s\[])(sbs|lr|3dh|sidebyside|half_sbs|full_sbs|180x180)($|[._\-\s\]])", lower)
        or "sidebyside" in lower
        or "left_right" in lower
    )
    is_mono = bool(re.search(r"(^|[._\-\s\[])mono($|[._\-\s\]])", lower))

    # 2. 360° projections
    if "360" in lower:
        if is_tb:
            return "360_TB"
        if is_sbs:
            return "360_SBS"
        if is_mono:
            return "360_MONO"
        # 1:1 360 videos are typically Top-Bottom stereo; 2:1 are typically Mono or SBS
        if width and height and abs((width / height) - 1.0) < 0.15:
            return "360_TB"
        return "360_SBS"

    # 3. 180° projections
    if "180" in lower or is_sbs or is_tb:
        if is_tb:
            return "180_TB"
        if is_mono:
            return "180_MONO"
        return "180_SBS"

    # Default VR fallback
    return "180_SBS"
