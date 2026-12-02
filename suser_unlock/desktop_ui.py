"""Modern cross-platform desktop UI for sUser Unlock (pure Python Tkinter).

Features a clean two-column dashboard layout inspired by modern desktop apps:
persistent left navigation sidebar with active accent strip, flat top header,
smooth Canvas pill switches, padded input fields, Midnight Indigo Dark & Crisp
White themes, masked CWMP secrets with hover-revealed eye toggles, and live
telemetry — requiring zero Chrome, Edge, WebView, or third-party GUI packages.
"""

from __future__ import annotations

import base64
import json
import queue
import secrets
import string
import sys
import threading
import webbrowser
from pathlib import Path
from typing import Any, Callable

from . import __version_display__
from .config import UI_DATA_DIR
from .ui_server import UiController, _read_ui_asset

_PALETTES: dict[str, dict[str, str]] = {
    "dark": {
        "sidebar": "#14132B",
        "sidebar_hover": "#1F1D42",
        "sidebar_active": "#2B2759",
        "bg": "#1B1936",
        "topbar": "#171530",
        "card": "#232146",
        "card_alt": "#1D1B3B",
        "input_bg": "#15132D",
        "border": "#2B2855",
        "border_focus": "#A855F7",
        "fg": "#F8FAFC",
        "muted": "#9E9BC7",
        "accent": "#8B5CF6",
        "accent_hover": "#7C3AED",
        "accent_fg": "#FFFFFF",
        "stripe": "#EC4899",
        "sec_bg": "#2E2B58",
        "sec_hover": "#3A366E",
        "sec_fg": "#E2E8F0",
        "switch_off": "#373363",
        "knob": "#FFFFFF",
        "link": "#A78BFA",
        "star_bg": "#29204A",
        "star_fg": "#FBBF24",
        "ok_bg": "#0F2E24",
        "ok_fg": "#34D399",
        "warn_bg": "#2E2411",
        "warn_fg": "#FBBF24",
        "err_bg": "#361724",
        "err_fg": "#FB7185",
    },
    "light": {
        "sidebar": "#FFFFFF",
        "sidebar_hover": "#F1F3FA",
        "sidebar_active": "#EDE9FE",
        "bg": "#F3F4F9",
        "topbar": "#FFFFFF",
        "card": "#FFFFFF",
        "card_alt": "#EEF0F8",
        "input_bg": "#F1F3F9",
        "border": "#E2E5F0",
        "border_focus": "#7C3AED",
        "fg": "#0F172A",
        "muted": "#64748B",
        "accent": "#7C3AED",
        "accent_hover": "#6D28D9",
        "accent_fg": "#FFFFFF",
        "stripe": "#7C3AED",
        "sec_bg": "#E4E7F2",
        "sec_hover": "#D5D9EA",
        "sec_fg": "#0F172A",
        "switch_off": "#CBD5E1",
        "knob": "#FFFFFF",
        "link": "#6D28D9",
        "star_bg": "#FEF3C7",
        "star_fg": "#B45309",
        "ok_bg": "#DCFCE7",
        "ok_fg": "#15803D",
        "warn_bg": "#FEF3C7",
        "warn_fg": "#B45309",
        "err_bg": "#FEE2E2",
        "err_fg": "#B91C1C",
    },
}


def _enable_hidpi() -> None:
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(  # type: ignore[attr-defined]
                "sansurnet.suserunlock.1"
            )
        except Exception:
            pass
        try:
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)  # type: ignore[attr-defined]
        except Exception:
            pass


def _ui_font() -> str:
    if sys.platform == "darwin":
        return "SF Pro Text"
    if sys.platform.startswith("linux"):
        return "Ubuntu"
    return "Segoe UI"


def _mono_font() -> str:
    if sys.platform == "darwin":
        return "Menlo"
    if sys.platform.startswith("linux"):
        return "DejaVu Sans Mono"
    return "Consolas"


def _random_password(length: int = 16) -> str:
    alphabet = string.ascii_letters + string.digits + "!@#$%-_"
    req = [
        secrets.choice(string.ascii_uppercase),
        secrets.choice(string.ascii_lowercase),
        secrets.choice(string.digits),
        secrets.choice("!@#$%-_"),
    ]
    rest = [secrets.choice(alphabet) for _ in range(max(4, length - len(req)))]
    chars = req + rest
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


_REPO_URL = "https://github.com/AlperenAKKAYA99/SansurNet-sUser-Unlock-TP-Link-EB810v"
_LEGAL_SUMMARY = (
    "Yalnızca eğitim ve araştırma amaçlıdır — kullanılması tavsiye edilmez.\n"
    "Doğabilecek teknik, garanti, İSS sözleşmesi ve yasal sorumluluk kullanıcıya aittir."
)
_LEGAL_FULL = (
    "SansurNet sUser Unlock — Eğitim ve Sorumluluk Reddi Bildirimi\n\n"
    "• Bu yazılım yalnızca eğitim, teknik inceleme ve yetkili laboratuvar araştırması "
    "amacıyla yayınlanmıştır.\n"
    "• Aktif/üretim modemler üzerinde kullanılması tavsiye edilmez.\n"
    "• Cihaz garantisinin geçersiz kalması, İSS (ISP) sözleşme şartları, yapılandırma "
    "bozulması, ağ kesintisi, hesap kilidi veya yasal yükümlülüklerden doğabilecek "
    "hiçbir doğrudan ya da dolaylı zarardan geliştirici sorumlu değildir.\n"
    "• Tüm kullanım riski ve sorumluluğu kullanıcıya aittir; yalnızca kendi mülkiyetinizde "
    "olan ve açık yetkiniz bulunan cihazlarda kullanın.\n\n"
    f"Resmi Kaynak: {_REPO_URL}"
)


class _ToggleSwitch:
    """Crisp flat Canvas pill switch synchronized with a tkinter.BooleanVar."""

    def __init__(self, parent: Any, tk_mod: Any, var: Any, *, on_change: Callable[[], None] | None = None) -> None:
        self.tk = tk_mod
        self.var = var
        self.on_change = on_change
        self.palette = _PALETTES["dark"]
        self.enabled = True
        self.canvas = tk_mod.Canvas(
            parent,
            width=46,
            height=24,
            bd=0,
            highlightthickness=0,
            cursor="hand2",
        )
        self.canvas.bind("<Button-1>", self._toggle)
        self.var.trace_add("write", lambda *_: self.redraw())
        self.redraw()

    def pack(self, **kwargs: Any) -> None:
        self.canvas.pack(**kwargs)

    def set_enabled(self, enabled: bool) -> None:
        self.enabled = bool(enabled)
        self.canvas.configure(cursor="hand2" if self.enabled else "arrow")
        self.redraw()

    def _toggle(self, _evt: Any = None) -> None:
        if not self.enabled:
            return
        self.var.set(not bool(self.var.get()))
        if self.on_change:
            self.on_change()

    def set_palette(self, palette: dict[str, str], host_bg: str) -> None:
        self.palette = palette
        self.canvas.configure(bg=host_bg)
        self.redraw()

    def redraw(self) -> None:
        c = self.canvas
        c.delete("all")
        on = bool(self.var.get()) and self.enabled
        track = self.palette["accent"] if on else self.palette["switch_off"]
        knob = self.palette["knob"] if self.enabled else self.palette["muted"]
        # Pill track
        c.create_oval(2, 2, 22, 22, fill=track, outline=track)
        c.create_oval(24, 2, 44, 22, fill=track, outline=track)
        c.create_rectangle(12, 2, 34, 22, fill=track, outline=track)
        # Knob
        kx = 25 if on else 4
        c.create_oval(kx, 4, kx + 16, 20, fill=knob, outline=knob)


class _SlimScrollbar:
    """Slim, arrowless flat Canvas scrollbar matching Dark & Light themes."""

    def __init__(self, parent: Any, tk_mod: Any, command: Callable[..., Any]) -> None:
        self.tk = tk_mod
        self.command = command
        self.palette = _PALETTES["dark"]
        self._first = 0.0
        self._last = 1.0
        self._drag_offset = 0.0
        self.canvas = tk_mod.Canvas(
            parent,
            width=8,
            bd=0,
            highlightthickness=0,
            cursor="hand2",
            takefocus=0,
        )
        self.canvas.bind("<Configure>", lambda _e: self._redraw())
        self.canvas.bind("<Button-1>", self._on_press)
        self.canvas.bind("<B1-Motion>", self._on_drag)

    def pack(self, **kwargs: Any) -> None:
        self.canvas.pack(**kwargs)

    def set_palette(self, palette: dict[str, str], host_bg: str) -> None:
        self.palette = palette
        self.canvas.configure(bg=host_bg)
        self._redraw()

    def set(self, first: Any, last: Any) -> None:
        try:
            self._first = max(0.0, min(1.0, float(first)))
            self._last = max(self._first, min(1.0, float(last)))
        except (TypeError, ValueError):
            self._first, self._last = 0.0, 1.0
        self._redraw()

    def _redraw(self) -> None:
        c = self.canvas
        c.delete("all")
        h = max(1, int(c.winfo_height()))
        if self._first <= 0.001 and self._last >= 0.999:
            return
        span = max(0.08, self._last - self._first)
        top = self._first * h
        bot = min(float(h), max(top + 22.0, (self._first + span) * h))
        if bot > h:
            top = max(0.0, h - (bot - top))
            bot = float(h)
        fill = self.palette["sec_bg"]
        c.create_rectangle(2, top + 2, 6, bot - 2, fill=fill, outline=fill)

    def _on_press(self, evt: Any) -> None:
        h = max(1, int(self.canvas.winfo_height()))
        thumb_top = self._first * h
        thumb_bot = self._last * h
        if thumb_top <= evt.y <= thumb_bot:
            self._drag_offset = float(evt.y) - thumb_top
        else:
            span = (self._last - self._first) * h
            self._drag_offset = span / 2.0
            self._move_to_y(float(evt.y))

    def _on_drag(self, evt: Any) -> None:
        self._move_to_y(float(evt.y))

    def _move_to_y(self, y: float) -> None:
        h = max(1, int(self.canvas.winfo_height()))
        frac = max(0.0, min(1.0 - (self._last - self._first), (y - self._drag_offset) / float(h)))
        try:
            self.command("moveto", str(frac))
        except Exception:
            pass


class _FlatSelect:
    """Borderless flat dropdown select replacing chunky native ttk.Combobox."""

    def __init__(
        self,
        parent: Any,
        tk_mod: Any,
        var: Any,
        *,
        font_name: str,
        on_select: Callable[[], None] | None = None,
    ) -> None:
        self.tk = tk_mod
        self.var = var
        self.font_name = font_name
        self.on_select = on_select
        self._values: list[str] = []
        self.palette = _PALETTES["dark"]

        self.frame = tk_mod.Frame(parent, bd=0, padx=10, pady=7, highlightthickness=1, cursor="hand2")
        self.lbl = tk_mod.Label(
            self.frame,
            textvariable=var,
            anchor="w",
            font=(font_name, 10),
            cursor="hand2",
        )
        self.lbl.pack(side="left", fill="x", expand=True)
        self.arrow = tk_mod.Label(
            self.frame,
            text="▾",
            font=(font_name, 9, "bold"),
            padx=4,
            cursor="hand2",
        )
        self.arrow.pack(side="right")

        for w in (self.frame, self.lbl, self.arrow):
            w.bind("<Button-1>", self._open_menu)
            w.bind("<Enter>", lambda _e: self.frame.configure(highlightbackground=self.palette["border"]))
            w.bind("<Leave>", lambda _e: self.frame.configure(highlightbackground=self.palette["input_bg"]))

    def __setitem__(self, key: str, value: Any) -> None:
        if key == "values":
            self._values = [str(v) for v in (value or [])]

    def __getitem__(self, key: str) -> Any:
        if key == "values":
            return self._values
        raise KeyError(key)

    def pack(self, **kwargs: Any) -> None:
        self.frame.pack(**kwargs)

    def grid(self, **kwargs: Any) -> None:
        self.frame.grid(**kwargs)

    def set_palette(self, palette: dict[str, str]) -> None:
        self.palette = palette
        self.frame.configure(bg=palette["input_bg"], highlightbackground=palette["input_bg"])
        self.lbl.configure(bg=palette["input_bg"], fg=palette["fg"])
        self.arrow.configure(bg=palette["input_bg"], fg=palette["muted"])

    def _open_menu(self, _evt: Any = None) -> None:
        p = self.palette
        menu = self.tk.Menu(
            self.frame,
            tearoff=0,
            bd=0,
            bg=p["card"],
            fg=p["fg"],
            activebackground=p["accent"],
            activeforeground=p["accent_fg"],
            disabledforeground=p["muted"],
            font=(self.font_name, 9),
        )
        if not self._values:
            menu.add_command(label="(Henüz kayıt yok)", state="disabled")
        else:
            for item in self._values:
                menu.add_command(
                    label=item,
                    command=lambda val=item: self._choose(val),
                )
        try:
            x = self.frame.winfo_rootx()
            y = self.frame.winfo_rooty() + self.frame.winfo_height() + 2
            menu.tk_popup(x, y)
        finally:
            try:
                menu.grab_release()
            except Exception:
                pass

    def _choose(self, val: str) -> None:
        self.var.set(val)
        if self.on_select:
            self.on_select()


