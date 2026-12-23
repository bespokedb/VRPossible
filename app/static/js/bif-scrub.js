/**
 * BIF & Jellyfin Trickplay Timeline Hover Scrubbing & Chapter Marker Controller for Video.js.
 *
 * Supports:
 * 1. Binary .bif single-frame JPEG scrubbing (Emby & /media BIF priority)
 * 2. Jellyfin Trickplay tiled sprite-sheet scrubbing (Jellyfin main server & /media .trickplay fallback)
 * Both modes render single-eye cropped thumbnails + chapter titles while hovering the seek bar.
 */

const _trickplayTileCache = new Map();
const _MAX_TILE_CACHE = 48;

export function loadTrickplayTile(url) {
  if (_trickplayTileCache.has(url)) {
    const existing = _trickplayTileCache.get(url);
    _trickplayTileCache.delete(url);
    _trickplayTileCache.set(url, existing);
    return existing;
  }
  const promise = new Promise((resolve) => {
    const img = new Image();
    img.decoding = "async";
    img.onload = () => resolve(img);
    img.onerror = () => resolve(null);
    img.src = url;
  });
  _trickplayTileCache.set(url, promise);
  while (_trickplayTileCache.size > _MAX_TILE_CACHE) {
    const oldest = _trickplayTileCache.keys().next().value;
    _trickplayTileCache.delete(oldest);
  }
  return promise;
}

export function trickplayTileUrl(trickplay, frameIndex) {
  const cols = Math.max(1, trickplay.tile_width || 10);
  const rows = Math.max(1, trickplay.tile_height || 10);
  const tileIdx = Math.floor(frameIndex / (cols * rows));
  const query = trickplay.tile_query || "";
  return `${trickplay.tile_base_url}/${tileIdx}${query}`;
}

export function drawTrickplayFrame(canvas, tileImg, trickplay, frameIndex, projection = "180_SBS") {
  if (!canvas || !tileImg || !trickplay || !tileImg.naturalWidth || !tileImg.naturalHeight) {
    return false;
  }
  const cols = Math.max(1, trickplay.tile_width || 10);
  const rows = Math.max(1, trickplay.tile_height || 10);
  const perTile = cols * rows;
  const localIdx = frameIndex % perTile;
  const col = localIdx % cols;
  const row = Math.floor(localIdx / cols);

  const cellW = trickplay.width > 0 ? trickplay.width : tileImg.naturalWidth / cols;
  const cellH = trickplay.height > 0 ? trickplay.height : tileImg.naturalHeight / rows;

  const sx = col * cellW;
  const sy = row * cellH;
  let sw = cellW;
  let sh = cellH;

  if (sx + sw > tileImg.naturalWidth + 1 || sy + sh > tileImg.naturalHeight + 1) {
    return false;
  }

  const proj = projection || "180_SBS";
  if (proj.endsWith("_SBS") || proj === "FLAT_CROP") {
    sw = cellW / 2;
  } else if (proj.endsWith("_TB")) {
    sh = cellH / 2;
  }

  const cw = canvas.width;
  const ch = canvas.height;
  const ctx = canvas.getContext("2d");
  if (!ctx) return false;

  const srcRatio = sw / sh;
  const dstRatio = cw / ch;
  let drawSx = sx;
  let drawSy = sy;
  let drawSw = sw;
  let drawSh = sh;
  if (srcRatio > dstRatio) {
    drawSw = sh * dstRatio;
    drawSx = sx + (sw - drawSw) / 2;
  } else if (srcRatio < dstRatio) {
    drawSh = sw / dstRatio;
    drawSy = sy + (sh - drawSh) / 2;
  }

  ctx.clearRect(0, 0, cw, ch);
  ctx.drawImage(tileImg, drawSx, drawSy, drawSw, drawSh, 0, 0, cw, ch);
  return true;
}

