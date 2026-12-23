/**
 * Main client controller for VRPossible.
 *
 * Coordinates Video.js playback, the Three.js VR renderer, BIF timeline previews,
 * the media library drawer, setup/settings dialogs, and playback state reporting.
 */

import {
  HARDWARE_PRESETS,
  inspectClientGpu,
  loadCustomConfig,
  loadSavedProfileId,
  resolveActiveProfile,
  saveCustomConfig,
  saveProfileId,
} from "./profiles.js";
import { VRRenderer } from "./vr-renderer.js";
import { BifScrubController, formatTime } from "./bif-scrub.js";
import { LibraryUI } from "./library-ui.js";
import { WizardUI } from "./wizard-ui.js";
import { AuthUI } from "./auth-ui.js";

const HEVC_SUPPRESS_KEY = "vrpossible_suppress_hevc_warning";
const INCOGNITO_KEY = "vrpossible_incognito_mode";
const AUTOPLAY_KEY = "vrpossible_autoplay_mode";
const BUFFER_SECONDS_KEY = "vrpossible_buffer_seconds";
const TOOLBAR_LAYOUT_KEY = "vrpossible_toolbar_layout_v1";
const SIDE_PANELS_KEY = "vrpossible_side_panels";

const DEFAULT_TOOLBAR_ITEMS = [
  { id: "local_file", label: "📂 Local File", enabled: true },
  { id: "features", label: "✨ Features", enabled: true },
  { id: "hardware", label: "⚙️ Hardware Profile", enabled: true },
  { id: "window", label: "🖼️ Window Size", enabled: true },
  { id: "format", label: "🌐 VR Format / Projection", enabled: true },
  { id: "eye", label: "👁️ Eye (Left / Right)", enabled: true },
  { id: "recenter", label: "🎯 Recenter", enabled: true },
  { id: "unload", label: "⏏️ Unload Video", enabled: true },
  { id: "theater", label: "🎬 Theater Mode", enabled: true },
  { id: "speed", label: "⏩ Playback Speed", enabled: false },
  { id: "subtitles", label: "💬 Subtitles (CC)", enabled: false },
  { id: "buffer", label: "📶 Buffer Target (0–30s)", enabled: false },
  { id: "autoplay", label: "▶️ Auto-Play Toggle", enabled: false },
  { id: "incognito", label: "🕵️ Incognito Mode", enabled: false },
];

// Elements
const fileInput = document.getElementById("fileInput");
const mobileMenuBtn = document.getElementById("mobileMenuBtn");
const closeMobileMenuBtn = document.getElementById("closeMobileMenuBtn");
const toolbarControls = document.getElementById("toolbarControls");
const openFeaturesBtn = document.getElementById("openFeaturesBtn");
const featuresDialog = document.getElementById("featuresDialog");
const mediaTitleBar = document.getElementById("mediaTitleBar");
const mediaTitleText = document.getElementById("mediaTitleText");
const mediaTitlePills = document.getElementById("mediaTitlePills");
const mediaDetailsPanel = document.getElementById("mediaDetailsPanel");
const mediaActorsRow = document.getElementById("mediaActorsRow");
const mediaActorsText = document.getElementById("mediaActorsText");
const mediaOverviewText = document.getElementById("mediaOverviewText");
const mediaChaptersSection = document.getElementById("mediaChaptersSection");
const mediaChaptersStrip = document.getElementById("mediaChaptersStrip");
const profileSelect = document.getElementById("profileSelect");
const customProfileBtn = document.getElementById("customProfileBtn");
const sizeSelect = document.getElementById("sizeSelect");
const projectionSelect = document.getElementById("projectionSelect");
const eyeToggleBtn = document.getElementById("eyeToggleBtn");
const speedSelect = document.getElementById("speedSelect");
const recenterBtn = document.getElementById("recenterBtn");
const unloadBtn = document.getElementById("unloadBtn");
const subtitleBtn = document.getElementById("subtitleBtn");
const theaterBtn = document.getElementById("theaterBtn");
const exitTheaterBtn = document.getElementById("exitTheaterBtn");
const vrSubtitleOverlay = document.getElementById("vrSubtitleOverlay");
const bufferBtn = document.getElementById("bufferBtn");
const bufferDialog = document.getElementById("bufferDialog");
const bufferRangeInput = document.getElementById("bufferRangeInput");
const bufferValueLabel = document.getElementById("bufferValueLabel");
const bufferResetBtn = document.getElementById("bufferResetBtn");
const autoplayBtn = document.getElementById("autoplayBtn");
const incognitoBtn = document.getElementById("incognitoBtn");
const sidePanelsBtn = document.getElementById("sidePanelsBtn");
const sideEnterVrBtn = document.getElementById("sideEnterVrBtn");
const sideFormatGrid = document.getElementById("sideFormatGrid");
const sideRecenterBtn = document.getElementById("sideRecenterBtn");
const sideUnloadBtn = document.getElementById("sideUnloadBtn");
const rightPanelDetailsSlot = document.getElementById("rightPanelDetailsSlot");
const rightPanelEmptyNote = document.getElementById("rightPanelEmptyNote");
const enterVrBtn = document.getElementById("enterVrBtn");
const statsBadge = document.getElementById("statsBadge");
const emptyState = document.getElementById("emptyState");
const playerWrapper = document.getElementById("playerWrapper");
const resumeBanner = document.getElementById("resumeBanner");
const resumeText = document.getElementById("resumeText");
const resumeConfirmBtn = document.getElementById("resumeConfirmBtn");
const resumeDismissBtn = document.getElementById("resumeDismissBtn");

const customProfileDialog = document.getElementById("customProfileDialog");
const customProfileForm = document.getElementById("customProfileForm");
const hevcWarnDialog = document.getElementById("hevcWarnDialog");

let currentObjectUrl = null;
let activeMediaItem = null;
let pendingResumeSec = 0;
let progressTimer = null;
let autoPlayMode = localStorage.getItem(AUTOPLAY_KEY) === "true";
let incognitoMode = localStorage.getItem(INCOGNITO_KEY) === "true";

/* Dialog helpers (backdrop dismissal fallback for Safari + returnValue reset) */
function initDialogBehaviors() {
  document.querySelectorAll("[data-close-dialog]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const dlg = document.getElementById(btn.dataset.closeDialog);
      if (dlg && dlg.open) dlg.close();
    });
  });

  document.querySelectorAll("dialog").forEach((dlg) => {
    dlg.addEventListener("close", () => {
      dlg.returnValue = "";
    });
  });

  // Fallback for browsers without native closedby="any" (e.g. Safari)
  if (!("closedBy" in HTMLDialogElement.prototype)) {
    const isOutside = (e, dialog) => {
      const r = dialog.getBoundingClientRect();
      return e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom;
    };
    document.querySelectorAll('dialog[closedby="any"]').forEach((dialog) => {
      let pressedOutside = false;
      dialog.addEventListener("pointerdown", (e) => {
        pressedOutside = isOutside(e, dialog);
      });
      dialog.addEventListener("pointerup", (e) => {
        if (pressedOutside && isOutside(e, dialog)) dialog.close();
      });
    });
  }
}

initDialogBehaviors();

/* Player, renderer, and UI module instances */
const player = videojs("vr-video", {
  fluid: false,
  controls: true,
  playbackRates: [0.5, 0.75, 1, 1.25, 1.5, 2],
  userActions: { click: false, doubleClick: false },
});

