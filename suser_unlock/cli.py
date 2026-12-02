"""Command-line interface for the sUser unlock workflow."""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

from . import __version__, __version_display__
from .config import Settings
from .logging_utils import setup_logging
from .ui_server import launch_ui
from .workflow import (
    PROBE_PAGES,
    UnlockResult,
    apply_router_services,
    probe_router,
    restore_from_state,
    revert_to_safe_defaults,
    unlock_suser,
    verify_credentials,
)


def _add_browser_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--config", help="JSON ayar dosyası")
    parser.add_argument("--router", help="Router IP adresi (varsayılan: 192.168.0.1)")
    parser.add_argument("--admin-user", help="Web arayüzüne giriş için kullanıcı")
    parser.add_argument("--admin-password", help="Web arayüzü şifresi")
    parser.add_argument(
        "--headless",
        action="store_true",
        default=None,
        help="Tarayıcıyı görünmez çalıştır (varsayılan)",
    )
    parser.add_argument(
        "--show-browser",
        dest="headless",
        action="store_false",
        help="Tarayıcı penceresini göster",
    )
    parser.add_argument("--browser-channel", help="Playwright tarayıcı kanalı (varsayılan: msedge)")
    parser.add_argument("--login-timeout", type=int, help="Giriş bekleme süresi (saniye)")
    parser.add_argument("--log-file", help="Log dosyası")
    parser.add_argument("--verbose", action="store_true", help="Ayrıntılı log")


