"""Binary .bif (Base Index Frames) and Jellyfin .trickplay tile-folder readers.

Supports zero-copy byte-range JPEG extraction from local .bif files (and in-memory
remote BIF payloads) plus Jellyfin .trickplay sprite-sheet folders for:
1. Mouse-over seekbar video scrubbing thumbnails
2. Automatic video screencap posters when no poster image exists in the folder
3. Library card hover scrubbing
"""

from __future__ import annotations

import bisect
import re
import struct
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

BIF_MAGIC = b"\x89BIF\r\n\x1a\n"
BIF_HEADER_SIZE = 64
TRICKPLAY_DIR_RE = re.compile(r"^(\d+)\s*-\s*(\d+)\s*x\s*(\d+)(?:\s*-\s*(\d+)\s*(?:ms)?)?$", re.IGNORECASE)
TRICKPLAY_TILE_RE = re.compile(r"^(\d+)\.jpe?g$", re.IGNORECASE)


class BifIndex:
    """Parsed BIF frame offset table backed by either a filesystem Path or raw bytes."""

    def __init__(
        self,
        *,
        version: int,
        image_count: int,
        interval_ms: int,
        timestamps_ms: list[int],
        offsets: list[tuple[int, int]],
        path: Path | None = None,
        raw_bytes: bytes | None = None,
    ) -> None:
        self.version = version
        self.image_count = image_count
        self.interval_ms = interval_ms
        self.timestamps_ms = timestamps_ms
        self.offsets = offsets  # (start_byte, length_bytes)
        self.path = path
        self.raw_bytes = raw_bytes

    @classmethod
    def from_file(cls, path: Path) -> BifIndex:
        with path.open("rb") as fh:
            header = fh.read(BIF_HEADER_SIZE)
            if len(header) < BIF_HEADER_SIZE or header[:8] != BIF_MAGIC:
                raise ValueError(f"Invalid BIF header in {path}")
            version, image_count, multiplier = struct.unpack_from("<III", header, 8)
            interval_ms = multiplier if multiplier > 0 else 1000
            table_entries = image_count + 1
            table_bytes = fh.read(table_entries * 8)
            if len(table_bytes) < table_entries * 8:
                raise ValueError(f"Truncated BIF index table in {path}")
            timestamps_ms, offsets = _parse_index_table(table_bytes, image_count, interval_ms)
            return cls(
                version=version,
                image_count=image_count,
                interval_ms=interval_ms,
                timestamps_ms=timestamps_ms,
                offsets=offsets,
                path=path,
            )

    @classmethod
    def from_bytes(cls, data: bytes) -> BifIndex:
        if len(data) < BIF_HEADER_SIZE or data[:8] != BIF_MAGIC:
            raise ValueError("Invalid BIF payload header")
        version, image_count, multiplier = struct.unpack_from("<III", data, 8)
        interval_ms = multiplier if multiplier > 0 else 1000
        table_end = BIF_HEADER_SIZE + (image_count + 1) * 8
        if len(data) < table_end:
            raise ValueError("Truncated BIF payload table")
        timestamps_ms, offsets = _parse_index_table(
            data[BIF_HEADER_SIZE:table_end], image_count, interval_ms
        )
        return cls(
            version=version,
            image_count=image_count,
            interval_ms=interval_ms,
            timestamps_ms=timestamps_ms,
            offsets=offsets,
            raw_bytes=data,
        )

    def metadata(self) -> dict[str, Any]:
        duration_ms = self.timestamps_ms[-1] if self.timestamps_ms else 0
        return {
            "version": self.version,
            "image_count": self.image_count,
            "interval_ms": self.interval_ms,
            "interval_seconds": round(self.interval_ms / 1000.0, 3),
            "duration_seconds": round(duration_ms / 1000.0, 2),
            "timestamps_sec": [round(ts / 1000.0, 2) for ts in self.timestamps_ms],
        }

    def read_frame(self, index: int) -> bytes:
        if self.image_count == 0:
            raise IndexError("BIF contains no images")
        idx = max(0, min(index, self.image_count - 1))
        start, length = self.offsets[idx]
        if length <= 0:
            raise ValueError(f"Empty frame at BIF index {idx}")
        if self.raw_bytes is not None:
            return self.raw_bytes[start : start + length]
        assert self.path is not None
        with self.path.open("rb") as fh:
            fh.seek(start)
            return fh.read(length)

    def index_for_seconds(self, seconds: float) -> int:
        if not self.timestamps_ms:
            return 0
        target_ms = max(0, int(seconds * 1000))
        pos = bisect.bisect_right(self.timestamps_ms, target_ms) - 1
        return max(0, min(pos, self.image_count - 1))

    def read_frame_at_seconds(self, seconds: float) -> bytes:
        return self.read_frame(self.index_for_seconds(seconds))

    def read_poster_frame(self) -> bytes:
        """Select a frame ~20% into the video so intro logos/black frames are skipped."""
        if self.image_count == 0:
            raise IndexError("BIF contains no images")
        poster_idx = min(self.image_count - 1, max(0, int(self.image_count * 0.2)))
        return self.read_frame(poster_idx)


