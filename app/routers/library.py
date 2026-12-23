"""Media library browsing, sidecar metadata/BIF serving, and HTTP 206 streaming."""

from __future__ import annotations

import json
import mimetypes
import re
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import aiofiles
from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from app.network import create_backend_client
from app.services.bif_reader import find_bif_for_video, find_trickplay_for_video, get_cached_bif
from app.services.media_server import MediaServerClient, decode_local_path, encode_local_path
from app.services.nfo_parser import (
    SUBTITLE_EXTENSIONS,
    VIDEO_EXTENSIONS,
    detect_vr_projection,
    find_artwork_for_video,
    find_nfo_for_video,
    find_subtitles_for_video,
    parse_nfo,
    resolution_label,
    srt_to_vtt,
)

router = APIRouter(prefix="/api/library", tags=["library"])

RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)")
UPSTREAM_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")
CHUNK_SIZE = 1024 * 1024  # 1 MiB streaming chunks for smooth 8K scrubbing
MAX_FAVORITE_ID_LEN = 512
MAX_FAVORITE_PAYLOAD_BYTES = 32768


def _validate_upstream_id(value: str, label: str = "item_id") -> str:
    """Reject path-traversal, query injection, or control characters in Emby/Jellyfin IDs."""
    if not value or ".." in value or not UPSTREAM_ID_RE.match(value):
        raise HTTPException(status_code=400, detail=f"Invalid {label}")
    return value


def _resolve_safe_media_path(request: Request, token: str) -> Path:
    settings = request.app.state.settings
    media_root = settings.media_path.resolve()
    try:
        rel_path = decode_local_path(token)
    except Exception as exc:
        raise HTTPException(status_code=400, detail="Invalid media path token") from exc

    target = (media_root / rel_path).resolve()
    try:
        target.relative_to(media_root)
    except ValueError as exc:
        raise HTTPException(status_code=403, detail="Access outside /media is forbidden") from exc
    if not target.exists():
        raise HTTPException(status_code=404, detail="Media file not found")
    return target


async def _file_chunk_generator(path: Path, start: int, length: int) -> AsyncIterator[bytes]:
    remaining = length
    async with aiofiles.open(path, "rb") as fh:
        await fh.seek(start)
        while remaining > 0:
            read_size = min(CHUNK_SIZE, remaining)
            chunk = await fh.read(read_size)
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


def _build_local_range_response(path: Path, range_header: str | None) -> Response:
    file_size = path.stat().st_size
    content_type, _ = mimetypes.guess_type(str(path))
    if not content_type:
        content_type = "video/mp4" if path.suffix.lower() in {".mp4", ".m4v"} else "application/octet-stream"

    if not range_header:
        headers = {
            "Accept-Ranges": "bytes",
            "Content-Length": str(file_size),
            "Cache-Control": "private, max-age=3600",
        }
        return StreamingResponse(
            _file_chunk_generator(path, 0, file_size),
            status_code=200,
            media_type=content_type,
            headers=headers,
        )

    match = RANGE_RE.match(range_header.strip())
    if not match:
        raise HTTPException(status_code=416, detail="Invalid Range header")

    start_s, end_s = match.groups()
    if start_s == "" and end_s == "":
        raise HTTPException(status_code=416, detail="Invalid empty Range")

    if start_s == "":
        suffix_len = int(end_s)
        start = max(0, file_size - suffix_len)
        end = file_size - 1
    else:
        start = int(start_s)
        end = int(end_s) if end_s else file_size - 1

    if start >= file_size or end < start:
        return Response(
            status_code=416,
            headers={"Content-Range": f"bytes */{file_size}"},
        )
    end = min(end, file_size - 1)
    content_length = end - start + 1

    headers = {
        "Content-Range": f"bytes {start}-{end}/{file_size}",
        "Accept-Ranges": "bytes",
        "Content-Length": str(content_length),
        "Cache-Control": "private, max-age=3600",
    }
    return StreamingResponse(
        _file_chunk_generator(path, start, content_length),
        status_code=206,
        media_type=content_type,
        headers=headers,
    )


# Local /media browser and sidecar (.nfo / .bif) routes


