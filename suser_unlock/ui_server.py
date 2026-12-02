"""Local HTTP + Server-Sent Events (SSE) backend for the sUser Unlock UI."""

from __future__ import annotations

import importlib.resources
import json
import queue
import re
import secrets
import threading
import time
import webbrowser
from dataclasses import asdict
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .config import UI_DATA_DIR, Settings, load_ui_preferences, save_ui_preferences
from .logging_utils import close_logging, setup_logging
from .net import preflight_check
from .workflow import (
    WorkflowEvent,
    apply_router_services,
    find_pending_restore,
    probe_router,
    restore_from_state,
    revert_to_safe_defaults,
    unlock_suser,
    update_cwmp_settings,
    verify_credentials,
)

UI_STATIC_DIR = Path(__file__).parent / "ui"
_CAPTURE_NAME_RE = re.compile(r"^req_\d+\.xml$")


def _read_ui_asset(name: str) -> bytes | None:
    """Read a UI static asset across source tree, wheel, zipapp (.pyz), and frozen bundles."""

    try:
        pkg = __package__ or "suser_unlock"
        res = importlib.resources.files(pkg).joinpath("ui", name)
        return res.read_bytes()
    except Exception:
        pass
    disk_file = UI_STATIC_DIR / name
    if disk_file.is_file():
        return disk_file.read_bytes()
    return None


def _read_ui_asset(filename: str) -> bytes | None:
    """Load UI static files cleanly from filesystem, wheel, or zipapp (.pyz)."""
    direct = UI_STATIC_DIR / filename
    if direct.is_file():
        return direct.read_bytes()
    try:
        res = importlib.resources.files("suser_unlock").joinpath("ui", filename)
        if res.is_file():
            return res.read_bytes()
    except Exception:
        pass
    return None


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _serialize_unlock_result(result: Any) -> dict[str, Any]:
    acs_data = None
    if result.acs is not None:
        acs_data = {
            "informed": result.acs.informed,
            "user_names": list(result.acs.user_names),
            "user_map": {str(k): v for k, v in result.acs.user_map.items()},
            "instance": result.acs.instance,
            "spv_status": result.acs.spv_status,
            "fault": result.acs.fault,
            "error": result.acs.error,
            "serial": result.acs.serial,
            "product_class": result.acs.product_class,
            "events": list(result.acs.events),
            "ok": result.acs.ok,
        }
    return {
        "ok": result.ok,
        "message": result.message,
        "local_ip": result.local_ip,
        "acs_url": result.acs_url,
        "acs": acs_data,
        "verified": result.verified,
        "user_type": result.user_type,
        "previous_management": result.previous_management,
        "restored": result.restored,
        "state_path": result.state_path,
        "services": result.services,
    }


