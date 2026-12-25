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


def test_empty_state_no_clip_checkbox_checkmark_and_queue_single_duration(
    qapp: QApplication, tmp_path: Path
) -> None:
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QFontMetrics
    from PySide6.QtWidgets import QCheckBox, QFrame, QLabel

    from offline_video.ui import theme

    qapp.setStyleSheet(theme.build_app_stylesheet())

    # 1. QCheckBox checked indicator renders a visible dark checkmark inside the amber fill
    cb = QCheckBox("Auto scan")
    cb.setChecked(True)
    cb.resize(160, 28)
    cb.show()
    qapp.processEvents()
    cb_img = cb.grab().toImage()
    dark_check_pixels = 0
    amber_fill_pixels = 0
    for y in range(cb_img.height()):
        for x in range(min(28, cb_img.width())):
            c = cb_img.pixelColor(x, y)
            if c.red() > 190 and c.green() > 130 and c.blue() < 110:
                amber_fill_pixels += 1
            elif c.red() < 40 and c.green() < 42 and c.blue() < 48:
                dark_check_pixels += 1
    cb.close()
    assert amber_fill_pixels >= 40, f"Expected amber checked indicator fill, got {amber_fill_pixels}"
    assert dark_check_pixels >= 10, f"Expected visible dark checkmark pixels inside indicator, got {dark_check_pixels}"

    # 2. EmptyStateWidget does not clip wrapped title or subtitle in RU or EN
    svc_empty = LibraryService(tmp_path / "empty_data")
    win_empty = MainWindow(svc_empty, headless=True)
    try:
        win_empty.resize(1024, 720)
        win_empty.show()
        for lang in ("ru", "en"):
            win_empty.set_ui_language(lang)
            qapp.processEvents()
            from offline_video.ui.widgets import EmptyStateWidget

            empties = [w for w in win_empty.home_view.findChildren(EmptyStateWidget) if w.isVisible()]
            assert empties
            ew = empties[0]
            for lbl in (ew._title, ew._subtitle):
                fm = QFontMetrics(lbl.font())
                needed_h = fm.boundingRect(
                    QRect(0, 0, max(180, lbl.width()), 2000),
                    int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignHCenter),
                    lbl.text(),
                ).height()
                assert lbl.height() >= needed_h, (
                    f"EmptyStateWidget label clipped ({lang}): height={lbl.height()} < needed={needed_h}"
                )
    finally:
        win_empty.close()
        if hasattr(svc_empty, "db") and hasattr(svc_empty.db, "close"):
            svc_empty.db.close()

    # 3. Queue shows duration strictly once per item (both on Home queue and QueueCollectionsView)
    svc = LibraryService(tmp_path / "q_data")
    _seed_videos(svc, tmp_path, count=2)
    v1 = svc.list_videos()[0]
    svc.add_to_queue(v1.id)
    dur_str = theme.format_duration(v1.duration_sec)

    win = MainWindow(svc, headless=True)
    try:
        win.resize(1280, 780)
        win.show()
        qapp.processEvents()

        # Home "Watch Queue" row
        home_rows = [r for r in win.home_view.findChildren(QFrame) if r.objectName() == "VideoListRow"]
        assert len(home_rows) == 1
        home_dur_matches = [lbl.text() for lbl in home_rows[0].findChildren(QLabel) if dur_str in lbl.text()]
        assert len(home_dur_matches) == 1, f"Expected duration once in Home queue row, got {home_dur_matches}"

        # Queue & Collections "Watch Queue" row
        win._select_nav_section("collections")
        qapp.processEvents()
        q_rows = [r for r in win.collections_view.findChildren(QFrame) if r.objectName() == "QueueRow"]
        assert len(q_rows) == 1
        q_dur_matches = [lbl.text() for lbl in q_rows[0].findChildren(QLabel) if dur_str in lbl.text()]
        assert len(q_dur_matches) == 1, f"Expected duration once in QueueRow, got {q_dur_matches}"
    finally:
        win.close()
        if hasattr(svc, "db") and hasattr(svc.db, "close"):
            svc.db.close()


