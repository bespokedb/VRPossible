/**
 * Universal Three.js WebGL2 VR Video Renderer.
 *
 * Supports:
 * - Equirectangular 180° / 360° (SBS, TB, Mono)
 * - Equidistant Fisheye 180° / 190° / 200° (MKX200 & Canon RF5.2mm SBS)
 * - Flat 2D (1 Eye Crop & Raw)
 * - Dual Texture Pipelines: Single-Eye 2D Canvas Blit vs Direct GPU VideoTexture
 * - Opt-In Stereoscopic WebXR Headset Mode (disabled by default; desktop 2D viewing is primary)
 */

export class VRRenderer {
  constructor(player, callbacks = {}) {
    this.player = player;
    this.playerEl = player.el();
    this.callbacks = callbacks;

    this.profile = null;
    this.projection = "180_SBS";
    this.eye = "left";
    this.lensOffsetX = 0;
    this.lensOffsetY = 0;
    this._prevGpButtons = {};

    // Camera state
    this.lon = 0;
    this.lat = 0;
    this.fov = 75;
    this.isDragging = false;
    this.dragMoved = false;
    this.startX = 0;
    this.startY = 0;
    this.startLon = 0;
    this.startLat = 0;
    this.keysPressed = { w: false, a: false, s: false, d: false };

    this.cameraDirty = true;
    this.frameDirty = false;
    this.decodedFrames = 0;
    this.lastFpsCheck = performance.now();
    this.lastUploadMs = 0;
    this.currentVideoFps = 0;
    this.vfcBoundVideo = null;

    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(75, 16 / 9, 0.1, 1000);
    this.camera.position.set(0, 0, 0);

    // Offscreen single-eye canvas for Single-Eye Blit pipeline
    this.eyeCanvas = document.createElement("canvas");
    this.eyeCanvas.width = 2048;
    this.eyeCanvas.height = 2048;
    this.eyeCtx = this.eyeCanvas.getContext("2d", { alpha: false });

    this.canvasTexture = new THREE.CanvasTexture(this.eyeCanvas);
    this.canvasTexture.minFilter = THREE.LinearFilter;
    this.canvasTexture.magFilter = THREE.LinearFilter;
    this.canvasTexture.generateMipmaps = false;

    this.directVideoTexture = new THREE.Texture(this.getVideoEl());
    this.directVideoTexture.minFilter = THREE.LinearFilter;
    this.directVideoTexture.magFilter = THREE.LinearFilter;
    this.directVideoTexture.generateMipmaps = false;

    this.material = new THREE.MeshBasicMaterial({
      map: this.canvasTexture,
      side: THREE.DoubleSide,
    });

    this.sphereMesh = null;
    this.xrDomeGroup = new THREE.Group();
    this.scene.add(this.xrDomeGroup);
    this.xrLeftMesh = null;
    this.xrRightMesh = null;
    this.xrActive = false;
    this.xrSession = null;
    this.xrHud = null;
    this.xrControllers = [];
    this._xrPrevButtons = {};
    this._xrStickCooldown = 0;
    this.xrZoomFactor = 1.0;
    this.xrDomeYaw = 0;
    this.xrDomePitch = 0;
    this._xrDragCtrl = null;
    this._xrDragActive = false;
    this._xrDragStartTime = 0;
    this._xrDragStartYaw = 0;
    this._xrDragStartPitch = 0;
    this._xrDragBaseYaw = 0;
    this._xrDragBasePitch = 0;
    this._xrScrubCtrl = null;
    this._xrScrubRatio = null;
    this._xrVolCtrl = null;
    this._xrBifCache = new Map();
    this._xrBifInFlight = false;
    this._xrBifLastFetchMs = 0;
    this._xrBifLastGoodImg = null;
    this._xrLogoCache = new Map();

    this._createRenderer(false);
    this._createOverlays();
    this._bindInteractions();
    this._startLoop();
  }

  getVideoEl() {
    return this.playerEl.querySelector("video.vjs-tech") || this.playerEl.querySelector("video");
  }