class UiController:
    """Thread-safe coordinator between HTTP/SSE clients and router workflows."""

    def __init__(self, data_dir: str | Path = UI_DATA_DIR) -> None:
        self.data_dir = Path(data_dir)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.prefs_file = self.data_dir / "preferences.json"
        self.token = secrets.token_urlsafe(24)

        self._lock = threading.Lock()
        self._running_job: dict[str, Any] | None = None
        self._last_result: dict[str, Any] | None = None
        self._failed_auth_count = 0
        self._event_seq = 0
        self._history: list[dict[str, Any]] = []
        self._subscribers: list[queue.Queue[dict[str, Any]]] = []

    def _broadcast(self, event_name: str, data: dict[str, Any]) -> None:
        with self._lock:
            self._event_seq += 1
            item = {"seq": self._event_seq, "event": event_name, "data": data}
            self._history.append(item)
            if len(self._history) > 400:
                self._history = self._history[-400:]
            subscribers = list(self._subscribers)
        for sub in subscribers:
            try:
                sub.put_nowait(item)
            except queue.Full:
                pass

    def subscribe(self, since_seq: int = 0) -> tuple[list[dict[str, Any]], queue.Queue[dict[str, Any]]]:
        q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=256)
        with self._lock:
            replay = [item for item in self._history if item["seq"] > since_seq]
            self._subscribers.append(q)
        return replay, q

    def unsubscribe(self, q: queue.Queue[dict[str, Any]]) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def get_state(self) -> dict[str, Any]:
        with self._lock:
            running = dict(self._running_job) if self._running_job else None
            last_result = dict(self._last_result) if self._last_result else None
            failed_auth = self._failed_auth_count
            seq = self._event_seq
        return {
            "running_job": running,
            "last_result": last_result,
            "failed_auth_count": failed_auth,
            "prefs": load_ui_preferences(self.prefs_file),
            "pending_restore": self.pending_restore(),
            "event_seq": seq,
            "data_dir": str(self.data_dir),
        }

    def pending_restore(self) -> dict[str, Any] | None:
        return find_pending_restore(
            [self.data_dir / "suser_unlock.restore.json", Path("suser_unlock.restore.json")]
        )

    def run_preflight(self, payload: dict[str, Any]) -> dict[str, Any]:
        prefs = load_ui_preferences(self.prefs_file)
        router = str(payload.get("router") or prefs.get("router") or "192.168.0.1").strip()
        try:
            acs_port = int(payload.get("acs_port") or prefs.get("acs_port") or 7547)
        except (TypeError, ValueError):
            acs_port = 7547
        bind_ip = payload.get("bind_ip")
        if bind_ip == "":
            bind_ip = None
        result = preflight_check(router=router, acs_port=acs_port, bind_ip=bind_ip)
        result["pending_restore"] = self.pending_restore()
        return result

    def save_prefs(self, payload: dict[str, Any]) -> dict[str, Any]:
        return save_ui_preferences(payload, self.prefs_file)

    def _build_settings(self, payload: dict[str, Any], *, state_file_override: str | None = None) -> Settings:
        prefs = load_ui_preferences(self.prefs_file)
        merged: dict[str, Any] = {**prefs}
        for key, value in payload.items():
            if value is not None:
                merged[key] = value
        if merged.get("bind_ip") == "":
            merged["bind_ip"] = None
        if state_file_override:
            merged["state_file"] = state_file_override
        settings = Settings.for_ui(self.data_dir, **merged)
        save_ui_preferences(merged, self.prefs_file)
        return settings

    def start_job(self, kind: str, payload: dict[str, Any]) -> tuple[bool, dict[str, Any]]:
        if kind not in ("unlock", "probe", "verify", "restore", "services", "revert", "cwmp"):
            return False, {"error": f"Bilinmeyen işlem türü: {kind}"}

        state_override: str | None = None
        if kind in ("restore", "revert"):
            pending = self.pending_restore()
            state_override = str(
                payload.get("state_file")
                or (pending["path"] if pending else self.data_dir / "suser_unlock.restore.json")
            )

        try:
            settings = self._build_settings(payload, state_file_override=state_override)
            if kind == "unlock":
                settings.validate(require_new_password=True)
            elif kind in ("probe", "restore", "revert"):
                settings.validate(require_new_password=False)
            elif kind == "cwmp":
                settings.validate(require_new_password=False)
                if not isinstance(payload.get("cwmp_updates"), dict) or not payload["cwmp_updates"]:
                    raise ValueError("Güncellenecek CWMP ayarları eksik")
            elif kind == "services":
                settings.validate(require_new_password=False)
                if settings.ssh_enable is None and settings.telnet_enable is None:
                    raise ValueError("En az bir servis (SSH veya Telnet) seçilmelidir")
            elif kind == "verify":
                user = str(payload.get("user") or settings.target_user).strip()
                password = str(payload.get("password") or settings.new_password or "")
                if not user or not password:
                    raise ValueError("Doğrulama için kullanıcı adı ve şifre gerekli")
        except Exception as exc:
            return False, {"error": str(exc)}

        with self._lock:
            if self._running_job is not None:
                return False, {
                    "error": f"Şu anda başka bir işlem sürüyor ({self._running_job['kind']})."
                }
            job_id = secrets.token_hex(6)
            self._running_job = {
                "id": job_id,
                "kind": kind,
                "started_at": _utc_now(),
            }
            job_snapshot = dict(self._running_job)

        self._broadcast("job_started", job_snapshot)
        thread = threading.Thread(
            target=self._run_worker,
            args=(job_id, kind, settings, payload),
            daemon=True,
            name=f"suser-job-{kind}",
        )
        thread.start()
        return True, {"job": job_snapshot}

    def _run_worker(
        self,
        job_id: str,
        kind: str,
        settings: Settings,
        payload: dict[str, Any],
    ) -> None:
        logger = setup_logging(
            settings.log_file,
            verbose=bool(payload.get("verbose", False)),
            on_log=lambda entry: self._broadcast("log", {"job_id": job_id, **entry}),
        )

        def on_event(ev: WorkflowEvent) -> None:
            self._broadcast("step", {"job_id": job_id, **ev.to_dict()})

        outcome: dict[str, Any] = {"job_id": job_id, "kind": kind, "ok": False}
        try:
            if kind == "unlock":
                result = unlock_suser(settings, logger, on_event=on_event)
                outcome["ok"] = result.ok
                outcome["result"] = _serialize_unlock_result(result)
                outcome["message"] = result.message
                if result.verified is False:
                    with self._lock:
                        self._failed_auth_count += 1
                elif result.ok:
                    with self._lock:
                        self._failed_auth_count = 0

            elif kind == "probe":
                pages = payload.get("pages")
                info = probe_router(settings, logger, pages=pages, on_event=on_event)
                login_ok = bool(info.get("login", {}).get("ok"))
                outcome["ok"] = login_ok
                outcome["result"] = info
                outcome["message"] = (
                    f"Rol: {info.get('login', {}).get('user_type') or '-'}"
                    if login_ok
                    else str(info.get("login", {}).get("message") or "Giriş başarısız")
                )
                with self._lock:
                    if login_ok:
                        self._failed_auth_count = 0
                    else:
                        self._failed_auth_count += 1

            elif kind == "verify":
                user = str(payload.get("user") or settings.target_user).strip()
                password = str(payload.get("password") or settings.new_password or "")
                res = verify_credentials(settings, user, password, logger, on_event=on_event)
                outcome["ok"] = res.ok
                outcome["result"] = asdict(res)
                outcome["message"] = res.message
                with self._lock:
                    if res.ok:
                        self._failed_auth_count = 0
                    else:
                        self._failed_auth_count += 1

            elif kind == "restore":
                ok, msg = restore_from_state(settings, logger, on_event=on_event)
                outcome["ok"] = ok
                outcome["message"] = msg
                outcome["result"] = {"ok": ok, "message": msg}
                if not ok and "login failed" in msg.lower():
                    with self._lock:
                        self._failed_auth_count += 1
                elif ok:
                    with self._lock:
                        self._failed_auth_count = 0

            elif kind == "services":
                svc_res = apply_router_services(settings, logger, on_event=on_event)
                outcome["ok"] = bool(svc_res.get("ok"))
                outcome["message"] = str(svc_res.get("message") or "")
                outcome["result"] = svc_res
                with self._lock:
                    self._failed_auth_count = 0

            elif kind == "revert":
                rev_res = revert_to_safe_defaults(settings, logger, on_event=on_event)
                outcome["ok"] = bool(rev_res.get("ok"))
                outcome["message"] = str(rev_res.get("message") or "")
                outcome["result"] = rev_res
                with self._lock:
                    self._failed_auth_count = 0

            elif kind == "cwmp":
                cwmp_res = update_cwmp_settings(
                    settings,
                    dict(payload.get("cwmp_updates") or {}),
                    logger,
                    on_event=on_event,
                )
                outcome["ok"] = bool(cwmp_res.get("ok"))
                outcome["message"] = str(cwmp_res.get("message") or "")
                outcome["result"] = cwmp_res
                with self._lock:
                    self._failed_auth_count = 0

        except Exception as exc:
            logger.error("%s", exc)
            msg = str(exc)
            outcome["ok"] = False
            outcome["error"] = msg
            outcome["message"] = msg
            if "login failed" in msg.lower():
                with self._lock:
                    self._failed_auth_count += 1
        finally:
            outcome["pending_restore"] = self.pending_restore()
            outcome["captures"] = self.list_captures()
            with self._lock:
                outcome["failed_auth_count"] = self._failed_auth_count
                self._last_result = outcome
                self._running_job = None
            close_logging(logger)
            self._broadcast("job_done", outcome)

    def list_captures(self) -> list[dict[str, Any]]:
        capture_dir = self.data_dir / "acs_requests"
        if not capture_dir.is_dir():
            return []
        files = sorted(
            (p for p in capture_dir.iterdir() if p.is_file() and _CAPTURE_NAME_RE.match(p.name)),
            key=lambda p: p.name,
        )
        return [{"name": p.name, "size": p.stat().st_size} for p in files]

    def read_capture(self, name: str) -> str | None:
        if not _CAPTURE_NAME_RE.match(name):
            return None
        target = self.data_dir / "acs_requests" / name
        if not target.is_file():
            return None
        return target.read_text(encoding="utf-8", errors="replace")

    def build_diagnostics(self) -> dict[str, Any]:
        log_path = self.data_dir / "suser_unlock.log"
        log_tail = ""
        if log_path.is_file():
            lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
            log_tail = "\n".join(lines[-250:])
        safe_last = json.loads(json.dumps(self._last_result, ensure_ascii=False)) if self._last_result else None
        if isinstance(safe_last, dict) and isinstance(safe_last.get("result"), dict):
            cwmp = safe_last["result"].get("cwmp_full")
            if isinstance(cwmp, dict):
                for key in ("password", "connection_request_password"):
                    if cwmp.get(key):
                        cwmp[key] = "***"
                if isinstance(cwmp.get("raw"), dict):
                    for key in ("password", "connectionRequestPassword"):
                        if cwmp["raw"].get(key):
                            cwmp["raw"][key] = "***"
        return {
            "generated_at": _utc_now(),
            "prefs": load_ui_preferences(self.prefs_file),
            "pending_restore": self.pending_restore(),
            "last_result": safe_last,
            "captures": self.list_captures(),
            "log_tail": log_tail,
        }


