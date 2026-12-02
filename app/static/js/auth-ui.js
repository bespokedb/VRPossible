/**
 * Authentication UI controller:
 *  - Unprotected server warning modal ("Don't show this message again")
 *  - 3-mode Auth Setup Wizard (Media Server pass-through, Local SQLite DB, PIN-only)
 *  - Conditional tick options (Use Media Server auth for local /media, Remember me)
 *  - Non-dismissible Login Gate modal + Sign Out button + SQLite user management
 */

export class AuthUI {
  constructor({ onAuthChanged, onSignedOut, onGuestModeChanged } = {}) {
    this.onAuthChanged = onAuthChanged;
    this.onSignedOut = onSignedOut;
    this.onGuestModeChanged = onGuestModeChanged;
    this.status = null;
    this.guestMode = false;

    // Toolbar Sign Out & RESET_AUTH banner
    this.signOutBtn = document.getElementById("signOutBtn");
    this.resetAuthBanner = document.getElementById("resetAuthBanner");
    this.authWizResetNotice = document.getElementById("authWizResetNotice");

    // Settings panel
    this.authStatusSummary = document.getElementById("authStatusSummary");
    this.openAuthWizardBtn = document.getElementById("openAuthWizardBtn");
    this.sqliteUsersPanel = document.getElementById("sqliteUsersPanel");
    this.sqliteUsersList = document.getElementById("sqliteUsersList");
    this.addSqliteUserBtn = document.getElementById("addSqliteUserBtn");
    this.newSqliteUsername = document.getElementById("newSqliteUsername");
    this.newSqlitePassword = document.getElementById("newSqlitePassword");
    this.newSqliteRole = document.getElementById("newSqliteRole");
    this.sqliteUserMsg = document.getElementById("sqliteUserMsg");

    // Warning modal
    this.warnDialog = document.getElementById("authWarnDialog");
    this.warnSetupBtn = document.getElementById("authWarnSetupBtn");
    this.warnContinueBtn = document.getElementById("authWarnContinueBtn");
    this.warnDontShowCheck = document.getElementById("authWarnDontShow");

    // Auth Setup Wizard modal
    this.wizardDialog = document.getElementById("authWizardDialog");
    this.wizardForm = document.getElementById("authWizardForm");
    this.radioMedia = document.getElementById("authModeMedia");
    this.radioMediaCard = document.getElementById("authModeMediaCard");
    this.radioMediaHint = document.getElementById("authModeMediaHint");
    this.radioSqlite = document.getElementById("authModeSqlite");
    this.radioPin = document.getElementById("authModePin");
    this.radioNone = document.getElementById("authModeNone");
    this.radioNoneCard = document.getElementById("authModeNoneCard");
    this.sqliteFields = document.getElementById("authWizSqliteFields");
    this.pinFields = document.getElementById("authWizPinFields");
    this.protectLocalRow = document.getElementById("authProtectLocalRow");
    this.protectLocalCheck = document.getElementById("authProtectLocalCheck");
    this.allowRememberRow = document.getElementById("authAllowRememberRow");
    this.allowRememberCheck = document.getElementById("authAllowRememberCheck");
    this.wizardStatus = document.getElementById("authWizardStatus");

    // Login Gate modal
    this.loginDialog = document.getElementById("loginDialog");
    this.loginForm = document.getElementById("loginForm");
    this.loginTitle = document.getElementById("loginTitle");
    this.loginSubtitle = document.getElementById("loginSubtitle");
    this.loginUserFields = document.getElementById("loginUserFields");
    this.loginPinFields = document.getElementById("loginPinFields");
    this.loginUsername = document.getElementById("loginUsername");
    this.loginPassword = document.getElementById("loginPassword");
    this.loginPin = document.getElementById("loginPin");
    this.loginRememberRow = document.getElementById("loginRememberRow");
    this.loginRememberCheck = document.getElementById("loginRememberCheck");
    this.loginError = document.getElementById("loginError");
    this.loginGuestBtn = document.getElementById("loginGuestBtn");

    this._bindEvents();
  }

