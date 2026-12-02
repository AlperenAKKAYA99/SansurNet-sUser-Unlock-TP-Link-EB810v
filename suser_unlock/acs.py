"""Minimal TR-069 (CWMP) ACS used to set a router user password.

The EB810v accepts ``SetParameterValues`` on
``InternetGatewayDevice.User.<n>.Password`` from its configured ACS.  This
module provides just enough of an ACS for that exchange:

1. answer ``Inform`` (echoing the CPE's ``cwmp:ID``),
2. request the ``InternetGatewayDevice.User.`` table,
3. send ``SetParameterValues`` for the configured instance,
4. record the CPE's response.

HTTP/1.1 keep-alive is required.  The firmware reuses the connection for the
post-Inform requests and aborts the session if the ACS replies with HTTP/1.0 or
``Connection: close``.
"""

from __future__ import annotations

import logging
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape


@dataclass
class AcsResult:
    informed: bool = False
    user_names: list[str] = field(default_factory=list)
    user_map: dict[int, str] = field(default_factory=dict)
    instance: int | None = None
    spv_status: int | None = None
    fault: int | None = None
    error: str | None = None
    serial: str | None = None
    product_class: str | None = None
    events: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.informed and self.spv_status == 0 and self.fault is None


class _State:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.done = threading.Event()
        self.informs = 0
        self.informed = False
        self.names: list[str] = []
        self.available_instances: list[int] = []
        self.user_map: dict[int, str] = {}
        self.instance: int | None = None
        self.spv_status: int | None = None
        self.fault: int | None = None
        self.error: str | None = None
        self.serial: str | None = None
        self.product_class: str | None = None
        self.events: list[str] = []
        self.phase = "idle"
        self.message_id = 2000
        self.capture_index = 0

    def next_id(self) -> str:
        with self.lock:
            self.message_id += 1
            return str(self.message_id)


def _xml_envelope(namespace: str, body: str, message_id: str) -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<soap-env:Envelope xmlns:soap-env="http://schemas.xmlsoap.org/soap/envelope/" '
        'xmlns:soap-enc="http://schemas.xmlsoap.org/soap/encoding/" '
        f'xmlns:cwmp="{namespace}" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        'xmlns:xsd="http://www.w3.org/2001/XMLSchema">'
        f'<soap-env:Header><cwmp:ID soap-env:mustUnderstand="1">{message_id}</cwmp:ID>'
        "</soap-env:Header>"
        f"<soap-env:Body>{body}</soap-env:Body>"
        "</soap-env:Envelope>"
    )


class _AcsServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, address: tuple[str, int], acs: CwmpAcs) -> None:
        self.acs = acs
        super().__init__(address, _AcsHandler)