const gpuInfo = inspectClientGpu();
let activeProfile = null;

const vr = new VRRenderer(player, {
  onStats: (w, h, fps) => {
    const tierShort = activeProfile?.id || "auto";
    const vid = vr.getVideoEl();
    let bufAhead = 0;
    try {
      const cur = player.currentTime() || 0;
      const r = player.buffered();
      for (let i = 0; r && i < r.length; i++) {
        if (r.start(i) <= cur + 0.5 && r.end(i) >= cur) {
          bufAhead = Math.max(0, r.end(i) - cur);
          break;
        }
      }
    } catch (_) {}
    const q = vid?.getVideoPlaybackQuality?.();
    const dropped = q ? q.droppedVideoFrames : 0;
    statsBadge.textContent = `${w}×${h} • ${fps} fps • buf ${bufAhead.toFixed(1)}s • drop ${dropped} • ${tierShort}`;
  },
  onProjectionAnnounce: () => {
    const label = projectionSelect.options[projectionSelect.selectedIndex]?.text || projectionSelect.value;
    const eyeLabel = vr.eye === "right" ? "Right" : "Left";
    vr.showToast(`${label} • ${eyeLabel} Eye`);
  },
  getBifFrameUrl: (seconds) => (typeof bifScrub !== "undefined" ? bifScrub.getBifFrameUrl(seconds) : null),
  getTitle: () => activeMediaItem?.title || activeMediaItem?.filename || "",
  getActors: () => (Array.isArray(activeMediaItem?.actors) ? activeMediaItem.actors.filter(Boolean) : []),
  getLogoUrl: () => activeMediaItem?.logo_url || "",
  isFavorite: () => Boolean(activeMediaItem && typeof libraryUI !== "undefined" && libraryUI.isFavorite(activeMediaItem)),
  toggleFavorite: async () => {
    if (!activeMediaItem || typeof libraryUI === "undefined") return false;
    return await libraryUI.toggleFavorite(activeMediaItem);
  },
});

const bifScrub = new BifScrubController(player);

/* Mobile Vertical Volume Popover (tap sound button on touch -> drag dot on vertical line) */
function initMobileVolumePopover() {
  const host = player.el();
  if (!host) return;
  const volPanel = host.querySelector(".vjs-volume-panel");
  const muteBtn = volPanel?.querySelector(".vjs-mute-control");
  if (!volPanel || !muteBtn) return;

  const pop = document.createElement("div");
  pop.className = "vr-mobile-vol-popover";
  pop.setAttribute("role", "slider");
  pop.setAttribute("tabindex", "0");
  pop.setAttribute("aria-label", "Volume");
  pop.setAttribute("aria-orientation", "vertical");
  pop.setAttribute("aria-valuemin", "0");
  pop.setAttribute("aria-valuemax", "100");
  pop.setAttribute("aria-hidden", "true");
  pop.innerHTML =
    '<div class="vr-mobile-vol-pct">100%</div>' +
    '<div class="vr-mobile-vol-track">' +
    '<div class="vr-mobile-vol-line">' +
    '<div class="vr-mobile-vol-fill"></div>' +
    '<div class="vr-mobile-vol-dot"></div>' +
    "</div></div>";
  host.appendChild(pop);

  const pctEl = pop.querySelector(".vr-mobile-vol-pct");
  const trackEl = pop.querySelector(".vr-mobile-vol-track");
  const fillEl = pop.querySelector(".vr-mobile-vol-fill");
  const dotEl = pop.querySelector(".vr-mobile-vol-dot");

  const syncVisual = () => {
    const level = player.muted() ? 0 : Math.max(0, Math.min(1, Number(player.volume()) || 0));
    const pct = Math.round(level * 100);
    pctEl.textContent = pct === 0 ? "0%" : `${pct}%`;
    fillEl.style.height = `${pct}%`;
    dotEl.style.bottom = `${pct}%`;
    pop.setAttribute("aria-valuenow", String(pct));
    pop.setAttribute("aria-valuetext", pct === 0 ? "Muted" : `${pct}%`);
  };

  const setPopOpen = (open) => {
    pop.classList.toggle("open", open);
    pop.setAttribute("aria-hidden", open ? "false" : "true");
    muteBtn.setAttribute("aria-expanded", open ? "true" : "false");
  };

  const positionPopover = () => {
    const hostRect = host.getBoundingClientRect();
    const btnRect = muteBtn.getBoundingClientRect();
    const left = Math.max(6, Math.min(hostRect.width - 50, btnRect.left - hostRect.left + btnRect.width / 2 - 22));
    pop.style.left = `${Math.round(left)}px`;
  };

  const setFromClientY = (clientY) => {
    const rect = trackEl.getBoundingClientRect();
    if (!rect.height) return;
    const ratio = Math.max(0, Math.min(1, (rect.bottom - clientY) / rect.height));
    player.muted(ratio <= 0.005);
    player.volume(ratio);
    syncVisual();
  };

  let lastPointerWasTouch = false;
  let lastTouchToggleAt = 0;

  const isTouchContext = () =>
    lastPointerWasTouch ||
    window.matchMedia("(hover: none), (pointer: coarse), (max-width: 900px)").matches;

  const toggleVolumePopover = () => {
    const willOpen = !pop.classList.contains("open");
    if (willOpen) {
      syncVisual();
      positionPopover();
      setPopOpen(true);
      player.userActive(true);
    } else {
      setPopOpen(false);
    }
  };

  muteBtn.addEventListener(
    "pointerdown",
    (e) => {
      lastPointerWasTouch = e.pointerType === "touch";
      if (isTouchContext()) {
        e.stopPropagation();
      }
    },
    true
  );

  // Intercept Video.js touch tap (touchend) BEFORE Video.js can toggle mute
  muteBtn.addEventListener(
    "touchend",
    (e) => {
      lastPointerWasTouch = true;
      e.preventDefault();
      e.stopPropagation();
      e.stopImmediatePropagation();
      lastTouchToggleAt = performance.now();
      toggleVolumePopover();
    },
    true
  );

  // Intercept clicks on touch/coarse devices so tap opens the vertical slider instead of quick-muting
  muteBtn.addEventListener(
    "click",
    (e) => {
      if (!isTouchContext()) return;
      e.preventDefault();
      e.stopPropagation();
      e.stopImmediatePropagation();
      if (performance.now() - lastTouchToggleAt < 400) return;
      toggleVolumePopover();
    },
    true
  );

  let draggingVol = false;
  trackEl.addEventListener("pointerdown", (e) => {
    e.stopPropagation();
    draggingVol = true;
    try {
      trackEl.setPointerCapture(e.pointerId);
    } catch (_) {}
    setFromClientY(e.clientY);
  });
  trackEl.addEventListener("pointermove", (e) => {
    if (!draggingVol) return;
    e.stopPropagation();
    setFromClientY(e.clientY);
  });
  const stopDrag = (e) => {
    if (!draggingVol) return;
    draggingVol = false;
    try {
      trackEl.releasePointerCapture(e.pointerId);
    } catch (_) {}
  };
  trackEl.addEventListener("pointerup", stopDrag);
  trackEl.addEventListener("pointercancel", stopDrag);

  pop.addEventListener("pointerdown", (e) => e.stopPropagation());
  pop.addEventListener("click", (e) => e.stopPropagation());
  pop.addEventListener("keydown", (e) => {
    const cur = player.muted() ? 0 : Number(player.volume()) || 0;
    if (e.key === "ArrowUp" || e.key === "ArrowRight") {
      e.preventDefault();
      const next = Math.min(1, cur + 0.05);
      player.muted(false);
      player.volume(next);
    } else if (e.key === "ArrowDown" || e.key === "ArrowLeft") {
      e.preventDefault();
      const next = Math.max(0, cur - 0.05);
      player.muted(next <= 0.005);
      player.volume(next);
    } else if (e.key === "Home") {
      e.preventDefault();
      player.muted(true);
      player.volume(0);
    } else if (e.key === "End") {
      e.preventDefault();
      player.muted(false);
      player.volume(1);
    } else if (e.key === "Escape") {
      e.preventDefault();
      setPopOpen(false);
      muteBtn.focus();
    }
  });

  document.addEventListener("pointerdown", (e) => {
    if (pop.classList.contains("open") && !pop.contains(e.target) && !muteBtn.contains(e.target)) {
      setPopOpen(false);
    }
  });

  player.on("volumechange", syncVisual);
  syncVisual();
}

