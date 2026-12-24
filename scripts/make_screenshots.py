"""Generate clean fictional-library product screenshots in docs/screenshots/ (zero copyrighted media)."""

from __future__ import annotations

from pathlib import Path
import os
import sys
import tempfile
import time

os.environ.pop("QT_QPA_PLATFORM", None)

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR / "src") not in sys.path:
    sys.path.insert(0, str(ROOT_DIR / "src"))

from PySide6.QtCore import QCoreApplication, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from offline_video import config
from offline_video.core.library_service import LibraryService
from offline_video.core.models import AudioTrackInfo, EmbeddedSubInfo, ProbeResult, SubtitleCandidate
from offline_video.ui import animations, theme
from offline_video.ui.about_dialog import AboutDialog
from offline_video.ui.main_window import MainWindow


def _pump(ms: int = 240) -> None:
    deadline = time.monotonic() + (ms / 1000.0)
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        time.sleep(0.015)
    QCoreApplication.processEvents()


def _is_player_window_active(win: MainWindow) -> bool:
    active_win = QApplication.activeWindow()
    return bool(
        win.isActiveWindow()
        or (
            active_win is not None
            and (
                active_win is win
                or active_win.parent() is win
                or getattr(active_win, "_owner", None) is win
            )
        )
    )


def bring_player_to_front_and_verify_active(win: MainWindow, timeout_ms: int = 3000) -> bool:
    """Bring the player window to the foreground and verify it is active before capture."""
    win.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, False)
    win.setWindowState(
        (win.windowState() & ~Qt.WindowState.WindowMinimized)
        | Qt.WindowState.WindowActive
    )
    if not win.isVisible():
        win.show()
    win.raise_()
    win.activateWindow()

    if sys.platform == "win32":
        try:
            import ctypes

            user32 = ctypes.windll.user32
            hwnd = int(win.winId())
            sw_restore = 9
            hwnd_topmost = -1
            swp_flags = 0x0002 | 0x0001 | 0x0040  # SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW
            user32.ShowWindow(hwnd, sw_restore)
            user32.SetWindowPos(hwnd, hwnd_topmost, 0, 0, 0, 0, swp_flags)
            user32.BringWindowToTop(hwnd)
            user32.SetForegroundWindow(hwnd)
        except Exception:
            pass

    QTest.qWaitForWindowActive(win, timeout_ms)
    _pump(120)

    if not _is_player_window_active(win):
        raise RuntimeError(
            "Player window is not active in the foreground before screenshot capture "
            f"(isActiveWindow={win.isActiveWindow()}, activeWindow={QApplication.activeWindow()!r})."
        )
    return True


def _clear_topmost(win: MainWindow) -> None:
    if sys.platform == "win32":
        try:
            import ctypes

            hwnd_notopmost = -2
            swp_flags = 0x0002 | 0x0001 | 0x0010  # SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
            ctypes.windll.user32.SetWindowPos(int(win.winId()), hwnd_notopmost, 0, 0, 0, 0, swp_flags)
        except Exception:
            pass


def _make_procedural_poster(out_jpg: Path, c1: str, c2: str, accent: str, tag: str) -> str:
    w, h = 640, 360
    img = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    grad = QLinearGradient(0, 0, w, h)
    grad.setColorAt(0.0, QColor(c1))
    grad.setColorAt(1.0, QColor(c2))
    p.fillRect(0, 0, w, h, grad)

    glow = QRadialGradient(QPointF(w * 0.72, h * 0.34), 240.0)
    ac = QColor(accent)
    ac.setAlpha(95)
    glow.setColorAt(0.0, ac)
    ac0 = QColor(accent)
    ac0.setAlpha(0)
    glow.setColorAt(1.0, ac0)
    p.fillRect(0, 0, w, h, glow)

    # Minimal architectural horizon lines
    p.setPen(QPen(QColor(255, 255, 255, 28), 1.5))
    p.drawLine(0, int(h * 0.68), w, int(h * 0.68))
    path = QPainterPath()
    path.moveTo(0, h * 0.68)
    path.cubicTo(w * 0.28, h * 0.46, w * 0.56, h * 0.58, w, h * 0.42)
    p.setPen(QPen(QColor(accent), 2.0))
    p.drawPath(path)

    p.setFont(QFont("Segoe UI", 11, QFont.Weight.DemiBold))
    p.setPen(QColor(242, 240, 236, 190))
    p.drawText(QRectF(20, h - 38, w - 40, 24), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, tag)
    p.end()

    out_jpg.parent.mkdir(parents=True, exist_ok=True)
    img.save(str(out_jpg), "JPG", 92)
    return str(out_jpg)


