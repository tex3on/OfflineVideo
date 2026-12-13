"""Cross-platform libmpv discovery (Windows DLL & macOS dylib) and safe import of python-mpv."""

from __future__ import annotations

import ctypes.util
import os
import sys
import threading
from pathlib import Path
from typing import Any

from offline_video import config

_LOAD_LOCK = threading.Lock()
_DLL_DIR_HANDLES: list[Any] = []
_ADDED_PATHS: set[str] = set()
_MPV_MODULE: Any | None = None


def _resolve_bin_dir() -> Path:
    env_bin = os.environ.get("OFFLINEVIDEO_BIN_DIR")
    if env_bin:
        return Path(env_bin).resolve()
    return Path(config.BIN_DIR).resolve()


def _candidate_win_dirs() -> list[Path]:
    dirs = [_resolve_bin_dir()]
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            dirs.append(Path(meipass).resolve())
        dirs.append(Path(sys.executable).resolve().parent)
    out: list[Path] = []
    seen: set[str] = set()
    for d in dirs:
        key = os.path.normcase(str(d))
        if key not in seen:
            seen.add(key)
            out.append(d)
    return out


def _configure_windows_dll_paths() -> Path:
    cand_dirs = _candidate_win_dirs()
    primary = cand_dirs[0]

    current_path = os.environ.get("PATH", "")
    path_parts = [p for p in current_path.split(os.pathsep) if p]
    prepend_strs = [str(d) for d in cand_dirs if d.is_dir()]
    if not prepend_strs:
        prepend_strs = [str(primary)]
    prepend_norm = {os.path.normcase(s) for s in prepend_strs}
    filtered_parts = [p for p in path_parts if os.path.normcase(p) not in prepend_norm]
    os.environ["PATH"] = os.pathsep.join([*prepend_strs, *filtered_parts])

    if hasattr(os, "add_dll_directory"):
        for d in cand_dirs:
            if d.is_dir():
                norm_target = os.path.normcase(str(d))
                if norm_target not in _ADDED_PATHS:
                    handle = os.add_dll_directory(str(d))
                    _DLL_DIR_HANDLES.append(handle)
                    _ADDED_PATHS.add(norm_target)

    return primary


def _find_macos_libmpv() -> Path | None:
    search_dirs: list[Path] = [_resolve_bin_dir()]
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        search_dirs.append(Path(meipass).resolve())
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        search_dirs.append(exe_dir)
        search_dirs.append(exe_dir.parent / "Frameworks")
    search_dirs.extend([Path("/opt/homebrew/lib"), Path("/opt/local/lib"), Path("/usr/local/lib")])

    names = ("libmpv.2.dylib", "libmpv.dylib", "libmpv.1.dylib")
    for directory in search_dirs:
        for fname in names:
            candidate = directory / fname
            if candidate.is_file():
                return candidate.resolve()
    return None


def ensure_libmpv_loaded() -> Any:
    """Prepare platform library search paths for libmpv and import python-mpv."""
    global _MPV_MODULE
    with _LOAD_LOCK:
        if _MPV_MODULE is not None:
            return _MPV_MODULE

        if sys.platform == "win32":
            bin_dir = _configure_windows_dll_paths()
            try:
                import mpv  # type: ignore[import-untyped]
            except OSError as exc:
                dll_path = bin_dir / "libmpv-2.dll"
                hint = (
                    f"Expected libmpv-2.dll at '{dll_path}'."
                    if not dll_path.exists()
                    else f"Found '{dll_path}', but loading failed."
                )
                raise OSError(f"Failed to load libmpv via python-mpv. {hint} Original error: {exc}") from exc
            _MPV_MODULE = mpv
            return _MPV_MODULE

        if sys.platform == "darwin":
            dylib_path = _find_macos_libmpv()
            orig_find_lib = ctypes.util.find_library
            if dylib_path is not None:
                dylib_str = str(dylib_path)

                def _patched_find_library(name: str) -> str | None:
                    if name in ("mpv", "libmpv"):
                        return dylib_str
                    return orig_find_lib(name)

                ctypes.util.find_library = _patched_find_library  # type: ignore[assignment]
            try:
                import mpv  # type: ignore[import-untyped]
            except OSError as exc:
                hint = (
                    "Install mpv via Homebrew ('brew install mpv') or run the packaged OfflineVideo.app."
                    if dylib_path is None
                    else f"Found '{dylib_path}', but loading failed."
                )
                raise OSError(f"Failed to load libmpv on macOS. {hint} Original error: {exc}") from exc
            finally:
                ctypes.util.find_library = orig_find_lib  # type: ignore[assignment]
            _MPV_MODULE = mpv
            return _MPV_MODULE

        try:
            import mpv  # type: ignore[import-untyped]
        except OSError as exc:
            raise OSError(
                f"Failed to load libmpv. Install your system libmpv package. Original error: {exc}"
            ) from exc
        _MPV_MODULE = mpv
        return _MPV_MODULE
