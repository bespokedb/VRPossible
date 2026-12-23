/**
 * Media Library Navigation Drawer (Emby/Jellyfin + Unraid /media + BIF Hover Scrubbing).
 *
 * Uses native <dialog class="Drawer"> with CSS scroll-snap, IntersectionObserver state
 * tracking, and progressive fallbacks for scroll-timeline and scroll-initial-target.
 */

import {
  drawTrickplayFrame,
  formatTime,
  loadTrickplayTile,
  trickplayTileUrl,
} from "./bif-scrub.js";

export class LibraryUI {
  constructor({ onSelectItem }) {
    this.onSelectItem = onSelectItem;

    this.drawer = document.getElementById("libraryDrawer");
    this.openBtn = document.getElementById("openLibraryBtn");
    this.closeBtn = document.getElementById("closeLibraryBtn");
    this.scroller = this.drawer.querySelector(".Drawer-scroller");
    this.sheet = this.drawer.querySelector(".Drawer-sheet");

    this.tabServerBtn = document.getElementById("tabServerBtn");
    this.tabLocalBtn = document.getElementById("tabLocalBtn");
    this.tabFavoritesBtn = document.getElementById("tabFavoritesBtn");
    this.serverControls = document.getElementById("serverControls");
    this.localControls = document.getElementById("localControls");
    this.favoritesControls = document.getElementById("favoritesControls");
    this.favoritesSearchInput = document.getElementById("favoritesSearchInput");
    this.favorites = {};

    this.serverLibrarySelect = document.getElementById("serverLibrarySelect");
    this.serverSortSelect = document.getElementById("serverSortSelect");
    this.serverSearchInput = document.getElementById("serverSearchInput");
    this.serverGenreFilter = document.getElementById("serverGenreFilter");
    this.serverStudioFilter = document.getElementById("serverStudioFilter");
    this.serverRefreshBtn = document.getElementById("serverRefreshBtn");
    this.viewPills = Array.from(document.querySelectorAll(".view-pill"));
    this.serverView = "all";

    this.localBreadcrumbs = document.getElementById("localBreadcrumbs");
    this.localSearchInput = document.getElementById("localSearchInput");
    this.localRefreshBtn = document.getElementById("localRefreshBtn");

    this.statusEl = document.getElementById("libraryStatus");
    this.folderListEl = document.getElementById("folderList");
    this.mediaGridEl = document.getElementById("mediaGrid");
    this.paginationEl = document.getElementById("serverPagination");
    this.prevPageBtn = document.getElementById("prevPageBtn");
    this.nextPageBtn = document.getElementById("nextPageBtn");
    this.pageInfoEl = document.getElementById("pageInfo");

    this.activeTab = "server";
    this.serverConfigured = false;
    this.serverType = "";
    this.serverPage = 0;
    this.pageLimit = 36;
    this.serverTotal = 0;
    this.localPath = "";
    this.loadedOnce = false;
    this.docked = false;
    this.leftSidePanel = document.getElementById("leftSidePanel");

    this._initDrawerMechanics();
    this._bindControls();
    this._updateFavoritesTabLabel();
  }

  async syncFavoritesFromServer() {
    try {
      const resp = await fetch("/api/library/favorites");
      if (!resp.ok) return;
      const data = await resp.json();
      const map = {};
      for (const item of data.items || []) {
        const k = this._favKey(item);
        if (k) map[k] = item;
      }
      this.favorites = map;
      this._updateFavoritesTabLabel();
    } catch (_) {}
  }

  _favKey(item) {
    return String(item?.id || item?.stream_url || item?.title || "");
  }

  isFavorite(item) {
    const k = this._favKey(item);
    return Boolean(k && this.favorites[k]);
  }

