from __future__ import annotations

import shutil
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication, QPoint
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import QAbstractButton, QCheckBox, QLabel, QPushButton

from offline_video.core.library_service import LibraryService
from offline_video.media.player_engine import PlayerEngine
from offline_video.media.prober import MediaProber
from offline_video.ui import theme


def _process_ms(ms: int = 120) -> None:
    deadline = time.monotonic() + (ms / 1000.0)
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        time.sleep(0.015)
    QCoreApplication.processEvents()


def _create_window(library_service: LibraryService, monkeypatch: pytest.MonkeyPatch):
    import offline_video.ui.main_window as mw_mod
    import offline_video.ui.player_view as pv_mod

    orig_engine = PlayerEngine

    class HeadlessPlayerEngine(orig_engine):
        def __init__(self, *args, **kwargs):
            kwargs["headless"] = True
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(mw_mod, "PlayerEngine", HeadlessPlayerEngine, raising=False)
    monkeypatch.setattr(pv_mod, "PlayerEngine", HeadlessPlayerEngine, raising=False)
    return mw_mod.MainWindow(library_service=library_service, headless=True)


def test_regression_clear_layout_detaches_and_hides_stale_widgets(
    qapp,
    library_service: LibraryService,
    media_fixtures: dict[str, Path],
    isolated_env: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Regression: _clear_layout in library_view/info_view must hide/detach old widgets
    immediately so repeated refresh() or _rebuild_lang_checkboxes() never leaves
    duplicate visible widgets overlapping each other.
    """
    from offline_video.ui.library_view import VideoCard

    for idx in range(3):
        dst = isolated_env["tmp_path"] / f"Film_{idx}.mp4"
        shutil.copy2(media_fixtures["sample_mp4"], dst)
        library_service.add_file(dst, probe_result=MediaProber.probe_file(dst))

    qapp.setStyleSheet(theme.build_app_stylesheet())
    win = _create_window(library_service, monkeypatch)
    win.resize(1280, 780)
    win.show()
    _process_ms(160)

    try:
        win._select_nav_section("library")
        win.library_view.refresh()
        win.library_view.refresh()
        _process_ms(160)

        visible_cards = [
            c
            for c in win.library_view._content.findChildren(VideoCard)
            if not c.isHidden()
        ]
        assert len(visible_cards) == 3, (
            f"Expected 3 visible VideoCards after refresh, found {len(visible_cards)} (stale overlap)"
        )

        # Check InfoView language checkboxes do not duplicate and never include Russian
        first_vid = library_service.list_videos()[0].id
        win.open_info(first_vid)
        win.info_view.panel._on_audio_input_changed("English")
        win.info_view.panel._on_audio_input_changed("дорожка (рус-англ)")
        win.info_view.panel._on_audio_input_changed("Русский")
        _process_ms(160)

        visible_checks = [
            cb
            for cb in win.info_view.panel.findChildren(QCheckBox)
            if not cb.isHidden() and cb in win.info_view.panel._lang_checks.values()
        ]
        assert len(visible_checks) == 1, (
            f"Expected only English target checkbox, found {[c.text() for c in visible_checks]}"
        )
        assert visible_checks[0].text() == "English"
        assert not visible_checks[0].isChecked()

        win.info_view.panel._on_audio_input_changed("Японский")
        _process_ms(80)
        visible_jp_checks = [
            cb
            for cb in win.info_view.panel.findChildren(QCheckBox)
            if not cb.isHidden() and cb in win.info_view.panel._lang_checks.values()
        ]
        assert [c.text() for c in visible_jp_checks] == ["Японский", "English"]
        assert all(not c.isChecked() for c in visible_jp_checks)
    finally:
        win.close()
        _process_ms(80)


def test_regression_primary_buttons_render_amber_background_not_inherited_surface(
    qapp,
    library_service: LibraryService,
    media_fixtures: dict[str, Path],
    isolated_env: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Regression: Ancestor containers (top bar, hero banner, header bar) must not use
    unscoped 'background-color: ...;' inline QSS that overrides QPushButton[variant='primary']
    and causes dark #111214 text on dark #181A1E button backgrounds.
    """
    dst = isolated_env["tmp_path"] / "PrimaryBtn.Test.mp4"
    shutil.copy2(media_fixtures["sample_mp4"], dst)
    item = library_service.add_file(dst, probe_result=MediaProber.probe_file(dst))
    library_service.update_playback_state(item.id, position_sec=3.0, touch_watched=True)

    qapp.setStyleSheet(theme.build_app_stylesheet())
    win = _create_window(library_service, monkeypatch)
    win.resize(1280, 780)
    win.show()
    _process_ms(180)

    try:
        add_btn = next(
            b for b in win.findChildren(QPushButton) if "добавить файлы" in b.text().lower()
        )
        pm = add_btn.grab()
        img = pm.toImage()
        # Sample pixel near the right side of the button away from icon/text
        px = img.pixelColor(max(1, img.width() - 8), max(1, img.height() // 2))
        amber = QColor(theme.ACCENT_PRIMARY)
        dist = abs(px.red() - amber.red()) + abs(px.green() - amber.green()) + abs(px.blue() - amber.blue())
        assert dist < 35, (
            f"Primary button 'Добавить файлы' background is {px.name()}, expected amber {theme.ACCENT_PRIMARY}"
        )
    finally:
        win.close()
        _process_ms(80)


def test_regression_radio_indicator_styled_in_theme() -> None:
    """
    Regression: theme.build_app_stylesheet() must explicitly style QRadioButton::indicator
    so checked radio items remain clearly visible on dark #181A1E surfaces.
    """
    qss = theme.build_app_stylesheet()
    assert "QRadioButton::indicator" in qss
    assert "QRadioButton::indicator:checked" in qss


def test_regression_floating_popover_stays_within_owner_window_bounds(
    qapp,
    library_service: LibraryService,
    media_fixtures: dict[str, Path],
    isolated_env: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Regression: Popovers anchored to right-side player controls (e.g. SubtitleStylePopover)
    must clamp inside both screen availableGeometry() and the owner window's horizontal bounds
    when the window fits on screen.
    """
    dst = isolated_env["tmp_path"] / "Popover.Clamp.mp4"
    shutil.copy2(media_fixtures["sample_mp4"], dst)
    item = library_service.add_file(dst, probe_result=MediaProber.probe_file(dst))

    qapp.setStyleSheet(theme.build_app_stylesheet())
    win = _create_window(library_service, monkeypatch)
    win.resize(1280, 780)
    avail = QGuiApplication.primaryScreen().availableGeometry()
    win.move(avail.x() + 60, avail.y() + 40)
    win.show()
    _process_ms(160)

    try:
        win.open_player(item.id)
        _process_ms(220)
        win.player_view.wake_hud()
        win.player_view._open_style_popover()
        _process_ms(220)

        pop_rect = win.player_view.style_popover.geometry()
        win_tl = win.mapToGlobal(QPoint(0, 0))
        win_right = win_tl.x() + win.width()
        assert pop_rect.right() <= win_right, (
            f"SubtitleStylePopover overhangs right window edge: pop_right={pop_rect.right()} > win_right={win_right}"
        )
    finally:
        win.close()
        _process_ms(80)


def test_regression_popovers_no_horizontal_label_clipping(
    qapp,
    library_service: LibraryService,
    media_fixtures: dict[str, Path],
    isolated_env: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Regression: SubtitleStylePopover ('Смещение (синхр.)') and SpeedAndToolsPopover ('Конец')
    must fit their text cleanly without horizontal clipping.
    """
    dst = isolated_env["tmp_path"] / "Popover.NoClip.mp4"
    shutil.copy2(media_fixtures["sample_mp4"], dst)
    item = library_service.add_file(dst, probe_result=MediaProber.probe_file(dst))

    qapp.setStyleSheet(theme.build_app_stylesheet())
    win = _create_window(library_service, monkeypatch)
    win.resize(1280, 780)
    win.show()
    _process_ms(160)

    try:
        win.open_player(item.id)
        _process_ms(220)
        win.player_view.wake_hud()

        # Check SubtitleStylePopover ('Смещение (синхр.)')
        win.player_view._open_style_popover()
        _process_ms(220)
        sync_lbl = next(
            (
                lbl
                for lbl in win.player_view.style_popover.findChildren(QLabel)
                if lbl.text().strip() == "Смещение (синхр.)"
            ),
            None,
        )
        assert sync_lbl is not None, "Missing 'Смещение (синхр.)' label in SubtitleStylePopover"
        sync_text_w = sync_lbl.fontMetrics().horizontalAdvance(sync_lbl.text())
        assert sync_lbl.width() >= sync_text_w, (
            f"Label 'Смещение (синхр.)' clipped horizontally: width={sync_lbl.width()} < text={sync_text_w}"
        )

        # Check SpeedAndToolsPopover ('Конец')
        win.player_view._open_speed_popover()
        _process_ms(220)
        end_widget = next(
            (
                w
                for w in (
                    win.player_view.speed_popover.findChildren(QLabel)
                    + win.player_view.speed_popover.findChildren(QPushButton)
                )
                if w.text().strip() == "Конец"
            ),
            None,
        )
        assert end_widget is not None, "Missing 'Конец' control in SpeedAndToolsPopover"
        end_text_w = end_widget.fontMetrics().horizontalAdvance(end_widget.text())
        assert end_widget.width() >= end_text_w, (
            f"Control 'Конец' clipped horizontally: width={end_widget.width()} < text={end_text_w}"
        )
    finally:
        win.close()
        _process_ms(80)


def test_regression_zero_accidental_mnemonic_shortcuts_in_ru_and_en_including_ampersand_media(
    qapp,
    library_service: LibraryService,
    media_fixtures: dict[str, Path],
    isolated_env: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Regression: Static English UI strings ('Queue & Collections', 'Profile & History', etc.)
    and dynamic user/media names containing '&' must never trigger Qt mnemonic shortcuts
    (Alt+Space / underlined spaces) on buttons/actions, while QLabels must keep single '&'.
    """
    from offline_video import config
    from offline_video.core.models import AudioTrackInfo, EmbeddedSubInfo, ProbeResult
    from offline_video.ui.about_dialog import AboutDialog
    from offline_video.ui.library_view import _build_video_context_menu

    dst = isolated_env["tmp_path"] / "Fast & Furious S01E01.mp4"
    shutil.copy2(media_fixtures["sample_mp4"], dst)
    probe = ProbeResult(
        duration_sec=120.0,
        width=1920,
        height=1080,
        video_codec="h264",
        container="mp4",
        audio_tracks=[AudioTrackInfo(id=1, lang="en", codec="aac", channels=2, title="Cast & Crew")],
        embedded_subs=[EmbeddedSubInfo(id=1, lang="en", codec="ass", title="Signs & Songs")],
    )
    item = library_service.add_file(dst, probe_result=probe)
    col = library_service.create_collection("Sci-Fi & Fantasy")
    library_service.add_to_collection(col.id, item.id)
    library_service.add_to_queue(item.id)
    library_service.set_favorite(item.id, True)
    library_service.set_rating_and_note(item.id, rating=5, note="Note & details")
    library_service.add_watched_folder(isolated_env["tmp_path"], auto_scan=False)

    qapp.setStyleSheet(theme.build_app_stylesheet())
    win = _create_window(library_service, monkeypatch)
    win.resize(1280, 780)
    win.show()
    _process_ms(120)

    try:
        for lang in ("ru", "en"):
            win.set_ui_language(lang)
            _process_ms(80)

            for section in ("home", "library", "collections", "profile", "folders"):
                win._select_nav_section(section)
                _process_ms(80)
                for btn in win.findChildren(QAbstractButton):
                    assert btn.shortcut().toString() == "", (
                        f"Unexpected mnemonic shortcut {btn.shortcut().toString()!r} on "
                        f"{type(btn).__name__}({btn.text()!r}) in {lang}/{section}"
                    )

            win.open_info(item.id)
            _process_ms(120)
            for btn in win.info_view.findChildren(QAbstractButton):
                assert btn.shortcut().toString() == "", (
                    f"Unexpected mnemonic shortcut {btn.shortcut().toString()!r} on "
                    f"{type(btn).__name__}({btn.text()!r}) in {lang}/info"
                )

            pv = win.player_view
            pv.audio_popover.populate(probe.audio_tracks, 1, False)
            pv.subs_popover.populate(probe.embedded_subs, [], "emb:1", "")
            for pop in (pv.speed_popover, pv.audio_popover, pv.subs_popover, pv.style_popover):
                for btn in pop.findChildren(QAbstractButton):
                    assert btn.shortcut().toString() == "", (
                        f"Unexpected mnemonic shortcut {btn.shortcut().toString()!r} on popover "
                        f"{type(btn).__name__}({btn.text()!r}) in {lang}"
                    )

            menu = _build_video_context_menu(item, win, lambda *_a: None)
            for act in menu.actions():
                if not act.isSeparator() and "&" in act.text():
                    assert "&&" in act.text(), f"Unescaped '&' in QAction text: {act.text()!r}"

            dlg = AboutDialog(logo_dir=config.LOGO_DIR, parent=win)
            for btn in dlg.findChildren(QAbstractButton):
                assert btn.shortcut().toString() == ""
            dlg.close()

        # Verify QLabel headings in EN contain single '&' and never '&&'
        win.set_ui_language("en")
        win._select_nav_section("collections")
        _process_ms(80)
        label_texts = [lbl.text() for lbl in win.collections_view.findChildren(QLabel)]
        assert "Queue & Collections" in label_texts
        assert all("&&" not in t for t in label_texts)

        win._select_nav_section("profile")
        _process_ms(80)
        prof_labels = [lbl.text() for lbl in win.profile_view.findChildren(QLabel)]
        assert "Profile & History" in prof_labels
        assert all("&&" not in t for t in prof_labels)

        win.open_info(item.id)
        _process_ms(120)
        info_labels = [lbl.text() for lbl in win.info_view.findChildren(QLabel)]
        assert "File & Metadata" in info_labels
        assert all("&&" not in t for t in info_labels)
    finally:
        win.close()
        _process_ms(80)


def test_regression_language_switcher_pill_geometry_no_crowding(
    qapp,
    library_service: LibraryService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Regression: LanguageSegmentedControl in LeftNavRail must have unclipped RU/EN buttons,
    generous horizontal spacing from the language label in both RU and EN, and persist selection.
    """
    qapp.setStyleSheet(theme.build_app_stylesheet())
    win = _create_window(library_service, monkeypatch)
    win.resize(1280, 780)
    win.show()
    _process_ms(120)

    try:
        for lang in ("ru", "en"):
            win.set_ui_language(lang)
            _process_ms(80)
            for btn in (win._ru_lang_btn, win._en_lang_btn):
                assert btn.width() >= btn.sizeHint().width(), (
                    f"Language button {btn.text()!r} clipped: width={btn.width()} < sizeHint={btn.sizeHint().width()}"
                )
            gap = win._lang_switch.x() - (win._lang_lbl.x() + win._lang_lbl.width())
            assert gap >= 20, f"Language label and pill too crowded in {lang}: gap={gap}px"
            assert win._lang_switch.geometry().right() <= win._nav_rail.width()
            assert library_service.get_setting("ui_language") == lang
    finally:
        win.close()
        _process_ms(80)


def test_regression_live_se_search_wiring_best_match_ui_and_dynamic_local_sub_labels(
    qapp,
    library_service: LibraryService,
    media_fixtures: dict[str, Path],
    isolated_env: dict[str, Path],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Regression:
    1) Searching with unsaved Season/Episode spinboxes or typing 'Suits 1-1' passes live S=1, E=1.
    2) Best Match badge renders cleanly without horizontal clipping or mnemonic '&' bugs.
    3) Local Subtitles and SubtitleTrackPopover update 'Английский (en)' -> 'English (en)' when EN is active.
    """
    from PySide6.QtWidgets import QRadioButton
    import offline_video.subtitles.providers as prov_mod
    from offline_video.core.models import SubtitleCandidate

    dst = isolated_env["tmp_path"] / "Suits 1-1.mp4"
    shutil.copy2(media_fixtures["sample_mp4"], dst)
    item = library_service.add_file(dst, probe_result=MediaProber.probe_file(dst))
    assert item.media_type == "series"
    assert item.series_name == "Suits"
    assert item.season_number == 1 and item.episode_number == 1

    # Save a subtitle while UI is in RU (legacy Russian label persisted in DB)
    sub_file = isolated_env["subtitles_dir"] / "suits_en.srt"
    sub_file.parent.mkdir(parents=True, exist_ok=True)
    sub_file.write_text("1\n00:00:01,000 --> 00:00:03,000\nHello Harvey\n", encoding="utf-8")
    library_service.add_local_subtitle(
        item.id,
        language_code="en",
        language_label="Английский",
        title="Suits.S01E01.EN",
        file_path=sub_file,
        source_provider="opensubtitles",
    )

    recorded_calls: list[dict] = []

    def fake_search(title, langs, **kwargs):
        recorded_calls.append({"title": title, "langs": langs, **kwargs})
        out_imdb = kwargs.get("out_imdb_candidates")
        if isinstance(out_imdb, list):
            out_imdb.extend([
                ("tt1632701", "1632701", "Suits", "TV series", 2011),
                ("tt7262138", "7262138", "Suits", "TV series", 2018),
            ])
        return [
            SubtitleCandidate(
                provider="opensubtitles",
                language_code="en",
                language_label="English",
                title="Suits S01E01 Pilot",
                download_url="https://example.invalid/suits_s01e01.srt",
                release_info="Suits.S01E01.1080p.WEB-DL",
                rating=9.2,
                confidence_score=96.0,
                confidence_tier="exact",
                match_reasons=["Exact File Hash", "S01E01", "Title Match"],
                is_best_match=True,
                imdb_id="tt1632701",
                matched_season=kwargs.get("season"),
                matched_episode=kwargs.get("episode"),
            )
        ]

    monkeypatch.setattr(prov_mod, "search_subtitles", fake_search)

    qapp.setStyleSheet(theme.build_app_stylesheet())
    win = _create_window(library_service, monkeypatch)
    win.resize(1280, 780)
    win.show()
    _process_ms(120)

    try:
        win.set_ui_language("en")
        win.open_info(item.id)
        _process_ms(140)

        # Verify Local Subtitles displays 'English (en)', NOT 'Английский (en)'
        info_rbs = [rb.text() for rb in win.info_view.findChildren(QRadioButton)]
        assert any("English (en)" in t for t in info_rbs), f"Expected English (en), got {info_rbs}"
        assert all("Английский" not in t for t in info_rbs), f"Leaked Russian label in EN mode: {info_rbs}"

        # Also check SubtitleTrackPopover
        local_subs = library_service.list_local_subtitles(item.id)
        win.player_view.subs_popover.populate([], local_subs, "", "")
        pop_rbs = [rb.text() for rb in win.player_view.subs_popover.findChildren(QRadioButton)]
        assert any("English (en)" in t for t in pop_rbs)
        assert all("Английский" not in t for t in pop_rbs)

        # Unsaved change to Episode=2 in Find Subtitles -> must search E=2 without saving metadata
        panel = win.info_view.panel
        panel._search_episode_spin.setValue(2)
        panel._on_search_subtitles()
        _process_ms(180)
        assert recorded_calls[-1]["season"] == 1
        assert recorded_calls[-1]["episode"] == 2

        # Typing 'Suits 1-1' directly in Find Subtitles title -> must extract S=1, E=1 and clean title 'Suits'
        panel._search_title_edit.setText("Suits 1-1")
        panel._on_search_subtitles()
        _process_ms(180)
        assert recorded_calls[-1]["title"] == "Suits"
        assert recorded_calls[-1]["season"] == 1
        assert recorded_calls[-1]["episode"] == 1
        assert panel._download_best_btn.isVisible()
        assert panel._imdb_disambig_combo.isVisible()
        assert any("Best Match (96%)" in lbl.text() for lbl in panel.findChildren(QLabel))
    finally:
        win.close()
        _process_ms(80)


def test_regression_subtitle_style_popover_debounces_sqlite_and_diff_updates_mpv(
    qapp,
    library_service: LibraryService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    Dragging subtitle customization sliders must NOT hit SQLite on every pixel tick
    and PlayerEngine.apply_subtitle_style must only write changed libmpv properties.
    """
    from offline_video.core.models import SubtitleStyle

    class RecordingMpv(dict):
        def __init__(self) -> None:
            super().__init__()
            self.writes: list[tuple[str, object]] = []

        def __setitem__(self, key: str, value: object) -> None:
            self.writes.append((key, value))
            super().__setitem__(key, value)

    engine = PlayerEngine(headless=True)
    try:
        fake_mpv = RecordingMpv()
        engine._mpv = fake_mpv
        engine._applied_mpv_style = None

        s1 = SubtitleStyle(font_size=26, text_color="#F2F0EC", back_opacity=55, bottom_margin_pct=10, delay_sec=0.0)
        engine.apply_subtitle_style(s1)
        assert len(fake_mpv.writes) == 7

        fake_mpv.writes.clear()
        s2 = SubtitleStyle(font_size=28, text_color="#F2F0EC", back_opacity=55, bottom_margin_pct=10, delay_sec=0.0, speed=0.96)
        engine.apply_subtitle_style(s2)
        assert ("sub-font-size", int(28 * 1.5)) in fake_mpv.writes
        assert any(k == "sub-speed" and abs(v - 0.96) < 1e-4 for k, v in fake_mpv.writes)

        fake_mpv.writes.clear()
        engine.apply_subtitle_style(s2)
        assert fake_mpv.writes == []
    finally:
        engine._mpv = None
        engine.shutdown()

    qapp.setStyleSheet(theme.build_app_stylesheet())
    win = _create_window(library_service, monkeypatch)
    save_calls: list[SubtitleStyle] = []
    orig_save = library_service.save_subtitle_style

    def counted_save(style: SubtitleStyle) -> None:
        save_calls.append(style)
        orig_save(style)

    monkeypatch.setattr(library_service, "save_subtitle_style", counted_save)
    try:
        pop = win.player_view.style_popover
        for val in range(18, 42):
            pop._size_slider.setValue(val)
        for val in range(10, 80, 5):
            pop._op_slider.setValue(val)
        for val in range(4, 24):
            pop._margin_slider.setValue(val)

        # Immediate visual updates are applied without any synchronous SQLite save mid-drag
        assert len(save_calls) == 0
        assert win.player_view.engine._subtitle_style.font_size == 41
        assert win.player_view.engine._subtitle_style.back_opacity == 75
        assert win.player_view.engine._subtitle_style.bottom_margin_pct == 23

        # Flushing on close/debounce persists only once with the final values
        win.player_view.flush_pending_subtitle_style()
        assert len(save_calls) == 1
        persisted = library_service.get_subtitle_style()
        assert persisted.font_size == 41
        assert persisted.back_opacity == 75
        assert persisted.bottom_margin_pct == 23
    finally:
        win.close()
        _process_ms(80)


def test_regression_info_drawer_no_horizontal_overflow_and_english_default(
    qapp,
    library_service: LibraryService,
    media_fixtures: dict[str, Path],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """
    InfoDrawerOverlay must never clip left-edge labels via horizontal scrolling,
    must default Audio Track to English (not Bilingual), and keep checkboxes unchecked initially.
    """
    from offline_video.core.models import SubtitleCandidate

    ep1 = tmp_path / "Suits 1-1.mp4"
    shutil.copy2(media_fixtures["sample_mp4"], ep1)
    item = library_service.add_file(ep1, probe_result=MediaProber.probe_file(ep1))
    library_service.update_video_metadata(item.id, audio_label="дорожка (рус-англ)")

    qapp.setStyleSheet(theme.build_app_stylesheet())
    win = _create_window(library_service, monkeypatch)
    try:
        for w, h in ((1280, 780), (1024, 640)):
            win.resize(w, h)
            win.show()
            _process_ms(100)
            win.set_ui_language("en")
            win.open_player(item.id)
            _process_ms(120)
            win.player_view.open_info_drawer()
            _process_ms(220)

            panel = win.player_view.info_drawer.panel
            assert panel._audio_lang_combo.currentText() == "English"
            assert all(not cb.isChecked() for cb in panel._lang_checks.values())

            cands = [
                SubtitleCandidate(
                    provider="opensubtitles",
                    language_code="en",
                    language_label="English",
                    title=f'"Suits" Pilot.Very.Long.Release.Name.720p.WEB-DL.DD5.1.H264-{idx}',
                    download_url=f"https://dl.opensubtitles.org/suits_{idx}.srt",
                    file_format="srt",
                    release_info="Very.Long.Release.Tag.x264-GROUP",
                    matched_season=1,
                    matched_episode=1,
                    confidence_score=95.0 if idx == 0 else 72.0,
                    is_best_match=(idx == 0),
                    match_reasons=["Exact File Hash"] if idx == 0 else ["S01E01"],
                )
                for idx in range(8)
            ]
            imdb_cands = [
                ("tt1632701", "1632701", "Suits (USA Legal Drama With Long Subtitle)", "tvSeries", 2011),
                ("tt9999999", "9999999", "Suits LA", "tvSeries", 2025),
            ]
            panel._on_search_completed(cands, imdb_cands)
            panel._search_episode_spin.setFocus()
            _process_ms(120)

            hbar = panel._scroll.horizontalScrollBar()
            assert hbar.value() == 0
            assert hbar.maximum() == 0
            assert panel._scroll_body.width() <= panel._scroll.viewport().width()
            assert panel._sub_head.mapTo(panel._scroll.viewport(), QPoint(0, 0)).x() >= 10
            assert panel._assist_head.mapTo(panel._scroll.viewport(), QPoint(0, 0)).x() >= 10
            assert panel._search_season_spin.geometry().right() < panel._search_episode_spin.geometry().left()
            assert panel._search_btn.geometry().right() < panel._download_season_btn.geometry().left()
    finally:
        win.close()
        _process_ms(80)