def main() -> int:
    animations.set_reduced_motion(True)
    app = QApplication(sys.argv)
    app.setStyleSheet(theme.build_app_stylesheet())

    shots_dir = ROOT_DIR / "docs" / "screenshots"
    shots_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        thumbs_dir = td_path / "thumbnails"
        media_dir = td_path / "media"
        media_dir.mkdir(parents=True, exist_ok=True)

        svc = LibraryService(data_dir=td_path)
        svc.set_setting("reduced_motion", True)
        svc.set_setting("ui_language", "en")

        demo_specs = [
            ("Night Harbor 1-1.mp4", 3120.0, 1480.0, False, True, "#18222F", "#10141B", "#E2A84B", "NIGHT HARBOR  /  S01E01"),
            ("Night Harbor 1-2.mp4", 3045.0, 0.0, False, False, "#1C2430", "#11151C", "#D89A3C", "NIGHT HARBOR  /  S01E02"),
            ("Night Harbor 1-3.mp4", 3190.0, 0.0, False, False, "#16202B", "#0F1319", "#C88B32", "NIGHT HARBOR  /  S01E03"),
            ("Northern Lights.mkv", 7340.0, 4120.0, False, True, "#172726", "#101618", "#4EA874", "NORTHERN LIGHTS  /  4K HDR"),
            ("Glass Horizon.mp4", 6480.0, 6480.0, True, False, "#251E24", "#131317", "#E2A84B", "GLASS HORIZON  /  FEATURE"),
            ("Solstice Archive.mkv", 5920.0, 920.0, False, False, "#23201B", "#121316", "#D99B38", "SOLSTICE ARCHIVE  /  DIRECTOR CUT"),
        ]

        items = []
        for idx, (fname, dur, pos, done, fav, c1, c2, acc, tag) in enumerate(demo_specs, start=1):
            fpath = media_dir / fname
            fpath.write_bytes(b"0" * (2_400_000 + idx * 150_000))
            t_jpg = _make_procedural_poster(thumbs_dir / f"demo_{idx}.jpg", c1, c2, acc, tag)
            probe = ProbeResult(
                duration_sec=dur,
                file_size_bytes=fpath.stat().st_size,
                container=fpath.suffix.lstrip("."),
                video_codec="hevc" if fpath.suffix == ".mkv" else "h264",
                width=3840 if fpath.suffix == ".mkv" else 1920,
                height=2160 if fpath.suffix == ".mkv" else 1080,
                fps=23.976,
                audio_tracks=[AudioTrackInfo(id=1, lang="en", title="Original 5.1", codec="eac3", channels=6)],
                embedded_subs=[EmbeddedSubInfo(id=1, lang="en", title="English SDH", codec="subrip")],
            )
            it = svc.add_file(fpath, probe_result=probe, thumbnail_path=t_jpg)
            svc.update_playback_state(it.id, position_sec=pos, is_completed=done, touch_watched=(pos > 0 or done))
            if fav:
                svc.set_favorite(it.id, True)
            if pos > 0 and hasattr(svc, "record_watch_progress"):
                svc.record_watch_progress(it.id, pos, min(pos, 1800.0))
            items.append(svc.get_video(it.id) or it)

        ep1 = items[0]
        sub_file = td_path / "subtitles" / str(ep1.id) / "en_night_harbor_s01e01.srt"
        sub_file.parent.mkdir(parents=True, exist_ok=True)
        sub_file.write_text("1\n00:00:02,000 --> 00:00:05,000\nHarbor control, approach vector confirmed.\n", encoding="utf-8")
        saved_sub = svc.add_local_subtitle(
            ep1.id,
            language_code="en",
            language_label="English",
            title="Night.Harbor.S01E01.1080p.WEB-DL.en.srt",
            file_path=sub_file,
            source_provider="opensubtitles",
        )
        svc.update_playback_state(ep1.id, selected_subtitle_key=f"ext:{saved_sub.id}")
        svc.add_bookmark(ep1.id, 412.0, label="Opening Harbor Sequence")
        svc.add_bookmark(ep1.id, 1480.0, label="Lighthouse Signal")
        svc.set_rating_and_note(ep1.id, rating=5, note="Atmospheric coastal mystery with crisp 5.1 dialogue mix.")
        col = svc.create_collection("Weekend Cinema")
        svc.add_to_collection(col.id, items[3].id)
        svc.add_to_collection(col.id, items[4].id)
        svc.add_to_queue(items[1].id)
        svc.add_to_queue(items[3].id)

        win = MainWindow(svc, headless=True)
        win.player_view.engine.load = lambda *a, **kw: True
        win.resize(1280, 780)
        win.set_ui_language("en")
        win.show()
        _pump(260)

        # 01 Home
        win._select_nav_section("home")
        _pump(260)
        win.grab().save(str(shots_dir / "01_home.png"))

        # 02 Saved Files Library
        win._select_nav_section("library")
        _pump(260)
        win.grab().save(str(shots_dir / "02_library.png"))

        # 03 Info View & Subtitle Assistant
        mock_cands = [
            SubtitleCandidate(
                provider="opensubtitles",
                language_code="en",
                language_label="English",
                title='"Night Harbor" Pilot',
                download_url="https://example.invalid/nh_s01e01_best.srt",
                file_format="srt",
                release_info="Night.Harbor.S01E01.1080p.WEB-DL.H264",
                matched_season=1,
                matched_episode=1,
                confidence_score=96.0,
                is_best_match=True,
                match_reasons=["Exact File Hash", "S01E01", "23.976 fps"],
            ),
            SubtitleCandidate(
                provider="gestdown",
                language_code="en",
                language_label="English",
                title="Night Harbor S01E01",
                download_url="https://example.invalid/nh_s01e01_alt.srt",
                file_format="srt",
                release_info="WEB-DL.x264",
                matched_season=1,
                matched_episode=1,
                confidence_score=74.0,
                is_best_match=False,
                match_reasons=["S01E01"],
            ),
        ]
        win.open_info(ep1.id)
        _pump(240)
        win.info_view.panel._on_search_completed(mock_cands, [("tt0000001", "1", "Night Harbor", "tvSeries", 2024)])
        _pump(200)
        win.grab().save(str(shots_dir / "03_info_tab.png"))

        # 04 Player HUD + InfoDrawer
        win.player_view.video_surface.setStyleSheet(
            "QWidget#VideoSurface { background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #151D28, stop:0.6 #0E1218, stop:1 #1E1A14); }"
        )
        win.open_player(ep1.id)
        _pump(200)
        bring_player_to_front_and_verify_active(win)
        win.player_view._on_duration_changed(3120.0)
        win.player_view._on_position_changed(1480.0)
        win.player_view.wake_hud()
        win.player_view.open_info_drawer()
        win.player_view.info_drawer.panel._on_search_completed(mock_cands, [])
        win.player_view.sync_overlays()
        win.player_view.top_hud.raise_()
        win.player_view.bottom_hud.raise_()
        win.player_view.info_drawer.raise_()
        _pump(260)
        if not _is_player_window_active(win):
            bring_player_to_front_and_verify_active(win)
            win.player_view.wake_hud()
            win.player_view.sync_overlays()
            win.player_view.top_hud.raise_()
            win.player_view.bottom_hud.raise_()
            win.player_view.info_drawer.raise_()
            _pump(160)
        if not _is_player_window_active(win):
            raise RuntimeError("Player window lost active focus before capturing 04_player_hud_subtitles.png")
        screen = win.screen()
        if screen is not None:
            geo = win.geometry()
            shot_pm = screen.grabWindow(0, geo.x(), geo.y(), geo.width(), geo.height())
            shot_pm.save(str(shots_dir / "04_player_hud_subtitles.png"))
        else:
            win.grab().save(str(shots_dir / "04_player_hud_subtitles.png"))
        _clear_topmost(win)
        win.player_view.leave_player()
        _pump(180)

        # 05 Profile & Watch History
        win._select_nav_section("profile")
        _pump(240)
        win.grab().save(str(shots_dir / "05_profile_history.png"))

        # 06 About & Shortcuts Dialog
        dlg = AboutDialog(
            logo_dir=config.LOGO_DIR,
            reduced_motion=True,
            parent=win,
        )
        dlg.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        dlg.show()
        _pump(200)
        dlg.grab().save(str(shots_dir / "06_about_logo.png"))
        dlg.close()

        win.close()
        _pump(100)

    print("Generated all 6 screenshots in", shots_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
