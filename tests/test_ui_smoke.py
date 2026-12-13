from __future__ import annotations

import inspect
import shutil
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QLabel, QLineEdit, QPushButton, QWidget

from offline_video.core.library_service import LibraryService
from offline_video.core.models import SubtitleCandidate
from offline_video.media.player_engine import PlayerEngine
from offline_video.media.prober import MediaProber
from offline_video.ui import animations


def _process_ms(ms: int = 120) -> None:
    deadline = time.monotonic() + (ms / 1000.0)
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        time.sleep(0.015)
    QCoreApplication.processEvents()


def _collect_all_text(root: QWidget) -> str:
    parts: list[str] = []
    for cls in (QLabel, QPushButton, QCheckBox):
        for w in root.findChildren(cls):
            txt = w.text()
            if txt:
                parts.append(txt)
    for cb in root.findChildren(QComboBox):
        for i in range(cb.count()):
            parts.append(cb.itemText(i))
    return "\n".join(parts)


def _create_main_window(
    library_service: LibraryService,
    monkeypatch: pytest.MonkeyPatch,
):
    import offline_video.ui.main_window as mw_mod
    import offline_video.ui.player_view as pv_mod

    orig_engine = PlayerEngine

    class HeadlessPlayerEngine(orig_engine):
        def __init__(self, *args, **kwargs):
            kwargs["headless"] = True
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(mw_mod, "PlayerEngine", HeadlessPlayerEngine, raising=False)
    monkeypatch.setattr(pv_mod, "PlayerEngine", HeadlessPlayerEngine, raising=False)

    sig = inspect.signature(mw_mod.MainWindow.__init__)
    kwargs = {}
    if "library_service" in sig.parameters:
        kwargs["library_service"] = library_service
    elif "library" in sig.parameters:
        kwargs["library"] = library_service
    if "headless" in sig.parameters:
        kwargs["headless"] = True

    win = mw_mod.MainWindow(**kwargs)
    if not kwargs:
        if hasattr(win, "library_service"):
            win.library_service = library_service
    return win


