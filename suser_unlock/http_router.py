"""Pure-Python HTTP/GDPR client for the TP-Link EB810v web interface.

Communicates directly with ``/cgi/getGDPRParm``, ``/cgi/getBusy``,
``/cgi_gdpr?9``, and ``/main/*`` using Python's standard library
(``urllib.request``, ``http.cookiejar``, ``ssl``) plus :mod:`suser_unlock.tp_crypto`.
No Microsoft Edge, Chrome, Chromium, or Playwright installation is required.
"""

from __future__ import annotations

import base64
import http.cookiejar
import json
import logging
import re
import ssl
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any

from .config import Settings
from .tp_crypto import TpEncryptor


@dataclass
class LoginResult:
    ok: bool
    user_type: str | None = None
    message: str = ""


@dataclass
class DmResult:
    ok: bool
    data: Any = None
    error: str | None = None

    @classmethod
    def from_raw(cls, raw: dict[str, Any] | None) -> DmResult:
        if not isinstance(raw, dict):
            return cls(False, error="unexpected dm result")
        if raw.get("ok"):
            return cls(True, data=raw.get("data"))
        if raw.get("timeout"):
            return cls(False, error="dm call timed out")
        return cls(
            False,
            error=str(raw.get("error") or raw.get("exception") or "dm call failed"),
        )


@dataclass
class HttpRouterSession:
    """Isolated HTTP cookie jar, TokenID, and GDPR encryptor for one session."""

    base_url: str
    opener: urllib.request.OpenerDirector
    encryptor: TpEncryptor | None = None
    token_id: str = "0"
    logged_in: bool = False
    cached_user_type: str | None = None
    extra_headers: dict[str, str] = field(default_factory=dict)


def _dut_prefilter(data: dict[str, Any] | None) -> dict[str, Any]:
    payload: dict[str, Any] = {}
    for k, v in (data or {}).items():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            payload[k] = str(v)
        else:
            payload[k] = v
    payload.setdefault("stack", "0,0,0,0,0,0")
    payload.setdefault("pstack", "0,0,0,0,0,0")
    return payload