class DesktopApp:
    """Modern sidebar-driven Tkinter desktop app backed by UiController."""

    def __init__(self, root: Any, *, data_dir: str | Path = UI_DATA_DIR) -> None:
        import tkinter as tk

        self.tk = tk
        self.root = root
        self.ctrl = UiController(data_dir=data_dir)

        self.ui_font = _ui_font()
        self.mono_font = _mono_font()
        self.current_step = 1
        self._step3_tab = "log"
        self.theme_name = "dark"
        self.preflight_data: dict[str, Any] = {}
        self.discovery_data: dict[str, Any] = {}
        self.cwmp_full_data: dict[str, Any] = {}
        self.phase_states: dict[str, str] = {
            "login": "pending",
            "acs": "pending",
            "verify": "pending",
            "restore": "pending",
        }
        self._closing = False
        self._active_job_id: str | None = None
        self._is_logged_in: bool = False
        self._is_superadmin: bool = False
        self._suser_allowed: bool = False
        self._ssh_allowed: bool = False
        self._telnet_allowed: bool = False
        self._nav_meta: dict[int, tuple[str, str]] = {}
        self._result_state: str = "neutral"
        self._pass_shown: dict[str, bool] = {"admin": False, "new": False}
        self._cwmp_fields: dict[str, tuple[Any, Any]] = {}
        self._cwmp_revealed: dict[str, bool] = {}
        self._cwmp_all_revealed: bool = False
        self._switches: list[tuple[_ToggleSwitch, str]] = []
        self._scrollbars: list[tuple[_SlimScrollbar, str]] = []
        self._selects: list[_FlatSelect] = []
        self._themed_items: list[tuple[Any, str]] = []
        self._flat_buttons: list[tuple[Any, str]] = []
        self._entry_boxes: list[tuple[Any, Any]] = []
        self._nav_items: dict[int, tuple[Any, Any, Any, Any]] = {}
        self._icon_photo: Any = None
        self._brand_photo_dark: Any = None
        self._brand_photo_light: Any = None
        self.lbl_brand_badge: Any = None
        self._preflight_queue: queue.Queue[dict[str, Any]] = queue.Queue()

        _, self.event_queue = self.ctrl.subscribe(0)

        self._init_vars()
        self._apply_app_icon()
        self._build_layout()
        self._load_initial_state()
        self.apply_theme(self.theme_name)
        self._bind_events()
        self.refresh_preflight()
        self.root.after(80, self._poll_events)

    # ------------------------------------------------------------------ vars & icons
    def _init_vars(self) -> None:
        tk = self.tk
        self.var_router = tk.StringVar(value="192.168.0.1")
        self.var_admin_user = tk.StringVar(value="admin")
        self.var_admin_pwd = tk.StringVar(value="")
        self.var_target_user = tk.StringVar(value="sUser")
        self.var_instance = tk.StringVar(value="2")
        self.var_new_pwd = tk.StringVar(value="")
        self.var_patch_suser = tk.BooleanVar(value=True)
        self.var_ssh_enable = tk.BooleanVar(value=False)
        self.var_ssh_port = tk.StringVar(value="22")
        self.var_telnet_enable = tk.BooleanVar(value=False)
        self.var_telnet_port = tk.StringVar(value="2323")
        self.var_bind_ip = tk.StringVar(value="Otomatik")
        self.var_acs_port = tk.StringVar(value="7547")
        self.var_inform_interval = tk.StringVar(value="30")
        self.var_timeout = tk.StringVar(value="180")
        self.var_verify = tk.BooleanVar(value=True)
        self.var_dry_run = tk.BooleanVar(value=False)
        self.var_fw_cmd = tk.StringVar(value="")
        self.var_status = tk.StringVar(value="●  Modem kontrol ediliyor...")
        self.var_role_top = tk.StringVar(value="👤  Standart Oturum")
        self.var_page_title = tk.StringVar(value="🏠  Modem Girişi")
        self.var_toast = tk.StringVar(value="Hazır.")
        self.var_lockout = tk.StringVar(
            value="Güvenlik: 5 hatalı denemede modem girişi 10 dk kilitlenir (Hatalı: 0 / 5)"
        )
        # CWMP fields
        self.var_cwmp_enable = tk.BooleanVar(value=True)
        self.var_cwmp_inform = tk.BooleanVar(value=True)
        self.var_cwmp_interval = tk.StringVar(value="3600")
        self.var_cwmp_url = tk.StringVar(value="")
        self.var_cwmp_user = tk.StringVar(value="")
        self.var_cwmp_pwd = tk.StringVar(value="")
        self.var_cwmp_cr_url = tk.StringVar(value="")
        self.var_cwmp_cr_user = tk.StringVar(value="")
        self.var_cwmp_cr_pwd = tk.StringVar(value="")
        self.var_capture_name = tk.StringVar(value="")

    def _apply_app_icon(self) -> None:
        try:
            png_bytes = _read_ui_asset("sansur_net.png")
            if png_bytes:
                photo = self.tk.PhotoImage(data=base64.b64encode(png_bytes).decode("ascii"))
                self._icon_photo = photo
                self.root.iconphoto(True, photo)
        except Exception:
            pass
        try:
            dark_b = _read_ui_asset("logo_dark.png")
            if dark_b:
                self._brand_photo_dark = self.tk.PhotoImage(data=base64.b64encode(dark_b).decode("ascii"))
            light_b = _read_ui_asset("logo_light.png")
            if light_b:
                self._brand_photo_light = self.tk.PhotoImage(data=base64.b64encode(light_b).decode("ascii"))
        except Exception:
            pass
        if sys.platform == "win32":
            try:
                disk_ico = Path(__file__).parent / "ui" / "sansur_net.ico"
                if disk_ico.is_file():
                    self.root.iconbitmap(str(disk_ico))
                else:
                    ico_bytes = _read_ui_asset("sansur_net.ico")
                    if ico_bytes:
                        cached_ico = self.ctrl.data_dir / "sansur_net.ico"
                        cached_ico.write_bytes(ico_bytes)
                        self.root.iconbitmap(str(cached_ico))
            except Exception:
                pass

    # ------------------------------------------------------------------ widget helpers
    def _reg(self, widget: Any, role: str) -> Any:
        self._themed_items.append((widget, role))
        return widget

    def _flat_btn(
        self,
        parent: Any,
        text: str,
        command: Callable[[], None],
        *,
        kind: str = "sec",
        padx: int = 14,
        pady: int = 8,
        font_size: int = 9,
        bold: bool = True,
        width: int | None = None,
    ) -> Any:
        weight = "bold" if bold else "normal"
        kwargs: dict[str, Any] = {
            "text": text,
            "command": command,
            "bd": 0,
            "relief": "flat",
            "highlightthickness": 0,
            "takefocus": 0,
            "cursor": "hand2",
            "padx": padx,
            "pady": pady,
            "font": (self.ui_font, font_size, weight),
        }
        if width is not None:
            kwargs["width"] = width
        btn = self.tk.Button(parent, **kwargs)
        self._flat_buttons.append((btn, kind))

        def _hover_in(_e: Any) -> None:
            p = _PALETTES[self.theme_name]
            if kind == "accent":
                btn.configure(bg=p["accent_hover"])
            elif kind == "chip":
                btn.configure(bg=p["sidebar_active"])
            else:
                btn.configure(bg=p["sec_hover"])

        def _hover_out(_e: Any) -> None:
            p = _PALETTES[self.theme_name]
            if kind == "accent":
                btn.configure(bg=p["accent"])
            elif kind == "chip":
                btn.configure(bg=p["card_alt"])
            else:
                btn.configure(bg=p["sec_bg"])

        btn.bind("<Enter>", _hover_in)
        btn.bind("<Leave>", _hover_out)
        return btn

    def _make_entry(
        self,
        parent: Any,
        var: Any,
        *,
        show: str = "",
        readonly: bool = False,
        width: int | None = None,
    ) -> tuple[Any, Any]:
        tk = self.tk
        wrap = tk.Frame(parent, bd=0, padx=10, pady=7)
        ent_kwargs: dict[str, Any] = {
            "textvariable": var,
            "bd": 0,
            "relief": "flat",
            "highlightthickness": 0,
            "font": (self.ui_font, 10),
        }
        if show:
            ent_kwargs["show"] = show
        if width is not None:
            ent_kwargs["width"] = width
        ent = tk.Entry(wrap, **ent_kwargs)
        if readonly:
            ent.configure(state="readonly")
        ent.pack(side="left", fill="x", expand=True)

        def _focus_in(_e: Any) -> None:
            wrap.configure(highlightbackground=_PALETTES[self.theme_name]["border_focus"])

        def _focus_out(_e: Any) -> None:
            wrap.configure(highlightbackground=_PALETTES[self.theme_name]["input_bg"])

        ent.bind("<FocusIn>", _focus_in)
        ent.bind("<FocusOut>", _focus_out)
        self._entry_boxes.append((wrap, ent))
        return wrap, ent

    def _make_switch(self, parent: Any, var: Any, host_role: str = "card", on_change: Callable[[], None] | None = None) -> _ToggleSwitch:
        sw = _ToggleSwitch(parent, self.tk, var, on_change=on_change)
        self._switches.append((sw, host_role))
        return sw

    def _make_inline_eye(self, wrap: Any, text: str, command: Callable[[], None]) -> Any:
        btn = self.tk.Button(
            wrap,
            text=text,
            command=command,
            bd=0,
            relief="flat",
            highlightthickness=0,
            takefocus=0,
            cursor="hand2",
            padx=10,
            pady=1,
            width=6,
            font=(self.ui_font, 8, "bold"),
        )
        btn.pack(side="right", padx=(6, 0))
        return btn

    # ------------------------------------------------------------------ theme
    def apply_theme(self, theme: str) -> None:
        self.theme_name = "light" if theme == "light" else "dark"
        p = _PALETTES[self.theme_name]
        self.root.configure(bg=p["bg"])

        role_bg_fg = {
            "sidebar": (p["sidebar"], p["fg"]),
            "sidebar_muted": (p["sidebar"], p["muted"]),
            "sidebar_divider": (p["border"], p["border"]),
            "topbar": (p["topbar"], p["fg"]),
            "topbar_border": (p["border"], p["border"]),
            "bg": (p["bg"], p["fg"]),
            "bg_muted": (p["bg"], p["muted"]),
            "card": (p["card"], p["fg"]),
            "card_muted": (p["card"], p["muted"]),
            "card_alt": (p["card_alt"], p["fg"]),
            "card_alt_muted": (p["card_alt"], p["muted"]),
            "sidebar_link": (p["sidebar"], p["link"]),
            "star_pill": (p["star_bg"], p["star_fg"]),
            "warn_box": (p["warn_bg"], p["warn_fg"]),
            "text_log": (p["input_bg"], p["fg"]),
        }

        for widget, role in self._themed_items:
            if not widget.winfo_exists():
                continue
            bg, fg = role_bg_fg.get(role, (p["bg"], p["fg"]))
            if role == "text_log" and isinstance(widget, self.tk.Text):
                widget.configure(
                    bg=bg,
                    fg=fg,
                    insertbackground=fg,
                    selectbackground=p["accent"],
                    selectforeground=p["accent_fg"],
                    highlightthickness=0,
                )
            elif isinstance(widget, self.tk.Frame):
                widget.configure(bg=bg, highlightthickness=0)
            else:
                widget.configure(bg=bg, fg=fg)

        for btn, kind in self._flat_buttons:
            if not btn.winfo_exists():
                continue
            if kind == "accent":
                btn.configure(bg=p["accent"], fg=p["accent_fg"], activebackground=p["accent_hover"], activeforeground=p["accent_fg"])
            elif kind == "chip":
                btn.configure(bg=p["card_alt"], fg=p["fg"], activebackground=p["sidebar_active"], activeforeground=p["fg"])
            else:
                btn.configure(bg=p["sec_bg"], fg=p["sec_fg"], activebackground=p["sec_hover"], activeforeground=p["sec_fg"])

        for wrap, ent in self._entry_boxes:
            if not wrap.winfo_exists():
                continue
            wrap.configure(bg=p["input_bg"], highlightbackground=p["input_bg"], highlightthickness=1)
            ent.configure(
                bg=p["input_bg"],
                fg=p["fg"],
                insertbackground=p["fg"],
                readonlybackground=p["input_bg"],
                disabledbackground=p["input_bg"],
                disabledforeground=p["muted"],
                selectbackground=p["accent"],
                selectforeground=p["accent_fg"],
            )

        for key, (ent, eye_btn) in self._cwmp_fields.items():
            if not eye_btn.winfo_exists():
                continue
            revealed = bool(self._cwmp_revealed.get(key))
            eye_btn.configure(
                bg=p["accent"] if revealed else p["sec_bg"],
                fg=p["accent_fg"] if revealed else p["muted"],
                activebackground=p["accent_hover"] if revealed else p["sec_hover"],
                activeforeground=p["accent_fg"] if revealed else p["fg"],
            )

        for sw, host_role in self._switches:
            sw.set_palette(p, p["card"] if host_role == "card" else p["card_alt"])

        for sb, host_role in self._scrollbars:
            sb.set_palette(p, p["input_bg"] if host_role == "input_bg" else p["card"])

        for sel in self._selects:
            sel.set_palette(p)

        for which, attr in (("admin", "btn_vis_admin"), ("new", "btn_vis_new")):
            btn = getattr(self, attr, None)
            if btn is not None and btn.winfo_exists():
                shown = bool(self._pass_shown.get(which))
                btn.configure(
                    bg=p["accent"] if shown else p["sec_bg"],
                    fg=p["accent_fg"] if shown else p["muted"],
                    activebackground=p["accent_hover"] if shown else p["sec_hover"],
                    activeforeground=p["accent_fg"] if shown else p["fg"],
                )

        if self.lbl_brand_badge is not None:
            logo_img = self._brand_photo_dark if self.theme_name == "dark" else self._brand_photo_light
            if logo_img is not None:
                self.lbl_brand_badge.configure(image=logo_img, bg=p["sidebar"])

        self.btn_theme.configure(text="☀  Açık Mod" if self.theme_name == "dark" else "🌙  Koyu Mod")
        self._refresh_nav_styles()
        self._refresh_status_colors()
        self._refresh_phase_pills()
        self._refresh_result_colors()
        self._refresh_step3_tabs()

    def _toggle_theme(self) -> None:
        nxt = "light" if self.theme_name == "dark" else "dark"
        self.apply_theme(nxt)
        self.ctrl.save_prefs({"theme": nxt})

    # ------------------------------------------------------------------ layout
    def _build_layout(self) -> None:
        tk = self.tk
        self.root.title(f"SansurNet sUser Unlock {__version_display__} — TP-Link EB810v")
        self.root.geometry("1040x700")
        self.root.minsize(900, 630)

        shell = tk.Frame(self.root, bd=0)
        shell.pack(fill="both", expand=True)
        self._reg(shell, "bg")

        # 1. Fixed Left Sidebar
        self.sidebar = self._reg(tk.Frame(shell, width=262, bd=0), "sidebar")
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)
        self._reg(tk.Frame(shell, width=1, bd=0), "sidebar_divider").pack(side="left", fill="y")

        # 2. Right Workspace Column
        right_col = self._reg(tk.Frame(shell, bd=0), "bg")
        right_col.pack(side="left", fill="both", expand=True)

        self._build_sidebar()
        self._build_topbar(right_col)

        # Recovery banner (sits cleanly between topbar & main workspace when needed)
        self._build_recovery_banner(right_col)

        # Main workspace container (keep `self.main_card` attribute for stability tests)
        self.main_card = self._reg(tk.Frame(right_col, bd=0, padx=24, pady=18), "bg")
        self.main_card.pack(fill="both", expand=True)

        # Pinned single-line footer toast bar
        foot_bar = self._reg(tk.Frame(right_col, height=28, padx=24), "bg")
        foot_bar.pack(side="bottom", fill="x")
        foot_bar.pack_propagate(False)
        self.lbl_toast = self._reg(
            tk.Label(foot_bar, textvariable=self.var_toast, anchor="w", font=(self.ui_font, 9)),
            "bg_muted",
        )
        self.lbl_toast.pack(side="left", fill="x")

        # 5 Clean Views mapped to Sidebar (steps 1..3 keep classic numbering + 4=CWMP + 5=Settings)
        self.pane_step1 = self._reg(tk.Frame(self.main_card, bd=0), "bg")
        self.pane_step2 = self._reg(tk.Frame(self.main_card, bd=0), "bg")
        self.pane_step3 = self._reg(tk.Frame(self.main_card, bd=0), "bg")
        self.pane_step4 = self._reg(tk.Frame(self.main_card, bd=0), "bg")
        self.pane_step5 = self._reg(tk.Frame(self.main_card, bd=0), "bg")

        self._build_step1()
        self._build_step2()
        self._build_step3()
        self._build_step4_cwmp()
        self._build_step5_settings()
        self._show_step(1)

    def _build_sidebar(self) -> None:
        tk = self.tk
        # Brand Block
        brand_box = self._reg(tk.Frame(self.sidebar, padx=14, pady=20), "sidebar")
        brand_box.pack(fill="x")

        init_logo = self._brand_photo_dark or self._brand_photo_light
        if init_logo is not None:
            self.lbl_brand_badge = tk.Label(brand_box, image=init_logo, bd=0, highlightthickness=0)
            self.lbl_brand_badge.pack(side="left", padx=(0, 10))

        title_col = self._reg(tk.Frame(brand_box), "sidebar")
        title_col.pack(side="left")
        self._reg(
            tk.Label(title_col, text="SansurNet sUser Unlock", font=(self.ui_font, 10, "bold"), anchor="w"),
            "sidebar",
        ).pack(anchor="w")
        self._reg(
            tk.Label(title_col, text=f"TP-Link EB810v · {__version_display__}", font=(self.ui_font, 8), anchor="w"),
            "sidebar_muted",
        ).pack(anchor="w")

        self._reg(tk.Frame(self.sidebar, height=1), "sidebar_divider").pack(fill="x", padx=16, pady=(0, 14))

        nav_defs = [
            (1, "🏠", "Modem Girişi"),
            (2, "🛡", "Özellikler & Yama"),
            (4, "📡", "CWMP & Sistem"),
            (3, "📜", "İşlem & Günlük"),
            (5, "⚙", "Ağ & Ayarlar"),
        ]
        for step_id, icon, label in nav_defs:
            row = tk.Frame(self.sidebar, height=46, bd=0, cursor="hand2")
            row.pack(fill="x", pady=2)
            row.pack_propagate(False)

            stripe = tk.Frame(row, width=4, bd=0)
            stripe.pack(side="left", fill="y")

            ic_lbl = tk.Label(row, text=icon, width=3, font=(self.ui_font, 11), cursor="hand2")
            ic_lbl.pack(side="left", padx=(12, 4))

            txt_lbl = tk.Label(row, text=label, anchor="w", font=(self.ui_font, 10, "bold"), cursor="hand2")
            txt_lbl.pack(side="left", fill="x", expand=True)

            self._nav_items[step_id] = (row, stripe, ic_lbl, txt_lbl)
            self._nav_meta[step_id] = (icon, label)

            for w in (row, stripe, ic_lbl, txt_lbl):
                w.bind("<Button-1>", lambda _e, s=step_id: self._on_nav_click(s))
                w.bind("<Enter>", lambda _e, s=step_id: self._on_nav_hover(s, True))
                w.bind("<Leave>", lambda _e, s=step_id: self._on_nav_hover(s, False))

        # Bottom developer links & GitHub star CTA in sidebar
        bottom = self._reg(tk.Frame(self.sidebar, padx=18, pady=14), "sidebar")
        bottom.pack(side="bottom", fill="x")
        self._reg(tk.Frame(bottom, height=1), "sidebar_divider").pack(fill="x", pady=(0, 12))

        for txt, url in (
            ("alperenakkaya.dev", "https://alperenakkaya.dev"),
            ("GitHub Proje Kaynağı", _REPO_URL),
        ):
            lnk = self._reg(
                tk.Label(
                    bottom,
                    text=txt,
                    font=(self.ui_font, 9, "bold"),
                    anchor="w",
                    cursor="hand2",
                ),
                "sidebar_link",
            )
            lnk.pack(anchor="w", pady=(0, 3))
            lnk.bind("<Button-1>", lambda _e, u=url: self._open_url(u))
            lnk.bind("<Enter>", lambda _e, w=lnk, t=txt: w.configure(font=(self.ui_font, 9, "bold", "underline")))
            lnk.bind("<Leave>", lambda _e, w=lnk, t=txt: w.configure(font=(self.ui_font, 9, "bold")))

        star_lbl = self._reg(
            tk.Label(
                bottom,
                text="★  GitHub'da Star bırak!",
                font=(self.ui_font, 8, "bold"),
                padx=10,
                pady=6,
                anchor="center",
                cursor="hand2",
            ),
            "star_pill",
        )
        star_lbl.pack(fill="x", pady=(8, 0))
        star_lbl.bind("<Button-1>", lambda _e: self._open_url(_REPO_URL))

    def _build_topbar(self, parent: Any) -> None:
        tk = self.tk
        bar = self._reg(tk.Frame(parent, height=58, padx=24), "topbar")
        bar.pack(fill="x")
        bar.pack_propagate(False)
        self._reg(tk.Frame(parent, height=1), "topbar_border").pack(fill="x")

        self._reg(
            tk.Label(bar, textvariable=self.var_page_title, font=(self.ui_font, 12, "bold"), anchor="w"),
            "topbar",
        ).pack(side="left", pady=14)

        right = self._reg(tk.Frame(bar), "topbar")
        right.pack(side="right", pady=10)

        # Topbar pills: compact, padded, zero oversized fixed gaps
        self.lbl_status_pill = tk.Label(
            right,
            textvariable=self.var_status,
            anchor="center",
            padx=12,
            pady=5,
            cursor="hand2",
            font=(self.ui_font, 9, "bold"),
        )
        self.lbl_status_pill.pack(side="left", padx=(0, 8))
        self.lbl_status_pill.bind("<Button-1>", lambda _e: self.refresh_preflight())

        self.lbl_role_pill = tk.Label(
            right,
            textvariable=self.var_role_top,
            anchor="center",
            padx=12,
            pady=5,
            font=(self.ui_font, 9, "bold"),
        )
        self.lbl_role_pill.pack(side="left", padx=(0, 8))

        self.btn_theme = self._flat_btn(
            right, "☀  Açık Mod", self._toggle_theme, kind="sec", padx=12, pady=5, font_size=9
        )
        self.btn_theme.pack(side="left")

    def _build_recovery_banner(self, parent: Any) -> None:
        tk = self.tk
        self.recovery_box = self._reg(tk.Frame(parent, padx=16, pady=9), "warn_box")
        self.lbl_recovery = self._reg(
            tk.Label(
                self.recovery_box,
                text="",
                font=(self.ui_font, 9, "bold"),
                justify="left",
                anchor="w",
            ),
            "warn_box",
        )
        self.lbl_recovery.pack(side="left", fill="x", expand=True)

        btns = tk.Frame(self.recovery_box, bd=0)
        btns.pack(side="right")
        self._reg(btns, "warn_box")
        self._flat_btn(btns, "ACS Geri Yükle", self._start_restore, kind="sec", padx=10, pady=4).pack(
            side="left", padx=(0, 6)
        )
        self._flat_btn(btns, "Varsayılana Dön", self._start_revert, kind="sec", padx=10, pady=4).pack(
            side="left"
        )

    # ------------------------------------------------------------------ Page 1: Login & Detect
    def _build_step1(self) -> None:
        tk = self.tk
        p = self.pane_step1

        card = self._reg(tk.Frame(p, padx=26, pady=24), "card")
        card.pack(fill="both", expand=True)

        self._reg(
            tk.Label(card, text="Modeminize Bağlanın", font=(self.ui_font, 15, "bold"), anchor="w"),
            "card",
        ).pack(anchor="w")
        self._reg(
            tk.Label(
                card,
                text="Modeminizin web giriş bilgilerini yazın. Bağlanıldığında sUser hesabı, SSH/Telnet ve CWMP durumu otomatik okunur.",
                font=(self.ui_font, 10),
                anchor="w",
                wraplength=700,
                justify="left",
            ),
            "card_muted",
        ).pack(anchor="w", pady=(4, 20))

        # Router IP row
        r_head = self._reg(tk.Frame(card), "card")
        r_head.pack(fill="x", pady=(0, 6))
        self._reg(tk.Label(r_head, text="Router IP Adresi", font=(self.ui_font, 9, "bold")), "card").pack(side="left")
        chips = self._reg(tk.Frame(r_head), "card")
        chips.pack(side="right")
        self.btn_gw_chip = self._flat_btn(chips, "", self._use_detected_gw, kind="chip", padx=10, pady=3, font_size=8)
        for ip in ("192.168.0.1", "192.168.1.1"):
            self._flat_btn(
                chips, ip, lambda v=ip: self._set_router(v), kind="chip", padx=10, pady=3, font_size=8
            ).pack(side="left", padx=(6, 0))
        r_wrap, _ = self._make_entry(card, self.var_router)
        r_wrap.pack(fill="x", pady=(0, 16))

        # Username row
        u_head = self._reg(tk.Frame(card), "card")
        u_head.pack(fill="x", pady=(0, 6))
        self._reg(tk.Label(u_head, text="Kullanıcı Adı", font=(self.ui_font, 9, "bold")), "card").pack(side="left")
        uchips = self._reg(tk.Frame(u_head), "card")
        uchips.pack(side="right")
        for uname in ("admin", "sUser"):
            self._flat_btn(
                uchips, uname, lambda u=uname: self.var_admin_user.set(u), kind="chip", padx=10, pady=3, font_size=8
            ).pack(side="left", padx=(6, 0))
        u_wrap, _ = self._make_entry(card, self.var_admin_user)
        u_wrap.pack(fill="x", pady=(0, 16))

        # Password row (integrated inline Göster/Gizle matching Step 2 & Step 4)
        self._reg(tk.Label(card, text="Modem Şifresi", font=(self.ui_font, 9, "bold")), "card").pack(anchor="w", pady=(0, 6))
        pw_wrap, self.ent_admin_pwd = self._make_entry(card, self.var_admin_pwd, show="*")
        pw_wrap.pack(fill="x", pady=(0, 14))
        self.btn_vis_admin = self._make_inline_eye(pw_wrap, "Göster", lambda: self._toggle_pw_vis("admin"))

        lock_box = self._reg(tk.Frame(card, padx=12, pady=9), "card_alt")
        lock_box.pack(fill="x", pady=(4, 0))
        self._reg(
            tk.Label(lock_box, textvariable=self.var_lockout, font=(self.ui_font, 9), anchor="w"),
            "card_alt_muted",
        ).pack(anchor="w")
        self._reg(
            tk.Label(
                lock_box,
                text=_LEGAL_SUMMARY,
                font=(self.ui_font, 8),
                anchor="w",
                justify="left",
            ),
            "card_alt_muted",
        ).pack(anchor="w", pady=(6, 0))

        foot = self._reg(tk.Frame(card), "card")
        foot.pack(side="bottom", fill="x", pady=(18, 0))
        self.btn_connect = self._flat_btn(
            foot, "Bağlan ve Yetkiyi Doğrula  →", self._start_probe, kind="accent", padx=20, pady=10, font_size=10
        )
        self.btn_connect.pack(side="left", padx=(0, 12))
        self._reg(
            tk.Label(
                foot,
                text="Giriş yapıldıktan sonra rolünüze (User / Admin) uygun menüler açılır.",
                font=(self.ui_font, 9),
            ),
            "card_muted",
        ).pack(side="left")

    # ------------------------------------------------------------------ Page 2: sUser + SSH/Telnet
    def _build_step2(self) -> None:
        tk = self.tk
        p = self.pane_step2

        # Top Discovery Summary Card
        summary_card = self._reg(tk.Frame(p, padx=20, pady=14), "card")
        summary_card.pack(fill="x", pady=(0, 12))
        s_top = self._reg(tk.Frame(summary_card), "card")
        s_top.pack(fill="x")
        self.lbl_role_badge = tk.Label(s_top, text="Kontrol Bekleniyor", padx=10, pady=4, font=(self.ui_font, 9, "bold"))
        self.lbl_role_badge.pack(side="left")
        self.btn_preset_all = self._flat_btn(
            s_top,
            "⚡  Yetkili Özellikleri Seç",
            self._preset_all,
            kind="chip",
            padx=12,
            pady=5,
            font_size=9,
        )
        self.btn_preset_all.pack(side="right")

        self.lbl_discovery_summary = self._reg(
            tk.Label(
                summary_card,
                text="Açmak istediğiniz özellikleri aşağıdaki anahtarlardan seçin ve Modeme Uygula'ya basın.",
                font=(self.ui_font, 9),
                anchor="w",
                wraplength=710,
                justify="left",
            ),
            "card_muted",
        )
        self.lbl_discovery_summary.pack(anchor="w", pady=(8, 0))

        # Feature 1: sUser Card
        suser_card = self._reg(tk.Frame(p, padx=20, pady=16), "card")
        suser_card.pack(fill="x", pady=(0, 12))
        top1 = self._reg(tk.Frame(suser_card), "card")
        top1.pack(fill="x", pady=(0, 10))
        self._reg(
            tk.Label(top1, text="Süper Yönetici (sUser) Şifresi", font=(self.ui_font, 11, "bold")),
            "card",
        ).pack(side="left")
        self.sw_suser = self._make_switch(top1, self.var_patch_suser, host_role="card")
        self.sw_suser.pack(side="right")

        pw_row = self._reg(tk.Frame(suser_card), "card")
        pw_row.pack(fill="x")
        pw_wrap, self.ent_new_pwd = self._make_entry(pw_row, self.var_new_pwd, show="*")
        pw_wrap.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.btn_vis_new = self._make_inline_eye(pw_wrap, "Göster", lambda: self._toggle_pw_vis("new"))
        self.btn_rand_pwd = self._flat_btn(
            pw_row, "Rastgele", lambda: self.var_new_pwd.set(_random_password()), kind="sec", padx=12, pady=8
        )
        self.btn_rand_pwd.pack(side="left", padx=(0, 6))
        self._flat_btn(
            pw_row, "Kopyala", lambda: self._copy_text(self.var_new_pwd.get(), "Yeni sUser şifresi"), kind="sec", padx=12, pady=8
        ).pack(side="left")

        meta = self._reg(tk.Frame(suser_card), "card")
        meta.pack(fill="x", pady=(8, 0))
        self.lbl_pwd_rule = self._reg(
            tk.Label(meta, text="• 8–32 karakter · Boşluk yok", font=(self.ui_font, 9)),
            "card_muted",
        )
        self.lbl_pwd_rule.pack(side="left")
        inst_wrap, self.ent_instance = self._make_entry(meta, self.var_instance, width=4)
        inst_wrap.pack(side="right")
        self._reg(tk.Label(meta, text="TR-069 Instance:", font=(self.ui_font, 9)), "card_muted").pack(
            side="right", padx=(0, 8)
        )

        # Feature 2 & 3: SSH + Telnet Grid
        svc_row = self._reg(tk.Frame(p), "bg")
        svc_row.pack(fill="x", pady=(0, 12))
        svc_row.columnconfigure(0, weight=1, uniform="svc")
        svc_row.columnconfigure(1, weight=1, uniform="svc")

        ssh_card = self._reg(tk.Frame(svc_row, padx=18, pady=14), "card")
        ssh_card.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        sh = self._reg(tk.Frame(ssh_card), "card")
        sh.pack(fill="x", pady=(0, 8))
        self._reg(tk.Label(sh, text="SSH Erişimi", font=(self.ui_font, 11, "bold")), "card").pack(side="left")
        self.sw_ssh = self._make_switch(sh, self.var_ssh_enable, host_role="card")
        self.sw_ssh.pack(side="right")
        self.lbl_ssh_state = self._reg(tk.Label(ssh_card, text="Durum: Süper Yönetici gerekir", font=(self.ui_font, 9)), "card_muted")
        self.lbl_ssh_state.pack(anchor="w", pady=(0, 8))
        sp_row = self._reg(tk.Frame(ssh_card), "card")
        sp_row.pack(fill="x")
        self._reg(tk.Label(sp_row, text="Port:", font=(self.ui_font, 9)), "card_muted").pack(side="left", padx=(0, 8))
        sp_wrap, self.ent_ssh_port = self._make_entry(sp_row, self.var_ssh_port, width=8)
        sp_wrap.pack(side="left")

        tel_card = self._reg(tk.Frame(svc_row, padx=18, pady=14), "card")
        tel_card.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        th = self._reg(tk.Frame(tel_card), "card")
        th.pack(fill="x", pady=(0, 8))
        self._reg(tk.Label(th, text="Telnet Erişimi", font=(self.ui_font, 11, "bold")), "card").pack(side="left")
        self.sw_telnet = self._make_switch(th, self.var_telnet_enable, host_role="card")
        self.sw_telnet.pack(side="right")
        self.lbl_telnet_state = self._reg(tk.Label(tel_card, text="Durum: Süper Yönetici gerekir", font=(self.ui_font, 9)), "card_muted")
        self.lbl_telnet_state.pack(anchor="w", pady=(0, 8))
        tp_row = self._reg(tk.Frame(tel_card), "card")
        tp_row.pack(fill="x")
        self._reg(tk.Label(tp_row, text="Port:", font=(self.ui_font, 9)), "card_muted").pack(side="left", padx=(0, 8))
        tp_wrap, self.ent_telnet_port = self._make_entry(tp_row, self.var_telnet_port, width=8)
        tp_wrap.pack(side="left")

        # Bottom Action Footer (always pinned & uncluttered)
        self.step2_foot = self._reg(tk.Frame(p), "bg")
        self.step2_foot.pack(side="bottom", fill="x", pady=(6, 0))
        self.btn_apply = self._flat_btn(
            self.step2_foot, "Değişiklikleri Modeme Uygula  →", self._start_apply, kind="accent", padx=22, pady=11, font_size=10
        )
        self.btn_apply.pack(side="left", padx=(0, 10))
        self.btn_cwmp_jump = self._flat_btn(
            self.step2_foot, "CWMP & Sistem Ayarları →", lambda: self._show_step(4), kind="sec", padx=16, pady=11
        )
        self.btn_cwmp_jump.pack(side="left", padx=(0, 10))
        self.btn_revert = self._flat_btn(
            self.step2_foot, "Varsayılana Dön", self._start_revert, kind="sec", padx=16, pady=11
        )
        self.btn_revert.pack(side="right")

    # ------------------------------------------------------------------ Page 3: Live Progress & Logs
    def _build_step3(self) -> None:
        tk = self.tk
        p = self.pane_step3

        card = self._reg(tk.Frame(p, padx=24, pady=20), "card")
        card.pack(fill="both", expand=True)

        head = self._reg(tk.Frame(card), "card")
        head.pack(fill="x", pady=(0, 14))
        self._reg(tk.Label(head, text="Canlı İşlem Durumu", font=(self.ui_font, 14, "bold")), "card").pack(side="left")
        self._flat_btn(head, "← Özelliklere Dön", lambda: self._on_nav_click(2), kind="sec", padx=12, pady=6).pack(
            side="right"
        )

        phase_row = self._reg(tk.Frame(card), "card")
        phase_row.pack(fill="x", pady=(0, 12))
        self.phase_labels: dict[str, Any] = {}
        for key, title in (
            ("login", "1. Giriş"),
            ("acs", "2. ACS / Yama"),
            ("verify", "3. Doğrulama"),
            ("restore", "4. Geri Yükleme"),
        ):
            lbl = tk.Label(phase_row, text=title, padx=14, pady=6, font=(self.ui_font, 9, "bold"))
            lbl.pack(side="left", padx=(0, 8))
            self.phase_labels[key] = lbl

        self.result_box = self._reg(tk.Frame(card, padx=14, pady=11), "card_alt")
        self.result_box.pack(fill="x", pady=(0, 14))
        self.lbl_result = tk.Label(
            self.result_box,
            text="Henüz işlem başlatılmadı.",
            font=(self.ui_font, 10, "bold"),
            anchor="w",
            justify="left",
            wraplength=700,
        )
        self.lbl_result.pack(fill="x")

        # Clean custom segmented tab switcher (replaces boxy ttk.Notebook)
        tab_strip = self._reg(tk.Frame(card, padx=4, pady=4), "card_alt")
        tab_strip.pack(anchor="w", pady=(0, 10))
        self.btn_tab_log = tk.Button(
            tab_strip,
            text="Canlı Teknik Günlük",
            command=lambda: self._switch_step3_tab("log"),
            bd=0,
            relief="flat",
            highlightthickness=0,
            takefocus=0,
            cursor="hand2",
            padx=14,
            pady=6,
            font=(self.ui_font, 9, "bold"),
        )
        self.btn_tab_log.pack(side="left", padx=(0, 4))
        self.btn_tab_xml = tk.Button(
            tab_strip,
            text="Yakalanan CWMP XML",
            command=lambda: self._switch_step3_tab("xml"),
            bd=0,
            relief="flat",
            highlightthickness=0,
            takefocus=0,
            cursor="hand2",
            padx=14,
            pady=6,
            font=(self.ui_font, 9, "bold"),
        )
        self.btn_tab_xml.pack(side="left")

        tab_host = self._reg(tk.Frame(card), "card")
        tab_host.pack(fill="both", expand=True)
        self.tab_log_pane = self._reg(tk.Frame(tab_host, bd=0), "card")
        self.tab_xml_pane = self._reg(tk.Frame(tab_host, bd=0), "card")

        log_well = self._reg(tk.Frame(self.tab_log_pane, padx=4, pady=4), "text_log")
        log_well.pack(fill="both", expand=True)
        log_scroll = _SlimScrollbar(log_well, tk, lambda *a: self.txt_log.yview(*a))
        self._scrollbars.append((log_scroll, "input_bg"))
        self.txt_log = self._reg(
            tk.Text(
                log_well,
                height=12,
                wrap="word",
                font=(self.mono_font, 9),
                bd=0,
                padx=12,
                pady=10,
                exportselection=False,
                yscrollcommand=log_scroll.set,
                state="disabled",
            ),
            "text_log",
        )
        log_scroll.pack(side="right", fill="y", padx=(4, 2), pady=4)
        self.txt_log.pack(side="left", fill="both", expand=True)

        xml_bar = self._reg(tk.Frame(self.tab_xml_pane), "card")
        xml_bar.pack(fill="x", pady=(0, 10))
        self.cmb_captures = _FlatSelect(
            xml_bar,
            tk,
            self.var_capture_name,
            font_name=self.ui_font,
            on_select=self._load_selected_capture,
        )
        self._selects.append(self.cmb_captures)
        self.cmb_captures.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self._flat_btn(xml_bar, "Yenile", self._refresh_captures, kind="sec", padx=12, pady=7).pack(
            side="left", padx=(0, 6)
        )
        self._flat_btn(
            xml_bar,
            "XML Kopyala",
            lambda: self._copy_text(self.txt_xml.get("1.0", "end-1c"), "CWMP XML"),
            kind="sec",
            padx=12,
            pady=7,
        ).pack(side="left")

        xml_well = self._reg(tk.Frame(self.tab_xml_pane, padx=4, pady=4), "text_log")
        xml_well.pack(fill="both", expand=True)
        xml_scroll = _SlimScrollbar(xml_well, tk, lambda *a: self.txt_xml.yview(*a))
        self._scrollbars.append((xml_scroll, "input_bg"))
        self.txt_xml = self._reg(
            tk.Text(
                xml_well,
                height=12,
                wrap="none",
                font=(self.mono_font, 9),
                bd=0,
                padx=12,
                pady=10,
                exportselection=False,
                yscrollcommand=xml_scroll.set,
                state="disabled",
            ),
            "text_log",
        )
        xml_scroll.pack(side="right", fill="y", padx=(4, 2), pady=4)
        self.txt_xml.pack(side="left", fill="both", expand=True)
        self._switch_step3_tab("log")

    # ------------------------------------------------------------------ Page 4: CWMP & System Tools
    def _build_step4_cwmp(self) -> None:
        tk = self.tk
        p = self.pane_step4

        self.cwmp_box = self._reg(tk.Frame(p, padx=24, pady=22), "card")
        self.cwmp_box.pack(fill="both", expand=True)

        head = self._reg(tk.Frame(self.cwmp_box), "card")
        head.pack(fill="x", pady=(0, 16))
        title_area = self._reg(tk.Frame(head), "card")
        title_area.pack(side="left", fill="x", expand=True, padx=(0, 12))
        self._reg(
            tk.Label(title_area, text="CWMP Ayarları (Sistem Araçları)", font=(self.ui_font, 14, "bold"), anchor="w"),
            "card",
        ).pack(anchor="w")
        self._reg(
            tk.Label(
                title_area,
                text="Hassas alanlar güvenlik amacıyla gizlidir; tek satırı veya tümünü açabilirsiniz.",
                font=(self.ui_font, 9),
                anchor="w",
                wraplength=390,
                justify="left",
            ),
            "card_muted",
        ).pack(anchor="w", pady=(3, 0))

        btn_bar = self._reg(tk.Frame(head), "card")
        btn_bar.pack(side="right", anchor="n")
        self.btn_cwmp_eye_all = self._flat_btn(
            btn_bar, "Tümünü Göster", self._toggle_all_cwmp_vis, kind="sec", padx=11, pady=8
        )
        self.btn_cwmp_eye_all.pack(side="left", padx=(0, 6))
        self._flat_btn(
            btn_bar, "Tümünü Kopyala", self._copy_all_cwmp, kind="sec", padx=11, pady=8
        ).pack(side="left", padx=(0, 6))
        self.btn_cwmp_save = self._flat_btn(
            btn_bar, "CWMP Güncelle", self._start_cwmp_update, kind="accent", padx=14, pady=8
        )
        self.btn_cwmp_save.pack(side="left")

        # Switches + Interval Strip (flat borderless inset group)
        flags = self._reg(tk.Frame(self.cwmp_box, padx=16, pady=12), "card_alt")
        flags.pack(fill="x", pady=(0, 16))
        self._reg(tk.Label(flags, text="CWMP Etkin", font=(self.ui_font, 9, "bold")), "card_alt").pack(side="left", padx=(0, 8))
        self._make_switch(flags, self.var_cwmp_enable, host_role="card_alt").pack(side="left", padx=(0, 20))
        self._reg(tk.Label(flags, text="Periyodik Bilgilendirme", font=(self.ui_font, 9, "bold")), "card_alt").pack(side="left", padx=(0, 8))
        self._make_switch(flags, self.var_cwmp_inform, host_role="card_alt").pack(side="left")

        int_group = self._reg(tk.Frame(flags), "card_alt")
        int_group.pack(side="right")
        self._reg(tk.Label(int_group, text="Inform Süresi (sn)", font=(self.ui_font, 9)), "card_alt_muted").pack(side="left", padx=(0, 8))
        int_wrap, _ = self._make_entry(int_group, self.var_cwmp_interval, width=6)
        int_wrap.pack(side="left")

        # 6 Masked CWMP Fields with integrated Show/Hide inside input + aligned Copy button
        cwmp_fields = [
            ("url", "ACS Sunucu URL", self.var_cwmp_url, False),
            ("username", "ACS Kullanıcı Adı", self.var_cwmp_user, False),
            ("password", "ACS Şifresi", self.var_cwmp_pwd, False),
            ("cr_url", "Connection Request URL", self.var_cwmp_cr_url, True),
            ("cr_username", "Conn. Request Kullanıcı", self.var_cwmp_cr_user, False),
            ("cr_password", "Conn. Request Şifre", self.var_cwmp_cr_pwd, False),
        ]
        grid = self._reg(tk.Frame(self.cwmp_box), "card")
        grid.pack(fill="x")
        grid.columnconfigure(0, minsize=180)
        grid.columnconfigure(1, weight=1)
        grid.columnconfigure(2, minsize=88)

        for idx, (key, lbl, var, readonly) in enumerate(cwmp_fields):
            row_lbl = self._reg(tk.Label(grid, text=lbl, font=(self.ui_font, 9, "bold"), anchor="w"), "card_muted")
            row_lbl.grid(row=idx, column=0, sticky="w", padx=(0, 12), pady=6)

            ent_wrap, ent = self._make_entry(grid, var, show="•", readonly=readonly)
            ent_wrap.grid(row=idx, column=1, sticky="ew", padx=(0, 10), pady=6)

            eye_btn = self._make_inline_eye(ent_wrap, "Göster", lambda k=key: self._toggle_cwmp_field(k))

            copy_btn = self._flat_btn(
                grid,
                "Kopyala",
                lambda v=var, name=lbl: self._copy_text(v.get(), name),
                kind="sec",
                padx=12,
                pady=7,
                width=8,
            )
            copy_btn.grid(row=idx, column=2, sticky="e", pady=6)

            self._cwmp_fields[key] = (ent, eye_btn)
            self._cwmp_revealed[key] = False

    # ------------------------------------------------------------------ Page 5: Network & Settings
    def _build_step5_settings(self) -> None:
        tk = self.tk
        p = self.pane_step5

        card = self._reg(tk.Frame(p, padx=24, pady=22), "card")
        card.pack(fill="both", expand=True)

        head = self._reg(tk.Frame(card), "card")
        head.pack(fill="x", pady=(0, 14))
        self._reg(tk.Label(head, text="Ağ, Güvenlik Duvarı & Gelişmiş Ayarlar", font=(self.ui_font, 14, "bold")), "card").pack(side="left")
        self._flat_btn(head, "Ağı Yenile", self.refresh_preflight, kind="sec", padx=12, pady=6).pack(side="right")

        grid = self._reg(tk.Frame(card), "card")
        grid.pack(fill="x", pady=(0, 14))
        grid.columnconfigure(0, weight=2)
        grid.columnconfigure(1, weight=1)
        grid.columnconfigure(2, weight=1)
        grid.columnconfigure(3, weight=1)

        self._reg(tk.Label(grid, text="Yerel Ağ Adaptörü", font=(self.ui_font, 9, "bold")), "card_muted").grid(row=0, column=0, sticky="w", padx=(0, 10), pady=(0, 5))
        self._reg(tk.Label(grid, text="ACS Portu", font=(self.ui_font, 9, "bold")), "card_muted").grid(row=0, column=1, sticky="w", padx=(0, 10), pady=(0, 5))
        self._reg(tk.Label(grid, text="Inform Aralığı (sn)", font=(self.ui_font, 9, "bold")), "card_muted").grid(row=0, column=2, sticky="w", padx=(0, 10), pady=(0, 5))
        self._reg(tk.Label(grid, text="Zaman Aşımı (sn)", font=(self.ui_font, 9, "bold")), "card_muted").grid(row=0, column=3, sticky="w", pady=(0, 5))

        self.cmb_bind_ip = _FlatSelect(grid, tk, self.var_bind_ip, font_name=self.ui_font)
        self._selects.append(self.cmb_bind_ip)
        self.cmb_bind_ip.grid(row=1, column=0, sticky="ew", padx=(0, 10))
        self._make_entry(grid, self.var_acs_port, width=8)[0].grid(row=1, column=1, sticky="ew", padx=(0, 10))
        self._make_entry(grid, self.var_inform_interval, width=8)[0].grid(row=1, column=2, sticky="ew", padx=(0, 10))
        self._make_entry(grid, self.var_timeout, width=8)[0].grid(row=1, column=3, sticky="ew")

        self._reg(tk.Label(card, text="Güvenlik Duvarı İzni", font=(self.ui_font, 9, "bold")), "card_muted").pack(anchor="w", pady=(4, 5))
        fw_row = self._reg(tk.Frame(card), "card")
        fw_row.pack(fill="x", pady=(0, 16))
        fw_wrap, _ = self._make_entry(fw_row, self.var_fw_cmd, readonly=True)
        fw_wrap.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self._flat_btn(
            fw_row, "Kopyala", lambda: self._copy_text(self.var_fw_cmd.get(), "Güvenlik duvarı komutu"), kind="sec", padx=14, pady=8
        ).pack(side="right")

        opts = self._reg(tk.Frame(card, padx=16, pady=14), "card_alt")
        opts.pack(fill="x", pady=(0, 16))
        r1 = self._reg(tk.Frame(opts), "card_alt")
        r1.pack(fill="x", pady=(0, 8))
        self._reg(tk.Label(r1, text="İşlem sonunda yeni şifreyle 1 kez giriş testi yap", font=(self.ui_font, 10)), "card_alt").pack(side="left")
        self._make_switch(r1, self.var_verify, host_role="card_alt").pack(side="right")
        r2 = self._reg(tk.Frame(opts), "card_alt")
        r2.pack(fill="x")
        self._reg(tk.Label(r2, text="Simülasyon modu (Dry Run — modemde değişiklik yapma)", font=(self.ui_font, 10)), "card_alt").pack(side="left")
        self._make_switch(r2, self.var_dry_run, host_role="card_alt").pack(side="right")

        acts = self._reg(tk.Frame(card), "card")
        acts.pack(side="bottom", fill="x")
        self._flat_btn(
            acts, "Tek Giriş Testi (1 Deneme)", self._start_verify_only, kind="accent", padx=16, pady=9
        ).pack(side="left", padx=(0, 10))
        self._flat_btn(
            acts, "Tanılama JSON Kaydet", self._save_diagnostics, kind="sec", padx=16, pady=9
        ).pack(side="left", padx=(0, 10))
        self._flat_btn(
            acts, "Yasal Uyarı & Sorumluluk Reddi", self._show_legal_notice, kind="sec", padx=14, pady=9
        ).pack(side="right")

    # ------------------------------------------------------------------ navigation & state
    def _switch_step3_tab(self, tab: str) -> None:
        self._step3_tab = "xml" if tab == "xml" else "log"
        if self._step3_tab == "xml":
            self.tab_log_pane.pack_forget()
            self.tab_xml_pane.pack(fill="both", expand=True)
        else:
            self.tab_xml_pane.pack_forget()
            self.tab_log_pane.pack(fill="both", expand=True)
        self._refresh_step3_tabs()

    def _refresh_step3_tabs(self) -> None:
        p = _PALETTES[self.theme_name]
        for key, attr in (("log", "btn_tab_log"), ("xml", "btn_tab_xml")):
            btn = getattr(self, attr, None)
            if btn is None or not btn.winfo_exists():
                continue
            active = self._step3_tab == key
            btn.configure(
                bg=p["accent"] if active else p["card_alt"],
                fg=p["accent_fg"] if active else p["muted"],
                activebackground=p["accent_hover"] if active else p["sec_hover"],
                activeforeground=p["accent_fg"] if active else p["fg"],
            )

    def _open_url(self, url: str) -> None:
        try:
            webbrowser.open(url)
            self._show_toast(f"Tarayıcıda açılıyor: {url}")
        except Exception as exc:
            self._show_toast(f"Bağlantı açılamadı: {exc}")

    def _show_legal_notice(self) -> None:
        from tkinter import messagebox

        messagebox.showinfo(
            "Yasal Uyarı ve Sorumluluk Reddi",
            _LEGAL_FULL,
            parent=self.root,
        )

    def _step_unlocked(self, step_id: int) -> tuple[bool, str]:
        if step_id in (1, 3, 5):
            return True, ""
        if not self._is_logged_in:
            return False, "Bu menüye erişmek için önce Modem Girişi yapın."
        if step_id == 4 and not self._is_superadmin:
            return False, "CWMP & Sistem araçları yalnızca Süper Yönetici (sUser) hesabıyla açılır."
        return True, ""

    def _on_nav_hover(self, step_id: int, entered: bool) -> None:
        if step_id == self.current_step:
            return
        unlocked, _ = self._step_unlocked(step_id)
        if not unlocked:
            return
        p = _PALETTES[self.theme_name]
        row, stripe, ic, txt = self._nav_items[step_id]
        bg = p["sidebar_hover"] if entered else p["sidebar"]
        for w in (row, stripe, ic, txt):
            w.configure(bg=bg)

    def _on_nav_click(self, step: int) -> None:
        unlocked, reason = self._step_unlocked(step)
        if not unlocked:
            self._show_toast(reason)
            return
        self._show_step(step)

    def _show_step(self, step: int) -> None:
        self.current_step = step
        for pane in (self.pane_step1, self.pane_step2, self.pane_step3, self.pane_step4, self.pane_step5):
            pane.pack_forget()
        mapping = {
            1: (self.pane_step1, "🏠  Modem Girişi"),
            2: (self.pane_step2, "🛡  Özellikler & Yama"),
            3: (self.pane_step3, "📜  İşlem & Teknik Günlük"),
            4: (self.pane_step4, "📡  CWMP & Sistem Araçları"),
            5: (self.pane_step5, "⚙  Ağ & Gelişmiş Ayarlar"),
        }
        target, title = mapping.get(step, mapping[1])
        self.var_page_title.set(title)
        target.pack(fill="both", expand=True)
        self._refresh_nav_styles()

    def _refresh_nav_styles(self) -> None:
        p = _PALETTES[self.theme_name]
        for sid, (row, stripe, ic, txt) in self._nav_items.items():
            unlocked, _ = self._step_unlocked(sid)
            orig_icon, orig_label = self._nav_meta.get(sid, ("", ""))
            active = sid == self.current_step
            bg = p["sidebar_active"] if active else p["sidebar"]
            fg = p["fg"] if active else p["muted"]
            if not unlocked:
                ic.configure(text="🔒", cursor="arrow")
                txt.configure(text=orig_label, cursor="arrow")
                row.configure(cursor="arrow")
                stripe.configure(bg=p["sidebar"], cursor="arrow")
            else:
                ic.configure(text=orig_icon, cursor="hand2")
                txt.configure(text=orig_label, cursor="hand2")
                row.configure(cursor="hand2")
                stripe.configure(bg=p["stripe"] if active else bg, cursor="hand2")
            row.configure(bg=bg)
            ic.configure(bg=bg, fg=p["accent"] if active else fg)
            txt.configure(bg=bg, fg=fg)

    def _apply_permission_gates(self) -> None:
        """Enable or lock Step 2 / Step 4 controls based on User vs Admin role."""

        suser_ok = self._is_logged_in and self._suser_allowed
        ssh_ok = self._is_logged_in and self._ssh_allowed
        tel_ok = self._is_logged_in and self._telnet_allowed

        self.sw_suser.set_enabled(suser_ok)
        self.ent_new_pwd.configure(state="normal" if suser_ok else "disabled")
        self.ent_instance.configure(state="normal" if suser_ok else "disabled")
        self.btn_rand_pwd.configure(state="normal" if suser_ok else "disabled")
        if not suser_ok:
            self.var_patch_suser.set(False)

        self.sw_ssh.set_enabled(ssh_ok)
        self.ent_ssh_port.configure(state="normal" if ssh_ok else "disabled")
        if not ssh_ok:
            self.var_ssh_enable.set(False)

        self.sw_telnet.set_enabled(tel_ok)
        self.ent_telnet_port.configure(state="normal" if tel_ok else "disabled")
        if not tel_ok:
            self.var_telnet_enable.set(False)

        self.btn_preset_all.configure(
            state="normal" if (suser_ok or ssh_ok or tel_ok) else "disabled"
        )
        self.btn_apply.configure(
            state="normal" if (suser_ok or ssh_ok or tel_ok) else "disabled"
        )
        if self._is_superadmin and self._is_logged_in:
            if not self.btn_cwmp_jump.winfo_ismapped():
                self.btn_cwmp_jump.pack(side="left", padx=(0, 10))
            self.btn_cwmp_save.configure(state="normal")
        else:
            self.btn_cwmp_jump.pack_forget()
            self.btn_cwmp_save.configure(state="disabled")

        self._refresh_nav_styles()
        self._refresh_status_colors()

    def _refresh_phase_pills(self) -> None:
        p = _PALETTES[self.theme_name]
        for key, lbl in self.phase_labels.items():
            st = self.phase_states.get(key, "pending")
            if st == "ok":
                lbl.configure(bg=p["ok_bg"], fg=p["ok_fg"])
            elif st == "error":
                lbl.configure(bg=p["err_bg"], fg=p["err_fg"])
            elif st == "active":
                lbl.configure(bg=p["accent"], fg=p["accent_fg"])
            else:
                lbl.configure(bg=p["card_alt"], fg=p["muted"])

    def _refresh_result_colors(self) -> None:
        p = _PALETTES[self.theme_name]
        if self._result_state == "ok":
            self.result_box.configure(bg=p["ok_bg"], highlightthickness=0)
            self.lbl_result.configure(bg=p["ok_bg"], fg=p["ok_fg"])
        elif self._result_state == "err":
            self.result_box.configure(bg=p["err_bg"], highlightthickness=0)
            self.lbl_result.configure(bg=p["err_bg"], fg=p["err_fg"])
        else:
            self.result_box.configure(bg=p["card_alt"], highlightthickness=0)
            self.lbl_result.configure(bg=p["card_alt"], fg=p["fg"])

    def _refresh_status_colors(self) -> None:
        p = _PALETTES[self.theme_name]
        r = self.preflight_data.get("router") or {}
        if r.get("reachable"):
            self.lbl_status_pill.configure(bg=p["ok_bg"], fg=p["ok_fg"])
        elif self.preflight_data:
            self.lbl_status_pill.configure(bg=p["warn_bg"], fg=p["warn_fg"])
        else:
            self.lbl_status_pill.configure(bg=p["card_alt"], fg=p["muted"])

        role_ok = bool(self.discovery_data.get("already_superadmin"))
        self.lbl_role_pill.configure(
            bg=p["ok_bg"] if role_ok else p["card_alt"],
            fg=p["ok_fg"] if role_ok else p["muted"],
        )
        if hasattr(self, "lbl_role_badge"):
            self.lbl_role_badge.configure(
                bg=p["ok_bg"] if role_ok else p["card_alt"],
                fg=p["ok_fg"] if role_ok else p["fg"],
            )

    def _load_initial_state(self) -> None:
        st = self.ctrl.get_state()
        prefs = st.get("prefs") or {}
        self.theme_name = "light" if prefs.get("theme") == "light" else "dark"
        if prefs.get("router"):
            self.var_router.set(str(prefs["router"]))
        if prefs.get("admin_user"):
            self.var_admin_user.set(str(prefs["admin_user"]))
        if prefs.get("target_user"):
            self.var_target_user.set(str(prefs["target_user"]))
        if prefs.get("user_instance"):
            self.var_instance.set(str(prefs["user_instance"]))
        if prefs.get("acs_port"):
            self.var_acs_port.set(str(prefs["acs_port"]))
        if prefs.get("inform_interval"):
            self.var_inform_interval.set(str(prefs["inform_interval"]))
        if prefs.get("timeout"):
            self.var_timeout.set(str(prefs["timeout"]))
        if prefs.get("ssh_port"):
            self.var_ssh_port.set(str(prefs["ssh_port"]))
        if prefs.get("telnet_port"):
            self.var_telnet_port.set(str(prefs["telnet_port"]))
        if isinstance(prefs.get("verify"), bool):
            self.var_verify.set(prefs["verify"])
        if isinstance(prefs.get("dry_run"), bool):
            self.var_dry_run.set(prefs["dry_run"])

        self.var_role_top.set(f"👤  {self.var_admin_user.get()}")
        self._update_recovery_banner(st.get("pending_restore"))
        self._update_lockout(int(st.get("failed_auth_count") or 0))
        self._refresh_captures()
        self._apply_permission_gates()

    def _reset_permissions(self) -> None:
        self._is_logged_in = False
        self._is_superadmin = False
        self._suser_allowed = False
        self._ssh_allowed = False
        self._telnet_allowed = False
        self.discovery_data = {}
        self.cwmp_full_data = {}
        for key in list(self._cwmp_fields):
            self._toggle_cwmp_field(key, force=False)
        self.var_role_top.set(f"👤  {self.var_admin_user.get().strip() or 'admin'}")
        self.lbl_role_badge.configure(text="Kontrol Bekleniyor")
        self.lbl_ssh_state.configure(text="Durum: Süper Yönetici gerekir")
        self.lbl_telnet_state.configure(text="Durum: Süper Yönetici gerekir")
        self._apply_permission_gates()
        if self.current_step in (2, 4):
            self._show_step(1)

    def _bind_events(self) -> None:
        self.var_new_pwd.trace_add("write", lambda *_: self._validate_new_pwd_live())
        self.var_admin_user.trace_add("write", lambda *_: self._on_user_edited())
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)

    def _on_user_edited(self) -> None:
        if self._is_logged_in:
            self._reset_permissions()
        else:
            self.var_role_top.set(f"👤  {self.var_admin_user.get().strip() or 'admin'}")

    def _on_close(self) -> None:
        st = self.ctrl.get_state()
        if st.get("running_job"):
            from tkinter import messagebox

            if not messagebox.askyesno(
                "İşlem Sürüyor",
                "Arka planda aktif bir modem işlemi sürüyor. Çıkmak istediğinize emin misiniz?",
                parent=self.root,
            ):
                return
        self._closing = True
        self.ctrl.unsubscribe(self.event_queue)
        self.root.destroy()

    def _show_toast(self, msg: str) -> None:
        self.var_toast.set(msg)

    def _copy_text(self, value: str, label: str = "Metin") -> None:
        if not value:
            self._show_toast(f"{label} boş.")
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(value)
        self._show_toast(f"{label} panoya kopyalandı.")

    def _toggle_cwmp_field(self, key: str, force: bool | None = None) -> None:
        if key not in self._cwmp_fields:
            return
        revealed = (not self._cwmp_revealed.get(key, False)) if force is None else bool(force)
        self._cwmp_revealed[key] = revealed
        ent, eye_btn = self._cwmp_fields[key]
        p = _PALETTES[self.theme_name]
        ent.configure(show="" if revealed else "•")
        eye_btn.configure(
            text="Gizle" if revealed else "Göster",
            bg=p["accent"] if revealed else p["sec_bg"],
            fg=p["accent_fg"] if revealed else p["muted"],
            activebackground=p["accent_hover"] if revealed else p["sec_hover"],
            activeforeground=p["accent_fg"] if revealed else p["fg"],
        )
        self._cwmp_all_revealed = all(self._cwmp_revealed.values())
        self.btn_cwmp_eye_all.configure(
            text="Tümünü Gizle" if self._cwmp_all_revealed else "Tümünü Göster"
        )

    def _toggle_all_cwmp_vis(self) -> None:
        target = not all(self._cwmp_revealed.values())
        for key in list(self._cwmp_fields):
            self._toggle_cwmp_field(key, force=target)

    def _copy_all_cwmp(self) -> None:
        lines = [
            f"CWMP Etkin: {'Evet' if self.var_cwmp_enable.get() else 'Hayır'}",
            f"Periyodik Bilgilendirme: {'Evet' if self.var_cwmp_inform.get() else 'Hayır'}",
            f"Inform Süresi (sn): {self.var_cwmp_interval.get()}",
            f"ACS URL: {self.var_cwmp_url.get()}",
            f"ACS Kullanıcı Adı: {self.var_cwmp_user.get()}",
            f"ACS Şifre: {self.var_cwmp_pwd.get()}",
            f"Connection Request URL: {self.var_cwmp_cr_url.get()}",
            f"Connection Request Kullanıcı: {self.var_cwmp_cr_user.get()}",
            f"Connection Request Şifre: {self.var_cwmp_cr_pwd.get()}",
        ]
        self._copy_text("\n".join(lines), "Tüm CWMP bilgileri")

    def _set_router(self, ip: str) -> None:
        self.var_router.set(ip)
        self.refresh_preflight()

    def _use_detected_gw(self) -> None:
        gw = (self.preflight_data.get("router") or {}).get("gateway")
        if gw:
            self._set_router(str(gw))

    def _toggle_pw_vis(self, which: str) -> None:
        self._pass_shown[which] = not self._pass_shown[which]
        shown = self._pass_shown[which]
        p = _PALETTES[self.theme_name]
        if which == "admin":
            self.ent_admin_pwd.configure(show="" if shown else "*")
            btn = self.btn_vis_admin
        else:
            self.ent_new_pwd.configure(show="" if shown else "*")
            btn = self.btn_vis_new
        btn.configure(
            text="Gizle" if shown else "Göster",
            bg=p["accent"] if shown else p["sec_bg"],
            fg=p["accent_fg"] if shown else p["muted"],
            activebackground=p["accent_hover"] if shown else p["sec_hover"],
            activeforeground=p["accent_fg"] if shown else p["fg"],
        )

    def _validate_new_pwd_live(self) -> None:
        pwd = self.var_new_pwd.get()
        ok_len = 8 <= len(pwd) <= 32
        ok_space = " " not in pwd
        status = "✓ Şifre kurala uygun" if (ok_len and ok_space) else "• 8–32 karakter · Boşluk yok"
        self.lbl_pwd_rule.configure(text=status)

    def _update_lockout(self, count: int) -> None:
        self.var_lockout.set(
            f"Güvenlik: 5 hatalı denemede modem girişi 10 dk kilitlenir (Hatalı: {count} / 5)"
        )

    def _update_recovery_banner(self, pending: dict[str, Any] | None) -> None:
        if pending:
            prev_url = pending.get("previous_url") or "-"
            self.lbl_recovery.configure(
                text=f"Önceki işlemden geri yüklenmemiş ACS yedeği bulundu (Eski URL: {prev_url})."
            )
            self.recovery_box.pack(fill="x", before=self.main_card)
        else:
            self.recovery_box.pack_forget()

    def refresh_preflight(self) -> None:
        router = self.var_router.get().strip() or "192.168.0.1"
        try:
            acs_port = int(self.var_acs_port.get() or 7547)
        except ValueError:
            acs_port = 7547

        def _worker() -> None:
            data = self.ctrl.run_preflight({"router": router, "acs_port": acs_port})
            if not self._closing:
                self._preflight_queue.put(data)

        threading.Thread(target=_worker, daemon=True).start()

    def _apply_preflight(self, data: dict[str, Any]) -> None:
        self.preflight_data = data
        r = data.get("router") or {}
        p = data.get("acs_port") or {}

        if r.get("reachable"):
            self.var_status.set(f"●  Modem Hazır ({r.get('ip')})")
        else:
            self.var_status.set(f"●  Yanıt Vermiyor ({r.get('ip')})")

        gw = r.get("gateway")
        if gw and gw not in ("192.168.0.1", "192.168.1.1"):
            self.btn_gw_chip.configure(text=f"Bulunan: {gw}")
            if not self.btn_gw_chip.winfo_ismapped():
                self.btn_gw_chip.pack(side="left")
        else:
            self.btn_gw_chip.pack_forget()

        if p and not p.get("available") and p.get("suggested_port"):
            self.var_acs_port.set(str(p["suggested_port"]))

        fw_port = p.get("suggested_port") or p.get("port") or 7547
        plat = str(data.get("platform") or "")
        if plat.startswith("linux"):
            self.var_fw_cmd.set(f"sudo ufw allow {fw_port}/tcp")
        elif plat == "darwin":
            self.var_fw_cmd.set(f"macOS Güvenlik Duvarı: TCP/{fw_port} gelen bağlantısına izin verin")
        else:
            self.var_fw_cmd.set(
                f'New-NetFirewallRule -DisplayName "sUser Unlock" -Direction Inbound -Protocol TCP -LocalPort {fw_port} -Action Allow'
            )

        ip_info = data.get("local_ip") or {}
        options = [f"Otomatik ({ip_info.get('detected') or '-'})"]
        for iface in ip_info.get("interfaces") or []:
            tag = " [Önerilen]" if iface.get("recommended") else ""
            options.append(f"{iface['ip']} — {iface['name']}{tag}")
        self.cmb_bind_ip["values"] = options
        if self.var_bind_ip.get() not in options:
            self.var_bind_ip.set(options[0])

        self._update_recovery_banner(data.get("pending_restore"))
        self._refresh_status_colors()

    def _selected_bind_ip(self) -> str | None:
        raw = self.var_bind_ip.get().strip()
        if not raw or raw.startswith("Otomatik"):
            return None
        return raw.split(" — ", 1)[0].strip()

    def _base_payload(self) -> dict[str, Any]:
        return {
            "router": self.var_router.get().strip() or "192.168.0.1",
            "admin_user": self.var_admin_user.get().strip() or "admin",
            "admin_password": self.var_admin_pwd.get(),
            "target_user": self.var_target_user.get().strip() or "sUser",
            "new_password": self.var_new_pwd.get(),
            "user_instance": int(self.var_instance.get() or 2),
            "acs_port": int(self.var_acs_port.get() or 7547),
            "bind_ip": self._selected_bind_ip(),
            "inform_interval": int(self.var_inform_interval.get() or 30),
            "timeout": int(self.var_timeout.get() or 180),
            "verify": bool(self.var_verify.get()),
            "headless": True,
            "dry_run": bool(self.var_dry_run.get()),
            "ssh_enable": bool(self.var_ssh_enable.get()) if self._ssh_allowed else None,
            "ssh_port": int(self.var_ssh_port.get() or 22),
            "telnet_enable": bool(self.var_telnet_enable.get()) if self._telnet_allowed else None,
            "telnet_port": int(self.var_telnet_port.get() or 2323),
        }

    def _preset_all(self) -> None:
        selected: list[str] = []
        if self._suser_allowed:
            self.var_patch_suser.set(True)
            if not self.var_new_pwd.get():
                self.var_new_pwd.set(_random_password())
            selected.append("sUser")
        if self._ssh_allowed:
            self.var_ssh_enable.set(True)
            selected.append("SSH 22")
        if self._telnet_allowed:
            self.var_telnet_enable.set(True)
            selected.append("Telnet 2323")
        if selected:
            note = " + ".join(selected) + " seçildi."
            if not self._is_superadmin:
                note += " (SSH/Telnet için Süper Yönetici girişi gerekir)"
            self._show_toast(note)
        else:
            self._show_toast("Önce modeme giriş yapın.")

    # ------------------------------------------------------------------ jobs & events
    def _launch_job(self, kind: str, payload: dict[str, Any], *, jump_step3: bool = True) -> None:
        self.phase_states = {k: "pending" for k in self.phase_states}
        self._result_state = "neutral"
        self._refresh_phase_pills()
        self._refresh_result_colors()
        self.lbl_result.configure(text=f"{kind.upper()} işlemi çalışıyor...")
        self._clear_log()
        ok, info = self.ctrl.start_job(kind, payload)
        if not ok:
            self._active_job_id = None
            err = str(info.get("error") or "İşlem başlatılamadı")
            self._show_toast(err)
            from tkinter import messagebox

            messagebox.showerror("Başlatılamadı", err, parent=self.root)
            return
        self._active_job_id = (info.get("job") or {}).get("id")
        if jump_step3:
            self._show_step(3)

    def _start_probe(self) -> None:
        if not self.var_admin_pwd.get() and not self.var_dry_run.get():
            self._show_toast("Lütfen modem giriş şifresini yazın.")
            return
        try:
            payload = self._base_payload()
        except ValueError as exc:
            self._show_toast(f"Geçersiz alan: {exc}")
            return
        self._launch_job("probe", payload, jump_step3=True)

    def _start_apply(self) -> None:
        try:
            payload = self._base_payload()
        except ValueError as exc:
            self._show_toast(f"Geçersiz alan: {exc}")
            return
        if self.var_patch_suser.get():
            self._launch_job("unlock", payload, jump_step3=True)
        else:
            self._launch_job("services", payload, jump_step3=True)

    def _start_cwmp_update(self) -> None:
        try:
            payload = self._base_payload()
            interval = int(self.var_cwmp_interval.get() or 3600)
        except ValueError as exc:
            self._show_toast(f"Geçersiz CWMP değeri: {exc}")
            return
        payload["cwmp_updates"] = {
            "enable_cwmp": bool(self.var_cwmp_enable.get()),
            "periodic_inform_enable": bool(self.var_cwmp_inform.get()),
            "periodic_inform_interval": interval,
            "url": self.var_cwmp_url.get().strip(),
            "username": self.var_cwmp_user.get(),
            "password": self.var_cwmp_pwd.get(),
            "connection_request_username": self.var_cwmp_cr_user.get(),
            "connection_request_password": self.var_cwmp_cr_pwd.get(),
        }
        self._launch_job("cwmp", payload, jump_step3=True)

    def _start_verify_only(self) -> None:
        try:
            payload = self._base_payload()
        except ValueError as exc:
            self._show_toast(f"Geçersiz değer: {exc}")
            return
        payload["user"] = self.var_admin_user.get().strip() or "sUser"
        payload["password"] = self.var_admin_pwd.get() or self.var_new_pwd.get()
        self._launch_job("verify", payload, jump_step3=True)

    def _start_restore(self) -> None:
        try:
            payload = self._base_payload()
        except ValueError as exc:
            self._show_toast(f"Geçersiz değer: {exc}")
            return
        self._launch_job("restore", payload, jump_step3=True)

    def _start_revert(self) -> None:
        try:
            payload = self._base_payload()
        except ValueError as exc:
            self._show_toast(f"Geçersiz değer: {exc}")
            return
        self._launch_job("revert", payload, jump_step3=True)

    def _save_diagnostics(self) -> None:
        from tkinter import filedialog

        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Tanılama JSON Kaydet",
            defaultextension=".json",
            initialfile="suser-unlock-diagnostics.json",
            filetypes=[("JSON", "*.json")],
        )
        if not path:
            return
        diag = self.ctrl.build_diagnostics()
        Path(path).write_text(json.dumps(diag, indent=2, ensure_ascii=False), encoding="utf-8")
        self._show_toast(f"Tanılama kaydedildi: {Path(path).name}")

    def _clear_log(self) -> None:
        self.txt_log.configure(state="normal")
        self.txt_log.delete("1.0", "end")
        self.txt_log.configure(state="disabled")

    def _append_log(self, line: str) -> None:
        self.txt_log.configure(state="normal")
        self.txt_log.insert("end", line + "\n")
        self.txt_log.see("end")
        self.txt_log.configure(state="disabled")

    def _refresh_captures(self) -> None:
        names = self.ctrl.list_captures()
        self.cmb_captures["values"] = names
        if names:
            if self.var_capture_name.get() not in names:
                self.var_capture_name.set(names[-1])
            self._load_selected_capture()

    def _load_selected_capture(self) -> None:
        name = self.var_capture_name.get()
        if not name:
            return
        content = self.ctrl.read_capture(name) or ""
        self.txt_xml.configure(state="normal")
        self.txt_xml.delete("1.0", "end")
        self.txt_xml.insert("1.0", content)
        self.txt_xml.configure(state="disabled")

    def _poll_events(self) -> None:
        if self._closing:
            return
        while True:
            try:
                pf_data = self._preflight_queue.get_nowait()
            except queue.Empty:
                break
            self._apply_preflight(pf_data)
        while True:
            try:
                item = self.event_queue.get_nowait()
            except queue.Empty:
                break
            self._handle_event(item)
        if self._active_job_id is not None:
            st = self.ctrl.get_state()
            last_res = st.get("last_result")
            if st.get("running_job") is None and isinstance(last_res, dict) and last_res.get("job_id") == self._active_job_id:
                self._on_job_result(last_res)
        self.root.after(80, self._poll_events)

    def _handle_event(self, item: dict[str, Any]) -> None:
        ev = item.get("event")
        data = item.get("data") or {}
        if ev == "log":
            ts = f"{data.get('time')} " if data.get("time") else ""
            msg = str(data.get("message") or "")
            if msg:
                self._append_log(f"{ts}[{data.get('level', 'INFO')}] {msg}")
        elif ev in ("step", "phase"):
            step = str(data.get("step") or data.get("phase") or "")
            status = str(data.get("status") or "")
            msg = str(data.get("message") or "")
            if msg:
                self._append_log(f"[{step.upper()}] {msg}")
            mapped = "login" if step in ("login", "probe", "services", "cwmp") else (
                "acs" if step in ("acs", "management") else step
            )
            if mapped in self.phase_states:
                self.phase_states[mapped] = (
                    "ok" if status == "ok" else ("error" if status == "error" else "active")
                )
                self._refresh_phase_pills()
            if step == "acs":
                self._refresh_captures()
        elif ev == "acs":
            self._refresh_captures()
        elif ev in ("job_done", "result"):
            self._on_job_result(data)

    def _on_job_result(self, outcome: dict[str, Any]) -> None:
        self._active_job_id = None
        kind = outcome.get("kind")
        ok = bool(outcome.get("ok"))
        msg = str(outcome.get("message") or ("Tamamlandı" if ok else "Hata"))
        self._result_state = "ok" if ok else "err"
        self._refresh_result_colors()
        self.lbl_result.configure(text=("✓  " if ok else "✕  ") + msg)

        st = self.ctrl.get_state()
        self._update_lockout(int(st.get("failed_auth_count") or 0))
        self._update_recovery_banner(st.get("pending_restore"))
        self._refresh_captures()

        res = outcome.get("result") or {}
        if kind == "probe":
            if ok:
                self._apply_probe_result(res)
                self._show_step(2)
            else:
                self._reset_permissions()
        elif kind == "unlock" and ok and not self._is_superadmin:
            self._show_toast("sUser açıldı! SSH/Telnet ve CWMP için sUser hesabıyla yeniden bağlanabilirsiniz.")
        elif kind == "cwmp" and ok and isinstance(res.get("cwmp_full"), dict):
            self._populate_cwmp(res["cwmp_full"])

    def _apply_probe_result(self, info: dict[str, Any]) -> None:
        disc = info.get("discovery") or {}
        login_info = info.get("login") or {}
        self.discovery_data = disc
        self.lbl_discovery_summary.configure(text=str(disc.get("summary") or "Modem bilgileri okundu."))

        is_admin = (
            bool(disc.get("already_superadmin"))
            or str(login_info.get("user_type") or "").lower() == "admin"
        )
        logged_in = bool(
            login_info.get(
                "ok",
                True if (is_admin or disc.get("login_ok") or disc.get("can_unlock_via_tr069")) else False,
            )
        )
        self._is_logged_in = logged_in
        self._is_superadmin = bool(logged_in and is_admin)
        self._suser_allowed = bool(logged_in and disc.get("can_unlock_via_tr069", True))

        svcs = info.get("services") or {}
        ssh = svcs.get("ssh") or {}
        tel = svcs.get("telnet") or {}
        self._ssh_allowed = bool(logged_in and self._is_superadmin)
        self._telnet_allowed = bool(logged_in and self._is_superadmin)
        self.var_patch_suser.set(bool(self._suser_allowed and not self._is_superadmin))

        self.lbl_role_badge.configure(
            text="⚡  Süper Yönetici" if self._is_superadmin else "👤  Standart Kullanıcı"
        )
        self.var_role_top.set(
            "⚡  Süper Yönetici"
            if self._is_superadmin
            else f"👤  {self.var_admin_user.get().strip() or 'admin'}"
        )

        if ssh.get("port"):
            self.var_ssh_port.set(str(ssh["port"]))
        if self._ssh_allowed:
            if ssh.get("enabled") is not None:
                self.var_ssh_enable.set(bool(ssh["enabled"]))
            self.lbl_ssh_state.configure(
                text="Durum: Açık" if ssh.get("enabled") is True else ("Durum: Kapalı" if ssh.get("enabled") is False else "Durum: Bilinmiyor")
            )
        else:
            self.var_ssh_enable.set(False)
            self.lbl_ssh_state.configure(text="🔒 Süper Yönetici (sUser) gerekir")

        if tel.get("port"):
            self.var_telnet_port.set(str(tel["port"]))
        if self._telnet_allowed:
            if tel.get("enabled") is not None:
                self.var_telnet_enable.set(bool(tel["enabled"]))
            self.lbl_telnet_state.configure(
                text="Durum: Açık" if tel.get("enabled") is True else ("Durum: Kapalı" if tel.get("enabled") is False else "Durum: Bilinmiyor")
            )
        else:
            self.var_telnet_enable.set(False)
            self.lbl_telnet_state.configure(text="🔒 Süper Yönetici (sUser) gerekir")

        cwmp_full = info.get("cwmp_full")
        if isinstance(cwmp_full, dict) and self._is_superadmin:
            self._populate_cwmp(cwmp_full)
        self._apply_permission_gates()

    def _populate_cwmp(self, cwmp: dict[str, Any]) -> None:
        self.cwmp_full_data = cwmp
        if cwmp.get("enable_cwmp") is not None:
            self.var_cwmp_enable.set(bool(cwmp["enable_cwmp"]))
        self.var_cwmp_inform.set(bool(cwmp.get("periodic_inform_enable")))
        self.var_cwmp_interval.set(str(cwmp.get("periodic_inform_interval") or 3600))
        self.var_cwmp_url.set(str(cwmp.get("url") or ""))
        self.var_cwmp_user.set(str(cwmp.get("username") or ""))
        self.var_cwmp_pwd.set(str(cwmp.get("password") or ""))
        self.var_cwmp_cr_url.set(str(cwmp.get("connection_request_url") or ""))
        self.var_cwmp_cr_user.set(str(cwmp.get("connection_request_username") or ""))
        self.var_cwmp_cr_pwd.set(str(cwmp.get("connection_request_password") or ""))


def launch_desktop_ui(data_dir: str | Path = UI_DATA_DIR) -> int:
    """Launch the native Tkinter desktop window (raises if Tk or display is unavailable)."""

    import tkinter as tk

    _enable_hidpi()
    root = tk.Tk()
    DesktopApp(root, data_dir=data_dir)
    root.mainloop()
    return 0