class _UiHttpServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], controller: UiController) -> None:
        self.controller = controller
        super().__init__(address, _UiHandler)


class _UiHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    @property
    def ctrl(self) -> UiController:
        return self.server.controller  # type: ignore[attr-defined]

    def log_message(self, fmt: str, *args: Any) -> None:
        pass

    def _valid_host(self) -> bool:
        host = (self.headers.get("Host") or "").split(":")[0].lower()
        return host in ("127.0.0.1", "localhost", "")

    def _authorized(self, query: dict[str, list[str]] | None = None) -> bool:
        if not self._valid_host():
            return False
        token = self.headers.get("X-Suser-Token")
        if not token and query:
            token = (query.get("token") or [None])[0]
        return bool(token and secrets.compare_digest(token, self.ctrl.token))

    def _send_bytes(self, status: int, content_type: str, payload: bytes, extra_headers: dict[str, str] | None = None) -> None:
        try:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            self.wfile.write(payload)
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _send_json(self, status: int, data: Any) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, "application/json; charset=utf-8", raw)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        if length > 1_000_000:
            raise ValueError("request body too large")
        raw = self.rfile.read(length)
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("JSON object expected")
        return data

    def do_GET(self) -> None:
        if not self._valid_host():
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "invalid host"})
            return

        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)

        if path in ("/", "/index.html"):
            raw_html = _read_ui_asset("index.html")
            if raw_html is None:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "UI assets missing"})
                return
            html = raw_html.decode("utf-8").replace("__SUSER_TOKEN__", self.ctrl.token)
            self._send_bytes(HTTPStatus.OK, "text/html; charset=utf-8", html.encode("utf-8"))
            return

        if path == "/app.css":
            raw_css = _read_ui_asset("app.css")
            if raw_css is None:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "app.css missing"})
                return
            self._send_bytes(HTTPStatus.OK, "text/css; charset=utf-8", raw_css)
            return

        if path == "/app.js":
            raw_js = _read_ui_asset("app.js")
            if raw_js is None:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "app.js missing"})
                return
            self._send_bytes(
                HTTPStatus.OK,
                "application/javascript; charset=utf-8",
                raw_js,
            )
            return

        if path == "/favicon.ico":
            ico = _read_ui_asset("sansur_net.ico")
            if ico:
                self._send_bytes(HTTPStatus.OK, "image/x-icon", ico)
                return
            svg = (
                b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
                b'stroke="#1d4ed8" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
                b'<rect x="3" y="11" width="18" height="10" rx="2"/>'
                b'<path d="M7 11V7a5 5 0 0 1 9.9-1"/></svg>'
            )
            self._send_bytes(HTTPStatus.OK, "image/svg+xml; charset=utf-8", svg)
            return

        if path == "/favicon.png":
            png = _read_ui_asset("sansur_net.png")
            if png is None:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "favicon.png missing"})
                return
            self._send_bytes(HTTPStatus.OK, "image/png", png)
            return

        if path == "/logo_dark.png":
            png = _read_ui_asset("logo_dark.png")
            if png is None:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "logo_dark.png missing"})
                return
            self._send_bytes(HTTPStatus.OK, "image/png", png)
            return

        if not self._authorized(query):
            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
            return

        if path == "/api/state":
            self._send_json(HTTPStatus.OK, self.ctrl.get_state())
            return

        if path == "/api/captures":
            self._send_json(HTTPStatus.OK, {"captures": self.ctrl.list_captures()})
            return

        if path.startswith("/api/captures/"):
            name = path.removeprefix("/api/captures/")
            content = self.ctrl.read_capture(name)
            if content is None:
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "capture not found"})
                return
            self._send_bytes(HTTPStatus.OK, "application/xml; charset=utf-8", content.encode("utf-8"))
            return

        if path == "/api/diagnostics":
            diag = json.dumps(self.ctrl.build_diagnostics(), indent=2, ensure_ascii=False).encode(
                "utf-8"
            )
            self._send_bytes(
                HTTPStatus.OK,
                "application/json; charset=utf-8",
                diag,
                {"Content-Disposition": 'attachment; filename="suser-unlock-diagnostics.json"'},
            )
            return

        if path == "/api/events":
            self._handle_sse(query)
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})

    def do_POST(self) -> None:
        if not self._authorized():
            self._send_json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
            return

        path = urlparse(self.path).path
        try:
            payload = self._read_json()
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            return

        if path == "/api/preflight":
            self._send_json(HTTPStatus.OK, self.ctrl.run_preflight(payload))
            return

        if path == "/api/prefs":
            self._send_json(HTTPStatus.OK, {"prefs": self.ctrl.save_prefs(payload)})
            return

        if path in ("/api/unlock", "/api/probe", "/api/verify", "/api/restore", "/api/services", "/api/revert", "/api/cwmp"):
            kind = path.removeprefix("/api/")
            ok, response = self.ctrl.start_job(kind, payload)
            self._send_json(HTTPStatus.ACCEPTED if ok else HTTPStatus.BAD_REQUEST, response)
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"error": "not found"})

    def _handle_sse(self, query: dict[str, list[str]]) -> None:
        try:
            since = int((query.get("since") or [0])[0])
        except ValueError:
            since = 0
        last_id = self.headers.get("Last-Event-ID")
        if last_id and last_id.isdigit():
            since = max(since, int(last_id))

        replay, sub_queue = self.ctrl.subscribe(since)
        try:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()

            for item in replay:
                self._write_sse_item(item)

            while True:
                try:
                    item = sub_queue.get(timeout=15)
                    self._write_sse_item(item)
                except queue.Empty:
                    self.wfile.write(b": ping\n\n")
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            self.ctrl.unsubscribe(sub_queue)

    def _write_sse_item(self, item: dict[str, Any]) -> None:
        data_json = json.dumps(item["data"], ensure_ascii=False)
        frame = f"id: {item['seq']}\nevent: {item['event']}\ndata: {data_json}\n\n"
        self.wfile.write(frame.encode("utf-8"))
        self.wfile.flush()


