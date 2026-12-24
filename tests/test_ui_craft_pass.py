from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QApplication

from offline_video.core.library_service import LibraryService
from offline_video.core.models import ProbeResult
from offline_video.ui.main_window import MainWindow


def _seed_videos(svc: LibraryService, tmp_path: Path, count: int = 8) -> None:
    for i in range(1, count + 1):
        p = tmp_path / f"Movie_{i:02d}.mp4"
        p.write_bytes(b"00")
        svc.add_file(
            p,
            probe_result=ProbeResult(
                duration_sec=5400.0 + i * 60.0,
                file_size_bytes=1024,
                container="mp4",
                width=1920,
                height=1080,
                video_codec="h264",
            ),
        )


def test_home_recently_added_responsive_columns_1024_1280_1920(qapp: QApplication, tmp_path: Path) -> None:
    svc = LibraryService(tmp_path / "data")
    _seed_videos(svc, tmp_path, count=8)

    win = MainWindow(svc, headless=True)
    try:
        win.show()
        qapp.processEvents()

        expected = {
            1024: 2,
            1280: 3,
            1920: 6,
        }
        for width, want_cols in expected.items():
            win.resize(width, 820)
            qapp.processEvents()
            cols = win.home_view.compute_recent_columns()
            assert cols == want_cols, f"width={width}: expected {want_cols} columns, got {cols}"
            assert win.home_view._recent_cols == want_cols
            grid = win.home_view._recent_grid
            assert grid is not None
            occupied_cols = {
                grid.getItemPosition(grid.indexOf(card))[1]
                for card in win.home_view._recent_cards
            }
            assert max(occupied_cols) == want_cols - 1
    finally:
        win.close()
        if hasattr(svc, "db") and hasattr(svc.db, "close"):
            svc.db.close()


def test_top_bar_stretch_keeps_add_files_button_compact(qapp: QApplication, tmp_path: Path) -> None:
    svc = LibraryService(tmp_path / "data")
    win = MainWindow(svc, headless=True)
    try:
        win.resize(1280, 780)
        win.show()
        qapp.processEvents()

        btn_w = win._add_files_btn.width()
        gap = win._add_files_btn.geometry().left() - win._search_edit.geometry().right()
        assert btn_w < 240, f"Add Files button should stay compact, got width={btn_w}"
        assert gap > 200, f"Expected stretch gap between search and Add Files, got gap={gap}"
    finally:
        win.close()
        if hasattr(svc, "db") and hasattr(svc.db, "close"):
            svc.db.close()

