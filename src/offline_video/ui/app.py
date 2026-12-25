from __future__ import annotations

import ctypes
import locale
import os
from pathlib import Path
import subprocess
import sys
import traceback

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from offline_video import config
from offline_video.core.library_service import LibraryService
from offline_video.media.dll_loader import ensure_libmpv_loaded
from offline_video.ui import theme
from offline_video.ui.main_window import MainWindow


def _set_windows_app_user_model_id() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(config.APP_USER_MODEL_ID)
    except Exception:
        pass


def _ensure_frozen_windows_shortcuts(service: LibraryService) -> None:
    """Create or refresh Desktop and Start Menu shortcuts on launch of a packaged Windows build."""
    if sys.platform != "win32" or not getattr(sys, "frozen", False):
        return
    try:
        exe_path = Path(sys.executable).resolve()
        desktop_lnk = Path(os.path.expanduser("~")) / "Desktop" / "OfflineVideo.lnk"
        if (
            str(service.get_setting("frozen_shortcuts_exe", "") or "") == str(exe_path)
            and desktop_lnk.exists()
        ):
            return
        ico_path = config.LOGO_DIR / "app_icon.ico"
        icon_ref = str(ico_path) if ico_path.exists() else str(exe_path)
        work_dir = str(exe_path.parent)
        ps_script = (
            "$ws = New-Object -ComObject WScript.Shell; "
            "$targets = @([Environment]::GetFolderPath('Desktop'), "
            "(Join-Path $env:APPDATA 'Microsoft\\Windows\\Start Menu\\Programs')); "
            "foreach ($dir in $targets) { "
            "  if ($dir -and (Test-Path $dir)) { "
            "    $lnk = $ws.CreateShortcut((Join-Path $dir 'OfflineVideo.lnk')); "
            f"    $lnk.TargetPath = '{str(exe_path).replace(chr(39), chr(39)*2)}'; "
            f"    $lnk.WorkingDirectory = '{work_dir.replace(chr(39), chr(39)*2)}'; "
            f"    $lnk.IconLocation = '{icon_ref.replace(chr(39), chr(39)*2)}'; "
            "    $lnk.Description = 'OfflineVideo'; "
            "    $lnk.Save() "
            "  } "
            "}"
        )
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=10,
            creationflags=creationflags,
            check=False,
        )
        service.set_setting("frozen_shortcuts_created", True)
        service.set_setting("frozen_shortcuts_exe", str(exe_path))
    except Exception:
        pass


def main(argv: list[str] | None = None) -> int:
    args = list(argv) if argv is not None else sys.argv[1:]
    smoke_flags = {"--headless-smoke", "--smoke-test"}
    is_smoke = any(flag in args for flag in smoke_flags)
    strict_smoke = "--smoke-test" in args

    if strict_smoke and "QT_QPA_PLATFORM" not in os.environ:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"

    _set_windows_app_user_model_id()

    try:
        if strict_smoke:
            mpv_mod = ensure_libmpv_loaded()
            probe_player = mpv_mod.MPV(vo="null", ao="null", load_scripts=False, ytdl=False)
            probe_player.terminate()

        QApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )
        qt_args = sys.argv[:1] + [a for a in args if a not in smoke_flags]
        app = QApplication(qt_args)
        if sys.platform != "win32":
            try:
                locale.setlocale(locale.LC_NUMERIC, "C")
            except locale.Error:
                pass
        app.setApplicationName("OfflineVideo")
        app.setApplicationDisplayName("OfflineVideo")
        app.setStyleSheet(theme.build_app_stylesheet())

        ico_path = config.LOGO_DIR / "app_icon.ico"
        png_path = config.LOGO_DIR / "app_icon.png"
        if ico_path.exists() and sys.platform == "win32":
            app.setWindowIcon(QIcon(str(ico_path)))
        elif png_path.exists():
            app.setWindowIcon(QIcon(str(png_path)))

        service = LibraryService()
        if not is_smoke:
            _ensure_frozen_windows_shortcuts(service)

        window = MainWindow(library_service=service, headless=is_smoke)

        if strict_smoke:
            window.show()
            app.processEvents()

            def _finish_smoke() -> None:
                window.close()
                app.quit()

            QTimer.singleShot(800, _finish_smoke)
            return int(app.exec())

        if is_smoke:
            window.show()
            app.processEvents()
            window.close()
            return 0

        window.show()
        return int(app.exec())
    except Exception:
        if strict_smoke:
            traceback.print_exc(file=sys.stderr)
            return 1
        raise
