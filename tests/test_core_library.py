from __future__ import annotations

import shutil
import time
from pathlib import Path

import pytest

from offline_video.core.library_service import LibraryService
from offline_video.core.models import AudioTrackInfo, EmbeddedSubInfo, ProbeResult, SubtitleStyle


def test_add_files_and_recursive_scan_with_duplicate_idempotency(
    library_service: LibraryService,
    media_fixtures: dict[str, Path],
    isolated_env: dict[str, Path],
) -> None:
    root = isolated_env["tmp_path"] / "inbox"
    sub = root / "nested" / "season1"
    sub.mkdir(parents=True)

    mp4_copy = root / "Movie.2024.1080p.mp4"
    mkv_copy = sub / "Show.S01E01.mkv"
    ignored_txt = sub / "readme.txt"
    shutil.copy2(media_fixtures["sample_mp4"], mp4_copy)
    shutil.copy2(media_fixtures["multi_track_mkv"], mkv_copy)
    ignored_txt.write_text("not a video", encoding="utf-8")

    added = library_service.add_files([root])
    assert len(added) == 2
    added_paths = {Path(v.file_path).resolve() for v in added}
    assert mp4_copy.resolve() in added_paths
    assert mkv_copy.resolve() in added_paths

    # Duplicate add_file with same path (even unnormalized) must not fail or duplicate
    first = library_service.get_video_by_path(mp4_copy)
    assert first is not None
    updated_probe = ProbeResult(
        duration_sec=120.5,
        container="mp4",
        video_codec="h264",
        width=1920,
        height=1080,
        file_size_bytes=mp4_copy.stat().st_size,
        audio_tracks=[AudioTrackInfo(id=1, lang="eng", title="English", codec="aac", channels=2)],
        embedded_subs=[],
    )
    again = library_service.add_file(root / "." / mp4_copy.name, probe_result=updated_probe)
    assert again.id == first.id
    assert again.duration_sec == pytest.approx(120.5)
    assert len(library_service.list_videos()) == 2


def test_rename_and_all_five_sorting_modes(
    library_service: LibraryService,
    media_fixtures: dict[str, Path],
    isolated_env: dict[str, Path],
) -> None:
    d = isolated_env["tmp_path"] / "sort_videos"
    d.mkdir()
    files = {}
    for name in ("alpha.mp4", "beta.mp4", "gamma.mp4"):
        p = d / name
        shutil.copy2(media_fixtures["sample_mp4"], p)
        files[name] = p

    a = library_service.add_file(
        files["alpha.mp4"],
        probe_result=ProbeResult(duration_sec=100.0, container="mp4"),
    )
    time.sleep(0.02)
    b = library_service.add_file(
        files["beta.mp4"],
        probe_result=ProbeResult(duration_sec=300.0, container="mp4"),
    )
    time.sleep(0.02)
    c = library_service.add_file(
        files["gamma.mp4"],
        probe_result=ProbeResult(duration_sec=200.0, container="mp4"),
    )

    renamed_a = library_service.rename_video(a.id, "Январь")
    library_service.rename_video(b.id, "Август")
    library_service.rename_video(c.id, "Март")
    assert renamed_a.display_title == "Январь"

    # Set watched timestamps & completion states
    library_service.update_playback_state(a.id, position_sec=50.0, is_completed=True, touch_watched=True)
    time.sleep(0.02)
    library_service.update_playback_state(c.id, position_sec=40.0, is_completed=False, touch_watched=True)
    # b remains unwatched, incomplete

    # 1. title_asc
    titles = [v.display_title for v in library_service.list_videos(sort_by="title_asc")]
    assert titles == ["Август", "Март", "Январь"]

    # 2. added_desc
    added_ids = [v.id for v in library_service.list_videos(sort_by="added_desc")]
    assert added_ids == [c.id, b.id, a.id]

    # 3. duration_desc
    dur_ids = [v.id for v in library_service.list_videos(sort_by="duration_desc")]
    assert dur_ids == [b.id, c.id, a.id]

    # 4. last_watched (c watched most recently, then a, then unwatched b)
    lw_ids = [v.id for v in library_service.list_videos(sort_by="last_watched")]
    assert lw_ids[:2] == [c.id, a.id]

    # 5. unfinished_first (incomplete items come before completed item `a`)
    uf_items = library_service.list_videos(sort_by="unfinished_first")
    assert uf_items[-1].id == a.id
    assert uf_items[-1].is_completed is True
    assert all(not item.is_completed for item in uf_items[:-1])

    # Search filter
    hits = library_service.list_videos(search_query="Март")
    assert [v.id for v in hits] == [c.id]

    # Continue watching includes unfinished item with saved position > 0
    cw = library_service.list_continue_watching()
    assert any(v.id == c.id for v in cw)
    assert all(not v.is_completed for v in cw)