def _parse_index_table(
    table_bytes: bytes,
    image_count: int,
    interval_ms: int,
) -> tuple[list[int], list[tuple[int, int]]]:
    raw_entries: list[tuple[int, int]] = []
    for i in range(image_count + 1):
        ts_idx, offset = struct.unpack_from("<II", table_bytes, i * 8)
        raw_entries.append((ts_idx, offset))

    timestamps_ms: list[int] = []
    offsets: list[tuple[int, int]] = []
    for i in range(image_count):
        ts_idx, start = raw_entries[i]
        _, next_start = raw_entries[i + 1]
        timestamps_ms.append(ts_idx * interval_ms)
        offsets.append((start, max(0, next_start - start)))

    return timestamps_ms, offsets


def find_bif_for_video(video_path: Path) -> Path | None:
    """Locate an Emby/Jellyfin .bif file in the same folder as video_path."""
    parent = video_path.parent
    if not parent.is_dir():
        return None
    stem = video_path.stem
    matches: list[Path] = []
    # Preferred Emby/Jellyfin naming: '<stem>-320-10.bif', '<stem>-480-10.bif', '<stem>.bif'
    for candidate in parent.iterdir():
        if candidate.suffix.lower() != ".bif" or not candidate.is_file():
            continue
        c_stem = candidate.stem
        if c_stem == stem or c_stem.startswith(f"{stem}-"):
            matches.append(candidate)
    if not matches:
        return None
    # Prefer widest resolution if multiple exist (e.g. -480-10 over -320-10)
    def _sort_key(p: Path) -> tuple[int, str]:
        parts = p.stem[len(stem) :].lstrip("-").split("-")
        try:
            width = int(parts[0])
        except (ValueError, IndexError):
            width = 0
        return (-width, p.name)

    matches.sort(key=_sort_key)
    return matches[0]


# Small LRU caches to avoid re-reading BIF headers on every scrub mousemove
_FILE_BIF_CACHE: OrderedDict[tuple[str, float], BifIndex] = OrderedDict()
_MAX_CACHE_ENTRIES = 64


def get_cached_bif(bif_path: Path) -> BifIndex:
    stat = bif_path.stat()
    key = (str(bif_path), stat.st_mtime)
    cached = _FILE_BIF_CACHE.get(key)
    if cached is not None:
        _FILE_BIF_CACHE.move_to_end(key)
        return cached
    parsed = BifIndex.from_file(bif_path)
    _FILE_BIF_CACHE[key] = parsed
    while len(_FILE_BIF_CACHE) > _MAX_CACHE_ENTRIES:
        _FILE_BIF_CACHE.popitem(last=False)
    return parsed


@dataclass
class LocalTrickplay:
    """Discovered Jellyfin-format .trickplay sprite-sheet directory on /media."""

    folder: Path
    width: int
    height: int
    tile_width: int
    tile_height: int
    interval_ms: int
    thumbnail_count: int
    tiles: dict[int, Path]

    @property
    def tile_count(self) -> int:
        return len(self.tiles)

    def tile_path(self, tile_index: int) -> Path | None:
        return self.tiles.get(tile_index)

    def metadata(self, tile_base_url: str = "") -> dict[str, Any]:
        payload: dict[str, Any] = {
            "source": "local_trickplay",
            "width": self.width,
            "height": self.height,
            "tile_width": self.tile_width,
            "tile_height": self.tile_height,
            "tile_count": self.tile_count,
            "thumbnail_count": self.thumbnail_count,
            "interval_ms": self.interval_ms,
        }
        if tile_base_url:
            payload["tile_base_url"] = tile_base_url
        return payload