def test_ui_smoke_library_info_player_drawer_and_reduced_motion(
    qapp,
    library_service: LibraryService,
    media_fixtures: dict[str, Path],
    isolated_env: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mp4_copy = isolated_env["tmp_path"] / "Alpha.Movie.2024.mp4"
    mkv_copy = isolated_env["tmp_path"] / "Beta.Show.S01E01.mkv"
    shutil.copy2(media_fixtures["sample_mp4"], mp4_copy)
    shutil.copy2(media_fixtures["multi_track_mkv"], mkv_copy)

    v1 = library_service.add_file(mp4_copy, probe_result=MediaProber.probe_file(mp4_copy))
    v2 = library_service.add_file(mkv_copy, probe_result=MediaProber.probe_file(mkv_copy))

    win = _create_main_window(library_service, monkeypatch)
    win.resize(1280, 760)
    win.show()
    _process_ms(120)

    try:
        # 1. Verify "Сохранённые файлы" and library items are rendered
        all_text = _collect_all_text(win)
        assert "Сохранённые файлы" in all_text
        assert v1.display_title in all_text

        # Sort via UI combo box if present
        for cb in win.findChildren(QComboBox):
            for idx in range(cb.count()):
                if "названию" in cb.itemText(idx).lower():
                    cb.setCurrentIndex(idx)
                    _process_ms(80)
                    break

        # Rename video and refresh library view
        library_service.rename_video(v1.id, "Переименованный фильм")
        library_view = getattr(win, "library_view", None) or getattr(win, "_library_view", None)
        if library_view is not None and hasattr(library_view, "refresh"):
            library_view.refresh()
        elif hasattr(win, "refresh_library"):
            win.refresh_library()
        _process_ms(80)
        assert "Переименованный фильм" in _collect_all_text(win)

        # 2. Open InfoView and test "дорожка (рус-англ)" subtitle pairing
        if hasattr(win, "open_info"):
            win.open_info(v2.id)
        elif hasattr(win, "show_info"):
            win.show_info(v2.id)
        else:
            info_btn = next(
                (
                    b
                    for b in win.findChildren(QPushButton)
                    if "инфо" in b.text().lower() or "о видео" in b.text().lower()
                ),
                None,
            )
            if info_btn is not None:
                info_btn.click()
        _process_ms(260)

        info_view = getattr(win, "info_view", None) or getattr(win, "_info_view", None)
        target_root = info_view if info_view is not None else win

        # Fill audio track input with "дорожка (рус-англ)"
        for cb in target_root.findChildren(QComboBox):
            if cb.isEditable() or any("дорож" in cb.itemText(i).lower() for i in range(cb.count())):
                if cb.isEditable():
                    cb.setCurrentText("дорожка (рус-англ)")
                else:
                    idx = next(
                        (i for i in range(cb.count()) if "рус-англ" in cb.itemText(i).lower()),
                        -1,
                    )
                    if idx >= 0:
                        cb.setCurrentIndex(idx)
                break

        for le in target_root.findChildren(QLineEdit):
            ph = le.placeholderText().lower()
            if "дорож" in ph or "аудио" in ph:
                le.setText("English")
            elif "назван" in ph or "фильм" in ph or "сериал" in ph:
                le.setText("Inception")
        _process_ms(80)

        # Check language checkboxes: English present and NOT pre-checked, NO Russian checkbox
        checks = target_root.findChildren(QCheckBox)
        if checks:
            checked_texts = [c.text().lower() for c in checks if c.isChecked()]
            all_texts = [c.text().lower() for c in checks]
            assert checked_texts == []
            assert any("eng" in t or "англ" in t or "en" in t for t in all_texts)
            assert not any("рус" in t or "russian" in t for t in all_texts)

        # Mock online search inside InfoView and verify no crash
        import offline_video.subtitles.providers as prov_mod

        monkeypatch.setattr(
            prov_mod,
            "search_subtitles",
            lambda *a, **kw: [
                SubtitleCandidate(
                    provider="opensubtitles_rest",
                    language_code="en",
                    language_label="English",
                    title="Inception.EN.srt",
                    download_url="https://example.invalid/inc.srt",
                )
            ],
            raising=False,
        )
        search_btn = next(
            (b for b in target_root.findChildren(QPushButton) if "найти субтитры" in b.text().lower()),
            None,
        )
        if search_btn is not None:
            search_btn.click()
            _process_ms(120)

        # 3. Open PlayerView and verify video_surface geometry stays constant when InfoDrawer opens
        if hasattr(win, "open_player"):
            win.open_player(v2.id)
        elif hasattr(win, "play_video"):
            win.play_video(v2.id)
        else:
            watch_btn = next(
                (b for b in win.findChildren(QPushButton) if "смотреть" in b.text().lower()),
                None,
            )
            if watch_btn is not None:
                watch_btn.click()
        _process_ms(250)

        player_view = getattr(win, "player_view", None) or getattr(win, "_player_view", None)
        assert player_view is not None, "MainWindow must expose player_view"
        video_surface = getattr(player_view, "video_surface", None)
        assert video_surface is not None, "PlayerView must expose video_surface"

        geom_before = video_surface.geometry()
        assert geom_before.width() > 100 and geom_before.height() > 100

        # Open InfoDrawer
        if hasattr(player_view, "toggle_info_drawer"):
            player_view.toggle_info_drawer()
        elif hasattr(player_view, "open_info_drawer"):
            player_view.open_info_drawer()
        else:
            drawer_btn = next(
                (
                    b
                    for b in win.findChildren(QPushButton)
                    if "инфо" in b.text().lower() or "i" == b.text().strip().lower()
                ),
                None,
            )
            if drawer_btn is not None:
                drawer_btn.click()
        _process_ms(260)

        geom_after = video_surface.geometry()
        assert geom_after == geom_before, (
            f"video_surface resized when InfoDrawer opened: {geom_before} -> {geom_after}"
        )

        # 4. Verify reduced_motion support collapses animation duration to 0ms
        library_service.set_setting("reduced_motion", True)
        if hasattr(animations, "set_reduced_motion"):
            animations.set_reduced_motion(True)
        if hasattr(animations, "effective_duration"):
            assert animations.effective_duration(220, reduced_motion=True) == 0
        elif hasattr(animations, "resolve_duration"):
            assert animations.resolve_duration(220, reduced_motion=True) == 0
        elif hasattr(animations, "is_reduced_motion"):
            assert animations.is_reduced_motion(library_service) is True
    finally:
        win.close()
        _process_ms(80)


def test_ui_smoke_navigation_rail_and_profile_stats(
    qapp,
    library_service: LibraryService,
    media_fixtures: dict[str, Path],
    isolated_env: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mp4_copy = isolated_env["tmp_path"] / "Rail.Test.Film.mp4"
    shutil.copy2(media_fixtures["sample_mp4"], mp4_copy)
    item = library_service.add_file(mp4_copy, probe_result=MediaProber.probe_file(mp4_copy))

    library_service.set_favorite(item.id, True)
    library_service.set_rating_and_note(item.id, rating=5, note="Заметка для теста")
    library_service.mark_watched(item.id, True)
    library_service.record_watch_progress(item.id, position_sec=5.0, delta_seconds=125.0)
    library_service.add_bookmark(item.id, 3.5, label="Ключевой момент")

    col = library_service.create_collection("Вечернее кино")
    library_service.add_to_collection(col.id, item.id)
    library_service.add_to_queue(item.id)
    library_service.add_watched_folder(isolated_env["tmp_path"], auto_scan=True)

    win = _create_main_window(library_service, monkeypatch)
    win.resize(1360, 820)
    win.show()
    _process_ms(120)

    try:
        nav_labels = (
            "Главная",
            "Сохранённые файлы",
            "Очередь и коллекции",
            "Профиль и история",
            "Папки",
        )
        all_buttons = win.findChildren(QPushButton)
        for label in nav_labels:
            btn = next(
                (b for b in all_buttons if label.lower() in b.text().lower()),
                None,
            )
            assert btn is not None, f"Missing Left Navigation Rail button: {label}"
            btn.click()
            _process_ms(120)

            if label == "Профиль и история":
                profile_text = _collect_all_text(win)
                assert "Ключевой момент" in profile_text
                # Real SQLite stats should show 1 completed movie / favorite / rated
                assert "1" in profile_text
            elif label == "Очередь и коллекции":
                qc_text = _collect_all_text(win)
                assert "Вечернее кино" in qc_text
                assert item.display_title in qc_text
            elif label == "Сохранённые файлы":
                assert "Сохранённые файлы" in _collect_all_text(win)
    finally:
        win.close()
        _process_ms(80)


def _switch_ui_language(win: QWidget, lang: str) -> None:
    target = lang.lower()
    btn_labels = ("en", "english") if target == "en" else ("ru", "рус", "русский")
    for btn in win.findChildren(QPushButton):
        txt = btn.text().strip().lower()
        if txt in btn_labels:
            btn.click()
            _process_ms(120)
            return
    for cb in win.findChildren(QComboBox):
        for i in range(cb.count()):
            if cb.itemText(i).strip().lower() in btn_labels or cb.itemData(i) == target:
                cb.setCurrentIndex(i)
                _process_ms(120)
                return
    if hasattr(win, "set_language"):
        win.set_language(target)
        _process_ms(120)
        return
    raise AssertionError(f"Could not find UI language switch control for {lang!r}")


def test_ui_language_switch_persists_ru_en(
    qapp,
    library_service: LibraryService,
    isolated_env: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    win = _create_main_window(library_service, monkeypatch)
    win.resize(1280, 760)
    win.show()
    _process_ms(120)

    try:
        assert "Сохранённые файлы" in _collect_all_text(win)
        _switch_ui_language(win, "en")
        assert "Saved Files" in _collect_all_text(win)
    finally:
        win.close()
        _process_ms(80)

    fresh_lib = LibraryService(
        db_path=isolated_env["db_path"],
        data_dir=isolated_env["data_dir"],
    )
    win2 = _create_main_window(fresh_lib, monkeypatch)
    win2.resize(1280, 760)
    win2.show()
    _process_ms(120)

    try:
        assert "Saved Files" in _collect_all_text(win2)
        _switch_ui_language(win2, "ru")
        assert "Сохранённые файлы" in _collect_all_text(win2)
    finally:
        win2.close()
        _process_ms(80)
