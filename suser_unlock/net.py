from __future__ import annotations

import ipaddress
import os
import re
import shutil
import socket
import subprocess
import sys
from pathlib import Path
from typing import Any

_VIRTUAL_ADAPTER_HINTS = (
    "wsl",
    "hyper-v",
    "virtualbox",
    "vmware",
    "vethernet",
    "loopback",
    "tailscale",
    "wireguard",
    "zerotier",
    "openvpn",
    "tap-",
    "tun",
    "hamachi",
    "docker",
)


def detect_local_ip(router: str, port: int = 80) -> str:
    """Return the local LAN address that routes towards the router."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect((router, port))
        return sock.getsockname()[0]
    finally:
        sock.close()


def port_available(port: int, host: str = "0.0.0.0") -> bool:
    """Check whether we can bind the ACS port before starting the server."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def tcp_open(host: str, port: int, timeout: float = 2.0) -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect((host, port))
        return True
    except OSError:
        return False
    finally:
        sock.close()


def suggest_acs_port(preferred: int = 7547, host: str = "0.0.0.0") -> int | None:
    """Return preferred if free, otherwise the next available port up to +20."""
    if port_available(preferred, host):
        return preferred
    for candidate in range(preferred + 1, min(65536, preferred + 21)):
        if port_available(candidate, host):
            return candidate
    return None


def _is_virtual_name(name: str) -> bool:
    lower = name.lower()
    return any(hint in lower for hint in _VIRTUAL_ADAPTER_HINTS)


def _same_subnet(ip_a: str, ip_b: str) -> bool:
    try:
        a = ipaddress.IPv4Address(ip_a)
        b = ipaddress.IPv4Address(ip_b)
        return a.packed[:3] == b.packed[:3]
    except Exception:
        return False


def _windows_ipconfig_interfaces() -> list[dict[str, Any]]:
    if os.name != "nt":
        return []
    try:
        out = subprocess.check_output(
            ["ipconfig"],
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3,
        )
    except Exception:
        return []

    items: list[dict[str, Any]] = []
    current_name = "Ağ Bağdaştırıcısı"
    for raw_line in out.splitlines():
        line = raw_line.rstrip()
        if line and not line[0].isspace() and line.endswith(":"):
            current_name = line[:-1].strip()
            continue
        if "IPv4" in line:
            match = re.search(r"(\d+\.\d+\.\d+\.\d+)", line)
            if match:
                ip = match.group(1)
                if not ip.startswith("127."):
                    items.append(
                        {
                            "name": current_name,
                            "ip": ip,
                            "is_virtual": _is_virtual_name(current_name),
                        }
                    )
    return items


def _linux_ip_interfaces() -> list[dict[str, Any]]:
    if not sys.platform.startswith("linux"):
        return []
    try:
        out = subprocess.check_output(
            ["ip", "-4", "-o", "addr", "show"],
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3,
        )
    except Exception:
        return []

    items: list[dict[str, Any]] = []
    for raw_line in out.splitlines():
        parts = raw_line.split()
        if len(parts) < 4:
            continue
        iface = parts[1].rstrip(":")
        for idx, tok in enumerate(parts):
            if tok == "inet" and idx + 1 < len(parts):
                ip = parts[idx + 1].split("/", 1)[0]
                if not ip.startswith("127."):
                    items.append(
                        {
                            "name": iface,
                            "ip": ip,
                            "is_virtual": _is_virtual_name(iface),
                        }
                    )
                break
    return items


def _macos_ifconfig_interfaces() -> list[dict[str, Any]]:
    if sys.platform != "darwin":
        return []
    try:
        out = subprocess.check_output(
            ["ifconfig"],
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3,
        )
    except Exception:
        return []

    items: list[dict[str, Any]] = []
    current_iface = "Arayüz"
    for raw_line in out.splitlines():
        if raw_line and not raw_line[0].isspace() and ":" in raw_line:
            current_iface = raw_line.split(":", 1)[0].strip()
            continue
        match = re.match(r"^\s+inet\s+(\d+\.\d+\.\d+\.\d+)\b", raw_line)
        if match:
            ip = match.group(1)
            if not ip.startswith("127."):
                items.append(
                    {
                        "name": current_iface,
                        "ip": ip,
                        "is_virtual": _is_virtual_name(current_iface),
                    }
                )
    return items


def detect_default_gateway() -> str | None:
    """Best-effort detection of the active IPv4 default gateway across Windows, macOS, and Linux."""

    if os.name == "nt":
        try:
            out = subprocess.check_output(
                ["ipconfig"],
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=3,
            )
        except Exception:
            return None

        for raw_line in out.splitlines():
            if "gateway" in raw_line.lower() or "geçidi" in raw_line.lower():
                match = re.search(r"(\d+\.\d+\.\d+\.\d+)", raw_line)
                if match:
                    return match.group(1)
        return None

    if sys.platform.startswith("linux"):
        proc_route = Path("/proc/net/route")
        if proc_route.is_file():
            try:
                for line in proc_route.read_text(encoding="utf-8", errors="ignore").splitlines()[1:]:
                    fields = line.split()
                    if len(fields) >= 3 and fields[1] == "00000000" and len(fields[2]) == 8:
                        raw = bytes.fromhex(fields[2])
                        return socket.inet_ntoa(raw[::-1])
            except Exception:
                pass
        try:
            out = subprocess.check_output(
                ["ip", "-4", "route", "show", "default"],
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=3,
            )
            match = re.search(r"\bvia\s+(\d+\.\d+\.\d+\.\d+)", out)
            if match:
                return match.group(1)
        except Exception:
            pass
        return None

    if sys.platform == "darwin":
        try:
            out = subprocess.check_output(
                ["route", "-n", "get", "default"],
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=3,
            )
            match = re.search(r"gateway:\s*(\d+\.\d+\.\d+\.\d+)", out)
            if match:
                return match.group(1)
        except Exception:
            pass
    return None


