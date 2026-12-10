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
    this.xrLeftMesh = null;
    this.xrRightMesh = null;
    this.xrActive = false;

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
      depth: false,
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
    if (this.xrActive) return true;
    const wantsRaw = this.profile.uploadMode === "raw" || Number(this.profile.maxEyeRes) === 0;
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
    if (this.projection === "FLAT") return;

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
    const radius = 500;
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

    if (mode === "FLAT_CROP") {
      const geom = new THREE.PlaneBufferGeometry(320, 200, 1, 1);
      geom.translate(0, 0, -220);
      if (isDirectRaw) {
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
    const radius = 500;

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
        this.scene.remove(this[key]);
        this[key].geometry.dispose();
        this[key] = null;
      }
    }
  }

  updateGeometry(announce = false) {
    this._clearMeshes();

    if (this.projection === "FLAT") {
      this.playerEl.classList.remove("vr-active");
      this.canvas.style.display = "none";
      this.compassBtn.style.display = "none";
      if (announce) this.showToast("Mode: Flat 2D (Raw Video)");
      return;
    }

    this.playerEl.classList.add("vr-active");
    this.canvas.style.display = "block";
    this.compassBtn.style.display = this.projection === "FLAT_CROP" ? "none" : "flex";

    if (this.xrActive) {
      // Stereoscopic WebXR: Left mesh on XR layer 1, Right mesh on XR layer 2
      const leftGeom = this._buildProjectionGeometry(this.projection, false, true);
      const rightGeom = this._buildProjectionGeometry(this.projection, true, true);
      this.xrLeftMesh = new THREE.Mesh(leftGeom, this.material);
      this.xrLeftMesh.layers.set(1);
      this.xrRightMesh = new THREE.Mesh(rightGeom, this.material);
      this.xrRightMesh.layers.set(2);
      this.scene.add(this.xrLeftMesh);
      this.scene.add(this.xrRightMesh);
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
      this.scene.add(this.sphereMesh);
    }

    this.copyFrame();
    this.cameraDirty = true;
    this.renderer.render(this.scene, this.camera);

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
        this.copyFrame();
        this.decodedFrames++;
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
      const session = await navigator.xr.requestSession("immersive-vr", {
        optionalFeatures: ["local-floor"],
      });
      this.xrActive = true;
      this.updateGeometry(false);
      await this.renderer.xr.setSession(session);
      session.addEventListener("end", () => {
        this.xrActive = false;
        this.renderer.xr.enabled = false;
        this.updateGeometry(false);
        this.resize();
      });
    } catch (err) {
      this.showToast(`WebXR failed: ${err.message}`);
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
      if (this.projection === "FLAT") return;

      if (this.xrActive) {
        this.copyFrame();
        this.renderer.render(this.scene, this.camera);
        return;
      }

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