  _bindEvents() {
    this.warnSetupBtn.addEventListener("click", () => {
      if (this.warnDialog.open) this.warnDialog.close();
      this.openWizard();
    });

    this.warnContinueBtn.addEventListener("click", async () => {
      if (this.warnDontShowCheck.checked) {
        try {
          await fetch("/api/auth/dismiss-warning", { method: "POST" });
        } catch (_) {}
      }
      if (this.warnDialog.open) this.warnDialog.close();
    });

    this.openAuthWizardBtn.addEventListener("click", () => {
      const settingsDialog = document.getElementById("settingsDialog");
      if (settingsDialog?.open) settingsDialog.close();
      this.openWizard();
    });

    this.wizardForm.querySelectorAll('input[name="authMode"]').forEach((radio) => {
      radio.addEventListener("change", () => this._syncWizardUI());
    });

    const handleWizardSubmit = async (e) => {
      if (e) e.preventDefault();
      await this._submitWizard();
    };
    document.getElementById("authWizSaveBtn").addEventListener("click", handleWizardSubmit);
    this.sqliteFields.addEventListener("submit", handleWizardSubmit);
    this.pinFields.addEventListener("submit", handleWizardSubmit);

    const handleLoginSubmit = async (e) => {
      if (e) e.preventDefault();
      await this._submitLogin();
    };
    document.getElementById("loginSubmitBtn").addEventListener("click", handleLoginSubmit);
    this.loginUserFields.addEventListener("submit", handleLoginSubmit);
    this.loginPinFields.addEventListener("submit", handleLoginSubmit);
    [this.loginUsername, this.loginPassword, this.loginPin].forEach((inp) => {
      inp.addEventListener("keydown", (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          handleLoginSubmit();
        }
      });
    });

    // Prevent Escape from closing the mandatory login dialog (unless guest mode is allowed)
    this.loginDialog.addEventListener("cancel", (e) => {
      if (this.status && this.status.auth_mode !== "none" && !this.status.authenticated) {
        if (this._canUseGuestMode()) {
          this._enterGuestMode();
        } else {
          e.preventDefault();
        }
      }
    });

    this.loginGuestBtn.addEventListener("click", () => {
      if (this._canUseGuestMode()) {
        this._enterGuestMode();
      }
    });

    this.signOutBtn.addEventListener("click", async () => {
      if (this.guestMode) {
        this.guestMode = false;
        if (this.onGuestModeChanged) this.onGuestModeChanged(false);
        this._openLoginGate();
        return;
      }
      try {
        await fetch("/api/auth/logout", { method: "POST" });
      } catch (_) {}
      this.guestMode = false;
      if (this.onGuestModeChanged) this.onGuestModeChanged(false);
      if (this.onSignedOut) this.onSignedOut();
      await this.refresh({ promptWarning: false });
    });