player.ready(() => initMobileVolumePopover());

/* Playback Buffer Target (0s Off by default, 0–30s configurable; hidden from main toolbar out of the box) */
let bufferTargetSeconds = (() => {
  const raw = localStorage.getItem(BUFFER_SECONDS_KEY);
  if (raw === null) return 0;
  const parsed = Number(raw);
  return Number.isFinite(parsed) ? Math.max(0, Math.min(30, Math.round(parsed))) : 0;
})();

function syncBufferUI() {
  const label = bufferTargetSeconds === 0 ? "Off" : `${bufferTargetSeconds}s`;
  const textVal = bufferTargetSeconds === 0 ? "0 seconds, disabled" : `${bufferTargetSeconds} seconds`;
  if (bufferBtn) bufferBtn.textContent = `📶 Buffer: ${label}`;
  if (bufferRangeInput) {
    bufferRangeInput.value = String(bufferTargetSeconds);
    bufferRangeInput.setAttribute("aria-valuetext", textVal);
  }
  if (bufferValueLabel) bufferValueLabel.textContent = bufferTargetSeconds === 0 ? "0s (Off)" : `${bufferTargetSeconds}s`;
}

function setBufferTargetSeconds(sec) {
  bufferTargetSeconds = Math.max(0, Math.min(30, Math.round(Number(sec) || 0)));
  try {
    localStorage.setItem(BUFFER_SECONDS_KEY, String(bufferTargetSeconds));
  } catch (_) {}
  syncBufferUI();
}

if (bufferBtn && bufferDialog) {
  bufferBtn.addEventListener("click", () => {
    syncBufferUI();
    if (!bufferDialog.open) bufferDialog.showModal();
  });
}
if (bufferRangeInput) {
  bufferRangeInput.addEventListener("input", () => setBufferTargetSeconds(bufferRangeInput.value));
}
if (bufferResetBtn) {
  bufferResetBtn.addEventListener("click", () => setBufferTargetSeconds(0));
}
syncBufferUI();

(() => {
  let holdingForBuffer = false;
  let bufferPollTimer = null;
  let holdStartedAt = 0;

  const getBufferedAhead = () => {
    const cur = player.currentTime() || 0;
    const dur = player.duration();
    const ranges = player.buffered();
    if (!ranges || !ranges.length) return 0;
    for (let i = 0; i < ranges.length; i++) {
      if (ranges.start(i) <= cur + 0.5 && ranges.end(i) >= cur) {
        const ahead = ranges.end(i) - cur;
        if (Number.isFinite(dur) && ranges.end(i) >= dur - 0.5) return Infinity;
        return Math.max(0, ahead);
      }
    }
    return 0;
  };

  const stopBufferHold = () => {
    holdingForBuffer = false;
    clearInterval(bufferPollTimer);
    bufferPollTimer = null;
  };

  const maybeHoldForBuffer = () => {
    if (bufferTargetSeconds <= 0 || holdingForBuffer || player.paused()) return;
    const dur = player.duration();
    const cur = player.currentTime() || 0;
    const remaining = Number.isFinite(dur) ? Math.max(0, dur - cur) : bufferTargetSeconds;
    const goal = Math.min(bufferTargetSeconds, Math.max(0, remaining - 0.5));
    if (goal <= 0.5) return;
    if (getBufferedAhead() >= goal) return;

    holdingForBuffer = true;
    holdStartedAt = performance.now();
    player.pause();
    vr.showToast(`Buffering ${bufferTargetSeconds}s...`);

    clearInterval(bufferPollTimer);
    bufferPollTimer = setInterval(() => {
      if (!holdingForBuffer) {
        stopBufferHold();
        return;
      }
      const ahead = getBufferedAhead();
      const waitedMs = performance.now() - holdStartedAt;
      if (ahead >= goal || waitedMs > Math.max(12000, bufferTargetSeconds * 1500)) {
        stopBufferHold();
        player.play().catch(() => {});
      }
    }, 250);
  };

  player.on("waiting", () => maybeHoldForBuffer());
  player.on("play", () => {
    if (holdingForBuffer) {
      stopBufferHold();
    }
  });
  player.on("emptied", () => stopBufferHold());
  player.on("ended", () => stopBufferHold());
})();

const libraryUI = new LibraryUI({
  onSelectItem: (item, options) => loadRemoteOrMountItem(item, options),
});

const wizardUI = new WizardUI({
  onSettingsUpdated: async ({ skipAuthWarning = false } = {}) => {
    await refreshSystemStatus();
    await authUI.refresh({ promptWarning: !skipAuthWarning });
  },
  onOnboardingAuthStep: async () => {
    await authUI.refresh({ promptWarning: false });
    authUI.openWizard();
  },
});

const authUI = new AuthUI({
  onAuthChanged: async () => {
    libraryUI.setGuestMode(false);
    await refreshSystemStatus();
  },
  onSignedOut: () => {
    if (!unloadBtn.disabled) unloadCurrentVideo();
    libraryUI.close();
  },
  onGuestModeChanged: (isGuest) => {
    libraryUI.setGuestMode(isGuest);
  },
});

/* Hardware profiles and opt-in WebXR button */
async function updateWebXRButton(profile) {
  const optIn = Boolean(profile?.enableWebXR);
  if (!optIn || !navigator.xr) {
    enterVrBtn.classList.add("hidden");
    if (sideEnterVrBtn) sideEnterVrBtn.classList.add("hidden");
    return;
  }
  try {
    const supported = await navigator.xr.isSessionSupported("immersive-vr");
    enterVrBtn.classList.toggle("hidden", !supported);
    if (sideEnterVrBtn) sideEnterVrBtn.classList.toggle("hidden", !supported);
  } catch (_) {
    enterVrBtn.classList.add("hidden");
    if (sideEnterVrBtn) sideEnterVrBtn.classList.add("hidden");
  }
}

function applySelectedProfile(profileId, announce = false) {
  saveProfileId(profileId);
  profileSelect.value = profileId;
  activeProfile = resolveActiveProfile(profileId, gpuInfo);
  vr.applyProfile(activeProfile, announce);
  updateWebXRButton(activeProfile);
}