def _add_service_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--ssh-enable", dest="ssh_enable", action="store_true", default=None, help="Yerel SSH erişimini aç")
    parser.add_argument("--ssh-disable", dest="ssh_enable", action="store_false", help="Yerel SSH erişimini kapat")
    parser.add_argument("--ssh-port", type=int, help="Yerel SSH portu (varsayılan: 22)")
    parser.add_argument("--telnet-enable", dest="telnet_enable", action="store_true", default=None, help="Yerel Telnet erişimini aç")
    parser.add_argument("--telnet-disable", dest="telnet_enable", action="store_false", help="Yerel Telnet erişimini kapat")
    parser.add_argument("--telnet-port", type=int, help="Yerel Telnet portu (varsayılan: 2323)")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="suser-unlock",
        description=(
            "TP-Link EB810v üzerinde yerel bir TR-069 ACS kullanarak "
            "InternetGatewayDevice.User.<n>.Password değerini değiştirir."
        ),
        epilog=(
            "YASAL UYARI: Bu araç yalnızca eğitim amaçlıdır; gerçek cihazlarda kullanılması "
            "tavsiye edilmez. Tüm teknik, garanti ve yasal sorumluluk kullanıcıya aittir. "
            "Kaynak: https://github.com/AlperenAKKAYA99/SansurNet-sUser-Unlock-TP-Link-EB810v"
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version_display__} ({__version__})",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    unlock = subparsers.add_parser(
        "unlock",
        help="Şifreyi değiştir ve istenirse yeni hesapla girişi doğrula",
        description=(
            "Router'ı geçici olarak bu bilgisayardaki ACS'e yönlendirir, "
            "hedef kullanıcının şifresini CWMP ile değiştirir ve eski ACS "
            "ayarlarını geri yükler."
        ),
    )
    _add_browser_args(unlock)
    unlock.add_argument(
        "--target-user",
        help="Doğrulama için kullanıcı adı (varsayılan: sUser); CWMP örneğini --instance seçer",
    )
    unlock.add_argument(
        "--new-password",
        help="Hedef kullanıcı için yeni şifre (veya SUSER_NEW_PASSWORD)",
    )
    unlock.add_argument(
        "--instance",
        type=int,
        dest="user_instance",
        help="InternetGatewayDevice.User.<n> örneği (varsayılan: 2)",
    )
    unlock.add_argument("--acs-port", type=int, help="Yerel ACS portu (varsayılan: 7547)")
    unlock.add_argument("--bind-ip", help="ACS'in dinleyeceği yerel IP (varsayılan: otomatik)")
    unlock.add_argument("--inform-interval", type=int, help="Geçici Inform aralığı (saniye)")
    unlock.add_argument(
        "--acs-timeout",
        type=int,
        dest="timeout",
        help="CPE'nin bağlanması için bekleme süresi (saniye)",
    )
    unlock.add_argument(
        "--no-restore-acs",
        dest="restore_acs",
        action="store_false",
        default=None,
        help="Eski ACS ayarlarını geri yükleme (önerilmez)",
    )
    unlock.add_argument(
        "--no-verify",
        dest="verify",
        action="store_false",
        default=None,
        help="Şifre değişiminden sonra giriş doğrulaması yapma",
    )
    unlock.add_argument("--state-file", help="Geri yükleme bilgilerinin yazılacağı JSON dosyası")
    unlock.add_argument("--capture-dir", help="Ham CWMP isteklerinin kaydedileceği klasör")
    unlock.add_argument(
        "--dry-run", action="store_true", default=None, help="Hiçbir şeyi değiştirme"
    )
    unlock.add_argument("--yes", action="store_true", default=None, help="Onay sormadan devam et")
    _add_service_args(unlock)

    verify = subparsers.add_parser(
        "verify",
        help="Tek bir web girişi denemesiyle kimlik bilgilerini doğrula",
        description=(
            "Yalnızca tek giriş denemesi yapar. EB810v beş hatalı denemeden "
            "sonra hesabı kilitlediği için bu komut bilinçli olarak tekrar denemez."
        ),
    )
    _add_browser_args(verify)
    verify.add_argument("--user", help="Doğrulanacak kullanıcı (varsayılan: hedef kullanıcı)")
    verify.add_argument("--password", help="Doğrulanacak şifre (veya SUSER_NEW_PASSWORD)")

    probe = subparsers.add_parser(
        "probe",
        help="Giriş rolünü, kullanıcı ayarlarını ve sayfa erişimini raporla",
        description="Salt-okunur inceleme; hiçbir ayarı değiştirmez.",
    )
    _add_browser_args(probe)
    probe.add_argument(
        "--pages",
        help="Virgülle ayrılmış sayfa listesi (varsayılan: dahili liste)",
    )

    restore = subparsers.add_parser(
        "restore",
        help="State dosyasındaki eski ACS ayarlarını geri yükle",
        description="Daha önce kaydedilen ManagementServer ayarlarını router'a geri yazar.",
    )
    _add_browser_args(restore)
    restore.add_argument("--state-file", help="unlock tarafından yazılan state dosyası")

    services = subparsers.add_parser(
        "services",
        help="Router üzerindeki yerel SSH (22) ve Telnet (2323) servislerini aç/kapat",
        description="Mevcut oturumla DEV2_SSH_CFG ve DEV2_TELNET_CFG ayarlarını günceller.",
    )
    _add_browser_args(services)
    _add_service_args(services)

    revert = subparsers.add_parser(
        "revert",
        help="SSH/Telnet portlarını kapat ve bekleyen ACS yedeğini geri yükle",
        description="Son kullanıcı güvenliği için SSH/Telnet servislerini kapatır ve eski ACS ayarlarını geri yükler.",
    )
    _add_browser_args(revert)
    revert.add_argument("--state-file", help="unlock tarafından yazılan state dosyası")
    revert.add_argument("--ssh-port", type=int, help="Kapatılacak SSH portu (varsayılan: 22)")
    revert.add_argument("--telnet-port", type=int, help="Kapatılacak Telnet portu (varsayılan: 2323)")
    revert.add_argument("--dry-run", action="store_true", default=None, help="Hiçbir şeyi değiştirme")

    ui = subparsers.add_parser(
        "ui",
        help="Modern yerel masaüstü/web arayüzünü başlat",
        description="Tarayıcı gerektirmeyen yerel masaüstü penceresini açar (veya --web ile web sunucusunu başlatır).",
    )
    ui.add_argument("--port", type=int, default=0, help="Yerel web arayüzü portu (--web modunda)")
    ui.add_argument(
        "--web",
        action="store_true",
        help="Masaüstü penceresi yerine tarayıcı tabanlı yerel web arayüzünü kullan",
    )
    ui.add_argument(
        "--no-browser",
        action="store_true",
        help="Tarayıcı penceresini otomatik açma (--web ile)",
    )

    return parser


def _settings_from_args(args: argparse.Namespace) -> Settings:
    settings = Settings.load(args.config) if args.config else Settings()
    skip = {"command", "config", "verbose", "pages", "user", "password"}
    for key, value in vars(args).items():
        if key in skip or value is None:
            continue
        if hasattr(settings, key):
            setattr(settings, key, value)

    if not settings.admin_password:
        settings.admin_password = os.environ.get("SUSER_ADMIN_PASSWORD", "")
    if not settings.new_password:
        settings.new_password = os.environ.get("SUSER_NEW_PASSWORD", "")
    return settings