def _read_jpeg_size(path: Path) -> tuple[int, int] | None:
    """Read (width, height) from a JPEG SOF marker using stdlib only."""
    try:
        with path.open("rb") as fh:
            if fh.read(2) != b"\xff\xd8":
                return None
            while True:
                marker_prefix = fh.read(1)
                if not marker_prefix:
                    return None
                if marker_prefix != b"\xff":
                    continue
                marker = fh.read(1)
                while marker == b"\xff":
                    marker = fh.read(1)
                if not marker:
                    return None
                code = marker[0]
                if code in (0xD8, 0xD9, 0x01) or 0xD0 <= code <= 0xD7:
                    continue
                seg_len_bytes = fh.read(2)
                if len(seg_len_bytes) < 2:
                    return None
                seg_len = struct.unpack(">H", seg_len_bytes)[0]
                if seg_len < 2:
                    return None
                # SOF0..SOF15 excluding DHT(C4), JPG(C8), DAC(CC)
                if 0xC0 <= code <= 0xCF and code not in (0xC4, 0xC8, 0xCC):
                    sof = fh.read(5)
                    if len(sof) < 5:
                        return None
                    height, width = struct.unpack(">HH", sof[1:5])
                    return (width, height) if width > 0 and height > 0 else None
                fh.seek(seg_len - 2, 1)
    except OSError:
        return None


def find_trickplay_for_video(
    video_path: Path,
    *,
    duration_seconds: float = 0.0,
    video_width: int = 0,
    video_height: int = 0,
) -> LocalTrickplay | None:
    """Locate a Jellyfin-style '<stem>.trickplay/<width> - <cols>x<rows>/' folder next to video_path."""
    parent = video_path.parent
    if not parent.is_dir():
        return None

    # Check standard '<stem>.trickplay' first, then '<filename>.trickplay'
    candidates = [
        parent / f"{video_path.stem}.trickplay",
        parent / f"{video_path.name}.trickplay",
    ]
    tp_root = next((p for p in candidates if p.is_dir()), None)
    if tp_root is None:
        stem_lower = f"{video_path.stem}.trickplay".lower()
        name_lower = f"{video_path.name}.trickplay".lower()
        for entry in parent.iterdir():
            if entry.is_dir() and entry.name.lower() in {stem_lower, name_lower}:
                tp_root = entry
                break
    if tp_root is None:
        return None

    # Find resolution subfolders (e.g. '320 - 10x10'), preferring widest thumbnails
    subfolders: list[tuple[int, int, int, int, Path]] = []
    for sub in tp_root.iterdir():
        if not sub.is_dir():
            continue
        m = TRICKPLAY_DIR_RE.match(sub.name.strip())
        if not m:
            continue
        w = int(m.group(1))
        cols = int(m.group(2))
        rows = int(m.group(3))
        interval_ms = int(m.group(4)) if m.group(4) else 10000
        if w > 0 and cols > 0 and rows > 0:
            subfolders.append((w, cols, rows, interval_ms, sub))

    if not subfolders:
        return None

    subfolders.sort(key=lambda item: (-item[0], item[4].name))

    for w, cols, rows, interval_ms, sub in subfolders:
        tiles: dict[int, Path] = {}
        for f in sub.iterdir():
            if not f.is_file():
                continue
            tm = TRICKPLAY_TILE_RE.match(f.name)
            if tm:
                tiles[int(tm.group(1))] = f
        if not tiles:
            continue

        first_tile = tiles.get(0) or tiles[min(tiles.keys())]
        img_size = _read_jpeg_size(first_tile)
        cell_w = w
        cell_h = 0
        if img_size is not None:
            img_w, img_h = img_size
            if img_w > 0 and cols > 0 and abs((img_w / cols) - w) <= 4:
                cell_w = img_w // cols
            if img_h > 0 and rows > 0:
                candidate_h = img_h // rows
                if len(tiles) >= 2 and candidate_h > 0:
                    cell_h = candidate_h
                elif candidate_h > 0 and 0.5 <= (cell_w / candidate_h) <= 4.5:
                    cell_h = candidate_h
        if cell_h <= 0:
            if video_width > 0 and video_height > 0:
                cell_h = max(1, round(cell_w * video_height / video_width))
            else:
                cell_h = max(1, round(cell_w * 9 / 16))

        capacity = len(tiles) * cols * rows
        if duration_seconds > 0 and interval_ms > 0:
            thumb_count = min(capacity, max(1, int((duration_seconds * 1000) // interval_ms) + 1))
        else:
            thumb_count = capacity

        return LocalTrickplay(
            folder=sub,
            width=cell_w,
            height=cell_h,
            tile_width=cols,
            tile_height=rows,
            interval_ms=interval_ms,
            thumbnail_count=thumb_count,
            tiles=tiles,
        )

    return None