function populateCustomProfileModal(cfg) {
  document.getElementById("detectedGpuSummary").textContent =
    `Detected GPU: ${gpuInfo.rendererStr} (Max Texture: ${gpuInfo.maxTextureSize}px • Auto recommends: ${
      HARDWARE_PRESETS[gpuInfo.recommendedId]?.label || gpuInfo.recommendedId
    })`;

  document.getElementById("cfgUploadMode").value = cfg.uploadMode || "blit";
  document.getElementById("cfgMaxEyeRes").value = String(cfg.maxEyeRes ?? 2048);
  document.getElementById("cfgPixelRatio").value = String(cfg.pixelRatio ?? 1.5);
  document.getElementById("cfgDprVal").textContent = `${cfg.pixelRatio ?? 1.5}x`;
  document.getElementById("cfgMeshDetail").value = `${cfg.meshWidth || 64}x${cfg.meshHeight || 48}`;
  document.getElementById("cfgFov").value = String(cfg.fov ?? 75);
  document.getElementById("cfgFovVal").textContent = `${cfg.fov ?? 75}°`;
  document.getElementById("cfgSensitivity").value = String(cfg.dragSensitivity ?? 0.22);
  document.getElementById("cfgSensVal").textContent = String(cfg.dragSensitivity ?? 0.22);
  const lx = Number(cfg.lensOffsetX ?? vr.lensOffsetX ?? 0);
  const ly = Number(cfg.lensOffsetY ?? vr.lensOffsetY ?? 0);
  document.getElementById("cfgLensOffsetX").value = String(lx);
  document.getElementById("cfgLensXVal").textContent = lx.toFixed(3);
  document.getElementById("cfgLensOffsetY").value = String(ly);
  document.getElementById("cfgLensYVal").textContent = ly.toFixed(3);
  document.getElementById("cfgAntialias").checked = Boolean(cfg.antialias);
  document.getElementById("cfgMetalWorkaround").checked = Boolean(cfg.metalVideoWorkaround);
  document.getElementById("cfgInvertDrag").checked = Boolean(cfg.invertDrag);
  document.getElementById("cfgOptInWebXR").checked = Boolean(cfg.enableWebXR);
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
document.getElementById("cfgLensOffsetX").addEventListener("input", (e) => {
  const val = Number(e.target.value);
  document.getElementById("cfgLensXVal").textContent = val.toFixed(3);
  vr.setLensOffset(val, vr.lensOffsetY);
});
document.getElementById("cfgLensOffsetY").addEventListener("input", (e) => {
  const val = Number(e.target.value);
  document.getElementById("cfgLensYVal").textContent = val.toFixed(3);
  vr.setLensOffset(vr.lensOffsetX, val);
});

document.getElementById("resetCustomProfileBtn").addEventListener("click", () => {
  const recommended = HARDWARE_PRESETS[gpuInfo.recommendedId] || HARDWARE_PRESETS.apple_m1_m4;
  populateCustomProfileModal(recommended);
});

customProfileForm.addEventListener("submit", (e) => {
  e.preventDefault();
  const [mw, mh] = document.getElementById("cfgMeshDetail").value.split("x").map(Number);
  const customCfg = {
    uploadMode: document.getElementById("cfgUploadMode").value,
    maxEyeRes: Number(document.getElementById("cfgMaxEyeRes").value),
    pixelRatio: Number(document.getElementById("cfgPixelRatio").value),
    meshWidth: mw || 64,
    meshHeight: mh || 48,
    fov: Number(document.getElementById("cfgFov").value),
    dragSensitivity: Number(document.getElementById("cfgSensitivity").value),
    lensOffsetX: Number(document.getElementById("cfgLensOffsetX").value),
    lensOffsetY: Number(document.getElementById("cfgLensOffsetY").value),
    antialias: document.getElementById("cfgAntialias").checked,
    metalVideoWorkaround: document.getElementById("cfgMetalWorkaround").checked,
    invertDrag: document.getElementById("cfgInvertDrag").checked,
    enableWebXR: document.getElementById("cfgOptInWebXR").checked,
  };
  saveCustomConfig(customCfg);
  applySelectedProfile("custom", true);
  vr.setLensOffset(customCfg.lensOffsetX, customCfg.lensOffsetY);
  customProfileDialog.close();
});

enterVrBtn.addEventListener("click", () => vr.enterWebXR());

/* HEVC hardware decode check (direct play only) */
async function checkHevcSupport() {
  const vid = document.createElement("video");
  const canBasic =
    vid.canPlayType('video/mp4; codecs="hvc1.1.6.L153.B0"') ||
    vid.canPlayType('video/mp4; codecs="hev1.1.6.L153.B0"') ||
    vid.canPlayType('video/mp4; codecs="hvc1.1.6.L93.B0"');

  if (navigator.mediaCapabilities?.decodingInfo) {
    try {
      const info = await navigator.mediaCapabilities.decodingInfo({
        type: "file",
        video: {
          contentType: 'video/mp4; codecs="hvc1.1.6.L153.B0"',
          width: 3840,
          height: 2160,
          bitrate: 25000000,
          framerate: 60,
        },
      });
      if (info.supported) return true;
    } catch (_) {}
  }
  return Boolean(canBasic);
}

async function warnIfHevcUnsupported(codec, filename = "") {
  if (localStorage.getItem(HEVC_SUPPRESS_KEY) === "true") return;
  const looksHevc =
    /hevc|h265|h\.265|x265/i.test(codec || "") || /h265|hevc|x265|8k/i.test(filename || "");
  if (!looksHevc) return;

  const supported = await checkHevcSupport();
  if (supported) return;

  document.getElementById("hevcDontShowAgain").checked = false;
  if (!hevcWarnDialog.open) hevcWarnDialog.showModal();
}

document.getElementById("hevcContinueBtn").addEventListener("click", () => {
  if (document.getElementById("hevcDontShowAgain").checked) {
    localStorage.setItem(HEVC_SUPPRESS_KEY, "true");
  }
  hevcWarnDialog.close();
});

/* Auto-play (off by default, persisted) and incognito toggle */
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

function renderIncognitoButton() {
  incognitoBtn.setAttribute("aria-pressed", String(incognitoMode));
  incognitoBtn.textContent = incognitoMode ? "🕵️ Incognito: On" : "🕵️ Incognito: Off";
}
renderIncognitoButton();

incognitoBtn.addEventListener("click", () => {
  incognitoMode = !incognitoMode;
  localStorage.setItem(INCOGNITO_KEY, String(incognitoMode));
  renderIncognitoButton();
  vr.showToast(
    incognitoMode
      ? "Incognito ON - Watch history will not be reported"
      : "Incognito OFF - Progress sync enabled"
  );
});

let lastResumeSaveAt = 0;

async function sendPlaybackReport(event) {
  if (incognitoMode || !activeMediaItem) return;
  const pos = Number(player.currentTime()) || 0;
  const dur = Number(player.duration()) || activeMediaItem.duration_seconds || 0;
  if (pos >= 5) {
    activeMediaItem.resume_seconds = pos;
  }
  const now = performance.now();
  const shouldSaveResume = event === "stop" || now - lastResumeSaveAt >= 1500;
  if (activeMediaItem.id && shouldSaveResume) {
    lastResumeSaveAt = now;
    try {
      await fetch("/api/library/resume", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          item_id: activeMediaItem.id,
          position_seconds: pos,
          duration_seconds: dur,
          incognito: incognitoMode,
        }),
      });
    } catch (_) {}
  }
  if (activeMediaItem.source !== "emby" && activeMediaItem.source !== "jellyfin") return;
  try {
    await fetch("/api/library/server/playback", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        item_id: activeMediaItem.id,
        event,
        position_seconds: pos,
        is_paused: player.paused(),
        incognito: incognitoMode,
      }),
    });
  } catch (_) {}
}