def _confirm(settings: Settings) -> None:
    if settings.dry_run or settings.yes:
        return
    if not sys.stdin.isatty():
        print(
            "Uyarı: etkileşimli olmayan oturum, onay sorulmadan devam ediliyor.",
            file=sys.stderr,
        )
        return
    print(
        "Router geçici olarak bu bilgisayardaki ACS'e yönlendirilecek ve\n"
        f"{settings.target_user} kullanıcısının şifresi değiştirilecek.\n"
        "Devam etmek için 'evet' yazın: ",
        end="",
        flush=True,
    )
    answer = input().strip().lower()
    if answer not in ("evet", "e", "yes", "y"):
        raise SystemExit("İptal edildi.")


def _print_unlock(result: UnlockResult) -> None:
    print()
    print(("BAŞARILI" if result.ok else "BAŞARISIZ") + ": " + result.message)
    if result.local_ip:
        print(f"  Yerel IP      : {result.local_ip}")
    if result.acs_url:
        print(f"  ACS URL       : {result.acs_url}")
    if result.acs is not None:
        print(f"  Inform        : {'alındı' if result.acs.informed else 'alınmadı'}")
        print(f"  SPV durumu    : {result.acs.spv_status}")
        if result.acs.instance is not None:
            print(f"  Kullanıcı #   : {result.acs.instance}")
        if result.acs.fault is not None:
            print(f"  Fault         : {result.acs.fault}")
    print(
        "  Doğrulama     : "
        + (
            "başarılı"
            if result.verified
            else "başarısız"
            if result.verified is False
            else "yapılmadı"
        )
    )
    if result.user_type:
        print(f"  Rol           : {result.user_type}")
    print(f"  ACS geri yükle: {'evet' if result.restored else 'hayır'}")
    if result.state_path:
        print(f"  State dosyası : {result.state_path}")


def _require(value: str | None, name: str) -> str:
    if not value:
        raise ValueError(f"{name} gerekli (bayrak veya ortam değişkeni ile verin)")
    return value


def _configure_stdio() -> None:
    """Emit UTF-8 so Turkish characters survive Windows consoles and pipes."""

    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:
            pass


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    effective_argv = sys.argv[1:] if argv is None else argv
    if not effective_argv:
        effective_argv = ["ui"]

    parser = build_parser()
    args = parser.parse_args(effective_argv)

    if args.command == "ui":
        return launch_ui(
            port=args.port,
            open_browser=not args.no_browser,
            web_mode=bool(args.web),
        )

    try:
        settings = _settings_from_args(args)
        logger = setup_logging(settings.log_file, verbose=bool(args.verbose))
    except Exception as exc:
        print(f"Hata: {exc}", file=sys.stderr)
        return 2

    try:
        if args.command == "unlock":
            _require(settings.admin_password, "admin_password")
            _require(settings.new_password, "new_password")
            _confirm(settings)
            result = unlock_suser(settings, logger)
            _print_unlock(result)
            return 0 if result.ok else 2

        if args.command == "verify":
            user = args.user or settings.target_user
            password = args.password or settings.new_password
            _require(password, "password")
            result = verify_credentials(settings, user, password, logger)
            print(
                f"{'OK' if result.ok else 'FAIL'}: {user} "
                f"rol={result.user_type or '-'} ({result.message})"
            )
            return 0 if result.ok else 2

        if args.command == "probe":
            _require(settings.admin_password, "admin_password")
            pages = (
                [item.strip() for item in args.pages.split(",") if item.strip()]
                if args.pages
                else PROBE_PAGES
            )
            info: dict[str, Any] = probe_router(settings, logger, pages=pages)
            print(json.dumps(info, indent=2, ensure_ascii=False))
            return 0 if info.get("login", {}).get("ok") else 2

        if args.command == "restore":
            _require(settings.admin_password, "admin_password")
            ok, message = restore_from_state(settings, logger)
            print(("OK: " if ok else "FAIL: ") + message)
            return 0 if ok else 2

        if args.command == "services":
            _require(settings.admin_password, "admin_password")
            res = apply_router_services(settings, logger)
            print(("OK: " if res.get("ok") else "FAIL: ") + str(res.get("message") or ""))
            return 0 if res.get("ok") else 2

        if args.command == "revert":
            _require(settings.admin_password, "admin_password")
            res = revert_to_safe_defaults(settings, logger)
            print(("OK: " if res.get("ok") else "FAIL: ") + str(res.get("message") or ""))
            return 0 if res.get("ok") else 2

        parser.error(f"unknown command: {args.command}")
        return 2

    except KeyboardInterrupt:
        print("\nİptal edildi.", file=sys.stderr)
        return 130
    except Exception as exc:
        logger.error("%s", exc)
        if args.verbose:
            logger.exception("beklenmeyen hata")
        return 1
