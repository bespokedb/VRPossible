"""Emby and Jellyfin REST API client with local /media path mapping.

Selects API path prefixes and authentication headers based on ``MEDIA_SERVER``
(``emby`` or ``jellyfin``). When an item's path maps onto the local ``/media``
mount, playback and ``.nfo``/``.bif`` sidecar reads are served directly from disk.
"""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

from app.config import Settings
from app.network import create_backend_client
from app.services.bif_reader import BifIndex, find_bif_for_video, find_trickplay_for_video
from app.services.nfo_parser import (
    detect_vr_projection,
    find_artwork_for_video,
    find_nfo_for_video,
    find_subtitles_for_video,
    parse_nfo,
    resolution_label,
)


def encode_local_path(rel_path: str) -> str:
    return base64.urlsafe_b64encode(rel_path.encode("utf-8")).decode("ascii").rstrip("=")


def decode_local_path(token: str) -> str:
    padding = "=" * (-len(token) % 4)
    return base64.urlsafe_b64decode(token + padding).decode("utf-8")


def map_remote_path_to_local(remote_path: str, settings: Settings) -> Path | None:
    """Map an Emby/Jellyfin server filesystem path to a readable local file under /media."""
    if not remote_path:
        return None
    media_root = settings.media_path.resolve()
    if not media_root.is_dir():
        return None

    normalized_remote = remote_path.replace("\\", "/")

    # 1. Explicit MEDIA_PATH_MAP prefixes (e.g. '/data/vr:/media/vr')
    for remote_prefix, local_prefix in settings.parsed_path_maps():
        if normalized_remote.startswith(remote_prefix + "/") or normalized_remote == remote_prefix:
            suffix = normalized_remote[len(remote_prefix) :].lstrip("/")
            candidate = (Path(local_prefix) / suffix).resolve()
            if _is_within(candidate, media_root) and candidate.is_file():
                return candidate

    # 2. Direct path match (if container shares identical path)
    direct = Path(normalized_remote)
    if direct.is_absolute():
        try:
            resolved = direct.resolve()
            if _is_within(resolved, media_root) and resolved.is_file():
                return resolved
        except Exception:
            pass

    # 3. Suffix heuristic: match trailing folder/filename inside /media (e.g. '/mnt/user/VR/Movie/file.mp4')
    parts = [p for p in normalized_remote.split("/") if p]
    for depth in (3, 2, 1):
        if len(parts) >= depth:
            candidate = (media_root / Path(*parts[-depth:])).resolve()
            if _is_within(candidate, media_root) and candidate.is_file():
                return candidate

    return None


def _is_within(candidate: Path, root: Path) -> bool:
    try:
        candidate.relative_to(root)
        return True
    except ValueError:
        return False