function stopProgressReporting(sendStop = true) {
  if (progressTimer) {
    clearInterval(progressTimer);
    progressTimer = null;
  }
  if (sendStop && activeMediaItem) {
    sendPlaybackReport("stop");
  }
}

function startProgressReporting() {
  stopProgressReporting(false);
  if (!activeMediaItem) return;
  sendPlaybackReport("start");
  progressTimer = setInterval(() => {
    if (!player.paused()) {
      sendPlaybackReport("progress");
    }
  }, 10000);
}

player.on("play", () => {
  if (!progressTimer) startProgressReporting();
});
player.on("pause", () => sendPlaybackReport("progress"));
player.on("seeked", () => sendPlaybackReport("progress"));
player.on("ended", () => stopProgressReporting(true));
window.addEventListener("beforeunload", () => stopProgressReporting(true));

resumeConfirmBtn.addEventListener("click", () => {
  if (pendingResumeSec > 0) {
    player.currentTime(pendingResumeSec);
  }
  resumeBanner.classList.add("hidden");
});

resumeDismissBtn.addEventListener("click", () => {
  resumeBanner.classList.add("hidden");
});

/* Media loading and metadata rendering */
function guessLocalProjection(name) {
  const lower = name.toLowerCase();
  if (/mkx200|mkx220|rf52|fisheye200|200deg/.test(lower)) return "FISHEYE_200_SBS";
  if (/fisheye190|190deg/.test(lower)) return "FISHEYE_190_SBS";
  if (/fisheye|f180/.test(lower)) return "FISHEYE_180_SBS";
  if (lower.includes("360")) {
    return /tb|ou|topbottom/.test(lower) ? "360_TB" : "360_SBS";
  }
  if (/tb|ou|topbottom/.test(lower)) return "180_TB";
  return "180_SBS";
}

function renderMediaMetadata(item) {
  if (!item) {
    mediaTitleBar.classList.add("hidden");
    mediaDetailsPanel.classList.add("hidden");
    if (rightPanelEmptyNote) rightPanelEmptyNote.classList.remove("hidden");
    return;
  }

  const title = item.title || item.filename || "";
  const showMetadata = Boolean(
    item.has_nfo || item.source === "emby" || item.source === "jellyfin" || title
  );

  if (showMetadata && title) {
    mediaTitleText.textContent = title;
    mediaTitlePills.textContent = "";
    const addPill = (text, extraClass = "") => {
      const span = document.createElement("span");
      span.className = extraClass ? `pill ${extraClass}` : "pill";
      span.textContent = String(text);
      mediaTitlePills.appendChild(span);
    };
    if (item.year) addPill(item.year);
    if (item.studio) addPill(item.studio);
    if (item.resolution) addPill(item.resolution, "pill-amber");
    if (item.codec) addPill(String(item.codec).toUpperCase());
    mediaTitleBar.classList.remove("hidden");
  } else {
    mediaTitleBar.classList.add("hidden");
  }

  const actors = Array.isArray(item.actors) ? item.actors.filter(Boolean) : [];
  const overview = (item.overview || "").trim();
  const chapters = Array.isArray(item.chapters) ? item.chapters : [];

  if (actors.length) {
    mediaActorsText.textContent = actors.join(", ");
    mediaActorsRow.classList.remove("hidden");
  } else {
    mediaActorsRow.classList.add("hidden");
  }

  if (overview) {
    mediaOverviewText.textContent = overview;
    mediaOverviewText.classList.remove("hidden");
  } else {
    mediaOverviewText.classList.add("hidden");
  }

  mediaChaptersStrip.innerHTML = "";
  if (chapters.length) {
    const proj = item.projection || "180_SBS";
    const cropClass =
      proj.endsWith("_SBS") || proj === "FLAT_CROP"
        ? " crop-sbs"
        : proj.endsWith("_TB")
          ? " crop-tb"
          : "";
    for (const ch of chapters) {
      const card = document.createElement("button");
      card.type = "button";
      card.className = "chapter-card";
      card.title = `Jump to ${ch.title} (${formatTime(ch.start_seconds)})`;

      const thumb = document.createElement("div");
      thumb.className = `chapter-thumb${cropClass}`;
      if (ch.image_url) {
        const img = document.createElement("img");
        img.loading = "lazy";
        img.src = ch.image_url;
        img.alt = ch.title;
        img.addEventListener("error", () => {
          img.style.display = "none";
        });
        thumb.appendChild(img);
      }

      const label = document.createElement("div");
      label.className = "chapter-label";
      const chStrong = document.createElement("strong");
      chStrong.textContent = ch.title || "Chapter";
      const chTime = document.createElement("span");
      chTime.textContent = formatTime(ch.start_seconds);
      label.appendChild(chStrong);
      label.appendChild(chTime);

      card.appendChild(thumb);
      card.appendChild(label);
      card.addEventListener("click", () => {
        player.currentTime(ch.start_seconds);
        player.play().catch(() => {});
        vr.showToast(`${ch.title} (${formatTime(ch.start_seconds)})`);
      });
      mediaChaptersStrip.appendChild(card);
    }
    mediaChaptersSection.classList.remove("hidden");
  } else {
    mediaChaptersSection.classList.add("hidden");
  }

  const hasDetails = actors.length > 0 || Boolean(overview) || chapters.length > 0;
  mediaDetailsPanel.classList.toggle("hidden", !hasDetails);
  if (rightPanelEmptyNote) {
    rightPanelEmptyNote.classList.toggle("hidden", hasDetails);
  }
}

async function loadRemoteOrMountItem(item, options = {}) {
  stopProgressReporting(true);
  if (currentObjectUrl) {
    URL.revokeObjectURL(currentObjectUrl);
    currentObjectUrl = null;
  }

  activeMediaItem = item;
  unloadBtn.disabled = false;
  renderMediaMetadata(item);
  emptyState.classList.add("hidden");
  resumeBanner.classList.add("hidden");

  await warnIfHevcUnsupported(item.codec, item.filename);

  const proj = item.projection || guessLocalProjection(item.filename || "");
  projectionSelect.value = proj;
  syncSideFormatButtons();
  vr.setProjection(proj, false);
  bifScrub.loadForItem(item);
  loadSubtitlesForItem(item);

  const hasExplicitStart = typeof options.startSeconds === "number" && Number.isFinite(options.startSeconds);
  const targetStart = hasExplicitStart ? Math.max(0, options.startSeconds) : null;

  player.src({
    src: item.stream_url,
    type: "video/mp4",
  });

  player.ready(() => {
    applyMobileDefaultSize();
    vr.recenter();
    vr.updateGeometry(false);
    vr.resize();

    const seekAndPlay = () => {
      if (targetStart !== null && targetStart > 0) {
        const dur = player.duration();
        const clamped = Number.isFinite(dur) && dur > 0 ? Math.min(targetStart, Math.max(0, dur - 1)) : targetStart;
        player.currentTime(clamped);
        vr.showToast(
          options.autoResume ? `Resumed at ${formatTime(clamped)}` : `Jumped to ${formatTime(clamped)}`
        );
      }
      if (autoPlayMode) {
        player.play().catch(() => {});
        startProgressReporting();
      }
    };

    if (targetStart !== null && targetStart > 0) {
      if (player.readyState() >= 1) {
        seekAndPlay();
      } else {
        player.one("loadedmetadata", seekAndPlay);
      }
    } else {
      if (autoPlayMode) {
        player.play().catch(() => {});
        startProgressReporting();
      }
      if (!hasExplicitStart && item.resume_seconds && item.resume_seconds > 10) {
        pendingResumeSec = item.resume_seconds;
        resumeText.textContent = `Resume from ${formatTime(item.resume_seconds)}?`;
        resumeBanner.classList.remove("hidden");
      }
    }
  });
}

