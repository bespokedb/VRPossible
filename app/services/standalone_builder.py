"""Builds a single-file, strictly file://-native VRPossible-Standalone.html package.

Inlines vendored CSS, JS, logo, hardware profiles, Three.js VR renderer (equirectangular
and equidistant fisheye), mobile 9:16 + touch controls, sticky Auto-Play, and HEVC
pre-flight warnings so users can double-click one HTML file offline with no server.
"""

from __future__ import annotations

import base64
import json
import re
from pathlib import Path

from app.services.legal_content import EFFECTIVE_DATE, LEGAL_PAGES

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"

CDN_FALLBACKS = {
    "three.min.js": "https://cdnjs.cloudflare.com/ajax/libs/three.js/r128/three.min.js",
    "video.min.js": "https://vjs.zencdn.net/7.21.1/video.min.js",
    "video-js.min.css": "https://vjs.zencdn.net/7.21.1/video-js.css",
    "videojs-fantasy.css": "https://unpkg.com/@videojs/themes@1.0.1/dist/fantasy/index.css",
}


def _safe_inline_script(js: str) -> str:
    return js.replace("</script>", "<\\/script>")


def _strip_es_module_syntax(js: str) -> str:
    """Convert ES module export/import declarations to classic script declarations for file://."""
    out = re.sub(r"^\s*import\s+[\s\S]*?from\s+['\"][^'\"]+['\"];?\s*$", "", js, flags=re.MULTILINE)
    out = re.sub(r"^\s*export\s+(?=(?:const|let|var|function|async\s+function|class)\b)", "", out, flags=re.MULTILINE)
    return out


def _inline_css_asset(filename: str) -> str:
    path = STATIC_DIR / "vendor" / filename
    if path.is_file():
        return f"<style>\n{path.read_text(encoding='utf-8')}\n</style>"
    return f'<link href="{CDN_FALLBACKS[filename]}" rel="stylesheet" />'


def _inline_js_asset(filename: str) -> str:
    path = STATIC_DIR / "vendor" / filename
    if path.is_file():
        return f"<script>\n{_safe_inline_script(path.read_text(encoding='utf-8'))}\n</script>"
    return f'<script src="{CDN_FALLBACKS[filename]}"></script>'


