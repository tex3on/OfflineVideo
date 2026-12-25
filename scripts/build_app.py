"""Cross-platform PyInstaller bundler for OfflineVideo (Windows .zip & macOS Intel/AppleSilicon .dmg)."""

from __future__ import annotations

import os
from pathlib import Path
import platform
import plistlib
import shutil
import subprocess
import sys
import zipfile

ROOT_DIR = Path(__file__).resolve().parents[1]
DIST_DIR = ROOT_DIR / "dist"
BUILD_DIR = ROOT_DIR / "build"
ASSETS_DIR = ROOT_DIR / "assets"
LOGO_DIR = ASSETS_DIR / "logo"


def _ensure_icns() -> Path:
    icns_path = LOGO_DIR / "app_icon.icns"
    if icns_path.exists() and icns_path.stat().st_size > 0:
        return icns_path
    from PIL import Image

    png_src = LOGO_DIR / "app_icon.png"
    img = Image.open(png_src).convert("RGBA")
    if img.size != (1024, 1024):
        img = img.resize((1024, 1024), Image.Resampling.LANCZOS)
    img.save(icns_path, format="ICNS")
    return icns_path


def _find_macos_dylib() -> Path:
    candidates = [
        ROOT_DIR / "bin" / "libmpv.2.dylib",
        Path("/opt/local/lib/libmpv.2.dylib"),
        Path("/opt/local/lib/libmpv.dylib"),
        Path("/usr/local/lib/libmpv.2.dylib"),
        Path("/usr/local/lib/libmpv.dylib"),
        Path("/opt/homebrew/lib/libmpv.2.dylib"),
        Path("/opt/homebrew/lib/libmpv.dylib"),
    ]
    try:
        prefix = subprocess.check_output(["brew", "--prefix", "mpv"], text=True).strip()
        if prefix:
            candidates.insert(1, Path(prefix) / "lib" / "libmpv.2.dylib")
            candidates.insert(2, Path(prefix) / "lib" / "libmpv.dylib")
    except Exception:
        pass

    for path in candidates:
        if path.exists():
            return path.resolve()
    raise FileNotFoundError("Could not locate libmpv.2.dylib. Run 'brew install mpv' first.")


def _patch_macos_retina_plist(app_bundle: Path) -> None:
    """Ensure Retina HiDPI rendering and clean bundle metadata on Intel & Apple Silicon Macs."""
    plist_path = app_bundle / "Contents" / "Info.plist"
    if not plist_path.is_file():
        return
    with plist_path.open("rb") as fp:
        info = plistlib.load(fp)
    info["NSHighResolutionCapable"] = True
    info["NSPrincipalClass"] = "NSApplication"
    info["CFBundleDisplayName"] = "OfflineVideo"
    info["CFBundleShortVersionString"] = "1.2.1"
    info["LSMinimumSystemVersion"] = "11.0"
    with plist_path.open("wb") as fp:
        plistlib.dump(info, fp)


def _zip_directory(src_dir: Path, out_zip: Path) -> None:
    if out_zip.exists():
        out_zip.unlink()
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file_path in sorted(src_dir.rglob("*")):
            if file_path.is_file():
                arcname = Path("OfflineVideo") / file_path.relative_to(src_dir)
                zf.write(file_path, arcname.as_posix())


def build() -> int:
    for d in (DIST_DIR, BUILD_DIR):
        if d.exists():
            shutil.rmtree(d)

    sep = ";" if sys.platform == "win32" else ":"
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--windowed",
        "--name",
        "OfflineVideo",
        "--paths",
        str(ROOT_DIR / "src"),
        "--add-data",
        f"{ASSETS_DIR}{sep}assets",
        "--collect-binaries",
        "imageio_ffmpeg",
        "--copy-metadata",
        "imageio_ffmpeg",
        "--hidden-import",
        "mpv",
        "--hidden-import",
        "bs4",
        "--hidden-import",
        "lxml.etree",
        "--exclude-module",
        "PIL",
    ]

    if sys.platform == "win32":
        dll_path = ROOT_DIR / "bin" / "libmpv-2.dll"
        if not dll_path.is_file():
            raise FileNotFoundError(f"Missing {dll_path}. Run scripts/fetch_libmpv.ps1 first.")
        cmd.extend(
            [
                "--icon",
                str(LOGO_DIR / "app_icon.ico"),
                "--add-binary",
                f"{dll_path}{sep}.",
            ]
        )
    elif sys.platform == "darwin":
        icns_path = _ensure_icns()
        dylib_path = _find_macos_dylib()
        cmd.extend(
            [
                "--icon",
                str(icns_path),
                "--osx-bundle-identifier",
                "com.offlinevideo.app",
                "--add-binary",
                f"{dylib_path}{sep}.",
            ]
        )

    cmd.append(str(ROOT_DIR / "OfflineVideo.pyw"))
    print("Running PyInstaller:", " ".join(cmd))
    subprocess.run(cmd, cwd=str(ROOT_DIR), check=True)

    if sys.platform == "win32":
        app_dir = DIST_DIR / "OfflineVideo"
        out_zip = DIST_DIR / "OfflineVideo-Windows-x64.zip"
        _zip_directory(app_dir, out_zip)
        print(f"Packaged Windows archive: {out_zip} ({out_zip.stat().st_size / (1024 * 1024):.1f} MB)")
    elif sys.platform == "darwin":
        app_bundle = DIST_DIR / "OfflineVideo.app"
        if not app_bundle.is_dir():
            raise FileNotFoundError(f"Expected bundle {app_bundle} was not created.")
        _patch_macos_retina_plist(app_bundle)
        frameworks_dir = app_bundle / "Contents" / "Frameworks"
        if frameworks_dir.is_dir():
            for dst_dep in frameworks_dir.rglob("*.dylib"):
                src_dep = dylib_path.parent / dst_dep.name
                if src_dep.is_file() and src_dep.resolve() != dst_dep.resolve():
                    try:
                        dst_dep.chmod(0o755)
                        shutil.copy2(src_dep, dst_dep)
                    except OSError:
                        pass
        subprocess.run(["codesign", "--force", "--deep", "--sign", "-", str(app_bundle)], check=True)

        dmg_stage = BUILD_DIR / "dmg_stage"
        if dmg_stage.exists():
            shutil.rmtree(dmg_stage)
        dmg_stage.mkdir(parents=True, exist_ok=True)
        shutil.copytree(app_bundle, dmg_stage / "OfflineVideo.app", symlinks=True)
        os.symlink("/Applications", dmg_stage / "Applications")

        arch = platform.machine().lower()
        arch_tag = "Intel-x64" if arch in ("x86_64", "amd64", "i386") else "AppleSilicon"
        out_dmg = DIST_DIR / f"OfflineVideo-macOS-{arch_tag}.dmg"
        if out_dmg.exists():
            out_dmg.unlink()
        subprocess.run(
            [
                "hdiutil",
                "create",
                "-volname",
                "OfflineVideo",
                "-srcfolder",
                str(dmg_stage),
                "-ov",
                "-format",
                "UDZO",
                str(out_dmg),
            ],
            check=True,
        )
        print(f"Packaged macOS disk image: {out_dmg} ({out_dmg.stat().st_size / (1024 * 1024):.1f} MB)")

    return 0


if __name__ == "__main__":
    raise SystemExit(build())