@router.get("/local/browse")
async def browse_local_media(
    request: Request,
    path: str = Query(default="", description="Relative path under /media"),
    search: str = Query(default="", description="Optional filename/title filter"),
) -> dict[str, Any]:
    settings = request.app.state.settings
    media_root = settings.media_path.resolve()

    if not media_root.is_dir():
        return {
            "available": False,
            "current_path": "",
            "parent_path": None,
            "folders": [],
            "items": [],
            "message": f"Media mount {settings.media_dir} is not mounted or does not exist.",
        }

    clean_rel = path.strip().strip("/")
    current_dir = (media_root / clean_rel).resolve() if clean_rel else media_root
    try:
        current_dir.relative_to(media_root)
    except ValueError as exc:
        raise HTTPException(status_code=403, detail="Path traversal not allowed") from exc

    if not current_dir.is_dir():
        raise HTTPException(status_code=404, detail="Directory not found")

    folders: list[dict[str, Any]] = []
    items: list[dict[str, Any]] = []
    q = search.strip().lower()
    auth = request.app.state.auth_manager
    resume_map = auth.get_resume_map(_favorites_owner_key(request))

    for entry in sorted(current_dir.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
        if entry.name.startswith("."):
            continue
        rel = str(entry.relative_to(media_root))
        if entry.is_dir():
            if entry.name.lower().endswith(".trickplay"):
                continue
            if q and q not in entry.name.lower():
                continue
            folders.append({"name": entry.name, "path": rel})
            continue
        if entry.suffix.lower() not in VIDEO_EXTENSIONS:
            continue

        nfo_path = find_nfo_for_video(entry)
        nfo = parse_nfo(nfo_path) if nfo_path else {}
        bif_path = find_bif_for_video(entry)
        art_path = find_artwork_for_video(entry)

        title = nfo.get("title") or entry.stem
        if q and q not in title.lower() and q not in entry.name.lower():
            tags_str = " ".join(nfo.get("tags", []) + [a["name"] for a in nfo.get("actors", [])]).lower()
            if q not in tags_str:
                continue

        token = encode_local_path(rel)
        vstream = nfo.get("video_stream") or {}
        width = int(vstream.get("width") or 0)
        height = int(vstream.get("height") or 0)
        codec = str(vstream.get("codec") or "").lower()
        stereo_mode = str(vstream.get("stereo_mode") or "")
        projection = detect_vr_projection(entry.name, stereo_mode=stereo_mode, width=width, height=height)

        # On /media, check for .trickplay folder alongside .bif; if both exist, .bif always wins
        local_tp = None
        if bif_path is None:
            local_tp = find_trickplay_for_video(
                entry,
                duration_seconds=nfo.get("duration_seconds", 0),
                video_width=width,
                video_height=height,
            )

        poster_url = ""
        if art_path is not None:
            poster_url = f"/api/library/local/poster/{token}"
        elif bif_path is not None:
            poster_url = f"/api/library/local/bif/{token}/poster"

        subtitles = []
        for sub in find_subtitles_for_video(entry):
            sub_rel = str(sub["path"].relative_to(media_root))
            sub_tok = encode_local_path(sub_rel)
            subtitles.append(
                {
                    "label": sub["label"],
                    "lang": sub["lang"],
                    "url": f"/api/library/local/subtitle/{sub_tok}",
                }
            )

        stat = entry.stat()
        local_id = f"local:{token}"
        items.append(
            {
                "id": local_id,
                "source": "local",
                "playback_source": "local_mount",
                "title": title,
                "filename": entry.name,
                "rel_path": rel,
                "size_bytes": stat.st_size,
                "modified_ts": int(stat.st_mtime),
                "overview": nfo.get("overview", ""),
                "year": nfo.get("year"),
                "studio": nfo.get("studio", ""),
                "actors": [a["name"] for a in nfo.get("actors", [])][:12],
                "tags": nfo.get("tags", [])[:15],
                "genres": nfo.get("genres", [])[:10],
                "width": width,
                "height": height,
                "resolution": resolution_label(width, height),
                "codec": codec,
                "duration_seconds": nfo.get("duration_seconds", 0),
                "resume_seconds": resume_map.get(local_id, 0.0),
                "projection": projection,
                "chapters": nfo.get("chapters", []),
                "subtitles": subtitles,
                "poster_url": poster_url,
                "logo_url": "",
                "stream_url": f"/api/library/local/stream/{token}",
                "has_bif": bif_path is not None,
                "bif_meta_url": f"/api/library/local/bif/{token}/meta" if bif_path else None,
                "bif_frame_base": f"/api/library/local/bif/{token}/frame" if bif_path else None,
                "has_trickplay": local_tp is not None,
                "trickplay": (
                    local_tp.metadata(tile_base_url=f"/api/library/local/trickplay/{token}/tile")
                    if local_tp is not None
                    else None
                ),
                "has_nfo": nfo_path is not None,
            }
        )

    parent_rel = None
    if current_dir != media_root:
        parent_dir = current_dir.parent
        parent_rel = "" if parent_dir == media_root else str(parent_dir.relative_to(media_root))

    return {
        "available": True,
        "current_path": clean_rel,
        "parent_path": parent_rel,
        "folders": folders,
        "items": items,
    }


@router.get("/local/stream/{token}")
async def stream_local_media(request: Request, token: str) -> Response:
    video_path = _resolve_safe_media_path(request, token)
    if not video_path.is_file():
        raise HTTPException(status_code=404, detail="Video file not found")
    return _build_local_range_response(video_path, request.headers.get("range"))


@router.get("/local/subtitle/{token}")
async def get_local_subtitle(request: Request, token: str) -> Response:
    sub_path = _resolve_safe_media_path(request, token)
    if not sub_path.is_file() or sub_path.suffix.lower() not in SUBTITLE_EXTENSIONS:
        raise HTTPException(status_code=404, detail="Subtitle file not found")
    raw = sub_path.read_text(encoding="utf-8", errors="replace")
    vtt = srt_to_vtt(raw) if sub_path.suffix.lower() == ".srt" else raw
    return Response(content=vtt, media_type="text/vtt; charset=utf-8")


@router.get("/local/poster/{token}")
async def get_local_poster(request: Request, token: str) -> Response:
    video_path = _resolve_safe_media_path(request, token)
    art = find_artwork_for_video(video_path)
    if art is None:
        raise HTTPException(status_code=404, detail="Artwork not found")
    return FileResponse(str(art), headers={"Cache-Control": "public, max-age=3600"})


@router.get("/local/bif/{token}/meta")
async def get_local_bif_meta(request: Request, token: str) -> dict[str, Any]:
    video_path = _resolve_safe_media_path(request, token)
    bif_path = find_bif_for_video(video_path)
    if bif_path is None:
        raise HTTPException(status_code=404, detail="BIF sidecar not found")
    bif = get_cached_bif(bif_path)
    return bif.metadata()


@router.get("/local/bif/{token}/poster")
async def get_local_bif_poster(request: Request, token: str) -> Response:
    video_path = _resolve_safe_media_path(request, token)
    bif_path = find_bif_for_video(video_path)
    if bif_path is None:
        raise HTTPException(status_code=404, detail="BIF sidecar not found")
    bif = get_cached_bif(bif_path)
    jpeg = bif.read_poster_frame()
    return Response(content=jpeg, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})


