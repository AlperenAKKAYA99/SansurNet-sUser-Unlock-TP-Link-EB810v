"""High-level workflow: log in, point the router at a local ACS, set the password.

The sequence below is the one that was verified against an EB810v:

1. log in to the web UI with an account that may edit the management server,
2. remember the current TR-069 management server settings,
3. point ``ManagementServer.URL`` at this computer and shorten the inform
   interval,
4. wait for the CPE to call back, then send ``SetParameterValues`` for
   ``InternetGatewayDevice.User.<n>.Password``,
5. restore the original management server settings,
6. verify the new credentials with a single web login.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .acs import AcsResult, CwmpAcs
from .browser import LoginResult, RouterWeb
from .config import UI_DATA_DIR, Settings
from .logging_utils import setup_logging
from .net import detect_local_ip, port_available, tcp_open

PROBE_PAGES = [
    "account.htm",
    "admin.htm",
    "cwmp.htm",
    "manageCtrl.htm",
    "backNRestore.htm",
    "sessionid.htm",
    "mode.htm",
    "pm.htm",
]

_SECRET_KEYS = {
    "adminPwd",
    "userPwd",
    "rootPwd",
    "adminPwdBackup",
    "userPwdBackup",
    "rootPwdBackup",
}


@dataclass
class WorkflowEvent:
    """Structured progress event emitted during router workflows."""

    step: str
    status: str
    message: str
    detail: dict[str, Any] | None = None
    timestamp: str = field(default_factory=lambda: _utc_now())

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


EventCallback = Callable[[WorkflowEvent], None]


@dataclass
class UnlockResult:
    ok: bool
    message: str
    local_ip: str | None = None
    acs_url: str | None = None
    acs: AcsResult | None = None
    verified: bool | None = None
    user_type: str | None = None
    previous_management: dict[str, Any] | None = None
    restored: bool = False
    state_path: str | None = None
    services: dict[str, Any] | None = None


def _emit_event(
    on_event: EventCallback | None,
    step: str,
    status: str,
    message: str,
    detail: dict[str, Any] | None = None,
) -> None:
    if on_event is None:
        return
    try:
        on_event(WorkflowEvent(step=step, status=status, message=message, detail=detail))
    except Exception:
        pass


def find_pending_restore(search_paths: list[str | Path] | None = None) -> dict[str, Any] | None:
    """Check whether any state file records an un-restored ACS change."""

    candidates = (
        [Path(p) for p in search_paths]
        if search_paths
        else [UI_DATA_DIR / "suser_unlock.restore.json", Path("suser_unlock.restore.json")]
    )
    for path in candidates:
        if not path.is_file():
            continue
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(payload, dict):
            continue
        previous = payload.get("previous_management")
        if not isinstance(previous, dict) or not previous.get("URL"):
            continue
        restored = payload.get("restored")
        status = payload.get("status")
        if restored is False or (restored is None and status in ("prepared", "failed")):
            return {
                "found": True,
                "path": str(path),
                "timestamp": payload.get("timestamp"),
                "status": status,
                "router": payload.get("router"),
                "previous_url": previous.get("URL"),
                "acs_url": payload.get("acs_url"),
            }
    return None


def redact_user_cfg(data: Any) -> Any:
    """Hide password fields before printing or storing router data."""

    if not isinstance(data, dict):
        return data
    cleaned: dict[str, Any] = {}
    for key, value in data.items():
        if key in _SECRET_KEYS and value:
            cleaned[key] = "***"
        else:
            cleaned[key] = value
    return cleaned


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _write_state(path: str | Path | None, payload: dict[str, Any]) -> str | None:
    if not path:
        return None
    target = Path(path)
    if target.parent and str(target.parent) not in ("", "."):
        target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_name(target.name + ".tmp")
    temp.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(temp, target)
    return str(target)


def _state_payload(
    settings: Settings,
    *,
    status: str,
    local_ip: str | None = None,
    acs_url: str | None = None,
    previous: dict[str, Any] | None = None,
    result: UnlockResult | None = None,
    restored: bool | None = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "version": 1,
        "timestamp": _utc_now(),
        "status": status,
        "router": settings.router,
        "target_user": settings.target_user,
        "user_instance": settings.user_instance,
        "local_ip": local_ip,
        "acs_url": acs_url,
        "previous_management": previous,
    }
    if result is not None:
        payload.update(
            {
                "informed": result.acs.informed if result.acs else None,
                "spv_status": result.acs.spv_status if result.acs else None,
                "fault": result.acs.fault if result.acs else None,
                "verified": result.verified,
                "user_type": result.user_type,
                "restored": result.restored,
            }
        )
    elif restored is not None:
        payload["restored"] = restored
    return payload


def verify_credentials(
    settings: Settings,
    user: str,
    password: str,
    logger: logging.Logger | None = None,
    on_event: EventCallback | None = None,
) -> LoginResult:
    """Try one web login with the given credentials (never retries)."""

    logger = logger or setup_logging(settings.log_file)
    _emit_event(on_event, "verify", "started", f"{user} için tek seferlik giriş doğrulanıyor")
    with RouterWeb(settings, logger) as web:
        page = web.new_session()
        result = web.login(user, password, page)
        web.logout(page)
        _emit_event(
            on_event,
            "verify",
            "ok" if result.ok else "error",
            f"Doğrulama {'başarılı' if result.ok else 'başarısız'}: {result.message}",
            {"ok": result.ok, "user_type": result.user_type},
        )
        return result


def _parse_int(value: Any, default: int) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _read_services(
    web: RouterWeb,
    page: Any,
    router: str,
    default_ssh_port: int = 22,
    default_telnet_port: int = 2323,
) -> dict[str, Any]:
    """Read DEV2_SSH_CFG / DEV2_TELNET_CFG and cross-check live TCP ports."""

    ssh_res = web.ssh_cfg(page)
    telnet_res = web.telnet_cfg(page)

    ssh_data = ssh_res.data if ssh_res.ok and isinstance(ssh_res.data, dict) else {}
    telnet_data = telnet_res.data if telnet_res.ok and isinstance(telnet_res.data, dict) else {}

    ssh_port = _parse_int(ssh_data.get("localPort"), default_ssh_port)
    telnet_port = _parse_int(telnet_data.get("telnetLocalPort"), default_telnet_port)

    ssh_enabled = (
        str(ssh_data.get("localEnabled")) == "1"
        if "localEnabled" in ssh_data
        else None
    )
    telnet_enabled = (
        str(telnet_data.get("telnetLocalEnabled")) == "1"
        if "telnetLocalEnabled" in telnet_data
        else None
    )

    return {
        "ssh": {
            "readable": ssh_res.ok,
            "enabled": ssh_enabled,
            "port": ssh_port,
            "port_open": tcp_open(router, ssh_port, timeout=0.8),
            "error": None if ssh_res.ok else ssh_res.error,
        },
        "telnet": {
            "readable": telnet_res.ok,
            "enabled": telnet_enabled,
            "port": telnet_port,
            "port_open": tcp_open(router, telnet_port, timeout=0.8),
            "error": None if telnet_res.ok else telnet_res.error,
        },
    }


def _apply_services_on_page(
    web: RouterWeb,
    page: Any,
    settings: Settings,
    logger: logging.Logger,
    on_event: EventCallback | None = None,
) -> dict[str, Any]:
    """Apply requested SSH/Telnet toggles on an already-authenticated RouterWeb page."""

    results: dict[str, Any] = {"ok": True, "changes": [], "errors": []}
    _emit_event(on_event, "services", "started", "SSH ve Telnet servis ayarları uygulanıyor")

    if settings.ssh_enable is not None:
        ssh_res = web.set_ssh_cfg(page, enabled=settings.ssh_enable, port=settings.ssh_port)
        if ssh_res.ok:
            label = f"SSH {'açıldı' if settings.ssh_enable else 'kapatıldı'} (Port {settings.ssh_port})"
            logger.info("%s", label)
            results["changes"].append(label)
        else:
            err = f"SSH ayarı reddedildi: {ssh_res.error}"
            logger.warning("%s", err)
            results["errors"].append(err)
            results["ok"] = False

    if settings.telnet_enable is not None:
        tel_res = web.set_telnet_cfg(page, enabled=settings.telnet_enable, port=settings.telnet_port)
        if tel_res.ok:
            label = f"Telnet {'açıldı' if settings.telnet_enable else 'kapatıldı'} (Port {settings.telnet_port})"
            logger.info("%s", label)
            results["changes"].append(label)
        else:
            err = f"Telnet ayarı reddedildi: {tel_res.error}"
            logger.warning("%s", err)
            results["errors"].append(err)
            results["ok"] = False

    state = _read_services(
        web,
        page,
        settings.router,
        default_ssh_port=settings.ssh_port,
        default_telnet_port=settings.telnet_port,
    )
    results["state"] = state

    if results["ok"]:
        summary = ", ".join(results["changes"]) or "Değişiklik seçilmedi"
        _emit_event(on_event, "services", "ok", summary, results)
    else:
        _emit_event(on_event, "services", "warn", "; ".join(results["errors"]), results)
    return results


def apply_router_services(
    settings: Settings,
    logger: logging.Logger | None = None,
    on_event: EventCallback | None = None,
) -> dict[str, Any]:
    """Log in once and toggle local SSH / Telnet services on the router."""

    logger = logger or setup_logging(settings.log_file)
    settings.validate(require_new_password=False)

    if settings.ssh_enable is None and settings.telnet_enable is None:
        raise ValueError("En az bir servis (SSH veya Telnet) seçilmelidir")

    if settings.dry_run:
        _emit_event(on_event, "services", "ok", "Simülasyon (dry-run): SSH/Telnet değiştirilmedi")
        return {
            "ok": True,
            "message": "dry-run: servis ayarları değiştirilmedi",
            "changes": [],
            "errors": [],
        }

    _emit_event(on_event, "login", "started", f"{settings.router} adresine giriş yapılıyor")
    with RouterWeb(settings, logger) as web:
        page = web.new_session()
        login = web.login(settings.admin_user, settings.admin_password, page)
        if not login.ok:
            _emit_event(on_event, "login", "error", f"Giriş başarısız: {login.message}")
            raise RuntimeError(f"router login failed for {settings.admin_user}: {login.message}")
        _emit_event(
            on_event,
            "login",
            "ok",
            f"Giriş başarılı: {settings.admin_user} (rol: {login.user_type or '-'})",
            {"user_type": login.user_type},
        )
        applied = _apply_services_on_page(web, page, settings, logger, on_event)
        web.logout(page)

    applied["user_type"] = login.user_type
    applied["message"] = (
        ", ".join(applied["changes"])
        if applied["ok"]
        else "; ".join(applied["errors"]) or "Servis ayarları uygulanamadı"
    )
    return applied


def revert_to_safe_defaults(
    settings: Settings,
    logger: logging.Logger | None = None,
    on_event: EventCallback | None = None,
) -> dict[str, Any]:
    """Close local SSH/Telnet ports and restore any pending original ACS settings."""

    logger = logger or setup_logging(settings.log_file)
    settings.validate(require_new_password=False)

    if settings.dry_run:
        _emit_event(
            on_event,
            "services",
            "ok",
            "Simülasyon (dry-run): SSH ve Telnet kapatılacak, varsa ACS yedeği geri yüklenecekti",
        )
        return {
            "ok": True,
            "message": "dry-run: varsayılan güvenli moda dönülmedi",
            "changes": ["SSH kapat (dry-run)", "Telnet kapat (dry-run)"],
            "errors": [],
            "acs_restored": None,
        }

    # Prepare a copy of settings with SSH/Telnet explicitly turned off.
    off_settings = Settings(**{k: getattr(settings, k) for k in settings.__dataclass_fields__})
    off_settings.ssh_enable = False
    off_settings.telnet_enable = False

    acs_restored: bool | None = None
    state_path = Path(settings.state_file)
    previous: dict[str, Any] | None = None
    pending_payload: dict[str, Any] | None = None
    if state_path.is_file():
        try:
            loaded = json.loads(state_path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                prev = loaded.get("previous_management")
                if (
                    isinstance(prev, dict)
                    and prev.get("URL")
                    and loaded.get("restored") is not True
                ):
                    previous = prev
                    pending_payload = loaded
        except (OSError, ValueError):
            pass

    _emit_event(on_event, "login", "started", f"{settings.router} adresine giriş yapılıyor")
    with RouterWeb(off_settings, logger) as web:
        page = web.new_session()
        login = web.login(off_settings.admin_user, off_settings.admin_password, page)
        if not login.ok:
            _emit_event(on_event, "login", "error", f"Giriş başarısız: {login.message}")
            raise RuntimeError(f"router login failed for {off_settings.admin_user}: {login.message}")
        _emit_event(
            on_event,
            "login",
            "ok",
            f"Giriş başarılı: {off_settings.admin_user} (rol: {login.user_type or '-'})",
            {"user_type": login.user_type},
        )

        if previous is not None and pending_payload is not None:
            _emit_event(on_event, "restore_acs", "started", "Önceki ACS ayarı geri yükleniyor")
            acs_restored = web.restore_management(page, previous)
            if acs_restored:
                pending_payload["restored"] = True
                pending_payload["status"] = "restored"
                pending_payload["restored_timestamp"] = _utc_now()
                _write_state(state_path, pending_payload)
                _emit_event(on_event, "restore_acs", "ok", f"Orijinal ACS geri yüklendi: {previous.get('URL')}")
            else:
                _emit_event(on_event, "restore_acs", "warn", "Orijinal ACS geri yüklenemedi")

        applied = _apply_services_on_page(web, page, off_settings, logger, on_event)
        web.logout(page)

    ok = bool(applied.get("ok")) and (acs_restored is not False)
    changes = list(applied.get("changes") or [])
    if acs_restored is True and previous:
        changes.append(f"Orijinal ACS geri yüklendi ({previous.get('URL')})")

    errors = list(applied.get("errors") or [])
    if not ok and str(login.user_type or "").lower() != "admin":
        errors.append("SSH/Telnet kapatmak için kullanıcı adı olarak 'sUser' ile giriş yapmanız gerekebilir.")

    return {
        "ok": ok,
        "user_type": login.user_type,
        "changes": changes,
        "errors": errors,
        "state": applied.get("state"),
        "acs_restored": acs_restored,
        "message": ", ".join(changes) if ok else "; ".join(errors) or "Varsayılan duruma dönülemedi",
    }


def _normalize_cwmp_view(data: dict[str, Any]) -> dict[str, Any]:
    enable_key = (
        "enableCWMP"
        if "enableCWMP" in data
        else ("X_TP_EnableCWMP" if "X_TP_EnableCWMP" in data else None)
    )
    enable_val = str(data[enable_key]) == "1" if enable_key else None
    return {
        "enable_cwmp": enable_val,
        "enable_cwmp_key": enable_key,
        "url": str(data.get("URL") or ""),
        "username": str(data.get("username") or ""),
        "password": str(data.get("password") or ""),
        "periodic_inform_enable": str(data.get("periodicInformEnable") or "0") == "1",
        "periodic_inform_interval": _parse_int(data.get("periodicInformInterval"), 3600),
        "connection_request_url": str(data.get("connectionRequestURL") or ""),
        "connection_request_username": str(data.get("connectionRequestUsername") or ""),
        "connection_request_password": str(data.get("connectionRequestPassword") or ""),
        "manual_url": str(data.get("X_TP_UrlSetByManual") or "0") == "1",
        "raw": dict(data),
    }


def update_cwmp_settings(
    settings: Settings,
    updates: dict[str, Any],
    logger: logging.Logger | None = None,
    on_event: EventCallback | None = None,
) -> dict[str, Any]:
    """Read and update DEV2_MANAGEMENT_SERVER fields using a Superadmin session."""

    logger = logger or setup_logging(settings.log_file)
    settings.validate(require_new_password=False)

    if "periodic_inform_interval" in updates and updates["periodic_inform_interval"] is not None:
        interval = _parse_int(updates["periodic_inform_interval"], -1)
        if interval < 5:
            raise ValueError("Bilgilendirme aralığı en az 5 saniye olmalıdır")

    if settings.dry_run:
        _emit_event(on_event, "cwmp", "ok", "Simülasyon (dry-run): CWMP ayarları değiştirilmedi")
        return {
            "ok": True,
            "message": "dry-run: CWMP ayarları güncellenmedi",
            "cwmp_full": None,
        }

    _emit_event(on_event, "login", "started", f"{settings.router} adresine giriş yapılıyor")
    with RouterWeb(settings, logger) as web:
        page = web.new_session()
        login = web.login(settings.admin_user, settings.admin_password, page)
        if not login.ok:
            _emit_event(on_event, "login", "error", f"Giriş başarısız: {login.message}")
            raise RuntimeError(f"router login failed for {settings.admin_user}: {login.message}")
        if str(login.user_type or "").lower() != "admin":
            _emit_event(on_event, "login", "error", "CWMP güncelleme için Süper Yönetici oturumu gerekir")
            raise RuntimeError("CWMP ayarlarını güncellemek için Süper Yönetici (sUser) ile giriş yapmalısınız")
        _emit_event(
            on_event,
            "login",
            "ok",
            f"Süper Yönetici oturumu açıldı: {settings.admin_user}",
            {"user_type": login.user_type},
        )

        _emit_event(on_event, "cwmp", "started", "CWMP ayarları güncelleniyor")
        current_res = web.management_server_full(page)
        current_raw = current_res.data if current_res.ok and isinstance(current_res.data, dict) else {}

        dm_payload: dict[str, Any] = {}
        if updates.get("enable_cwmp") is not None:
            enable_key = (
                "enableCWMP"
                if "enableCWMP" in current_raw
                else ("X_TP_EnableCWMP" if "X_TP_EnableCWMP" in current_raw else "enableCWMP")
            )
            dm_payload[enable_key] = "1" if bool(updates["enable_cwmp"]) else "0"
        if "url" in updates and updates["url"] is not None:
            dm_payload["URL"] = str(updates["url"]).strip()
        if "username" in updates and updates["username"] is not None:
            dm_payload["username"] = str(updates["username"])
        if "password" in updates and updates["password"] is not None:
            dm_payload["password"] = str(updates["password"])
        if updates.get("periodic_inform_enable") is not None:
            dm_payload["periodicInformEnable"] = "1" if bool(updates["periodic_inform_enable"]) else "0"
        if updates.get("periodic_inform_interval") is not None:
            dm_payload["periodicInformInterval"] = str(_parse_int(updates["periodic_inform_interval"], 3600))
        if "connection_request_username" in updates and updates["connection_request_username"] is not None:
            dm_payload["connectionRequestUsername"] = str(updates["connection_request_username"])
        if "connection_request_password" in updates and updates["connection_request_password"] is not None:
            dm_payload["connectionRequestPassword"] = str(updates["connection_request_password"])
        if updates.get("manual_url") is not None:
            dm_payload["X_TP_UrlSetByManual"] = "1" if bool(updates["manual_url"]) else "0"

        if not dm_payload:
            raise ValueError("Güncellenecek en az bir CWMP alanı gönderilmelidir")

        res = web.set_management_server_data(page, dm_payload)
        if not res.ok:
            _emit_event(on_event, "cwmp", "error", f"CWMP güncelleme reddedildi: {res.error}")
            raise RuntimeError(f"CWMP ayarları güncellenemedi: {res.error}")

        refreshed = web.management_server_full(page)
        cwmp_view = (
            _normalize_cwmp_view(refreshed.data)
            if refreshed.ok and isinstance(refreshed.data, dict)
            else None
        )
        web.logout(page)

    _emit_event(on_event, "cwmp", "ok", "CWMP ayarları başarıyla güncellendi")
    return {
        "ok": True,
        "user_type": login.user_type,
        "cwmp_full": cwmp_view,
        "message": "CWMP ayarları başarıyla güncellendi",
    }


def analyze_discovery(info: dict[str, Any]) -> dict[str, Any]:
    """Summarize router role, detected Superadmin account, and TR-069 unlock readiness."""

    login = info.get("login") or {}
    login_ok = bool(login.get("ok"))
    user_type = login.get("user_type")
    user_cfg = info.get("user_cfg") if isinstance(info.get("user_cfg"), dict) else {}
    mgmt = info.get("management_server") if isinstance(info.get("management_server"), dict) else {}
    pages = info.get("pages") if isinstance(info.get("pages"), dict) else {}

    admin_name = str(user_cfg.get("adminName") or "").strip() or None
    superadmin_exists = bool(admin_name)
    detected_superadmin = admin_name or "sUser"
    admin_enable = user_cfg.get("adminEnable")
    admin_default_pwd_sign = user_cfg.get("adminDefaultPwdSign")
    if admin_default_pwd_sign is None:
        admin_default_pwd_sign = user_cfg.get("AdminDefaultPwdSign")
    admin_pwd_set = bool(user_cfg.get("adminPwd"))
    already_superadmin = login_ok and str(user_type or "").lower() == "admin"
    can_read_acs = bool(mgmt.get("URL"))
    can_unlock = bool(login_ok and can_read_acs)

    if not login_ok:
        summary = f"Giriş başarısız: {login.get('message') or 'kimlik bilgileri doğrulanamadı'}"
    elif already_superadmin:
        summary = (
            f"Şu an süper yönetici ({detected_superadmin}) olarak bağlısınız. "
            "İsterseniz şifresini değiştirebilir, SSH/Telnet açabilir veya güvenli duruma geri dönebilirsiniz."
        )
    elif superadmin_exists and can_unlock:
        if str(admin_default_pwd_sign) == "1":
            summary = (
                f"Modemde '{detected_superadmin}' süper yönetici hesabı kayıtlı (varsayılan şifre bayrağı aktif). "
                "Şifresini bilmiyorsanız veya değiştirmek istiyorsanız aşağıdan yeni şifre belirleyebilirsiniz."
            )
        else:
            summary = (
                f"Modemde '{detected_superadmin}' süper yönetici hesabı zaten kayıtlı görünüyor (şifresi özel olarak ayarlanmış). "
                "Şifresini unuttuysanız aşağıdan yeni bir şifre belirleyip sıfırlayabilirsiniz."
            )
    elif can_unlock:
        summary = (
            f"Standart '{user_type or 'User'}' girişi yapıldı. Süper yönetici adı gizli görünüyor; "
            f"yine de '{detected_superadmin}' hesabı için aşağıdan yeni şifre belirleyebilirsiniz."
        )
    else:
        summary = (
            f"Giriş başarılı (rol: {user_type or '-'}), ancak yönetim sunucusu ayarları okunamadı."
        )

    return {
        "login_ok": login_ok,
        "current_role": user_type,
        "already_superadmin": already_superadmin,
        "superadmin_exists": superadmin_exists,
        "admin_default_pwd_sign": admin_default_pwd_sign,
        "detected_superadmin_user": detected_superadmin,
        "admin_name_from_cfg": admin_name,
        "admin_enable": admin_enable,
        "admin_pwd_set": admin_pwd_set,
        "can_unlock_via_tr069": can_unlock,
        "acs_url": mgmt.get("URL"),
        "cwmp_page_status": pages.get("cwmp.htm"),
        "services": info.get("services"),
        "summary": summary,
    }


def probe_router(
    settings: Settings,
    logger: logging.Logger | None = None,
    pages: list[str] | None = None,
    on_event: EventCallback | None = None,
) -> dict[str, Any]:
    """Collect read-only information about the router and the current role."""

    logger = logger or setup_logging(settings.log_file)
    info: dict[str, Any] = {
        "router": settings.router,
        "login_user": settings.admin_user,
    }
    _emit_event(on_event, "login", "started", f"{settings.router} adresine giriş yapılıyor")
    with RouterWeb(settings, logger) as web:
        page = web.new_session()
        login = web.login(settings.admin_user, settings.admin_password, page)
        info["login"] = {
            "ok": login.ok,
            "user_type": login.user_type,
            "message": login.message,
        }
        _emit_event(
            on_event,
            "login",
            "ok" if login.ok else "error",
            f"Giriş {'başarılı' if login.ok else 'başarısız'} (rol: {login.user_type or '-'})",
            info["login"],
        )
        if login.ok:
            _emit_event(on_event, "probe", "progress", "Kullanıcı, yönetim sunucusu, SSH/Telnet ve sayfa izinleri okunuyor")
            cfg = web.user_cfg(page)
            info["user_cfg"] = redact_user_cfg(cfg.data) if cfg.ok else {"error": cfg.error}
            mgmt = web.management_server(page)
            info["management_server"] = mgmt.data if mgmt.ok else {"error": mgmt.error}
            if str(login.user_type or "").lower() == "admin":
                mgmt_full = web.management_server_full(page)
                if mgmt_full.ok and isinstance(mgmt_full.data, dict):
                    info["cwmp_full"] = _normalize_cwmp_view(mgmt_full.data)
            info["services"] = _read_services(
                web,
                page,
                settings.router,
                default_ssh_port=settings.ssh_port,
                default_telnet_port=settings.telnet_port,
            )
            info["pages"] = web.page_statuses(page, pages or PROBE_PAGES)
            _emit_event(on_event, "probe", "ok", "Cihaz incelemesi tamamlandı")
        web.logout(page)
    info["discovery"] = analyze_discovery(info)
    return info


def restore_from_state(
    settings: Settings,
    logger: logging.Logger | None = None,
    on_event: EventCallback | None = None,
) -> tuple[bool, str]:
    """Restore the management server settings stored by a previous unlock."""

    logger = logger or setup_logging(settings.log_file)
    state_path = Path(settings.state_file)
    if not state_path.exists():
        return False, f"state file not found: {state_path}"
    try:
        payload = json.loads(state_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return False, f"could not read state file: {exc}"

    previous = payload.get("previous_management")
    if not isinstance(previous, dict) or not previous.get("URL"):
        return False, "state file does not contain previous management server settings"

    _emit_event(on_event, "login", "started", f"{settings.router} adresine giriş yapılıyor")
    with RouterWeb(settings, logger) as web:
        page = web.new_session()
        login = web.login(settings.admin_user, settings.admin_password, page)
        if not login.ok:
            _emit_event(on_event, "login", "error", f"Giriş başarısız: {login.message}")
            return False, f"router login failed: {login.message}"
        _emit_event(on_event, "restore_acs", "started", "Önceki ACS ayarları geri yazılıyor")
        restored = web.restore_management(page, previous)
        web.logout(page)
    if not restored:
        _emit_event(on_event, "restore_acs", "error", "Router geri yükleme isteğini reddetti")
        return False, "router rejected the restore request"
    payload["restored"] = True
    payload["status"] = "restored"
    payload["restored_timestamp"] = _utc_now()
    _write_state(state_path, payload)
    logger.info("management server restored to %s", previous.get("URL"))
    _emit_event(
        on_event,
        "restore_acs",
        "ok",
        f"ACS adresi geri yüklendi: {previous.get('URL')}",
        {"previous_url": previous.get("URL")},
    )
    return True, f"management server restored to {previous.get('URL')}"


def unlock_suser(
    settings: Settings,
    logger: logging.Logger | None = None,
    on_event: EventCallback | None = None,
) -> UnlockResult:
    """Run the full TR-069 password-reset workflow."""

    logger = logger or setup_logging(settings.log_file)
    _emit_event(on_event, "preflight", "started", "Ayarlar ve ağ koşulları doğrulanıyor")
    settings.validate(require_new_password=True)

    if settings.dry_run:
        _emit_event(on_event, "preflight", "ok", "Simülasyon (dry-run) tamamlandı; değişiklik yapılmadı")
        return UnlockResult(
            ok=True,
            message=(
                f"dry-run: would set user instance {settings.user_instance} "
                f"({settings.target_user}) via a local ACS on port {settings.acs_port}"
            ),
        )

    local_ip = settings.bind_ip or detect_local_ip(settings.router)
    acs_url = f"http://{local_ip}:{settings.acs_port}/"

    if not port_available(settings.acs_port, "0.0.0.0"):
        raise RuntimeError(
            f"port {settings.acs_port} is already in use; close the other process "
            "or choose a different --acs-port"
        )

    logger.info("local LAN address: %s", local_ip)
    logger.info("temporary ACS URL: %s", acs_url)
    _emit_event(
        on_event,
        "preflight",
        "ok",
        f"Yerel ACS adresi hazır: {acs_url}",
        {"local_ip": local_ip, "acs_url": acs_url, "port": settings.acs_port},
    )

    def _on_acs_phase(phase: str, data: dict[str, Any]) -> None:
        if phase == "inform":
            _emit_event(
                on_event,
                "wait_inform",
                "ok",
                f"Router Inform alındı (olaylar: {', '.join(data.get('events') or []) or '-'})",
                data,
            )
        elif phase == "gpn_sent":
            _emit_event(on_event, "tr069", "progress", "Kullanıcı tablosu sorgulanıyor (GetParameterNames)", data)
        elif phase == "gpv_sent":
            _emit_event(
                on_event,
                "tr069",
                "progress",
                f"{data.get('target_username')} için CWMP User.<n> örneği doğrulanıyor",
                data,
            )
        elif phase == "gpv_matched":
            _emit_event(
                on_event,
                "tr069",
                "progress",
                f"Eşleşme bulundu: {data.get('username')} → User.{data.get('instance')}",
                data,
            )
        elif phase == "gpn_missing":
            _emit_event(on_event, "tr069", "error", str(data.get("error") or "Kullanıcı örneği bulunamadı"), data)
        elif phase == "spv_sent":
            _emit_event(
                on_event,
                "tr069",
                "progress",
                f"User.{data.get('instance')}.Password güncelleniyor (SetParameterValues)",
                data,
            )
        elif phase == "spv_done":
            status = data.get("status")
            _emit_event(
                on_event,
                "tr069",
                "ok" if status == 0 else "error",
                f"SetParameterValues yanıtı: Status {status}",
                data,
            )
        elif phase == "fault":
            _emit_event(
                on_event,
                "tr069",
                "error",
                f"CPE Fault {data.get('code')}: {data.get('text')}",
                data,
            )

    acs = CwmpAcs(
        port=settings.acs_port,
        bind_ip="0.0.0.0",
        instance=settings.user_instance,
        new_password=settings.new_password,
        logger=logger,
        capture_dir=settings.capture_dir,
        on_phase=_on_acs_phase,
        target_username=settings.target_user,
    )
    acs.start()

    previous: dict[str, Any] | None = None
    changed = False
    restored = False
    acs_result: AcsResult | None = None
    state_path: str | None = str(Path(settings.state_file))

    try:
        _emit_event(on_event, "login", "started", f"{settings.router} web arayüzüne giriş yapılıyor")
        with RouterWeb(settings, logger) as web:
            page = web.new_session()
            login = web.login(settings.admin_user, settings.admin_password, page)
            if not login.ok:
                _emit_event(on_event, "login", "error", f"Giriş başarısız: {login.message}")
                raise RuntimeError(
                    f"router login failed for {settings.admin_user}: {login.message}"
                )
            logger.info("logged in as %s (role: %s)", settings.admin_user, login.user_type)
            _emit_event(
                on_event,
                "login",
                "ok",
                f"Giriş başarılı: {settings.admin_user} (rol: {login.user_type or '-'})",
                {"user_type": login.user_type},
            )

            _emit_event(on_event, "backup_acs", "started", "Mevcut ManagementServer ayarları yedekleniyor")
            mgmt = web.management_server(page)
            if mgmt.ok and isinstance(mgmt.data, dict):
                previous = mgmt.data
                logger.info(
                    "current management server: %s (interval %ss)",
                    previous.get("URL"),
                    previous.get("periodicInformInterval"),
                )
                _write_state(
                    state_path,
                    _state_payload(
                        settings,
                        status="prepared",
                        local_ip=local_ip,
                        acs_url=acs_url,
                        previous=previous,
                    ),
                )
                _emit_event(
                    on_event,
                    "backup_acs",
                    "ok",
                    f"Orijinal ACS kaydedildi: {previous.get('URL')}",
                    {"previous_url": previous.get("URL"), "interval": previous.get("periodicInformInterval")},
                )
            else:
                logger.warning("could not read management server settings: %s", mgmt.error)
                _emit_event(
                    on_event,
                    "backup_acs",
                    "warn",
                    f"Mevcut ACS ayarları okunamadı: {mgmt.error}",
                )

            if settings.restore_acs and (not previous or not previous.get("URL")):
                raise RuntimeError(
                    "could not read the current management server URL; refusing to "
                    "change the ACS URL without a restore point (use --no-restore-acs "
                    "only if you can restore it manually)"
                )

            try:
                _emit_event(
                    on_event,
                    "wait_inform",
                    "started",
                    f"ACS URL geçici olarak {acs_url} adresine yönlendiriliyor",
                    {"acs_url": acs_url, "timeout": settings.timeout},
                )
                applied = web.set_management_server(
                    page,
                    acs_url,
                    settings.inform_interval,
                    manual=True,
                )
                if not applied.ok:
                    raise RuntimeError(f"could not point the ACS URL at {acs_url}: {applied.error}")
                changed = True
                logger.info("ACS URL changed; waiting up to %ss for the CPE", settings.timeout)
                _emit_event(
                    on_event,
                    "wait_inform",
                    "progress",
                    f"Router'ın {settings.acs_port} portuna Inform göndermesi bekleniyor (en fazla {settings.timeout} sn)",
                    {"acs_url": acs_url, "timeout": settings.timeout},
                )

                if not acs.wait(settings.timeout):
                    logger.warning("no Inform received; re-applying management settings")
                    _emit_event(
                        on_event,
                        "wait_inform",
                        "warn",
                        "İlk sürede Inform alınmadı; ACS ayarı yeniden uygulanıyor (60 sn ek bekleme)",
                        {"timeout": 60},
                    )
                    web.set_management_server(
                        page,
                        acs_url,
                        settings.inform_interval,
                        manual=True,
                    )
                    acs.wait(60)

                acs_result = acs.result()
                if acs_result.fault is not None:
                    logger.error("CPE returned fault %s", acs_result.fault)
                elif acs_result.spv_status not in (0, None):
                    logger.error("CPE rejected the password change: %s", acs_result.spv_status)
                elif acs_result.spv_status == 0:
                    logger.info("password updated for user instance %s", acs_result.instance)
                else:
                    logger.error("password change did not complete: %s", acs_result.error)
            finally:
                if settings.restore_acs and changed and previous:
                    _emit_event(on_event, "restore_acs", "started", "Orijinal ACS ayarları geri yükleniyor")
                    restored = web.restore_management(page, previous)
                    if restored:
                        logger.info("original management server settings restored")
                        _emit_event(
                            on_event,
                            "restore_acs",
                            "ok",
                            f"Orijinal ACS geri yüklendi: {previous.get('URL')}",
                            {"previous_url": previous.get("URL")},
                        )
                    else:
                        logger.warning(
                            "could not restore the original management server settings; "
                            "the state file keeps them for the restore command"
                        )
                        _emit_event(
                            on_event,
                            "restore_acs",
                            "warn",
                            "Orijinal ACS otomatik geri yüklenemedi; yedek state dosyasında saklanıyor",
                        )
                web.logout(page)
    except Exception:
        _write_state(
            state_path,
            _state_payload(
                settings,
                status="failed",
                local_ip=local_ip,
                acs_url=acs_url,
                previous=previous,
                restored=restored,
            ),
        )
        raise
    finally:
        acs.stop()

    if acs_result is None:
        acs_result = acs.result()

    verified: bool | None = None
    user_type: str | None = None
    services_result: dict[str, Any] | None = None
    want_services = settings.ssh_enable is not None or settings.telnet_enable is not None

    if acs_result.ok and (settings.verify or want_services):
        logger.info("opening single post-unlock session as %s", settings.target_user)
        if settings.verify:
            _emit_event(
                on_event,
                "verify",
                "started",
                f"{settings.target_user} için tek seferlik giriş doğrulanıyor",
            )
        with RouterWeb(settings, logger) as web:
            page = web.new_session()
            login_result = web.login(settings.target_user, settings.new_password, page)
            verified = login_result.ok
            user_type = login_result.user_type
            logger.info(
                "verification: ok=%s role=%s%s",
                verified,
                user_type,
                "" if verified else f" ({login_result.message})",
            )
            if settings.verify:
                _emit_event(
                    on_event,
                    "verify",
                    "ok" if verified else "error",
                    f"Doğrulama {'başarılı' if verified else 'başarısız'}: {login_result.message}",
                    {"ok": verified, "user_type": user_type},
                )
            else:
                _emit_event(on_event, "verify", "skipped", "Giriş doğrulaması kullanıcı tarafından atlandı")

            if want_services:
                if verified:
                    services_result = _apply_services_on_page(web, page, settings, logger, on_event)
                else:
                    services_result = {
                        "ok": False,
                        "changes": [],
                        "errors": ["sUser girişi başarısız olduğu için SSH/Telnet uygulanamadı"],
                    }
                    _emit_event(
                        on_event,
                        "services",
                        "error",
                        "sUser oturumu açılamadığı için SSH/Telnet uygulanamadı",
                        services_result,
                    )
            else:
                _emit_event(on_event, "services", "skipped", "Ek SSH/Telnet yaması seçilmedi")
            web.logout(page)
    elif acs_result.ok:
        _emit_event(on_event, "verify", "skipped", "Giriş doğrulaması kullanıcı tarafından atlandı")
        _emit_event(on_event, "services", "skipped", "Ek SSH/Telnet yaması seçilmedi")

    ok = acs_result.ok and verified is not False
    if acs_result.ok and verified is False:
        message = (
            "password change reported success, but the verification login failed; "
            "do not retry blindly or the account may be locked"
        )
    elif acs_result.ok:
        svc_note = ""
        if services_result and services_result.get("changes"):
            svc_note = f"; {'; '.join(services_result['changes'])}"
        elif services_result and not services_result.get("ok"):
            svc_note = f"; servis uyarısı: {'; '.join(services_result.get('errors') or [])}"
        message = (
            f"user {settings.target_user} (instance {acs_result.instance}) password updated"
            + (f"; login verified with role {user_type}" if verified else "")
            + svc_note
        )
    else:
        message = acs_result.error or "the password change did not complete"

    result = UnlockResult(
        ok=ok,
        message=message,
        local_ip=local_ip,
        acs_url=acs_url,
        acs=acs_result,
        verified=verified,
        user_type=user_type,
        previous_management=previous,
        restored=restored,
        state_path=state_path,
        services=services_result,
    )
    _write_state(
        state_path,
        _state_payload(
            settings,
            status="success" if ok else "failed",
            local_ip=local_ip,
            acs_url=acs_url,
            previous=previous,
            result=result,
        ),
    )
    return result
