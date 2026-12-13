"""SQLite persistence layer for OfflineVideo."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from offline_video import config

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS videos (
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
    is_completed INTEGER NOT NULL DEFAULT 0,
    is_favorite INTEGER NOT NULL DEFAULT 0,
    user_rating INTEGER,
    user_note TEXT NOT NULL DEFAULT '',
    hide_from_continue INTEGER NOT NULL DEFAULT 0,
    selected_secondary_subtitle_key TEXT NOT NULL DEFAULT '',
    fps REAL NOT NULL DEFAULT 0.0
);

CREATE TABLE IF NOT EXISTS local_subtitles (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    language_code TEXT NOT NULL,
    language_label TEXT NOT NULL,
    title TEXT NOT NULL,
    file_path TEXT NOT NULL,
    source_provider TEXT NOT NULL DEFAULT 'local_file',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS video_bookmarks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    position_sec REAL NOT NULL,
    label TEXT NOT NULL DEFAULT '',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS collections (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS collection_items (
    collection_id INTEGER NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    added_at TEXT NOT NULL,
    PRIMARY KEY (collection_id, video_id)
);

CREATE TABLE IF NOT EXISTS watch_queue (
    video_id INTEGER PRIMARY KEY REFERENCES videos(id) ON DELETE CASCADE,
    position_order INTEGER NOT NULL,
    added_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS watch_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
    watched_at TEXT NOT NULL,
    position_sec REAL NOT NULL DEFAULT 0.0,
    watched_seconds REAL NOT NULL DEFAULT 0.0
);

CREATE TABLE IF NOT EXISTS watched_folders (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    folder_path TEXT NOT NULL UNIQUE,
    auto_scan INTEGER NOT NULL DEFAULT 1,
    last_scanned_at TEXT
);

CREATE TABLE IF NOT EXISTS series_preferences (
    series_name TEXT PRIMARY KEY,
    preferred_audio_lang TEXT NOT NULL DEFAULT '',
    preferred_sub_lang TEXT NOT NULL DEFAULT '',
    skip_intro_sec INTEGER NOT NULL DEFAULT 85
);

CREATE INDEX IF NOT EXISTS idx_videos_media_type ON videos(media_type);
CREATE INDEX IF NOT EXISTS idx_local_subtitles_video_id ON local_subtitles(video_id);
CREATE INDEX IF NOT EXISTS idx_video_bookmarks_video_id ON video_bookmarks(video_id);
CREATE INDEX IF NOT EXISTS idx_watch_history_watched_at ON watch_history(watched_at DESC);
CREATE INDEX IF NOT EXISTS idx_watch_queue_order ON watch_queue(position_order ASC);
"""

_VIDEO_COLUMN_MIGRATIONS: tuple[tuple[str, str], ...] = (
    ("is_favorite", "INTEGER NOT NULL DEFAULT 0"),
    ("user_rating", "INTEGER"),
    ("user_note", "TEXT NOT NULL DEFAULT ''"),
    ("hide_from_continue", "INTEGER NOT NULL DEFAULT 0"),
    ("selected_secondary_subtitle_key", "TEXT NOT NULL DEFAULT ''"),
    ("fps", "REAL NOT NULL DEFAULT 0.0"),
)

_DEFAULT_SETTINGS: dict[str, object] = {
    "night_mode_audio": False,
    "skip_intro_sec": 85,
    "auto_next_episode": True,
}


class Database:
    """Thread-safe SQLite database wrapper with WAL mode and foreign key enforcement."""

    def __init__(self, db_path: Path | None = None) -> None:
        self.db_path = Path(db_path) if db_path is not None else config.DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=10000;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return conn

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        conn = self.connect()
        try:
            yield conn
        finally:
            conn.close()

    def initialize(self) -> None:
        with self.transaction() as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.executescript(_SCHEMA_SQL)
            existing_cols = {
                str(row["name"])
                for row in conn.execute("PRAGMA table_info(videos)").fetchall()
            }
            for col_name, col_def in _VIDEO_COLUMN_MIGRATIONS:
                if col_name not in existing_cols:
                    conn.execute(f"ALTER TABLE videos ADD COLUMN {col_name} {col_def}")
            for key, default_val in _DEFAULT_SETTINGS.items():
                conn.execute(
                    "INSERT OR IGNORE INTO app_settings (key, value_json) VALUES (?, ?)",
                    (key, json.dumps(default_val, ensure_ascii=False)),
                )