@router.get("/local/bif/{token}/frame/{index}")
async def get_local_bif_frame(request: Request, token: str, index: int) -> Response:
    if index < 0:
        raise HTTPException(status_code=400, detail="Invalid frame index")
    video_path = _resolve_safe_media_path(request, token)
    bif_path = find_bif_for_video(video_path)
    if bif_path is None:
        raise HTTPException(status_code=404, detail="BIF sidecar not found")
    bif = get_cached_bif(bif_path)
    try:
        jpeg = bif.read_frame(index)
    except Exception as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return Response(content=jpeg, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})


@router.get("/local/trickplay/{token}/meta")
async def get_local_trickplay_meta(request: Request, token: str) -> dict[str, Any]:
    video_path = _resolve_safe_media_path(request, token)
    tp = find_trickplay_for_video(video_path)
    if tp is None:
        raise HTTPException(status_code=404, detail="Trickplay folder not found")
    return tp.metadata(tile_base_url=f"/api/library/local/trickplay/{token}/tile")


@router.get("/local/trickplay/{token}/tile/{tile_index}")
async def get_local_trickplay_tile(request: Request, token: str, tile_index: int) -> Response:
    if tile_index < 0:
        raise HTTPException(status_code=400, detail="Invalid tile index")
    video_path = _resolve_safe_media_path(request, token)
    tp = find_trickplay_for_video(video_path)
    if tp is None:
        raise HTTPException(status_code=404, detail="Trickplay folder not found")
    tile_file = tp.tile_path(tile_index)
    if tile_file is None or not tile_file.is_file():
        raise HTTPException(status_code=404, detail="Trickplay tile not found")
    return FileResponse(str(tile_file), media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})


