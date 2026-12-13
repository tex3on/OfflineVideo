from __future__ import annotations

import shutil
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication

from offline_video.core.library_service import LibraryService
from offline_video.core.models import LocalSubtitle, ProbeResult, SubtitleStyle
from offline_video.media.player_engine import PlayerEngine
from offline_video.media.prober import MediaProber


def _wait_until(predicate, timeout_sec: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if predicate():
            return True
        time.sleep(0.025)
    QCoreApplication.processEvents()
    return bool(predicate())


def _get_mpv_handle(engine: PlayerEngine):
    for attr in ("_mpv", "mpv", "_player"):
        obj = getattr(engine, attr, None)
        if obj is not None:
            return obj
    raise AssertionError("PlayerEngine does not expose underlying mpv instance (_mpv / mpv)")


def test_media_prober_probes_multi_track_mkv_and_extracts_thumbnail(
    media_fixtures: dict[str, Path],
    isolated_env: dict[str, Path],
) -> None:
    missing_path = isolated_env["tmp_path"] / "does_not_exist.mkv"
    with pytest.raises(FileNotFoundError):
        MediaProber.probe_file(missing_path)

    corrupt_path = isolated_env["tmp_path"] / "corrupt.mp4"
    corrupt_path.write_bytes(b"not a real video file at all")
    partial = MediaProber.probe_file(corrupt_path)
    assert isinstance(partial, ProbeResult)

    mkv_path = media_fixtures["multi_track_mkv"]
    probe = MediaProber.probe_file(mkv_path)
    assert 6.5 <= probe.duration_sec <= 9.5
    assert probe.width == 320
    assert probe.height == 180
    assert len(probe.audio_tracks) == 2
    langs = [t.lang.lower() for t in probe.audio_tracks]
    assert "eng" in langs
    assert "rus" in langs
    assert all(t.channels >= 1 for t in probe.audio_tracks)

    assert len(probe.embedded_subs) == 2
    sub_langs = [s.lang.lower() for s in probe.embedded_subs]
    assert "eng" in sub_langs
    assert "rus" in sub_langs

    thumb_path = isolated_env["thumbnails_dir"] / "thumb.jpg"
    ok = MediaProber.extract_thumbnail(
        media_fixtures["sample_mp4"],
        thumb_path,
        duration_sec=8.0,
    )
    assert ok is True
    assert thumb_path.exists()
    raw = thumb_path.read_bytes()
    assert len(raw) > 200
    assert raw[:3] == b"\xff\xd8\xff"


def test_player_engine_speed_audio_subtitles_and_styling(
    qapp,
    media_fixtures: dict[str, Path],
    isolated_env: dict[str, Path],
) -> None:
    engine = PlayerEngine(headless=True)
    tracks_events: list[tuple[list, list]] = []
    engine.tracks_loaded.connect(lambda a, s: tracks_events.append((a, s)))

    try:
        loaded = engine.load(
            1,
            media_fixtures["multi_track_mkv"],
            start_pos_sec=0.0,
            speed=1.0,
        )
        assert loaded is True
        assert _wait_until(lambda: len(tracks_events) > 0, timeout_sec=5.0)

        mpv_obj = _get_mpv_handle(engine)

        # Speed switching
        engine.set_speed(1.75)
        assert _wait_until(lambda: abs(float(mpv_obj.speed) - 1.75) < 0.05, timeout_sec=2.0)

        # Audio track switching (track 2 = rus)
        engine.set_audio_track(2)
        assert _wait_until(lambda: int(mpv_obj.aid) == 2, timeout_sec=2.0)

        # SubtitleStyle clamping and mpv properties
        engine.apply_subtitle_style(
            SubtitleStyle(
                font_size=10,  # clamps to 16 -> 24
                text_color="#F4D06F",
                back_opacity=0,
                bottom_margin_pct=15,
                delay_sec=1.5,
            )
        )
        QCoreApplication.processEvents()
        assert int(mpv_obj["sub-font-size"]) == 24
        assert int(mpv_obj["sub-pos"]) == 85
        assert float(mpv_obj["sub-delay"]) == pytest.approx(1.5, abs=0.05)
        back_zero = str(mpv_obj["sub-back-color"])

        engine.apply_subtitle_style(
            SubtitleStyle(
                font_size=80,  # clamps to 44 -> 66
                text_color="#F4D06F",
                back_opacity=80,
                bottom_margin_pct=10,
                delay_sec=-0.5,
            )
        )
        QCoreApplication.processEvents()
        assert int(mpv_obj["sub-font-size"]) == 66
        assert int(mpv_obj["sub-pos"]) == 90
        assert float(mpv_obj["sub-delay"]) == pytest.approx(-0.5, abs=0.05)
        assert "f4d06f" in str(mpv_obj["sub-color"]).lower() or str(mpv_obj["sub-color"]).startswith("0.9")
        assert str(mpv_obj["sub-back-color"]) != back_zero

        # External SRT subtitle attach & turn off
        sub_copy = isolated_env["subtitles_dir"] / "ext_en.srt"
        shutil.copy2(media_fixtures["sub_en_srt"], sub_copy)
        ext_sub = LocalSubtitle(
            id=7,
            video_id=1,
            language_code="en",
            language_label="English",
            title="External EN",
            file_path=str(sub_copy),
            source_provider="local_file",
        )
        engine.set_subtitle(f"ext:{ext_sub.id}", local_sub=ext_sub)
        assert _wait_until(
            lambda: isinstance(mpv_obj.sid, int) and mpv_obj.sid >= 1,
            timeout_sec=3.0,
        )

        engine.set_subtitle("")
        assert _wait_until(
            lambda: mpv_obj.sid in (False, None, "no", 0),
            timeout_sec=2.0,
        )
    finally:
        engine.shutdown()


def test_player_engine_position_persist_resume_and_start_reset(
    qapp,
    media_fixtures: dict[str, Path],
    library_service: LibraryService,
    isolated_env: dict[str, Path],
) -> None:
    mkv_copy = isolated_env["tmp_path"] / "resume_clip.mkv"
    mp4_copy = isolated_env["tmp_path"] / "fresh_clip.mp4"
    shutil.copy2(media_fixtures["multi_track_mkv"], mkv_copy)
    shutil.copy2(media_fixtures["sample_mp4"], mp4_copy)

    item1 = library_service.add_file(mkv_copy, probe_result=MediaProber.probe_file(mkv_copy))
    item2 = library_service.add_file(mp4_copy, probe_result=MediaProber.probe_file(mp4_copy))

    persisted: list[tuple[int, float, bool]] = []
    engine1 = PlayerEngine(headless=True)
    engine1.persist_requested.connect(lambda vid, pos, eof: persisted.append((vid, pos, eof)))

    try:
        assert engine1.load(item1.id, mkv_copy, start_pos_sec=0.0) is True
        assert _wait_until(lambda: getattr(engine1, "_seek_settled", True) and engine1.get_position() >= 0.0, timeout_sec=4.0)

        engine1.pause()
        engine1.seek(4.5)
        assert _wait_until(lambda: abs(engine1.get_position() - 4.5) <= 1.0, timeout_sec=4.0)

        persisted.clear()
        engine1.flush_position()
        QCoreApplication.processEvents()
        assert len(persisted) >= 1
        vid, pos_sec, is_eof = persisted[-1]
        assert vid == item1.id
        assert abs(pos_sec - 4.5) <= 1.5
        assert is_eof is False

        library_service.update_playback_state(
            vid,
            position_sec=pos_sec,
            is_completed=is_eof,
            touch_watched=True,
        )
        engine1.unload()
    finally:
        engine1.shutdown()

    # Reopen completely fresh LibraryService + PlayerEngine
    reopened_lib = LibraryService(
        db_path=isolated_env["db_path"],
        data_dir=isolated_env["data_dir"],
    )
    reloaded_item = reopened_lib.get_video(item1.id)
    assert reloaded_item is not None
    assert abs(reloaded_item.playback_position_sec - 4.5) <= 1.5

    engine2 = PlayerEngine(headless=True)
    persisted2: list[tuple[int, float, bool]] = []
    engine2.persist_requested.connect(lambda vid, pos, eof: persisted2.append((vid, pos, eof)))

    try:
        assert engine2.load(
            reloaded_item.id,
            Path(reloaded_item.file_path),
            start_pos_sec=reloaded_item.playback_position_sec,
        ) is True

        # Verify zero-overwrite guard while _seek_settled is False
        if hasattr(engine2, "_seek_settled"):
            engine2._seek_settled = False
            persisted2.clear()
            engine2.flush_position()
            QCoreApplication.processEvents()
            assert persisted2 == []

        assert _wait_until(
            lambda: abs(engine2.get_position() - 4.5) <= 2.0,
            timeout_sec=5.0,
        )
        resumed_pos = engine2.get_position()
        assert abs(resumed_pos - 4.5) <= 2.0

        # Loading a new video with start_pos_sec=0.0 must reset mpv.start to "none"
        assert engine2.load(item2.id, mp4_copy, start_pos_sec=0.0) is True
        mpv2 = _get_mpv_handle(engine2)
        assert str(mpv2.start).lower() in ("none", "", "unset")
    finally:
        engine2.shutdown()


def test_player_engine_night_mode_secondary_sub_ab_loop_screenshot_and_skip_intro(
    qapp,
    media_fixtures: dict[str, Path],
    isolated_env: dict[str, Path],
) -> None:
    engine = PlayerEngine(headless=True)
    tracks_events: list[tuple[list, list]] = []
    engine.tracks_loaded.connect(lambda a, s: tracks_events.append((a, s)))

    try:
        sub_en_copy = isolated_env["subtitles_dir"] / "sec_en.srt"
        sub_ru_copy = isolated_env["subtitles_dir"] / "sec_ru.srt"
        shutil.copy2(media_fixtures["sub_en_srt"], sub_en_copy)
        shutil.copy2(media_fixtures["sub_ru_srt"], sub_ru_copy)

        local_en = LocalSubtitle(
            id=11,
            video_id=1,
            language_code="en",
            language_label="English",
            title="Primary EN",
            file_path=str(sub_en_copy),
            source_provider="local_file",
        )
        local_ru = LocalSubtitle(
            id=12,
            video_id=1,
            language_code="ru",
            language_label="Русский",
            title="Secondary RU",
            file_path=str(sub_ru_copy),
            source_provider="local_file",
        )

        assert engine.load(
            1,
            media_fixtures["multi_track_mkv"],
            start_pos_sec=0.0,
            local_subtitles=[local_en, local_ru],
        ) is True
        assert _wait_until(lambda: len(tracks_events) > 0, timeout_sec=5.0)
        mpv_obj = _get_mpv_handle(engine)

        # Night mode toggle
        engine.set_night_mode(True)
        QCoreApplication.processEvents()
        af_val = str(mpv_obj["af"] or "")
        assert "dynaudnorm" in af_val.lower() or af_val != ""
        engine.set_night_mode(False)
        QCoreApplication.processEvents()
        assert str(mpv_obj["af"] or "") in ("", "[]")

        # Secondary subtitle preserves primary sid
        engine.set_subtitle(f"ext:{local_en.id}", local_sub=local_en)
        assert _wait_until(
            lambda: isinstance(mpv_obj.sid, int) and mpv_obj.sid >= 1,
            timeout_sec=3.0,
        )
        primary_sid = int(mpv_obj.sid)

        engine.set_secondary_subtitle(f"ext:{local_ru.id}", local_sub=local_ru)
        assert _wait_until(
            lambda: isinstance(mpv_obj["secondary-sid"], int) and mpv_obj["secondary-sid"] >= 1,
            timeout_sec=3.0,
        )
        assert int(mpv_obj.sid) == primary_sid
        assert int(mpv_obj["secondary-sid"]) != primary_sid

        engine.set_secondary_subtitle("")
        assert _wait_until(
            lambda: mpv_obj["secondary-sid"] in (False, None, "no", 0),
            timeout_sec=2.0,
        )
        assert int(mpv_obj.sid) == primary_sid

        # A-B loop set, clear, and reset on unload/load
        a_val = engine.set_ab_loop_a(1.5)
        b_val = engine.set_ab_loop_b(4.0)
        assert a_val == pytest.approx(1.5, abs=0.1)
        assert b_val == pytest.approx(4.0, abs=0.1)
        assert float(mpv_obj["ab-loop-a"]) == pytest.approx(1.5, abs=0.1)
        assert float(mpv_obj["ab-loop-b"]) == pytest.approx(4.0, abs=0.1)

        engine.clear_ab_loop()
        QCoreApplication.processEvents()
        assert str(mpv_obj["ab-loop-a"]).lower() in ("no", "none", "false", "")
        assert str(mpv_obj["ab-loop-b"]).lower() in ("no", "none", "false", "")

        engine.set_ab_loop_a(2.0)
        engine.set_ab_loop_b(5.0)
        engine.unload()
        QCoreApplication.processEvents()
        assert str(mpv_obj["ab-loop-a"]).lower() in ("no", "none", "false", "")
        assert str(mpv_obj["ab-loop-b"]).lower() in ("no", "none", "false", "")

        # Reload and test chapters + skip_intro + screenshot
        assert engine.load(1, media_fixtures["multi_track_mkv"], start_pos_sec=0.0) is True
        assert _wait_until(lambda: getattr(engine, "_seek_settled", True), timeout_sec=4.0)

        chapters = engine.get_chapters()
        assert isinstance(chapters, list)

        engine.pause()
        engine.seek(1.0)
        assert _wait_until(lambda: abs(engine.get_position() - 1.0) <= 0.8, timeout_sec=3.0)
        target_pos = engine.skip_intro(default_sec=3)
        assert target_pos >= 3.0
        assert _wait_until(lambda: abs(engine.get_position() - target_pos) <= 1.2, timeout_sec=3.0)

        shot_path = isolated_env["tmp_path"] / "shots" / "frame.png"
        ok = engine.capture_screenshot(shot_path, include_subs=True)
        assert ok is True
        assert shot_path.exists()
        png_bytes = shot_path.read_bytes()
        assert len(png_bytes) > 100
        assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n"
    finally:
        engine.shutdown()


def test_tracks_loaded_slot_subtitle_selection_not_overwritten_by_load(
    qapp,
    media_fixtures: dict[str, Path],
) -> None:
    engine = PlayerEngine(headless=True)
    slot_called = False

    def on_tracks_loaded(_audio_tracks, _embedded_subs) -> None:
        nonlocal slot_called
        slot_called = True
        engine.set_subtitle("emb:2")

    engine.tracks_loaded.connect(on_tracks_loaded)
    try:
        assert engine.load(
            1,
            media_fixtures["multi_track_mkv"],
            start_pos_sec=0.0,
            subtitle_key="",
        ) is True
        QCoreApplication.processEvents()
        assert slot_called is True
        mpv_obj = _get_mpv_handle(engine)
        assert _wait_until(lambda: mpv_obj.sid == 2, timeout_sec=2.0), (
            f"tracks_loaded slot selection emb:2 was overwritten (sid={mpv_obj.sid!r})"
        )
    finally:
        engine.shutdown()


def test_stale_queued_eof_and_time_pos_discarded_after_new_load(
    qapp,
    media_fixtures: dict[str, Path],
) -> None:
    engine = PlayerEngine(headless=True)
    eof_hits: list[bool] = []
    pos_hits: list[float] = []
    persist_hits: list[tuple[int, float, bool]] = []

    engine.eof_reached.connect(lambda: eof_hits.append(True))
    engine.position_changed.connect(lambda p: pos_hits.append(p))
    engine.persist_requested.connect(lambda vid, p, eof: persist_hits.append((vid, p, eof)))

    try:
        assert engine.load(1, media_fixtures["sample_mp4"], start_pos_sec=0.0) is True
        assert _wait_until(lambda: getattr(engine, "_seek_settled", True), timeout_sec=4.0)

        # Read previous load generation before loading video B
        prev_gen = None
        for attr in ("_load_generation", "_generation", "_load_gen", "_gen"):
            if hasattr(engine, attr):
                prev_gen = getattr(engine, attr)
                break

        # Switch to video B
        assert engine.load(2, media_fixtures["multi_track_mkv"], start_pos_sec=0.0) is True
        assert _wait_until(lambda: getattr(engine, "_seek_settled", True), timeout_sec=4.0)

        eof_hits.clear()
        pos_hits.clear()
        persist_hits.clear()

        # Simulate stale queued _sig_eof / _sig_time_pos from video A's generation
        if prev_gen is not None:
            try:
                engine._sig_time_pos.emit(777.0, prev_gen)
                engine._sig_eof.emit(True, prev_gen)
            except TypeError:
                engine._sig_time_pos.emit(777.0)
                engine._sig_eof.emit(True)
        else:
            engine._sig_time_pos.emit(777.0)
            engine._sig_eof.emit(True)

        QCoreApplication.processEvents()
        assert eof_hits == [], f"Stale _sig_eof triggered eof_reached after load(B): {eof_hits}"
        assert all(abs(p - 777.0) > 1.0 for p in pos_hits), (
            f"Stale _sig_time_pos leaked into video B: {pos_hits}"
        )
        assert not any(eof for _, _, eof in persist_hits), (
            f"Stale _sig_eof triggered persist_requested(eof=True): {persist_hits}"
        )
    finally:
        engine.shutdown()