class _AcsHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 45

    @property
    def acs(self) -> CwmpAcs:
        return self.server.acs  # type: ignore[attr-defined]

    def log_message(self, fmt: str, *args: Any) -> None:
        # Keep the ACS quiet in the console; the workflow logger records events.
        pass

    # ------------------------------------------------------------------ HTTP
    def _reply(self, code: int, body: str = "") -> None:
        payload = body.encode("utf-8") if isinstance(body, str) else body
        try:
            self.send_response(code)
            if code == 200:
                self.send_header("Content-Type", 'text/xml; charset="utf-8"')
                self.send_header("Content-Length", str(len(payload)))
            # Deliberately no Connection header: HTTP/1.1 keep-alive is required.
            self.end_headers()
            if code == 200 and payload:
                self.wfile.write(payload)
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_GET(self) -> None:
        self._reply(200, "ACS OK")

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        body = raw.decode("utf-8", "replace")
        self.acs._capture(raw)
        self.acs.logger.debug("ACS POST %s bytes", len(raw))

        if "InformResponse" not in body and re.search(r"<cwmp:Inform\b", body):
            self._handle_inform(body)
            return

        if re.search(r"<(?:cwmp:)?FaultCode>", body):
            self._handle_fault(body)
            return

        if "GetParameterNamesResponse" in body:
            self._handle_gpn(body)
            return

        if "GetParameterValuesResponse" in body:
            self._handle_gpv(body)
            return

        if "SetParameterValuesResponse" in body:
            self._handle_spv(body)
            return

        if not body.strip():
            self._handle_empty()
            return

        self._reply(204)

    # ------------------------------------------------------------------ CWMP
    def _extract_id(self, body: str) -> str | None:
        match = re.search(r"<cwmp:ID[^>]*>([^<]+)</cwmp:ID>", body)
        return match.group(1).strip() if match else None

    def _handle_inform(self, body: str) -> None:
        namespace_match = re.search(r'xmlns:cwmp="([^"]+)"', body)
        if namespace_match:
            self.acs.namespace = namespace_match.group(1)

        message_id = self._extract_id(body) or "1"
        events = [item.strip() for item in re.findall(r"<EventCode>([^<]+)</EventCode>", body)]
        serial = self._first(body, "SerialNumber")
        product = self._first(body, "ProductClass")

        with self.acs.state.lock:
            self.acs.state.informs += 1
            self.acs.state.informed = True
            self.acs.state.events.extend(events)
            self.acs.state.serial = serial or self.acs.state.serial
            self.acs.state.product_class = product or self.acs.state.product_class
            if self.acs.state.phase == "idle":
                self.acs.state.phase = "informed"

        self.acs.logger.info(
            "CWMP Inform #%s id=%s events=%s",
            self.acs.state.informs,
            message_id,
            ", ".join(events) or "-",
        )
        self.acs._emit(
            "inform",
            {
                "count": self.acs.state.informs,
                "events": events,
                "serial": serial,
                "product_class": product,
            },
        )
        response = (
            "<cwmp:InformResponse><cwmp:MaxEnvelopes>1</cwmp:MaxEnvelopes></cwmp:InformResponse>"
        )
        self._reply(200, _xml_envelope(self.acs.namespace, response, message_id))

    def _send_spv(self, instance: int, available: list[int], matched_user: str | None = None) -> None:
        with self.acs.state.lock:
            self.acs.state.instance = instance
            self.acs.state.phase = "spv_sent"

        password = escape(self.acs.new_password)
        spv = (
            "<cwmp:SetParameterValues>"
            '<cwmp:ParameterList soap-enc:arrayType="cwmp:ParameterValueStruct[1]">'
            "<ParameterValueStruct>"
            f"<Name>InternetGatewayDevice.User.{instance}.Password</Name>"
            f'<Value xsi:type="xsd:string">{password}</Value>'
            "</ParameterValueStruct>"
            "</cwmp:ParameterList>"
            "<cwmp:ParameterKey></cwmp:ParameterKey>"
            "</cwmp:SetParameterValues>"
        )
        message_id = self.acs.state.next_id()
        self.acs.logger.info(
            "CWMP SetParameterValues InternetGatewayDevice.User.%s.Password", instance
        )
        self.acs._emit(
            "spv_sent",
            {"instance": instance, "available": available, "matched_user": matched_user},
        )
        self._reply(200, _xml_envelope(self.acs.namespace, spv, message_id))

    def _handle_gpn(self, body: str) -> None:
        names = [name.strip() for name in re.findall(r"<Name>(.*?)</Name>", body, re.DOTALL)]
        available: list[int] = []
        for name in names:
            match = re.match(r"^InternetGatewayDevice\.User\.(\d+)\.$", name)
            if match:
                available.append(int(match.group(1)))

        with self.acs.state.lock:
            self.acs.state.names = names
            self.acs.state.available_instances = available
            self.acs.state.phase = "gpn_done"

        if not available:
            error = f"User instance {self.acs.instance} not found (available: none)"
            self.acs.logger.error(error)
            with self.acs.state.lock:
                self.acs.state.error = error
                self.acs.state.phase = "done"
            self.acs._emit("gpn_missing", {"available": available, "error": error})
            self.acs.state.done.set()
            self._reply(204)
            return

        if len(available) > 1 and self.acs.target_username:
            with self.acs.state.lock:
                self.acs.state.phase = "gpv_sent"
            param_names = "".join(
                f"<string>InternetGatewayDevice.User.{idx}.Username</string>"
                for idx in available
            )
            gpv = (
                "<cwmp:GetParameterValues>"
                f'<ParameterNames soap-enc:arrayType="xsd:string[{len(available)}]">'
                f"{param_names}"
                "</ParameterNames>"
                "</cwmp:GetParameterValues>"
            )
            message_id = self.acs.state.next_id()
            self.acs.logger.info(
                "CWMP GetParameterValues Username for instances %s (target=%s)",
                available,
                self.acs.target_username,
            )
            self.acs._emit(
                "gpv_sent",
                {"available": available, "target_username": self.acs.target_username},
            )
            self._reply(200, _xml_envelope(self.acs.namespace, gpv, message_id))
            return

        if self.acs.instance in available:
            instance = self.acs.instance
        elif len(available) == 1:
            instance = available[0]
            self.acs.logger.warning(
                "configured instance %s not found; using the only available instance %s",
                self.acs.instance,
                instance,
            )
        else:
            error = f"User instance {self.acs.instance} not found (available: {available})"
            self.acs.logger.error(error)
            with self.acs.state.lock:
                self.acs.state.error = error
                self.acs.state.phase = "done"
            self.acs._emit("gpn_missing", {"available": available, "error": error})
            self.acs.state.done.set()
            self._reply(204)
            return

        self._send_spv(instance, available)

    def _handle_gpv(self, body: str) -> None:
        user_map: dict[int, str] = {}
        for block in re.findall(r"<ParameterValueStruct>(.*?)</ParameterValueStruct>", body, re.DOTALL):
            name_m = re.search(r"<Name>(.*?)</Name>", block, re.DOTALL)
            val_m = re.search(r"<Value[^>]*>(.*?)</Value>", block, re.DOTALL)
            if not name_m or not val_m:
                continue
            inst_m = re.match(r"^InternetGatewayDevice\.User\.(\d+)\.Username$", name_m.group(1).strip())
            if inst_m:
                user_map[int(inst_m.group(1))] = val_m.group(1).strip()

        with self.acs.state.lock:
            self.acs.state.user_map = user_map
            available = list(self.acs.state.available_instances)

        target = (self.acs.target_username or "").strip()
        matched_instance: int | None = None
        matched_user: str | None = None

        if target:
            for idx, uname in user_map.items():
                if uname == target:
                    matched_instance = idx
                    matched_user = uname
                    break
            if matched_instance is None:
                for idx, uname in user_map.items():
                    if uname.lower() == target.lower():
                        matched_instance = idx
                        matched_user = uname
                        break

        if matched_instance is not None:
            self.acs.logger.info(
                "CWMP matched target user %r to InternetGatewayDevice.User.%s (map=%s)",
                matched_user,
                matched_instance,
                user_map,
            )
            self.acs._emit(
                "gpv_matched",
                {"instance": matched_instance, "username": matched_user, "user_map": user_map},
            )
            self._send_spv(matched_instance, available, matched_user=matched_user)
            return

        if self.acs.instance in available:
            self.acs.logger.warning(
                "target user %r not matched in %s; falling back to configured instance %s",
                target,
                user_map,
                self.acs.instance,
            )
            self._send_spv(self.acs.instance, available)
            return

        error = (
            f"Target user {target!r} / instance {self.acs.instance} not found "
            f"(available={available}, map={user_map})"
        )
        self.acs.logger.error(error)
        with self.acs.state.lock:
            self.acs.state.error = error
            self.acs.state.phase = "done"
        self.acs._emit("gpn_missing", {"available": available, "user_map": user_map, "error": error})
        self.acs.state.done.set()
        self._reply(204)

    def _handle_spv(self, body: str) -> None:
        match = re.search(r"<(?:cwmp:)?Status>(\d+)</(?:cwmp:)?Status>", body)
        status = int(match.group(1)) if match else -1
        with self.acs.state.lock:
            self.acs.state.spv_status = status
            self.acs.state.phase = "done"
            if status != 0:
                self.acs.state.error = f"CPE rejected SetParameterValues (status {status})"
        self.acs.logger.info("CWMP SetParameterValues status=%s", status)
        self.acs._emit("spv_done", {"status": status})
        self.acs.state.done.set()
        self._reply(204)

    def _handle_fault(self, body: str) -> None:
        code_match = re.search(r"<(?:cwmp:)?FaultCode>(\d+)</(?:cwmp:)?FaultCode>", body)
        text_match = re.search(
            r"<(?:cwmp:)?FaultString>(.*?)</(?:cwmp:)?FaultString>", body, re.DOTALL
        )
        code = int(code_match.group(1)) if code_match else -1
        text = text_match.group(1).strip() if text_match else "unknown fault"
        with self.acs.state.lock:
            phase = self.acs.state.phase
            available = list(self.acs.state.available_instances)

        if phase == "gpv_sent" and self.acs.instance in available:
            self.acs.logger.warning(
                "GetParameterValues fault %s (%s); falling back to configured instance %s",
                code,
                text,
                self.acs.instance,
            )
            self._send_spv(self.acs.instance, available)
            return

        with self.acs.state.lock:
            self.acs.state.fault = code
            self.acs.state.error = f"CPE fault {code}: {text}"
            self.acs.state.phase = "done"
        self.acs.logger.error("CWMP fault %s: %s", code, text)
        self.acs._emit("fault", {"code": code, "text": text})
        self.acs.state.done.set()
        self._reply(204)

    def _handle_empty(self) -> None:
        with self.acs.state.lock:
            phase = self.acs.state.phase
            informed = self.acs.state.informed

        if not informed:
            # The CPE has not introduced itself yet; wait for the Inform.
            self._reply(204)
            return

        if phase in ("idle", "informed"):
            with self.acs.state.lock:
                self.acs.state.phase = "gpn_sent"
            request = (
                "<cwmp:GetParameterNames>"
                "<ParameterPath>InternetGatewayDevice.User.</ParameterPath>"
                "<NextLevel>1</NextLevel>"
                "</cwmp:GetParameterNames>"
            )
            message_id = self.acs.state.next_id()
            self.acs.logger.info("CWMP GetParameterNames InternetGatewayDevice.User.")
            self.acs._emit("gpn_sent", {})
            self._reply(200, _xml_envelope(self.acs.namespace, request, message_id))
            return

        self._reply(204)

    @staticmethod
    def _first(body: str, tag: str) -> str | None:
        match = re.search(rf"<{tag}>([^<]+)</{tag}>", body)
        return match.group(1).strip() if match else None


