/**
 * First-Startup Let's Encrypt / DigitalOcean Wizard & Settings / Dual-NIC Diagnostics UI.
 */

export class WizardUI {
  constructor({ onSettingsUpdated, onOnboardingAuthStep } = {}) {
    this.onSettingsUpdated = onSettingsUpdated;
    this.onOnboardingAuthStep = onOnboardingAuthStep;

    this.wizardDialog = document.getElementById("wizardDialog");
    this.settingsDialog = document.getElementById("settingsDialog");
    this.tlsStatusBox = document.getElementById("wizardTlsStatus");
    this.dnsChallengeBox = document.getElementById("dnsChallengeBox");

    this._bindWizardEvents();
    this._bindSettingsEvents();
  }

  _showWizardMsg(text, isOk = true) {
    this.tlsStatusBox.textContent = text;
    this.tlsStatusBox.className = `status-output ${isOk ? "ok" : "err"}`;
  }

  _bindWizardEvents() {
    // Switch TLS method panels
    document.querySelectorAll('input[name="wizTlsMode"]').forEach((radio) => {
      radio.addEventListener("change", () => {
        const mode = radio.value;
        document.querySelectorAll(".tls-panel").forEach((panel) => {
          panel.classList.toggle("hidden", panel.id !== `tlsPanel_${mode}`);
        });
      });
    });

    // 1. DigitalOcean Auto Let's Encrypt DNS-01
    document.getElementById("wizProvisionDoBtn").addEventListener("click", async () => {
      const domain = document.getElementById("wizDoDomain").value.trim();
      const email = document.getElementById("wizDoEmail").value.trim();
      const doToken = document.getElementById("wizDoToken").value.trim();
      const updateDns = document.getElementById("wizDoUpdateDns").checked;
      const targetIp = document.getElementById("wizDoTargetIp").value.trim();
      const staging = document.getElementById("wizDoStaging").checked;

      if (!domain || !email || !doToken) {
        this._showWizardMsg("Domain, Let's Encrypt email, and DigitalOcean API token are required.", false);
        return;
      }
      this._showWizardMsg("Provisioning certificate via DigitalOcean DNS-01 (takes ~35s)...", true);
      try {
        const resp = await fetch("/api/wizard/tls/digitalocean", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            domain,
            email,
            do_api_token: doToken,
            staging,
            update_dns_a_record: updateDns,
            target_ip: targetIp,
          }),
        });
        const data = await resp.json();
        if (!data.ok) {
          this._showWizardMsg(data.error || "DigitalOcean provisioning failed.", false);
        } else {
          this._showWizardMsg(
            `${data.message}. Restart the container to activate the new HTTPS certificate.`,
            true
          );
        }
      } catch (err) {
        this._showWizardMsg(`Error: ${err.message}`, false);
      }
    });

    // 2. Standard Let's Encrypt Manual DNS-01
    document.getElementById("wizStartDnsBtn").addEventListener("click", async () => {
      const domain = document.getElementById("wizDnsDomain").value.trim();
      const email = document.getElementById("wizDnsEmail").value.trim();
      const staging = document.getElementById("wizDnsStaging").checked;
      if (!domain || !email) {
        this._showWizardMsg("Domain and Let's Encrypt email are required.", false);
        return;
      }
      this._showWizardMsg("Requesting DNS-01 challenge from Let's Encrypt...", true);
      try {
        const resp = await fetch("/api/wizard/tls/letsencrypt-dns/start", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ domain, email, staging }),
        });
        const data = await resp.json();
        if (!data.ok) {
          this._showWizardMsg(data.error || "Could not start DNS-01 challenge.", false);
          return;
        }
        document.getElementById("dnsRecordName").textContent = data.challenge.record_name;
        document.getElementById("dnsRecordValue").textContent = data.challenge.record_value;
        this.dnsChallengeBox.classList.remove("hidden");
        this._showWizardMsg("Add the TXT record above in your DNS provider, then click Verify.", true);
      } catch (err) {
        this._showWizardMsg(`Error: ${err.message}`, false);
      }
    });

    document.getElementById("wizVerifyDnsBtn").addEventListener("click", async () => {
      this._showWizardMsg("Verifying TXT record with Let's Encrypt...", true);
      try {
        const resp = await fetch("/api/wizard/tls/letsencrypt-dns/verify", { method: "POST" });
        const data = await resp.json();
        this.dnsChallengeBox.classList.add("hidden");
        if (!data.ok) {
          this._showWizardMsg(data.error || "DNS-01 verification failed.", false);
        } else {
          this._showWizardMsg(`${data.message}. Restart the container to activate.`, true);
        }
      } catch (err) {
        this._showWizardMsg(`Error: ${err.message}`, false);
      }
    });

    document.getElementById("wizCancelDnsBtn").addEventListener("click", async () => {
      await fetch("/api/wizard/tls/letsencrypt-dns/cancel", { method: "POST" });
      this.dnsChallengeBox.classList.add("hidden");
      this._showWizardMsg("Manual DNS-01 challenge cancelled.", true);
    });

    // 3. Standard Let's Encrypt HTTP-01
    document.getElementById("wizProvisionHttpBtn").addEventListener("click", async () => {
      const domain = document.getElementById("wizHttpDomain").value.trim();
      const email = document.getElementById("wizHttpEmail").value.trim();
      const staging = document.getElementById("wizHttpStaging").checked;
      if (!domain || !email) {
        this._showWizardMsg("Domain and Let's Encrypt email are required.", false);
        return;
      }
      this._showWizardMsg("Running standard Let's Encrypt HTTP-01 validation...", true);
      try {
        const resp = await fetch("/api/wizard/tls/letsencrypt-http", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ domain, email, staging }),
        });
        const data = await resp.json();
        if (!data.ok) {
          this._showWizardMsg(data.error || "HTTP-01 validation failed.", false);
        } else {
          this._showWizardMsg(`${data.message}. Restart container to activate.`, true);
        }
      } catch (err) {
        this._showWizardMsg(`Error: ${err.message}`, false);
      }
    });

    // 4. Custom PEM Cert Upload
    document.getElementById("wizSaveCustomCertBtn").addEventListener("click", async () => {
      const certPem = document.getElementById("wizCustomCert").value.trim();
      const keyPem = document.getElementById("wizCustomKey").value.trim();
      if (!certPem || !keyPem) {
        this._showWizardMsg("Both PEM certificate and private key are required.", false);
        return;
      }
      try {
        const resp = await fetch("/api/wizard/tls/custom", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ cert_pem: certPem, key_pem: keyPem }),
        });
        const data = await resp.json();
        if (!data.ok) {
          this._showWizardMsg(data.error || "Custom certificate invalid.", false);
        } else {
          this._showWizardMsg("Custom certificate saved. Restart container to activate.", true);
        }
      } catch (err) {
        this._showWizardMsg(`Error: ${err.message}`, false);
      }
    });

    // 5. Local Root CA
    document.getElementById("wizUseLocalCaBtn").addEventListener("click", async () => {
      const resp = await fetch("/api/wizard/tls/local-ca", { method: "POST" });
      const data = await resp.json();
      if (data.ok) {
        this._showWizardMsg("Local Root CA enabled (zero outbound internet contact).", true);
      }
    });

    // Finish Onboarding Wizard (either continue into Auth Setup or skip Auth)
    const completeOnboarding = async (continueToAuth) => {
      const selectedMode =
        document.querySelector('input[name="wizTlsMode"]:checked')?.value || "local_ca";
      const payload = {
        tls_mode: selectedMode,
        media_server: document.getElementById("wizMediaServer").value,
        media_server_url: document.getElementById("wizMediaUrl").value.trim(),
        media_server_key: document.getElementById("wizMediaKey").value.trim(),
        media_path_map: document.getElementById("wizPathMap").value.trim(),
      };
      const resp = await fetch("/api/wizard/complete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (resp.ok) {
        this.wizardDialog.close();
        if (this.onSettingsUpdated) await this.onSettingsUpdated({ skipAuthWarning: continueToAuth });
        if (continueToAuth && this.onOnboardingAuthStep) {
          await this.onOnboardingAuthStep();
        }
      }
    };

    document.getElementById("wizFinishBtn").addEventListener("click", () => completeOnboarding(true));
    document.getElementById("wizFinishSkipAuthBtn").addEventListener("click", () => completeOnboarding(false));
  }

  _bindSettingsEvents() {
    document.getElementById("openSettingsBtn").addEventListener("click", () => this.openSettings());

    document.getElementById("reopenWizardBtn").addEventListener("click", () => {
      this.settingsDialog.close();
      this.openWizard();
    });

    document.getElementById("testMediaConnBtn").addEventListener("click", async () => {
      const out = document.getElementById("testMediaConnResult");
      out.textContent = "Testing...";
      try {
        const resp = await fetch("/api/system/network/test", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            media_server: document.getElementById("setMediaServer").value,
            media_server_url: document.getElementById("setMediaUrl").value.trim(),
            media_server_key: document.getElementById("setMediaKey").value.trim(),
          }),
        });
        const data = await resp.json().catch(() => ({}));
        if (resp.ok && data.ok) {
          out.textContent = `✅ Connected to ${data.server_name || "Server"} (${data.latency_ms}ms)`;
        } else {
          out.textContent = `❌ ${data.error || data.detail || `HTTP ${data.status_code ?? resp.status}`}`;
        }
      } catch (err) {
        out.textContent = `❌ ${err.message}`;
      }
    });

    document.getElementById("saveSettingsBtn").addEventListener("click", async () => {
      const payload = {
        media_server: document.getElementById("setMediaServer").value,
        media_server_url: document.getElementById("setMediaUrl").value.trim(),
        media_server_key: document.getElementById("setMediaKey").value.trim(),
        media_path_map: document.getElementById("setPathMap").value.trim(),
      };
      const resp = await fetch("/api/system/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (resp.ok) {
        this.settingsDialog.close();
        if (this.onSettingsUpdated) await this.onSettingsUpdated();
      }
    });
  }

  async openWizard() {
    try {
      const resp = await fetch("/api/wizard/status");
      if (resp.ok) {
        const data = await resp.json();
        const s = data.settings || {};
        if (s.tls_domain) {
          document.getElementById("wizDoDomain").value = s.tls_domain;
          document.getElementById("wizDnsDomain").value = s.tls_domain;
          document.getElementById("wizHttpDomain").value = s.tls_domain;
        }
        if (s.letsencrypt_email) {
          document.getElementById("wizDoEmail").value = s.letsencrypt_email;
          document.getElementById("wizDnsEmail").value = s.letsencrypt_email;
          document.getElementById("wizHttpEmail").value = s.letsencrypt_email;
        }
        if (data.detected_ips?.length) {
          document.getElementById("wizDoTargetIp").value = data.detected_ips[0];
        }
        if (s.media_server) document.getElementById("wizMediaServer").value = s.media_server;
        if (s.media_server_url) document.getElementById("wizMediaUrl").value = s.media_server_url;
        if (s.media_path_map) document.getElementById("wizPathMap").value = s.media_path_map;
      }
    } catch (_) {}
    if (!this.wizardDialog.open) this.wizardDialog.showModal();
  }

  async openSettings() {
    try {
      const resp = await fetch("/api/system/status");
      if (resp.ok) {
        const data = await resp.json();
        const s = data.settings || {};
        document.getElementById("setMediaServer").value =
          s.normalized_media_server === "emby"
            ? "Emby"
            : s.normalized_media_server === "jellyfin"
              ? "Jellyfin"
              : "";
        document.getElementById("setMediaUrl").value = s.media_server_url || "";
        document.getElementById("setMediaKey").value = "";
        document.getElementById("setKeyStatus").textContent = s.has_media_server_key
          ? "(Saved)"
          : "(Not set)";
        document.getElementById("setPathMap").value = s.media_path_map || "";

        const tls = data.tls || {};
        document.getElementById("tlsStatusSummary").textContent =
          `Mode: ${tls.active_mode} | Subject: ${tls.subject} | Expires: ${tls.not_after} | Traefik Detected: ${
            tls.behind_traefik ? "Yes (Port 80 Proxy Active)" : "No (Direct HTTPS)"
          }`;
      }
    } catch (_) {}
    if (!this.settingsDialog.open) this.settingsDialog.showModal();
  }
}