def test_series_parsing_grouping_and_next_episode(
    library_service: LibraryService,
    media_fixtures: dict[str, Path],
    isolated_env: dict[str, Path],
) -> None:
    d = isolated_env["tmp_path"] / "series_test"
    d.mkdir()
    names = [
        "Severance.S01E01.1080p.WEB-DL.x265.mkv",
        "Severance.S01E02.1080p.WEB-DL.x265.mkv",
        "Severance.S02E01.720p.mkv",
        "Dark.1x03.BluRay.mp4",
        "Blade.Runner.2049.2017.1080p.BluRay.x264.mp4",
    ]
    items = {}
    for n in names:
        p = d / n
        shutil.copy2(media_fixtures["sample_mp4"], p)
        items[n] = library_service.add_file(p)

    ep1 = items["Severance.S01E01.1080p.WEB-DL.x265.mkv"]
    ep2 = items["Severance.S01E02.1080p.WEB-DL.x265.mkv"]
    s2e1 = items["Severance.S02E01.720p.mkv"]
    dark = items["Dark.1x03.BluRay.mp4"]
    movie = items["Blade.Runner.2049.2017.1080p.BluRay.x264.mp4"]

    assert ep1.media_type == "series"
    assert ep1.season_number == 1 and ep1.episode_number == 1
    assert ep2.season_number == 1 and ep2.episode_number == 2
    assert s2e1.season_number == 2 and s2e1.episode_number == 1
    assert dark.media_type == "series"
    assert dark.season_number == 1 and dark.episode_number == 3
    assert movie.media_type == "movie"

    groups = library_service.group_series()
    sev_groups = [g for g in groups if "severance" in g.series_name.lower()]
    assert len(sev_groups) == 1
    sev = sev_groups[0]
    assert sev.total_episodes == 3
    assert sorted(sev.seasons.keys()) == [1, 2]
    assert [e.id for e in sev.seasons[1]] == [ep1.id, ep2.id]
    assert [e.id for e in sev.seasons[2]] == [s2e1.id]

    nxt1 = library_service.get_next_episode(ep1.id)
    assert nxt1 is not None and nxt1.id == ep2.id
    nxt2 = library_service.get_next_episode(ep2.id)
    assert nxt2 is not None and nxt2.id == s2e1.id
    assert library_service.get_next_episode(s2e1.id) is None
    assert library_service.get_next_episode(movie.id) is None