export function formatTime(seconds) {
  if (!Number.isFinite(seconds) || seconds < 0) return "0:00";
  const total = Math.floor(seconds);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) {
    return `${h}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }
  return `${m}:${String(s).padStart(2, "0")}`;
}

export class BifScrubController {
  constructor(player) {
    this.player = player;
    this.playerEl = player.el();

    this.bifMeta = null;
    this.bifFrameBase = null;
    this.trickplay = null;
    this.chapters = [];
    this.projection = "180_SBS";
    this.lastFrameIdx = -1;
    this._tpRenderSeq = 0;

    this._buildPreviewTooltip();
    this._bindProgressHover();

    this.player.on("loadedmetadata", () => this.renderChapterTicks());
    this.player.on("durationchange", () => this.renderChapterTicks());
  }

  _buildPreviewTooltip() {
    this.tooltip = document.createElement("div");
    this.tooltip.className = "vr-scrub-preview";
    this.frameBox = document.createElement("div");
    this.frameBox.className = "vr-scrub-frame-box";
    this.frameBox.id = "vrScrubBox";
    this.imgEl = document.createElement("img");
    this.imgEl.id = "vrScrubImg";
    this.imgEl.alt = "";
    this.canvasEl = document.createElement("canvas");
    this.canvasEl.id = "vrScrubCanvas";
    this.canvasEl.width = 210;
    this.canvasEl.height = 118;
    this.canvasEl.className = "hidden";
    this.frameBox.append(this.imgEl, this.canvasEl);
    this.metaEl = document.createElement("div");
    this.metaEl.className = "vr-scrub-meta";
    this.metaEl.id = "vrScrubMeta";
    this.metaEl.textContent = "0:00";
    this.tooltip.append(this.frameBox, this.metaEl);
    this.playerEl.appendChild(this.tooltip);
  }

  setProjection(projection) {
    this.projection = projection || "180_SBS";
    this.frameBox.classList.remove("crop-sbs", "crop-tb");
    if (this.projection.endsWith("_SBS") || this.projection === "FLAT_CROP") {
      this.frameBox.classList.add("crop-sbs");
    } else if (this.projection.endsWith("_TB")) {
      this.frameBox.classList.add("crop-tb");
    }
    this.lastFrameIdx = -1;
  }

  async loadForItem(item) {
    this.bifMeta = null;
    this.bifFrameBase = null;
    this.trickplay = null;
    this.lastFrameIdx = -1;
    this._tpRenderSeq += 1;
    this.chapters = Array.isArray(item?.chapters) ? item.chapters : [];
    this.setProjection(item?.projection || "180_SBS");
    this.renderChapterTicks();

    // BIF takes precedence when present on the item; otherwise use Jellyfin/local Trickplay
    if (item?.bif_meta_url && item?.bif_frame_base) {
      try {
        const resp = await fetch(item.bif_meta_url);
        if (resp.ok) {
          const meta = await resp.json();
          if (meta && meta.image_count > 0) {
            this.bifMeta = meta;
            this.bifFrameBase = item.bif_frame_base;
            return;
          }
        }
      } catch (_) {
        // BIF sidecars are optional
      }
    }

    if (item?.trickplay && item.trickplay.tile_base_url && item.trickplay.thumbnail_count > 0) {
      this.trickplay = item.trickplay;
    }
  }

  clear() {
    this.bifMeta = null;
    this.bifFrameBase = null;
    this.trickplay = null;
    this.chapters = [];
    this.lastFrameIdx = -1;
    this._tpRenderSeq += 1;
    this.tooltip.classList.remove("visible");
    this.renderChapterTicks();
  }

  renderChapterTicks() {
    const holder = this.playerEl.querySelector(".vjs-progress-holder");
    if (!holder) return;
    holder.querySelectorAll(".vr-chapter-tick").forEach((el) => el.remove());

    const duration = this.player.duration();
    if (!duration || !Number.isFinite(duration) || !this.chapters.length) return;

    for (const ch of this.chapters) {
      const pct = (ch.start_seconds / duration) * 100;
      if (pct <= 0 || pct >= 100) continue;
      const tick = document.createElement("div");
      tick.className = "vr-chapter-tick";
      tick.style.left = `${pct}%`;
      tick.title = `${ch.title} (${formatTime(ch.start_seconds)})`;
      holder.appendChild(tick);
    }
  }

  _chapterAt(seconds) {
    if (!this.chapters.length) return "";
    let active = "";
    for (const ch of this.chapters) {
      if (ch.start_seconds <= seconds + 0.5) {
        active = ch.title;
      } else {
        break;
      }
    }
    return active;
  }

  getBifFrameUrl(seconds) {
    if (!this.bifMeta || !this.bifFrameBase) return null;
    const idx = this._frameIndexForTime(seconds);
    return idx >= 0 ? `${this.bifFrameBase}/${idx}` : null;
  }

  _frameIndexForTime(seconds) {
    if (!this.bifMeta || !this.bifMeta.timestamps_sec?.length) return -1;
    const arr = this.bifMeta.timestamps_sec;
    let lo = 0;
    let hi = arr.length - 1;
    let best = 0;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      if (arr[mid] <= seconds) {
        best = mid;
        lo = mid + 1;
      } else {
        hi = mid - 1;
      }
    }
    return best;
  }

  _bindProgressHover() {
    const progressControl = this.playerEl.querySelector(".vjs-progress-control");
    if (!progressControl) return;

    progressControl.addEventListener("pointermove", (e) => {
      const duration = this.player.duration();
      if (!duration || !Number.isFinite(duration)) return;
      if (!this.bifMeta && !this.trickplay && !this.chapters.length) return;

      const holder = this.playerEl.querySelector(".vjs-progress-holder") || progressControl;
      const rect = holder.getBoundingClientRect();
      if (rect.width <= 0) return;

      const ratio = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width));
      const hoverSec = ratio * duration;

      const playerRect = this.playerEl.getBoundingClientRect();
      const clampedX = Math.max(
        118,
        Math.min(playerRect.width - 118, e.clientX - playerRect.left)
      );
      this.tooltip.style.left = `${clampedX}px`;

      const chTitle = this._chapterAt(hoverSec);
      this.metaEl.textContent = chTitle ? `${formatTime(hoverSec)} • ${chTitle}` : formatTime(hoverSec);

      if (this.bifMeta && this.bifFrameBase) {
        this.frameBox.classList.remove("hidden");
        this.imgEl.classList.remove("hidden");
        this.canvasEl.classList.add("hidden");
        const idx = this._frameIndexForTime(hoverSec);
        if (idx >= 0 && idx !== this.lastFrameIdx) {
          this.lastFrameIdx = idx;
          this.imgEl.src = `${this.bifFrameBase}/${idx}`;
        }
      } else if (this.trickplay) {
        this.frameBox.classList.remove("hidden");
        this.imgEl.classList.add("hidden");
        this.canvasEl.classList.remove("hidden");
        const intervalMs = Math.max(100, this.trickplay.interval_ms || 10000);
        const maxCount = Math.max(1, this.trickplay.thumbnail_count || 1);
        const idx = Math.max(0, Math.min(maxCount - 1, Math.floor((hoverSec * 1000) / intervalMs)));
        if (idx !== this.lastFrameIdx) {
          this.lastFrameIdx = idx;
          const seq = ++this._tpRenderSeq;
          const tp = this.trickplay;
          const url = trickplayTileUrl(tp, idx);
          loadTrickplayTile(url).then((tileImg) => {
            if (seq !== this._tpRenderSeq || !tileImg || !this.trickplay) return;
            drawTrickplayFrame(this.canvasEl, tileImg, tp, idx, this.projection);
          });
        }
      } else {
        this.frameBox.classList.add("hidden");
      }

      this.tooltip.classList.add("visible");
    });

    progressControl.addEventListener("pointerleave", () => {
      this.tooltip.classList.remove("visible");
    });
  }
}