class CwmpAcs:
    """Run the minimal ACS on a background thread."""

    def __init__(
        self,
        port: int,
        instance: int,
        new_password: str,
        logger: logging.Logger,
        bind_ip: str = "0.0.0.0",
        capture_dir: str | Path | None = None,
        on_phase: Callable[[str, dict[str, Any]], None] | None = None,
        target_username: str | None = None,
    ) -> None:
        self.port = port
        self.bind_ip = bind_ip
        self.instance = instance
        self.new_password = new_password
        self.target_username = target_username
        self.logger = logger
        self.namespace = "urn:dslforum-org:cwmp-1-0"
        self.state = _State()
        self.capture_dir = Path(capture_dir) if capture_dir else None
        self.on_phase = on_phase
        self._server: _AcsServer | None = None
        self._thread: threading.Thread | None = None
        self._capture_lock = threading.Lock()

    def _emit(self, phase: str, data: dict[str, Any]) -> None:
        if self.on_phase is None:
            return
        try:
            self.on_phase(phase, data)
        except Exception:
            pass

    def _capture(self, raw: bytes) -> None:
        if self.capture_dir is None:
            return
        with self._capture_lock:
            self.state.capture_index += 1
            index = self.state.capture_index
        try:
            self.capture_dir.mkdir(parents=True, exist_ok=True)
            (self.capture_dir / f"req_{index:03d}.xml").write_bytes(raw)
        except OSError as exc:
            self.logger.debug("could not capture CWMP request: %s", exc)

    def start(self) -> None:
        try:
            self._server = _AcsServer((self.bind_ip, self.port), self)
        except OSError as exc:
            raise RuntimeError(
                f"cannot listen on {self.bind_ip}:{self.port} ({exc}); "
                "close the process using the port or choose another --acs-port"
            ) from exc
        self._thread = threading.Thread(
            target=self._server.serve_forever,
            name="cwmp-acs",
            daemon=True,
        )
        self._thread.start()
        self.logger.info("CWMP ACS listening on %s:%s", self.bind_ip, self.port)

    def wait(self, timeout: float) -> bool:
        return self.state.done.wait(timeout)

    def stop(self) -> None:
        if self._server is not None:
            try:
                self._server.shutdown()
            except Exception:
                pass
            try:
                self._server.server_close()
            except Exception:
                pass
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None

    def result(self) -> AcsResult:
        with self.state.lock:
            return AcsResult(
                informed=self.state.informed,
                user_names=list(self.state.names),
                user_map=dict(self.state.user_map),
                instance=self.state.instance,
                spv_status=self.state.spv_status,
                fault=self.state.fault,
                error=self.state.error,
                serial=self.state.serial,
                product_class=self.state.product_class,
                events=list(self.state.events),
            )