# Remote Emby / Jellyfin routes


def _get_media_client(request: Request) -> MediaServerClient:
    client: MediaServerClient = request.app.state.media_server
    session = getattr(request.state, "auth_session", None)
    if session and session.auth_mode == "media_server" and session.media_access_token and session.media_user_id:
        client = client.for_user(session.media_access_token, session.media_user_id)
    if not client.is_configured:
        raise HTTPException(
            status_code=400,
            detail="Media Server is not configured. Set MEDIA_SERVER (Emby or Jellyfin), MEDIA_SERVER_URL, and MEDIA_SERVER_KEY.",
        )
    return client


@router.get("/server/libraries")
async def list_server_libraries(request: Request) -> dict[str, Any]:
    client = _get_media_client(request)
    try:
        libraries = await client.get_libraries()
        return {"server_type": client.server_type, "libraries": libraries}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed querying {client.server_type}: {exc}") from exc


@router.get("/server/items")
async def list_server_items(
    request: Request,
    parent_id: str = Query(default=""),
    search: str = Query(default=""),
    genre: str = Query(default=""),
    person: str = Query(default=""),
    studio: str = Query(default=""),
    view: str = Query(default="all"),
    start_index: int = Query(default=0, ge=0),
    limit: int = Query(default=48, ge=1, le=200),
    sort_by: str = Query(default="DateCreated"),
    sort_order: str = Query(default="Descending"),
) -> dict[str, Any]:
    client = _get_media_client(request)
    try:
        result = await client.get_items(
            parent_id=parent_id,
            search=search,
            genre=genre,
            person=person,
            studio=studio,
            view=view,
            start_index=start_index,
            limit=limit,
            sort_by=sort_by,
            sort_order=sort_order,
        )
        auth = request.app.state.auth_manager
        resume_map = auth.get_resume_map(_favorites_owner_key(request))
        for item in result.get("items") or []:
            if not item.get("resume_seconds") and item.get("id") in resume_map:
                item["resume_seconds"] = resume_map[item["id"]]
        return result
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed fetching items from {client.server_type}: {exc}") from exc


@router.get("/server/subtitle/{item_id}/{media_source_id}/{stream_index}")
async def proxy_server_subtitle(
    request: Request,
    item_id: str,
    media_source_id: str,
    stream_index: int,
) -> Response:
    item_id = _validate_upstream_id(item_id, "item_id")
    media_source_id = _validate_upstream_id(media_source_id, "media_source_id")
    if stream_index < 0:
        raise HTTPException(status_code=400, detail="Invalid stream_index")
    client = _get_media_client(request)
    url = client._url(f"/Videos/{item_id}/{media_source_id}/Subtitles/{stream_index}/Stream.vtt")
    async with create_backend_client(request.app.state.settings, timeout=15.0) as http:
        resp = await http.get(url, headers=client._headers())
        if resp.status_code >= 400:
            raise HTTPException(status_code=resp.status_code, detail="Subtitle stream unavailable")
        return Response(content=resp.text, media_type="text/vtt; charset=utf-8")


@router.get("/server/filters")
async def list_server_filters(request: Request, parent_id: str = Query(default="")) -> dict[str, Any]:
    client = _get_media_client(request)
    return await client.get_filters(parent_id=parent_id)


@router.get("/server/image/{item_id}")
async def proxy_server_image(
    request: Request,
    item_id: str,
    maxWidth: int = Query(default=480, ge=64, le=1920),
    imageType: str = Query(default="Primary"),
) -> Response:
    item_id = _validate_upstream_id(item_id, "item_id")
    if imageType not in {"Primary", "Logo", "Thumb", "Backdrop"}:
        raise HTTPException(status_code=400, detail="Invalid imageType")
    client = _get_media_client(request)
    try:
        data, content_type = await client.fetch_image(item_id, max_width=maxWidth, image_type=imageType)
    except Exception as exc:
        raise HTTPException(status_code=404, detail=f"Image unavailable: {exc}") from exc
    return Response(content=data, media_type=content_type, headers={"Cache-Control": "public, max-age=3600"})


