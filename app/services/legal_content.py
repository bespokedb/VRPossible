"""Shared legal, privacy, accessibility, security, cookie, and retention content.

Zero external dependencies so both FastAPI routes (app/routers/legal.py) and
the offline file:// standalone builder (app/services/standalone_builder.py)
share a single source of truth.
"""

from __future__ import annotations

EFFECTIVE_DATE = "December 1, 2026"

LEGAL_PAGES: dict[str, dict[str, str]] = {
    "privacy": {
        "title": "Privacy Policy",
        "heading": "Privacy Policy",
        "description": "Official Privacy Policy for VRPossible by BespokeDB.",
        "body_html": """
      <h2>1. Zero Telemetry &amp; Self-Hosted Architecture</h2>
      <p>VRPossible is a 100% self-hosted application operated on your own hardware (Unraid, TrueNAS SCALE, ZimaOS, or Docker). BespokeDB does <strong>not</strong> collect telemetry, analytics, crash reports, usage metrics, or information about your media library. All frontend assets are vendored locally inside the container with zero runtime CDN calls.</p>

      <h2>2. Data Stored Locally on Your Infrastructure</h2>
      <p>Configuration values you enter in the web UI (such as your Emby/Jellyfin URL, API key, TLS domain, or hardware defaults) are stored exclusively on your own disk in <code>/config/settings.json</code> (with <code>0600</code> permissions) and never transmitted to BespokeDB. Secrets such as API keys are redacted from browser API responses.</p>

      <h2>3. Optional External Connections</h2>
      <p>By default, VRPossible makes zero outbound internet connections. Outbound connections occur <strong>only</strong> when you explicitly enable an optional integration:</p>
      <ul>
        <li><strong>Self-Hosted Emby / Jellyfin:</strong> Communicates solely with the server URL you configure (with an in-app Incognito Mode toggle to suppress playback and watch-history reporting).</li>
        <li><strong>Let&rsquo;s Encrypt &amp; DigitalOcean DNS-01:</strong> Contacted only if you opt into automated Let&rsquo;s Encrypt certificate provisioning.</li>
      </ul>

      <h2>4. Zero Data Sale Policy</h2>
      <p><strong>We do not collect, sell, rent, or lease your personal data to any third parties.</strong> Because VRPossible runs entirely on your own server, you retain complete ownership and control of all files and configuration.</p>

      <h2>5. Your Rights (GDPR &amp; CCPA)</h2>
      <p>Because all data resides locally on your NAS and in your browser&rsquo;s <code>localStorage</code>, you can inspect, export, or permanently delete all data at any time by clearing browser storage or removing the <code>/config</code> volume.</p>

      <h2>Contact Us</h2>
      <p>If you have any questions about this Privacy Policy, please contact us at: <code>privacy@bespokedb.cloud</code></p>
    """,
    },
    "terms": {
        "title": "Terms of Service",
        "heading": "Terms of Service",
        "description": "Official Terms of Service for VRPossible by BespokeDB.",
        "body_html": """
      <h2>1. Eligibility</h2>
      <p>You must be at least 18 years of age or have reached the <strong>age of majority</strong> in your jurisdiction (whichever is greater) to deploy, access, or use VRPossible. By installing or using this software, you represent and warrant that you have reached the age of majority in your jurisdiction and have the legal capacity to agree to these Terms.</p>

      <h2>2. Acceptance of Terms &amp; Open-Source License</h2>
      <p>VRPossible is distributed under the <strong>MIT License</strong>. By deploying or using the container image or standalone offline HTML package, you agree to these Terms of Service in addition to the MIT License terms.</p>

      <h2>3. Acceptable Use</h2>
      <p>VRPossible is a self-hosted media player intended strictly for legally owned or authorized personal media libraries. You agree not to use the software for unlawful distribution of copyrighted material or any illegal activity.</p>

      <h2>4. Disclaimer of Warranties</h2>
      <p>The software is provided &ldquo;AS-IS&rdquo; and &ldquo;AS-AVAILABLE&rdquo;, without warranty of any kind, express or implied, including merchantability, fitness for a particular purpose, or non-infringement.</p>

      <h2>5. Limitation of Liability</h2>
      <p>In no event shall BespokeDB or its contributors be liable for any direct, indirect, incidental, special, or consequential damages arising from your use of VRPossible, including hardware compatibility issues, network configuration errors, or media server data loss.</p>

      <h2>6. Changes to These Terms</h2>
      <p>We may update these Terms in future releases of VRPossible. Continued use of updated releases constitutes acceptance of the revised Terms.</p>

      <h2>Contact Us</h2>
      <p>If you have any questions regarding these Terms, please contact us at: <code>support@bespokedb.cloud</code></p>
    """,
    },
    "accessibility": {
        "title": "Accessibility Statement",
        "heading": "Accessibility Statement",
        "description": "WCAG 2.1 Level AA Accessibility Statement for VRPossible by BespokeDB.",
        "body_html": """
      <h2>Our Commitment to Accessibility</h2>
      <p>BespokeDB is committed to making VRPossible accessible and usable for everyone. If you experience difficulty navigating the player, dialogs, or library controls, or notice any feature that is not fully accessible to assistive technologies, please let us know.</p>

      <h2>Target Standard</h2>
      <p>We strive to conform to the <strong>Web Content Accessibility Guidelines (WCAG) 2.1 Level AA</strong>, including:</p>
      <ul>
        <li>Full keyboard operability (<code>Tab</code> navigation, visible high-contrast focus outlines, and documented keyboard shortcuts).</li>
        <li>Semantic HTML landmarks (<code>&lt;header&gt;</code>, <code>&lt;main&gt;</code>, <code>&lt;footer&gt;</code>, native <code>&lt;dialog&gt;</code> modals) and a Skip-to-Player link.</li>
        <li>High-contrast dark palette exceeding WCAG 2.1 AA contrast ratios and full support for <code>prefers-reduced-motion</code>.</li>
        <li>ARIA labels, live status announcements, and accessible labels on all interactive controls.</li>
      </ul>

      <h2>Continuous Improvement</h2>
      <p>Accessibility is an ongoing commitment. We continuously audit VRPossible&rsquo;s UI and standalone offline player to keep controls inclusive across desktop and mobile devices.</p>

      <h2>Contact Us for Accommodations</h2>
      <p>If you encounter any accessibility barriers, please reach out with the specific page or feature so we can investigate and address it promptly:</p>
      <ul>
        <li><strong>Email:</strong> <code>accessibility@bespokedb.cloud</code></li>
      </ul>
    """,
    },
    "security": {
        "title": "Security Policy",
        "heading": "Security Policy",
        "description": "Official Security Policy and RFC 9116 vulnerability disclosure for VRPossible.",
        "body_html": """
      <h2>Our Commitment to Security</h2>
      <p>VRPossible is built with a security-first, offline-first design for self-hosted NAS environments.</p>

      <h2>Transport &amp; Container Security</h2>
      <ul>
        <li><strong>Post-Quantum Hardened TLS 1.3 Only (ML-KEM):</strong> Enforces TLS 1.3 exclusively (TLS 1.2 and older disabled) with Post-Quantum hybrid key exchange preferring <code>SecP384r1MLKEM1024</code> and negotiating <code>X25519MLKEM768</code> (no classical fallback, P-256 disabled), AEAD ciphers only (<code>TLS_AES_256_GCM_SHA384</code> &amp; <code>TLS_CHACHA20_POLY1305_SHA256</code>), ECDSA P-384 keys/CSRs (OpenSSL 3.5 ML-DSA ready), and <code>Strict-Transport-Security</code> (HSTS) headers on all HTTPS responses.</li>
        <li><strong>Port 80 Disabled by Default:</strong> Internal HTTP port 80 is 100% closed unless Traefik proxy mode is explicitly enabled (Let&rsquo;s Encrypt HTTP-01 binds port 80 ephemerally via <code>certbot --standalone</code> only during issuance and closes it immediately afterward).</li>
        <li><strong>Supply-Chain Verification:</strong> Zero Node.js / zero <code>npm</code> packages. All 4 vendored frontend assets are SHA-256 checksum verified during Docker build.</li>
        <li><strong>Secret Protection:</strong> Media server API keys and DigitalOcean tokens are stored with <code>0600</code> file permissions in <code>/config/settings.json</code> and redacted from all browser API responses.</li>
        <li><strong>Non-Root Runtime:</strong> Container processes drop privileges to configurable <code>PUID:PGID</code> via <code>gosu</code> with only <code>cap_net_bind_service</code> granted to Python.</li>
      </ul>

      <h2>Vulnerability Reporting</h2>
      <p>We adhere to the RFC 9116 <code>/.well-known/security.txt</code> standard. If you discover a security vulnerability in VRPossible, please disclose it privately rather than opening a public issue.</p>
      <ul>
        <li><strong>Reporting:</strong> Email findings and reproduction steps to <code>security@bespokedb.cloud</code>. We aim to acknowledge reports within 72 hours.</li>
        <li><strong>Note:</strong> VRPossible is a free, open-source project and does not currently offer monetary bug bounties.</li>
      </ul>
    """,
    },
    "cookie": {
        "title": "Cookie Policy",
        "heading": "Where is the Cookie Banner?",
        "description": "Cookie Policy for VRPossible - zero tracking or advertising cookies.",
        "body_html": """
      <h2>A Breath of Fresh Air</h2>
      <p>If you&rsquo;re wondering why you didn&rsquo;t have to click &ldquo;Accept All Cookies&rdquo; when opening VRPossible, it&rsquo;s because <strong>VRPossible sets zero tracking, advertising, analytics, or third-party cookies.</strong></p>

      <h2>What We Do Use</h2>
      <p>VRPossible uses browser <code>localStorage</code> exclusively on your own device to remember your explicit player preferences across page reloads:</p>
      <ul>
        <li>Selected Hardware Profile preset and optional Custom WebGL tuning parameters.</li>
        <li>Sticky <strong>Auto-Play</strong> and <strong>Incognito Mode</strong> toggle states.</li>
        <li>Dismissal preference for the HEVC hardware-decode notice.</li>
      </ul>
      <p>When authentication (Emby/Jellyfin pass-through, Local SQLite, or PIN) is enabled, VRPossible sets one strictly necessary functional session cookie (<code>vrpossible_session</code>, marked <code>HttpOnly; Secure; SameSite=Strict</code>) to keep you signed in across playback and library requests.</p>
      <p>None of these values are transmitted to BespokeDB or any external third party.</p>

      <h2>Why No Cookie Banner?</h2>
      <p>Under GDPR, ePrivacy, and CCPA, consent banners apply to non-essential tracking or advertising storage. Strictly functional, user-requested local UI preferences are exempt from consent banners.</p>
    """,
    },
    "retention": {
        "title": "Data Retention Schedule",
        "heading": "Data Retention Schedule",
        "description": "Data Retention Schedule for VRPossible by BespokeDB.",
        "body_html": """
      <p>VRPossible is self-hosted and stores zero user data on BespokeDB servers. All configuration and preference data stays strictly on your own hardware and browser under your direct control:</p>

      <div class="table-wrap">
        <table>
          <thead>
            <tr>
              <th>Data Category</th>
              <th>Where Stored</th>
              <th>Retention Period</th>
              <th>How to Delete</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td><strong>Browser UI Preferences</strong></td>
              <td>Browser <code>localStorage</code> (Hardware Profile, Auto-Play, Incognito, HEVC notice)</td>
              <td><span class="badge">Local Only</span></td>
              <td>Clear site data in your browser at any time.</td>
            </tr>
            <tr>
              <td><strong>Server Configuration &amp; Auth DB</strong></td>
              <td>Your NAS <code>/config/settings.json</code> &amp; <code>/config/vrpossible.db</code> (<code>0600</code>)</td>
              <td><span class="badge">User Controlled</span></td>
              <td>Edit in Settings, delete files, or set <code>RESET_AUTH=true</code> once to wipe auth.</td>
            </tr>
            <tr>
              <td><strong>TLS Certificates</strong></td>
              <td>Your NAS <code>/config/certs/</code></td>
              <td><span class="badge">User Controlled</span></td>
              <td>Remove files under <code>/config/certs/</code>.</td>
            </tr>
            <tr>
              <td><strong>Playback Progress</strong></td>
              <td>Your own Emby/Jellyfin server (disabled when Incognito Mode is on)</td>
              <td><span class="badge">Your Media Server</span></td>
              <td>Managed directly inside your Emby/Jellyfin server.</td>
            </tr>
          </tbody>
        </table>
      </div>

      <h2>Contact Us</h2>
      <p>Questions about data handling? Contact <code>privacy@bespokedb.cloud</code>.</p>
    """,
    },
}
