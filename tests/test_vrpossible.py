"""Automated verification suite for VRPossible backend, BIF/NFO, Traefik/Port 80, TLS & APIs."""

from __future__ import annotations

import datetime
import ssl
import struct
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient

from app.config import Settings, load_settings, save_settings
from app.main import create_app
from app.services.bif_reader import BIF_MAGIC, BifIndex, find_bif_for_video
from app.services.media_server import MediaServerClient, map_remote_path_to_local
from app.services.nfo_parser import detect_vr_projection, parse_nfo
from app.tls_manager import HSTS_HEADER_VALUE, TLSManager, build_hardened_ssl_context


def _make_synthetic_bif(frames: list[bytes], interval_ms: int = 10000) -> bytes:
    header = bytearray(64)
    header[0:8] = BIF_MAGIC
    struct.pack_into("<III", header, 8, 0, len(frames), interval_ms)
    table_size = (len(frames) + 1) * 8
    offset = 64 + table_size
    table = bytearray()
    for i, frame in enumerate(frames):
        table.extend(struct.pack("<II", i, offset))
        offset += len(frame)
    table.extend(struct.pack("<II", 0xFFFFFFFF, offset))
    return bytes(header) + bytes(table) + b"".join(frames)


def _make_self_signed_pem(cn: str = "test.local") -> tuple[str, str]:
    key = ec.generate_private_key(ec.SECP384R1())
    now = datetime.datetime.now(datetime.UTC)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(days=1))
        .not_valid_after(now + datetime.timedelta(days=30))
        .sign(key, hashes.SHA384())
    )
    return (
        cert.public_bytes(serialization.Encoding.PEM).decode("utf-8"),
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ).decode("utf-8"),
    )