async function loadLocalFile(file) {
  if (!file) return;
  stopProgressReporting(true);
  activeMediaItem = null;
  bifScrub.clear();
  resumeBanner.classList.add("hidden");

  if (currentObjectUrl) {
    URL.revokeObjectURL(currentObjectUrl);
  }
  currentObjectUrl = URL.createObjectURL(file);
  unloadBtn.disabled = false;
  renderMediaMetadata({ title: file.name, filename: file.name });
  emptyState.classList.add("hidden");

  await warnIfHevcUnsupported("", file.name);

  const proj = guessLocalProjection(file.name);
  projectionSelect.value = proj;
  vr.setProjection(proj, false);
  bifScrub.setProjection(proj);

  player.src({
    type: file.type || "video/mp4",
    src: currentObjectUrl,
  });

  player.ready(() => {
    vr.recenter();
    vr.updateGeometry(false);
    vr.resize();
    if (autoPlayMode) {
      player.play().catch(() => {});
    }
  });
}

function unloadCurrentVideo() {
  stopProgressReporting(true);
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
  activeMediaItem = null;
  pendingResumeSec = 0;
  fileInput.value = "";
  bifScrub.clear();
  clearSubtitles();
  vr.clear();
  renderMediaMetadata(null);
  resumeBanner.classList.add("hidden");
  emptyState.classList.remove("hidden");
  statsBadge.textContent = "";
  unloadBtn.disabled = true;
  vr.showToast("Video Unloaded");
}

unloadBtn.addEventListener("click", () => {
  unloadCurrentVideo();
  unloadBtn.blur();
});

/* Toolbar bindings, drag-and-drop, and keyboard shortcuts */
document.querySelectorAll("form[data-no-submit]").forEach((form) => {
  form.addEventListener("submit", (e) => e.preventDefault());
});

fileInput.addEventListener("change", (e) => {
  if (e.target.files?.[0]) loadLocalFile(e.target.files[0]);
  fileInput.blur();
});

openFeaturesBtn.addEventListener("click", () => {
  if (!featuresDialog.open) featuresDialog.showModal();
});

document.getElementById("emptyLibraryBtn").addEventListener("click", () => libraryUI.open());
document.getElementById("emptyLocalBtn").addEventListener("click", () => fileInput.click());

window.addEventListener("dragover", (e) => {
  e.preventDefault();
  emptyState.classList.add("dragover");
});
window.addEventListener("dragleave", () => emptyState.classList.remove("dragover"));
window.addEventListener("drop", (e) => {
  e.preventDefault();
  emptyState.classList.remove("dragover");
  const dropped = Array.from(e.dataTransfer?.files || []);
  const subFile = dropped.find((f) => /\.(srt|vtt)$/i.test(f.name));
  const vidFile = dropped.find((f) => !/\.(srt|vtt)$/i.test(f.name));
  if (vidFile) loadLocalFile(vidFile);
  if (subFile) loadLocalSubtitleFile(subFile);
});

/* Subtitles (.vtt / .srt) screen-space 2D overlay */
let subtitleCues = [];
let subtitlesEnabled = false;

function parseTimestampSec(raw) {
  const parts = raw.trim().replace(",", ".").split(":").map(Number);
  if (parts.length === 3) return parts[0] * 3600 + parts[1] * 60 + parts[2];
  if (parts.length === 2) return parts[0] * 60 + parts[1];
  return 0;
}

function parseVttOrSrt(text) {
  const blocks = text.replace(/^\uFEFF/, "").replace(/\r\n/g, "\n").replace(/\r/g, "\n").split(/\n\n+/);
  const cues = [];
  for (const block of blocks) {
    const lines = block.trim().split("\n");
    const timeIdx = lines.findIndex((l) => l.includes("-->"));
    if (timeIdx < 0) continue;
    const [startRaw, endRaw] = lines[timeIdx].split("-->").map((s) => s.trim().split(/\s+/)[0]);
    const start = parseTimestampSec(startRaw);
    const end = parseTimestampSec(endRaw);
    const body = lines
      .slice(timeIdx + 1)
      .join("\n")
      .replace(/<[^>]+>/g, "")
      .trim();
    if (body && end > start) cues.push({ start, end, text: body });
  }
  return cues;
}

function updateSubtitleButton() {
  const hasCues = subtitleCues.length > 0;
  subtitleBtn.setAttribute("aria-pressed", String(subtitlesEnabled && hasCues));
  subtitleBtn.textContent = subtitlesEnabled && hasCues ? "💬 CC: On" : "💬 CC: Off";
  if (!subtitlesEnabled || !hasCues) {
    vrSubtitleOverlay.textContent = "";
  }
}

function clearSubtitles() {
  subtitleCues = [];
  subtitlesEnabled = false;
  vrSubtitleOverlay.textContent = "";
  updateSubtitleButton();
}

async function loadSubtitlesForItem(item) {
  clearSubtitles();
  const tracks = Array.isArray(item?.subtitles) ? item.subtitles : [];
  if (!tracks.length) return;
  try {
    const resp = await fetch(tracks[0].url);
    if (!resp.ok) return;
    subtitleCues = parseVttOrSrt(await resp.text());
    if (subtitleCues.length) {
      subtitlesEnabled = true;
      updateSubtitleButton();
    }
  } catch (_) {}
}

async function loadLocalSubtitleFile(file) {
  try {
    const text = await file.text();
    subtitleCues = parseVttOrSrt(text);
    subtitlesEnabled = subtitleCues.length > 0;
    updateSubtitleButton();
    if (subtitlesEnabled) vr.showToast(`Loaded Subtitles: ${file.name}`);
  } catch (_) {}
}

function toggleSubtitles() {
  if (!subtitleCues.length) {
    vr.showToast("No subtitles loaded (drop a .srt or .vtt file)");
    return;
  }
  subtitlesEnabled = !subtitlesEnabled;
  updateSubtitleButton();
  vr.showToast(subtitlesEnabled ? "Subtitles On" : "Subtitles Off");
}

subtitleBtn.addEventListener("click", () => {
  toggleSubtitles();
  subtitleBtn.blur();
});

player.on("timeupdate", () => {
  if (!subtitlesEnabled || !subtitleCues.length) return;
  const t = player.currentTime();
  const active = subtitleCues.find((c) => t >= c.start && t <= c.end);
  const nextText = active ? active.text : "";
  if (vrSubtitleOverlay.textContent !== nextText) {
    vrSubtitleOverlay.textContent = nextText;
  }
});

/* Eye Toggle (Left / Right) */
function toggleSwapEyes() {
  const nextEye = vr.eye === "right" ? "left" : "right";
  vr.setEye(nextEye, true);
  eyeToggleBtn.textContent = nextEye === "right" ? "👁️ Eye: Right" : "👁️ Eye: Left";
  eyeToggleBtn.setAttribute("aria-pressed", String(nextEye === "right"));
}