def list_local_ipv4(router: str | None = None) -> list[dict[str, Any]]:
    """Return local IPv4 addresses with adapter names and recommendation flags."""

    recommended_ip: str | None = None
    if router:
        try:
            recommended_ip = detect_local_ip(router)
        except Exception:
            recommended_ip = None

    if os.name == "nt":
        interfaces = _windows_ipconfig_interfaces()
    elif sys.platform.startswith("linux"):
        interfaces = _linux_ip_interfaces()
    elif sys.platform == "darwin":
        interfaces = _macos_ifconfig_interfaces()
    else:
        interfaces = []
    seen = {item["ip"] for item in interfaces}

    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = str(info[4][0])
            if ip.startswith("127.") or ip in seen:
                continue
            seen.add(ip)
            interfaces.append({"name": "Yerel Arayüz", "ip": ip, "is_virtual": False})
    except OSError:
        pass

    if recommended_ip and recommended_ip not in seen and not recommended_ip.startswith("127."):
        interfaces.insert(0, {"name": "Varsayılan Rota", "ip": recommended_ip, "is_virtual": False})

    for item in interfaces:
        ip = item["ip"]
        item["same_subnet"] = bool(router and _same_subnet(ip, router))
        item["recommended"] = ip == recommended_ip

    interfaces.sort(
        key=lambda x: (
            not x["recommended"],
            not x["same_subnet"],
            x["is_virtual"],
            x["ip"],
        )
    )
    return interfaces


def find_edge_executable() -> str | None:
    """Locate Microsoft Edge executable if installed."""

    for cmd in ("msedge", "msedge.exe"):
        found = shutil.which(cmd)
        if found:
            return found

    if os.name == "nt":
        candidates = [
            Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))
            / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
            / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("LOCALAPPDATA", ""))
            / "Microsoft/Edge/Application/msedge.exe",
        ]
        for candidate in candidates:
            if candidate.is_file():
                return str(candidate)
    return None


def find_chrome_executable() -> str | None:
    for cmd in ("chrome", "google-chrome", "chromium"):
        found = shutil.which(cmd)
        if found:
            return found
    if os.name == "nt":
        candidates = [
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files"))
            / "Google/Chrome/Application/chrome.exe",
            Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)"))
            / "Google/Chrome/Application/chrome.exe",
            Path(os.environ.get("LOCALAPPDATA", ""))
            / "Google/Chrome/Application/chrome.exe",
        ]
        for candidate in candidates:
            if candidate.is_file():
                return str(candidate)
    return None


def check_browser_ready() -> dict[str, Any]:
    """Return engine readiness metadata.

    Router communication runs in pure Python over HTTP/GDPR and requires no
    Edge, Chrome, Chromium, or Playwright installation.
    """

    edge_path = find_edge_executable()
    chrome_path = find_chrome_executable()
    playwright_installed = False

    try:
        import playwright  # noqa: F401

        playwright_installed = True
    except ImportError:
        playwright_installed = False

    return {
        "ready": True,
        "mode": "pure-python",
        "requires_browser": False,
        "playwright_installed": playwright_installed,
        "edge_found": bool(edge_path),
        "edge_path": edge_path,
        "chrome_found": bool(chrome_path),
        "chromium_bundled": False,
    }


def preflight_check(
    router: str = "192.168.0.1",
    acs_port: int = 7547,
    bind_ip: str | None = None,
) -> dict[str, Any]:
    """Run non-destructive preflight checks for router, LAN IP, ACS port, and browser."""

    router_clean = router.strip() or "192.168.0.1"
    reachable_443 = tcp_open(router_clean, 443, timeout=1.2)
    reachable_80 = tcp_open(router_clean, 80, timeout=1.2)

    interfaces = list_local_ipv4(router_clean)
    detected_ip = None
    try:
        detected_ip = detect_local_ip(router_clean)
    except OSError:
        detected_ip = interfaces[0]["ip"] if interfaces else None

    effective_ip = bind_ip or detected_ip
    port_ok = port_available(acs_port, "0.0.0.0")
    suggested_port = acs_port if port_ok else suggest_acs_port(acs_port)
    browser = check_browser_ready()
    gateway = detect_default_gateway()

    return {
        "platform": sys.platform,
        "router": {
            "ip": router_clean,
            "reachable_443": reachable_443,
            "reachable_80": reachable_80,
            "reachable": reachable_443 or reachable_80,
            "gateway": gateway,
        },
        "local_ip": {
            "detected": detected_ip,
            "effective": effective_ip,
            "interfaces": interfaces,
        },
        "acs_port": {
            "port": acs_port,
            "available": port_ok,
            "suggested_port": suggested_port,
        },
        "browser": browser,
    }