def launch_ui_window(url: str) -> str:
    """Open the local UI in the user's default browser without forcing Edge."""

    webbrowser.open(url)
    return "default-browser"


def launch_ui(
    port: int = 0,
    open_browser: bool = True,
    web_mode: bool = False,
    data_dir: str | Path = UI_DATA_DIR,
) -> int:
    """Launch the native desktop window by default; fall back to local web UI cleanly.

    Uses Web UI when ``web_mode=True``, ``port > 0``, ``open_browser=False``, or when
    Tkinter / a graphical display is unavailable on the host system (e.g. headless Linux).
    """

    if not web_mode and port == 0 and open_browser:
        try:
            from .desktop_ui import launch_desktop_ui

            return launch_desktop_ui(data_dir=data_dir)
        except Exception as exc:
            print(f"Masaüstü penceresi açılamadı ({exc}); yerel web arayüzüne geçiliyor...")

    return serve_ui(port=port, open_browser=open_browser, data_dir=data_dir)


def serve_ui(
    port: int = 0,
    open_browser: bool = True,
    data_dir: str | Path = UI_DATA_DIR,
) -> int:
    """Start the local UI server and block until interrupted."""

    controller = UiController(data_dir=data_dir)
    server = _UiHttpServer(("127.0.0.1", port), controller)
    actual_port = server.server_address[1]
    url = f"http://127.0.0.1:{actual_port}/"
    print(f"sUser Unlock arayüzü hazır: {url}")
    print("Kapatmak için bu pencerede Ctrl+C tuşlarına basın.")

    if open_browser:
        mode = launch_ui_window(url)
        print(f"Pencere açıldı ({mode}).")

    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        print("\nArayüz sunucusu kapatılıyor...")
    finally:
        server.shutdown()
        server.server_close()
    return 0
