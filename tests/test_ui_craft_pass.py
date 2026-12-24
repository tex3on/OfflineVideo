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


def test_undo_toast_6s_deferred_deletions(qapp: QApplication, tmp_path: Path) -> None:
    svc = LibraryService(tmp_path / "data")
    _seed_videos(svc, tmp_path, count=3)
    vids = svc.list_videos()
    v1, v2, v3 = vids[0], vids[1], vids[2]

    sub_dir = svc.data_dir / "subtitles" / str(v1.id)
    sub_dir.mkdir(parents=True, exist_ok=True)
    sub1_file = sub_dir / "ep1_en.srt"
    sub1_file.write_text("1\n00:00:01,000 --> 00:00:03,000\nHello.\n", encoding="utf-8")
    sub1 = svc.add_local_subtitle(
        v1.id,
        language_code="en",
        language_label="English",
        title="ep1_en",
        file_path=sub1_file,
        source_provider="local_file",
    )

    sub2_dir = svc.data_dir / "subtitles" / str(v2.id)
    sub2_dir.mkdir(parents=True, exist_ok=True)
    sub2_file = sub2_dir / "ep2_en.srt"
    sub2_file.write_text("1\n00:00:01,000 --> 00:00:03,000\nWorld.\n", encoding="utf-8")
    svc.add_local_subtitle(
        v2.id,
        language_code="en",
        language_label="English",
        title="ep2_en",
        file_path=sub2_file,
        source_provider="local_file",
    )

    bm = svc.add_bookmark(v1.id, 120.0, label="Intro")
    svc.add_to_queue(v1.id)
    svc.add_to_queue(v3.id)

    win = MainWindow(svc, headless=True)
    try:
        win.show()
        qapp.processEvents()

        # 1. Local subtitle removal: file stays on disk during 6s window, Undo restores, expiry deletes file
        win.open_info(v1.id)
        qapp.processEvents()
        win.info_view.panel._on_remove_local_sub(sub1.id)
        qapp.processEvents()

        assert win.toast.has_active_action()
        assert win.toast._timer.interval() == 6000
        assert svc.list_local_subtitles(v1.id) == []
        assert sub1_file.exists(), "Subtitle file must NOT be deleted before 6s timer expires"

        win.toast.action_button.click()
        qapp.processEvents()
        assert len(svc.list_local_subtitles(v1.id)) == 1
        assert sub1_file.exists()

        # Delete subtitle again and commit after 6s expiry -> file erased from disk
        win.info_view.panel._on_remove_local_sub(sub1.id)
        tok_sub = max(win._pending_undo_actions.keys())
        assert sub1_file.exists()
        win._commit_undo_action(tok_sub)
        assert not sub1_file.exists(), "Subtitle file must be deleted once 6s expires"

        # 2. Bookmark removal: Undo restores, expiry commits
        win.info_view.panel._on_delete_bookmark(bm.id)
        assert svc.list_bookmarks(v1.id) == []
        assert win.toast.has_active_action()
        win.toast.action_button.click()
        qapp.processEvents()
        assert len(svc.list_bookmarks(v1.id)) == 1

        win.info_view.panel._on_delete_bookmark(bm.id)
        tok_bm = max(win._pending_undo_actions.keys())
        win._commit_undo_action(tok_bm)
        assert svc.list_bookmarks(v1.id) == []

        # 3. Clear queue: Undo restores order, expiry clears DB
        win._select_nav_section("collections")
        qapp.processEvents()
        win.collections_view._on_clear_queue()
        assert svc.list_queue() == []
        assert win.toast.has_active_action()
        win.toast.action_button.click()
        qapp.processEvents()
        assert [v.id for v in svc.list_queue()] == [v1.id, v3.id]

        win.collections_view._on_clear_queue()
        tok_q = max(win._pending_undo_actions.keys())
        win._commit_undo_action(tok_q)
        assert svc.list_queue() == []

        # 4. Video deletion: subtitle files stay on disk during 6s window, Undo restores, expiry deletes files
        win.library_view.handle_item_action("delete", v2.id)
        assert svc.get_video(v2.id) is None
        assert sub2_file.exists(), "Video's subtitle files must NOT be deleted before 6s timer expires"
        assert win.toast.has_active_action()
        win.toast.action_button.click()
        qapp.processEvents()
        assert svc.get_video(v2.id) is not None
        assert sub2_file.exists()

        win.library_view.handle_item_action("delete", v2.id)
        tok_vid = max(win._pending_undo_actions.keys())
        assert sub2_file.exists()
        win._commit_undo_action(tok_vid)
        assert not sub2_file.exists(), "Video's subtitle files must be deleted after 6s timer expires"
    finally:
        win.close()
        if hasattr(svc, "db") and hasattr(svc.db, "close"):
            svc.db.close()


def test_episode_card_always_keeps_episode_number_visible(qapp: QApplication, tmp_path: Path) -> None:
    svc = LibraryService(tmp_path / "data")
    long_ep = tmp_path / "The Chronicles of the Midnight Lighthouse Observatory 1-4.mp4"
    long_ep.write_bytes(b"00")
    item = svc.add_file(
        long_ep,
        probe_result=ProbeResult(
            duration_sec=2800.0,
            file_size_bytes=1024,
            container="mp4",
            width=1920,
            height=1080,
            video_codec="h264",
        ),
    )
    assert item.media_type == "series"
    assert item.season_number == 1
    assert item.episode_number == 4

    win = MainWindow(svc, headless=True)
    try:
        win.resize(1024, 760)
        win.show()
        win._select_nav_section("library")
        qapp.processEvents()

        cards = win.library_view.findChildren(type(win.home_view._recent_cards[0]))
        assert cards, "Expected at least one VideoCard in library view"
        rendered = cards[0].title_label.text()
        assert rendered.endswith("S01E04"), f"Episode code must remain visible at end, got: {rendered!r}"
        assert "…" in rendered or "..." in rendered, f"Long series name should elide, got: {rendered!r}"
    finally:
        win.close()
        if hasattr(svc, "db") and hasattr(svc.db, "close"):
            svc.db.close()