def _logo_data_uri() -> str:
    icon_path = STATIC_DIR / "icon.png"
    if not icon_path.is_file():
        return ""
    encoded = base64.b64encode(icon_path.read_bytes()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


STANDALONE_BOOT_JS = r"""
(() => {
  const HEVC_SUPPRESS_KEY = "vrpossible_standalone_suppress_hevc";
  const AUTOPLAY_KEY = "vrpossible_standalone_autoplay";

  const fileInput = document.getElementById("fileInput");
  const mobileMenuBtn = document.getElementById("mobileMenuBtn");
  const closeMobileMenuBtn = document.getElementById("closeMobileMenuBtn");
  const toolbarControls = document.getElementById("toolbarControls");
  const openFeaturesBtn = document.getElementById("openFeaturesBtn");
  const featuresDialog = document.getElementById("featuresDialog");
  const mediaTitleBar = document.getElementById("mediaTitleBar");
  const mediaTitleText = document.getElementById("mediaTitleText");
  const profileSelect = document.getElementById("profileSelect");
  const customProfileBtn = document.getElementById("customProfileBtn");
  const sizeSelect = document.getElementById("sizeSelect");
  const projectionSelect = document.getElementById("projectionSelect");
  const eyeToggleBtn = document.getElementById("eyeToggleBtn");
  const speedSelect = document.getElementById("speedSelect");
  const recenterBtn = document.getElementById("recenterBtn");
  const unloadBtn = document.getElementById("unloadBtn");
  const autoplayBtn = document.getElementById("autoplayBtn");
  const statsBadge = document.getElementById("statsBadge");
  const emptyState = document.getElementById("emptyState");
  const playerWrapper = document.getElementById("playerWrapper");
  const customProfileDialog = document.getElementById("customProfileDialog");
  const customProfileForm = document.getElementById("customProfileForm");
  const hevcWarnDialog = document.getElementById("hevcWarnDialog");

  let currentObjectUrl = null;
  let autoPlayMode = localStorage.getItem(AUTOPLAY_KEY) === "true";

  // Dialog helpers
  document.querySelectorAll("[data-close-dialog]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const dlg = document.getElementById(btn.dataset.closeDialog);
      if (dlg && dlg.open) dlg.close();
    });
  });
  document.querySelectorAll("dialog").forEach((dlg) => {
    dlg.addEventListener("close", () => { dlg.returnValue = ""; });
  });
  if (!("closedBy" in HTMLDialogElement.prototype)) {
    const isOutside = (e, d) => {
      const r = d.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    document.querySelectorAll('dialog[closedby="any"]').forEach((d) => {
      let downOut = false;
      d.addEventListener("pointerdown", (e) => { downOut = isOutside(e, d); });
      d.addEventListener("pointerup", (e) => { if (downOut && isOutside(e, d)) d.close(); });
    });
  }

  const player = videojs("vr-video", {
    fluid: false,
    controls: true,
    playbackRates: [0.5, 0.75, 1, 1.25, 1.5, 2],
    userActions: { doubleClick: false },
  });

  const gpuInfo = inspectClientGpu();
  let activeProfile = null;

  const vr = new VRRenderer(player, {
    onStats: (w, h, fps) => {
      statsBadge.textContent = `${w}×${h} • ${fps} fps • ${activeProfile?.id || "auto"}`;
    },
    onProjectionAnnounce: () => {
      const label = projectionSelect.options[projectionSelect.selectedIndex]?.text || projectionSelect.value;
      const eyeLabel = vr.eye === "right" ? "Right" : "Left";
      vr.showToast(`${label} • ${eyeLabel} Eye`);
    },
  });

  function applySelectedProfile(profileId, announce = false) {
    saveProfileId(profileId);
    profileSelect.value = profileId;
    activeProfile = resolveActiveProfile(profileId, gpuInfo);
    vr.applyProfile(activeProfile, announce);
  }

  function populateCustomProfileModal(cfg) {
    document.getElementById("detectedGpuSummary").textContent =
      `Detected GPU: ${gpuInfo.rendererStr} (Max Texture: ${gpuInfo.maxTextureSize}px)`;
    document.getElementById("cfgUploadMode").value = cfg.uploadMode || "blit";
    document.getElementById("cfgMaxEyeRes").value = String(cfg.maxEyeRes ?? 2048);
    document.getElementById("cfgPixelRatio").value = String(cfg.pixelRatio ?? 1.5);
    document.getElementById("cfgDprVal").textContent = `${cfg.pixelRatio ?? 1.5}x`;
    document.getElementById("cfgMeshDetail").value = `${cfg.meshWidth || 64}x${cfg.meshHeight || 48}`;
    document.getElementById("cfgFov").value = String(cfg.fov ?? 75);
    document.getElementById("cfgFovVal").textContent = `${cfg.fov ?? 75}°`;
    document.getElementById("cfgSensitivity").value = String(cfg.dragSensitivity ?? 0.22);
    document.getElementById("cfgSensVal").textContent = String(cfg.dragSensitivity ?? 0.22);
    document.getElementById("cfgAntialias").checked = Boolean(cfg.antialias);
    document.getElementById("cfgMetalWorkaround").checked = Boolean(cfg.metalVideoWorkaround);
    document.getElementById("cfgInvertDrag").checked = Boolean(cfg.invertDrag);
  }

  profileSelect.addEventListener("change", () => {
    const val = profileSelect.value;
    if (val === "custom") {
      populateCustomProfileModal(loadCustomConfig());
      customProfileDialog.showModal();
    }
    applySelectedProfile(val, true);
    profileSelect.blur();
  });

  customProfileBtn.addEventListener("click", () => {
    populateCustomProfileModal(profileSelect.value === "custom" ? loadCustomConfig() : activeProfile);
    customProfileDialog.showModal();
  });

  document.getElementById("cfgPixelRatio").addEventListener("input", (e) => {
    document.getElementById("cfgDprVal").textContent = `${e.target.value}x`;
  });
  document.getElementById("cfgFov").addEventListener("input", (e) => {
    document.getElementById("cfgFovVal").textContent = `${e.target.value}°`;
  });
  document.getElementById("cfgSensitivity").addEventListener("input", (e) => {
    document.getElementById("cfgSensVal").textContent = e.target.value;
  });
  document.getElementById("resetCustomProfileBtn").addEventListener("click", () => {
    populateCustomProfileModal(HARDWARE_PRESETS[gpuInfo.recommendedId] || HARDWARE_PRESETS.apple_m1_m4);
  });

  customProfileForm.addEventListener("submit", (e) => {
    e.preventDefault();
    const [mw, mh] = document.getElementById("cfgMeshDetail").value.split("x").map(Number);
    saveCustomConfig({
      uploadMode: document.getElementById("cfgUploadMode").value,
      maxEyeRes: Number(document.getElementById("cfgMaxEyeRes").value),
      pixelRatio: Number(document.getElementById("cfgPixelRatio").value),
      meshWidth: mw || 64,
      meshHeight: mh || 48,
      fov: Number(document.getElementById("cfgFov").value),
      dragSensitivity: Number(document.getElementById("cfgSensitivity").value),
      antialias: document.getElementById("cfgAntialias").checked,
      metalVideoWorkaround: document.getElementById("cfgMetalWorkaround").checked,
      invertDrag: document.getElementById("cfgInvertDrag").checked,
      enableWebXR: false,
    });
    applySelectedProfile("custom", true);
    customProfileDialog.close();
  });

  function renderAutoPlayButton() {
    autoplayBtn.setAttribute("aria-pressed", String(autoPlayMode));
    autoplayBtn.textContent = autoPlayMode ? "▶️ Auto-Play: On" : "▶️ Auto-Play: Off";
  }
  renderAutoPlayButton();
  autoplayBtn.addEventListener("click", () => {
    autoPlayMode = !autoPlayMode;
    localStorage.setItem(AUTOPLAY_KEY, String(autoPlayMode));
    renderAutoPlayButton();
    vr.showToast(autoPlayMode ? "Auto-Play ON (sticky)" : "Auto-Play OFF");
  });

  async function warnIfHevcUnsupported(filename) {
    if (localStorage.getItem(HEVC_SUPPRESS_KEY) === "true") return;
    if (!/h265|hevc|x265|8k/i.test(filename || "")) return;
    const vid = document.createElement("video");
    const canBasic =
      vid.canPlayType('video/mp4; codecs="hvc1.1.6.L153.B0"') ||
      vid.canPlayType('video/mp4; codecs="hev1.1.6.L153.B0"') ||
      vid.canPlayType('video/mp4; codecs="hvc1.1.6.L93.B0"');
    if (canBasic) return;
    document.getElementById("hevcDontShowAgain").checked = false;
    if (!hevcWarnDialog.open) hevcWarnDialog.showModal();
  }

  document.getElementById("hevcContinueBtn").addEventListener("click", () => {
    if (document.getElementById("hevcDontShowAgain").checked) {
      localStorage.setItem(HEVC_SUPPRESS_KEY, "true");
    }
    hevcWarnDialog.close();
  });

  function guessProjection(name) {
    const lower = name.toLowerCase();
    if (/mkx200|mkx220|rf52|fisheye200|200deg/.test(lower)) return "FISHEYE_200_SBS";
    if (/fisheye190|190deg/.test(lower)) return "FISHEYE_190_SBS";
    if (/fisheye|f180/.test(lower)) return "FISHEYE_180_SBS";
    if (lower.includes("360")) return /tb|ou|topbottom/.test(lower) ? "360_TB" : "360_SBS";
    if (/tb|ou|topbottom/.test(lower)) return "180_TB";
    return "180_SBS";
  }

  const mobileQuery = window.matchMedia("(max-width: 900px)");
  function applyMobileDefaultSize() {
    if (mobileQuery.matches) {
      sizeSelect.value = "size-mobile-9-16";
      playerWrapper.className = "player-wrapper size-mobile-9-16";
      setTimeout(() => vr.resize(), 60);
    }
  }

  async function loadLocalFile(file) {
    if (!file) return;
    if (currentObjectUrl) URL.revokeObjectURL(currentObjectUrl);
    currentObjectUrl = URL.createObjectURL(file);
    unloadBtn.disabled = false;
    mediaTitleText.textContent = file.name;
    mediaTitleBar.classList.remove("hidden");
    emptyState.classList.add("hidden");

    await warnIfHevcUnsupported(file.name);
    const proj = guessProjection(file.name);
    projectionSelect.value = proj;
    vr.setProjection(proj, false);

    player.src({ type: file.type || "video/mp4", src: currentObjectUrl });
    player.ready(() => {
      applyMobileDefaultSize();
      vr.recenter();
      vr.updateGeometry(false);
      vr.resize();
      if (autoPlayMode) player.play().catch(() => {});
    });
  }

  function unloadCurrentVideo() {
    player.pause();
    const vid = vr.getVideoEl();
    if (vid) {
      vid.pause();
      vid.removeAttribute("src");
      vid.load();
    }
    if (currentObjectUrl) {
      URL.revokeObjectURL(currentObjectUrl);
      currentObjectUrl = null;
    }
    fileInput.value = "";
    vr.clear();
    mediaTitleText.textContent = "";
    mediaTitleBar.classList.add("hidden");
    emptyState.classList.remove("hidden");
    statsBadge.textContent = "Standalone";
    unloadBtn.disabled = true;
    vr.showToast("Video Unloaded");
  }

  unloadBtn.addEventListener("click", () => {
    unloadCurrentVideo();
    unloadBtn.blur();
  });

  fileInput.addEventListener("change", (e) => {
    if (e.target.files?.[0]) loadLocalFile(e.target.files[0]);
    fileInput.blur();
  });
  document.getElementById("emptyLocalBtn").addEventListener("click", () => fileInput.click());
  openFeaturesBtn.addEventListener("click", () => { if (!featuresDialog.open) featuresDialog.showModal(); });

  window.addEventListener("dragover", (e) => { e.preventDefault(); emptyState.classList.add("dragover"); });
  window.addEventListener("dragleave", () => emptyState.classList.remove("dragover"));
  window.addEventListener("drop", (e) => {
    e.preventDefault();
    emptyState.classList.remove("dragover");
    if (e.dataTransfer?.files?.[0]) loadLocalFile(e.dataTransfer.files[0]);
  });

  sizeSelect.addEventListener("change", () => {
    playerWrapper.className = "player-wrapper " + sizeSelect.value;
    sizeSelect.blur();
    setTimeout(() => vr.resize(), 60);
    setTimeout(() => vr.resize(), 220);
  });
  projectionSelect.addEventListener("change", () => { vr.setProjection(projectionSelect.value, true); projectionSelect.blur(); });
  function toggleEye() {
    const nextEye = vr.eye === "right" ? "left" : "right";
    vr.setEye(nextEye, true);
    eyeToggleBtn.textContent = nextEye === "right" ? "👁️ Eye: Right" : "👁️ Eye: Left";
    eyeToggleBtn.setAttribute("aria-pressed", String(nextEye === "right"));
  }
  eyeToggleBtn.addEventListener("click", () => { toggleEye(); eyeToggleBtn.blur(); });
  speedSelect.addEventListener("change", (e) => { player.playbackRate(parseFloat(e.target.value)); speedSelect.blur(); });
  recenterBtn.addEventListener("click", () => { vr.recenter(); vr.showToast("Camera Recentered"); });

  // Mobile hamburger menu
  function setMobileMenuOpen(isOpen) {
    toolbarControls.classList.toggle("open", isOpen);
    mobileMenuBtn.setAttribute("aria-expanded", String(isOpen));
  }
  mobileMenuBtn.addEventListener("click", (e) => { e.stopPropagation(); setMobileMenuOpen(!toolbarControls.classList.contains("open")); });
  closeMobileMenuBtn.addEventListener("click", () => setMobileMenuOpen(false));
  document.addEventListener("click", (e) => {
    if (toolbarControls.classList.contains("open") && !toolbarControls.contains(e.target) && !mobileMenuBtn.contains(e.target)) {
      setMobileMenuOpen(false);
    }
  });
  toolbarControls.querySelectorAll("button.action-btn, label.action-btn").forEach((el) => {
    el.addEventListener("click", () => { if (mobileQuery.matches) setMobileMenuOpen(false); });
  });

  // Keyboard shortcuts
  window.addEventListener("keydown", (e) => {
    if (document.querySelector("dialog[open]")) return;
    if (["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement?.tagName)) return;
    switch (e.key) {
      case " ": e.preventDefault(); player.paused() ? player.play() : player.pause(); break;
      case "ArrowLeft": e.preventDefault(); player.currentTime(Math.max(0, player.currentTime() - (e.ctrlKey || e.metaKey ? 30 : 10))); break;
      case "ArrowRight": e.preventDefault(); player.currentTime(Math.min(player.duration() || Infinity, player.currentTime() + (e.ctrlKey || e.metaKey ? 30 : 10))); break;
      case "ArrowUp": e.preventDefault(); player.volume(Math.min(1, player.volume() + 0.05)); break;
      case "ArrowDown": e.preventDefault(); player.volume(Math.max(0, player.volume() - 0.05)); break;
      case "w": case "W": vr.keysPressed.w = true; break;
      case "a": case "A": vr.keysPressed.a = true; break;
      case "s": case "S": vr.keysPressed.s = true; break;
      case "d": case "D": vr.keysPressed.d = true; break;
      case "m": case "M": player.muted(!player.muted()); break;
      case "f": case "F": player.isFullscreen() ? player.exitFullscreen() : player.requestFullscreen(); break;
      case "r": case "R": vr.recenter(); vr.showToast("Camera Recentered"); break;
      case "u": case "U": if (!unloadBtn.disabled) unloadCurrentVideo(); break;
      case "x": case "X": toggleEye(); break;
      case "o": case "O": fileInput.click(); break;
    }
  });
  window.addEventListener("keyup", (e) => {
    const k = (e.key || "").toLowerCase();
    if (k in vr.keysPressed) vr.keysPressed[k] = false;
  });

  const legalDialog = document.getElementById("legalDialog");
  const legalDialogTitle = document.getElementById("legalDialogTitle");
  const legalDialogDate = document.getElementById("legalDialogDate");
  const legalDialogBody = document.getElementById("legalDialogBody");

  document.querySelectorAll("[data-legal-page]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const key = btn.dataset.legalPage;
      const doc = window.__VRPOSSIBLE_LEGAL__ && window.__VRPOSSIBLE_LEGAL__[key];
      if (!doc) return;
      legalDialogTitle.textContent = doc.heading || doc.title;
      legalDialogDate.textContent = `Effective Date: ${window.__VRPOSSIBLE_LEGAL_DATE__ || ""}`;
      legalDialogBody.innerHTML = doc.body_html || "";
      if (!legalDialog.open) legalDialog.showModal();
    });
  });

  applySelectedProfile(loadSavedProfileId(), false);
  applyMobileDefaultSize();
})();
"""


def build_standalone_html() -> str:
    """Assemble a self-contained HTML file that runs directly over file:// with zero server."""
    app_css = (STATIC_DIR / "css" / "app.css").read_text(encoding="utf-8")
    profiles_js = _strip_es_module_syntax((STATIC_DIR / "js" / "profiles.js").read_text(encoding="utf-8"))
    renderer_js = _strip_es_module_syntax((STATIC_DIR / "js" / "vr-renderer.js").read_text(encoding="utf-8"))
    logo_uri = _logo_data_uri()
    logo_img = f'<img src="{logo_uri}" alt="VRPossible" class="toolbar-logo" />' if logo_uri else ""
    drop_logo = f'<img src="{logo_uri}" alt="VRPossible" class="drop-logo" />' if logo_uri else ""
    favicon_tag = f'<link rel="icon" type="image/png" href="{logo_uri}" />' if logo_uri else ""
    legal_json = _safe_inline_script(json.dumps(LEGAL_PAGES))
    legal_date_json = _safe_inline_script(json.dumps(EFFECTIVE_DATE))

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>VRPossible Standalone (Offline Local Player)</title>
  {favicon_tag}
  {_inline_css_asset("video-js.min.css")}
  {_inline_css_asset("videojs-fantasy.css")}
  <style>
{app_css}
  </style>
</head>
<body>
  <a href="#mainStage" class="skip-link">Skip to player</a>
  <header class="toolbar">
    <div class="brand-mark">
      {logo_img}
      <span class="mobile-brand">VRPossible</span>
    </div>

    <label for="fileInput" class="browse-btn" title="Open a local VR video file (O)">
      📂 Open File
    </label>
    <input type="file" id="fileInput" accept="video/*,.mp4,.mkv,.webm,.mov,.m4v" />

    <button type="button" class="action-btn mobile-menu-btn" id="mobileMenuBtn" aria-controls="toolbarControls" aria-expanded="false" aria-label="Toggle Controls Menu">
      ☰ Menu
    </button>

    <div class="toolbar-controls" id="toolbarControls">
      <div class="mobile-menu-header">
        <strong>Controls</strong>
        <button type="button" class="icon-btn" id="closeMobileMenuBtn" aria-label="Close Menu">✕</button>
      </div>

      <button type="button" class="action-btn" id="openFeaturesBtn" title="Features and Keyboard Shortcuts">
        ✨ Features
      </button>

      <div class="toolbar-spacer"></div>

      <div class="toolbar-group">
        <label for="profileSelect">Hardware:</label>
        <select id="profileSelect" title="Select Client Hardware Profile">
          <option value="auto" selected>Auto-Detect</option>
          <option value="apple_m5_m6">Apple Silicon (M5 / M6)</option>
          <option value="apple_m1_m4">Apple Silicon (M1 - M4)</option>
          <option value="dgpu">Dedicated GPU (RTX / Radeon / Arc A·B·C)</option>
          <option value="igpu_post_arc">Post-Arc On-Die iGPU (Intel 12th+ / RDNA)</option>
          <option value="igpu_pre_arc">Pre-Arc On-Die iGPU (Intel ≤11th / Vega)</option>
          <option value="vr_headset">VR Headset Browser (Quest 3 / Vision)</option>
          <option value="mobile">Mobile / Tablet</option>
          <option value="maxed_out">🔥 Maxed Out (Unthrottled / Raw)</option>
          <option value="custom">Custom...</option>
        </select>
        <button type="button" class="icon-btn" id="customProfileBtn" title="Customize Hardware Settings" aria-label="Customize Hardware Settings">⚙️</button>
      </div>

      <div class="toolbar-group">
        <label for="sizeSelect">Window:</label>
        <select id="sizeSelect" title="Player Window Size">
          <option value="size-full">Fill Screen (Auto)</option>
          <option value="size-mobile-9-16">Mobile Portrait (9:16)</option>
          <option value="size-8k">XL - 8K (7680×4320)</option>
          <option value="size-6k">6K (6144×3456)</option>
          <option value="size-4k">4K UHD (3840×2160)</option>
          <option value="size-1440">QHD (2560×1440)</option>
          <option value="size-1080">Full HD (1920×1080)</option>
          <option value="size-1600">HD+ (1600×900)</option>
          <option value="size-1280" selected>HD (1280×720)</option>
          <option value="size-960">Medium (960×540)</option>
          <option value="size-710">Compact (710×355)</option>
        </select>
      </div>

      <div class="toolbar-group">
        <label for="projectionSelect">Format:</label>
        <select id="projectionSelect" title="Select VR Projection Format">
          <option value="180_SBS" selected>180° Side-by-Side (SBS)</option>
          <option value="180_TB">180° Top-Bottom (TB)</option>
          <option value="180_MONO">180° Mono</option>
          <option value="FISHEYE_180_SBS">180° Fisheye (SBS)</option>
          <option value="FISHEYE_190_SBS">190° Fisheye (SBS)</option>
          <option value="FISHEYE_200_SBS">200° Fisheye (MKX200 / RF5.2)</option>
          <option value="360_SBS">360° Side-by-Side (SBS)</option>
          <option value="360_TB">360° Top-Bottom (TB)</option>
          <option value="360_MONO">360° Mono</option>
          <option value="FLAT_CROP">Flat 2D (1 Eye)</option>
          <option value="FLAT">Flat 2D (Raw)</option>
        </select>
      </div>

      <button type="button" class="action-btn" id="eyeToggleBtn" aria-pressed="false" title="Switch Left / Right Eye (X)">👁️ Eye: Left</button>

      <div class="toolbar-group">
        <label for="speedSelect">Speed:</label>
        <select id="speedSelect">
          <option value="0.5">0.5x</option>
          <option value="0.75">0.75x</option>
          <option value="1" selected>1x</option>
          <option value="1.25">1.25x</option>
          <option value="1.5">1.5x</option>
          <option value="2">2x</option>
        </select>
      </div>

      <button type="button" class="action-btn" id="recenterBtn" title="Reset Camera Orientation & Zoom (R)">🎯 Recenter</button>
      <button type="button" class="action-btn" id="unloadBtn" disabled title="Unload &amp; Reset Current Video (U)">⏏️ Unload</button>
      <button type="button" class="action-btn autoplay-btn" id="autoplayBtn" aria-pressed="false">▶️ Auto-Play: Off</button>
      <div class="stats-badge" id="statsBadge" role="status" aria-live="polite">Standalone</div>
    </div>
  </header>

  <main class="stage" id="mainStage" tabindex="-1">
    <h1 class="sr-only">VRPossible Standalone - Offline VR Video Player</h1>
    <div class="media-title-bar hidden" id="mediaTitleBar">
      <h2 id="mediaTitleText"></h2>
    </div>

    <div class="player-wrapper size-1280" id="playerWrapper">
      <div class="empty-state" id="emptyState">
        <div class="drop-card" id="dropCard">
          {drop_logo}
          <div class="drop-actions">
            <button type="button" class="browse-btn" id="emptyLocalBtn">📂 Open Local File</button>
          </div>
        </div>
      </div>

      <video id="vr-video" class="video-js vjs-theme-fantasy vr-active" controls playsinline preload="auto"></video>
    </div>

    <footer class="site-footer" aria-label="Legal and Compliance">
      <nav class="site-footer-nav" aria-label="Legal links">
        <button type="button" data-legal-page="privacy">Privacy</button>
        <button type="button" data-legal-page="terms">Terms</button>
        <button type="button" data-legal-page="cookie">Cookies</button>
        <button type="button" data-legal-page="retention">Retention</button>
        <button type="button" data-legal-page="security">Security</button>
        <button type="button" data-legal-page="accessibility">Accessibility</button>
      </nav>
    </footer>
  </main>

  <dialog class="vr-modal" id="featuresDialog" closedby="any" aria-labelledby="featuresTitle">
    <div class="modal-header">
      <h2 id="featuresTitle">✨ VRPossible Standalone</h2>
      <button type="button" class="icon-btn" data-close-dialog="featuresDialog" aria-label="Close">✕</button>
    </div>
    <div class="modal-body">
      <p class="modal-desc">Offline single-file VR player running natively over <code>file://</code>. Drag and drop any local VR video onto the window or click Open Local File.</p>
      <fieldset class="wizard-section">
        <legend>Keyboard &amp; Mouse Shortcuts</legend>
        <div class="shortcuts-grid">
          <div><kbd>Drag</kbd> Look around</div>
          <div><kbd>Wheel / Pinch</kbd> Zoom FOV</div>
          <div><kbd>Click</kbd> Play / Pause</div>
          <div><kbd>Double-Click</kbd> Fullscreen</div>
          <div><kbd>O</kbd> Open Local File</div>
          <div><kbd>Space</kbd> Play / Pause</div>
          <div><kbd>←</kbd> / <kbd>→</kbd> Skip 10s</div>
          <div><kbd>W/A/S/D</kbd> Pan camera</div>
          <div><kbd>R</kbd> Recenter</div>
          <div><kbd>U</kbd> Unload video</div>
          <div><kbd>M</kbd> / <kbd>F</kbd> Mute / Fullscreen</div>
        </div>
      </fieldset>
      <div class="modal-footer">
        <button type="button" class="browse-btn" data-close-dialog="featuresDialog" autofocus>Close</button>
      </div>
    </div>
  </dialog>

  <dialog class="vr-modal" id="customProfileDialog" closedby="any" aria-labelledby="customProfileTitle">
    <div class="modal-header">
      <h2 id="customProfileTitle">Hardware Profile Tuning</h2>
      <button type="button" class="icon-btn" data-close-dialog="customProfileDialog" aria-label="Close">✕</button>
    </div>
    <form class="modal-body" id="customProfileForm">
      <p class="modal-desc" id="detectedGpuSummary">Detected GPU...</p>
      <div class="form-grid">
        <label class="field"><span>Texture Upload Pipeline</span>
          <select id="cfgUploadMode">
            <option value="blit">Single-Eye 2D Canvas Blit</option>
            <option value="raw">Direct GPU VideoTexture</option>
          </select>
        </label>
        <label class="field"><span>Max Eye Texture Resolution</span>
          <select id="cfgMaxEyeRes">
            <option value="1080">1080p</option>
            <option value="1440">1440p</option>
            <option value="1920">1920p</option>
            <option value="2048">2048px</option>
            <option value="2880">2880px</option>
            <option value="3840">3840px</option>
            <option value="0">Unscaled Raw</option>
          </select>
        </label>
        <label class="field"><span>Pixel Ratio Cap: <strong id="cfgDprVal">1.5x</strong></span>
          <input type="range" id="cfgPixelRatio" min="0.5" max="3.0" step="0.25" value="1.5" />
        </label>
        <label class="field"><span>Mesh Detail</span>
          <select id="cfgMeshDetail">
            <option value="48x32">Low (48×32)</option>
            <option value="64x48">Medium (64×48)</option>
            <option value="80x56">High (80×56)</option>
            <option value="96x64">Ultra (96×64)</option>
            <option value="128x96">Extreme (128×96)</option>
          </select>
        </label>
        <label class="field"><span>FOV: <strong id="cfgFovVal">75°</strong></span>
          <input type="range" id="cfgFov" min="45" max="110" step="5" value="75" />
        </label>
        <label class="field"><span>Drag Sensitivity: <strong id="cfgSensVal">0.22</strong></span>
          <input type="range" id="cfgSensitivity" min="0.08" max="0.50" step="0.02" value="0.22" />
        </label>
      </div>
      <div class="checkbox-stack">
        <label class="check-row"><input type="checkbox" id="cfgAntialias" /><span>Enable WebGL Antialiasing</span></label>
        <label class="check-row"><input type="checkbox" id="cfgMetalWorkaround" /><span>Apple Silicon 64×64 opaque &lt;video&gt; compositor lock</span></label>
        <label class="check-row"><input type="checkbox" id="cfgInvertDrag" /><span>Invert drag look-around</span></label>
      </div>
      <div class="modal-footer">
        <button type="button" class="action-btn" id="resetCustomProfileBtn">Reset Defaults</button>
        <button type="submit" class="browse-btn">Save &amp; Apply</button>
      </div>
    </form>
  </dialog>

  <dialog class="vr-modal vr-modal-sm" id="hevcWarnDialog" closedby="any" aria-labelledby="hevcWarnTitle">
    <div class="modal-header">
      <h2 id="hevcWarnTitle">⚠️ HEVC Hardware Decoding Warning</h2>
      <button type="button" class="icon-btn" data-close-dialog="hevcWarnDialog" aria-label="Close">✕</button>
    </div>
    <div class="modal-body">
      <p>This video appears to use HEVC (H.265), and your browser does not report native HEVC decoding support.</p>
      <label class="check-row"><input type="checkbox" id="hevcDontShowAgain" /><span>Don't show this again</span></label>
      <div class="modal-footer"><button type="button" class="browse-btn" id="hevcContinueBtn" autofocus>Continue Anyway</button></div>
    </div>
  </dialog>

  <dialog class="vr-modal" id="legalDialog" closedby="any" aria-labelledby="legalDialogTitle">
    <div class="modal-header">
      <h2 id="legalDialogTitle">Legal</h2>
      <button type="button" class="icon-btn" data-close-dialog="legalDialog" aria-label="Close">✕</button>
    </div>
    <div class="modal-body">
      <p class="modal-desc" id="legalDialogDate"></p>
      <div class="legal-modal-content" id="legalDialogBody"></div>
      <div class="modal-footer">
        <button type="button" class="browse-btn" data-close-dialog="legalDialog" autofocus>Close</button>
      </div>
    </div>
  </dialog>

  {_inline_js_asset("three.min.js")}
  {_inline_js_asset("video.min.js")}
  <script>
window.__VRPOSSIBLE_LEGAL__ = {legal_json};
window.__VRPOSSIBLE_LEGAL_DATE__ = {legal_date_json};
{_safe_inline_script(profiles_js)}
{_safe_inline_script(renderer_js)}
{_safe_inline_script(STANDALONE_BOOT_JS)}
  </script>
</body>
</html>
"""
