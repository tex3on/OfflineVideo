package com.offlinevideo.app.core

import android.content.Context
import android.database.sqlite.SQLiteDatabase
import android.database.sqlite.SQLiteOpenHelper

class OfflineDatabase(context: Context) : SQLiteOpenHelper(context, "library.db", null, 2) {

    override fun onConfigure(db: SQLiteDatabase) {
        super.onConfigure(db)
        db.enableWriteAheadLogging()
        db.setForeignKeyConstraintsEnabled(true)
    }

    override fun onCreate(db: SQLiteDatabase) {
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS videos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                uri_string TEXT NOT NULL UNIQUE,
                file_name TEXT NOT NULL,
                display_title TEXT NOT NULL,
                media_type TEXT NOT NULL DEFAULT 'movie',
                series_name TEXT NOT NULL DEFAULT '',
                season_number INTEGER,
                episode_number INTEGER,
                duration_sec REAL NOT NULL DEFAULT 0.0,
                file_size_bytes INTEGER NOT NULL DEFAULT 0,
                width INTEGER NOT NULL DEFAULT 0,
                height INTEGER NOT NULL DEFAULT 0,
                fps REAL NOT NULL DEFAULT 0.0,
                container TEXT NOT NULL DEFAULT 'MP4',
                thumbnail_path TEXT NOT NULL DEFAULT '',
                playback_position_sec REAL NOT NULL DEFAULT 0.0,
                is_completed INTEGER NOT NULL DEFAULT 0,
                playback_speed REAL NOT NULL DEFAULT 1.0,
                selected_audio_index INTEGER NOT NULL DEFAULT -1,
                selected_subtitle_key TEXT NOT NULL DEFAULT '',
                is_favorite INTEGER NOT NULL DEFAULT 0,
                user_rating INTEGER,
                user_note TEXT NOT NULL DEFAULT '',
                skip_intro_sec INTEGER NOT NULL DEFAULT 85,
                hide_from_continue INTEGER NOT NULL DEFAULT 0,
                date_added_ms INTEGER NOT NULL DEFAULT 0,
                last_watched_ms INTEGER NOT NULL DEFAULT 0
            )
            """.trimIndent(),
        )
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS local_subtitles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
                language_code TEXT NOT NULL DEFAULT 'en',
                language_label TEXT NOT NULL DEFAULT 'English',
                title TEXT NOT NULL DEFAULT '',
                file_path TEXT NOT NULL,
                source_provider TEXT NOT NULL DEFAULT 'local',
                created_at_ms INTEGER NOT NULL DEFAULT 0
            )
            """.trimIndent(),
        )
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL
            )
            """.trimIndent(),
        )
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS video_bookmarks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
                position_sec REAL NOT NULL,
                label TEXT NOT NULL DEFAULT '',
                created_at_ms INTEGER NOT NULL DEFAULT 0
            )
            """.trimIndent(),
        )
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS collections (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                created_at_ms INTEGER NOT NULL DEFAULT 0
            )
            """.trimIndent(),
        )
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS collection_items (
                collection_id INTEGER NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
                video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
                sort_order INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (collection_id, video_id)
            )
            """.trimIndent(),
        )
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS watch_queue (
                video_id INTEGER PRIMARY KEY REFERENCES videos(id) ON DELETE CASCADE,
                sort_order INTEGER NOT NULL DEFAULT 0,
                added_at_ms INTEGER NOT NULL DEFAULT 0
            )
            """.trimIndent(),
        )
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS watch_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
                watched_seconds REAL NOT NULL DEFAULT 0.0,
                position_sec REAL NOT NULL DEFAULT 0.0,
                timestamp_ms INTEGER NOT NULL DEFAULT 0
            )
            """.trimIndent(),
        )
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS watched_folders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                tree_uri TEXT NOT NULL UNIQUE,
                display_name TEXT NOT NULL,
                auto_scan INTEGER NOT NULL DEFAULT 1,
                last_scanned_ms INTEGER NOT NULL DEFAULT 0
            )
            """.trimIndent(),
        )
        db.execSQL(
            """
            CREATE TABLE IF NOT EXISTS series_preferences (
                series_name TEXT PRIMARY KEY,
                skip_intro_sec INTEGER NOT NULL DEFAULT 85
            )
            """.trimIndent(),
        )
    }

    override fun onUpgrade(db: SQLiteDatabase, oldVersion: Int, newVersion: Int) {
        onCreate(db)
    }
}