class MediaServerClient:
    """Unified Emby + Jellyfin REST adapter."""

    def __init__(
        self,
        settings: Settings,
        *,
        override_token: str | None = None,
        override_user_id: str | None = None,
    ) -> None:
        self.settings = settings
        self._override_token = override_token
        self._cached_user_id: str | None = override_user_id
        self._remote_bif_cache: dict[str, BifIndex] = {}

    def for_user(self, access_token: str, user_id: str) -> MediaServerClient:
        """Return a scoped client using a signed-in Emby/Jellyfin user's own token and ID."""
        scoped = MediaServerClient(
            self.settings,
            override_token=access_token,
            override_user_id=user_id,
        )
        scoped._remote_bif_cache = self._remote_bif_cache
        return scoped

    @property
    def server_type(self) -> str:
        return self.settings.normalized_media_server

    @property
    def has_server_url(self) -> bool:
        return bool(self.server_type and self.settings.media_server_url)

    @property
    def is_configured(self) -> bool:
        if self.settings.auth_mode == "media_server":
            return self.has_server_url
        return bool(self.has_server_url and (self._override_token or self.settings.media_server_key))

    @property
    def api_prefix(self) -> str:
        """Emby uses /emby/... prefix; Jellyfin uses root /... paths."""
        return "/emby" if self.server_type == "emby" else ""

    def _url(self, path: str) -> str:
        base = self.settings.media_server_url.rstrip("/")
        clean_path = path if path.startswith("/") else f"/{path}"
        return f"{base}{self.api_prefix}{clean_path}"

    def _headers(self) -> dict[str, str]:
        key = self._override_token if self._override_token is not None else self.settings.media_server_key
        if self.server_type == "jellyfin":
            auth = (
                f'MediaBrowser Client="VRPossible", Device="VRPossible", '
                f'DeviceId="vrpossible-web", Version="1.0.0", Token="{key}"'
            )
            return {
                "Authorization": auth,
                "X-Emby-Token": key,
                "Accept": "application/json",
            }
        # Emby standard header
        return {
            "X-Emby-Token": key,
            "X-Emby-Authorization": (
                'MediaBrowser Client="VRPossible", Device="VRPossible", '
                'DeviceId="vrpossible-web", Version="1.0.0"'
            ),
            "Accept": "application/json",
        }

    async def authenticate_by_name(self, username: str, password: str) -> dict[str, Any] | None:
        """Authenticate a user directly against Emby or Jellyfin and return scoped token + user info."""
        if not self.has_server_url:
            raise RuntimeError("Media server URL is not configured")
        auth_header = (
            'MediaBrowser Client="VRPossible", Device="VRPossible", '
            'DeviceId="vrpossible-web", Version="1.0.0"'
        )
        headers = {
            "Authorization": auth_header,
            "X-Emby-Authorization": auth_header,
            "Content-Type": "application/json",
            "Accept": "application/json",
        }
        payload = {"Username": username.strip(), "Pw": password}
        async with create_backend_client(self.settings, timeout=12.0) as client:
            resp = await client.post(
                self._url("/Users/AuthenticateByName"),
                headers=headers,
                json=payload,
            )
            if resp.status_code in {401, 403}:
                return None
            resp.raise_for_status()
            data = resp.json()
            token = data.get("AccessToken")
            user = data.get("User") or {}
            user_id = str(user.get("Id") or "")
            if not token or not user_id:
                return None
            is_admin = bool((user.get("Policy") or {}).get("IsAdministrator"))
            return {
                "access_token": str(token),
                "user_id": user_id,
                "username": str(user.get("Name") or username.strip()),
                "role": "admin" if is_admin else "user",
            }

    async def get_user_id(self) -> str:
        if self._cached_user_id:
            return self._cached_user_id
        async with create_backend_client(self.settings) as client:
            resp = await client.get(self._url("/Users"), headers=self._headers())
            resp.raise_for_status()
            users = resp.json()
            if not users:
                raise RuntimeError(f"No users returned by {self.server_type} server")
            # Prefer an admin user when available
            admin = next((u for u in users if u.get("Policy", {}).get("IsAdministrator")), users[0])
            self._cached_user_id = str(admin["Id"])
            return self._cached_user_id

    async def get_libraries(self) -> list[dict[str, Any]]:
        user_id = await self.get_user_id()
        async with create_backend_client(self.settings) as client:
            resp = await client.get(self._url(f"/Users/{user_id}/Views"), headers=self._headers())
            if resp.status_code >= 400:
                resp = await client.get(self._url("/Library/MediaFolders"), headers=self._headers())
            resp.raise_for_status()
            items = resp.json().get("Items", [])
            return [
                {
                    "id": str(item.get("Id")),
                    "name": item.get("Name", "Library"),
                    "collection_type": item.get("CollectionType", ""),
                }
                for item in items
            ]

    async def get_items(
        self,
        *,
        parent_id: str = "",
        search: str = "",
        genre: str = "",
        person: str = "",
        studio: str = "",
        view: str = "all",
        start_index: int = 0,
        limit: int = 48,
        sort_by: str = "DateCreated",
        sort_order: str = "Descending",
    ) -> dict[str, Any]:
        user_id = await self.get_user_id()
        effective_sort_by = sort_by
        effective_sort_order = sort_order
        fields = (
            "Path,MediaSources,MediaStreams,Overview,Genres,Tags,People,"
            "Studios,Chapters,PremiereDate,ProductionYear,RunTimeTicks,UserData,Video3DFormat"
        )
        if self.server_type == "jellyfin":
            fields += ",Trickplay"

        params: dict[str, Any] = {
            "Recursive": "true",
            "IncludeItemTypes": "Movie,Video,Episode",
            "StartIndex": start_index,
            "Limit": limit,
            "Fields": fields,
        }
        if view == "continue":
            params["Filters"] = "IsResumable"
            effective_sort_by = "DatePlayed"
            effective_sort_order = "Descending"
        elif view == "recent":
            effective_sort_by = "DateCreated"
            effective_sort_order = "Descending"

        params["SortBy"] = effective_sort_by
        params["SortOrder"] = effective_sort_order
        if parent_id:
            params["ParentId"] = parent_id
        if search:
            params["SearchTerm"] = search
        if genre:
            params["Genres"] = genre
        if person:
            params["Person"] = person
        if studio:
            params["Studios"] = studio

        async with create_backend_client(self.settings) as client:
            resp = await client.get(
                self._url(f"/Users/{user_id}/Items"),
                headers=self._headers(),
                params=params,
            )
            resp.raise_for_status()
            payload = resp.json()

        raw_items = payload.get("Items", [])
        total = payload.get("TotalRecordCount", len(raw_items))
        normalized = [self._normalize_item(item) for item in raw_items]
        return {"items": normalized, "total": total, "server_type": self.server_type}

    async def get_filters(self, parent_id: str = "") -> dict[str, Any]:
        user_id = await self.get_user_id()
        base_params: dict[str, Any] = {
            "UserId": user_id,
            "Recursive": "true",
            "IncludeItemTypes": "Movie,Video,Episode",
        }
        if parent_id:
            base_params["ParentId"] = parent_id

        tags: list[str] = []
        studios: list[str] = []
        genres: list[str] = []

        def _extract_names(raw_list: Any) -> list[str]:
            out: list[str] = []
            if not isinstance(raw_list, list):
                return out
            for entry in raw_list:
                if isinstance(entry, str) and entry.strip():
                    out.append(entry.strip())
                elif isinstance(entry, dict) and entry.get("Name"):
                    out.append(str(entry["Name"]).strip())
            return out

        async with create_backend_client(self.settings) as client:
            # Dedicated /Genres and /Studios endpoints (reliable across Emby 4.8+ and Jellyfin)
            try:
                r_genres = await client.get(self._url("/Genres"), headers=self._headers(), params=base_params)
                if r_genres.status_code < 400:
                    genres = _extract_names(r_genres.json().get("Items", []))
            except Exception:
                pass

            try:
                r_studios = await client.get(self._url("/Studios"), headers=self._headers(), params=base_params)
                if r_studios.status_code < 400:
                    studios = _extract_names(r_studios.json().get("Items", []))
            except Exception:
                pass

            # Fallback to /Items/Filters2 and /Items/Filters if either list is still empty
            if not genres or not studios:
                for endpoint in ("/Items/Filters2", "/Items/Filters"):
                    try:
                        resp = await client.get(self._url(endpoint), headers=self._headers(), params=base_params)
                        if resp.status_code >= 400:
                            continue
                        data = resp.json()
                        if not genres:
                            genres = _extract_names(data.get("Genres", []))
                        if not studios:
                            studios = _extract_names(data.get("Studios", []))
                        if not tags:
                            tags = _extract_names(data.get("Tags", []))
                    except Exception:
                        continue

        return {
            "genres": sorted(set(genres), key=str.lower)[:300],
            "studios": sorted(set(studios), key=str.lower)[:300],
            "tags": sorted(set(tags), key=str.lower)[:300],
        }

    @staticmethod
    def _extract_jellyfin_trickplay(
        item: dict[str, Any],
        item_id: str,
        preferred_source_id: str,
    ) -> dict[str, Any] | None:
        """Extract Jellyfin BaseItemDto.Trickplay metadata (supports nested & flat formats)."""
        raw_tp = item.get("Trickplay")
        if not isinstance(raw_tp, dict) or not raw_tp:
            return None

        resolved_source_id = ""
        res_map: dict[str, Any] | None = None

        # Detect nested format: { "<mediaSourceId>": { "320": { "Width": 320, ... } } }
        first_val = next(iter(raw_tp.values()), None)
        if isinstance(first_val, dict) and "Width" not in first_val and "TileWidth" not in first_val:
            if preferred_source_id and isinstance(raw_tp.get(preferred_source_id), dict):
                resolved_source_id = preferred_source_id
                res_map = raw_tp[preferred_source_id]
            else:
                for src_key, candidate in raw_tp.items():
                    if isinstance(candidate, dict) and candidate:
                        resolved_source_id = str(src_key)
                        res_map = candidate
                        break
        else:
            # Flat format: { "320": { "Width": 320, ... } }
            resolved_source_id = preferred_source_id
            res_map = raw_tp

        if not res_map:
            return None

        # Prefer the widest available trickplay resolution
        best_width = -1
        best_info: dict[str, Any] | None = None
        for width_key, info in res_map.items():
            if not isinstance(info, dict):
                continue
            try:
                w_key = int(width_key)
            except (TypeError, ValueError):
                w_key = int(info.get("Width") or 0)
            if w_key <= 0:
                continue
            thumb_count = int(info.get("ThumbnailCount") or 0)
            if thumb_count <= 0:
                continue
            if w_key > best_width:
                best_width = w_key
                best_info = info

        if best_info is None or best_width <= 0:
            return None

        width_val = int(best_info.get("Width") or best_width)
        height_val = int(best_info.get("Height") or 0)
        tile_w = max(1, int(best_info.get("TileWidth") or 10))
        tile_h = max(1, int(best_info.get("TileHeight") or 10))
        thumb_count = max(1, int(best_info.get("ThumbnailCount") or 0))
        interval_ms = max(100, int(best_info.get("Interval") or 10000))
        tile_count = (thumb_count + (tile_w * tile_h) - 1) // (tile_w * tile_h)

        return {
            "source": "jellyfin",
            "media_source_id": resolved_source_id,
            "width": width_val,
            "height": height_val,
            "tile_width": tile_w,
            "tile_height": tile_h,
            "tile_count": tile_count,
            "thumbnail_count": thumb_count,
            "interval_ms": interval_ms,
            "tile_base_url": f"/api/library/server/trickplay/{item_id}/{best_width}",
            "tile_query": f"?media_source_id={resolved_source_id}" if resolved_source_id else "",
        }

    def _normalize_item(self, item: dict[str, Any]) -> dict[str, Any]:
        item_id = str(item.get("Id", ""))
        remote_path = item.get("Path") or ""
        local_file = map_remote_path_to_local(remote_path, self.settings)

        # Extract primary video stream info
        streams = item.get("MediaStreams") or []
        if not streams and item.get("MediaSources"):
            streams = item["MediaSources"][0].get("MediaStreams") or []
        vid_stream = next((s for s in streams if s.get("Type") == "Video"), {})

        width = int(vid_stream.get("Width") or item.get("Width") or 0)
        height = int(vid_stream.get("Height") or item.get("Height") or 0)
        codec = str(vid_stream.get("Codec") or "").lower()
        video_3d = str(item.get("Video3DFormat") or "")
        runtime_ticks = int(item.get("RunTimeTicks") or 0)
        duration_sec = round(runtime_ticks / 10_000_000.0, 2) if runtime_ticks else 0.0

        user_data = item.get("UserData") or {}
        resume_ticks = int(user_data.get("PlaybackPositionTicks") or 0)
        resume_seconds = round(resume_ticks / 10_000_000.0, 2) if resume_ticks else 0.0

        # Chapters from server API (with chapter screencap URL)
        chapters: list[dict[str, Any]] = []
        for idx, ch in enumerate(item.get("Chapters") or []):
            start_ticks = int(ch.get("StartPositionTicks") or 0)
            chapters.append(
                {
                    "index": idx,
                    "title": ch.get("Name") or f"Chapter {idx + 1}",
                    "start_seconds": round(start_ticks / 10_000_000.0, 2),
                    "image_url": f"/api/library/server/chapter-image/{item_id}/{idx}?maxWidth=320",
                }
            )

        # Enrich from local .nfo (and .bif for Emby only) if mapped on /media
        local_rel_token: str | None = None
        local_bif_path: Path | None = None
        local_artwork: Path | None = None
        nfo_data: dict[str, Any] = {}
        if local_file is not None:
            rel_path = str(local_file.relative_to(self.settings.media_path.resolve()))
            local_rel_token = encode_local_path(rel_path)
            if self.server_type != "jellyfin":
                local_bif_path = find_bif_for_video(local_file)
            local_artwork = find_artwork_for_video(local_file)
            nfo_path = find_nfo_for_video(local_file)
            if nfo_path:
                nfo_data = parse_nfo(nfo_path)
                if not chapters and nfo_data.get("chapters"):
                    chapters = nfo_data["chapters"]
                if not width and nfo_data.get("video_stream", {}).get("width"):
                    width = nfo_data["video_stream"]["width"]
                    height = nfo_data["video_stream"]["height"]
                if not codec and nfo_data.get("video_stream", {}).get("codec"):
                    codec = nfo_data["video_stream"]["codec"]
                if not video_3d and nfo_data.get("video_stream", {}).get("stereo_mode"):
                    video_3d = nfo_data["video_stream"]["stereo_mode"]

        filename = Path(remote_path).name if remote_path else item.get("Name", "")
        projection = detect_vr_projection(filename, stereo_mode=video_3d, width=width, height=height)

        media_sources = item.get("MediaSources") or []
        source_id = str(media_sources[0].get("Id")) if media_sources and media_sources[0].get("Id") else item_id

        image_tags = item.get("ImageTags") or {}
        has_primary_image = bool(image_tags.get("Primary"))
        if local_artwork is not None and not has_primary_image:
            poster_url = f"/api/library/local/poster/{local_rel_token}"
        elif has_primary_image:
            poster_url = f"/api/library/server/image/{item_id}?maxWidth=480"
        elif local_bif_path is not None and local_rel_token:
            poster_url = f"/api/library/local/bif/{local_rel_token}/poster"
        else:
            poster_url = ""

        # Logo URL: item Logo first, then Parent/Collection Logo fallback
        logo_url = ""
        if image_tags.get("Logo"):
            logo_url = f"/api/library/server/image/{item_id}?imageType=Logo&maxWidth=320"
        elif item.get("ParentLogoItemId") and item.get("ParentLogoImageTag"):
            logo_url = f"/api/library/server/image/{item['ParentLogoItemId']}?imageType=Logo&maxWidth=320"
        elif item.get("SeriesId"):
            logo_url = f"/api/library/server/image/{item['SeriesId']}?imageType=Logo&maxWidth=320"
        elif item.get("ParentId"):
            logo_url = f"/api/library/server/image/{item['ParentId']}?imageType=Logo&maxWidth=320"

        # Stream URL prefers zero-proxy local mount when mapped
        trickplay: dict[str, Any] | None = None
        if self.server_type == "jellyfin":
            # Jellyfin uses native Trickplay only (no .bif fallback when Jellyfin is the main server)
            trickplay = self._extract_jellyfin_trickplay(item, item_id, source_id)
            if trickplay is None and local_file is not None and local_rel_token:
                local_tp = find_trickplay_for_video(
                    local_file,
                    duration_seconds=duration_sec,
                    video_width=width,
                    video_height=height,
                )
                if local_tp is not None:
                    trickplay = local_tp.metadata(tile_base_url=f"/api/library/local/trickplay/{local_rel_token}/tile")
            bif_meta_url = None
            bif_frame_base = None
            if local_rel_token:
                stream_url = f"/api/library/local/stream/{local_rel_token}"
                playback_source = "local_mount"
            else:
                stream_url = f"/api/library/server/stream/{item_id}"
                playback_source = f"{self.server_type}_api"
        elif local_rel_token:
            stream_url = f"/api/library/local/stream/{local_rel_token}"
            playback_source = "local_mount"
            bif_meta_url = f"/api/library/local/bif/{local_rel_token}/meta" if local_bif_path else None
            bif_frame_base = f"/api/library/local/bif/{local_rel_token}/frame" if local_bif_path else None
        else:
            stream_url = f"/api/library/server/stream/{item_id}"
            playback_source = f"{self.server_type}_api"
            # Remote BIF supported by Emby (/Videos/{Id}/index.bif)
            bif_meta_url = f"/api/library/server/bif/{item_id}/meta" if self.server_type == "emby" else None
            bif_frame_base = f"/api/library/server/bif/{item_id}/frame" if self.server_type == "emby" else None

        actors = [p.get("Name") for p in (item.get("People") or []) if p.get("Name")]
        if not actors and nfo_data.get("actors"):
            actors = [a["name"] for a in nfo_data["actors"]]

        studios = [s.get("Name") for s in (item.get("Studios") or []) if s.get("Name")]
        if not studios and nfo_data.get("studios"):
            studios = nfo_data["studios"]

        tags = item.get("Tags") or nfo_data.get("tags") or []
        genres = item.get("Genres") or nfo_data.get("genres") or []

        # Subtitles (local sidecars first, then Emby/Jellyfin MediaStreams)
        subtitles: list[dict[str, str]] = []
        if local_file is not None:
            media_root = self.settings.media_path.resolve()
            for sub in find_subtitles_for_video(local_file):
                try:
                    sub_rel = str(sub["path"].resolve().relative_to(media_root))
                    sub_tok = encode_local_path(sub_rel)
                    subtitles.append(
                        {
                            "label": sub["label"],
                            "lang": sub["lang"],
                            "url": f"/api/library/local/subtitle/{sub_tok}",
                        }
                    )
                except ValueError:
                    pass

        for st in streams:
            if st.get("Type") != "Subtitle":
                continue
            idx = st.get("Index")
            if idx is None:
                continue
            lang = str(st.get("Language") or "und")
            label = str(st.get("DisplayTitle") or st.get("Title") or lang.upper())
            subtitles.append(
                {
                    "label": label,
                    "lang": lang,
                    "url": f"/api/library/server/subtitle/{item_id}/{source_id}/{idx}",
                }
            )

        return {
            "id": item_id,
            "source": self.server_type,
            "playback_source": playback_source,
            "title": item.get("Name") or nfo_data.get("title") or filename,
            "filename": filename,
            "overview": item.get("Overview") or nfo_data.get("overview") or "",
            "year": item.get("ProductionYear") or nfo_data.get("year"),
            "studio": studios[0] if studios else "",
            "actors": actors[:12],
            "tags": tags[:15],
            "genres": genres[:10],
            "width": width,
            "height": height,
            "resolution": resolution_label(width, height),
            "codec": codec,
            "duration_seconds": duration_sec,
            "resume_seconds": resume_seconds,
            "played": bool(user_data.get("Played", False)),
            "projection": projection,
            "chapters": chapters,
            "subtitles": subtitles,
            "poster_url": poster_url,
            "logo_url": logo_url,
            "stream_url": stream_url,
            "has_bif": bool(self.server_type == "emby" and (local_bif_path is not None or not local_rel_token)),
            "bif_meta_url": bif_meta_url,
            "bif_frame_base": bif_frame_base,
            "has_trickplay": trickplay is not None,
            "trickplay": trickplay,
            "local_token": local_rel_token,
            "has_nfo": bool(nfo_data),
        }

    def build_direct_stream_url(self, item_id: str) -> str:
        """Direct static byte-range stream URL (no transcoding)."""
        return self._url(f"/Videos/{item_id}/stream?static=true")

    async def fetch_image(
        self,
        item_id: str,
        max_width: int = 480,
        image_type: str = "Primary",
    ) -> tuple[bytes, str]:
        safe_type = image_type if image_type in {"Primary", "Logo", "Thumb", "Backdrop"} else "Primary"
        url = self._url(f"/Items/{item_id}/Images/{safe_type}")
        async with create_backend_client(self.settings, timeout=15.0) as client:
            resp = await client.get(url, headers=self._headers(), params={"maxWidth": max_width, "quality": 85})
            resp.raise_for_status()
            return resp.content, resp.headers.get("content-type", "image/jpeg")

    async def fetch_chapter_image(self, item_id: str, chapter_index: int, max_width: int = 320) -> tuple[bytes, str]:
        url = self._url(f"/Items/{item_id}/Images/Chapter/{chapter_index}")
        async with create_backend_client(self.settings, timeout=15.0) as client:
            resp = await client.get(url, headers=self._headers(), params={"maxWidth": max_width, "quality": 85})
            resp.raise_for_status()
            return resp.content, resp.headers.get("content-type", "image/jpeg")

    async def fetch_trickplay_tile(
        self,
        item_id: str,
        width: int,
        tile_index: int,
        media_source_id: str = "",
    ) -> tuple[bytes, str]:
        """Fetch a Jellyfin Trickplay sprite-sheet JPEG tile (/Videos/{itemId}/Trickplay/{width}/{index}.jpg)."""
        url = self._url(f"/Videos/{item_id}/Trickplay/{width}/{tile_index}.jpg")
        params: dict[str, Any] = {}
        if media_source_id:
            params["mediaSourceId"] = media_source_id
        async with create_backend_client(self.settings, timeout=20.0) as client:
            resp = await client.get(url, headers=self._headers(), params=params)
            resp.raise_for_status()
            return resp.content, resp.headers.get("content-type", "image/jpeg")

    async def fetch_remote_bif(self, item_id: str, width: int = 320) -> BifIndex | None:
        """Fetch and cache Emby's remote index.bif when file isn't mounted locally."""
        if item_id in self._remote_bif_cache:
            return self._remote_bif_cache[item_id]
        if self.server_type != "emby":
            return None
        url = self._url(f"/Videos/{item_id}/index.bif")
        try:
            async with create_backend_client(self.settings, timeout=20.0) as client:
                resp = await client.get(url, headers=self._headers(), params={"width": width})
                if resp.status_code != 200 or not resp.content.startswith(b"\x89BIF"):
                    return None
                parsed = BifIndex.from_bytes(resp.content)
                if len(self._remote_bif_cache) > 16:
                    self._remote_bif_cache.pop(next(iter(self._remote_bif_cache)))
                self._remote_bif_cache[item_id] = parsed
                return parsed
        except Exception:
            return None

    async def report_playback(
        self,
        *,
        event: str,
        item_id: str,
        position_seconds: float,
        is_paused: bool = False,
    ) -> dict[str, Any]:
        """Report playback start/progress/stop to Emby or Jellyfin (skipped in Incognito mode)."""
        if not self.is_configured:
            return {"ok": False, "skipped": True}

        ticks = max(0, int(position_seconds * 10_000_000))
        endpoint_map = {
            "start": "/Sessions/Playing",
            "progress": "/Sessions/Playing/Progress",
            "stop": "/Sessions/Playing/Stopped",
        }
        endpoint = endpoint_map.get(event)
        if not endpoint:
            return {"ok": False, "error": "Invalid playback event"}

        payload = {
            "ItemId": item_id,
            "PositionTicks": ticks,
            "IsPaused": is_paused,
            "PlayMethod": "DirectPlay",
            "CanSeek": True,
        }
        try:
            async with create_backend_client(self.settings, timeout=8.0) as client:
                resp = await client.post(self._url(endpoint), headers=self._headers(), json=payload)
                return {"ok": resp.status_code < 400, "status": resp.status_code}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