def test_make_screenshots_foreground_activation_guard(qapp: QApplication, tmp_path: Path, monkeypatch) -> None:
    import importlib.util
    import pytest

    script_path = Path(__file__).resolve().parents[1] / "scripts" / "make_screenshots.py"
    spec = importlib.util.spec_from_file_location("make_screenshots_mod", script_path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    svc = LibraryService(tmp_path / "data")
    win = MainWindow(svc, headless=True)
    try:
        win.setAttribute(mod.Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        # Simulate an inactive window that fails foreground activation -> must raise RuntimeError
        monkeypatch.setattr(win, "isActiveWindow", lambda: False)
        monkeypatch.setattr(QApplication, "activeWindow", staticmethod(lambda: None))
        with pytest.raises(RuntimeError, match="not active"):
            mod.bring_player_to_front_and_verify_active(win, timeout_ms=50)
        assert not win.testAttribute(mod.Qt.WidgetAttribute.WA_ShowWithoutActivating)

        # Simulate active foreground window -> verification succeeds
        monkeypatch.setattr(win, "isActiveWindow", lambda: True)
        assert mod.bring_player_to_front_and_verify_active(win, timeout_ms=50) is True
    finally:
        mod._clear_topmost(win)
        win.close()
        if hasattr(svc, "db") and hasattr(svc.db, "close"):
            svc.db.close()


def test_saved_files_responsive_columns_and_ru_drawer_no_clipping(
    qapp: QApplication, tmp_path: Path
) -> None:
    from PySide6.QtGui import QFontMetrics
    from PySide6.QtWidgets import QFrame, QPushButton, QRadioButton

    from offline_video.ui import i18n, theme

    qapp.setStyleSheet(theme.build_app_stylesheet())
    svc = LibraryService(tmp_path / "data")
    _seed_videos(svc, tmp_path, count=8)
    ep_path = tmp_path / "Suits 1-1.mp4"
    ep_path.write_bytes(b"00")
    ep = svc.add_file(
        ep_path,
        probe_result=ProbeResult(
            duration_sec=2600.0,
            file_size_bytes=1024,
            container="mp4",
            width=1920,
            height=1080,
            video_codec="h264",
        ),
    )
    sub_file = tmp_path / "ep1.srt"
    sub_file.write_text("1\n00:00:01,000 --> 00:00:03,000\nPilot.\n", encoding="utf-8")
    svc.add_local_subtitle(
        ep.id,
        language_code="en",
        language_label="English",
        title="Suits.S01E01.srt",
        file_path=sub_file,
        source_provider="opensubtitles",
    )

    win = MainWindow(svc, headless=True)
    try:
        win.show()
        win._select_nav_section("library")
        qapp.processEvents()

        # 1. Saved Files (LibraryView) responsive grid columns at 1024, 1280, 1920
        for width, want_cols in ((1024, 2), (1280, 3), (1920, 6)):
            win.resize(width, 840)
            qapp.processEvents()
            assert win.library_view.compute_grid_columns() == want_cols
            assert win.library_view._active_grid_cols == want_cols

        # 2. Russian compact InfoDrawer: steppers ("Сез. 1", "Эп. 1") and LocalSubRow ("Синхронизировать") fit without clipping
        win.set_ui_language("ru")
        win.resize(1024, 780)
        win.player_view.engine.load = lambda *a, **kw: True
        win.open_player(ep.id)
        win.player_view.open_info_drawer()
        qapp.processEvents()

        pnl = win.player_view.info_drawer.panel
        for stepper in (pnl._search_season_spin, pnl._search_episode_spin):
            fm = QFontMetrics(stepper.spinbox.font())
            shown = f"{stepper.prefix()}{stepper.value()}"
            assert stepper.spinbox.width() >= fm.horizontalAdvance(shown) + 4, (
                f"CompactStepper clipped {shown!r}: spin_w={stepper.spinbox.width()}, needed={fm.horizontalAdvance(shown)}"
            )

        rows = [r for r in pnl.findChildren(QFrame) if r.objectName() == "LocalSubRow"]
        assert len(rows) == 1
        rbs = rows[0].findChildren(QRadioButton)
        assert rbs
        rb_fm = QFontMetrics(rbs[0].font())
        assert rbs[0].width() >= rb_fm.horizontalAdvance(rbs[0].text().replace("&&", "&")) + 22

        resync_text = i18n.tr("info.sub_resync")
        btns = [b for b in rows[0].findChildren(QPushButton) if resync_text in b.text()]
        assert len(btns) == 1
        btn_fm = QFontMetrics(btns[0].font())
        assert btns[0].width() >= btn_fm.horizontalAdvance(resync_text) + 14
    finally:
        win.close()
        if hasattr(svc, "db") and hasattr(svc.db, "close"):
            svc.db.close()

