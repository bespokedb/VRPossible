/**
 * Hardware Profile Registry, WebGL2 Auto-Detection & Custom Persistence.
 *
 * Tiers:
 * - apple_m5_m6: Apple Silicon M5 / M6 (Ultra 3K Single-Eye Blit + Metal compositor rule)
 * - apple_m1_m4: Apple Silicon M1 - M4 (Sharp 2K Single-Eye Blit + Metal compositor rule)
 * - dgpu: Dedicated GPU (NVIDIA RTX / AMD Radeon / Intel Arc A, B & C discrete GPUs)
 * - igpu_post_arc: Post-Arc On-Die iGPU (Intel 12th Gen+ / Core Ultra / AMD RDNA iGPUs)
 * - igpu_pre_arc: Pre-Arc On-Die iGPU (Intel <=11th Gen / AMD Vega iGPUs)
 * - vr_headset: Standalone VR Headset Browser (Quest 3 / Vision Pro)
 * - mobile: Modern Mobile / Tablet
 * - maxed_out: Unthrottled Raw GPU (unscaled VideoTexture, 3.0x DPR, 128x96 mesh, AA on)
 * - custom: User-tuned profile saved in localStorage
 */

const STORAGE_PROFILE_KEY = "vrpossible_hardware_profile";
const STORAGE_CUSTOM_KEY = "vrpossible_custom_profile_v1";

export const HARDWARE_PRESETS = {
  apple_m5_m6: {
    id: "apple_m5_m6",
    label: "Apple Silicon (M5 / M6)",
    uploadMode: "blit",
    maxEyeRes: 2880,
    pixelRatio: 1.75,
    meshWidth: 80,
    meshHeight: 56,
    antialias: false,
    metalVideoWorkaround: true,
    fov: 75,
    dragSensitivity: 0.22,
    invertDrag: false,
    enableWebXR: false,
  },
  apple_m1_m4: {
    id: "apple_m1_m4",
    label: "Apple Silicon (M1 - M4)",
    uploadMode: "blit",
    maxEyeRes: 2048,
    pixelRatio: 1.5,
    meshWidth: 64,
    meshHeight: 48,
    antialias: false,
    metalVideoWorkaround: true,
    fov: 75,
    dragSensitivity: 0.22,
    invertDrag: false,
    enableWebXR: false,
  },
  dgpu: {
    id: "dgpu",
    label: "Dedicated GPU (RTX / Radeon / Arc A·B·C)",
    uploadMode: "raw",
    maxEyeRes: 0,
    pixelRatio: 2.0,
    meshWidth: 96,
    meshHeight: 64,
    antialias: true,
    metalVideoWorkaround: false,
    fov: 75,
    dragSensitivity: 0.22,
    invertDrag: false,
    enableWebXR: false,
  },
  igpu_post_arc: {
    id: "igpu_post_arc",
    label: "Post-Arc On-Die iGPU (Intel 12th+ / RDNA)",
    uploadMode: "blit",
    maxEyeRes: 2048,
    pixelRatio: 1.5,
    meshWidth: 64,
    meshHeight: 48,
    antialias: false,
    metalVideoWorkaround: false,
    fov: 75,
    dragSensitivity: 0.22,
    invertDrag: false,
    enableWebXR: false,
  },
  igpu_pre_arc: {
    id: "igpu_pre_arc",
    label: "Pre-Arc On-Die iGPU (Intel ≤11th / Vega)",
    uploadMode: "blit",
    maxEyeRes: 1440,
    pixelRatio: 1.0,
    meshWidth: 48,
    meshHeight: 32,
    antialias: false,
    metalVideoWorkaround: false,
    fov: 75,
    dragSensitivity: 0.22,
    invertDrag: false,
    enableWebXR: false,
  },
  vr_headset: {
    id: "vr_headset",
    label: "VR Headset Browser (Quest 3 / Vision)",
    uploadMode: "raw",
    maxEyeRes: 2880,
    pixelRatio: 1.25,
    meshWidth: 72,
    meshHeight: 48,
    antialias: false,
    metalVideoWorkaround: false,
    fov: 75,
    dragSensitivity: 0.22,
    invertDrag: false,
    enableWebXR: true,
  },
  mobile: {
    id: "mobile",
    label: "Mobile / Tablet",
    uploadMode: "blit",
    maxEyeRes: 1440,
    pixelRatio: 1.0,
    meshWidth: 36,
    meshHeight: 24,
    maxRenderFps: 30,
    antialias: false,
    metalVideoWorkaround: false,
    fov: 75,
    dragSensitivity: 0.16,
    invertDrag: false,
    enableWebXR: false,
  },
  maxed_out: {
    id: "maxed_out",
    label: "Maxed Out (Unthrottled / Raw)",
    uploadMode: "raw",
    maxEyeRes: 0,
    pixelRatio: 3.0,
    meshWidth: 128,
    meshHeight: 96,
    antialias: true,
    metalVideoWorkaround: false,
    fov: 75,
    dragSensitivity: 0.22,
    invertDrag: false,
    enableWebXR: true,
  },
};

