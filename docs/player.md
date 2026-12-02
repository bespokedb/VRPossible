# VR Player & Sidecar Engine

## Hardware Profiles

Profiles are persisted in `localStorage` and tune WebGL2 upload pipelines, pixel ratio caps, sphere mesh resolution, and Apple Silicon compositor handling:

- **Auto-Detect**: Reads `UNMASKED_RENDERER_WEBGL` and user-agent to select the matching tier.
- **Apple Silicon (M5 / M6)**: Single-eye 2D canvas blit at `2880px`, `1.75x` DPR, `80x56` mesh, `64x64` opaque `<video>` behind canvas.
- **Apple Silicon (M1 - M4)**: Single-eye 2D canvas blit at `2048px`, `1.5x` DPR, `64x48` mesh, `64x64` opaque `<video>` behind canvas.
- **Dedicated GPU (RTX / Radeon / Arc A/B/C)**: Direct GPU `VideoTexture` (unscaled), `2.0x` DPR, `96x64` mesh, antialiasing enabled.
- **Post-Arc On-Die iGPU (Intel 12th+ / RDNA)**: Single-eye blit at `2048px`, `1.5x` DPR, `64x48` mesh.
- **Pre-Arc On-Die iGPU (Intel <=11th / Vega)**: Single-eye blit at `1440px`, `1.0x` DPR, `48x32` mesh.
- **Maxed Out (Unthrottled / Raw)**: Direct GPU `VideoTexture` (unscaled raw), `3.0x` DPR, `128x96` mesh, antialiasing enabled, no throttling.
- **VR Headset Browser / Mobile / Custom**: Fine-grained tuning modal for upload mode, max eye texture, DPR, mesh segments, FOV, drag sensitivity, and opt-in WebXR.

## Supported Projections

- Equirectangular: `180_SBS`, `180_TB`, `180_MONO`, `360_SBS`, `360_TB`, `360_MONO`
- Equidistant Fisheye: `FISHEYE_180_SBS`, `FISHEYE_190_SBS`, `FISHEYE_200_SBS` (MKX200 / Canon RF5.2)
- Flat 2D: `FLAT_CROP` (single eye), `FLAT` (raw video)

## Sidecar Metadata (`.nfo`) and Trickplay (`.bif`)

When browsing `/media` or path-mapped Emby/Jellyfin libraries, VRPossible inspects the video's directory for:

- **`.nfo` XML files**: Title, overview, studio, year, actors, tags, video codec/resolution, and chapter timestamps.
- **Jellyfin Trickplay & `.bif` Scrubbing**: When Jellyfin is the active media server, VRPossible uses Jellyfin's native Trickplay sprite-sheet API (`/Videos/{itemId}/Trickplay/{width}/{index}.jpg`) with no `.bif` fallback. When browsing local `/media` folders, VRPossible checks both `.bif` files and `.trickplay` folders (with `.bif` always taking precedence if both exist). Both power single-eye cropped seekbar hover previews, library card hover scrubbing with click-to-seek, and fallback screencap posters.
- **Subtitles (`.srt` / `.vtt`)**: Auto-discovered next to `/media` videos (with on-the-fly `.srt` to WebVTT conversion), proxied from Emby/Jellyfin, or loaded by drag-and-drop; rendered in a 2D screen-space overlay (`C` to toggle).
- **Play / Resume, Favorites & Toolbar Customization**: Library cards include a dedicated Play / Resume button and a server-side **Favorites** star persisted in `/config/vrpossible.db`. The toolbar supports **Unload** (`U`), **Theater Mode** (`H`), single-eye **Left/Right** toggle (`X`), **Gamepad** input, and drag-and-drop toolbar item ordering in **Settings**.

## Mobile Behavior

On viewports `<= 900px`, controls collapse into a single-row top bar (`Library`, `VRPossible`, `Menu`), the player defaults to `9:16` portrait framing, and the WebGL canvas binds `touch-action: none` with single-finger drag look-around and two-finger pinch FOV zoom.