    this.addSqliteUserBtn.addEventListener("click", async () => {
      await this._addSqliteUser();
    });
  }

  _canUseGuestMode() {
    return Boolean(
      this.status &&
      this.status.auth_mode === "media_server" &&
      !this.status.protect_local_media &&
      !this.status.authenticated
    );
  }

  _enterGuestMode() {
    this.guestMode = true;
    if (this.loginDialog.open) this.loginDialog.close();
    this._updateChrome();
    if (this.onGuestModeChanged) this.onGuestModeChanged(true);
  }

  async refresh({ promptWarning = true } = {}) {
    try {
      const resp = await fetch("/api/auth/status");
      if (!resp.ok) return null;
      this.status = await resp.json();
    } catch (_) {
      return null;
    }

    if (this.status.authenticated || !this._canUseGuestMode()) {
      this.guestMode = false;
      if (this.onGuestModeChanged) this.onGuestModeChanged(false);
    }

    this._updateChrome();

    if (this.status.auth_mode !== "none" && !this.status.authenticated) {
      if (!this.guestMode) {
        this._openLoginGate();
      }
      return this.status;
    }

    if (this.loginDialog.open) this.loginDialog.close();

    if (
      promptWarning &&
      this.status.warning_required &&
      !document.querySelector("dialog[open]")
    ) {
      this.warnDontShowCheck.checked = false;
      this.warnDialog.showModal();
    }

    if (this.status.auth_mode === "local_sqlite" && this.status.role === "admin") {
      this._loadSqliteUsers();
    }

    return this.status;
  }

  _updateChrome() {
    const s = this.status;
    if (!s) return;

    const modeLabels = {
      none: "API with no Web Authentication",
      media_server: `Media Server (${(s.media_server_type || "Emby/Jellyfin").toUpperCase()})`,
      local_sqlite: "Local SQLite User Database",
      pin: "PIN-Based Login",
    };

    const summaryParts = [`Mode: ${modeLabels[s.auth_mode] || s.auth_mode}`];
    if (s.auth_mode === "media_server") {
      summaryParts.push(s.protect_local_media ? "Local /media protected" : "Local /media open");
    }
    if (s.authenticated && s.username) {
      summaryParts.push(`Signed in as ${s.username}`);
    }
    this.authStatusSummary.textContent = summaryParts.join(" • ");

    if (s.auth_mode !== "none" && s.authenticated) {
      const label = s.username && s.username !== "PIN" ? `🚪 Sign Out (${s.username})` : "🚪 Sign Out";
      this.signOutBtn.textContent = label;
      this.signOutBtn.title = "Sign Out of VRPossible";
      this.signOutBtn.classList.remove("hidden");
    } else if (this.guestMode) {
      this.signOutBtn.textContent = "🔑 Sign In";
      this.signOutBtn.title = "Sign in to unlock Media Server";
      this.signOutBtn.classList.remove("hidden");
    } else {
      this.signOutBtn.classList.add("hidden");
    }

    const showUsers = s.auth_mode === "local_sqlite" && s.authenticated && s.role === "admin";
    this.sqliteUsersPanel.classList.toggle("hidden", !showUsers);

    const resetActive = Boolean(s.reset_auth_active);
    this.resetAuthBanner.classList.toggle("hidden", !resetActive);
    this.authWizResetNotice.classList.toggle("hidden", !resetActive);
  }

  openWizard() {
    const s = this.status || {};
    const hasMedia = Boolean(s.media_server_configured);

    // Unshade Media Server radio only when Emby/Jellyfin is configured
    this.radioMedia.disabled = !hasMedia;
    this.radioMediaCard.classList.toggle("is-disabled", !hasMedia);
    this.radioMediaHint.textContent = hasMedia
      ? `Users sign in with their ${(s.media_server_type || "Emby/Jellyfin").toUpperCase()} credentials & library permissions.`
      : "Configure Emby or Jellyfin in Settings first to enable this option.";

    // Always show "API with no Web Authentication" option in both onboarding and Settings
    this.radioNoneCard.classList.remove("hidden");

    // Pre-select the currently active auth mode (only suggest media_server on first-time setup before user chooses)
    const isFirstTimePrompt = (!s.auth_mode || s.auth_mode === "none") && !s.suppress_no_auth_warning;
    if (isFirstTimePrompt && hasMedia) {
      this.radioMedia.checked = true;
    } else {
      const activeMode = s.auth_mode || "none";
      const current = this.wizardForm.querySelector(`input[name="authMode"][value="${activeMode}"]`);
      if (current && !current.disabled) {
        current.checked = true;
      } else {
        this.radioNone.checked = true;
      }
    }

    this.protectLocalCheck.checked = s.protect_local_media !== false;
    this.allowRememberCheck.checked = s.allow_remember_me !== false;
    this.wizardStatus.textContent = "";
    document.getElementById("authWizAdminUser").value = "";
    document.getElementById("authWizAdminPass").value = "";
    document.getElementById("authWizAdminPassConfirm").value = "";
    document.getElementById("authWizPin").value = "";
    document.getElementById("authWizPinConfirm").value = "";

    this._syncWizardUI();
    if (!this.wizardDialog.open) this.wizardDialog.showModal();
  }

  _selectedWizardMode() {
    const checked = this.wizardForm.querySelector('input[name="authMode"]:checked');
    return checked ? checked.value : "local_sqlite";
  }

  _syncWizardUI() {
    const mode = this._selectedWizardMode();
    this.sqliteFields.classList.toggle("hidden", mode !== "local_sqlite");
    this.pinFields.classList.toggle("hidden", mode !== "pin");

    // Unshade "Use Media Server auth for local storage too" ONLY when Media Server auth is selected
    const isMedia = mode === "media_server";
    this.protectLocalCheck.disabled = !isMedia;
    this.protectLocalRow.classList.toggle("is-disabled", !isMedia);

    const isNone = mode === "none";
    this.allowRememberCheck.disabled = isNone;
    this.allowRememberRow.classList.toggle("is-disabled", isNone);
  }

  async _submitWizard() {
    const mode = this._selectedWizardMode();
    const payload = {
      auth_mode: mode,
      protect_local_media: this.protectLocalCheck.checked,
      allow_remember_me: this.allowRememberCheck.checked,
      admin_username: "",
      admin_password: "",
      pin: "",
    };

    if (mode === "local_sqlite") {
      const user = document.getElementById("authWizAdminUser").value.trim();
      const pass = document.getElementById("authWizAdminPass").value;
      const confirm = document.getElementById("authWizAdminPassConfirm").value;
      if (user || !this.status?.has_local_users) {
        if (user.length < 2) {
          this.wizardStatus.textContent = "Admin username must be at least 2 characters.";
          return;
        }
        if (pass.length < 6) {
          this.wizardStatus.textContent = "Password must be at least 6 characters.";
          return;
        }
        if (pass !== confirm) {
          this.wizardStatus.textContent = "Passwords do not match.";
          return;
        }
        payload.admin_username = user;
        payload.admin_password = pass;
      }
    } else if (mode === "pin") {
      const pin = document.getElementById("authWizPin").value.trim();
      const confirm = document.getElementById("authWizPinConfirm").value.trim();
      if (pin || !this.status?.has_pin) {
        if (pin.length < 4) {
          this.wizardStatus.textContent = "PIN must be at least 4 characters.";
          return;
        }
        if (pin !== confirm) {
          this.wizardStatus.textContent = "PIN entries do not match.";
          return;
        }
        payload.pin = pin;
      }
    }

    this.wizardStatus.textContent = "Saving authentication configuration...";
    try {
      const resp = await fetch("/api/auth/setup", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await resp.json();
      if (!resp.ok) {
        this.wizardStatus.textContent = data.detail || "Failed to save authentication settings.";
        return;
      }
      this.wizardDialog.close();
      await this.refresh({ promptWarning: false });
      if (this.onAuthChanged) this.onAuthChanged(this.status);
    } catch (err) {
      this.wizardStatus.textContent = `Error: ${err.message}`;
    }
  }

  _openLoginGate() {
    const s = this.status || {};
    const mode = s.auth_mode;
    this.loginError.textContent = "";
    this.loginUsername.value = "";
    this.loginPassword.value = "";
    this.loginPin.value = "";
    this.loginRememberCheck.checked = false;
    this.loginRememberRow.classList.toggle("hidden", !s.allow_remember_me);
    this.loginGuestBtn.classList.toggle("hidden", !this._canUseGuestMode());

    if (mode === "pin") {
      this.loginTitle.textContent = "🔒 Enter PIN";
      this.loginSubtitle.textContent = "Enter your access PIN to open VRPossible.";
      this.loginUserFields.classList.add("hidden");
      this.loginPinFields.classList.remove("hidden");
    } else if (mode === "media_server") {
      const label = (s.media_server_type || "Media Server").toUpperCase();
      this.loginTitle.textContent = `🔒 Sign In (${label})`;
      this.loginSubtitle.textContent = `Sign in with your ${label} username and password.`;
      this.loginUserFields.classList.remove("hidden");
      this.loginPinFields.classList.add("hidden");
    } else {
      this.loginTitle.textContent = "🔒 Sign In";
      this.loginSubtitle.textContent = "Sign in with your VRPossible account.";
      this.loginUserFields.classList.remove("hidden");
      this.loginPinFields.classList.add("hidden");
    }

    if (!this.loginDialog.open) this.loginDialog.showModal();
    setTimeout(() => {
      if (mode === "pin") this.loginPin.focus();
      else this.loginUsername.focus();
    }, 30);
  }

  async _submitLogin() {
    const mode = this.status?.auth_mode;
    this.loginError.textContent = "";
    const payload = {
      username: this.loginUsername.value.trim(),
      password: this.loginPassword.value,
      pin: this.loginPin.value.trim(),
      remember_me: Boolean(this.status?.allow_remember_me && this.loginRememberCheck.checked),
    };

    try {
      const resp = await fetch("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await resp.json();
      if (!resp.ok) {
        this.loginError.textContent = data.detail || "Authentication failed.";
        if (mode === "pin") {
          this.loginPin.value = "";
          this.loginPin.focus();
        } else {
          this.loginPassword.value = "";
          this.loginPassword.focus();
        }
        return;
      }
      this.loginDialog.close();
      await this.refresh({ promptWarning: false });
      if (this.onAuthChanged) this.onAuthChanged(this.status);
    } catch (err) {
      this.loginError.textContent = `Connection error: ${err.message}`;
    }
  }

  async _loadSqliteUsers() {
    try {
      const resp = await fetch("/api/auth/users");
      if (!resp.ok) return;
      const data = await resp.json();
      this.sqliteUsersList.innerHTML = "";
      for (const u of data.users || []) {
        const row = document.createElement("div");
        row.className = "user-row";
        const infoSpan = document.createElement("span");
        const nameStrong = document.createElement("strong");
        nameStrong.textContent = String(u.username || "");
        const rolePill = document.createElement("span");
        rolePill.className = "pill";
        rolePill.textContent = String(u.role || "user");
        infoSpan.appendChild(nameStrong);
        infoSpan.appendChild(document.createTextNode(" "));
        infoSpan.appendChild(rolePill);
        row.appendChild(infoSpan);
        const del = document.createElement("button");
        del.type = "button";
        del.className = "action-btn btn-sm";
        del.textContent = "Remove";
        del.addEventListener("click", async () => {
          const r = await fetch(`/api/auth/users/${encodeURIComponent(u.username)}`, { method: "DELETE" });
          const res = await r.json();
          if (!r.ok) {
            this.sqliteUserMsg.textContent = res.detail || "Could not remove user.";
          } else {
            this.sqliteUserMsg.textContent = `Removed ${u.username}.`;
            this._loadSqliteUsers();
          }
        });
        row.appendChild(del);
        this.sqliteUsersList.appendChild(row);
      }
    } catch (_) {}
  }

  async _addSqliteUser() {
    const username = this.newSqliteUsername.value.trim();
    const password = this.newSqlitePassword.value;
    const role = this.newSqliteRole.value;
    this.sqliteUserMsg.textContent = "";
    try {
      const resp = await fetch("/api/auth/users", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password, role }),
      });
      const data = await resp.json();
      if (!resp.ok) {
        this.sqliteUserMsg.textContent = data.detail || "Could not create user.";
        return;
      }
      this.newSqliteUsername.value = "";
      this.newSqlitePassword.value = "";
      this.sqliteUserMsg.textContent = `Added user ${username}.`;
      this._loadSqliteUsers();
    } catch (err) {
      this.sqliteUserMsg.textContent = `Error: ${err.message}`;
    }
  }
}