@router.get("/server/chapter-image/{item_id}/{chapter_index}")
async def proxy_server_chapter_image(
    request: Request,
    item_id: str,
    chapter_index: int,
    maxWidth: int = Query(default=320, ge=64, le=1280),
) -> Response:
    item_id = _validate_upstream_id(item_id, "item_id")
    if chapter_index < 0:
        raise HTTPException(status_code=400, detail="Invalid chapter_index")
    client = _get_media_client(request)
    try:
        data, content_type = await client.fetch_chapter_image(item_id, chapter_index, max_width=maxWidth)
    except Exception as exc:
        raise HTTPException(status_code=404, detail=f"Chapter image unavailable: {exc}") from exc
    return Response(content=data, media_type=content_type, headers={"Cache-Control": "public, max-age=86400"})


@router.get("/server/trickplay/{item_id}/{width}/{tile_index}")
async def proxy_server_trickplay_tile(
    request: Request,
    item_id: str,
    width: int,
    tile_index: int,
    media_source_id: str = Query(default=""),
) -> Response:
    item_id = _validate_upstream_id(item_id, "item_id")
    if media_source_id:
        media_source_id = _validate_upstream_id(media_source_id, "media_source_id")
    if width < 64 or width > 4096:
        raise HTTPException(status_code=400, detail="Invalid trickplay width")
    if tile_index < 0:
        raise HTTPException(status_code=400, detail="Invalid tile index")
    client = _get_media_client(request)
    if client.server_type != "jellyfin":
        raise HTTPException(status_code=404, detail="Trickplay tile endpoint is only available for Jellyfin")
    try:
        data, content_type = await client.fetch_trickplay_tile(
            item_id=item_id,
            width=width,
            tile_index=tile_index,
            media_source_id=media_source_id,
        )
    except Exception as exc:
        raise HTTPException(status_code=404, detail=f"Trickplay tile unavailable: {exc}") from exc
    return Response(content=data, media_type=content_type, headers={"Cache-Control": "public, max-age=86400"})


@router.get("/server/bif/{item_id}/meta")
async def get_server_bif_meta(request: Request, item_id: str) -> dict[str, Any]:
    item_id = _validate_upstream_id(item_id, "item_id")
    client = _get_media_client(request)
    bif = await client.fetch_remote_bif(item_id)
    if bif is None:
        raise HTTPException(status_code=404, detail="Remote BIF not available")
    return bif.metadata()


@router.get("/server/bif/{item_id}/frame/{index}")
async def get_server_bif_frame(request: Request, item_id: str, index: int) -> Response:
    item_id = _validate_upstream_id(item_id, "item_id")
    if index < 0:
        raise HTTPException(status_code=400, detail="Invalid frame index")
    client = _get_media_client(request)
    bif = await client.fetch_remote_bif(item_id)
    if bif is None:
        raise HTTPException(status_code=404, detail="Remote BIF not available")
    try:
        jpeg = bif.read_frame(index)
    except Exception as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return Response(content=jpeg, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})


@router.get("/server/stream/{item_id}")
async def proxy_server_stream(request: Request, item_id: str) -> Response:
    """Direct byte-range proxy stream (no transcoding; pure static stream)."""
    item_id = _validate_upstream_id(item_id, "item_id")
    client = _get_media_client(request)
    settings = request.app.state.settings
    upstream_url = client.build_direct_stream_url(item_id)

    req_headers = dict(client._headers())
    if "range" in request.headers:
        req_headers["Range"] = request.headers["range"]

    http_client = create_backend_client(settings, timeout=60.0)
    req = http_client.build_request("GET", upstream_url, headers=req_headers)
    upstream_resp = await http_client.send(req, stream=True)

    if upstream_resp.status_code >= 400:
        status = upstream_resp.status_code
        await upstream_resp.aclose()
        await http_client.aclose()
        raise HTTPException(status_code=status, detail="Upstream media stream error")

    passthrough_headers = {}
    for hdr in ("content-length", "content-range", "accept-ranges", "etag", "last-modified"):
        if hdr in upstream_resp.headers:
            passthrough_headers[hdr] = upstream_resp.headers[hdr]
    passthrough_headers.setdefault("Accept-Ranges", "bytes")
    media_type = upstream_resp.headers.get("content-type", "video/mp4")

    async def _stream_iter() -> AsyncIterator[bytes]:
        try:
            async for chunk in upstream_resp.aiter_bytes(chunk_size=CHUNK_SIZE):
                yield chunk
        finally:
            await upstream_resp.aclose()
            await http_client.aclose()

    return StreamingResponse(
        _stream_iter(),
        status_code=upstream_resp.status_code,
        media_type=media_type,
        headers=passthrough_headers,
    )