def test_missing_file_detection_and_relink_preserves_state(
    library_service: LibraryService,
    media_fixtures: dict[str, Path],
    isolated_env: dict[str, Path],
) -> None:
    d = isolated_env["tmp_path"] / "move_test"
    d.mkdir()
    orig = d / "film.mp4"
    moved = d / "film_moved.mp4"
    shutil.copy2(media_fixtures["sample_mp4"], orig)

    item = library_service.add_file(orig)
    library_service.rename_video(item.id, "Любимый фильм")
    library_service.update_playback_state(item.id, position_sec=42.5, speed=1.25)

    shutil.move(str(orig), str(moved))

    reopened = LibraryService(
        db_path=isolated_env["db_path"],
        data_dir=isolated_env["data_dir"],
    )
    missing = reopened.get_video(item.id)
    assert missing is not None
    assert missing.file_exists is False

    relinked = reopened.relink_file(item.id, moved)
    assert relinked.file_exists is True
    assert Path(relinked.file_path).resolve() == moved.resolve()
    assert relinked.display_title == "Любимый фильм"
    assert relinked.playback_position_sec == pytest.approx(42.5)
    assert relinked.playback_speed == pytest.approx(1.25)


def test_playback_state_subtitles_and_settings_persist_across_instances(
    library_service: LibraryService,
    media_fixtures: dict[str, Path],
    isolated_env: dict[str, Path],
) -> None:
    p = isolated_env["tmp_path"] / "persist.mkv"
    shutil.copy2(media_fixtures["multi_track_mkv"], p)
    probe = ProbeResult(
        duration_sec=8.0,
        container="matroska",
        video_codec="h264",
        width=320,
        height=180,
        file_size_bytes=p.stat().st_size,
        audio_tracks=[
            AudioTrackInfo(id=1, lang="eng", title="English", codec="aac", channels=2),
            AudioTrackInfo(id=2, lang="rus", title="Russian", codec="aac", channels=2),
        ],
        embedded_subs=[
            EmbeddedSubInfo(id=1, lang="eng", title="English Sub", codec="subrip"),
            EmbeddedSubInfo(id=2, lang="rus", title="Russian Sub", codec="subrip"),
        ],
    )
    item = library_service.add_file(p, probe_result=probe)

    sub_copy = isolated_env["subtitles_dir"] / "persisted.srt"
    shutil.copy2(media_fixtures["sub_ru_srt"], sub_copy)
    local_sub = library_service.add_local_subtitle(
        item.id,
        language_code="ru",
        language_label="Русский",
        title="Russian Test Sub",
        file_path=sub_copy,
        source_provider="opensubtitles_rest",
    )

    library_service.update_playback_state(
        item.id,
        position_sec=4.5,
        speed=1.75,
        selected_audio_track_id=2,
        selected_subtitle_key=f"ext:{local_sub.id}",
        is_completed=False,
        touch_watched=True,
    )
    library_service.save_subtitle_style(
        SubtitleStyle(
            font_size=34,
            text_color="#F4D06F",
            back_opacity=75,
            bottom_margin_pct=14,
            delay_sec=-0.5,
        )
    )
    library_service.set_setting("reduced_motion", True)

    # Fresh independent instance
    fresh = LibraryService(
        db_path=isolated_env["db_path"],
        data_dir=isolated_env["data_dir"],
    )
    loaded = fresh.get_video(item.id)
    assert loaded is not None
    assert loaded.playback_position_sec == pytest.approx(4.5)
    assert loaded.playback_speed == pytest.approx(1.75)
    assert loaded.selected_audio_track_id == 2
    assert loaded.selected_subtitle_key == f"ext:{local_sub.id}"
    assert loaded.last_watched_at is not None
    assert len(loaded.audio_tracks) == 2
    assert len(loaded.embedded_subs) == 2

    subs = fresh.list_local_subtitles(item.id)
    assert len(subs) == 1
    assert subs[0].id == local_sub.id
    assert subs[0].language_code == "ru"

    style = fresh.get_subtitle_style()
    assert style.font_size == 34
    assert style.text_color == "#F4D06F"
    assert style.back_opacity == 75
    assert style.bottom_margin_pct == 14
    assert style.delay_sec == pytest.approx(-0.5)
    assert fresh.get_setting("reduced_motion") is True

    # Delete video cascades local_subtitles
    fresh.delete_video(item.id, delete_subtitles=True)
    assert fresh.get_video(item.id) is None
    assert fresh.list_local_subtitles(item.id) == []