eyeToggleBtn.addEventListener("click", () => {
  toggleSwapEyes();
  eyeToggleBtn.blur();
});

/* Theater Mode (Auto-Hide Toolbar) */
let theaterHideTimer = null;

function setTheaterMode(enabled) {
  document.body.classList.toggle("theater-mode", enabled);
  theaterBtn.setAttribute("aria-pressed", String(enabled));
  if (enabled) {
    exitTheaterBtn.classList.add("visible");
    clearTimeout(theaterHideTimer);
    theaterHideTimer = setTimeout(() => exitTheaterBtn.classList.remove("visible"), 2200);
    vr.showToast("Theater Mode (Press H to exit)");
  } else {
    exitTheaterBtn.classList.remove("visible");
  }
  setTimeout(() => vr.resize(), 60);
  setTimeout(() => vr.resize(), 220);
}

theaterBtn.addEventListener("click", () => {
  setTheaterMode(!document.body.classList.contains("theater-mode"));
  theaterBtn.blur();
});

exitTheaterBtn.addEventListener("click", () => setTheaterMode(false));

window.addEventListener("pointermove", () => {
  if (!document.body.classList.contains("theater-mode")) return;
  exitTheaterBtn.classList.add("visible");
  clearTimeout(theaterHideTimer);
  theaterHideTimer = setTimeout(() => exitTheaterBtn.classList.remove("visible"), 2000);
});

sizeSelect.addEventListener("change", () => {
  playerWrapper.className = "player-wrapper " + sizeSelect.value;
  sizeSelect.blur();
  setTimeout(() => vr.resize(), 50);
  setTimeout(() => vr.resize(), 220);
});

projectionSelect.addEventListener("change", () => {
  vr.setProjection(projectionSelect.value, true);
  bifScrub.setProjection(projectionSelect.value);
  projectionSelect.blur();
});

speedSelect.addEventListener("change", (e) => {
  player.playbackRate(parseFloat(e.target.value));
  speedSelect.blur();
});

recenterBtn.addEventListener("click", () => {
  vr.recenter();
  vr.showToast("Camera Recentered");
});

