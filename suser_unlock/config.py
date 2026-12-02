from __future__ import annotations

import json
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any

UI_DATA_DIR = Path(".suser_data")
UI_PREFS_FILE = UI_DATA_DIR / "preferences.json"
_PREF_SAFE_KEYS = (
    "router",
    "admin_user",
    "target_user",
    "user_instance",
    "acs_port",
    "bind_ip",
    "inform_interval",
    "timeout",
    "login_timeout",
    "headless",
    "browser_channel",
    "restore_acs",
    "verify",
    "dry_run",
    "ssh_port",
    "telnet_port",
    "theme",
)


@dataclass
class Settings:
    """All runtime settings for the unlock workflow."""

    router: str = "192.168.0.1"
    admin_user: str = "admin"
    admin_password: str = ""
    target_user: str = "sUser"
    new_password: str = ""
    user_instance: int = 2
    acs_port: int = 7547
    bind_ip: str | None = None
    inform_interval: int = 30
    timeout: int = 180
    login_timeout: int = 30
    headless: bool = True
    browser_channel: str = "msedge"
    restore_acs: bool = True
    verify: bool = True
    dry_run: bool = False
    yes: bool = False
    ssh_enable: bool | None = None
    ssh_port: int = 22
    telnet_enable: bool | None = None
    telnet_port: int = 2323
    state_file: str = "suser_unlock.restore.json"
    log_file: str = "suser_unlock.log"
    capture_dir: str = "acs_requests"

    def validate(self, require_new_password: bool = True) -> None:
        errors: list[str] = []

        if not self.router.strip():
            errors.append("router is required")
        if not self.admin_user.strip():
            errors.append("admin_user is required")
        if not self.admin_password:
            errors.append("admin_password is required")

        if require_new_password:
            if not self.new_password:
                errors.append("new_password is required")
            if len(self.new_password) < 8:
                errors.append("new_password must be at least 8 characters")
            if len(self.new_password) > 32:
                errors.append("new_password must be at most 32 characters")
            if " " in self.new_password:
                errors.append("new_password must not contain spaces")

        if self.user_instance < 1:
            errors.append("user_instance must be >= 1")
        if not (1 <= self.acs_port <= 65535):
            errors.append("acs_port must be between 1 and 65535")
        if self.inform_interval < 5:
            errors.append("inform_interval must be >= 5 seconds")
        if self.timeout < 30:
            errors.append("timeout must be >= 30 seconds")
        if self.login_timeout < 5:
            errors.append("login_timeout must be >= 5 seconds")
        if not (1 <= self.ssh_port <= 65535):
            errors.append("ssh_port must be between 1 and 65535")
        if not (1 <= self.telnet_port <= 65535):
            errors.append("telnet_port must be between 1 and 65535")

        if errors:
            raise ValueError("; ".join(errors))

    @classmethod
    def for_ui(cls, data_dir: str | Path = UI_DATA_DIR, **overrides: Any) -> Settings:
        """Create Settings configured to store UI artifacts cleanly inside data_dir."""

        base = Path(data_dir)
        base.mkdir(parents=True, exist_ok=True)
        defaults: dict[str, Any] = {
            "yes": True,
            "state_file": str(base / "suser_unlock.restore.json"),
            "log_file": str(base / "suser_unlock.log"),
            "capture_dir": str(base / "acs_requests"),
        }
        defaults.update({k: v for k, v in overrides.items() if v is not None or k == "bind_ip"})
        known = {f.name for f in fields(cls)}
        filtered = {k: v for k, v in defaults.items() if k in known}
        return cls(**filtered)

    def safe_dict(self) -> dict[str, Any]:
        """Return settings without secret password fields."""

        raw = asdict(self)
        raw.pop("admin_password", None)
        raw.pop("new_password", None)
        return raw

    @classmethod
    def load(cls, path: str | Path) -> Settings:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        known = {f.name for f in fields(cls)}
        unknown = sorted(set(data) - known)
        if unknown:
            raise ValueError(f"unknown config keys: {', '.join(unknown)}")
        return cls(**data)

    def save(self, path: str | Path) -> None:
        Path(path).write_text(
            json.dumps(asdict(self), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )


def load_ui_preferences(path: str | Path = UI_PREFS_FILE) -> dict[str, Any]:
    """Load non-secret UI preferences; returns defaults if missing or invalid."""

    defaults = Settings().safe_dict()
    defaults.setdefault("theme", "dark")
    result = {k: defaults.get(k) for k in _PREF_SAFE_KEYS}
    target = Path(path)
    if not target.exists():
        return result
    try:
        loaded = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return result
    if isinstance(loaded, dict):
        for key in _PREF_SAFE_KEYS:
            if key in loaded:
                result[key] = loaded[key]
    return result


def save_ui_preferences(data: dict[str, Any], path: str | Path = UI_PREFS_FILE) -> dict[str, Any]:
    """Persist non-secret UI preferences to disk."""

    current = load_ui_preferences(path)
    for key in _PREF_SAFE_KEYS:
        if key in data:
            current[key] = data[key]
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(current, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return current