  _createRenderer(antialias, restartLoop = false) {
    const hadOld = Boolean(this.renderer);
    if (this.renderer) {
      this.renderer.setAnimationLoop(null);
      const oldCanvas = this.renderer.domElement;
      if (oldCanvas && oldCanvas.parentNode) {
        oldCanvas.parentNode.removeChild(oldCanvas);
      }
      this.renderer.dispose();
    }

    if (hadOld) {
      // Recreate GPU textures and material so Three.js binds fresh WebGL resources to the new context
      this.canvasTexture?.dispose();
      this.directVideoTexture?.dispose();
      this.material?.dispose();

      this.canvasTexture = new THREE.CanvasTexture(this.eyeCanvas);
      this.canvasTexture.minFilter = THREE.LinearFilter;
      this.canvasTexture.magFilter = THREE.LinearFilter;
      this.canvasTexture.generateMipmaps = false;

      this.directVideoTexture = new THREE.Texture(this.getVideoEl());
      this.directVideoTexture.minFilter = THREE.LinearFilter;
      this.directVideoTexture.magFilter = THREE.LinearFilter;
      this.directVideoTexture.generateMipmaps = false;

      this.material = new THREE.MeshBasicMaterial({
        map: this._useDirectRaw() ? this.directVideoTexture : this.canvasTexture,
        side: THREE.DoubleSide,
      });
    }

    this.renderer = new THREE.WebGLRenderer({
      antialias: Boolean(antialias),
      alpha: false,
      depth: true,
      stencil: false,
      powerPreference: "high-performance",
    });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.5));
    this.canvas = this.renderer.domElement;
    this.canvas.className = "vr-webgl-canvas";
    this.playerEl.insertBefore(this.canvas, this.playerEl.firstChild);
    this._bindCanvasPointerEvents();

    if (restartLoop) {
      this._startLoop();
    }
  }

  _createOverlays() {
    this.modeToast = document.createElement("div");
    this.modeToast.className = "vr-mode-toast";
    this.playerEl.appendChild(this.modeToast);

    this.compassBtn = document.createElement("button");
    this.compassBtn.type = "button";
    this.compassBtn.className = "vr-compass-btn";
    this.compassBtn.title = "Click to Recenter View (R)";
    this.compassBtn.setAttribute("aria-label", "Recenter VR Camera");
    const svgNS = "http://www.w3.org/2000/svg";
    this.compassSvg = document.createElementNS(svgNS, "svg");
    this.compassSvg.setAttribute("width", "20");
    this.compassSvg.setAttribute("height", "20");
    this.compassSvg.setAttribute("viewBox", "0 0 24 24");
    this.compassSvg.setAttribute("fill", "none");
    this.compassSvg.setAttribute("stroke", "currentColor");
    this.compassSvg.setAttribute("stroke-width", "2");
    this.compassSvg.setAttribute("aria-hidden", "true");
    const ring = document.createElementNS(svgNS, "circle");
    ring.setAttribute("cx", "12");
    ring.setAttribute("cy", "12");
    ring.setAttribute("r", "9");
    ring.setAttribute("stroke-opacity", "0.4");
    const needle = document.createElementNS(svgNS, "polygon");
    needle.setAttribute("points", "12,4 15,14 12,12 9,14");
    needle.setAttribute("fill", "#ffae00");
    needle.setAttribute("stroke", "none");
    this.compassSvg.append(ring, needle);
    this.compassBtn.appendChild(this.compassSvg);
    this.playerEl.appendChild(this.compassBtn);

    this.compassBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      this.recenter();
      this.showToast("Camera Recentered");
    });
  }

  showToast(text, duration = 2200) {
    this.modeToast.textContent = text;
    this.modeToast.classList.add("visible");
    clearTimeout(this._toastTimer);
    this._toastTimer = setTimeout(() => this.modeToast.classList.remove("visible"), duration);
  }

  applyProfile(profile, announce = false) {
    const prevAA = this.profile ? Boolean(this.profile.antialias) : false;
    this.profile = { ...profile };

    if (Boolean(profile.antialias) !== prevAA) {
      this._createRenderer(Boolean(profile.antialias), true);
    }

    const cap = Number(profile.pixelRatio) || 1.5;
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, cap));

    if (profile.metalVideoWorkaround) {
      this.playerEl.classList.add("metal-compositor");
    } else {
      this.playerEl.classList.remove("metal-compositor");
    }

    this.fov = Number(profile.fov) || 75;
    this.camera.fov = this.fov;
    this.camera.updateProjectionMatrix();

    // Resize BEFORE updating geometry/rendering so setSize() never clears a freshly drawn frame to black
    this.resize();
    this.updateGeometry(false);
    this.startVideoFrameLoop();
    this.frameDirty = true;
    this.cameraDirty = true;
    if (announce) {
      this.showToast(`Profile: ${profile.label}`);
    }
  }

  setProjection(mode, announce = false) {
    this.projection = mode;
    this.updateGeometry(announce);
  }

  setEye(eye, announce = false) {
    this.eye = eye;
    this.updateGeometry(announce);
  }

  recenter() {
    this.lon = 0;
    this.lat = 0;
    this.fov = Number(this.profile?.fov) || 75;
    this.camera.fov = this.fov;
    this.camera.updateProjectionMatrix();
    this.cameraDirty = true;
  }

  _useDirectRaw() {
    if (!this.profile) return false;
    const wantsRaw = this.xrActive || this.profile.uploadMode === "raw" || Number(this.profile.maxEyeRes) === 0;
    if (!wantsRaw) return false;
    const vid = this.getVideoEl();
    const maxTex = this.renderer?.capabilities?.maxTextureSize || 4096;
    if (vid && vid.videoWidth && (vid.videoWidth > maxTex || vid.videoHeight > maxTex)) {
      return false;
    }
    return true;
  }

  copyFrame() {
    const vid = this.getVideoEl();
    if (!vid || vid.readyState < 2 || !vid.videoWidth) return;
    if (this.projection === "FLAT" && !this.xrActive) return;

    if (this._useDirectRaw()) {
      if (this.material.map !== this.directVideoTexture) {
        this.material.map = this.directVideoTexture;
        this.material.needsUpdate = true;
      }
      this.directVideoTexture.image = vid;
      this.directVideoTexture.needsUpdate = true;
      this.frameDirty = true;
      return;
    }

    if (this.material.map !== this.canvasTexture) {
      this.material.map = this.canvasTexture;
      this.material.needsUpdate = true;
    }

    const vw = vid.videoWidth;
    const vh = vid.videoHeight;

    // In WebXR when video exceeds GPU MAX_TEXTURE_SIZE, downscale full stereo frame into eyeCanvas
    if (this.xrActive) {
      const maxTex = this.renderer?.capabilities?.maxTextureSize || 4096;
      const scale = Math.min(1, maxTex / Math.max(vw, vh));
      const tw = Math.max(2, Math.round(vw * scale));
      const th = Math.max(2, Math.round(vh * scale));
      if (this.eyeCanvas.width !== tw || this.eyeCanvas.height !== th) {
        this.eyeCanvas.width = tw;
        this.eyeCanvas.height = th;
      }
      this.eyeCtx.drawImage(vid, 0, 0, vw, vh, 0, 0, tw, th);
      this.canvasTexture.needsUpdate = true;
      this.frameDirty = true;
      return;
    }

    const isSBS = this.projection.endsWith("_SBS") || this.projection === "FLAT_CROP";
    const isTB = this.projection.endsWith("_TB");
    const useRight = this.eye === "right";

    let sx = 0, sy = 0, sw = vw, sh = vh;
    if (isSBS) {
      sw = vw * 0.5;
      sx = useRight ? sw : 0;
    } else if (isTB) {
      sh = vh * 0.5;
      sy = useRight ? sh : 0;
    }

    const maxRes = Number(this.profile?.maxEyeRes) || 2048;
    const scale = Math.min(1, maxRes / Math.max(sw, sh));
    const tw = Math.max(2, Math.round(sw * scale));
    const th = Math.max(2, Math.round(sh * scale));

    if (this.eyeCanvas.width !== tw || this.eyeCanvas.height !== th) {
      this.eyeCanvas.width = tw;
      this.eyeCanvas.height = th;
    }

    this.eyeCtx.drawImage(vid, sx, sy, sw, sh, 0, 0, tw, th);
    this.canvasTexture.needsUpdate = true;
    this.frameDirty = true;
  }

  /**
   * Build Equidistant Fisheye dome geometry (180° / 190° / 200° MKX200 / RF5.2).
   * Vertices lie on a spherical cap centered on -Z with half-angle = fovDeg / 2.
   */
  _buildFisheyeGeometry(fovDeg, useRightEye, isDirectRaw, segW, segH) {
    const radius = 50;
    const maxTheta = THREE.MathUtils.degToRad(fovDeg * 0.5);
    const rings = Math.max(24, Math.round(segH * 0.75));
    const sectors = Math.max(36, segW);

    const positions = [];
    const uvs = [];
    const indices = [];

    for (let r = 0; r <= rings; r++) {
      const theta = (r / rings) * maxTheta; // polar angle from -Z axis
      const sinT = Math.sin(theta);
      const cosT = Math.cos(theta);
      const normR = (theta / maxTheta) * 0.5;

      for (let s = 0; s <= sectors; s++) {
        const phi = (s / sectors) * Math.PI * 2;
        const cosP = Math.cos(phi);
        const sinP = Math.sin(phi);

        // Position on dome facing inward from origin toward -Z
        const x = radius * sinT * cosP;
        const y = radius * sinT * sinP;
        const z = -radius * cosT;
        positions.push(x, y, z);

        let u = Math.max(0, Math.min(1, 0.5 + normR * cosP + this.lensOffsetX));
        const v = Math.max(0, Math.min(1, 0.5 + normR * sinP + this.lensOffsetY));
        if (isDirectRaw) {
          u = useRightEye ? u * 0.5 + 0.5 : u * 0.5;
        }
        uvs.push(u, v);
      }
    }

    const rowLen = sectors + 1;
    for (let r = 0; r < rings; r++) {
      for (let s = 0; s < sectors; s++) {
        const a = r * rowLen + s;
        const b = a + rowLen;
        const c = b + 1;
        const d = a + 1;
        indices.push(a, b, d);
        indices.push(b, c, d);
      }
    }

    const geom = new THREE.BufferGeometry();
    geom.setAttribute("position", new THREE.Float32BufferAttribute(positions, 3));
    geom.setAttribute("uv", new THREE.Float32BufferAttribute(uvs, 2));
    geom.setIndex(indices);
    return geom;
  }

  _buildProjectionGeometry(mode, useRightEye, isDirectRaw) {
    const segW = Number(this.profile?.meshWidth) || 64;
    const segH = Number(this.profile?.meshHeight) || 48;

    if (mode === "FLAT_CROP" || mode === "FLAT") {
      const geom = new THREE.PlaneBufferGeometry(32, 20, 1, 1);
      geom.translate(0, 0, -22);
      if (isDirectRaw && mode === "FLAT_CROP") {
        const uvs = geom.attributes.uv;
        for (let i = 0; i < uvs.count; i++) {
          let u = uvs.getX(i);
          const v = uvs.getY(i);
          u = useRightEye ? u * 0.5 + 0.5 : u * 0.5;
          uvs.setXY(i, u, v);
        }
        uvs.needsUpdate = true;
      }
      return geom;
    }

    if (mode === "FISHEYE_180_SBS") {
      return this._buildFisheyeGeometry(180, useRightEye, isDirectRaw, segW, segH);
    }
    if (mode === "FISHEYE_190_SBS") {
      return this._buildFisheyeGeometry(190, useRightEye, isDirectRaw, segW, segH);
    }
    if (mode === "FISHEYE_200_SBS") {
      return this._buildFisheyeGeometry(200, useRightEye, isDirectRaw, segW, segH);
    }

    const is180 = mode.startsWith("180");
    const isSBS = mode.endsWith("_SBS");
    const isTB = mode.endsWith("_TB");
    const radius = 50;

    const geom = is180
      ? new THREE.SphereBufferGeometry(radius, segW, segH, Math.PI, Math.PI, 0, Math.PI)
      : new THREE.SphereBufferGeometry(radius, segW, segH, Math.PI * 0.5, Math.PI * 2, 0, Math.PI);

    const uvs = geom.attributes.uv;
    for (let i = 0; i < uvs.count; i++) {
      let u = 1.0 - uvs.getX(i);
      let v = uvs.getY(i);
      if (isDirectRaw) {
        if (isSBS) {
          u = useRightEye ? u * 0.5 + 0.5 : u * 0.5;
        } else if (isTB) {
          v = useRightEye ? v * 0.5 : v * 0.5 + 0.5;
        }
      }
      uvs.setXY(i, u, v);
    }
    uvs.needsUpdate = true;
    return geom;
  }

  _clearMeshes() {
    for (const key of ["sphereMesh", "xrLeftMesh", "xrRightMesh"]) {
      if (this[key]) {
        if (this[key].parent) this[key].parent.remove(this[key]);
        this[key].geometry.dispose();
        this[key] = null;
      }
    }
  }

  updateGeometry(announce = false) {
    this._clearMeshes();

    if (this.projection === "FLAT" && !this.xrActive) {
      this.playerEl.classList.remove("vr-active");
      this.canvas.style.display = "none";
      this.compassBtn.style.display = "none";
      if (announce) this.showToast("Mode: Flat 2D (Raw Video)");
      return;
    }

    this.playerEl.classList.add("vr-active");
    this.canvas.style.display = "block";
    this.compassBtn.style.display = this.projection === "FLAT_CROP" || this.projection === "FLAT" ? "none" : "flex";

    if (this.xrActive) {
      // Stereoscopic WebXR: Left mesh on XR layer 1, Right mesh on XR layer 2
      const swapEyes = this.eye === "right";
      const leftGeom = this._buildProjectionGeometry(this.projection, swapEyes, true);
      const rightGeom = this._buildProjectionGeometry(this.projection, !swapEyes, true);
      const zOffset = 50 - 50 / this.xrZoomFactor;
      this.xrLeftMesh = new THREE.Mesh(leftGeom, this.material);
      this.xrLeftMesh.layers.set(1);
      this.xrLeftMesh.frustumCulled = false;
      this.xrLeftMesh.position.z = zOffset;
      this.xrRightMesh = new THREE.Mesh(rightGeom, this.material);
      this.xrRightMesh.layers.set(2);
      this.xrRightMesh.frustumCulled = false;
      this.xrRightMesh.position.z = zOffset;
      this.xrDomeGroup.add(this.xrLeftMesh);
      this.xrDomeGroup.add(this.xrRightMesh);
    } else {
      const useRaw = this._useDirectRaw();
      this._lastGeometryRaw = useRaw;
      const geom = this._buildProjectionGeometry(
        this.projection,
        this.eye === "right",
        useRaw
      );
      if (this.projection === "FLAT_CROP") this.recenter();
      this.sphereMesh = new THREE.Mesh(geom, this.material);
      this.sphereMesh.frustumCulled = false;
      this.scene.add(this.sphereMesh);
    }

    this.copyFrame();
    this.cameraDirty = true;
    if (!this.xrActive) {
      this.renderer.render(this.scene, this.camera);
    }

    if (announce && this.callbacks.onProjectionAnnounce) {
      this.callbacks.onProjectionAnnounce(this.projection, this.eye);
    }
  }

  startVideoFrameLoop() {
    const vid = this.getVideoEl();
    if (!vid || this.vfcBoundVideo === vid) return;
    this.vfcBoundVideo = vid;

    if ("requestVideoFrameCallback" in vid) {
      const onFrame = (now) => {
        if (this.vfcBoundVideo !== vid) return;
        const maxFps = Number(this.profile?.maxRenderFps) || 0;
        const minInterval = maxFps > 0 ? 1000 / maxFps - 2 : 0;
        if (!minInterval || now - this.lastUploadMs >= minInterval) {
          this.lastUploadMs = now;
          this.copyFrame();
          this.decodedFrames++;
        }
        if (now - this.lastFpsCheck >= 1000) {
          this.currentVideoFps = Math.round((this.decodedFrames * 1000) / (now - this.lastFpsCheck));
          this.decodedFrames = 0;
          this.lastFpsCheck = now;
          if (this.callbacks.onStats && vid.videoWidth) {
            this.callbacks.onStats(vid.videoWidth, vid.videoHeight, this.currentVideoFps);
          }
        }
        vid.requestVideoFrameCallback(onFrame);
      };
      vid.requestVideoFrameCallback(onFrame);
    }
  }

  resize() {
    const rect = this.playerEl.getBoundingClientRect();
    if (rect.width === 0 || rect.height === 0) return;
    this.renderer.setSize(rect.width, rect.height, false);
    this.camera.aspect = rect.width / rect.height;
    this.camera.updateProjectionMatrix();
    this.cameraDirty = true;
  }

  setLensOffset(offsetX = 0, offsetY = 0) {
    this.lensOffsetX = Math.max(-0.1, Math.min(0.1, Number(offsetX) || 0));
    this.lensOffsetY = Math.max(-0.1, Math.min(0.1, Number(offsetY) || 0));
    this.updateGeometry(false);
  }

  clear() {
    this.vfcBoundVideo = null;
    this.decodedFrames = 0;
    this.currentVideoFps = 0;
    this._xrBifCache.clear();
    this._xrBifLastGoodImg = null;
    this._xrBifInFlight = false;
    this._xrLogoCache.clear();
    if (this.eyeCtx && this.eyeCanvas) {
      this.eyeCtx.fillStyle = "#000";
      this.eyeCtx.fillRect(0, 0, this.eyeCanvas.width, this.eyeCanvas.height);
    }
    if (this.canvasTexture) {
      this.canvasTexture.needsUpdate = true;
    }
    this.recenter();
    this.renderer.clear();
  }

  async enterWebXR() {
    if (!navigator.xr) {
      this.showToast("WebXR not supported in this browser");
      return;
    }
    try {
      const supported = await navigator.xr.isSessionSupported("immersive-vr");
      if (!supported) {
        this.showToast("No WebXR VR headset detected");
        return;
      }
      this.renderer.xr.enabled = true;
      this.renderer.xr.setReferenceSpaceType("local");
      const session = await navigator.xr.requestSession("immersive-vr", {
        optionalFeatures: ["local-floor"],
      });
      // Start playback within the user gesture if currently paused
      if (this.player.paused()) {
        this.player.play().catch(() => {});
      }
      await this.renderer.xr.setSession(session);
      this.xrSession = session;
      this.xrActive = true;
      this.updateGeometry(false);
      this._initXrHud();
      this._showXrHud(true);
      session.addEventListener("end", () => {
        this.player.pause();
        this._teardownXrHud();
        this.xrSession = null;
        this.xrActive = false;
        this.renderer.xr.enabled = false;
        this.updateGeometry(false);
        this.resize();
      });
    } catch (err) {
      this.showToast(`WebXR failed: ${err.message}`);
    }
  }

  _formatXrTime(sec) {
    if (!Number.isFinite(sec) || sec < 0) return "0:00";
    const s = Math.floor(sec);
    const h = Math.floor(s / 3600);
    const m = Math.floor((s % 3600) / 60);
    const r = s % 60;
    const pad = (n) => String(n).padStart(2, "0");
    return h > 0 ? `${h}:${pad(m)}:${pad(r)}` : `${m}:${pad(r)}`;
  }

  _initXrHud() {
    if (this.xrHud) return;

    const W = 1120;
    const H = 420;
    const PANEL_Y = 180;
    const canvas = document.createElement("canvas");
    canvas.width = W;
    canvas.height = H;
    const ctx = canvas.getContext("2d");
    const texture = new THREE.CanvasTexture(canvas);
    texture.minFilter = THREE.LinearFilter;
    texture.magFilter = THREE.LinearFilter;

    // Sleek single-card theater HUD (top 180px reserved for floating BIF preview on scrub hover; bottom 240px is the card)
    const buttons = [
      { id: "mute", x: 30, y: PANEL_Y + 72, w: 68, h: 72 },
      { id: "recenter", x: 288, y: PANEL_Y + 72, w: 68, h: 72 },
      { id: "fav", x: 928, y: PANEL_Y + 70, w: 74, h: 76 },
      { id: "exit", x: 1012, y: PANEL_Y + 70, w: 74, h: 76, danger: true },
    ];
    const volRect = { x: 104, y: PANEL_Y + 76, w: 174, h: 64 };
    const seekRect = { x: 158, y: PANEL_Y + 154, w: W - 316, h: 66 };

    const geom = new THREE.PlaneBufferGeometry(2.7, 2.7 * (H / W));
    const mat = new THREE.MeshBasicMaterial({
      map: texture,
      transparent: true,
      depthTest: false,
      depthWrite: false,
    });
    const mesh = new THREE.Mesh(geom, mat);
    mesh.renderOrder = 999;
    mesh.frustumCulled = false;

    const group = new THREE.Group();
    group.add(mesh);
    group.position.set(0, 0.25, -4.4);
    group.visible = false;
    this.scene.add(group);

    this.xrHud = {
      group,
      mesh,
      canvas,
      ctx,
      texture,
      panelY: PANEL_Y,
      buttons,
      seekRect,
      volRect,
      hoveredId: null,
      hoverSeekRatio: null,
      hoverVolRatio: null,
      visibleUntil: 0,
      lastDrawMs: 0,
      raycaster: new THREE.Raycaster(),
      tempMatrix: new THREE.Matrix4(),
    };

    // Attach laser pointers & trigger/grip listeners to both Quest controllers
    this.xrControllers = [];
    for (let i = 0; i < 2; i++) {
      const ctrl = this.renderer.xr.getController(i);
      const lineGeom = new THREE.BufferGeometry().setFromPoints([
        new THREE.Vector3(0, 0, 0),
        new THREE.Vector3(0, 0, -6.0),
      ]);
      const lineMat = new THREE.LineBasicMaterial({
        color: 0xffae00,
        transparent: true,
        opacity: 0.85,
        depthTest: false,
      });
      const ray = new THREE.Line(lineGeom, lineMat);
      ray.renderOrder = 998;
      ray.frustumCulled = false;
      ctrl.add(ray);

      const onSelect = () => this._onXrSelect(ctrl);
      const onSelectEnd = () => {
        if (this._xrDragCtrl === ctrl) {
          const wasQuickTap = !this._xrDragActive && performance.now() - this._xrDragStartTime <= 260;
          this._xrDragCtrl = null;
          this._xrDragActive = false;
          if (wasQuickTap && this.xrHud) {
            if (this.xrHud.group.visible) {
              this.xrHud.group.visible = false;
            } else {
              this._showXrHud(true);
            }
          }
        }
        if (this._xrVolCtrl === ctrl) {
          this._xrVolCtrl = null;
          this._showXrHud(false);
        }
        if (this._xrScrubCtrl === ctrl) {
          if (this._xrScrubRatio !== null) {
            const dur = this.player.duration();
            if (Number.isFinite(dur) && dur > 0) {
              this.player.currentTime(this._xrScrubRatio * dur);
            }
          }
          this._xrScrubCtrl = null;
          this._xrScrubRatio = null;
          this._showXrHud(false);
        }
      };
      const onSqueeze = () => {
        if (!this.xrHud) return;
        if (this.xrHud.group.visible) {
          this.xrHud.group.visible = false;
        } else {
          this._showXrHud(true);
        }
      };
      ctrl.addEventListener("selectstart", onSelect);
      ctrl.addEventListener("selectend", onSelectEnd);
      ctrl.addEventListener("squeezestart", onSqueeze);
      this.scene.add(ctrl);
      this.xrControllers.push({ ctrl, ray, onSelect, onSelectEnd, onSqueeze });
    }
    this._drawXrHud(true);
  }

  _roundRectPath(ctx, x, y, w, h, r) {
    const rad = Math.min(r, w / 2, h / 2);
    ctx.beginPath();
    ctx.moveTo(x + rad, y);
    ctx.lineTo(x + w - rad, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + rad);
    ctx.lineTo(x + w, y + h - rad);
    ctx.quadraticCurveTo(x + w, y + h, x + w - rad, y + h);
    ctx.lineTo(x + rad, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - rad);
    ctx.lineTo(x, y + rad);
    ctx.quadraticCurveTo(x, y, x + rad, y);
    ctx.closePath();
  }

  _teardownXrHud() {
    if (this.xrControllers.length) {
      for (const entry of this.xrControllers) {
        entry.ctrl.removeEventListener("selectstart", entry.onSelect);
        entry.ctrl.removeEventListener("selectend", entry.onSelectEnd);
        entry.ctrl.removeEventListener("squeezestart", entry.onSqueeze);
        entry.ctrl.remove(entry.ray);
        entry.ray.geometry.dispose();
        entry.ray.material.dispose();
        this.scene.remove(entry.ctrl);
      }
      this.xrControllers = [];
    }
    if (this.xrHud) {
      this.scene.remove(this.xrHud.group);
      this.xrHud.mesh.geometry.dispose();
      this.xrHud.mesh.material.dispose();
      this.xrHud.texture.dispose();
      this.xrHud = null;
    }
    this._xrScrubCtrl = null;
    this._xrScrubRatio = null;
    this._xrVolCtrl = null;
    this._xrDragCtrl = null;
    this._xrDragActive = false;
    this._xrBifCache.clear();
    this._xrBifLastGoodImg = null;
    this._xrBifInFlight = false;
    this._xrLogoCache.clear();
    this.xrZoomFactor = 1.0;
    this.xrDomeYaw = 0;
    this.xrDomePitch = 0;
    if (this.xrDomeGroup) this.xrDomeGroup.rotation.set(0, 0, 0, "YXZ");
    this._xrPrevButtons = {};
  }

  _positionXrHudInFront() {
    if (!this.xrHud) return;
    const xrCam = this.renderer.xr.getCamera(this.camera);
    const forward = new THREE.Vector3(0, 0, -1).applyQuaternion(xrCam.quaternion).normalize();
    const up = new THREE.Vector3(0, 1, 0).applyQuaternion(xrCam.quaternion).normalize();
    const pos = xrCam.position
      .clone()
      .addScaledVector(forward, 4.4)
      .addScaledVector(up, 0.25);
    this.xrHud.group.position.copy(pos);
    this.xrHud.group.quaternion.copy(xrCam.quaternion);
  }

  _showXrHud(reposition = false) {
    if (!this.xrHud) return;
    if (reposition) this._positionXrHudInFront();
    this.xrHud.group.visible = true;
    this.xrHud.visibleUntil = performance.now() + 6500;
    this.xrHud.lastDrawMs = 0;
    this._drawXrHud(true);
  }

  _getControllerAimAngles(ctrl) {
    const m = this.xrHud.tempMatrix;
    m.identity().extractRotation(ctrl.matrixWorld);
    const dir = new THREE.Vector3(0, 0, -1).applyMatrix4(m).normalize();
    return {
      yaw: Math.atan2(-dir.x, -dir.z),
      pitch: Math.asin(Math.max(-1, Math.min(1, dir.y))),
    };
  }

  _hitTestXrController(ctrl, lockedMode = null) {
    if (!this.xrHud || !this.xrHud.group.visible) return null;
    const { raycaster, tempMatrix, mesh, canvas, buttons, seekRect, volRect } = this.xrHud;
    tempMatrix.identity().extractRotation(ctrl.matrixWorld);
    raycaster.ray.origin.setFromMatrixPosition(ctrl.matrixWorld);
    raycaster.ray.direction.set(0, 0, -1).applyMatrix4(tempMatrix);
    const hits = raycaster.intersectObject(mesh, false);
    if (!hits.length || !hits[0].uv) return null;
    const cx = hits[0].uv.x * canvas.width;
    const cy = (1 - hits[0].uv.y) * canvas.height;
    if (lockedMode === "seek") {
      const ratio = Math.max(0, Math.min(1, (cx - seekRect.x) / seekRect.w));
      return { type: "seek", id: "seek", ratio };
    }
    if (lockedMode === "volume") {
      const ratio = Math.max(0, Math.min(1, (cx - volRect.x) / volRect.w));
      return { type: "volume", id: "volume", ratio };
    }
    if (cy < this.xrHud.panelY) return null;
    if (cx >= seekRect.x && cx <= seekRect.x + seekRect.w && cy >= seekRect.y && cy <= seekRect.y + seekRect.h) {
      const ratio = Math.max(0, Math.min(1, (cx - seekRect.x) / seekRect.w));
      return { type: "seek", id: "seek", ratio };
    }
    if (cx >= volRect.x && cx <= volRect.x + volRect.w && cy >= volRect.y && cy <= volRect.y + volRect.h) {
      const ratio = Math.max(0, Math.min(1, (cx - volRect.x) / volRect.w));
      return { type: "volume", id: "volume", ratio };
    }
    for (const b of buttons) {
      if (cx >= b.x && cx <= b.x + b.w && cy >= b.y && cy <= b.y + b.h) {
        return { type: "button", id: b.id };
      }
    }
    return { type: "panel", id: null };
  }

  _onXrSelect(ctrl) {
    if (!this.xrHud) return;
    if (this.xrHud.group.visible) {
      const hit = this._hitTestXrController(ctrl);
      if (hit) {
        if (hit.type === "seek") {
          this._xrScrubCtrl = ctrl;
          this._xrScrubRatio = hit.ratio;
          this._showXrHud(false);
          return;
        }
        if (hit.type === "volume") {
          this._xrVolCtrl = ctrl;
          this.player.muted(hit.ratio <= 0.01);
          this.player.volume(hit.ratio);
          this._showXrHud(false);
          return;
        }
        if (hit.type === "button") {
          switch (hit.id) {
            case "fav":
              if (this.callbacks?.toggleFavorite) {
                Promise.resolve(this.callbacks.toggleFavorite()).then(() => this._drawXrHud(true));
              }
              break;
            case "mute":
              this.player.muted(!this.player.muted());
              break;
            case "recenter":
              this._setXrZoom(1.0);
              this.xrDomeYaw = 0;
              this.xrDomePitch = 0;
              if (this.xrDomeGroup) this.xrDomeGroup.rotation.set(0, 0, 0, "YXZ");
              this._positionXrHudInFront();
              break;
            case "exit":
              if (this.xrSession) this.xrSession.end().catch(() => {});
              return;
          }
          this._showXrHud(false);
          return;
        }
        // Clicked panel background: keep HUD open and extend timeout
        this._showXrHud(false);
        return;
      }
    }

    // Quick Trigger toggles HUD on release; Long/dragged Trigger rotates VR camera angle
    const aim = this._getControllerAimAngles(ctrl);
    this._xrDragCtrl = ctrl;
    this._xrDragActive = false;
    this._xrDragStartTime = performance.now();
    this._xrDragStartYaw = aim.yaw;
    this._xrDragStartPitch = aim.pitch;
    this._xrDragBaseYaw = this.xrDomeYaw;
    this._xrDragBasePitch = this.xrDomePitch;
  }

  _setXrZoom(nextFactor) {
    this.xrZoomFactor = Math.max(0.25, Math.min(1.75, nextFactor));
    const zOffset = 50 - 50 / this.xrZoomFactor;
    if (this.xrLeftMesh) this.xrLeftMesh.position.z = zOffset;
    if (this.xrRightMesh) this.xrRightMesh.position.z = zOffset;
  }

  _getXrBifImage(url) {
    if (!url) return null;
    const cached = this._xrBifCache.get(url);
    if (cached) {
      if (cached.complete && cached.naturalWidth > 0) {
        this._xrBifLastGoodImg = cached;
        return cached;
      }
      return this._xrBifLastGoodImg;
    }
    const now = performance.now();
    // Light 50ms spacing for smooth BIF scrubbing without flickering blank
    if (now - this._xrBifLastFetchMs < 50) {
      return this._xrBifLastGoodImg;
    }
    this._xrBifLastFetchMs = now;
    const img = new Image();
    img.decoding = "async";
    img.onload = () => {
      this._xrBifLastGoodImg = img;
      if (this.xrHud && this.xrHud.group.visible) this._drawXrHud(true);
    };
    img.src = url;
    this._xrBifCache.set(url, img);
    if (this._xrBifCache.size > 48) {
      const oldest = this._xrBifCache.keys().next().value;
      this._xrBifCache.delete(oldest);
    }
    return this._xrBifLastGoodImg;
  }

  _getXrLogoImage(url) {
    if (!url) return null;
    const cached = this._xrLogoCache.get(url);
    if (cached) {
      return cached.ok && cached.img.complete && cached.img.naturalWidth > 0 ? cached.img : null;
    }
    const img = new Image();
    img.decoding = "async";
    const entry = { img, ok: false };
    img.onload = () => {
      entry.ok = true;
      if (this.xrHud && this.xrHud.group.visible) this._drawXrHud(true);
    };
    img.onerror = () => {
      entry.ok = false;
    };
    img.src = url;
    this._xrLogoCache.set(url, entry);
    if (this._xrLogoCache.size > 16) {
      const oldest = this._xrLogoCache.keys().next().value;
      this._xrLogoCache.delete(oldest);
    }
    return null;
  }

  _drawXrHud(force = false) {
    if (!this.xrHud || !this.xrHud.group.visible) return;
    const now = performance.now();
    const minInterval = force ? 33 : 200;
    if (now - this.xrHud.lastDrawMs < minInterval) return;
    this.xrHud.lastDrawMs = now;

    const { ctx, canvas, texture, panelY, buttons, seekRect, volRect, hoveredId, hoverSeekRatio, hoverVolRatio } = this.xrHud;
    const W = canvas.width;
    const H = canvas.height;
    const panelH = H - panelY;

    ctx.clearRect(0, 0, W, H);
    ctx.fillStyle = "rgba(24, 25, 31, 0.92)";
    ctx.strokeStyle = "rgba(255, 255, 255, 0.12)";
    ctx.lineWidth = 2;
    this._roundRectPath(ctx, 8, panelY + 8, W - 16, panelH - 16, 30);
    ctx.fill();
    ctx.stroke();

    // Top-left Emby/Jellyfin Movie or Collection Logo (subtle, aspect-preserved)
    const logoUrl = (this.callbacks?.getLogoUrl && this.callbacks.getLogoUrl()) || "";
    const logoImg = this._getXrLogoImage(logoUrl);
    if (logoImg) {
      const maxLogoW = 240;
      const maxLogoH = 44;
      const scale = Math.min(maxLogoW / logoImg.naturalWidth, maxLogoH / logoImg.naturalHeight);
      const lw = Math.max(1, Math.round(logoImg.naturalWidth * scale));
      const lh = Math.max(1, Math.round(logoImg.naturalHeight * scale));
      ctx.drawImage(logoImg, 36, panelY + 20 + Math.round((maxLogoH - lh) / 2), lw, lh);
    }

    // Center hero: Movie Title + Actors below title
    const rawTitle = (this.callbacks?.getTitle && this.callbacks.getTitle()) || "";
    const title = rawTitle.length > 46 ? `${rawTitle.slice(0, 43)}…` : rawTitle;
    const actorsList = (this.callbacks?.getActors && this.callbacks.getActors()) || [];
    const actorsRaw = actorsList.slice(0, 5).join(", ");
    const actorsText = actorsRaw.length > 56 ? `${actorsRaw.slice(0, 53)}…` : actorsRaw;

    if (title) {
      ctx.fillStyle = "rgba(242, 245, 252, 0.96)";
      ctx.font = "600 26px system-ui, -apple-system, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(title, W / 2, actorsText ? panelY + 86 : panelY + 104);
    }
    if (actorsText) {
      ctx.fillStyle = "rgba(186, 194, 214, 0.82)";
      ctx.font = "400 18px system-ui, -apple-system, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(actorsText, W / 2, panelY + 120);
    }

    const cur = this.player.currentTime() || 0;
    const dur = this.player.duration() || 0;
    const pct = this._xrScrubRatio !== null ? this._xrScrubRatio : dur > 0 ? Math.max(0, Math.min(1, cur / dur)) : 0;
    const isFav = Boolean(this.callbacks?.isFavorite && this.callbacks.isFavorite());
    const muted = Boolean(this.player.muted() || (this.player.volume() || 0) <= 0.01);

    // Draw clean vector icons on the left & right (hover pill only, no heavy outlines)
    for (const b of buttons) {
      const hovered = hoveredId === b.id;
      const cx = b.x + b.w / 2;
      const cy = b.y + b.h / 2;
      if (hovered) {
        ctx.fillStyle = b.danger ? "rgba(224, 72, 72, 0.35)" : "rgba(255, 255, 255, 0.14)";
        this._roundRectPath(ctx, b.x, b.y, b.w, b.h, 18);
        ctx.fill();
      }

      ctx.save();
      ctx.strokeStyle = b.danger && hovered ? "#ff7b7b" : "#dce1ec";
      ctx.fillStyle = b.danger && hovered ? "#ff7b7b" : "#dce1ec";
      ctx.lineWidth = 3.5;
      ctx.lineCap = "round";
      ctx.lineJoin = "round";

      if (b.id === "mute") {
        // Speaker cone
        ctx.beginPath();
        ctx.moveTo(cx - 16, cy - 7);
        ctx.lineTo(cx - 7, cy - 7);
        ctx.lineTo(cx + 4, cy - 16);
        ctx.lineTo(cx + 4, cy + 16);
        ctx.lineTo(cx - 7, cy + 7);
        ctx.lineTo(cx - 16, cy + 7);
        ctx.closePath();
        ctx.fill();
        if (muted) {
          ctx.beginPath();
          ctx.moveTo(cx + 10, cy - 7);
          ctx.lineTo(cx + 22, cy + 7);
          ctx.moveTo(cx + 22, cy - 7);
          ctx.lineTo(cx + 10, cy + 7);
          ctx.stroke();
        } else {
          ctx.beginPath();
          ctx.arc(cx + 6, cy, 8, -0.7, 0.7);
          ctx.stroke();
          ctx.beginPath();
          ctx.arc(cx + 6, cy, 15, -0.75, 0.75);
          ctx.stroke();
        }
      } else if (b.id === "recenter") {
        // Clean recenter crosshair target
        ctx.beginPath();
        ctx.arc(cx, cy, 14, 0, Math.PI * 2);
        ctx.stroke();
        ctx.beginPath();
        ctx.arc(cx, cy, 4, 0, Math.PI * 2);
        ctx.fill();
        ctx.beginPath();
        ctx.moveTo(cx, cy - 21);
        ctx.lineTo(cx, cy - 11);
        ctx.moveTo(cx, cy + 11);
        ctx.lineTo(cx, cy + 21);
        ctx.moveTo(cx - 21, cy);
        ctx.lineTo(cx - 11, cy);
        ctx.moveTo(cx + 11, cy);
        ctx.lineTo(cx + 21, cy);
        ctx.stroke();
      } else if (b.id === "fav") {
        // 5-point star: hollow when unfavorited, solid amber when favorited
        const outerR = 18;
        const innerR = 8;
        ctx.beginPath();
        for (let k = 0; k < 10; k++) {
          const rad = k % 2 === 0 ? outerR : innerR;
          const ang = -Math.PI / 2 + (k * Math.PI) / 5;
          const px = cx + Math.cos(ang) * rad;
          const py = cy + Math.sin(ang) * rad;
          if (k === 0) ctx.moveTo(px, py);
          else ctx.lineTo(px, py);
        }
        ctx.closePath();
        if (isFav) {
          ctx.fillStyle = "#ffae00";
          ctx.strokeStyle = "#ffae00";
          ctx.fill();
          ctx.stroke();
        } else {
          ctx.strokeStyle = hovered ? "#ffae00" : "#dce1ec";
          ctx.stroke();
        }
      } else if (b.id === "exit") {
        // Clean X icon to exit back to browser
        ctx.lineWidth = 4.5;
        ctx.beginPath();
        ctx.moveTo(cx - 13, cy - 13);
        ctx.lineTo(cx + 13, cy + 13);
        ctx.moveTo(cx + 13, cy - 13);
        ctx.lineTo(cx - 13, cy + 13);
        ctx.stroke();
      }
      ctx.restore();
    }

    // Inline Volume slider bar (next to speaker icon, with hover cursor line)
    const volLevel = muted ? 0 : Math.max(0, Math.min(1, Number(this.player.volume()) || 0));
    const vBarY = volRect.y + volRect.h / 2 - 4;
    const vBarH = 8;
    ctx.fillStyle = hoveredId === "volume" ? "rgba(255, 255, 255, 0.32)" : "rgba(255, 255, 255, 0.20)";
    this._roundRectPath(ctx, volRect.x, vBarY, volRect.w, vBarH, 4);
    ctx.fill();

    ctx.fillStyle = hoveredId === "volume" ? "#ffd15c" : "#f0a538";
    this._roundRectPath(ctx, volRect.x, vBarY, Math.max(8, volRect.w * volLevel), vBarH, 4);
    ctx.fill();

    if (hoverVolRatio !== null) {
      const vx = volRect.x + volRect.w * hoverVolRatio;
      ctx.fillStyle = "rgba(255, 255, 255, 0.95)";
      ctx.fillRect(vx - 1.5, vBarY - 8, 3, vBarH + 16);

      const pillW = 58;
      const pillX = Math.max(volRect.x, Math.min(volRect.x + volRect.w - pillW, vx - pillW / 2));
      ctx.fillStyle = "#f0a538";
      this._roundRectPath(ctx, pillX, vBarY - 32, pillW, 22, 7);
      ctx.fill();
      ctx.fillStyle = "#111218";
      ctx.font = "700 14px system-ui, -apple-system, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(`${Math.round(hoverVolRatio * 100)}%`, pillX + pillW / 2, vBarY - 21);
    }

    ctx.fillStyle = "#ffffff";
    ctx.beginPath();
    ctx.arc(volRect.x + volRect.w * volLevel, vBarY + vBarH / 2, 9, 0, Math.PI * 2);
    ctx.fill();

    // Bottom Timeline row: current time (left) — sleek amber bar with white dot — duration (right)
    const barY = seekRect.y + seekRect.h / 2 - 4;
    const barH = 8;
    ctx.fillStyle = "rgba(205, 210, 224, 0.78)";
    ctx.font = "500 20px ui-monospace, SFMono-Regular, system-ui, sans-serif";
    ctx.textBaseline = "middle";
    ctx.textAlign = "left";
    ctx.fillText(this._formatXrTime(cur), 38, barY + barH / 2);
    ctx.textAlign = "right";
    ctx.fillText(this._formatXrTime(dur), W - 38, barY + barH / 2);

    ctx.fillStyle = hoveredId === "seek" ? "rgba(255, 255, 255, 0.30)" : "rgba(255, 255, 255, 0.18)";
    this._roundRectPath(ctx, seekRect.x, barY, seekRect.w, barH, 4);
    ctx.fill();

    ctx.fillStyle = hoveredId === "seek" ? "#ffd15c" : "#f0a538";
    this._roundRectPath(ctx, seekRect.x, barY, Math.max(8, seekRect.w * pct), barH, 4);
    ctx.fill();

    // Hover seek cursor line + floating BIF thumbnail (when available) + timestamp pill
    if (hoverSeekRatio !== null && dur > 0) {
      const hoverSec = hoverSeekRatio * dur;
      const hx = seekRect.x + seekRect.w * hoverSeekRatio;
      ctx.fillStyle = "rgba(255, 255, 255, 0.95)";
      ctx.fillRect(hx - 1.5, barY - 8, 3, barH + 16);

      const previewLabel = this._formatXrTime(hoverSec);
      const bifUrl = this.callbacks?.getBifFrameUrl ? this.callbacks.getBifFrameUrl(hoverSec) : null;
      const bifImg = this._getXrBifImage(bifUrl);

      if (bifImg) {
        const boxW = 264;
        const boxH = 166;
        const boxX = Math.max(12, Math.min(W - boxW - 12, hx - boxW / 2));
        const boxY = 6;
        ctx.fillStyle = "rgba(18, 19, 25, 0.96)";
        ctx.strokeStyle = "#f0a538";
        ctx.lineWidth = 3;
        this._roundRectPath(ctx, boxX, boxY, boxW, boxH, 16);
        ctx.fill();
        ctx.stroke();

        const iw = bifImg.naturalWidth;
        const ih = bifImg.naturalHeight;
        let sx = 0, sy = 0, sw = iw, sh = ih;
        if (this.projection.endsWith("_SBS") || this.projection === "FLAT_CROP") {
          sw = iw * 0.5;
        } else if (this.projection.endsWith("_TB")) {
          sh = ih * 0.5;
        }
        ctx.save();
        this._roundRectPath(ctx, boxX + 6, boxY + 6, boxW - 12, 128, 10);
        ctx.clip();
        ctx.drawImage(bifImg, sx, sy, sw, sh, boxX + 6, boxY + 6, boxW - 12, 128);
        ctx.restore();

        ctx.fillStyle = "#ffffff";
        ctx.font = "700 19px system-ui, -apple-system, sans-serif";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(previewLabel, boxX + boxW / 2, boxY + 150);
      } else {
        const pillW = 86;
        const pillX = Math.max(seekRect.x, Math.min(seekRect.x + seekRect.w - pillW, hx - pillW / 2));
        ctx.fillStyle = "#f0a538";
        this._roundRectPath(ctx, pillX, barY - 34, pillW, 24, 8);
        ctx.fill();
        ctx.fillStyle = "#111218";
        ctx.font = "700 16px system-ui, -apple-system, sans-serif";
        ctx.textAlign = "center";
        ctx.textBaseline = "middle";
        ctx.fillText(previewLabel, pillX + pillW / 2, barY - 22);
      }
    }

    // Crisp white seek knob
    ctx.fillStyle = "#ffffff";
    ctx.beginPath();
    ctx.arc(seekRect.x + seekRect.w * pct, barY + barH / 2, 11, 0, Math.PI * 2);
    ctx.fill();

    ctx.textBaseline = "alphabetic";
    texture.needsUpdate = true;
  }

  _updateXrControllersAndHud() {
    if (!this.xrActive || !this.xrHud) return;
    const now = performance.now();

    // Auto-hide HUD after inactivity (pause timer while scrubbing)
    if (this._xrScrubCtrl) {
      this.xrHud.visibleUntil = now + 6500;
    } else if (this.xrHud.group.visible && now > this.xrHud.visibleUntil) {
      this.xrHud.group.visible = false;
    }

    // Manual Long-Trigger drag camera angle rotation (yaw + pitch)
    if (this._xrDragCtrl) {
      const aim = this._getControllerAimAngles(this._xrDragCtrl);
      let dyaw = aim.yaw - this._xrDragStartYaw;
      if (dyaw > Math.PI) dyaw -= Math.PI * 2;
      if (dyaw < -Math.PI) dyaw += Math.PI * 2;
      const dpitch = aim.pitch - this._xrDragStartPitch;
      if (!this._xrDragActive && (now - this._xrDragStartTime > 220 || Math.hypot(dyaw, dpitch) > 0.06)) {
        this._xrDragActive = true;
        this._xrDragStartYaw = aim.yaw;
        this._xrDragStartPitch = aim.pitch;
        this._xrDragBaseYaw = this.xrDomeYaw;
        this._xrDragBasePitch = this.xrDomePitch;
      } else if (this._xrDragActive) {
        this.xrDomeYaw = this._xrDragBaseYaw + dyaw * 1.4;
        this.xrDomePitch = Math.max(-1.15, Math.min(1.15, this._xrDragBasePitch + dpitch * 1.4));
        this.xrDomeGroup.rotation.set(this.xrDomePitch, this.xrDomeYaw, 0, "YXZ");
      }
    }

    // Show laser rays only when HUD is visible, track hover & live trigger-drag scrubbing/volume
    let nextHover = null;
    let nextSeekRatio = null;
    let nextVolRatio = null;
    const quantize = (r) => Math.round(r * 300) / 300;
    for (const entry of this.xrControllers) {
      entry.ray.visible = this.xrHud.group.visible;
      if (this.xrHud.group.visible) {
        const isScrubbingThis = this._xrScrubCtrl === entry.ctrl;
        const isVolDraggingThis = this._xrVolCtrl === entry.ctrl;
        const locked = isScrubbingThis ? "seek" : isVolDraggingThis ? "volume" : null;
        const hit = this._hitTestXrController(entry.ctrl, locked);
        if (isScrubbingThis && hit) {
          this._xrScrubRatio = hit.ratio;
          nextSeekRatio = quantize(hit.ratio);
          nextHover = "seek";
        } else if (isVolDraggingThis && hit) {
          this.player.muted(hit.ratio <= 0.01);
          this.player.volume(hit.ratio);
          nextVolRatio = quantize(hit.ratio);
          nextHover = "volume";
        } else if (hit && hit.id && !nextHover) {
          nextHover = hit.id;
          if (hit.type === "seek") nextSeekRatio = quantize(hit.ratio);
          if (hit.type === "volume") nextVolRatio = quantize(hit.ratio);
        }
      }
    }
    if (nextHover || this._xrScrubCtrl || this._xrVolCtrl) {
      this.xrHud.visibleUntil = now + 6500;
    }
    const hoverChanged =
      nextHover !== this.xrHud.hoveredId ||
      nextSeekRatio !== this.xrHud.hoverSeekRatio ||
      nextVolRatio !== this.xrHud.hoverVolRatio;
    this.xrHud.hoveredId = nextHover;
    this.xrHud.hoverSeekRatio = nextSeekRatio;
    this.xrHud.hoverVolRatio = nextVolRatio;
    if (this.xrHud.group.visible) {
      this._drawXrHud(hoverChanged || Boolean(this._xrVolCtrl));
    }

    // Poll Quest / WebXR controller buttons & thumbstick (A/X play-pause, B/Y exit VR, stick X seek, stick Y zoom)
    if (!this.xrSession || !this.xrSession.inputSources) return;
    for (let i = 0; i < this.xrSession.inputSources.length; i++) {
      const gp = this.xrSession.inputSources[i]?.gamepad;
      if (!gp) continue;
      const pressed = (idx) => {
        const key = `${i}:${idx}`;
        const down = Boolean(gp.buttons?.[idx]?.pressed);
        const prev = Boolean(this._xrPrevButtons[key]);
        this._xrPrevButtons[key] = down;
        return down && !prev;
      };
      // Button 4 = A/X (Play/Pause), Button 5 = B/Y (Exit VR)
      if (pressed(4)) {
        this.player.paused() ? this.player.play().catch(() => {}) : this.player.pause();
        this._showXrHud(false);
      }
      if (pressed(5)) {
        this.xrSession.end().catch(() => {});
        return;
      }
      // Dominant-axis thumbstick lock: left/right skips ±10s (silent, no HUD pop-up), up/down zooms smoothly
      const rawX = Math.abs(gp.axes?.[2] || 0) >= Math.abs(gp.axes?.[0] || 0) ? gp.axes?.[2] || 0 : gp.axes?.[0] || 0;
      const rawY = Math.abs(gp.axes?.[3] || 0) >= Math.abs(gp.axes?.[1] || 0) ? gp.axes?.[3] || 0 : gp.axes?.[1] || 0;
      const absX = Math.abs(rawX);
      const absY = Math.abs(rawY);

      if (absX > 0.65 && absX > absY * 1.5 && now > this._xrStickCooldown) {
        this._xrStickCooldown = now + 450;
        const delta = rawX > 0 ? 10 : -10;
        const dur = this.player.duration();
        const maxT = Number.isFinite(dur) ? dur : Infinity;
        this.player.currentTime(Math.max(0, Math.min(maxT, (this.player.currentTime() || 0) + delta)));
        if (this.xrHud.group.visible) this._drawXrHud(true);
      } else if (absY > 0.35 && absY > absX * 1.5) {
        this._setXrZoom(this.xrZoomFactor - rawY * 0.004);
        if (this.xrHud.group.visible) this._drawXrHud(true);
      }
    }
  }

  _bindCanvasPointerEvents() {
    const c = this.canvas;
    const activePointers = new Map();
    let pinchStartDist = 0;
    let pinchStartFov = 75;

    c.addEventListener("pointerdown", (e) => {
      if (e.pointerType === "mouse" && e.button !== 0) return;
      activePointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
      try {
        c.setPointerCapture(e.pointerId);
      } catch (_) {}

      if (activePointers.size === 2) {
        const pts = [...activePointers.values()];
        pinchStartDist = Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y);
        pinchStartFov = this.fov;
        this.isDragging = false;
        this.dragMoved = true;
        return;
      }

      this.isDragging = true;
      this.dragMoved = false;
      this.startX = e.clientX;
      this.startY = e.clientY;
      this.startLon = this.lon;
      this.startLat = this.lat;
    });

    c.addEventListener("pointermove", (e) => {
      if (activePointers.has(e.pointerId)) {
        activePointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
      }

      // Two-finger pinch zoom on mobile touchscreens
      if (activePointers.size === 2 && pinchStartDist > 0) {
        const pts = [...activePointers.values()];
        const dist = Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y);
        const delta = pinchStartDist - dist;
        this.fov = Math.max(25, Math.min(115, pinchStartFov + delta * 0.12));
        this.camera.fov = this.fov;
        this.camera.updateProjectionMatrix();
        this.cameraDirty = true;
        return;
      }

      if (!this.isDragging) return;
      const dx = e.clientX - this.startX;
      const dy = e.clientY - this.startY;
      if (Math.abs(dx) > 4 || Math.abs(dy) > 4) this.dragMoved = true;
      if (this.projection === "FLAT_CROP") return;

      const baseSens = Number(this.profile?.dragSensitivity) || 0.22;
      const invert = this.profile?.invertDrag ? -1 : 1;
      const touchScale = e.pointerType === "touch" ? 0.65 : 1.0;
      const sens = baseSens * touchScale * (this.fov / 75) * invert;
      this.lon = this.startLon - dx * sens;
      this.lat = Math.max(-88, Math.min(88, this.startLat + dy * sens));
      this.cameraDirty = true;
      if (this.dragMoved && this._hideTouchOverlay) {
        this._hideTouchOverlay();
      }
    });

    const endPointer = (e, cancelled = false) => {
      activePointers.delete(e.pointerId);
      try {
        c.releasePointerCapture(e.pointerId);
      } catch (_) {}
      if (activePointers.size < 2) {
        pinchStartDist = 0;
      }
      if (!this.isDragging) return;
      this.isDragging = false;
      if (!cancelled && !this.dragMoved) {
        const isMobileUi = window.matchMedia("(hover: none), (pointer: coarse), (max-width: 900px)").matches;
        if (e.pointerType === "touch" || isMobileUi) {
          if (this._toggleTouchOverlay) this._toggleTouchOverlay();
        } else {
          this.player.paused() ? this.player.play() : this.player.pause();
        }
      }
      this.player.userActive(true);
    };

    c.addEventListener("pointerup", (e) => endPointer(e, false));
    c.addEventListener("pointercancel", (e) => endPointer(e, true));
    // Stop touchstart/touchend/click from bubbling to Video.js 7.21.1's built-in tap/pause handler
    c.addEventListener("touchstart", (e) => e.stopPropagation(), { passive: true });
    c.addEventListener("touchend", (e) => e.stopPropagation(), { passive: true });
    c.addEventListener(
      "click",
      (e) => {
        e.preventDefault();
        e.stopPropagation();
      },
      true
    );

    c.addEventListener("dblclick", () => {
      this.player.isFullscreen() ? this.player.exitFullscreen() : this.player.requestFullscreen();
    });

    c.addEventListener(
      "wheel",
      (e) => {
        e.preventDefault();
        this.fov = Math.max(25, Math.min(115, this.fov + e.deltaY * 0.04));
        this.camera.fov = this.fov;
        this.camera.updateProjectionMatrix();
        this.cameraDirty = true;
      },
      { passive: false }
    );
  }

  _bindInteractions() {
    window.addEventListener("resize", () => this.resize());
    this.player.on("fullscreenchange", () => setTimeout(() => this.resize(), 60));
    this.player.on("seeked", () => this.copyFrame());
    this.player.on("loadedmetadata", () => {
      if (this._lastGeometryRaw !== this._useDirectRaw()) {
        this.updateGeometry(false);
      }
    });
    this.player.on("loadeddata", () => {
      this.copyFrame();
      this.startVideoFrameLoop();
    });
    this._initTouchOverlay();
  }

  _initTouchOverlay() {
    const host = this.player.el();
    if (!host) return;

    const overlay = document.createElement("div");
    overlay.className = "vr-touch-overlay";
    overlay.setAttribute("role", "group");
    overlay.setAttribute("aria-label", "Playback controls");
    overlay.setAttribute("aria-hidden", "true");
    overlay.inert = true;

    const makeBtn = (className, label, svgHtml) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = `vr-touch-btn ${className}`;
      btn.setAttribute("aria-label", label);
      btn.innerHTML = svgHtml;
      return btn;
    };

    const backBtn = makeBtn(
      "vr-touch-skip",
      "Rewind 10 seconds",
      '<svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M11 17l-5-5 5-5"/><path d="M18 17l-5-5 5-5"/></svg><span>10</span>'
    );
    const playPauseBtn = makeBtn("vr-touch-play", "Play or pause", "");
    const fwdBtn = makeBtn(
      "vr-touch-skip",
      "Forward 10 seconds",
      '<span>10</span><svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 17l5-5-5-5"/><path d="M13 17l5-5-5-5"/></svg>'
    );

    const syncPlayIcon = () => {
      const paused = this.player.paused();
      playPauseBtn.setAttribute("aria-label", paused ? "Play" : "Pause");
      playPauseBtn.innerHTML = paused
        ? '<svg viewBox="0 0 24 24" width="32" height="32" fill="currentColor" aria-hidden="true"><polygon points="6,4 20,12 6,20"/></svg>'
        : '<svg viewBox="0 0 24 24" width="32" height="32" fill="currentColor" aria-hidden="true"><rect x="6" y="4" width="4" height="16" rx="1"/><rect x="14" y="4" width="4" height="16" rx="1"/></svg>';
    };

    let hideTimer = null;
    const hide = () => {
      clearTimeout(hideTimer);
      hideTimer = null;
      if (overlay.contains(document.activeElement)) {
        document.activeElement.blur();
      }
      overlay.inert = true;
      overlay.classList.remove("visible");
      overlay.setAttribute("aria-hidden", "true");
    };
    const show = () => {
      syncPlayIcon();
      overlay.inert = false;
      overlay.setAttribute("aria-hidden", "false");
      overlay.classList.add("visible");
      clearTimeout(hideTimer);
      hideTimer = setTimeout(hide, 3500);
    };
    const toggle = () => {
      if (overlay.classList.contains("visible")) {
        hide();
      } else {
        show();
      }
    };

    this._hideTouchOverlay = hide;
    this._toggleTouchOverlay = toggle;

    // Prevent clicks on overlay buttons from bubbling to canvas/Video.js
    overlay.addEventListener("pointerdown", (e) => e.stopPropagation());
    overlay.addEventListener("click", (e) => e.stopPropagation());

    backBtn.addEventListener("click", () => {
      const target = Math.max(0, (this.player.currentTime() || 0) - 10);
      this.player.currentTime(target);
      show();
    });
    playPauseBtn.addEventListener("click", () => {
      if (this.player.paused()) {
        this.player.play().catch(() => {});
      } else {
        this.player.pause();
      }
      show();
    });
    fwdBtn.addEventListener("click", () => {
      const dur = this.player.duration();
      const maxT = Number.isFinite(dur) ? dur : Infinity;
      const target = Math.min(maxT, (this.player.currentTime() || 0) + 10);
      this.player.currentTime(target);
      show();
    });

    this.player.on("play", syncPlayIcon);
    this.player.on("pause", syncPlayIcon);
    syncPlayIcon();

    overlay.appendChild(backBtn);
    overlay.appendChild(playPauseBtn);
    overlay.appendChild(fwdBtn);
    host.appendChild(overlay);
  }

  _pollGamepad() {
    if (!navigator.getGamepads) return;
    const pads = navigator.getGamepads();
    let gp = null;
    for (let i = 0; i < pads.length; i++) {
      if (pads[i] && pads[i].connected) {
        gp = pads[i];
        break;
      }
    }
    if (!gp) return;

    const deadzone = 0.16;
    const ax0 = Math.abs(gp.axes[0] || 0) > deadzone ? gp.axes[0] : 0;
    const ax1 = Math.abs(gp.axes[1] || 0) > deadzone ? gp.axes[1] : 0;
    const ax2 = Math.abs(gp.axes[2] || 0) > deadzone ? gp.axes[2] : 0;
    const ax3 = Math.abs(gp.axes[3] || 0) > deadzone ? gp.axes[3] : 0;
    const panX = ax0 || ax2;
    const panY = ax1 || ax3;
    if (panX !== 0 || panY !== 0) {
      this.lon += panX * 2.2;
      this.lat = Math.max(-88, Math.min(88, this.lat - panY * 2.2));
      this.cameraDirty = true;
    }

    // L2 (6) zoom out, R2 (7) zoom in
    const l2 = gp.buttons[6]?.value || 0;
    const r2 = gp.buttons[7]?.value || 0;
    if (l2 > 0.1 || r2 > 0.1) {
      this.fov = Math.max(25, Math.min(115, this.fov + (l2 - r2) * 1.4));
      this.camera.fov = this.fov;
      this.camera.updateProjectionMatrix();
      this.cameraDirty = true;
    }

    const pressed = (idx) => {
      const now = Boolean(gp.buttons[idx]?.pressed);
      const prev = Boolean(this._prevGpButtons[idx]);
      this._prevGpButtons[idx] = now;
      return now && !prev;
    };

    if (pressed(0)) this.player.paused() ? this.player.play().catch(() => {}) : this.player.pause();
    if (pressed(1)) { this.recenter(); this.showToast("Camera Recentered"); }
    if (pressed(14)) this.player.currentTime(Math.max(0, this.player.currentTime() - 10));
    if (pressed(15)) this.player.currentTime(Math.min(this.player.duration() || Infinity, this.player.currentTime() + 10));
    if (pressed(12)) this.player.volume(Math.min(1, this.player.volume() + 0.05));
    if (pressed(13)) this.player.volume(Math.max(0, this.player.volume() - 0.05));
  }

  _startLoop() {
    const renderStep = () => {
      if (this.xrActive) {
        this.copyFrame();
        this._updateXrControllersAndHud();
        this.renderer.render(this.scene, this.camera);
        return;
      }

      if (this.projection === "FLAT" && !this.xrActive) return;

      if (this.projection !== "FLAT_CROP") {
        if (this.keysPressed.a) { this.lon -= 1.5; this.cameraDirty = true; }
        if (this.keysPressed.d) { this.lon += 1.5; this.cameraDirty = true; }
        if (this.keysPressed.w) { this.lat = Math.min(88, this.lat + 1.5); this.cameraDirty = true; }
        if (this.keysPressed.s) { this.lat = Math.max(-88, this.lat - 1.5); this.cameraDirty = true; }
        this._pollGamepad();

        if (this.projection.startsWith("180") || this.projection.startsWith("FISHEYE_")) {
          const limit = this.projection === "FISHEYE_200_SBS" ? 105 : 98;
          this.lon = Math.max(-limit, Math.min(limit, this.lon));
        }
      }

      const vid = this.getVideoEl();
      if (vid && !("requestVideoFrameCallback" in vid) && !vid.paused) {
        this.copyFrame();
      }

      if (this.cameraDirty) {
        this.compassSvg.style.transform = `rotate(${-this.lon}deg)`;
        const phi = THREE.MathUtils.degToRad(90 - this.lat);
        const theta = THREE.MathUtils.degToRad(this.lon);
        this.camera.lookAt(
          Math.sin(phi) * Math.sin(theta),
          Math.cos(phi),
          -Math.sin(phi) * Math.cos(theta)
        );
      }

      if (this.cameraDirty || this.frameDirty) {
        this.renderer.render(this.scene, this.camera);
        this.cameraDirty = false;
        this.frameDirty = false;
      }
    };

    this.renderer.setAnimationLoop(renderStep);
  }
}