def _parse_js_vars(body: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for match in re.finditer(
        r"""(?:var\s+|\$\.)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(?:"([^"]*)"|'([^']*)'|(-?\d+))""",
        body,
    ):
        name = match.group(1)
        val = (
            match.group(2)
            if match.group(2) is not None
            else (match.group(3) if match.group(3) is not None else match.group(4))
        )
        if val is not None:
            out[name] = val
    return out


class TpLinkHttpRouter:
    """Pure-Python session manager for TP-Link EB810v routers."""

    def __init__(self, settings: Settings, logger: logging.Logger) -> None:
        self.settings = settings
        self.logger = logger
        self._sessions: list[HttpRouterSession] = []
        self._ssl_ctx = ssl._create_unverified_context()

    # ------------------------------------------------------------------ lifecycle
    def __enter__(self) -> TpLinkHttpRouter:
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def start(self) -> None:
        """No-op for pure-Python HTTP mode (kept for RouterWeb parity)."""

    def close(self) -> None:
        for session in reversed(self._sessions):
            if session.logged_in:
                self.logout(session)
        self._sessions.clear()

    def _base_url(self, scheme: str = "https") -> str:
        return f"{scheme}://{self.settings.router}"

    def _build_opener(self) -> urllib.request.OpenerDirector:
        jar = http.cookiejar.CookieJar()
        return urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=self._ssl_ctx),
            urllib.request.HTTPHandler(),
            urllib.request.HTTPCookieProcessor(jar),
        )

    def new_session(self) -> HttpRouterSession:
        session = HttpRouterSession(
            base_url=self._base_url("https"),
            opener=self._build_opener(),
        )
        self._sessions.append(session)
        return session

    # ------------------------------------------------------------------ HTTP transport
    def _http_request(
        self,
        session: HttpRouterSession,
        method: str,
        path: str,
        *,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
        timeout: float = 15.0,
    ) -> tuple[int, str]:
        url = f"{session.base_url}{path}"
        origin = session.base_url
        req_headers = {
            "Referer": f"{origin}/",
            "Origin": origin,
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) suser-unlock/1.0",
        }
        if headers:
            req_headers.update(headers)
        req = urllib.request.Request(url, data=body, headers=req_headers, method=method)
        try:
            with session.opener.open(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return resp.status, raw
        except urllib.error.HTTPError as err:
            raw = ""
            try:
                raw = err.read().decode("utf-8", errors="replace")
            except Exception:
                pass
            finally:
                try:
                    err.close()
                except Exception:
                    pass
            return err.code, raw

    def _bootstrap_gdpr(self, session: HttpRouterSession) -> tuple[bool, str]:
        """Fetch GDPR RSA parameters; fall back to HTTP only if HTTPS handshake fails."""
        last_err = ""
        for scheme in ("https", "http"):
            session.base_url = self._base_url(scheme)
            try:
                status, body = self._http_request(
                    session,
                    "POST",
                    "/cgi/getGDPRParm",
                    body=b"",
                    headers={"Content-Type": "text/plain"},
                    timeout=10.0,
                )
            except Exception as exc:
                last_err = str(exc)
                continue
            if status != 200:
                last_err = f"HTTP {status} from /cgi/getGDPRParm"
                continue
            parsed = _parse_js_vars(body)
            nn = parsed.get("nn")
            ee = parsed.get("ee")
            seq = parsed.get("seq")
            if not (nn and ee and seq):
                last_err = "missing nn/ee/seq in /cgi/getGDPRParm response"
                continue
            session.encryptor = TpEncryptor(nn=nn, ee=ee, seq=seq)
            return True, ""
        return False, last_err or "could not reach router"

    def _check_busy(self, session: HttpRouterSession) -> dict[str, str]:
        try:
            status, body = self._http_request(
                session,
                "POST",
                "/cgi/getBusy",
                body=b"",
                headers={"Content-Type": "text/plain"},
                timeout=8.0,
            )
            if status == 200:
                return _parse_js_vars(body)
        except Exception:
            pass
        return {}

    def _gdpr_call(
        self,
        session: HttpRouterSession,
        operation: str,
        oid: str,
        data: dict[str, Any] | None = None,
        *,
        is_login: bool = False,
        timeout: float = 15.0,
    ) -> tuple[bool, int, str]:
        if session.encryptor is None:
            return False, 0, "GDPR encryptor not initialized"

        payload_obj = {
            "data": _dut_prefilter(data),
            "operation": operation,
            "oid": oid,
        }
        plaintext = json.dumps(payload_obj, separators=(",", ":")) + "\r\n"
        wire_body = session.encryptor.encrypt_payload(plaintext, is_login=is_login).encode("utf-8")

        try:
            status, resp_text = self._http_request(
                session,
                "POST",
                "/cgi_gdpr?9",
                body=wire_body,
                headers={
                    "Content-Type": "text/plain",
                    "TokenID": session.token_id,
                },
                timeout=timeout,
            )
        except Exception as exc:
            return False, 0, str(exc)

        if status != 200:
            return False, status, f"HTTP {status} from /cgi_gdpr?9"

        stripped = resp_text.strip()
        if not stripped:
            return False, status, "empty response from /cgi_gdpr?9"

        # Try decrypting; if router sent unencrypted JSON/JS (edge firmware), accept it cleanly.
        if stripped.startswith("{") or stripped.startswith("$.") or "var " in stripped[:40]:
            return True, status, stripped
        try:
            decrypted = session.encryptor.decrypt_response(stripped)
            return True, status, decrypted
        except Exception as exc:
            return False, status, f"failed to decrypt router response: {exc}"

    # ------------------------------------------------------------------ login
    def login(self, user: str, password: str, session: HttpRouterSession) -> LoginResult:
        """Log in once over HTTP/GDPR without launching any browser.

        Never retries a failed password attempt so the EB810v 5-failure lockout
        is never triggered.
        """
        ok, err = self._bootstrap_gdpr(session)
        if not ok or session.encryptor is None:
            return LoginResult(False, message=f"router bootstrap failed: {err}")

        session.encryptor.set_hash(user, password)

        # Match inline_11.js: if router reports isBusy=1 briefly, wait up to 2s once before login.
        for _ in range(2):
            busy = self._check_busy(session)
            if busy.get("isBusy") != "1":
                break
            time.sleep(1.0)

        login_data = {
            "UserName": base64.b64encode(user.encode("utf-8")).decode("ascii"),
            "Passwd": base64.b64encode(password.encode("utf-8")).decode("ascii"),
            "Action": "1",
        }
        ok, status, dec = self._gdpr_call(
            session,
            "cgi",
            "/cgi/login",
            login_data,
            is_login=True,
            timeout=float(self.settings.login_timeout),
        )
        if not ok:
            return LoginResult(False, message=dec or f"login HTTP error ({status})")

        vars_map = _parse_js_vars(dec)
        ret_str = vars_map.get("ret")
        if ret_str is not None and ret_str != "0":
            return LoginResult(False, message=f"login rejected (code={ret_str})")

        # Fetch post-login root page to retrieve TokenID (`var token="..."`).
        try:
            root_status, root_html = self._http_request(session, "GET", "/", timeout=15.0)
        except Exception as exc:
            return LoginResult(False, message=f"failed to load post-login page: {exc}")

        if root_status != 200:
            return LoginResult(False, message=f"post-login GET / returned HTTP {root_status}")

        token_match = re.search(r"""var\s+token\s*=\s*["']([^"']+)["']""", root_html)
        if token_match:
            session.token_id = token_match.group(1)
        elif 'id="pc-login-user"' in root_html or "/cgi/getGDPRParm" in root_html:
            return LoginResult(False, message="login did not establish an authenticated session")

        session.logged_in = True
        utype = self.user_type(session)
        session.cached_user_type = utype
        return LoginResult(True, utype, "ok")

    def user_type(self, session: HttpRouterSession) -> str | None:
        ok, _, dec = self._gdpr_call(session, "cgi", "/cgi/usertype")
        if ok:
            parsed = _parse_js_vars(dec)
            utype = parsed.get("userType")
            if utype:
                session.cached_user_type = utype
                return utype
        return session.cached_user_type

    def logout(self, session: HttpRouterSession) -> None:
        if not session.logged_in and session.encryptor is None:
            return
        try:
            self._gdpr_call(session, "cgi", "/cgi/logout", timeout=5.0)
        except Exception:
            pass
        finally:
            session.logged_in = False

    # ------------------------------------------------------------------ dm API
    def _dm_json_call(
        self,
        session: HttpRouterSession,
        operation: str,
        oid: str,
        data: dict[str, Any] | None = None,
        timeout: float = 15.0,
    ) -> DmResult:
        ok, _, dec = self._gdpr_call(session, operation, oid, data, is_login=False, timeout=timeout)
        if not ok:
            return DmResult(False, error=dec)
        try:
            parsed = json.loads(dec)
        except json.JSONDecodeError as exc:
            return DmResult(False, error=f"invalid JSON from router ({oid}): {exc}")

        if not isinstance(parsed, dict):
            return DmResult(False, error=f"unexpected response payload from {oid}")

        if parsed.get("success"):
            return DmResult(True, data=parsed.get("data"))

        err_code = parsed.get("errorcode")
        err_msg = parsed.get("error") or (f"errorcode={err_code}" if err_code is not None else "dm call failed")
        return DmResult(False, error=str(err_msg))

    def dm_get(self, session: HttpRouterSession, oid: str, data: dict[str, Any] | None = None) -> DmResult:
        return self._dm_json_call(session, "go", oid, data or {}, timeout=12.0)

    def dm_set(self, session: HttpRouterSession, oid: str, data: dict[str, Any]) -> DmResult:
        return self._dm_json_call(session, "so", oid, data, timeout=15.0)

    def dm_op(self, session: HttpRouterSession, oid: str) -> DmResult:
        return self._dm_json_call(session, "op", oid, {}, timeout=10.0)

    # ------------------------------------------------------------------ router data
    def user_cfg(self, session: HttpRouterSession) -> DmResult:
        return self.dm_get(session, "DEV2_USER_CFG")

    def ssh_cfg(self, session: HttpRouterSession) -> DmResult:
        return self.dm_get(session, "DEV2_SSH_CFG")

    def set_ssh_cfg(self, session: HttpRouterSession, enabled: bool, port: int = 22) -> DmResult:
        return self.dm_set(
            session,
            "DEV2_SSH_CFG",
            {
                "localEnabled": "1" if enabled else "0",
                "localPort": str(port),
            },
        )

    def telnet_cfg(self, session: HttpRouterSession) -> DmResult:
        return self.dm_get(session, "DEV2_TELNET_CFG")

    def set_telnet_cfg(self, session: HttpRouterSession, enabled: bool, port: int = 2323) -> DmResult:
        return self.dm_set(
            session,
            "DEV2_TELNET_CFG",
            {
                "telnetLocalEnabled": "1" if enabled else "0",
                "telnetLocalPort": str(port),
            },
        )

    def management_server(self, session: HttpRouterSession) -> DmResult:
        return self.dm_get(
            session,
            "DEV2_MANAGEMENT_SERVER",
            {
                "URL": "",
                "periodicInformEnable": "",
                "periodicInformInterval": "",
                "X_TP_UrlSetByManual": "",
            },
        )

    def management_server_full(self, session: HttpRouterSession) -> DmResult:
        """Read all exposed fields from DEV2_MANAGEMENT_SERVER."""
        return self.dm_get(session, "DEV2_MANAGEMENT_SERVER")

    def set_management_server_data(self, session: HttpRouterSession, data: dict[str, Any]) -> DmResult:
        """Update specific DEV2_MANAGEMENT_SERVER fields."""
        return self.dm_set(session, "DEV2_MANAGEMENT_SERVER", data)

    def set_management_server(
        self,
        session: HttpRouterSession,
        url: str,
        interval: int,
        manual: bool = True,
        enabled: bool = True,
    ) -> DmResult:
        data: dict[str, Any] = {
            "URL": url,
            "periodicInformEnable": "1" if enabled else "0",
            "periodicInformInterval": str(interval),
        }
        if manual:
            data["X_TP_UrlSetByManual"] = "1"
        return self.dm_set(session, "DEV2_MANAGEMENT_SERVER", data)

    def restore_management(self, session: HttpRouterSession, previous: dict[str, Any]) -> bool:
        """Put the management server settings captured before the unlock back."""
        url = previous.get("URL")
        if not url:
            self.logger.warning("previous management server has no URL; nothing to restore")
            return False

        data: dict[str, Any] = {
            "URL": str(url),
            "periodicInformInterval": str(previous.get("periodicInformInterval") or "3600"),
        }
        if previous.get("periodicInformEnable") is not None:
            data["periodicInformEnable"] = str(previous["periodicInformEnable"])
        if previous.get("X_TP_UrlSetByManual") is not None:
            data["X_TP_UrlSetByManual"] = str(previous["X_TP_UrlSetByManual"])

        result = self.dm_set(session, "DEV2_MANAGEMENT_SERVER", data)
        if not result.ok:
            self.logger.warning("management server restore failed: %s", result.error)
            return False
        return True

    def page_statuses(self, session: HttpRouterSession, names: list[str]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for name in names:
            try:
                status, _ = self._http_request(
                    session,
                    "GET",
                    f"/main/{name}",
                    headers={
                        "X-Requested-With": "XMLHttpRequest",
                        "TokenID": session.token_id,
                    },
                    timeout=10.0,
                )
                out[name] = status
            except Exception as exc:
                out[name] = str(exc)
        return out
