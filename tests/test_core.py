from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from suser_unlock.acs import AcsResult, CwmpAcs, _xml_envelope
from suser_unlock.cli import build_parser
from suser_unlock.config import Settings, load_ui_preferences, save_ui_preferences
from suser_unlock.net import preflight_check, suggest_acs_port
from suser_unlock.ui_server import UiController, _UiHttpServer
from suser_unlock.workflow import (
    analyze_discovery,
    find_pending_restore,
    redact_user_cfg,
    update_cwmp_settings,
)


class SettingsTests(unittest.TestCase):
    def test_valid_settings(self) -> None:
        Settings(
            admin_user="sUser",
            admin_password="secret",
            new_password="YeniSifre123",
        ).validate()

    def test_short_password_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            Settings(
                admin_user="sUser",
                admin_password="secret",
                new_password="kisa",
            ).validate()

    def test_password_with_space_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            Settings(
                admin_user="sUser",
                admin_password="secret",
                new_password="bosluk var 123",
            ).validate()

    def test_missing_admin_password_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            Settings(new_password="YeniSifre123").validate()

    def test_load_rejects_unknown_keys(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            path.write_text(json.dumps({"router": "192.168.0.1", "typo": 1}), encoding="utf-8")
            with self.assertRaises(ValueError):
                Settings.load(path)


class RedactionTests(unittest.TestCase):
    def test_passwords_are_masked(self) -> None:
        source = {
            "adminName": "sUser",
            "adminPwd": "secret",
            "userPwd": "secret2",
            "rootPwd": "",
            "adminPwdBackup": "backup",
            "stack": "0,0",
        }
        cleaned = redact_user_cfg(source)
        self.assertEqual(cleaned["adminPwd"], "***")
        self.assertEqual(cleaned["userPwd"], "***")
        self.assertEqual(cleaned["adminPwdBackup"], "***")
        self.assertEqual(cleaned["rootPwd"], "")
        self.assertEqual(cleaned["adminName"], "sUser")
        self.assertEqual(cleaned["stack"], "0,0")

    def test_non_dict_is_returned_unchanged(self) -> None:
        self.assertEqual(redact_user_cfg("x"), "x")
        self.assertIsNone(redact_user_cfg(None))


class AcsTests(unittest.TestCase):
    def test_envelope_echoes_message_id(self) -> None:
        xml = _xml_envelope("urn:dslforum-org:cwmp-1-0", "<cwmp:Test/>", "1011")
        self.assertIn('xmlns:cwmp="urn:dslforum-org:cwmp-1-0"', xml)
        self.assertIn('<cwmp:ID soap-env:mustUnderstand="1">1011</cwmp:ID>', xml)
        self.assertIn("<cwmp:Test/>", xml)

    def test_result_requires_status_zero(self) -> None:
        self.assertTrue(AcsResult(informed=True, spv_status=0).ok)
        self.assertFalse(AcsResult(informed=True, spv_status=9001).ok)
        self.assertFalse(AcsResult(informed=False, spv_status=0).ok)
        self.assertFalse(AcsResult(informed=True, spv_status=0, fault=9001).ok)

    def test_dynamic_username_matching_selects_target_instance(self) -> None:
        import http.client
        import logging

        logger = logging.getLogger("test-acs-dynamic")
        logger.addHandler(logging.NullHandler())
        acs = CwmpAcs(
            port=0,
            bind_ip="127.0.0.1",
            instance=2,
            new_password="YeniSifre123",
            logger=logger,
            target_username="sUser",
        )
        acs.start()
        try:
            port = acs._server.server_address[1]  # type: ignore[union-attr]
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)

            inform_xml = (
                '<soap-env:Envelope xmlns:soap-env="http://schemas.xmlsoap.org/soap/envelope/" '
                'xmlns:cwmp="urn:dslforum-org:cwmp-1-0">'
                "<soap-env:Header><cwmp:ID>42</cwmp:ID></soap-env:Header>"
                "<soap-env:Body><cwmp:Inform><EventCode>2 PERIODIC</EventCode></cwmp:Inform></soap-env:Body>"
                "</soap-env:Envelope>"
            )
            conn.request("POST", "/", body=inform_xml, headers={"Content-Type": "text/xml"})
            r1 = conn.getresponse()
            self.assertEqual(r1.status, 200)
            self.assertIn("<cwmp:ID soap-env:mustUnderstand=\"1\">42</cwmp:ID>", r1.read().decode("utf-8"))

            conn.request("POST", "/", body="")
            r2 = conn.getresponse()
            self.assertEqual(r2.status, 200)
            self.assertIn("<cwmp:GetParameterNames>", r2.read().decode("utf-8"))

            gpn_resp = (
                "<soap-env:Body><cwmp:GetParameterNamesResponse><ParameterList>"
                "<ParameterInfoStruct><Name>InternetGatewayDevice.User.1.</Name></ParameterInfoStruct>"
                "<ParameterInfoStruct><Name>InternetGatewayDevice.User.3.</Name></ParameterInfoStruct>"
                "</ParameterList></cwmp:GetParameterNamesResponse></soap-env:Body>"
            )
            conn.request("POST", "/", body=gpn_resp)
            r3 = conn.getresponse()
            r3_body = r3.read().decode("utf-8")
            self.assertEqual(r3.status, 200)
            self.assertIn("<cwmp:GetParameterValues>", r3_body)
            self.assertIn("InternetGatewayDevice.User.3.Username", r3_body)

            gpv_resp = (
                "<soap-env:Body><cwmp:GetParameterValuesResponse><ParameterList>"
                "<ParameterValueStruct><Name>InternetGatewayDevice.User.1.Username</Name><Value>user</Value></ParameterValueStruct>"
                "<ParameterValueStruct><Name>InternetGatewayDevice.User.3.Username</Name><Value>sUser</Value></ParameterValueStruct>"
                "</ParameterList></cwmp:GetParameterValuesResponse></soap-env:Body>"
            )
            conn.request("POST", "/", body=gpv_resp)
            r4 = conn.getresponse()
            r4_body = r4.read().decode("utf-8")
            self.assertEqual(r4.status, 200)
            self.assertIn("InternetGatewayDevice.User.3.Password", r4_body)

            spv_resp = "<soap-env:Body><cwmp:SetParameterValuesResponse><Status>0</Status></cwmp:SetParameterValuesResponse></soap-env:Body>"
            conn.request("POST", "/", body=spv_resp)
            r5 = conn.getresponse()
            r5.read()
            self.assertEqual(r5.status, 204)
            conn.close()

            res = acs.result()
            self.assertTrue(res.ok)
            self.assertEqual(res.instance, 3)
            self.assertEqual(res.user_map, {1: "user", 3: "sUser"})
        finally:
            acs.stop()