class VRPossibleTestSuite(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.cfg_dir = self.root / "config"
        self.media_dir = self.root / "media"
        self.cfg_dir.mkdir()
        self.media_dir.mkdir()

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_config_defaults_and_secret_redaction(self) -> None:
        settings = load_settings(config_dir=str(self.cfg_dir))
        self.assertEqual(settings.media_server, "")
        self.assertEqual(settings.frontend_https_port, 443)
        self.assertEqual(settings.http_port, 80)

        save_settings(settings, {"media_server_key": "secret-api-key", "do_api_token": "dop_secret"})
        pub = settings.to_public_dict()
        self.assertEqual(pub["media_server_key"], "")
        self.assertEqual(pub["do_api_token"], "")
        self.assertTrue(pub["has_media_server_key"])
        self.assertTrue(pub["has_do_api_token"])

    def test_port80_disabled_by_default_and_hsts_and_hardened_ciphers(self) -> None:
        s = Settings(config_dir=str(self.cfg_dir), media_dir=str(self.media_dir))
        # Port 80 is 100% off by default (only enabled for Traefik)
        self.assertFalse(s.http_listener_enabled)
        self.assertTrue(Settings(config_dir=str(self.cfg_dir), traefik_enabled=True).http_listener_enabled)
        self.assertTrue(Settings(config_dir=str(self.cfg_dir), tls_mode="traefik").http_listener_enabled)
        self.assertFalse(Settings(config_dir=str(self.cfg_dir), traefik_enabled=True, http_port=0).http_listener_enabled)

        app = create_app(s)

        # 1. Plain HTTP without Traefik header is rejected (403, no redirect) and has no HSTS
        http_client = TestClient(app, base_url="http://192.168.1.50:8080")
        r_plain = http_client.get("/", follow_redirects=False)
        self.assertEqual(r_plain.status_code, 403)
        self.assertNotIn("strict-transport-security", r_plain.headers)

        # 2. Direct HTTPS response includes HSTS, strict CSP, and security headers
        https_client = TestClient(app, base_url="https://192.168.1.50")
        r_https = https_client.get("/api/system/health")
        self.assertEqual(r_https.status_code, 200)
        self.assertEqual(r_https.headers.get("strict-transport-security"), HSTS_HEADER_VALUE)
        self.assertEqual(r_https.headers.get("x-content-type-options"), "nosniff")
        csp = r_https.headers.get("content-security-policy", "")
        self.assertIn("script-src 'self'", csp)
        self.assertIn("frame-ancestors 'self'", csp)
        self.assertNotIn("unsafe-eval", csp)

        # 2b. RFC 9116 /.well-known/security.txt and dedicated legal/ADA pages
        r_sec_txt = https_client.get("/.well-known/security.txt")
        self.assertEqual(r_sec_txt.status_code, 200)
        self.assertIn("Contact: mailto:security@bespokedb.cloud", r_sec_txt.text)
        self.assertIn("Policy: https://192.168.1.50/security", r_sec_txt.text)
        for legal_path in ("/privacy", "/terms", "/accessibility", "/security", "/cookie", "/retention"):
            r_legal = https_client.get(legal_path)
            self.assertEqual(r_legal.status_code, 200, f"Failed legal page {legal_path}")
            self.assertEqual(r_legal.headers.get("strict-transport-security"), HSTS_HEADER_VALUE)

        # 3. Traefik proxy request (X-Forwarded-Proto: https) serves full app, HSTS, & skips TLS wizard
        r_traefik = http_client.get("/api/system/status", headers={"X-Forwarded-Proto": "https"})
        self.assertEqual(r_traefik.status_code, 200)
        self.assertEqual(r_traefik.headers.get("strict-transport-security"), HSTS_HEADER_VALUE)
        body = r_traefik.json()
        self.assertTrue(body["tls"]["behind_traefik"])
        self.assertEqual(body["tls"]["active_mode"], "traefik")
        self.assertFalse(body["tls"]["wizard_required"])

        # 4. Hardened SSLContext enforces strict TLS 1.3 only + ECDSA/ECDHE P-384 (no TLS 1.2, no P-256)
        tls = TLSManager(s)
        srv_cert, srv_key, ca_cert = tls.ensure_local_ca_cert()
        loaded_key = serialization.load_pem_private_key(srv_key.read_bytes(), password=None)
        self.assertIsInstance(loaded_key, ec.EllipticCurvePrivateKey)
        self.assertEqual(loaded_key.curve.name, "secp384r1")
        loaded_ca = x509.load_pem_x509_certificate(ca_cert.read_bytes())
        self.assertIsInstance(loaded_ca.public_key(), ec.EllipticCurvePublicKey)
        self.assertEqual(loaded_ca.public_key().curve.name, "secp384r1")

        ctx = build_hardened_ssl_context(srv_cert, srv_key)
        self.assertEqual(ctx.minimum_version, ssl.TLSVersion.TLSv1_3)
        self.assertEqual(ctx.maximum_version, ssl.TLSVersion.TLSv1_3)
        self.assertTrue(bool(ctx.options & ssl.OP_NO_COMPRESSION))
        self.assertTrue(bool(ctx.options & ssl.OP_CIPHER_SERVER_PREFERENCE))
        tls13_ciphers = [c for c in ctx.get_ciphers() if c["protocol"] == "TLSv1.3"]
        self.assertGreater(len(tls13_ciphers), 0)
        for cipher in tls13_ciphers:
            name = cipher["name"]
            self.assertTrue("GCM" in name or "POLY1305" in name, f"Non-AEAD cipher allowed: {name}")

    def test_media_server_polymorphic_emby_vs_jellyfin(self) -> None:
        s_emby = Settings(
            config_dir=str(self.cfg_dir),
            media_dir=str(self.media_dir),
            media_server="Emby",
            media_server_url="http://192.168.1.50:8096",
            media_server_key="emby-token",
        )
        c_emby = MediaServerClient(s_emby)
        self.assertEqual(c_emby.api_prefix, "/emby")
        self.assertEqual(c_emby.build_direct_stream_url("123"), "http://192.168.1.50:8096/emby/Videos/123/stream?static=true")
        self.assertEqual(c_emby._headers()["X-Emby-Token"], "emby-token")

        s_jf = Settings(
            config_dir=str(self.cfg_dir),
            media_dir=str(self.media_dir),
            media_server="Jellyfin",
            media_server_url="http://192.168.1.51:8096",
            media_server_key="jf-token",
        )
        c_jf = MediaServerClient(s_jf)
        self.assertEqual(c_jf.api_prefix, "")
        self.assertEqual(c_jf.build_direct_stream_url("456"), "http://192.168.1.51:8096/Videos/456/stream?static=true")
        self.assertIn('Token="jf-token"', c_jf._headers()["Authorization"])

    def test_nfo_parser_and_projection_detection(self) -> None:
        nfo_path = self.media_dir / "Sample_MKX200_8K.nfo"
        nfo_path.write_text(
            """<?xml version="1.0" encoding="utf-8"?>
            <movie>
              <title>Alpine Summit VR</title>
              <plot>Scenic 8K VR hike.</plot>
              <studio>VRStudio</studio>
              <year>2026</year>
              <genre>Nature</genre>
              <tag>8K</tag>
              <actor><name>Alex</name><role>Guide</role></actor>
              <fileinfo>
                <streamdetails>
                  <video>
                    <codec>hevc</codec>
                    <width>7680</width>
                    <height>3840</height>
                    <durationinseconds>900</durationinseconds>
                  </video>
                </streamdetails>
              </fileinfo>
              <chapters>
                <chapter><name>Intro</name><start>00:00:00</start></chapter>
                <chapter><name>Summit</name><start>00:05:30</start></chapter>
              </chapters>
            </movie>
            """,
            encoding="utf-8",
        )
        parsed = parse_nfo(nfo_path)
        self.assertEqual(parsed["title"], "Alpine Summit VR")
        self.assertEqual(parsed["video_stream"]["codec"], "hevc")
        self.assertEqual(parsed["video_stream"]["width"], 7680)
        self.assertEqual(len(parsed["chapters"]), 2)
        self.assertEqual(parsed["chapters"][1]["start_seconds"], 330.0)

        self.assertEqual(detect_vr_projection("Clip_MKX200_8K.mp4"), "FISHEYE_200_SBS")
        self.assertEqual(detect_vr_projection("Clip_RF52_SBS.mp4"), "FISHEYE_200_SBS")
        self.assertEqual(detect_vr_projection("Clip_fisheye190.mp4"), "FISHEYE_190_SBS")
        self.assertEqual(detect_vr_projection("Clip_360_TB.mp4"), "360_TB")
        self.assertEqual(detect_vr_projection("Clip_180_LR.mp4"), "180_SBS")

    def test_bif_reader_parsing_and_frame_extraction(self) -> None:
        vid = self.media_dir / "Demo_180_SBS.mp4"
        vid.write_bytes(b"0123456789" * 100)
        bif_path = self.media_dir / "Demo_180_SBS-320-10.bif"
        frames = [b"\xff\xd8FRAME0\xff\xd9", b"\xff\xd8FRAME1\xff\xd9", b"\xff\xd8FRAME2\xff\xd9"]
        bif_path.write_bytes(_make_synthetic_bif(frames, interval_ms=10000))

        found = find_bif_for_video(vid)
        self.assertEqual(found, bif_path)

        bif = BifIndex.from_file(bif_path)
        meta = bif.metadata()
        self.assertEqual(meta["image_count"], 3)
        self.assertEqual(meta["interval_seconds"], 10.0)
        self.assertEqual(bif.read_frame(1), b"\xff\xd8FRAME1\xff\xd9")
        self.assertEqual(bif.read_frame_at_seconds(22.0), b"\xff\xd8FRAME2\xff\xd9")
        self.assertTrue(bif.read_poster_frame().startswith(b"\xff\xd8"))

    def test_tls_local_ca_and_custom_cert_validation(self) -> None:
        s = Settings(config_dir=str(self.cfg_dir), media_dir=str(self.media_dir))
        tls = TLSManager(s)
        active = tls.ensure_boot_certs()
        self.assertEqual(active.mode, "local_ca")
        self.assertTrue(active.cert_path.is_file())
        self.assertTrue(active.key_path.is_file())
        self.assertTrue(tls.needs_first_run_wizard())
        self.assertFalse(tls.needs_first_run_wizard(behind_traefik=True))

        cert_pem, key_pem = _make_self_signed_pem("vr.example.io")
        res = tls.save_custom_cert(cert_pem, key_pem)
        self.assertTrue(res["ok"])
        self.assertEqual(tls.get_active_cert().mode, "custom")

        _, wrong_key = _make_self_signed_pem("other.local")
        bad = tls.save_custom_cert(cert_pem, wrong_key)
        self.assertFalse(bad["ok"])

    def test_api_local_browse_bif_206_range_and_incognito(self) -> None:
        sub = self.media_dir / "VRShows"
        sub.mkdir()
        vid = sub / "Ocean_180_SBS.mp4"
        payload = bytes(range(256)) * 40
        vid.write_bytes(payload)
        (sub / "Ocean_180_SBS-320-10.bif").write_bytes(
            _make_synthetic_bif([b"\xff\xd8IMG0\xff\xd9", b"\xff\xd8IMG1\xff\xd9"], interval_ms=5000)
        )
        (sub / "Ocean_180_SBS.nfo").write_text(
            "<movie><title>Ocean Dive VR</title><fileinfo><streamdetails><video><codec>hevc</codec><width>7680</width><height>3840</height></video></streamdetails></fileinfo></movie>",
            encoding="utf-8",
        )

        s = Settings(
            config_dir=str(self.cfg_dir),
            media_dir=str(self.media_dir),
            media_path_map=f"/data/vr:{self.media_dir}",
        )
        mapped = map_remote_path_to_local("/data/vr/VRShows/Ocean_180_SBS.mp4", s)
        self.assertEqual(mapped, vid.resolve())

        app = create_app(s)
        client = TestClient(app, base_url="https://testserver")

        r_root = client.get("/api/library/local/browse")
        self.assertEqual(r_root.status_code, 200)
        self.assertEqual(r_root.json()["folders"][0]["name"], "VRShows")

        r_sub = client.get("/api/library/local/browse", params={"path": "VRShows"})
        self.assertEqual(r_sub.status_code, 200)
        items = r_sub.json()["items"]
        self.assertEqual(len(items), 1)
        item = items[0]
        self.assertEqual(item["title"], "Ocean Dive VR")
        self.assertEqual(item["resolution"], "8K")
        self.assertTrue(item["has_bif"])
        self.assertTrue(item["has_nfo"])

        r_range = client.get(item["stream_url"], headers={"Range": "bytes=100-199"})
        self.assertEqual(r_range.status_code, 206)
        self.assertEqual(len(r_range.content), 100)
        self.assertEqual(r_range.content, payload[100:200])
        self.assertEqual(r_range.headers["content-range"], f"bytes 100-199/{len(payload)}")

        self.assertEqual(client.get(item["bif_meta_url"]).json()["image_count"], 2)
        self.assertEqual(client.get(f"{item['bif_frame_base']}/1").content, b"\xff\xd8IMG1\xff\xd9")
        self.assertTrue(client.get(item["poster_url"]).content.startswith(b"\xff\xd8"))

        r_incog = client.post(
            "/api/library/server/playback",
            json={"item_id": "999", "event": "start", "position_seconds": 12.5, "incognito": True},
        )
        self.assertEqual(r_incog.status_code, 200)
        self.assertTrue(r_incog.json()["skipped"])

        r_ca = client.get("/api/wizard/ca.crt")
        self.assertEqual(r_ca.status_code, 200)
        self.assertIn(b"BEGIN CERTIFICATE", r_ca.content)

        # Standalone file://-native HTML export has no ES module imports or /static/ server URLs
        r_sa = client.get("/api/system/standalone/download")
        self.assertEqual(r_sa.status_code, 200)
        self.assertIn("VRPossible-Standalone.html", r_sa.headers.get("content-disposition", ""))
        html = r_sa.text
        self.assertNotIn('type="module"', html)
        self.assertNotIn("/static/", html)
        self.assertIn("VRRenderer", html)
        self.assertIn("FISHEYE_200_SBS", html)

    def test_unraid_xml_template_is_well_formed(self) -> None:
        xml_path = Path(__file__).resolve().parent.parent / "deploy" / "unraid" / "vrpossible.xml"
        tree = ET.parse(str(xml_path))
        root = tree.getroot()
        self.assertEqual(root.findtext("Repository"), "ghcr.io/bespokedb/vrpossible:latest")
        self.assertEqual(
            root.findtext("Icon"),
            "https://raw.githubusercontent.com/bespokedb/VRPossible/main/assets/icon.png",
        )
        configs = {c.attrib.get("Target"): c for c in root.findall("Config")}
        # NIC configs removed; TRAEFIK_ENABLED defaults to false (port 80 100% off)
        self.assertNotIn("FRONTEND_INTERFACE", configs)
        self.assertNotIn("BACKEND_INTERFACE", configs)
        self.assertNotIn("ENABLE_HTTP_PORT", configs)
        self.assertEqual(configs["TRAEFIK_ENABLED"].attrib["Default"], "false")
        # RESET_AUTH must NEVER appear in default templates
        self.assertNotIn("RESET_AUTH", configs)
        # HTTP WebUI Port (80 -> 8080) present and visible
        self.assertEqual(configs["80"].attrib["Name"], "HTTP WebUI Port")
        self.assertEqual(configs["80"].attrib["Default"], "8080")
        self.assertEqual(configs["80"].attrib["Display"], "always")
        self.assertIn("Traefik", configs["80"].attrib["Description"])
        self.assertIn("HTTP-01", configs["80"].attrib["Description"])
        # Media path & generic Media Server intact
        self.assertEqual(configs["/media"].attrib["Default"], "/mnt/user/")
        self.assertEqual(configs["MEDIA_SERVER"].attrib["Default"], "")
        self.assertEqual(configs["MEDIA_SERVER"].attrib["Description"], "Enter Media Server: Emby, Jellyfin")
        self.assertEqual(configs["traefik.enable"].attrib["Default"], "false")
        self.assertEqual(configs["traefik.http.routers.vrpossible.rule"].attrib["Default"], "Host(`vr.example.io`)")

    def test_auth_modes_rate_limit_and_reset_auth(self) -> None:
        import os

        from app.services.auth_manager import AuthManager

        s = Settings(config_dir=str(self.cfg_dir), media_dir=str(self.media_dir))
        app = create_app(s)
        client = TestClient(app, base_url="https://192.168.1.50")

        # 1. Default open mode triggers unprotected warning when /media exists
        st = client.get("/api/auth/status").json()
        self.assertEqual(st["auth_mode"], "none")
        self.assertTrue(st["warning_required"])

        # Dismiss warning persists
        self.assertEqual(client.post("/api/auth/dismiss-warning").status_code, 200)
        self.assertFalse(client.get("/api/auth/status").json()["warning_required"])

        # 2. Configure PIN auth -> gates /api/library/local/browse -> rate-limits after 5 bad tries
        r_setup = client.post(
            "/api/auth/setup",
            json={"auth_mode": "pin", "pin": "1234", "allow_remember_me": True},
        )
        self.assertEqual(r_setup.status_code, 200)
        client.post("/api/auth/logout")
        self.assertEqual(client.get("/api/library/local/browse").status_code, 401)

        for _ in range(4):
            self.assertEqual(client.post("/api/auth/login", json={"pin": "0000"}).status_code, 401)
        self.assertEqual(client.post("/api/auth/login", json={"pin": "0000"}).status_code, 429)

        # Clear rate limit and log in cleanly with valid PIN + remember_me
        app.state.auth_manager.clear_failures("testclient")
        r_ok = client.post("/api/auth/login", json={"pin": "1234", "remember_me": True})
        self.assertEqual(r_ok.status_code, 200)
        self.assertEqual(client.get("/api/library/local/browse").status_code, 200)

        # 3. Switch to Local SQLite DB & verify RESET_AUTH=true wipes everything on restart
        r_sq = client.post(
            "/api/auth/setup",
            json={"auth_mode": "local_sqlite", "admin_username": "boss", "admin_password": "secretpassword"},
        )
        self.assertEqual(r_sq.status_code, 200)
        self.assertTrue(app.state.auth_manager.has_local_users())

        os.environ["RESET_AUTH"] = "true"
        try:
            reset_mgr = AuthManager(load_settings(config_dir=str(self.cfg_dir)))
            self.assertEqual(reset_mgr.settings.auth_mode, "none")
            self.assertFalse(reset_mgr.has_local_users())
            self.assertFalse(reset_mgr.has_pin())
        finally:
            os.environ.pop("RESET_AUTH", None)


if __name__ == "__main__":
    unittest.main()
