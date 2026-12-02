#!/usr/bin/env python3
"""Cross-platform OS-targeted builder and workspace cleaner for SansurNet sUser Unlock.

Usage examples:
  python -B build.py                     # Build for all OSes (Windows, macOS, Linux) + Python packages
  python -B build.py --os windows        # Build Windows bundle (.zip) + universal .pyz
  python -B build.py --os macos          # Build macOS bundle (.tar.gz) + universal .pyz
  python -B build.py --os linux          # Build Linux bundle (.tar.gz) + universal .pyz
  python -B build.py --os windows linux  # Build selected OS bundles
  python -B build.py --native            # Also build standalone native executable for current host OS
  python -B build.py --clean             # Remove caches, logs, runtime state, and temp build artifacts
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.machinery
import importlib.util
import io
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import zipapp
import zipfile
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parent
VALID_OS_TARGETS = ("windows", "macos", "linux")


def _normalize_lf(path: Path) -> bytes:
    return path.read_bytes().replace(b"\r\n", b"\n")


def clean_project(*, clean_dist: bool = False) -> list[str]:
    """Remove temporary build artifacts, caches, logs, and local runtime state."""

    removed: list[str] = []
    dir_targets: list[Path] = [
        ROOT / "build",
        ROOT / "suser_unlock.egg-info",
        ROOT / ".ruff_cache",
        ROOT / ".pytest_cache",
        ROOT / ".suser_data",
        ROOT / "acs_requests",
    ]
    if clean_dist:
        dir_targets.append(ROOT / "dist")

    for pycache in ROOT.rglob("__pycache__"):
        if pycache.is_dir():
            dir_targets.append(pycache)

    seen_dirs: set[Path] = set()
    for d in dir_targets:
        if d in seen_dirs or not d.exists():
            continue
        seen_dirs.add(d)
        shutil.rmtree(d, ignore_errors=True)
        removed.append(str(d.relative_to(ROOT)))

    file_patterns = ("*.pyc", "*.pyo", "*.spec", "*.log")
    for pattern in file_patterns:
        for fp in ROOT.rglob(pattern):
            if fp.is_file():
                fp.unlink(missing_ok=True)
                removed.append(str(fp.relative_to(ROOT)))

    for exact_file in (
        ROOT / "suser_unlock.restore.json",
        ROOT / "suser_unlock.restore.json.tmp",
        ROOT / ".DS_Store",
        ROOT / "Thumbs.db",
    ):
        if exact_file.is_file():
            exact_file.unlink(missing_ok=True)
            removed.append(exact_file.name)

    return sorted(set(removed))


def _stage_package_tree(stage_dir: Path) -> None:
    pkg_dst = stage_dir / "suser_unlock"
    pkg_src = ROOT / "suser_unlock"
    shutil.copytree(
        pkg_src,
        pkg_dst,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo"),
    )


def build_zipapp(dist_dir: Path) -> Path:
    """Build the single-file Python 3.10+ universal zipapp archive."""

    out_pyz = dist_dir / "suser-unlock.pyz"
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp) / "app"
        stage.mkdir(parents=True, exist_ok=True)
        _stage_package_tree(stage)
        zipapp.create_archive(
            stage,
            target=out_pyz,
            interpreter="/usr/bin/env python3",
            main="suser_unlock.cli:main",
            compressed=True,
        )
    return out_pyz


def build_wheel_and_sdist(dist_dir: Path) -> list[Path]:
    """Build universal .whl and source .tar.gz when python-build is installed."""

    external_paths = [p for p in sys.path if p and Path(p).resolve() != ROOT]
    if importlib.machinery.PathFinder.find_spec("build", external_paths) is None:
        return []
    env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    subprocess.run(
        [sys.executable, "-B", "-m", "build", "--no-isolation", "--outdir", str(dist_dir), str(ROOT)],
        cwd=tempfile.gettempdir(),
        env=env,
        check=True,
    )
    clean_project(clean_dist=False)
    return sorted(
        list(dist_dir.glob("*.whl")) + list(dist_dir.glob("suser_unlock-*.tar.gz")),
        key=lambda p: p.name,
    )


def _add_bytes_to_tar(tf: tarfile.TarFile, arcname: str, data: bytes, mode: int) -> None:
    info = tarfile.TarInfo(name=arcname)
    info.size = len(data)
    info.mode = mode
    info.mtime = 0
    tf.addfile(info, io.BytesIO(data))


def build_os_bundles(dist_dir: Path, pyz_path: Path, targets: Iterable[str] = VALID_OS_TARGETS) -> list[Path]:
    """Build ready-to-run launcher bundles for the requested OS targets."""

    chosen = [t for t in targets if t in VALID_OS_TARGETS]
    if not chosen:
        return []

    created: list[Path] = []
    common_docs = [
        ("README.md", (ROOT / "README.md").read_bytes()),
        ("DISCLAIMER.md", (ROOT / "DISCLAIMER.md").read_bytes()),
        ("config.example.json", (ROOT / "config.example.json").read_bytes()),
    ]
    for lic_name in ("LICENSE", "LICENSE.txt"):
        lic_path = ROOT / lic_name
        if lic_path.is_file():
            common_docs.insert(1, (lic_name, lic_path.read_bytes()))
            break
    pyz_bytes = pyz_path.read_bytes()

    if "windows" in chosen:
        win_zip = dist_dir / "suser-unlock-windows.zip"
        with zipfile.ZipFile(win_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            prefix = "suser-unlock-windows"
            zf.writestr(f"{prefix}/suser-unlock.pyz", pyz_bytes)
            zf.writestr(f"{prefix}/Baslat.bat", (ROOT / "Baslat.bat").read_bytes())
            for name, raw in common_docs:
                zf.writestr(f"{prefix}/{name}", raw)
        created.append(win_zip)

    if "macos" in chosen:
        mac_tgz = dist_dir / "suser-unlock-macos.tar.gz"
        with tarfile.open(mac_tgz, "w:gz") as tf:
            prefix = "suser-unlock-macos"
            _add_bytes_to_tar(tf, f"{prefix}/suser-unlock.pyz", pyz_bytes, 0o755)
            _add_bytes_to_tar(
                tf,
                f"{prefix}/Baslat-macOS.command",
                _normalize_lf(ROOT / "Baslat-macOS.command"),
                0o755,
            )
            for name, raw in common_docs:
                _add_bytes_to_tar(tf, f"{prefix}/{name}", raw, 0o644)
        created.append(mac_tgz)

    if "linux" in chosen:
        linux_tgz = dist_dir / "suser-unlock-linux.tar.gz"
        with tarfile.open(linux_tgz, "w:gz") as tf:
            prefix = "suser-unlock-linux"
            _add_bytes_to_tar(tf, f"{prefix}/suser-unlock.pyz", pyz_bytes, 0o755)
            _add_bytes_to_tar(
                tf,
                f"{prefix}/baslat-linux.sh",
                _normalize_lf(ROOT / "baslat-linux.sh"),
                0o755,
            )
            for name, raw in common_docs:
                _add_bytes_to_tar(tf, f"{prefix}/{name}", raw, 0o644)
        created.append(linux_tgz)

    return created


def build_native_pyinstaller(dist_dir: Path) -> Path:
    """Build a standalone single-file native executable for the current host OS."""

    if importlib.util.find_spec("PyInstaller") is None:
        raise RuntimeError(
            "PyInstaller kurulu degil. Yerel tek-dosya native binary icin: pip install pyinstaller"
        )
    plat = {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")
    arch = platform.machine().lower() or "x64"
    ext = ".exe" if os.name == "nt" else ""
    name = f"suser-unlock-{plat}-{arch}{ext}"
    sep = ";" if os.name == "nt" else ":"
    cmd = [
        sys.executable,
        "-B",
        "-m",
        "PyInstaller",
        "--onefile",
        "--clean",
        "--noconfirm",
        "--name",
        name.removesuffix(ext) if ext else name,
        "--distpath",
        str(dist_dir),
        "--workpath",
        str(ROOT / "build" / "pyinstaller"),
        "--specpath",
        str(ROOT / "build"),
        "--add-data",
        f"{ROOT / 'suser_unlock' / 'ui'}{sep}suser_unlock/ui",
    ]
    ico_path = ROOT / "suser_unlock" / "ui" / "sansur_net.ico"
    if sys.platform == "win32" and ico_path.is_file():
        cmd.extend(["--icon", str(ico_path)])
    cmd.append(str(ROOT / "run.py"))
    subprocess.run(cmd, cwd=ROOT, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, check=True)
    clean_project(clean_dist=False)
    return dist_dir / name


def write_checksums(dist_dir: Path) -> Path:
    sums_path = dist_dir / "SHA256SUMS.txt"
    lines: list[str] = []
    for path in sorted(dist_dir.iterdir(), key=lambda p: p.name):
        if not path.is_file() or path.name == "SHA256SUMS.txt":
            continue
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        lines.append(f"{digest}  {path.name}")
    sums_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return sums_path


def _parse_os_targets(raw_values: list[str] | None) -> list[str]:
    if not raw_values:
        return list(VALID_OS_TARGETS)
    selected: list[str] = []
    for entry in raw_values:
        for part in entry.split(","):
            val = part.strip().lower()
            if not val:
                continue
            if val == "all":
                return list(VALID_OS_TARGETS)
            if val not in VALID_OS_TARGETS:
                raise SystemExit(
                    f"Gecersiz --os hedefi: {val!r}. Gecerli hedefler: all, windows, macos, linux"
                )
            if val not in selected:
                selected.append(val)
    return selected or list(VALID_OS_TARGETS)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="build.py",
        description="SansurNet sUser Unlock icin Windows, macOS ve Linux paketleme & temizlik araci.",
    )
    parser.add_argument(
        "--os",
        nargs="+",
        default=["all"],
        help="Hedef isletim sistemi paketleri: all, windows, macos, linux (varsayilan: all)",
    )
    parser.add_argument(
        "--native",
        action="store_true",
        help="Mevcut isletim sistemi icin PyInstaller ile tek dosyalik native ikili de uret.",
    )
    parser.add_argument(
        "--no-wheel",
        action="store_true",
        help="Python .whl / kaynak .tar.gz uretimini atla (yalnizca secili OS paketleri ve .pyz).",
    )
    parser.add_argument(
        "--keep-existing",
        action="store_true",
        help="dist/ klasorunu sifirlamadan mevcut dosyalarin uzerine ekle.",
    )
    parser.add_argument(
        "--clean",
        action="store_true",
        help="Yalnizca gecici dosyalari, onbellekleri, loglari ve yerel oturum verilerini temizle.",
    )
    args = parser.parse_args(argv)

    cleaned = clean_project(clean_dist=False)
    if args.clean:
        if cleaned:
            print(f"Temizlendi ({len(cleaned)} oge): " + ", ".join(cleaned))
        else:
            print("Proje zaten temiz; kaldirilacak gecici dosya yok.")
        return 0

    targets = _parse_os_targets(args.os)
    dist_dir = ROOT / "dist"
    if dist_dir.exists() and not args.keep_existing:
        shutil.rmtree(dist_dir)
    dist_dir.mkdir(parents=True, exist_ok=True)

    pyz = build_zipapp(dist_dir)
    print(f"Built universal zipapp: {pyz}")

    if not args.no_wheel and set(targets) == set(VALID_OS_TARGETS):
        pkgs = build_wheel_and_sdist(dist_dir)
        for p in pkgs:
            print(f"Built Python package: {p}")

    bundles = build_os_bundles(dist_dir, pyz, targets=targets)
    for b in bundles:
        print(f"Built OS bundle     : {b}")

    if args.native:
        host_target = {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")
        if host_target not in targets:
            print(
                f"Not: PyInstaller yalnizca mevcut ana sistem ({host_target}) icin native ikili uretebilir; atlandi."
            )
        else:
            native = build_native_pyinstaller(dist_dir)
            print(f"Built native binary : {native}")

    sums = write_checksums(dist_dir)
    print(f"Wrote checksums     : {sums}")
    clean_project(clean_dist=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