class DiscoveryTests(unittest.TestCase):
    def test_discovery_summarizes_user_and_superadmin_roles(self) -> None:
        standard = analyze_discovery(
            {
                "login": {"ok": True, "user_type": "User", "message": "ok"},
                "user_cfg": {"adminName": "sUser", "adminPwd": "***", "adminDefaultPwdSign": "0"},
                "management_server": {"URL": "https://acs.example:7547/"},
                "pages": {"cwmp.htm": 200},
            }
        )
        self.assertFalse(standard["already_superadmin"])
        self.assertTrue(standard["superadmin_exists"])
        self.assertEqual(standard["admin_default_pwd_sign"], "0")
        self.assertEqual(standard["detected_superadmin_user"], "sUser")
        self.assertTrue(standard["can_unlock_via_tr069"])
        self.assertIn("kayıtlı", standard["summary"])

        superadmin = analyze_discovery(
            {
                "login": {"ok": True, "user_type": "Admin", "message": "ok"},
                "user_cfg": {"adminName": "sUser", "adminPwd": "***"},
                "management_server": {"URL": "https://acs.example:7547/"},
                "pages": {"cwmp.htm": 200},
            }
        )
        self.assertTrue(superadmin["already_superadmin"])
        self.assertIn("süper yönetici", superadmin["summary"])

    def test_service_cli_flags_and_port_validation(self) -> None:
        parser = build_parser()
        args = parser.parse_args(
            [
                "services",
                "--admin-password",
                "secret",
                "--ssh-enable",
                "--ssh-port",
                "22",
                "--telnet-enable",
                "--telnet-port",
                "2323",
            ]
        )
        self.assertTrue(args.ssh_enable)
        self.assertEqual(args.ssh_port, 22)
        self.assertTrue(args.telnet_enable)
        self.assertEqual(args.telnet_port, 2323)

        with self.assertRaises(ValueError):
            Settings(admin_password="secret", ssh_port=70000).validate(require_new_password=False)

        with tempfile.TemporaryDirectory() as directory:
            ctrl = UiController(data_dir=directory)
            ok_empty, err_empty = ctrl.start_job(
                "services",
                {"admin_password": "secret", "ssh_enable": None, "telnet_enable": None},
            )
            self.assertFalse(ok_empty)
            self.assertIn("En az bir servis", err_empty["error"])

            ok_dry, started = ctrl.start_job(
                "services",
                {
                    "admin_password": "secret",
                    "ssh_enable": True,
                    "ssh_port": 22,
                    "telnet_enable": True,
                    "telnet_port": 2323,
                    "dry_run": True,
                },
            )
            self.assertTrue(ok_dry)
            self.assertIn("job", started)
            deadline = time.time() + 5
            while time.time() < deadline:
                st = ctrl.get_state()
                if st["running_job"] is None and st["last_result"] is not None:
                    self.assertTrue(st["last_result"]["ok"])
                    break
                time.sleep(0.05)

            rev_args = parser.parse_args(["revert", "--admin-password", "secret", "--dry-run"])
            self.assertEqual(rev_args.command, "revert")
            self.assertTrue(rev_args.dry_run)

            ok_rev, started_rev = ctrl.start_job(
                "revert",
                {"admin_password": "secret", "dry_run": True},
            )
            self.assertTrue(ok_rev)
            self.assertIn("job", started_rev)
            deadline = time.time() + 5
            while time.time() < deadline:
                st = ctrl.get_state()
                if st["running_job"] is None and st["last_result"] and st["last_result"]["kind"] == "revert":
                    self.assertTrue(st["last_result"]["ok"])
                    break
                time.sleep(0.05)

    def test_cwmp_update_validation_and_redacted_diagnostics(self) -> None:
        with self.assertRaises(ValueError):
            update_cwmp_settings(
                Settings(admin_password="secret"),
                {"periodic_inform_interval": 2},
            )

        with tempfile.TemporaryDirectory() as directory:
            ctrl = UiController(data_dir=directory)
            ok_empty, err_empty = ctrl.start_job("cwmp", {"admin_password": "secret"})
            self.assertFalse(ok_empty)
            self.assertIn("CWMP", err_empty["error"])

            ok_cwmp, _ = ctrl.start_job(
                "cwmp",
                {
                    "admin_password": "secret",
                    "dry_run": True,
                    "cwmp_updates": {"url": "https://acs.example:7547/", "periodic_inform_interval": 60},
                },
            )
            self.assertTrue(ok_cwmp)
            deadline = time.time() + 5
            while time.time() < deadline:
                st = ctrl.get_state()
                if st["running_job"] is None and st["last_result"] and st["last_result"]["kind"] == "cwmp":
                    self.assertTrue(st["last_result"]["ok"])
                    break
                time.sleep(0.05)

            ctrl._last_result = {
                "ok": True,
                "result": {
                    "cwmp_full": {
                        "url": "https://acs.example:7547/",
                        "password": "cwmp-secret-value",
                        "connection_request_password": "cr-secret-value",
                    }
                },
            }
            diag = ctrl.build_diagnostics()
            cwmp_diag = diag["last_result"]["result"]["cwmp_full"]
            self.assertEqual(cwmp_diag["password"], "***")
            self.assertEqual(cwmp_diag["connection_request_password"], "***")