def test_legacy_db_migration_is_idempotent(
    media_fixtures: dict[str, Path],
    isolated_env: dict[str, Path],
) -> None:
    import sqlite3

    db_path = isolated_env["db_path"]
    mp4_copy = isolated_env["tmp_path"] / "legacy_film.mp4"
    shutil.copy2(media_fixtures["sample_mp4"], mp4_copy)

    # Build a legacy §4.2 database without §10 columns or tables
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE videos (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            file_path TEXT NOT NULL UNIQUE,
            original_filename TEXT NOT NULL,
            display_title TEXT NOT NULL,
            media_type TEXT NOT NULL DEFAULT 'movie',
            series_name TEXT DEFAULT '',
            season_number INTEGER,
            episode_number INTEGER,
            duration_sec REAL NOT NULL DEFAULT 0.0,
            file_size_bytes INTEGER NOT NULL DEFAULT 0,
            container TEXT DEFAULT '',
            video_codec TEXT DEFAULT '',
            width INTEGER DEFAULT 0,
            height INTEGER DEFAULT 0,
            audio_tracks_json TEXT NOT NULL DEFAULT '[]',
            embedded_subs_json TEXT NOT NULL DEFAULT '[]',
            audio_label TEXT NOT NULL DEFAULT '',
            thumbnail_path TEXT DEFAULT '',
            added_at TEXT NOT NULL,
            last_watched_at TEXT,
            playback_position_sec REAL NOT NULL DEFAULT 0.0,
            playback_speed REAL NOT NULL DEFAULT 1.0,
            selected_audio_track_id INTEGER,
            selected_subtitle_key TEXT DEFAULT '',
            is_completed INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE local_subtitles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
            language_code TEXT NOT NULL,
            language_label TEXT NOT NULL,
            title TEXT NOT NULL,
            file_path TEXT NOT NULL,
            source_provider TEXT NOT NULL DEFAULT 'local_file',
            created_at TEXT NOT NULL
        );
        CREATE TABLE app_settings (
            key TEXT PRIMARY KEY,
            value_json TEXT NOT NULL
        );
        """
    )
    conn.execute(
        """
        INSERT INTO videos (file_path, original_filename, display_title, added_at)
        VALUES (?, ?, ?, ?)
        """,
        (str(mp4_copy), mp4_copy.name, "Legacy Film", "2026-01-01T00:00:00Z"),
    )
    conn.commit()
    conn.close()

    # First init migrates legacy DB; second init is idempotent
    svc1 = LibraryService(db_path=db_path, data_dir=isolated_env["data_dir"])
    svc2 = LibraryService(db_path=db_path, data_dir=isolated_env["data_dir"])

    conn = sqlite3.connect(str(db_path))
    cols = {row[1] for row in conn.execute("PRAGMA table_info(videos)").fetchall()}
    tables = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    conn.close()

    for expected_col in (
        "is_favorite",
        "user_rating",
        "user_note",
        "hide_from_continue",
        "selected_secondary_subtitle_key",
    ):
        assert expected_col in cols

    for expected_table in (
        "video_bookmarks",
        "collections",
        "collection_items",
        "watch_queue",
        "watch_history",
        "watched_folders",
        "series_preferences",
    ):
        assert expected_table in tables

    item = svc2.get_video_by_path(mp4_copy)
    assert item is not None
    assert item.display_title == "Legacy Film"
    assert item.is_favorite is False
    assert item.user_rating is None
    assert item.user_note == ""
    assert item.hide_from_continue is False
    assert item.selected_secondary_subtitle_key == ""


def test_favorites_ratings_notes_filters_and_random_episode(
    library_service: LibraryService,
    media_fixtures: dict[str, Path],
    isolated_env: dict[str, Path],
) -> None:
    d = isolated_env["tmp_path"] / "prefs_videos"
    d.mkdir()
    names = [
        "Movie.One.mp4",
        "Movie.Two.mp4",
        "Show.S01E01.mkv",
        "Show.S01E02.mkv",
    ]
    items = {}
    for n in names:
        p = d / n
        shutil.copy2(media_fixtures["sample_mp4"], p)
        items[n] = library_service.add_file(p, probe_result=ProbeResult(duration_sec=120.0))

    m1 = items["Movie.One.mp4"]
    m2 = items["Movie.Two.mp4"]
    ep1 = items["Show.S01E01.mkv"]
    ep2 = items["Show.S01E02.mkv"]

    # Invalid ratings rejected
    for bad in (0, 6, -1):
        with pytest.raises(ValueError):
            library_service.set_rating_and_note(m1.id, rating=bad)

    m1 = library_service.set_favorite(m1.id, True)
    m1 = library_service.set_rating_and_note(m1.id, rating=5, note="Отличный финал")
    m2 = library_service.set_rating_and_note(m2.id, rating=2, note="Так себе")

    assert m1.is_favorite is True
    assert m1.user_rating == 5
    assert m1.user_note == "Отличный финал"

    # Sorting by rating_desc puts 5-star first
    rated_order = library_service.list_videos(sort_by="rating_desc")
    assert rated_order[0].id == m1.id

    # Filter favorites_only
    favs = library_service.list_videos(favorites_only=True)
    assert [v.id for v in favs] == [m1.id]

    # Mark watched, hide_from_continue, reset_progress, and status_filter
    library_service.update_playback_state(m1.id, position_sec=45.0, touch_watched=True)
    library_service.update_playback_state(m2.id, position_sec=30.0, touch_watched=True)
    library_service.set_hide_from_continue(m2.id, True)
    cw = library_service.list_continue_watching()
    assert any(v.id == m1.id for v in cw)
    assert all(v.id != m2.id for v in cw)

    m1 = library_service.mark_watched(m1.id, True)
    assert m1.is_completed is True

    in_prog = library_service.list_videos(status_filter="in_progress")
    assert [v.id for v in in_prog] == [m2.id]
    completed = library_service.list_videos(status_filter="completed")
    assert [v.id for v in completed] == [m1.id]
    unwatched = library_service.list_videos(status_filter="unwatched")
    assert {v.id for v in unwatched} == {ep1.id, ep2.id}

    no_watched = library_service.list_videos(hide_watched=True)
    assert all(not v.is_completed for v in no_watched)

    m1_reset = library_service.reset_progress(m1.id)
    assert m1_reset.is_completed is False
    assert m1_reset.playback_position_sec == pytest.approx(0.0)

    assert len(library_service.list_recently_added(limit=2)) == 2

    # Random episode excluding ep1 returns ep2
    rand_ep = library_service.get_random_episode(ep1.series_name, exclude_video_id=ep1.id)
    assert rand_ep is not None
    assert rand_ep.id == ep2.id


def test_bookmarks_queue_collections_history_stats_folders_and_series_prefs(
    library_service: LibraryService,
    media_fixtures: dict[str, Path],
    isolated_env: dict[str, Path],
) -> None:
    d = isolated_env["tmp_path"] / "workspace_test"
    d.mkdir()
    m1_path = d / "Film.A.mp4"
    m2_path = d / "Film.B.mp4"
    ep1_path = d / "Series.X.S01E01.mkv"
    ep2_path = d / "Series.X.S01E02.mkv"
    for p in (m1_path, m2_path, ep1_path, ep2_path):
        shutil.copy2(media_fixtures["sample_mp4"], p)

    m1 = library_service.add_file(m1_path, probe_result=ProbeResult(duration_sec=100.0))
    m2 = library_service.add_file(m2_path, probe_result=ProbeResult(duration_sec=100.0))
    ep1 = library_service.add_file(ep1_path, probe_result=ProbeResult(duration_sec=100.0))
    ep2 = library_service.add_file(ep2_path, probe_result=ProbeResult(duration_sec=100.0))

    # Bookmarks CRUD
    bm1 = library_service.add_bookmark(m1.id, 25.5, label="Сцена в кафе", note="Диалог")
    bm2 = library_service.add_bookmark(m2.id, 60.0, label="Финал")
    assert len(library_service.list_bookmarks(m1.id)) == 1
    assert len(library_service.list_bookmarks()) == 2
    library_service.delete_bookmark(bm2.id)
    assert [b.id for b in library_service.list_bookmarks()] == [bm1.id]

    # Watch Queue CRUD + get_up_next
    library_service.add_to_queue(m1.id)
    library_service.add_to_queue(m2.id)
    assert [v.id for v in library_service.list_queue()] == [m1.id, m2.id]
    library_service.move_queue_item(m2.id, -1)
    assert [v.id for v in library_service.list_queue()] == [m2.id, m1.id]

    # Series get_up_next returns next episode; movie returns next queued item
    up_ep = library_service.get_up_next(ep1.id)
    assert up_ep is not None and up_ep.id == ep2.id
    up_mov = library_service.get_up_next(m2.id)
    assert up_mov is not None and up_mov.id == m1.id

    library_service.remove_from_queue(m2.id)
    assert [v.id for v in library_service.list_queue()] == [m1.id]
    library_service.clear_queue()
    assert library_service.list_queue() == []

    # Collections CRUD
    col = library_service.create_collection("На выходные", "Подборка фильмов")
    library_service.add_to_collection(col.id, m1.id)
    library_service.add_to_collection(col.id, ep1.id)
    cols = library_service.list_collections()
    assert len(cols) == 1 and cols[0].item_count == 2
    assert {v.id for v in library_service.list_collection_videos(col.id)} == {m1.id, ep1.id}
    assert library_service.list_video_collection_ids(m1.id) == [col.id]
    library_service.remove_from_collection(col.id, ep1.id)
    assert [v.id for v in library_service.list_collection_videos(col.id)] == [m1.id]
    library_service.delete_collection(col.id)
    assert library_service.list_collections() == []

    # Watch History + real SQLite-computed ProfileStats
    library_service.set_favorite(m1.id, True)
    library_service.set_rating_and_note(m1.id, rating=4)
    library_service.mark_watched(m1.id, True)
    library_service.mark_watched(ep1.id, True)
    library_service.record_watch_progress(m1.id, position_sec=50.0, delta_seconds=45.0)
    library_service.record_watch_progress(ep1.id, position_sec=30.0, delta_seconds=30.0)

    history = library_service.list_watch_history()
    assert len(history) == 2

    stats = library_service.get_profile_stats()
    assert stats.total_watched_seconds == pytest.approx(75.0)
    assert stats.completed_movies == 1
    assert stats.completed_episodes == 1
    assert stats.total_bookmarks == 1
    assert stats.rated_count == 1
    assert stats.favorites_count == 1

    library_service.delete_watch_history_entry(history[0].id)
    assert len(library_service.list_watch_history()) == 1

    # Watched folders CRUD
    wf = library_service.add_watched_folder(d, auto_scan=True)
    assert wf.exists is True
    library_service.touch_watched_folder_scanned(wf.id)
    folders = library_service.list_watched_folders()
    assert len(folders) == 1
    assert folders[0].last_scanned_at is not None

    # Series Preferences
    pref = library_service.save_series_preference(
        ep1.series_name,
        preferred_audio_lang="ja",
        preferred_sub_lang="ru",
        skip_intro_sec=90,
    )
    assert pref.skip_intro_sec == 90

    # Persist across fresh instance
    fresh = LibraryService(
        db_path=isolated_env["db_path"],
        data_dir=isolated_env["data_dir"],
    )
    loaded_pref = fresh.get_series_preference(ep1.series_name)
    assert loaded_pref is not None
    assert loaded_pref.preferred_audio_lang == "ja"
    assert loaded_pref.preferred_sub_lang == "ru"
    assert loaded_pref.skip_intro_sec == 90

    fresh.remove_watched_folder(wf.id)
    assert fresh.list_watched_folders() == []


def test_dash_episode_parsing_false_positive_guards_and_unclassified_backfill(
    media_fixtures: dict[str, Path],
    isolated_env: dict[str, Path],
) -> None:
    import sqlite3
    from offline_video.core.parser import parse_filename, parse_search_query

    # Positive <Series> <S>-<E> cases
    for raw_name, exp_series, exp_s, exp_e in (
        ("Suits 1-1.mp4", "Suits", 1, 1),
        ("Suits 1-2.mp4", "Suits", 1, 2),
        ("Suits 1-3.mp4", "Suits", 1, 3),
        ("(Series) Suits 1-1.mkv", "Suits", 1, 1),
        ("Форс-мажоры 1-1.mp4", "Форс-мажоры", 1, 1),
    ):
        parsed = parse_filename(raw_name)
        assert parsed.media_type == "series", f"Failed on {raw_name}"
        assert parsed.series_name == exp_series
        assert parsed.season_number == exp_s
        assert parsed.episode_number == exp_e

    # Raw search query with internal dot must not truncate at '.'
    pq = parse_search_query("Mr. Robot 1-1")
    assert pq.media_type == "series"
    assert pq.series_name == "Mr Robot" or "Robot" in pq.series_name
    assert pq.season_number == 1 and pq.episode_number == 1

    # Negative movie/date/codec false-positive guards
    for movie_name in (
        "Blade.Runner.2049.2017.1080p.H-264.DD-5-1.mp4",
        "History.1990-2000.BluRay.mp4",
        "Home.Clip.2024-05-12.mp4",
        "Catch-22.1970.mp4",
        "Fahrenheit 9-11.mp4",
    ):
        mp = parse_filename(movie_name)
        assert mp.media_type == "movie", f"False-positive series parse on {movie_name}: {mp}"

    # Existing legacy movie row for Suits 1-1 auto-upgrades without clobbering user renames
    d = isolated_env["tmp_path"] / "suits_dir"
    d.mkdir()
    s1 = d / "Suits 1-1.mp4"
    s2 = d / "Suits 1-2.mp4"
    shutil.copy2(media_fixtures["sample_mp4"], s1)
    shutil.copy2(media_fixtures["sample_mp4"], s2)

    svc = LibraryService(db_path=isolated_env["db_path"], data_dir=isolated_env["data_dir"])
    conn = sqlite3.connect(str(isolated_env["db_path"]))
    conn.execute(
        """
        INSERT INTO videos (file_path, original_filename, display_title, media_type, added_at)
        VALUES (?, ?, ?, 'movie', '2026-01-01T00:00:00Z')
        """,
        (str(s1), s1.name, "Suits 1-1"),
    )
    conn.execute(
        """
        INSERT INTO videos (file_path, original_filename, display_title, media_type, added_at)
        VALUES (?, ?, ?, 'movie', '2026-01-01T00:00:00Z')
        """,
        (str(s2), s2.name, "My Custom Renamed Pilot"),
    )
    conn.commit()
    conn.close()

    reloaded_svc = LibraryService(db_path=isolated_env["db_path"], data_dir=isolated_env["data_dir"])
    v1 = reloaded_svc.get_video_by_path(s1)
    v2 = reloaded_svc.get_video_by_path(s2)
    assert v1 is not None and v1.media_type == "series"
    assert v1.series_name == "Suits" and v1.season_number == 1 and v1.episode_number == 1
    assert v2 is not None and v2.media_type == "movie" and v2.display_title == "My Custom Renamed Pilot"
