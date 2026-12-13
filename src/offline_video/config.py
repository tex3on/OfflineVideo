"""Application paths and constants for OfflineVideo (source & frozen bundle support)."""

from __future__ import annotations

import os
import sys
from pathlib import Path

IS_FROZEN: bool = bool(getattr(sys, "frozen", False))


def _default_base_dir() -> Path:
    if "OFFLINEVIDEO_BASE_DIR" in os.environ:
        return Path(os.environ["OFFLINEVIDEO_BASE_DIR"]).resolve()
    if IS_FROZEN:
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass).resolve()
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def _default_user_data_dir(base_dir: Path) -> Path:
    if "OFFLINEVIDEO_DATA_DIR" in os.environ:
        return Path(os.environ["OFFLINEVIDEO_DATA_DIR"]).resolve()
    if not IS_FROZEN:
        return (base_dir / "data").resolve()
    if sys.platform == "darwin":
        return (Path.home() / "Library" / "Application Support" / "OfflineVideo").resolve()
    if sys.platform == "win32":
        local_app = os.environ.get("LOCALAPPDATA")
        root = Path(local_app) if local_app else (Path.home() / "AppData" / "Local")
        return (root / "OfflineVideo").resolve()
    xdg = os.environ.get("XDG_DATA_HOME")
    root = Path(xdg) if xdg else (Path.home() / ".local" / "share")
    return (root / "OfflineVideo").resolve()


def _default_bin_dir(base_dir: Path) -> Path:
    if "OFFLINEVIDEO_BIN_DIR" in os.environ:
        return Path(os.environ["OFFLINEVIDEO_BIN_DIR"]).resolve()
    if IS_FROZEN:
        exe_dir = Path(sys.executable).resolve().parent
        for candidate in (base_dir, exe_dir, exe_dir.parent / "Frameworks"):
            if (candidate / "libmpv-2.dll").exists() or (candidate / "libmpv.2.dylib").exists():
                return candidate.resolve()
        return base_dir
    return (base_dir / "bin").resolve()


BASE_DIR: Path = _default_base_dir()
SRC_DIR: Path = BASE_DIR / "src"
DATA_DIR: Path = _default_user_data_dir(BASE_DIR)

DB_PATH: Path = DATA_DIR / "library.db"
SUBTITLES_DIR: Path = DATA_DIR / "subtitles"
THUMBNAILS_DIR: Path = DATA_DIR / "thumbnails"
SCREENSHOTS_DIR: Path = DATA_DIR / "screenshots"

BIN_DIR: Path = _default_bin_dir(BASE_DIR)
ASSETS_DIR: Path = BASE_DIR / "assets"
LOGO_DIR: Path = ASSETS_DIR / "logo"

SUPPORTED_VIDEO_EXTS: tuple[str, ...] = (
    ".mp4",
    ".mkv",
    ".avi",
    ".mov",
    ".webm",
    ".m4v",
    ".ts",
    ".wmv",
    ".flv",
)

SUPPORTED_SUBTITLE_EXTS: tuple[str, ...] = (
    ".srt",
    ".ass",
    ".ssa",
    ".vtt",
)

APP_USER_MODEL_ID: str = "OfflineVideo.Desktop.1"


def ensure_data_dirs(data_dir: Path | None = None) -> Path:
    """Create data, subtitles, thumbnails, and screenshots directories if missing."""
    target = Path(data_dir).resolve() if data_dir is not None else DATA_DIR
    target.mkdir(parents=True, exist_ok=True)
    (target / "subtitles").mkdir(parents=True, exist_ok=True)
    (target / "thumbnails").mkdir(parents=True, exist_ok=True)
    (target / "screenshots").mkdir(parents=True, exist_ok=True)
    return target