window.addEventListener("keydown", (e) => {
  if (document.querySelector("dialog[open]")) return;
  if (["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement?.tagName)) return;

  switch (e.key) {
    case " ":
      e.preventDefault();
      player.paused() ? player.play() : player.pause();
      break;
    case "ArrowLeft":
      e.preventDefault();
      player.currentTime(Math.max(0, player.currentTime() - (e.ctrlKey || e.metaKey ? 30 : 10)));
      break;
    case "ArrowRight":
      e.preventDefault();
      player.currentTime(
        Math.min(player.duration() || Infinity, player.currentTime() + (e.ctrlKey || e.metaKey ? 30 : 10))
      );
      break;
    case "ArrowUp":
      e.preventDefault();
      player.volume(Math.min(1, player.volume() + 0.05));
      break;
    case "ArrowDown":
      e.preventDefault();
      player.volume(Math.max(0, player.volume() - 0.05));
      break;
    case "w":
    case "W":
      vr.keysPressed.w = true;
      break;
    case "a":
    case "A":
      vr.keysPressed.a = true;
      break;
    case "s":
    case "S":
      vr.keysPressed.s = true;
      break;
    case "d":
    case "D":
      vr.keysPressed.d = true;
      break;
    case "m":
    case "M":
      player.muted(!player.muted());
      break;
    case "f":
    case "F":
      player.isFullscreen() ? player.exitFullscreen() : player.requestFullscreen();
      break;
    case "r":
    case "R":
      vr.recenter();
      vr.showToast("Camera Recentered");
      break;
    case "u":
    case "U":
      if (!unloadBtn.disabled) unloadCurrentVideo();
      break;
    case "x":
    case "X":
      toggleSwapEyes();
      break;
    case "c":
    case "C":
      toggleSubtitles();
      break;
    case "h":
    case "H":
      setTheaterMode(!document.body.classList.contains("theater-mode"));
      break;
    case "o":
    case "O":
      fileInput.click();
      break;
    case "l":
    case "L":
      e.preventDefault();
      libraryUI.toggle();
      break;
  }
});

window.addEventListener("keyup", (e) => {
  const k = (e.key || "").toLowerCase();
  if (k in vr.keysPressed) vr.keysPressed[k] = false;
});

/* Mobile menu and 9:16 portrait default */
const mobileQuery = window.matchMedia("(max-width: 900px)");

function setMobileMenuOpen(isOpen) {
  toolbarControls.classList.toggle("open", isOpen);
  mobileMenuBtn.setAttribute("aria-expanded", String(isOpen));
}

mobileMenuBtn.addEventListener("click", (e) => {
  e.stopPropagation();
  setMobileMenuOpen(!toolbarControls.classList.contains("open"));
});

closeMobileMenuBtn.addEventListener("click", () => setMobileMenuOpen(false));

document.addEventListener("click", (e) => {
  if (
    toolbarControls.classList.contains("open") &&
    !toolbarControls.contains(e.target) &&
    !mobileMenuBtn.contains(e.target)
  ) {
    setMobileMenuOpen(false);
  }
});

// Close mobile menu after tapping action buttons inside it
toolbarControls.querySelectorAll("button.action-btn, label.action-btn").forEach((el) => {
  el.addEventListener("click", () => {
    if (mobileQuery.matches) setMobileMenuOpen(false);
  });
});

function applyMobileDefaultSize() {
  if (mobileQuery.matches) {
    sizeSelect.value = "size-mobile-9-16";
    playerWrapper.className = "player-wrapper size-mobile-9-16";
    setTimeout(() => vr.resize(), 60);
  }
}

/* Startup */
async function refreshSystemStatus() {
  try {
    const resp = await fetch("/api/system/status");
    if (!resp.ok) return;
    const status = await resp.json();
    libraryUI.configureFromSystemStatus(status);
    if (status?.tls?.wizard_required) {
      wizardUI.openWizard();
    }
  } catch (_) {}
}

/* Toolbar Menu Picker & Reorderable List (persisted in localStorage) */
const toolbarPickerList = document.getElementById("toolbarPickerList");
const resetToolbarPickerBtn = document.getElementById("resetToolbarPickerBtn");

function loadToolbarLayout() {
  try {
    const saved = JSON.parse(localStorage.getItem(TOOLBAR_LAYOUT_KEY) || "null");
    if (Array.isArray(saved) && saved.length) {
      const byId = new Map(DEFAULT_TOOLBAR_ITEMS.map((item) => [item.id, item]));
      const merged = [];
      const seen = new Set();
      for (const entry of saved) {
        if (entry && byId.has(entry.id) && !seen.has(entry.id)) {
          seen.add(entry.id);
          merged.push({ ...byId.get(entry.id), enabled: Boolean(entry.enabled) });
        }
      }
      for (const def of DEFAULT_TOOLBAR_ITEMS) {
        if (!seen.has(def.id)) merged.push({ ...def });
      }
      return merged;
    }
  } catch (_) {}
  return DEFAULT_TOOLBAR_ITEMS.map((item) => ({ ...item }));
}

let toolbarLayout = loadToolbarLayout();

function saveToolbarLayout() {
  try {
    localStorage.setItem(
      TOOLBAR_LAYOUT_KEY,
      JSON.stringify(toolbarLayout.map(({ id, enabled }) => ({ id, enabled })))
    );
  } catch (_) {}
}

function applyToolbarLayout() {
  const anchor = document.getElementById("toolbarSpacer");
  for (const item of toolbarLayout) {
    const el = toolbarControls.querySelector(`[data-toolbar-item="${item.id}"]`);
    if (!el) continue;
    el.classList.toggle("toolbar-user-hidden", !item.enabled);
    if (anchor && anchor.parentNode === toolbarControls) {
      toolbarControls.insertBefore(el, anchor);
    }
  }
}

function renderToolbarPicker() {
  if (!toolbarPickerList) return;
  toolbarPickerList.innerHTML = "";
  let dragFromIdx = -1;

  toolbarLayout.forEach((item, idx) => {
    const row = document.createElement("div");
    row.className = "toolbar-picker-row";
    row.setAttribute("role", "listitem");
    row.draggable = true;
    row.dataset.index = String(idx);

    const handle = document.createElement("span");
    handle.className = "drag-handle";
    handle.textContent = "⠿";
    handle.setAttribute("aria-hidden", "true");

    const label = document.createElement("label");
    label.className = "picker-label";
    const checkbox = document.createElement("input");
    checkbox.type = "checkbox";
    checkbox.checked = item.enabled;
    checkbox.addEventListener("change", () => {
      item.enabled = checkbox.checked;
      saveToolbarLayout();
      applyToolbarLayout();
    });
    const text = document.createElement("span");
    text.textContent = item.label;
    label.appendChild(checkbox);
    label.appendChild(text);

    const moveBtns = document.createElement("div");
    moveBtns.className = "picker-move-btns";
    const upBtn = document.createElement("button");
    upBtn.type = "button";
    upBtn.className = "icon-btn";
    upBtn.textContent = "▲";
    upBtn.disabled = idx === 0;
    upBtn.setAttribute("aria-label", `Move ${item.label} up`);
    upBtn.addEventListener("click", () => {
      if (idx === 0) return;
      [toolbarLayout[idx - 1], toolbarLayout[idx]] = [toolbarLayout[idx], toolbarLayout[idx - 1]];
      saveToolbarLayout();
      applyToolbarLayout();
      renderToolbarPicker();
    });

    const downBtn = document.createElement("button");
    downBtn.type = "button";
    downBtn.className = "icon-btn";
    downBtn.textContent = "▼";
    downBtn.disabled = idx === toolbarLayout.length - 1;
    downBtn.setAttribute("aria-label", `Move ${item.label} down`);
    downBtn.addEventListener("click", () => {
      if (idx >= toolbarLayout.length - 1) return;
      [toolbarLayout[idx + 1], toolbarLayout[idx]] = [toolbarLayout[idx], toolbarLayout[idx + 1]];
      saveToolbarLayout();
      applyToolbarLayout();
      renderToolbarPicker();
    });

    moveBtns.appendChild(upBtn);
    moveBtns.appendChild(downBtn);

    row.addEventListener("dragstart", (e) => {
      dragFromIdx = idx;
      row.classList.add("dragging");
      if (e.dataTransfer) {
        e.dataTransfer.effectAllowed = "move";
        e.dataTransfer.setData("text/plain", String(idx));
      }
    });
    row.addEventListener("dragend", () => {
      row.classList.remove("dragging");
      toolbarPickerList.querySelectorAll(".drag-over").forEach((el) => el.classList.remove("drag-over"));
    });
    row.addEventListener("dragover", (e) => {
      e.preventDefault();
      if (dragFromIdx !== idx) row.classList.add("drag-over");
    });
    row.addEventListener("dragleave", () => row.classList.remove("drag-over"));
    row.addEventListener("drop", (e) => {
      e.preventDefault();
      row.classList.remove("drag-over");
      if (dragFromIdx < 0 || dragFromIdx === idx) return;
      const [moved] = toolbarLayout.splice(dragFromIdx, 1);
      toolbarLayout.splice(idx, 0, moved);
      dragFromIdx = -1;
      saveToolbarLayout();
      applyToolbarLayout();
      renderToolbarPicker();
    });

    row.appendChild(handle);
    row.appendChild(label);
    row.appendChild(moveBtns);
    toolbarPickerList.appendChild(row);
  });
}

if (resetToolbarPickerBtn) {
  resetToolbarPickerBtn.addEventListener("click", () => {
    toolbarLayout = DEFAULT_TOOLBAR_ITEMS.map((item) => ({ ...item }));
    saveToolbarLayout();
    applyToolbarLayout();
    renderToolbarPicker();
  });
}

applyToolbarLayout();
renderToolbarPicker();

/* Docked 3-Panel Layout (auto-enabled on VR headset browsers, toggleable on desktop) */
function syncSideFormatButtons() {
  if (!sideFormatGrid) return;
  const active = projectionSelect.value;
  sideFormatGrid.querySelectorAll("[data-side-proj]").forEach((btn) => {
    const isActive = btn.dataset.sideProj === active;
    btn.classList.toggle("active", isActive);
    btn.setAttribute("aria-pressed", String(isActive));
  });
}

function setSidePanelsEnabled(enabled, persist = true) {
  const allow = Boolean(enabled) && window.innerWidth > 960;
  document.body.classList.toggle("vr-side-panels", allow);
  if (sidePanelsBtn) sidePanelsBtn.setAttribute("aria-pressed", String(allow));
  if (persist) {
    try {
      localStorage.setItem(SIDE_PANELS_KEY, allow ? "true" : "false");
    } catch (_) {}
  }
  libraryUI.setDocked(allow);
  if (allow && rightPanelDetailsSlot) {
    rightPanelDetailsSlot.appendChild(mediaDetailsPanel);
  } else if (playerWrapper.parentNode) {
    playerWrapper.insertAdjacentElement("afterend", mediaDetailsPanel);
  }
  syncSideFormatButtons();
  requestAnimationFrame(() => vr.resize());
}

if (sidePanelsBtn) {
  sidePanelsBtn.addEventListener("click", () => {
    setSidePanelsEnabled(!document.body.classList.contains("vr-side-panels"), true);
    sidePanelsBtn.blur();
  });
}
if (sideEnterVrBtn) {
  sideEnterVrBtn.addEventListener("click", () => vr.enterWebXR());
}
if (sideFormatGrid) {
  sideFormatGrid.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-side-proj]");
    if (!btn) return;
    const mode = btn.dataset.sideProj;
    projectionSelect.value = mode;
    vr.setProjection(mode, true);
    bifScrub.setProjection(mode);
    syncSideFormatButtons();
  });
}
projectionSelect.addEventListener("change", syncSideFormatButtons);
if (sideRecenterBtn) {
  sideRecenterBtn.addEventListener("click", () => {
    vr.recenter();
    vr.showToast("Camera Recentered");
  });
}
if (sideUnloadBtn) {
  sideUnloadBtn.addEventListener("click", () => unloadCurrentVideo());
}

applySelectedProfile(loadSavedProfileId(), false);
applyMobileDefaultSize();
refreshSystemStatus().then(() => {
  authUI.refresh({ promptWarning: true });
  const savedSide = localStorage.getItem(SIDE_PANELS_KEY);
  const isHeadsetBrowser = /quest|oculus|pico|visionos/i.test(navigator.userAgent || "");
  const startSidePanels = savedSide === null ? isHeadsetBrowser : savedSide === "true";
  if (startSidePanels) {
    setSidePanelsEnabled(true, false);
  }
});

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js").catch(() => {});
}