export function inspectClientGpu() {
  let rendererStr = "Unknown GPU";
  let maxTextureSize = 4096;
  try {
    const c = document.createElement("canvas");
    const gl = c.getContext("webgl2") || c.getContext("webgl");
    if (gl) {
      maxTextureSize = gl.getParameter(gl.MAX_TEXTURE_SIZE) || 4096;
      const dbg = gl.getExtension("WEBGL_debug_renderer_info");
      if (dbg) {
        rendererStr = gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL) || rendererStr;
      }
    }
  } catch (_) {
    // Ignore restricted WebGL probes
  }

  const ua = navigator.userAgent || "";
  const r = rendererStr.toLowerCase();

  let recommendedId = "igpu_post_arc";
  const isTouchTablet = /macintosh/i.test(ua) && (navigator.maxTouchPoints || 0) > 1;
  if (/quest|oculus|pico|visionos/i.test(ua)) {
    recommendedId = "vr_headset";
  } else if (/iphone|ipad|android/i.test(ua) || isTouchTablet) {
    recommendedId = "mobile";
  } else if (r.includes("apple")) {
    if (/\bm[56]\b/i.test(rendererStr)) {
      recommendedId = "apple_m5_m6";
    } else {
      recommendedId = "apple_m1_m4";
    }
  } else if (
    /nvidia|geforce|rtx|gtx|quadro/i.test(r) ||
    /radeon\s*(rx|pro|vii)/i.test(r) ||
    /intel.*arc.*\b[abc]\d{3}/i.test(r)
  ) {
    // Discrete NVIDIA RTX, AMD Radeon RX/Pro, and Intel Arc A / B / C series
    recommendedId = "dgpu";
  } else if (
    /intel.*(uhd\s*(6|7[0-5]0)|hd\s*graphics|iris\s*plus)/i.test(r) ||
    /radeon.*vega/i.test(r)
  ) {
    recommendedId = "igpu_pre_arc";
  } else if (/intel.*(arc|xe|uhd\s*770)|radeon.*(6[68]0m|7[468]0m|8[689]0m|graphics)/i.test(r)) {
    recommendedId = "igpu_post_arc";
  } else if (/macintosh/i.test(ua)) {
    recommendedId = "apple_m1_m4";
  }

  return { rendererStr, maxTextureSize, recommendedId };
}

export function loadSavedProfileId() {
  return localStorage.getItem(STORAGE_PROFILE_KEY) || "auto";
}

export function saveProfileId(profileId) {
  localStorage.setItem(STORAGE_PROFILE_KEY, profileId);
}

export function loadCustomConfig() {
  const base = { ...HARDWARE_PRESETS.apple_m1_m4, id: "custom", label: "Custom" };
  try {
    const raw = localStorage.getItem(STORAGE_CUSTOM_KEY);
    if (raw) {
      return { ...base, ...JSON.parse(raw), id: "custom", label: "Custom" };
    }
  } catch (_) {}
  return base;
}

export function saveCustomConfig(cfg) {
  localStorage.setItem(STORAGE_CUSTOM_KEY, JSON.stringify(cfg));
}

export function resolveActiveProfile(profileId, gpuInfo) {
  if (profileId === "custom") {
    return loadCustomConfig();
  }
  if (profileId === "auto" || !HARDWARE_PRESETS[profileId]) {
    const autoId = gpuInfo?.recommendedId || "apple_m1_m4";
    return {
      ...HARDWARE_PRESETS[autoId],
      resolvedFromAuto: true,
    };
  }
  return { ...HARDWARE_PRESETS[profileId] };
}