class PlaybackReportRequest(BaseModel):
    item_id: str
    event: str  # start | progress | stop
    position_seconds: float = 0.0
    is_paused: bool = False
    incognito: bool = False


class FavoriteToggleRequest(BaseModel):
    item_id: str
    item: dict[str, Any]


class ResumeSaveRequest(BaseModel):
    item_id: str
    position_seconds: float = 0.0
    duration_seconds: float = 0.0
    incognito: bool = False


def _favorites_owner_key(request: Request) -> str:
    session = getattr(request.state, "auth_session", None)
    if session and session.auth_mode in {"media_server", "local_sqlite"} and session.username:
        return f"{session.auth_mode}:{session.username.lower()}"
    return "default"


@router.get("/favorites")
async def get_favorites(request: Request) -> dict[str, Any]:
    """Return VRPossible-only favorites stored in /config/vrpossible.db."""
    auth = request.app.state.auth_manager
    owner = _favorites_owner_key(request)
    return {"items": auth.list_favorites(owner)}


@router.post("/favorites")
async def save_favorite(request: Request, body: FavoriteToggleRequest) -> dict[str, Any]:
    if not body.item_id or len(body.item_id) > MAX_FAVORITE_ID_LEN:
        raise HTTPException(status_code=400, detail="Invalid favorite item_id")
    if len(json.dumps(body.item, separators=(",", ":")).encode("utf-8")) > MAX_FAVORITE_PAYLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Favorite metadata payload exceeds size limit")
    auth = request.app.state.auth_manager
    owner = _favorites_owner_key(request)
    auth.add_favorite(owner, body.item_id, body.item)
    return {"ok": True, "favorited": True, "item_id": body.item_id}


@router.delete("/favorites/{item_id:path}")
async def delete_favorite(request: Request, item_id: str) -> dict[str, Any]:
    if not item_id or len(item_id) > MAX_FAVORITE_ID_LEN:
        raise HTTPException(status_code=400, detail="Invalid favorite item_id")
    auth = request.app.state.auth_manager
    owner = _favorites_owner_key(request)
    auth.remove_favorite(owner, item_id)
    return {"ok": True, "favorited": False, "item_id": item_id}


@router.get("/resume")
async def get_resume_positions(request: Request) -> dict[str, Any]:
    auth = request.app.state.auth_manager
    owner = _favorites_owner_key(request)
    return {"positions": auth.get_resume_map(owner)}


@router.post("/resume")
async def save_resume_position(request: Request, body: ResumeSaveRequest) -> dict[str, Any]:
    if body.incognito:
        return {"ok": True, "skipped": True, "reason": "Incognito mode enabled"}
    if not body.item_id or len(body.item_id) > MAX_FAVORITE_ID_LEN:
        raise HTTPException(status_code=400, detail="Invalid item_id")
    auth = request.app.state.auth_manager
    owner = _favorites_owner_key(request)
    auth.save_resume_position(owner, body.item_id, body.position_seconds, body.duration_seconds)
    return {"ok": True, "item_id": body.item_id, "position_seconds": body.position_seconds}


@router.post("/server/playback")
async def report_server_playback(request: Request, body: PlaybackReportRequest) -> dict[str, Any]:
    """Report playback progress to Emby/Jellyfin unless Incognito mode is active."""
    if body.incognito:
        return {"ok": True, "skipped": True, "reason": "Incognito mode enabled"}
    item_id = _validate_upstream_id(body.item_id, "item_id")
    client: MediaServerClient = request.app.state.media_server
    session = getattr(request.state, "auth_session", None)
    if session and session.auth_mode == "media_server" and session.media_access_token and session.media_user_id:
        client = client.for_user(session.media_access_token, session.media_user_id)
    if not client.is_configured:
        return {"ok": True, "skipped": True, "reason": "Media server not configured"}
    return await client.report_playback(
        event=body.event,
        item_id=item_id,
        position_seconds=body.position_seconds,
        is_paused=body.is_paused,
    )