  async toggleFavorite(item) {
    const k = this._favKey(item);
    if (!k) return false;
    if (this.favorites[k]) {
      delete this.favorites[k];
      this._updateFavoritesTabLabel();
      try {
        await fetch(`/api/library/favorites/${encodeURIComponent(k)}`, { method: "DELETE" });
      } catch (_) {}
      return false;
    }
    this.favorites[k] = { ...item, _favoritedAt: Math.floor(Date.now() / 1000) };
    this._updateFavoritesTabLabel();
    try {
      await fetch("/api/library/favorites", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ item_id: k, item }),
      });
    } catch (_) {}
    return true;
  }

  _updateFavoritesTabLabel() {
    const count = Object.keys(this.favorites).length;
    this.tabFavoritesBtn.textContent = count > 0 ? `⭐ Favorites (${count})` : "⭐ Favorites";
  }

  _initDrawerMechanics() {
    // Scroll-driven backdrop opacity fallback when animation-timeline is not supported
    if (!CSS.supports("animation-timeline: scroll()")) {
      this.scroller.addEventListener("scroll", () => {
        if (!this.sheet.offsetWidth) return;
        const ratio = Math.max(0, Math.min(1, 1 - this.scroller.scrollLeft / this.sheet.offsetWidth));
        this.drawer.style.setProperty("--drawer-backdrop", String(ratio));
      });
    }

    const visibleThreshold = Math.min(0.05, 1 / Math.max(window.innerWidth, 320));
    const observer = new IntersectionObserver(
      (entries) => {
        const entry = entries.at(-1);
        if (!entry) return;
        if (entry.intersectionRatio < visibleThreshold && this.drawer.open) {
          this.drawer.close();
          this.openBtn.setAttribute("aria-expanded", "false");
        }
        if (entry.intersectionRatio >= 0.99 && this.drawer.open) {
          this.openBtn.setAttribute("aria-expanded", "true");
        }
      },
      { root: this.drawer, threshold: [visibleThreshold, 0.99] }
    );
    observer.observe(this.sheet);

    this.openBtn.addEventListener("click", () => this.open());
    this.closeBtn.addEventListener("click", () => this.close());

    // Tap dimmed area outside sheet closes smoothly (use composedPath + explicit backdrop check
    // so buttons that synchronously re-render/remove themselves like folder rows never close the drawer)
    this.drawer.addEventListener("click", (e) => {
      const path = typeof e.composedPath === "function" ? e.composedPath() : [];
      if (path.includes(this.sheet) || this.sheet.contains(e.target)) {
        return;
      }
      if (e.target === this.drawer || e.target === this.scroller) {
        this.close();
      }
    });

    // Escape intercepts instant close so slide-out animation runs
    this.drawer.addEventListener("cancel", (e) => {
      if (e.cancelable) {
        e.preventDefault();
        this.close();
      }
    });

    this.drawer.addEventListener("close", () => {
      this.drawer.returnValue = "";
      this.openBtn.setAttribute("aria-expanded", "false");
    });
  }

  async setDocked(docked) {
    const next = Boolean(docked) && Boolean(this.leftSidePanel);
    if (this.docked === next) return;
    this.docked = next;

    if (this.docked) {
      if (this.drawer.open) this.drawer.close();
      this.leftSidePanel.appendChild(this.sheet);
      this.closeBtn.classList.add("hidden");
      this.openBtn.setAttribute("aria-expanded", "true");
      if (!this.loadedOnce) {
        this.loadedOnce = true;
        await this.refreshActiveTab();
      }
    } else {
      this.scroller.appendChild(this.sheet);
      this.closeBtn.classList.remove("hidden");
      this.openBtn.setAttribute("aria-expanded", "false");
    }
  }

  async open() {
    if (this.docked) return;
    if (this.drawer.open) return;
    this.drawer.showModal();

    if (!CSS.supports("scroll-initial-target", "nearest")) {
      this.scroller.scrollTo({ left: this.scroller.offsetWidth, behavior: "instant" });
      await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    }
    this.scroller.scrollTo({ left: 0, behavior: "auto" });

    if (!this.loadedOnce) {
      this.loadedOnce = true;
      await this.refreshActiveTab();
    }
  }

  close() {
    if (this.docked) return;
    if (!this.drawer.open) return;
    this.scroller.scrollTo({ left: this.scroller.offsetWidth, behavior: "auto" });
  }

  toggle() {
    if (this.docked) return;
    if (this.drawer.open) {
      this.close();
    } else {
      this.open();
    }
  }

  configureFromSystemStatus(status) {
    this.serverConfigured = Boolean(status?.media_server_configured);
    this.serverType = status?.settings?.normalized_media_server || "";

    if (this.serverType === "emby") {
      this.tabServerBtn.textContent = "Emby Server";
    } else if (this.serverType === "jellyfin") {
      this.tabServerBtn.textContent = "Jellyfin Server";
    } else {
      this.tabServerBtn.textContent = "Media Server";
    }

    const plat = (status?.settings?.platform || "generic").toLowerCase();
    const platLabels = {
      unraid: "Unraid /media",
      truenas: "TrueNAS /media",
      zimaos: "ZimaOS /media",
    };
    this.tabLocalBtn.textContent = platLabels[plat] || "Local /media";

    // If no Emby/Jellyfin server configured yet, default drawer cleanly to /media tab
    if (!this.serverConfigured && this.activeTab === "server") {
      this.setTab("local", false);
    }
  }

  _bindControls() {
    this.tabServerBtn.addEventListener("click", () => this.setTab("server", true));
    this.tabLocalBtn.addEventListener("click", () => this.setTab("local", true));
    this.tabFavoritesBtn.addEventListener("click", () => this.setTab("favorites", true));
    this.favoritesSearchInput.addEventListener("input", () => this.loadFavoritesView());

    let searchTimer = null;
    this.serverSearchInput.addEventListener("input", () => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => {
        this.serverPage = 0;
        this.loadServerItems();
      }, 280);
    });

    this.serverLibrarySelect.addEventListener("change", () => {
      this.serverPage = 0;
      this.loadServerFilters();
      this.loadServerItems();
    });

    this.serverSortSelect.addEventListener("change", () => {
      this.serverPage = 0;
      this.loadServerItems();
    });

    this.viewPills.forEach((pill) => {
      pill.addEventListener("click", () => {
        this.serverView = pill.dataset.view || "all";
        this.viewPills.forEach((p) => p.classList.toggle("active", p === pill));
        this.serverPage = 0;
        this.loadServerItems();
      });
    });

    this.serverGenreFilter.addEventListener("change", () => {
      this.serverPage = 0;
      this.loadServerItems();
    });

    this.serverStudioFilter.addEventListener("change", () => {
      this.serverPage = 0;
      this.loadServerItems();
    });

    this.serverRefreshBtn.addEventListener("click", () => this.loadServerAll());

    this.prevPageBtn.addEventListener("click", () => {
      if (this.serverPage > 0) {
        this.serverPage--;
        this.loadServerItems();
      }
    });

    this.nextPageBtn.addEventListener("click", () => {
      if ((this.serverPage + 1) * this.pageLimit < this.serverTotal) {
        this.serverPage++;
        this.loadServerItems();
      }
    });

    let localTimer = null;
    this.localSearchInput.addEventListener("input", () => {
      clearTimeout(localTimer);
      localTimer = setTimeout(() => this.loadLocalBrowse(this.localPath), 240);
    });

    this.localRefreshBtn.addEventListener("click", () => this.loadLocalBrowse(this.localPath));
  }

  setGuestMode(isGuest) {
    this.guestMode = Boolean(isGuest);
    this.tabServerBtn.disabled = this.guestMode;
    this.tabServerBtn.classList.toggle("is-disabled", this.guestMode);
    this.tabServerBtn.title = this.guestMode
      ? "Sign in with your Media Server account to access this tab"
      : "";
    if (this.guestMode) {
      this.setTab("local", false);
    }
  }

  setTab(tab, shouldLoad = true) {
    if (this.guestMode && tab === "server") {
      tab = "local";
    }
    this.activeTab = tab;
    const isServer = tab === "server";
    const isLocal = tab === "local";
    const isFav = tab === "favorites";
    this.tabServerBtn.classList.toggle("active", isServer);
    this.tabServerBtn.setAttribute("aria-selected", String(isServer));
    this.tabLocalBtn.classList.toggle("active", isLocal);
    this.tabLocalBtn.setAttribute("aria-selected", String(isLocal));
    this.tabFavoritesBtn.classList.toggle("active", isFav);
    this.tabFavoritesBtn.setAttribute("aria-selected", String(isFav));
    this.serverControls.classList.toggle("hidden", !isServer);
    this.localControls.classList.toggle("hidden", !isLocal);
    this.favoritesControls.classList.toggle("hidden", !isFav);

    if (shouldLoad) {
      this.refreshActiveTab();
    }
  }

  async refreshActiveTab() {
    await this.syncFavoritesFromServer();
    if (this.activeTab === "server") {
      await this.loadServerAll();
    } else if (this.activeTab === "favorites") {
      this.loadFavoritesView();
    } else {
      await this.loadLocalBrowse(this.localPath);
    }
  }

  loadFavoritesView() {
    this.folderListEl.innerHTML = "";
    this.mediaGridEl.innerHTML = "";
    this.paginationEl.classList.add("hidden");

    const q = (this.favoritesSearchInput.value || "").trim().toLowerCase();
    let items = Object.values(this.favorites).sort(
      (a, b) => (b._favoritedAt || 0) - (a._favoritedAt || 0)
    );
    if (this.guestMode) {
      items = items.filter((it) => it.source === "local" || it.playback_source === "local_mount");
    }
    if (q) {
      items = items.filter(
        (it) =>
          (it.title || "").toLowerCase().includes(q) ||
          (it.studio || "").toLowerCase().includes(q) ||
          (it.filename || "").toLowerCase().includes(q)
      );
    }

    if (!items.length) {
      this.statusEl.classList.remove("hidden");
      this.statusEl.textContent = q
        ? "No matching local favorites."
        : "No local favorites yet. Click ☆ on any video card to save it here (stored locally in VRPossible only).";
      return;
    }

    this.statusEl.classList.add("hidden");
    this._renderMediaCards(items);
  }

  async loadServerAll() {
    if (!this.serverConfigured) {
      this.folderListEl.innerHTML = "";
      this.mediaGridEl.innerHTML = "";
      this.paginationEl.classList.add("hidden");
      this.statusEl.classList.remove("hidden");
      this.statusEl.textContent =
        "No Emby or Jellyfin server configured yet. Open 🛠️ Settings to enter Media Server, URL, and API Key, or switch to the Unraid /media tab.";
      return;
    }

    this.statusEl.classList.remove("hidden");
    this.statusEl.textContent = `Loading ${this.serverType || "media server"} libraries...`;
    try {
      const resp = await fetch("/api/library/server/libraries");
      if (!resp.ok) throw new Error((await resp.json()).detail || resp.statusText);
      const data = await resp.json();
      const prevVal = this.serverLibrarySelect.value;
      const allLibsOpt = document.createElement("option");
      allLibsOpt.value = "";
      allLibsOpt.textContent = "All Libraries";
      this.serverLibrarySelect.replaceChildren(allLibsOpt);
      for (const lib of data.libraries || []) {
        const opt = document.createElement("option");
        opt.value = lib.id;
        opt.textContent = lib.name;
        this.serverLibrarySelect.appendChild(opt);
      }
      if (prevVal) this.serverLibrarySelect.value = prevVal;
      await Promise.all([this.loadServerFilters(), this.loadServerItems()]);
    } catch (err) {
      this.statusEl.textContent = `Media server error: ${err.message}`;
    }
  }

  async loadServerFilters() {
    try {
      const parentId = this.serverLibrarySelect.value;
      const resp = await fetch(`/api/library/server/filters?parent_id=${encodeURIComponent(parentId)}`);
      if (!resp.ok) return;
      const data = await resp.json();
      const allGenresOpt = document.createElement("option");
      allGenresOpt.value = "";
      allGenresOpt.textContent = "All Genres";
      this.serverGenreFilter.replaceChildren(allGenresOpt);
      for (const g of data.genres || []) {
        const opt = document.createElement("option");
        opt.value = g;
        opt.textContent = g;
        this.serverGenreFilter.appendChild(opt);
      }
      const allStudiosOpt = document.createElement("option");
      allStudiosOpt.value = "";
      allStudiosOpt.textContent = "All Studios";
      this.serverStudioFilter.replaceChildren(allStudiosOpt);
      for (const s of data.studios || []) {
        const opt = document.createElement("option");
        opt.value = s;
        opt.textContent = s;
        this.serverStudioFilter.appendChild(opt);
      }
    } catch (_) {}
  }

  async loadServerItems() {
    this.folderListEl.innerHTML = "";
    this.mediaGridEl.innerHTML = "";
    this.statusEl.classList.remove("hidden");
    this.statusEl.textContent = "Loading videos...";

    const [sortBy, sortOrder] = (this.serverSortSelect?.value || "DateCreated:Descending").split(":");
    const params = new URLSearchParams({
      parent_id: this.serverLibrarySelect.value,
      search: this.serverSearchInput.value.trim(),
      genre: this.serverGenreFilter.value,
      studio: this.serverStudioFilter.value,
      view: this.serverView || "all",
      sort_by: sortBy || "DateCreated",
      sort_order: sortOrder || "Descending",
      start_index: String(this.serverPage * this.pageLimit),
      limit: String(this.pageLimit),
    });

    try {
      const resp = await fetch(`/api/library/server/items?${params.toString()}`);
      if (!resp.ok) throw new Error((await resp.json()).detail || resp.statusText);
      const data = await resp.json();
      const items = data.items || [];
      this.serverTotal = data.total || items.length;

      if (!items.length) {
        this.statusEl.textContent = "No matching videos found.";
        this.paginationEl.classList.add("hidden");
        return;
      }

      this.statusEl.classList.add("hidden");
      this._renderMediaCards(items);

      const totalPages = Math.max(1, Math.ceil(this.serverTotal / this.pageLimit));
      this.pageInfoEl.textContent = `Page ${this.serverPage + 1} / ${totalPages} (${this.serverTotal})`;
      this.prevPageBtn.disabled = this.serverPage === 0;
      this.nextPageBtn.disabled = (this.serverPage + 1) * this.pageLimit >= this.serverTotal;
      this.paginationEl.classList.toggle("hidden", totalPages <= 1);
    } catch (err) {
      this.statusEl.textContent = `Failed to load items: ${err.message}`;
    }
  }

  async loadLocalBrowse(relPath = "") {
    this.localPath = relPath;
    this.paginationEl.classList.add("hidden");
    this.folderListEl.innerHTML = "";
    this.mediaGridEl.innerHTML = "";
    this.statusEl.classList.remove("hidden");
    this.statusEl.textContent = "Scanning /media...";

    const params = new URLSearchParams({
      path: relPath,
      search: this.localSearchInput.value.trim(),
    });

    try {
      const resp = await fetch(`/api/library/local/browse?${params.toString()}`);
      if (!resp.ok) throw new Error((await resp.json()).detail || resp.statusText);
      const data = await resp.json();

      this.localBreadcrumbs.textContent = data.current_path ? `/media/${data.current_path}` : "/media";

      if (!data.available) {
        this.statusEl.textContent = data.message || "/media mount not available.";
        return;
      }

      if (data.parent_path !== null && data.parent_path !== undefined) {
        const upBtn = document.createElement("button");
        upBtn.type = "button";
        upBtn.className = "folder-row";
        upBtn.textContent = "⬆️ .. (Parent Folder)";
        upBtn.addEventListener("click", () => this.loadLocalBrowse(data.parent_path));
        this.folderListEl.appendChild(upBtn);
      }

      for (const folder of data.folders || []) {
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "folder-row";
        btn.textContent = `📁 ${folder.name}`;
        btn.addEventListener("click", () => this.loadLocalBrowse(folder.path));
        this.folderListEl.appendChild(btn);
      }

      const items = data.items || [];
      if (!items.length && !(data.folders || []).length) {
        this.statusEl.textContent = "No video files in this folder.";
        return;
      }

      this.statusEl.classList.add("hidden");
      this._renderMediaCards(items);
    } catch (err) {
      this.statusEl.textContent = `Error reading /media: ${err.message}`;
    }
  }

  _renderMediaCards(items) {
    this.mediaGridEl.innerHTML = "";
    for (const item of items) {
      const card = document.createElement("div");
      card.className = "media-card";

      const isSBS = (item.projection || "").endsWith("_SBS");
      const hasTrickplay = Boolean(item.has_trickplay && item.trickplay && item.trickplay.tile_base_url);
      const hasScrub = Boolean(item.has_bif || hasTrickplay);
      const thumbWrap = document.createElement("div");
      thumbWrap.className = `media-thumb${isSBS ? " scrub-sbs" : ""}`;
      thumbWrap.title = hasScrub
        ? "Hover to scrub • Click any spot to jump straight there"
        : `Play ${item.title}`;

      const img = document.createElement("img");
      img.loading = "lazy";
      img.alt = item.title;
      if (item.poster_url) {
        img.src = item.poster_url;
      } else {
        img.style.display = "none";
      }
      thumbWrap.appendChild(img);

      // Trickplay sprite-sheet canvas (used when Trickplay is active for scrubbing / fallback poster)
      let tpCanvas = null;
      if (!item.has_bif && hasTrickplay) {
        tpCanvas = document.createElement("canvas");
        tpCanvas.className = "media-trickplay-canvas hidden";
        tpCanvas.width = 320;
        tpCanvas.height = 180;
        thumbWrap.appendChild(tpCanvas);
      }

      // Badges overlay (DOM-constructed via textContent to prevent XSS)
      const badges = document.createElement("div");
      badges.className = "media-badges";
      const leftGroup = document.createElement("div");
      if (item.resolution) {
        const p = document.createElement("span");
        p.className = "pill pill-amber";
        p.textContent = String(item.resolution);
        leftGroup.appendChild(p);
      }
      if (item.codec) {
        if (leftGroup.childNodes.length) leftGroup.appendChild(document.createTextNode(" "));
        const p = document.createElement("span");
        p.className = "pill";
        p.textContent = String(item.codec).toUpperCase();
        leftGroup.appendChild(p);
      }
      const rightGroup = document.createElement("div");
      const srcPill = document.createElement("span");
      if (item.playback_source === "local_mount") {
        srcPill.className = "pill pill-green";
        srcPill.textContent = "Mount";
      } else {
        srcPill.className = "pill";
        srcPill.textContent = String(item.source || "API").toUpperCase();
      }
      rightGroup.appendChild(srcPill);
      badges.appendChild(leftGroup);
      badges.appendChild(rightGroup);
      thumbWrap.appendChild(badges);

      // Scrub indicator bar + timestamp pill (shown while hovering BIF thumbnails)
      const scrubTimePill = document.createElement("div");
      scrubTimePill.className = "media-scrub-time";
      const scrubBar = document.createElement("div");
      scrubBar.className = "media-scrub-bar";
      const scrubFill = document.createElement("div");
      scrubFill.className = "media-scrub-fill";
      scrubBar.appendChild(scrubFill);
      thumbWrap.appendChild(scrubTimePill);
      thumbWrap.appendChild(scrubBar);

      let cardBifMeta = null;
      let cardBifCount = null;
      let lastScrubSec = null;

      const calcScrubTarget = (clientX) => {
        const rect = thumbWrap.getBoundingClientRect();
        if (rect.width <= 0) return null;
        const ratio = Math.max(0, Math.min(0.999, (clientX - rect.left) / rect.width));
        let idx = -1;
        let sec = null;
        if (cardBifCount && cardBifCount >= 2) {
          idx = Math.min(cardBifCount - 1, Math.floor(ratio * cardBifCount));
          const ts = cardBifMeta?.timestamps_sec;
          if (Array.isArray(ts) && ts.length > idx && Number.isFinite(ts[idx])) {
            sec = ts[idx];
          }
        } else if (!item.has_bif && hasTrickplay) {
          const tpCount = Math.max(1, item.trickplay.thumbnail_count || 1);
          const intervalMs = Math.max(100, item.trickplay.interval_ms || 10000);
          idx = Math.min(tpCount - 1, Math.floor(ratio * tpCount));
          sec = Math.floor((idx * intervalMs) / 1000);
        }
        if (sec === null && item.duration_seconds && item.duration_seconds > 0) {
          sec = Math.floor(ratio * item.duration_seconds);
        }
        return { ratio, idx, sec };
      };

      // BIF Hover Scrubbing across thumbnail card (always preferred over Trickplay when both exist)
      if (item.has_bif && item.bif_meta_url && item.bif_frame_base) {
        const origSrc = item.poster_url;
        thumbWrap.addEventListener("pointerenter", async () => {
          if (cardBifCount === null) {
            try {
              const r = await fetch(item.bif_meta_url);
              if (r.ok) {
                const m = await r.json();
                cardBifMeta = m;
                cardBifCount = m.image_count || 0;
              } else {
                cardBifCount = 0;
              }
            } catch (_) {
              cardBifCount = 0;
            }
          }
        });
        thumbWrap.addEventListener("pointermove", (ev) => {
          if (!cardBifCount || cardBifCount < 2) return;
          const target = calcScrubTarget(ev.clientX);
          if (!target || target.idx < 0) return;
          img.style.display = "block";
          img.classList.add("scrubbing");
          img.src = `${item.bif_frame_base}/${target.idx}`;
          lastScrubSec = target.sec;
          scrubFill.style.width = `${(target.ratio * 100).toFixed(1)}%`;
          scrubBar.classList.add("active");
          if (target.sec !== null) {
            scrubTimePill.textContent = formatTime(target.sec);
            scrubTimePill.classList.add("active");
          }
        });
        thumbWrap.addEventListener("pointerleave", () => {
          img.classList.remove("scrubbing");
          scrubBar.classList.remove("active");
          scrubTimePill.classList.remove("active");
          lastScrubSec = null;
          if (origSrc) {
            img.src = origSrc;
          } else {
            img.style.display = "none";
          }
        });
      } else if (hasTrickplay && tpCanvas) {
        // Jellyfin / Local .trickplay sprite-sheet hover scrubbing & fallback poster
        const tp = item.trickplay;
        const tpCount = Math.max(1, tp.thumbnail_count || 1);
        const origSrc = item.poster_url;
        let tpSeq = 0;
        let lastTpIdx = -1;

        const renderPosterFallback = () => {
          if (origSrc) {
            tpCanvas.classList.add("hidden");
            img.style.display = "block";
            return;
          }
          const posterIdx = Math.min(tpCount - 1, Math.max(0, Math.floor(tpCount * 0.2)));
          const seq = ++tpSeq;
          loadTrickplayTile(trickplayTileUrl(tp, posterIdx)).then((tileImg) => {
            if (seq !== tpSeq || !tileImg) return;
            if (drawTrickplayFrame(tpCanvas, tileImg, tp, posterIdx, item.projection)) {
              tpCanvas.classList.remove("hidden");
            }
          });
        };

        if (!origSrc) {
          renderPosterFallback();
        }

        thumbWrap.addEventListener("pointermove", (ev) => {
          if (tpCount < 2) return;
          const target = calcScrubTarget(ev.clientX);
          if (!target || target.idx < 0) return;
          lastScrubSec = target.sec;
          scrubFill.style.width = `${(target.ratio * 100).toFixed(1)}%`;
          scrubBar.classList.add("active");
          if (target.sec !== null) {
            scrubTimePill.textContent = formatTime(target.sec);
            scrubTimePill.classList.add("active");
          }
          if (target.idx === lastTpIdx) return;
          lastTpIdx = target.idx;
          const seq = ++tpSeq;
          loadTrickplayTile(trickplayTileUrl(tp, target.idx)).then((tileImg) => {
            if (seq !== tpSeq || !tileImg) return;
            if (drawTrickplayFrame(tpCanvas, tileImg, tp, target.idx, item.projection)) {
              img.style.display = "none";
              tpCanvas.classList.remove("hidden");
            }
          });
        });

        thumbWrap.addEventListener("pointerleave", () => {
          scrubBar.classList.remove("active");
          scrubTimePill.classList.remove("active");
          lastScrubSec = null;
          lastTpIdx = -1;
          renderPosterFallback();
        });
      }

      // Clicking a scrubbed spot on the thumbnail jumps to that exact location
      thumbWrap.addEventListener("click", (ev) => {
        ev.stopPropagation();
        let seekSec = lastScrubSec;
        if (seekSec === null && hasScrub) {
          const target = calcScrubTarget(ev.clientX);
          if (target && target.sec !== null) seekSec = target.sec;
        }
        this.close();
        if (this.onSelectItem) {
          if (seekSec !== null) {
            this.onSelectItem(item, { startSeconds: seekSec });
          } else {
            const hasResume = Boolean(item.resume_seconds && item.resume_seconds > 10);
            this.onSelectItem(item, {
              startSeconds: hasResume ? item.resume_seconds : 0,
              autoResume: hasResume,
            });
          }
        }
      });

      const info = document.createElement("div");
      info.className = "media-card-info";
      const titleEl = document.createElement("div");
      titleEl.className = "media-card-title";
      titleEl.textContent = item.title;

      const metaParts = [];
      if (item.projection) metaParts.push(item.projection.replaceAll("_", " "));
      if (item.duration_seconds) metaParts.push(formatTime(item.duration_seconds));
      if (item.studio) metaParts.push(item.studio);
      if (item.has_bif) metaParts.push("BIF");
      else if (hasTrickplay) metaParts.push("Trickplay");
      if (item.has_nfo) metaParts.push("NFO");

      const metaEl = document.createElement("div");
      metaEl.className = "media-card-meta";
      metaEl.textContent = metaParts.join(" • ");

      const hasResume = Boolean(item.resume_seconds && item.resume_seconds > 10);
      const actionRow = document.createElement("div");
      actionRow.className = "media-card-actions";
      const playBtn = document.createElement("button");
      playBtn.type = "button";
      playBtn.className = "btn btn-sm btn-primary media-play-btn";
      playBtn.textContent = hasResume ? `▶ Resume ${formatTime(item.resume_seconds)}` : "▶ Play";
      playBtn.title = hasResume
        ? `Resume from ${formatTime(item.resume_seconds)}`
        : "Play from beginning";
      playBtn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        this.close();
        if (this.onSelectItem) {
          this.onSelectItem(item, { startSeconds: hasResume ? item.resume_seconds : 0, autoResume: hasResume });
        }
      });

      const favBtn = document.createElement("button");
      favBtn.type = "button";
      const isFav = this.isFavorite(item);
      favBtn.className = `btn btn-sm media-fav-btn${isFav ? " is-fav" : ""}`;
      favBtn.textContent = isFav ? "⭐" : "☆";
      favBtn.setAttribute("aria-pressed", String(isFav));
      favBtn.setAttribute("aria-label", isFav ? `Remove ${item.title} from Favorites` : `Add ${item.title} to Favorites`);
      favBtn.title = isFav ? "Remove from VRPossible Favorites" : "Save to VRPossible Favorites (local only)";
      favBtn.addEventListener("click", async (ev) => {
        ev.stopPropagation();
        const nowFav = await this.toggleFavorite(item);
        favBtn.classList.toggle("is-fav", nowFav);
        favBtn.textContent = nowFav ? "⭐" : "☆";
        favBtn.setAttribute("aria-pressed", String(nowFav));
        favBtn.title = nowFav ? "Remove from VRPossible Favorites" : "Save to VRPossible Favorites (stored on server)";
        if (this.activeTab === "favorites" && !nowFav) {
          this.loadFavoritesView();
        }
      });

      actionRow.appendChild(playBtn);
      actionRow.appendChild(favBtn);

      info.appendChild(titleEl);
      info.appendChild(metaEl);
      info.appendChild(actionRow);

      card.appendChild(thumbWrap);
      card.appendChild(info);

      card.addEventListener("click", () => {
        this.close();
        if (this.onSelectItem) {
          this.onSelectItem(item, { startSeconds: hasResume ? item.resume_seconds : 0, autoResume: hasResume });
        }
      });

      this.mediaGridEl.appendChild(card);
    }
  }
}