class UiSupportTests(unittest.TestCase):
    def test_ui_preferences_never_persist_passwords(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            prefs_path = Path(directory) / "preferences.json"
            saved = save_ui_preferences(
                {
                    "router": "192.168.1.1",
                    "admin_user": "sUser",
                    "admin_password": "secret-password",
                    "new_password": "another-secret",
                },
                prefs_path,
            )
            self.assertEqual(saved["router"], "192.168.1.1")
            self.assertNotIn("admin_password", saved)
            self.assertNotIn("new_password", saved)

            raw_text = prefs_path.read_text(encoding="utf-8")
            self.assertNotIn("secret-password", raw_text)
            self.assertNotIn("another-secret", raw_text)
            reloaded = load_ui_preferences(prefs_path)
            self.assertEqual(reloaded["router"], "192.168.1.1")
            self.assertEqual(reloaded["admin_user"], "sUser")

    def test_find_pending_restore_detects_unrestored_only(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            state_file = Path(directory) / "suser_unlock.restore.json"
            state_file.write_text(
                json.dumps(
                    {
                        "status": "failed",
                        "restored": False,
                        "router": "192.168.0.1",
                        "previous_management": {"URL": "https://acs.isp.example:7547/"},
                    }
                ),
                encoding="utf-8",
            )
            pending = find_pending_restore([state_file])
            self.assertIsNotNone(pending)
            self.assertEqual(pending["previous_url"], "https://acs.isp.example:7547/")

            state_file.write_text(
                json.dumps(
                    {
                        "status": "restored",
                        "restored": True,
                        "previous_management": {"URL": "https://acs.isp.example:7547/"},
                    }
                ),
                encoding="utf-8",
            )
            self.assertIsNone(find_pending_restore([state_file]))

    def test_preflight_and_suggest_port(self) -> None:
        port = suggest_acs_port(48900)
        self.assertIsNotNone(port)
        info = preflight_check("127.0.0.1", acs_port=48900)
        self.assertIn("router", info)
        self.assertIn("local_ip", info)
        self.assertIn("acs_port", info)
        self.assertIn("browser", info)
        self.assertTrue(info["browser"]["ready"])
        self.assertEqual(info["browser"]["mode"], "pure-python")


class UiServerTests(unittest.TestCase):
    def test_server_auth_static_and_dry_run_unlock(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            ctrl = UiController(data_dir=directory)
            server = _UiHttpServer(("127.0.0.1", 0), ctrl)
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{port}"
                # Static HTML injects session token and favicon endpoints serve sansur_net icons
                html = urlopen(f"{base}/").read().decode("utf-8")
                self.assertIn(ctrl.token, html)
                self.assertNotIn("__SUSER_TOKEN__", html)
                with urlopen(f"{base}/favicon.ico") as f_ico:
                    self.assertEqual(f_ico.status, 200)
                    self.assertGreater(len(f_ico.read()), 100)
                with urlopen(f"{base}/favicon.png") as f_png:
                    self.assertEqual(f_png.status, 200)
                    self.assertGreater(len(f_png.read()), 100)

                # Unauthorized API request is rejected
                with self.assertRaises(HTTPError) as ctx:
                    urlopen(f"{base}/api/state")
                self.assertEqual(ctx.exception.code, 401)
                ctx.exception.close()

                # Authorized API state works
                req = Request(f"{base}/api/state", headers={"X-Suser-Token": ctrl.token})
                with urlopen(req) as resp_state:
                    state = json.loads(resp_state.read().decode("utf-8"))
                self.assertIsNone(state["running_job"])

                # Path traversal on captures is rejected
                with self.assertRaises(HTTPError) as cap_ctx:
                    req_cap = Request(
                        f"{base}/api/captures/..%2Fpreferences.json",
                        headers={"X-Suser-Token": ctrl.token},
                    )
                    urlopen(req_cap)
                self.assertEqual(cap_ctx.exception.code, 404)
                cap_ctx.exception.close()

                # Dry-run unlock succeeds via background job
                unlock_req = Request(
                    f"{base}/api/unlock",
                    data=json.dumps(
                        {
                            "router": "192.168.0.1",
                            "admin_user": "admin",
                            "admin_password": "secret",
                            "new_password": "YeniSifre123",
                            "dry_run": True,
                        }
                    ).encode("utf-8"),
                    headers={
                        "X-Suser-Token": ctrl.token,
                        "Content-Type": "application/json",
                    },
                    method="POST",
                )
                resp = json.loads(urlopen(unlock_req).read().decode("utf-8"))
                self.assertIn("job", resp)

                deadline = time.time() + 5
                final_state = None
                while time.time() < deadline:
                    s_req = Request(f"{base}/api/state", headers={"X-Suser-Token": ctrl.token})
                    final_state = json.loads(urlopen(s_req).read().decode("utf-8"))
                    if final_state["running_job"] is None and final_state["last_result"] is not None:
                        break
                    time.sleep(0.05)

                self.assertIsNotNone(final_state)
                assert final_state is not None
                self.assertTrue(final_state["last_result"]["ok"])
                self.assertIn("dry-run", final_state["last_result"]["message"])
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=2)


class PurePythonRouterTests(unittest.TestCase):
    def test_aes128_fips197_vector_and_roundtrip(self) -> None:
        from suser_unlock.tp_crypto import aes_cbc_decrypt, aes_cbc_encrypt

        # FIPS-197 Appendix B: key, block, expected single-block ciphertext (CBC with all-zero IV).
        key = bytes.fromhex("2b7e151628aed2a6abf7158809cf4f3c")
        pt = bytes.fromhex("3243f6a8885a308d313198a2e0370734")
        iv = b"\x00" * 16
        ct = aes_cbc_encrypt(pt, key, iv)
        self.assertEqual(ct[:16].hex(), "3925841d02dc09fbdc118597196a0b32")
        self.assertEqual(aes_cbc_decrypt(ct, key, iv), pt)

        for sample in (b"", b"a", b"0123456789abcde", b"0123456789abcdef", b"0123456789abcdefX", "Türkçe şifre 🚀".encode()):
            enc = aes_cbc_encrypt(sample, key, iv)
            self.assertEqual(aes_cbc_decrypt(enc, key, iv), sample)

    def test_gdpr_rsa_sign_and_mock_router_lifecycle(self) -> None:
        import base64
        import hashlib
        import logging
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

        from suser_unlock.browser import RouterWeb
        from suser_unlock.tp_crypto import aes_cbc_decrypt, aes_cbc_encrypt

        # Test 512-bit RSA keypair: p * q > 2^504, gcd(e, phi) == 1.
        p = int("D436E99569FD3297C04056D8F2EF94647B7B5C2F5D4A3B891D6E9F01234567C7", 16)
        q = int("C982B3A1D7E4F590112233445566778899AABBCCDDEEFF0011223344556677BD", 16)

        def _next_prime(n: int) -> int:
            n |= 1
            while True:
                if all(n % small for small in (3, 5, 7, 11, 13, 17, 19, 23, 29, 31)):
                    # Deterministic small-round Miller-Rabin for unit test RSA prime.
                    d, s = n - 1, 0
                    while d % 2 == 0:
                        d //= 2
                        s += 1
                    ok = True
                    for a in (2, 3, 5, 7, 11):
                        x = pow(a, d, n)
                        if x in (1, n - 1):
                            continue
                        for _ in range(s - 1):
                            x = (x * x) % n
                            if x == n - 1:
                                break
                        else:
                            ok = False
                            break
                    if ok:
                        return n
                n += 2

        p = _next_prime(p)
        q = _next_prime(q)
        n = p * q
        e = 0x10001
        d = pow(e, -1, (p - 1) * (q - 1))
        nn_hex = f"{n:0128x}"
        ee_hex = f"{e:06x}"
        seq_base = 123456
        token_value = "tok-pure-python-42"
        state: dict[str, object] = {
            "aes_key": None,
            "aes_iv": None,
            "logged_in": False,
            "login_attempts": 0,
            "ssh_set": None,
        }

        def rsa_decrypt_chunks(sign_hex: str) -> str:
            raw_chunks = []
            for i in range(0, len(sign_hex), 128):
                c = int(sign_hex[i : i + 128], 16)
                m = pow(c, d, n)
                raw_chunks.append(m.to_bytes(64, "big").rstrip(b"\x00"))
            return b"".join(raw_chunks).decode("utf-8")

        class MockRouterHandler(BaseHTTPRequestHandler):
            def log_message(self, format, *args):
                return

            def _send(self, code: int, body: str, headers: dict[str, str] | None = None) -> None:
                data = body.encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(data)))
                if headers:
                    for k, v in headers.items():
                        self.send_header(k, v)
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                if not self.headers.get("Referer"):
                    self._send(406, "Missing Referer")
                    return
                if self.path == "/":
                    if state["logged_in"]:
                        self._send(200, f'<html><script>var token="{token_value}";</script></html>')
                    else:
                        self._send(200, '<html><input id="pc-login-user"/></html>')
                    return
                if self.path == "/main/cwmp.htm":
                    if self.headers.get("TokenID") == token_value:
                        self._send(200, "<div>cwmp</div>")
                    else:
                        self._send(406, "Forbidden")
                    return
                if self.path == "/main/missing.htm":
                    self._send(406, "Restricted")
                    return
                self._send(404, "Not found")

            def do_POST(self):
                if not self.headers.get("Referer"):
                    self._send(406, "Missing Referer")
                    return
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length).decode("utf-8", errors="replace")
                if self.path == "/cgi/getGDPRParm":
                    self._send(200, f'var ee="{ee_hex}";\nvar nn="{nn_hex}";\nvar seq="{seq_base}";\n$.ret=0;')
                    return
                if self.path == "/cgi/getBusy":
                    self._send(200, "var isLogined=0;\nvar isBusy=0;\n$.ret=0;")
                    return
                if self.path == "/cgi_gdpr?9":
                    parts = dict(line.split("=", 1) for line in body.strip().splitlines() if "=" in line)
                    sign_plain = rsa_decrypt_chunks(parts["sign"])
                    kv = dict(item.split("=", 1) for item in sign_plain.split("&") if "=" in item)
                    if "key" in kv and "iv" in kv:
                        state["aes_key"] = kv["key"].encode("utf-8")
                        state["aes_iv"] = kv["iv"].encode("utf-8")
                    key = state["aes_key"]
                    iv = state["aes_iv"]
                    assert isinstance(key, bytes) and isinstance(iv, bytes)
                    assert int(kv["s"]) == seq_base + len(parts["data"])
                    pt = aes_cbc_decrypt(base64.b64decode(parts["data"]), key, iv).decode("utf-8")
                    req = json.loads(pt)
                    op = req.get("operation")
                    oid = req.get("oid")
                    if oid == "/cgi/login":
                        state["login_attempts"] = int(state["login_attempts"]) + 1
                        u = base64.b64decode(req["data"]["UserName"]).decode("utf-8")
                        pw = base64.b64decode(req["data"]["Passwd"]).decode("utf-8")
                        expected_hash = hashlib.md5(b"sUserRoot2026").hexdigest()
                        resp_js = "$.ret=0;" if (u == "sUser" and pw == "Root2026" and kv["h"] == expected_hash) else "$.ret=71233;"
                        if resp_js == "$.ret=0;":
                            state["logged_in"] = True
                        ct = base64.b64encode(aes_cbc_encrypt(resp_js.encode("utf-8"), key, iv)).decode("ascii")
                        self._send(200, ct, {"Set-Cookie": "JSESSIONID=mock; Path=/"})
                        return
                    assert self.headers.get("TokenID") == token_value
                    if oid == "/cgi/usertype":
                        resp = 'var userType="Admin";\n$.ret=0;'
                    elif op == "go" and oid == "DEV2_USER_CFG":
                        resp = json.dumps({"success": True, "errorcode": 0, "data": {"adminName": "sUser", "adminDefaultPwdSign": "0"}})
                    elif op == "so" and oid == "DEV2_SSH_CFG":
                        state["ssh_set"] = req["data"]
                        resp = json.dumps({"success": True, "errorcode": 0, "data": {}})
                    elif oid == "/cgi/logout":
                        state["logged_in"] = False
                        resp = "$.ret=0;"
                    else:
                        resp = json.dumps({"success": False, "errorcode": 9805})
                    ct = base64.b64encode(aes_cbc_encrypt(resp.encode("utf-8"), key, iv)).decode("ascii")
                    self._send(200, ct)
                    return
                self._send(404, "Unknown")

        class QuietHttpServer(ThreadingHTTPServer):
            def handle_error(self, request, client_address):
                # Suppress expected handshake noise when probing https before http fallback.
                return

        srv = QuietHttpServer(("127.0.0.1", 0), MockRouterHandler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            import sys
            from unittest.mock import patch

            logger = logging.getLogger("test-http-router")
            logger.addHandler(logging.NullHandler())
            settings = Settings(router=f"127.0.0.1:{port}", headless=True)
            with patch.dict(sys.modules, {"playwright": None, "playwright.sync_api": None}):
                with RouterWeb(settings, logger) as web:
                    sess = web.new_session()
                    res = web.login("sUser", "Root2026", sess)
                    self.assertTrue(res.ok, res.message)
                    self.assertEqual(res.user_type, "Admin")

                    ucfg = web.user_cfg(sess)
                    self.assertTrue(ucfg.ok)
                    self.assertEqual(ucfg.data["adminName"], "sUser")

                    ssh = web.set_ssh_cfg(sess, True, 22)
                    self.assertTrue(ssh.ok)
                    self.assertEqual(state["ssh_set"]["localEnabled"], "1")
                    self.assertEqual(state["ssh_set"]["localPort"], "22")

                    statuses = web.page_statuses(sess, ["cwmp.htm", "missing.htm"])
                    self.assertEqual(statuses, {"cwmp.htm": 200, "missing.htm": 406})
                    web.logout(sess)
                    self.assertFalse(state["logged_in"])

                    # Failed login is attempted exactly once (lockout protection).
                    before_attempts = int(state["login_attempts"])
                    bad_sess = web.new_session()
                    bad_res = web.login("sUser", "WrongPass", bad_sess)
                    self.assertFalse(bad_res.ok)
                    self.assertEqual(int(state["login_attempts"]), before_attempts + 1)
        finally:
            srv.shutdown()
            srv.server_close()
            t.join(timeout=2)


class CrossPlatformBuildTests(unittest.TestCase):
    def test_ui_assets_load_via_package_resources(self) -> None:
        from suser_unlock.ui_server import _read_ui_asset

        for name in ("index.html", "app.css", "app.js", "sansur_net.ico", "sansur_net.png", "logo_dark.png", "logo_light.png"):
            content = _read_ui_asset(name)
            self.assertIsNotNone(content, f"missing asset: {name}")
            self.assertGreater(len(content or b""), 100)

    def test_zipapp_runs_cli_and_serves_ui_from_archive(self) -> None:
        import subprocess
        import sys
        import zipapp

        with tempfile.TemporaryDirectory() as directory:
            stage = Path(directory) / "stage"
            import shutil

            shutil.copytree(
                Path(__file__).resolve().parent.parent / "suser_unlock",
                stage / "suser_unlock",
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
            pyz = Path(directory) / "suser-unlock.pyz"
            zipapp.create_archive(
                stage,
                target=pyz,
                interpreter="/usr/bin/env python3",
                main="suser_unlock.cli:main",
                compressed=True,
            )
            help_proc = subprocess.run(
                [sys.executable, "-B", str(pyz), "--help"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(help_proc.returncode, 0, help_proc.stderr)
            self.assertIn("suser-unlock", help_proc.stdout)

            # Verify UI assets load cleanly when imported from the .pyz ziparchive.
            probe_code = (
                "from suser_unlock.ui_server import _read_ui_asset; "
                "assert b'__SUSER_TOKEN__' in _read_ui_asset('index.html'); "
                "print('ZIP_ASSETS_OK')"
            )
            env = dict(**__import__("os").environ)
            env["PYTHONPATH"] = str(pyz)
            asset_proc = subprocess.run(
                [sys.executable, "-B", "-c", probe_code],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(asset_proc.returncode, 0, asset_proc.stderr)
            self.assertIn("ZIP_ASSETS_OK", asset_proc.stdout)

    def test_launch_ui_falls_back_to_web_when_desktop_unavailable(self) -> None:
        from unittest.mock import patch

        from suser_unlock import ui_server

        with (
            patch("suser_unlock.desktop_ui.launch_desktop_ui", side_effect=RuntimeError("no display")),
            patch("suser_unlock.ui_server.serve_ui", return_value=0) as mock_serve,
        ):
            rc = ui_server.launch_ui()
        self.assertEqual(rc, 0)
        mock_serve.assert_called_once()

    def test_desktop_app_theme_and_probe_population(self) -> None:
        try:
            import tkinter as tk
        except ImportError:
            self.skipTest("tkinter not installed in this environment")

        try:
            root = tk.Tk()
        except tk.TclError as exc:
            self.skipTest(f"no graphical display available: {exc}")

        root.withdraw()
        try:
            from suser_unlock.desktop_ui import DesktopApp

            with tempfile.TemporaryDirectory() as directory:
                app = DesktopApp(root, data_dir=directory)
                self.assertIsNotNone(app._icon_photo)
                self.assertIsNotNone(app._brand_photo_dark)
                self.assertIsNotNone(app._brand_photo_light)
                self.assertEqual(app.theme_name, "dark")
                # Before login: Step 2 & Step 4 are locked, Step 1/3/5 are unlocked.
                self.assertFalse(app._step_unlocked(2)[0])
                self.assertFalse(app._step_unlocked(4)[0])
                self.assertTrue(app._step_unlocked(5)[0])
                app._on_nav_click(2)
                self.assertEqual(app.current_step, 1)

                # Standard User login unlocks Step 2 (sUser only) but keeps SSH/Telnet & CWMP locked.
                app._apply_probe_result(
                    {
                        "login": {"ok": True, "user_type": "User"},
                        "discovery": {
                            "login_ok": True,
                            "already_superadmin": False,
                            "can_unlock_via_tr069": True,
                            "summary": "Standart giriş yapıldı.",
                        },
                        "services": {
                            "ssh": {"readable": False, "enabled": None, "port": 22},
                            "telnet": {"readable": False, "enabled": None, "port": 2323},
                        },
                    }
                )
                self.assertTrue(app._step_unlocked(2)[0])
                self.assertFalse(app._step_unlocked(4)[0])
                self.assertFalse(app._ssh_allowed)
                self.assertFalse(app._telnet_allowed)
                self.assertFalse(app.sw_ssh.enabled)
                self.assertIsNone(app._base_payload()["ssh_enable"])

                app._toggle_theme()
                self.assertEqual(app.theme_name, "light")
                prefs = load_ui_preferences(Path(directory) / "preferences.json")
                self.assertEqual(prefs["theme"], "light")

                app._apply_probe_result(
                    {
                        "login": {"ok": True, "user_type": "Admin"},
                        "discovery": {
                            "login_ok": True,
                            "already_superadmin": True,
                            "can_unlock_via_tr069": True,
                            "summary": "Süper Yönetici oturumu doğrulandı.",
                        },
                        "services": {
                            "ssh": {"readable": True, "enabled": True, "port": 22},
                            "telnet": {"readable": True, "enabled": False, "port": 2323},
                        },
                        "cwmp_full": {
                            "enable_cwmp": True,
                            "periodic_inform_enable": True,
                            "periodic_inform_interval": 3600,
                            "url": "https://acs.example:7547/",
                            "username": "cpe-user",
                            "password": "cpe-password",
                            "connection_request_url": "http://192.0.2.10:7547/",
                            "connection_request_username": "cr-user",
                            "connection_request_password": "cr-password",
                        },
                    }
                )
                self.assertTrue(app._step_unlocked(2)[0])
                self.assertTrue(app._step_unlocked(4)[0])
                self.assertTrue(app._ssh_allowed)
                self.assertTrue(app._telnet_allowed)
                self.assertTrue(app.sw_ssh.enabled)
                self.assertEqual(app.var_cwmp_url.get(), "https://acs.example:7547/")
                self.assertEqual(app.var_cwmp_cr_user.get(), "cr-user")
                # Borderless flat cards (no nested wireframe boxes) & developer footer links
                self.assertEqual(int(app.cwmp_box.cget("highlightthickness")), 0)
                self.assertFalse(hasattr(app, "var_clock"))

                # All CWMP entries stay masked by default with always-visible toggle buttons.
                for key, (ent, eye_btn) in app._cwmp_fields.items():
                    self.assertEqual(ent.cget("show"), "•", f"expected {key} masked by default")
                    self.assertEqual(eye_btn.cget("text"), "Göster")
                    self.assertEqual(eye_btn.winfo_manager(), "pack")
                app._toggle_cwmp_field("password")
                self.assertEqual(app._cwmp_fields["password"][0].cget("show"), "")
                self.assertEqual(app._cwmp_fields["password"][1].cget("text"), "Gizle")
                app._toggle_cwmp_field("password")
                self.assertEqual(app._cwmp_fields["password"][0].cget("show"), "•")
                self.assertEqual(app._cwmp_fields["password"][1].cget("text"), "Göster")
                app._toggle_all_cwmp_vis()
                self.assertTrue(all(ent.cget("show") == "" for ent, _ in app._cwmp_fields.values()))
                self.assertEqual(app.btn_cwmp_eye_all.cget("text"), "Tümünü Gizle")
                app._toggle_all_cwmp_vis()
                self.assertTrue(all(ent.cget("show") == "•" for ent, _ in app._cwmp_fields.values()))
                self.assertEqual(app.btn_cwmp_eye_all.cget("text"), "Tümünü Göster")
                self.assertTrue(app.var_ssh_enable.get())
                self.assertFalse(app.var_telnet_enable.get())

                # Verify main card stays pinned and Step 2 does not bounce when content fits.
                app._show_step(1)
                root.update_idletasks()
                card_y_before = app.main_card.winfo_y()
                app._apply_preflight(
                    {
                        "platform": "win32",
                        "router": {"reachable": True, "ip": "192.168.0.1", "gateway": "192.168.0.1"},
                        "acs_port": {"port": 7547, "available": True, "suggested_port": 7547},
                        "local_ip": {"detected": "192.168.0.3", "interfaces": []},
                        "pending_restore": None,
                    }
                )
                root.update_idletasks()
                self.assertEqual(card_y_before, app.main_card.winfo_y())

                # Verify UiController step + job_done events flow into DesktopApp logs and phase pills.
                app._launch_job(
                    "services",
                    {
                        "router": "192.168.0.1",
                        "admin_user": "admin",
                        "admin_password": "secret",
                        "ssh_enable": True,
                        "dry_run": True,
                    },
                    jump_step3=True,
                )
                deadline = time.time() + 5
                while time.time() < deadline:
                    app._poll_events()
                    if app._active_job_id is None:
                        break
                    time.sleep(0.05)
                self.assertIsNone(app._active_job_id)
                self.assertEqual(app._result_state, "ok")
                self.assertGreater(len(app.txt_log.get("1.0", "end-1c").strip()), 0)

                app._closing = True
                app.ctrl.unsubscribe(app.event_queue)
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
