"""High-level library, playback state, series grouping, and subtitle persistence service."""

from __future__ import annotations

import hashlib
import json
import os
import random
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

from offline_video import config
from offline_video.core.database import Database
from offline_video.core.models import (
    Collection,
    LocalSubtitle,
    ProbeResult,
    ProfileStats,
    SeriesGroup,
    SeriesPreference,
    SubtitleStyle,
    VideoBookmark,
    VideoItem,
    WatchedFolder,
    WatchHistoryEntry,
    deserialize_audio_tracks,
    deserialize_embedded_subs,
    serialize_audio_tracks,
    serialize_embedded_subs,
)
from offline_video.core.parser import _clean_title_fragment, parse_filename


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _normalize_path(file_path: Path | str) -> str:
    return os.path.normpath(str(Path(file_path).resolve(strict=False)))


class LibraryService:
    """Offline library and persistence facade backed by SQLite."""

    def __init__(self, db_path: Path | None = None, data_dir: Path | None = None) -> None:
        if data_dir is not None:
            self.data_dir = Path(data_dir).resolve()
        elif db_path is not None:
            self.data_dir = Path(db_path).resolve().parent
        else:
            self.data_dir = config.DATA_DIR

        config.ensure_data_dirs(self.data_dir)
        self.db_path = Path(db_path).resolve() if db_path is not None else (self.data_dir / "library.db")
        self.db = Database(self.db_path)
        self._pending_deleted_videos: set[int] = set()
        self._pending_deleted_subtitles: set[int] = set()
        self._pending_deleted_bookmarks: set[int] = set()
        self._pending_cleared_queue_ids: set[int] = set()
        self.reparse_unclassified_videos()

    # ------------------------------------------------------------------
    # Internal row hydration helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _row_to_video(row: sqlite3.Row) -> VideoItem:
        file_path_str = str(row["file_path"])
        return VideoItem(
            id=int(row["id"]),
            file_path=file_path_str,
            original_filename=str(row["original_filename"]),
            display_title=str(row["display_title"]),
            media_type=str(row["media_type"] or "movie"),
            series_name=str(row["series_name"] or ""),
            season_number=int(row["season_number"]) if row["season_number"] is not None else None,
            episode_number=int(row["episode_number"]) if row["episode_number"] is not None else None,
            duration_sec=float(row["duration_sec"] or 0.0),
            file_size_bytes=int(row["file_size_bytes"] or 0),
            container=str(row["container"] or ""),
            video_codec=str(row["video_codec"] or ""),
            width=int(row["width"] or 0),
            height=int(row["height"] or 0),
            audio_tracks=deserialize_audio_tracks(str(row["audio_tracks_json"] or "[]")),
            embedded_subs=deserialize_embedded_subs(str(row["embedded_subs_json"] or "[]")),
            audio_label=str(row["audio_label"] or ""),
            thumbnail_path=str(row["thumbnail_path"] or ""),
            added_at=str(row["added_at"] or ""),
            last_watched_at=str(row["last_watched_at"]) if row["last_watched_at"] is not None else None,
            playback_position_sec=float(row["playback_position_sec"] or 0.0),
            playback_speed=float(row["playback_speed"] or 1.0),
            selected_audio_track_id=(
                int(row["selected_audio_track_id"]) if row["selected_audio_track_id"] is not None else None
            ),
            selected_subtitle_key=str(row["selected_subtitle_key"] or ""),
            is_completed=bool(row["is_completed"]),
            file_exists=Path(file_path_str).exists(),
            is_favorite=bool(row["is_favorite"]),
            user_rating=int(row["user_rating"]) if row["user_rating"] is not None else None,
            user_note=str(row["user_note"] or ""),
            hide_from_continue=bool(row["hide_from_continue"]),
            selected_secondary_subtitle_key=str(row["selected_secondary_subtitle_key"] or ""),
            fps=float(row["fps"] or 0.0) if "fps" in row.keys() else 0.0,
        )

    @staticmethod
    def _row_to_local_subtitle(row: sqlite3.Row) -> LocalSubtitle:
        return LocalSubtitle(
            id=int(row["id"]),
            video_id=int(row["video_id"]),
            language_code=str(row["language_code"]),
            language_label=str(row["language_label"]),
            title=str(row["title"]),
            file_path=str(row["file_path"]),
            source_provider=str(row["source_provider"] or "local_file"),
            created_at=str(row["created_at"] or ""),
        )

    def _find_row_by_path(self, conn: sqlite3.Connection, norm_path: str) -> sqlite3.Row | None:
        row = conn.execute("SELECT * FROM videos WHERE file_path = ?", (norm_path,)).fetchone()
        if row is not None:
            return row
        if os.name == "nt":
            target_cf = norm_path.casefold()
            for candidate in conn.execute("SELECT * FROM videos").fetchall():
                if str(candidate["file_path"]).casefold() == target_cf:
                    return candidate
        return None

    def _upgrade_row_if_unclassified_series(
        self,
        conn: sqlite3.Connection,
        row: sqlite3.Row,
    ) -> sqlite3.Row:
        if (
            str(row["media_type"] or "movie") != "movie"
            or row["season_number"] is not None
            or row["episode_number"] is not None
        ):
            return row

        orig_name = str(row["original_filename"] or "")
        file_path_str = str(row["file_path"] or "")
        raw_stem = Path(orig_name or file_path_str).stem.strip()
        cur_title = str(row["display_title"] or "").strip()
        cleaned_stem = _clean_title_fragment(raw_stem)
        if cur_title.casefold() not in {raw_stem.casefold(), cleaned_stem.casefold()}:
            return row

        target_path = Path(file_path_str) if file_path_str else Path(orig_name)
        parsed = parse_filename(target_path)
        if parsed.media_type != "series" or parsed.season_number is None or parsed.episode_number is None:
            return row

        vid = int(row["id"])
        conn.execute(
            """
            UPDATE videos
               SET display_title = ?,
                   media_type = 'series',
                   series_name = ?,
                   season_number = ?,
                   episode_number = ?
             WHERE id = ?
            """,
            (
                parsed.display_title,
                parsed.series_name,
                int(parsed.season_number),
                int(parsed.episode_number),
                vid,
            ),
        )
        return conn.execute("SELECT * FROM videos WHERE id = ?", (vid,)).fetchone()

    def reparse_unclassified_videos(self) -> int:
        upgraded = 0
        with self.db.transaction() as conn:
            rows = conn.execute(
                """
                SELECT * FROM videos
                 WHERE media_type = 'movie'
                   AND season_number IS NULL
                   AND episode_number IS NULL
                """
            ).fetchall()
            for row in rows:
                updated = self._upgrade_row_if_unclassified_series(conn, row)
                if str(updated["media_type"]) == "series":
                    upgraded += 1
        return upgraded

    # ------------------------------------------------------------------
    # Library CRUD
    # ------------------------------------------------------------------

    def add_file(
        self,
        file_path: Path,
        probe_result: ProbeResult | None = None,
        thumbnail_path: str = "",
    ) -> VideoItem:
        norm_path = _normalize_path(file_path)
        path_obj = Path(norm_path)

        with self.db.transaction() as conn:
            existing = self._find_row_by_path(conn, norm_path)
            if existing is not None:
                existing = self._upgrade_row_if_unclassified_series(conn, existing)
                video_id = int(existing["id"])
                updates: list[str] = []
                params: list[Any] = []

                if probe_result is not None:
                    old_size = int(existing["file_size_bytes"] or 0)
                    file_size = (
                        probe_result.file_size_bytes
                        if probe_result.file_size_bytes > 0
                        else (path_obj.stat().st_size if path_obj.exists() else old_size)
                    )
                    size_changed = old_size > 0 and int(file_size) > 0 and old_size != int(file_size)
                    container = probe_result.container or path_obj.suffix.lstrip(".").lower()
                    updates.extend(
                        [
                            "duration_sec = ?",
                            "file_size_bytes = ?",
                            "container = ?",
                            "video_codec = ?",
                            "width = ?",
                            "height = ?",
                            "fps = ?",
                            "audio_tracks_json = ?",
                            "embedded_subs_json = ?",
                        ]
                    )
                    params.extend(
                        [
                            float(probe_result.duration_sec),
                            int(file_size),
                            container,
                            probe_result.video_codec,
                            int(probe_result.width),
                            int(probe_result.height),
                            float(getattr(probe_result, "fps", 0.0) or 0.0),
                            serialize_audio_tracks(probe_result.audio_tracks),
                            serialize_embedded_subs(probe_result.embedded_subs),
                        ]
                    )
                    valid_aids = {int(t.id) for t in probe_result.audio_tracks}
                    old_aid = existing["selected_audio_track_id"]
                    if size_changed or (old_aid is not None and valid_aids and int(old_aid) not in valid_aids):
                        updates.append("selected_audio_track_id = NULL")

                    valid_emb_keys = {f"emb:{int(s.id)}" for s in probe_result.embedded_subs}
                    existing_cols = set(existing.keys())
                    for col in ("selected_subtitle_key", "selected_secondary_subtitle_key"):
                        if col in existing_cols:
                            cur_key = str(existing[col] or "")
                            if cur_key.startswith("emb:") and (size_changed or cur_key not in valid_emb_keys):
                                updates.append(f"{col} = ''")

                if thumbnail_path:
                    updates.append("thumbnail_path = ?")
                    params.append(thumbnail_path)

                if updates:
                    params.append(video_id)
                    conn.execute(
                        f"UPDATE videos SET {', '.join(updates)} WHERE id = ?",
                        params,
                    )
                    existing = conn.execute("SELECT * FROM videos WHERE id = ?", (video_id,)).fetchone()

                return self._row_to_video(existing)

            parsed = parse_filename(path_obj)
            if probe_result is not None:
                file_size = (
                    probe_result.file_size_bytes
                    if probe_result.file_size_bytes > 0
                    else (path_obj.stat().st_size if path_obj.exists() else 0)
                )
                container = probe_result.container or path_obj.suffix.lstrip(".").lower()
                duration_sec = float(probe_result.duration_sec)
                video_codec = probe_result.video_codec
                width = int(probe_result.width)
                height = int(probe_result.height)
                fps = float(getattr(probe_result, "fps", 0.0) or 0.0)
                audio_tracks_json = serialize_audio_tracks(probe_result.audio_tracks)
                embedded_subs_json = serialize_embedded_subs(probe_result.embedded_subs)
            else:
                file_size = path_obj.stat().st_size if path_obj.exists() else 0
                container = path_obj.suffix.lstrip(".").lower()
                duration_sec = 0.0
                video_codec = ""
                width = 0
                height = 0
                fps = 0.0
                audio_tracks_json = "[]"
                embedded_subs_json = "[]"

            now_iso = _utc_now_iso()
            cursor = conn.execute(
                """
                INSERT INTO videos (
                    file_path, original_filename, display_title, media_type,
                    series_name, season_number, episode_number,
                    duration_sec, file_size_bytes, container, video_codec, width, height, fps,
                    audio_tracks_json, embedded_subs_json, audio_label, thumbnail_path,
                    added_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    norm_path,
                    path_obj.name,
                    parsed.display_title,
                    parsed.media_type,
                    parsed.series_name,
                    parsed.season_number,
                    parsed.episode_number,
                    duration_sec,
                    int(file_size),
                    container,
                    video_codec,
                    width,
                    height,
                    fps,
                    audio_tracks_json,
                    embedded_subs_json,
                    "",
                    thumbnail_path,
                    now_iso,
                ),
            )
            inserted = conn.execute("SELECT * FROM videos WHERE id = ?", (cursor.lastrowid,)).fetchone()
            return self._row_to_video(inserted)

    def add_files(
        self,
        paths: Iterable[Path],
        probe_fn: Callable[[Path], ProbeResult] | None = None,
    ) -> list[VideoItem]:
        supported = {ext.lower() for ext in config.SUPPORTED_VIDEO_EXTS}
        candidate_files: list[Path] = []
        seen_keys: set[str] = set()

        def _collect(candidate: Path) -> None:
            norm = _normalize_path(candidate)
            key = norm.casefold() if os.name == "nt" else norm
            if key not in seen_keys:
                seen_keys.add(key)
                candidate_files.append(Path(norm))

        for raw_path in paths:
            p = Path(raw_path)
            if p.is_dir():
                children = sorted(
                    (
                        child
                        for child in p.rglob("*")
                        if child.is_file() and child.suffix.lower() in supported
                    ),
                    key=lambda item: str(item).casefold(),
                )
                for child in children:
                    _collect(child)
            elif p.suffix.lower() in supported:
                _collect(p)

        added_items: list[VideoItem] = []
        for file_path in candidate_files:
            probe_result: ProbeResult | None = None
            if probe_fn is not None:
                try:
                    probe_result = probe_fn(file_path)
                except Exception:
                    probe_result = None
            added_items.append(self.add_file(file_path, probe_result=probe_result))
        return added_items

    def get_video(self, video_id: int) -> VideoItem | None:
        if int(video_id) in self._pending_deleted_videos:
            return None
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM videos WHERE id = ?", (int(video_id),)).fetchone()
            return self._row_to_video(row) if row is not None else None

    def get_video_by_path(self, file_path: Path) -> VideoItem | None:
        norm_path = _normalize_path(file_path)
        with self.db.read() as conn:
            row = self._find_row_by_path(conn, norm_path)
            return self._row_to_video(row) if row is not None else None

    def refresh_video_if_changed_on_disk(
        self,
        video_id: int,
        *,
        probe_fn: Callable[[Path], ProbeResult] | None = None,
        thumb_fn: Callable[[Path, Path, float], bool] | None = None,
    ) -> VideoItem | None:
        item = self.get_video(video_id)
        if item is None:
            return None
        path = Path(item.file_path)
        if not path.is_file():
            return item
        try:
            disk_size = int(path.stat().st_size)
        except OSError:
            return item
        if item.file_size_bytes <= 0 or disk_size <= 0 or disk_size == item.file_size_bytes:
            return item

        used_default_prober = probe_fn is None
        if probe_fn is None or thumb_fn is None:
            from offline_video.media.prober import MediaProber

            if probe_fn is None:
                probe_fn = MediaProber.probe_file
            if thumb_fn is None:
                thumb_fn = MediaProber.extract_thumbnail

        try:
            probe = probe_fn(path)
        except Exception:
            return item

        if (
            used_default_prober
            and float(probe.duration_sec or 0.0) <= 0.0
            and not probe.video_codec
            and not probe.audio_tracks
        ):
            return item

        if item.thumbnail_path:
            thumb_out = Path(item.thumbnail_path)
        else:
            digest = hashlib.sha1(str(path).encode("utf-8", errors="ignore")).hexdigest()[:16]
            thumb_out = self.data_dir / "thumbnails" / f"{digest}.jpg"
        thumb_str = item.thumbnail_path
        try:
            if thumb_fn(path, thumb_out, float(probe.duration_sec or 0.0)):
                thumb_str = str(thumb_out)
        except Exception:
            pass

        return self.add_file(path, probe_result=probe, thumbnail_path=thumb_str)

    def list_videos(
        self,
        media_type: str | None = None,
        search_query: str = "",
        sort_by: str = "last_watched",
        *,
        favorites_only: bool = False,
        hide_watched: bool = False,
        status_filter: str = "all",
    ) -> list[VideoItem]:
        with self.db.read() as conn:
            if media_type:
                rows = conn.execute(
                    "SELECT * FROM videos WHERE media_type = ?",
                    (media_type,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM videos").fetchall()

        items = [
            self._row_to_video(row)
            for row in rows
            if int(row["id"]) not in self._pending_deleted_videos
        ]

        if favorites_only:
            items = [item for item in items if item.is_favorite]
        if hide_watched:
            items = [item for item in items if not item.is_completed]

        status = (status_filter or "all").strip().lower()
        if status == "in_progress":
            items = [item for item in items if not item.is_completed and item.playback_position_sec > 0.0]
        elif status == "unwatched":
            items = [item for item in items if not item.is_completed and item.playback_position_sec <= 0.0]
        elif status == "completed":
            items = [item for item in items if item.is_completed]

        query_cf = search_query.strip().casefold()
        if query_cf:
            items = [
                item
                for item in items
                if query_cf in item.display_title.casefold()
                or query_cf in item.series_name.casefold()
                or query_cf in item.original_filename.casefold()
            ]

        return self._sort_videos(items, sort_by)

    @staticmethod
    def _sort_videos(items: list[VideoItem], sort_by: str) -> list[VideoItem]:
        mode = (sort_by or "last_watched").strip()
        if mode == "title_asc":
            return sorted(items, key=lambda v: (v.display_title.casefold(), v.id))
        if mode == "added_desc":
            return sorted(items, key=lambda v: (v.added_at, v.id), reverse=True)
        if mode == "duration_desc":
            return sorted(items, key=lambda v: (-v.duration_sec, v.display_title.casefold(), v.id))
        if mode == "rating_desc":
            return sorted(
                items,
                key=lambda v: (
                    0 if v.user_rating is not None else 1,
                    -(v.user_rating or 0),
                    0 if v.is_favorite else 1,
                    v.display_title.casefold(),
                    v.id,
                ),
            )
        if mode == "unfinished_first":
            by_recent = sorted(
                items,
                key=lambda v: (1 if v.last_watched_at else 0, v.last_watched_at or "", v.added_at, v.id),
                reverse=True,
            )
            return sorted(
                by_recent,
                key=lambda v: (1 if v.is_completed else 0, 0 if v.playback_position_sec > 0.0 else 1),
            )
        # Default: "last_watched"
        return sorted(
            items,
            key=lambda v: (1 if v.last_watched_at else 0, v.last_watched_at or "", v.added_at, v.id),
            reverse=True,
        )

    def list_continue_watching(self, limit: int = 10) -> list[VideoItem]:
        if limit <= 0:
            return []
        items = self.list_videos(sort_by="last_watched")
        in_progress = [
            item
            for item in items
            if not item.is_completed and not item.hide_from_continue and item.playback_position_sec > 0.0
        ]
        return in_progress[:limit]

    def list_recently_added(self, limit: int = 12) -> list[VideoItem]:
        if limit <= 0:
            return []
        return self.list_videos(sort_by="added_desc")[:limit]

    def group_series(self, videos: list[VideoItem] | None = None) -> list[SeriesGroup]:
        source = videos if videos is not None else self.list_videos(media_type="series")
        grouped: dict[str, tuple[str, dict[int, list[VideoItem]]]] = {}

        for item in source:
            if item.media_type != "series":
                continue
            display_series = item.series_name.strip() or item.display_title.strip()
            key = display_series.casefold()
            if key not in grouped:
                grouped[key] = (display_series, {})
            season_num = item.season_number if item.season_number is not None else 1
            grouped[key][1].setdefault(season_num, []).append(item)

        result: list[SeriesGroup] = []
        for display_series, seasons_map in grouped.values():
            ordered_seasons: dict[int, list[VideoItem]] = {}
            total = 0
            for season_num in sorted(seasons_map.keys()):
                eps = sorted(
                    seasons_map[season_num],
                    key=lambda ep: (
                        ep.episode_number if ep.episode_number is not None else 10**9,
                        ep.display_title.casefold(),
                        ep.id,
                    ),
                )
                ordered_seasons[season_num] = eps
                total += len(eps)
            result.append(
                SeriesGroup(
                    series_name=display_series,
                    seasons=ordered_seasons,
                    total_episodes=total,
                )
            )

        result.sort(key=lambda g: g.series_name.casefold())
        return result

    def rename_video(self, video_id: int, new_title: str) -> VideoItem:
        cleaned = new_title.strip()
        if not cleaned:
            raise ValueError("Video title cannot be empty.")
        with self.db.transaction() as conn:
            cur = conn.execute(
                "UPDATE videos SET display_title = ? WHERE id = ?",
                (cleaned, int(video_id)),
            )
            if cur.rowcount == 0:
                raise LookupError(f"Video id={video_id} not found.")
            row = conn.execute("SELECT * FROM videos WHERE id = ?", (int(video_id),)).fetchone()
            return self._row_to_video(row)

    def update_video_metadata(
        self,
        video_id: int,
        *,
        display_title: str | None = None,
        media_type: str | None = None,
        series_name: str | None = None,
        season_number: int | None = None,
        episode_number: int | None = None,
        audio_label: str | None = None,
        probe_result: ProbeResult | None = None,
        thumbnail_path: str | None = None,
    ) -> VideoItem:
        updates: list[str] = []
        params: list[Any] = []

        if display_title is not None:
            cleaned_title = display_title.strip()
            if not cleaned_title:
                raise ValueError("display_title cannot be empty.")
            updates.append("display_title = ?")
            params.append(cleaned_title)
        if media_type is not None:
            updates.append("media_type = ?")
            params.append(media_type)
        if series_name is not None:
            updates.append("series_name = ?")
            params.append(series_name.strip())
        if season_number is not None:
            updates.append("season_number = ?")
            params.append(int(season_number))
        if episode_number is not None:
            updates.append("episode_number = ?")
            params.append(int(episode_number))
        if audio_label is not None:
            updates.append("audio_label = ?")
            params.append(audio_label.strip())
        if thumbnail_path is not None:
            updates.append("thumbnail_path = ?")
            params.append(thumbnail_path)
        if probe_result is not None:
            updates.extend(
                [
                    "duration_sec = ?",
                    "file_size_bytes = ?",
                    "container = ?",
                    "video_codec = ?",
                    "width = ?",
                    "height = ?",
                    "fps = ?",
                    "audio_tracks_json = ?",
                    "embedded_subs_json = ?",
                ]
            )
            params.extend(
                [
                    float(probe_result.duration_sec),
                    int(probe_result.file_size_bytes),
                    probe_result.container,
                    probe_result.video_codec,
                    int(probe_result.width),
                    int(probe_result.height),
                    float(getattr(probe_result, "fps", 0.0) or 0.0),
                    serialize_audio_tracks(probe_result.audio_tracks),
                    serialize_embedded_subs(probe_result.embedded_subs),
                ]
            )

        with self.db.transaction() as conn:
            row = conn.execute("SELECT * FROM videos WHERE id = ?", (int(video_id),)).fetchone()
            if row is None:
                raise LookupError(f"Video id={video_id} not found.")
            if updates:
                params.append(int(video_id))
                conn.execute(f"UPDATE videos SET {', '.join(updates)} WHERE id = ?", params)
                row = conn.execute("SELECT * FROM videos WHERE id = ?", (int(video_id),)).fetchone()
            return self._row_to_video(row)

    def relink_file(
        self,
        video_id: int,
        new_path: Path,
        probe_result: ProbeResult | None = None,
    ) -> VideoItem:
        norm_path = _normalize_path(new_path)
        path_obj = Path(norm_path)

        with self.db.transaction() as conn:
            row = conn.execute("SELECT * FROM videos WHERE id = ?", (int(video_id),)).fetchone()
            if row is None:
                raise LookupError(f"Video id={video_id} not found.")

            colliding = self._find_row_by_path(conn, norm_path)
            if colliding is not None and int(colliding["id"]) != int(video_id):
                raise ValueError(
                    f"File path is already linked to another library entry (id={colliding['id']}): {norm_path}"
                )

            updates = ["file_path = ?", "original_filename = ?"]
            params: list[Any] = [norm_path, path_obj.name]

            if probe_result is not None:
                file_size = (
                    probe_result.file_size_bytes
                    if probe_result.file_size_bytes > 0
                    else (path_obj.stat().st_size if path_obj.exists() else 0)
                )
                container = probe_result.container or path_obj.suffix.lstrip(".").lower()
                updates.extend(
                    [
                        "duration_sec = ?",
                        "file_size_bytes = ?",
                        "container = ?",
                        "video_codec = ?",
                        "width = ?",
                        "height = ?",
                        "fps = ?",
                        "audio_tracks_json = ?",
                        "embedded_subs_json = ?",
                    ]
                )
                params.extend(
                    [
                        float(probe_result.duration_sec),
                        int(file_size),
                        container,
                        probe_result.video_codec,
                        int(probe_result.width),
                        int(probe_result.height),
                        float(getattr(probe_result, "fps", 0.0) or 0.0),
                        serialize_audio_tracks(probe_result.audio_tracks),
                        serialize_embedded_subs(probe_result.embedded_subs),
                    ]
                )
            elif path_obj.exists():
                updates.append("file_size_bytes = ?")
                params.append(int(path_obj.stat().st_size))

            params.append(int(video_id))
            conn.execute(f"UPDATE videos SET {', '.join(updates)} WHERE id = ?", params)
            updated = conn.execute("SELECT * FROM videos WHERE id = ?", (int(video_id),)).fetchone()
            return self._row_to_video(updated)

    def update_playback_state(
        self,
        video_id: int,
        *,
        position_sec: float | None = None,
        speed: float | None = None,
        selected_audio_track_id: int | None = None,
        selected_subtitle_key: str | None = None,
        is_completed: bool | None = None,
        touch_watched: bool = False,
        selected_secondary_subtitle_key: str | None = None,
    ) -> None:
        updates: list[str] = []
        params: list[Any] = []

        if position_sec is not None:
            updates.append("playback_position_sec = ?")
            params.append(max(0.0, float(position_sec)))
        if speed is not None:
            clamped_speed = max(0.25, min(4.0, float(speed)))
            updates.append("playback_speed = ?")
            params.append(clamped_speed)
        if selected_audio_track_id is not None:
            updates.append("selected_audio_track_id = ?")
            params.append(int(selected_audio_track_id))
        if selected_subtitle_key is not None:
            updates.append("selected_subtitle_key = ?")
            params.append(str(selected_subtitle_key))
        if selected_secondary_subtitle_key is not None:
            updates.append("selected_secondary_subtitle_key = ?")
            params.append(str(selected_secondary_subtitle_key))
        if is_completed is not None:
            updates.append("is_completed = ?")
            params.append(1 if is_completed else 0)
        if touch_watched:
            updates.append("last_watched_at = ?")
            params.append(_utc_now_iso())

        if not updates:
            return

        params.append(int(video_id))
        with self.db.transaction() as conn:
            conn.execute(f"UPDATE videos SET {', '.join(updates)} WHERE id = ?", params)

    def set_favorite(self, video_id: int, is_favorite: bool) -> VideoItem:
        with self.db.transaction() as conn:
            cur = conn.execute(
                "UPDATE videos SET is_favorite = ? WHERE id = ?",
                (1 if is_favorite else 0, int(video_id)),
            )
            if cur.rowcount == 0:
                raise LookupError(f"Video id={video_id} not found.")
            row = conn.execute("SELECT * FROM videos WHERE id = ?", (int(video_id),)).fetchone()
            return self._row_to_video(row)

    def set_rating_and_note(
        self,
        video_id: int,
        rating: int | None = None,
        note: str | None = None,
    ) -> VideoItem:
        if isinstance(rating, bool) or rating not in (None, 1, 2, 3, 4, 5):
            raise ValueError("Rating must be None or an integer between 1 and 5.")
        updates = ["user_rating = ?"]
        params: list[Any] = [rating]
        if note is not None:
            updates.append("user_note = ?")
            params.append(str(note))
        params.append(int(video_id))

        with self.db.transaction() as conn:
            cur = conn.execute(f"UPDATE videos SET {', '.join(updates)} WHERE id = ?", params)
            if cur.rowcount == 0:
                raise LookupError(f"Video id={video_id} not found.")
            row = conn.execute("SELECT * FROM videos WHERE id = ?", (int(video_id),)).fetchone()
            return self._row_to_video(row)

    def set_hide_from_continue(self, video_id: int, hidden: bool) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE videos SET hide_from_continue = ? WHERE id = ?",
                (1 if hidden else 0, int(video_id)),
            )

    def mark_watched(self, video_id: int, completed: bool = True) -> VideoItem:
        with self.db.transaction() as conn:
            if completed:
                cur = conn.execute(
                    """
                    UPDATE videos
                    SET is_completed = 1,
                        playback_position_sec = 0.0,
                        last_watched_at = ?
                    WHERE id = ?
                    """,
                    (_utc_now_iso(), int(video_id)),
                )
            else:
                cur = conn.execute(
                    "UPDATE videos SET is_completed = 0 WHERE id = ?",
                    (int(video_id),),
                )
            if cur.rowcount == 0:
                raise LookupError(f"Video id={video_id} not found.")
            row = conn.execute("SELECT * FROM videos WHERE id = ?", (int(video_id),)).fetchone()
            return self._row_to_video(row)

    def reset_progress(self, video_id: int) -> VideoItem:
        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                UPDATE videos
                SET playback_position_sec = 0.0,
                    is_completed = 0,
                    hide_from_continue = 0
                WHERE id = ?
                """,
                (int(video_id),),
            )
            if cur.rowcount == 0:
                raise LookupError(f"Video id={video_id} not found.")
            row = conn.execute("SELECT * FROM videos WHERE id = ?", (int(video_id),)).fetchone()
            return self._row_to_video(row)

    def get_random_episode(
        self,
        series_name: str,
        exclude_video_id: int | None = None,
    ) -> VideoItem | None:
        target = series_name.strip().casefold()
        if not target:
            return None
        episodes = [
            v
            for v in self.list_videos(media_type="series")
            if (v.series_name.strip() or v.display_title.strip()).casefold() == target
            and (exclude_video_id is None or v.id != int(exclude_video_id))
        ]
        if not episodes:
            return None
        return random.choice(episodes)

    def stage_delete_video(self, video_id: int) -> None:
        self._pending_deleted_videos.add(int(video_id))

    def undo_delete_video(self, video_id: int) -> None:
        self._pending_deleted_videos.discard(int(video_id))

    def commit_delete_video(self, video_id: int, delete_subtitles: bool = True) -> None:
        vid = int(video_id)
        if vid in self._pending_deleted_videos:
            self._pending_deleted_videos.discard(vid)
            self.delete_video(vid, delete_subtitles=delete_subtitles)

    def delete_video(self, video_id: int, delete_subtitles: bool = True) -> None:
        self._pending_deleted_videos.discard(int(video_id))
        sub_paths: list[Path] = []
        if delete_subtitles:
            with self.db.read() as conn:
                sub_rows = conn.execute(
                    "SELECT id, file_path FROM local_subtitles WHERE video_id = ?",
                    (int(video_id),),
                ).fetchall()
            for r in sub_rows:
                self._pending_deleted_subtitles.discard(int(r["id"]))
                sub_paths.append(Path(str(r["file_path"])))

        with self.db.transaction() as conn:
            conn.execute("DELETE FROM videos WHERE id = ?", (int(video_id),))

        if delete_subtitles:
            for sp in sub_paths:
                for cand in (sp, sp.with_suffix(sp.suffix + ".orig")):
                    try:
                        if cand.is_file():
                            cand.unlink()
                    except OSError:
                        pass
            sub_dir = self.data_dir / "subtitles" / str(int(video_id))
            try:
                if sub_dir.is_dir() and not any(sub_dir.iterdir()):
                    sub_dir.rmdir()
            except OSError:
                pass

    def get_next_episode(self, video_id: int) -> VideoItem | None:
        current = self.get_video(video_id)
        if current is None or current.media_type != "series":
            return None

        target_series = (current.series_name.strip() or current.display_title.strip()).casefold()
        all_series = self.list_videos(media_type="series")
        same_series = [
            v
            for v in all_series
            if (v.series_name.strip() or v.display_title.strip()).casefold() == target_series
        ]
        same_series.sort(
            key=lambda ep: (
                ep.season_number if ep.season_number is not None else 1,
                ep.episode_number if ep.episode_number is not None else 10**9,
                ep.display_title.casefold(),
                ep.id,
            )
        )
        for idx, ep in enumerate(same_series):
            if ep.id == current.id:
                if idx + 1 < len(same_series):
                    return same_series[idx + 1]
                return None
        return None

    # ------------------------------------------------------------------
    # Local Subtitles CRUD
    # ------------------------------------------------------------------

    def list_local_subtitles(self, video_id: int) -> list[LocalSubtitle]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM local_subtitles WHERE video_id = ? ORDER BY id ASC",
                (int(video_id),),
            ).fetchall()
            return [
                self._row_to_local_subtitle(row)
                for row in rows
                if int(row["id"]) not in self._pending_deleted_subtitles
            ]

    def dedupe_local_subtitles(self, video_id: int, prefer_id: int | None = None) -> int:
        """Keep one subtitle per (language, title) for a video; returns how many duplicates were removed."""
        subs = self.list_local_subtitles(int(video_id))
        groups: dict[tuple[str, str], list[LocalSubtitle]] = {}
        for s in subs:
            groups.setdefault(((s.language_code or "").lower(), (s.title or "").strip().lower()), []).append(s)
        video = self.get_video(int(video_id))
        selected = str(getattr(video, "selected_subtitle_key", "") or "")
        removed = 0
        for items in groups.values():
            if len(items) < 2:
                continue
            keep = next((s for s in items if prefer_id is not None and s.id == prefer_id), None)
            if keep is None:
                keep = next((s for s in items if f"ext:{s.id}" == selected), None)
            if keep is None:
                keep = max(items, key=lambda s: s.id)
            for s in items:
                if s.id == keep.id:
                    continue
                if f"ext:{s.id}" == selected:
                    self.update_playback_state(int(video_id), selected_subtitle_key=f"ext:{keep.id}")
                    selected = f"ext:{keep.id}"
                orig = Path(s.file_path).with_suffix(Path(s.file_path).suffix + ".orig")
                self.remove_local_subtitle(int(s.id), delete_file=True)
                try:
                    if orig.is_file():
                        orig.unlink()
                except OSError:
                    pass
                removed += 1
        return removed

    def add_local_subtitle(
        self,
        video_id: int,
        *,
        language_code: str,
        language_label: str,
        title: str,
        file_path: Path,
        source_provider: str,
    ) -> LocalSubtitle:
        norm_sub_path = _normalize_path(file_path)
        now_iso = _utc_now_iso()
        with self.db.transaction() as conn:
            existing = conn.execute(
                "SELECT id FROM videos WHERE id = ?",
                (int(video_id),),
            ).fetchone()
            if existing is None:
                raise LookupError(f"Video id={video_id} not found.")

            cur = conn.execute(
                """
                INSERT INTO local_subtitles (
                    video_id, language_code, language_label, title,
                    file_path, source_provider, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    int(video_id),
                    language_code.strip().lower() or "und",
                    language_label.strip(),
                    title.strip(),
                    norm_sub_path,
                    source_provider.strip() or "local_file",
                    now_iso,
                ),
            )
            row = conn.execute(
                "SELECT * FROM local_subtitles WHERE id = ?",
                (cur.lastrowid,),
            ).fetchone()
            video_row = conn.execute(
                "SELECT file_path FROM videos WHERE id = ?",
                (int(video_id),),
            ).fetchone()
            saved = self._row_to_local_subtitle(row)
        try:
            self.dedupe_local_subtitles(int(video_id), prefer_id=int(saved.id))
        except Exception:
            pass
        if video_row is not None:
            self._schedule_subtitle_autosync(int(saved.id), Path(str(video_row["file_path"])), Path(file_path))
        return saved

    def resync_subtitle(self, subtitle_id: int):
        """Re-run auto-sync from the original file (restores the `.orig` backup first). Blocking."""
        from offline_video.subtitles.autosync import SyncResult, autosync_subtitle_file

        with self.db.read() as conn:
            row = conn.execute(
                "SELECT s.file_path AS sub_path, v.file_path AS video_path "
                "FROM local_subtitles s JOIN videos v ON v.id = s.video_id WHERE s.id = ?",
                (int(subtitle_id),),
            ).fetchone()
        if row is None:
            return SyncResult(False, reason="not found")
        sub_path = Path(str(row["sub_path"]))
        backup = sub_path.with_suffix(sub_path.suffix + ".orig")
        if backup.is_file():
            sub_path.write_text(backup.read_text(encoding="utf-8", errors="replace"), encoding="utf-8")
        res = autosync_subtitle_file(Path(str(row["video_path"])), sub_path)
        self.set_setting(
            f"subsync.{int(subtitle_id)}",
            {
                "applied": res.applied,
                "speed": round(res.speed, 6),
                "offset_sec": round(res.offset_sec, 2),
                "score": round(res.score, 3),
                "segments": int(getattr(res, "segments", 1)),
                "reason": res.reason,
            },
        )
        return res

    def _schedule_subtitle_autosync(self, subtitle_id: int, video_path: Path, sub_path: Path) -> None:
        """Align a freshly saved subtitle to the audio in a background thread (never blocks the UI)."""
        import threading

        def _job() -> None:
            try:
                from offline_video.subtitles.autosync import autosync_subtitle_file

                res = autosync_subtitle_file(video_path, sub_path)
                self.set_setting(
                    f"subsync.{subtitle_id}",
                    {
                        "applied": res.applied,
                        "speed": round(res.speed, 6),
                        "offset_sec": round(res.offset_sec, 2),
                        "score": round(res.score, 3),
                        "reason": res.reason,
                    },
                )
            except Exception:
                pass

        threading.Thread(target=_job, name=f"subsync-{subtitle_id}", daemon=True).start()

    def stage_remove_local_subtitle(self, subtitle_id: int) -> None:
        self._pending_deleted_subtitles.add(int(subtitle_id))

    def undo_remove_local_subtitle(self, subtitle_id: int) -> None:
        self._pending_deleted_subtitles.discard(int(subtitle_id))

    def commit_remove_local_subtitle(self, subtitle_id: int, delete_file: bool = True) -> None:
        sid = int(subtitle_id)
        if sid in self._pending_deleted_subtitles:
            self._pending_deleted_subtitles.discard(sid)
            self.remove_local_subtitle(sid, delete_file=delete_file)

    def remove_local_subtitle(self, subtitle_id: int, delete_file: bool = True) -> None:
        self._pending_deleted_subtitles.discard(int(subtitle_id))
        sub_path: Path | None = None
        with self.db.transaction() as conn:
            row = conn.execute(
                "SELECT file_path FROM local_subtitles WHERE id = ?",
                (int(subtitle_id),),
            ).fetchone()
            if row is not None:
                sub_path = Path(str(row["file_path"]))
                conn.execute("DELETE FROM local_subtitles WHERE id = ?", (int(subtitle_id),))

        if delete_file and sub_path is not None:
            for cand in (sub_path, sub_path.with_suffix(sub_path.suffix + ".orig")):
                try:
                    if cand.is_file():
                        cand.unlink()
                except OSError:
                    pass

    # ------------------------------------------------------------------
    # Application Settings & Subtitle Style
    # ------------------------------------------------------------------

    def get_subtitle_style(self) -> SubtitleStyle:
        raw = self.get_setting("subtitle_style", None)
        return SubtitleStyle.from_dict(raw)

    def save_subtitle_style(self, style: SubtitleStyle) -> None:
        self.set_setting("subtitle_style", style.to_dict())

    def get_setting(self, key: str, default: Any = None) -> Any:
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT value_json FROM app_settings WHERE key = ?",
                (str(key),),
            ).fetchone()
            if row is None:
                return default
            try:
                return json.loads(str(row["value_json"]))
            except (ValueError, TypeError):
                return default

    def set_setting(self, key: str, value: Any) -> None:
        payload = json.dumps(value, ensure_ascii=False)
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO app_settings (key, value_json) VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json
                """,
                (str(key), payload),
            )

    # ------------------------------------------------------------------
    # Bookmarks
    # ------------------------------------------------------------------

    @staticmethod
    def _row_to_bookmark(row: sqlite3.Row) -> VideoBookmark:
        return VideoBookmark(
            id=int(row["id"]),
            video_id=int(row["video_id"]),
            position_sec=float(row["position_sec"]),
            label=str(row["label"] or ""),
            note=str(row["note"] or ""),
            created_at=str(row["created_at"] or ""),
        )

    def list_bookmarks(self, video_id: int | None = None) -> list[VideoBookmark]:
        with self.db.read() as conn:
            if video_id is not None:
                rows = conn.execute(
                    "SELECT * FROM video_bookmarks WHERE video_id = ? ORDER BY position_sec ASC, id ASC",
                    (int(video_id),),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM video_bookmarks ORDER BY created_at DESC, id DESC"
                ).fetchall()
            return [
                self._row_to_bookmark(r)
                for r in rows
                if int(r["id"]) not in self._pending_deleted_bookmarks
                and int(r["video_id"]) not in self._pending_deleted_videos
            ]

    def add_bookmark(
        self,
        video_id: int,
        position_sec: float,
        label: str = "",
        note: str = "",
    ) -> VideoBookmark:
        pos = max(0.0, float(position_sec))
        now_iso = _utc_now_iso()
        with self.db.transaction() as conn:
            if conn.execute("SELECT id FROM videos WHERE id = ?", (int(video_id),)).fetchone() is None:
                raise LookupError(f"Video id={video_id} not found.")
            cur = conn.execute(
                """
                INSERT INTO video_bookmarks (video_id, position_sec, label, note, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (int(video_id), pos, label.strip(), note.strip(), now_iso),
            )
            row = conn.execute("SELECT * FROM video_bookmarks WHERE id = ?", (cur.lastrowid,)).fetchone()
            return self._row_to_bookmark(row)

    def stage_delete_bookmark(self, bookmark_id: int) -> None:
        self._pending_deleted_bookmarks.add(int(bookmark_id))

    def undo_delete_bookmark(self, bookmark_id: int) -> None:
        self._pending_deleted_bookmarks.discard(int(bookmark_id))

    def commit_delete_bookmark(self, bookmark_id: int) -> None:
        bid = int(bookmark_id)
        if bid in self._pending_deleted_bookmarks:
            self._pending_deleted_bookmarks.discard(bid)
            self.delete_bookmark(bid)

    def delete_bookmark(self, bookmark_id: int) -> None:
        self._pending_deleted_bookmarks.discard(int(bookmark_id))
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM video_bookmarks WHERE id = ?", (int(bookmark_id),))

    # ------------------------------------------------------------------
    # Watch Queue
    # ------------------------------------------------------------------

    def list_queue(self) -> list[VideoItem]:
        with self.db.read() as conn:
            rows = conn.execute(
                """
                SELECT v.* FROM watch_queue q
                JOIN videos v ON v.id = q.video_id
                ORDER BY q.position_order ASC, q.added_at ASC
                """
            ).fetchall()
            return [
                self._row_to_video(r)
                for r in rows
                if int(r["id"]) not in self._pending_deleted_videos
                and int(r["id"]) not in self._pending_cleared_queue_ids
            ]

    def add_to_queue(self, video_id: int) -> None:
        self._pending_cleared_queue_ids.discard(int(video_id))
        now_iso = _utc_now_iso()
        with self.db.transaction() as conn:
            if conn.execute("SELECT id FROM videos WHERE id = ?", (int(video_id),)).fetchone() is None:
                raise LookupError(f"Video id={video_id} not found.")
            existing = conn.execute(
                "SELECT video_id FROM watch_queue WHERE video_id = ?",
                (int(video_id),),
            ).fetchone()
            if existing is not None:
                return
            max_row = conn.execute("SELECT COALESCE(MAX(position_order), 0) AS m FROM watch_queue").fetchone()
            next_order = int(max_row["m"]) + 1
            conn.execute(
                "INSERT INTO watch_queue (video_id, position_order, added_at) VALUES (?, ?, ?)",
                (int(video_id), next_order, now_iso),
            )

    def remove_from_queue(self, video_id: int) -> None:
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM watch_queue WHERE video_id = ?", (int(video_id),))

    def move_queue_item(self, video_id: int, delta: int) -> None:
        if delta == 0:
            return
        with self.db.transaction() as conn:
            rows = conn.execute(
                "SELECT video_id FROM watch_queue ORDER BY position_order ASC, added_at ASC"
            ).fetchall()
            order = [int(r["video_id"]) for r in rows]
            if int(video_id) not in order:
                return
            idx = order.index(int(video_id))
            new_idx = max(0, min(len(order) - 1, idx + int(delta)))
            if new_idx == idx:
                return
            item = order.pop(idx)
            order.insert(new_idx, item)
            for pos, vid in enumerate(order, start=1):
                conn.execute(
                    "UPDATE watch_queue SET position_order = ? WHERE video_id = ?",
                    (pos, vid),
                )

    def stage_clear_queue(self) -> list[int]:
        current_ids = [v.id for v in self.list_queue()]
        self._pending_cleared_queue_ids.update(current_ids)
        return current_ids

    def undo_clear_queue(self, video_ids: Iterable[int] | None = None) -> None:
        if video_ids is None:
            self._pending_cleared_queue_ids.clear()
            return
        for vid in video_ids:
            self._pending_cleared_queue_ids.discard(int(vid))

    def commit_clear_queue(self, video_ids: Iterable[int] | None = None) -> None:
        targets = (
            [int(v) for v in video_ids if int(v) in self._pending_cleared_queue_ids]
            if video_ids is not None
            else list(self._pending_cleared_queue_ids)
        )
        for vid in targets:
            self._pending_cleared_queue_ids.discard(vid)
            self.remove_from_queue(vid)

    def clear_queue(self) -> None:
        self._pending_cleared_queue_ids.clear()
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM watch_queue")

    def flush_pending_deletions(self) -> None:
        if self._pending_cleared_queue_ids:
            self.commit_clear_queue()
        for bid in list(self._pending_deleted_bookmarks):
            self.commit_delete_bookmark(bid)
        for sid in list(self._pending_deleted_subtitles):
            self.commit_remove_local_subtitle(sid, delete_file=True)
        for vid in list(self._pending_deleted_videos):
            self.commit_delete_video(vid, delete_subtitles=True)

    def get_up_next(self, current_video_id: int) -> VideoItem | None:
        next_ep = self.get_next_episode(current_video_id)
        if next_ep is not None:
            return next_ep
        queue = self.list_queue()
        if not queue:
            return None
        for idx, item in enumerate(queue):
            if item.id == int(current_video_id):
                return queue[idx + 1] if idx + 1 < len(queue) else None
        return queue[0]

    # ------------------------------------------------------------------
    # Collections
    # ------------------------------------------------------------------

    def list_collections(self) -> list[Collection]:
        with self.db.read() as conn:
            rows = conn.execute(
                """
                SELECT c.id, c.name, c.description, c.created_at,
                       COUNT(ci.video_id) AS item_count
                FROM collections c
                LEFT JOIN collection_items ci ON ci.collection_id = c.id
                GROUP BY c.id
                ORDER BY c.name COLLATE NOCASE ASC, c.id ASC
                """
            ).fetchall()
            return [
                Collection(
                    id=int(r["id"]),
                    name=str(r["name"]),
                    description=str(r["description"] or ""),
                    created_at=str(r["created_at"] or ""),
                    item_count=int(r["item_count"] or 0),
                )
                for r in rows
            ]

    def create_collection(self, name: str, description: str = "") -> Collection:
        cleaned = name.strip()
        if not cleaned:
            raise ValueError("Collection name cannot be empty.")
        now_iso = _utc_now_iso()
        with self.db.transaction() as conn:
            existing = conn.execute(
                """
                SELECT c.id, c.name, c.description, c.created_at,
                       COUNT(ci.video_id) AS item_count
                FROM collections c
                LEFT JOIN collection_items ci ON ci.collection_id = c.id
                WHERE c.name = ?
                GROUP BY c.id
                """,
                (cleaned,),
            ).fetchone()
            if existing is not None:
                return Collection(
                    id=int(existing["id"]),
                    name=str(existing["name"]),
                    description=str(existing["description"] or ""),
                    created_at=str(existing["created_at"] or ""),
                    item_count=int(existing["item_count"] or 0),
                )
            cur = conn.execute(
                "INSERT INTO collections (name, description, created_at) VALUES (?, ?, ?)",
                (cleaned, description.strip(), now_iso),
            )
            return Collection(
                id=int(cur.lastrowid),
                name=cleaned,
                description=description.strip(),
                created_at=now_iso,
                item_count=0,
            )

    def delete_collection(self, collection_id: int) -> None:
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM collections WHERE id = ?", (int(collection_id),))

    def list_collection_videos(self, collection_id: int) -> list[VideoItem]:
        with self.db.read() as conn:
            rows = conn.execute(
                """
                SELECT v.* FROM collection_items ci
                JOIN videos v ON v.id = ci.video_id
                WHERE ci.collection_id = ?
                ORDER BY ci.added_at DESC, v.id ASC
                """,
                (int(collection_id),),
            ).fetchall()
            return [
                self._row_to_video(r)
                for r in rows
                if int(r["id"]) not in self._pending_deleted_videos
            ]

    def add_to_collection(self, collection_id: int, video_id: int) -> None:
        now_iso = _utc_now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO collection_items (collection_id, video_id, added_at) VALUES (?, ?, ?)",
                (int(collection_id), int(video_id), now_iso),
            )

    def remove_from_collection(self, collection_id: int, video_id: int) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "DELETE FROM collection_items WHERE collection_id = ? AND video_id = ?",
                (int(collection_id), int(video_id)),
            )

    def list_video_collection_ids(self, video_id: int) -> list[int]:
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT collection_id FROM collection_items WHERE video_id = ? ORDER BY collection_id ASC",
                (int(video_id),),
            ).fetchall()
            return [int(r["collection_id"]) for r in rows]

    # ------------------------------------------------------------------
    # Watch History & Profile Stats
    # ------------------------------------------------------------------

    def record_watch_progress(
        self,
        video_id: int,
        position_sec: float,
        delta_seconds: float,
    ) -> None:
        pos = max(0.0, float(position_sec))
        delta = max(0.0, float(delta_seconds))
        now_dt = datetime.now(timezone.utc)
        now_iso = now_dt.isoformat(timespec="seconds")

        with self.db.transaction() as conn:
            if conn.execute("SELECT id FROM videos WHERE id = ?", (int(video_id),)).fetchone() is None:
                raise LookupError(f"Video id={video_id} not found.")
            latest = conn.execute(
                "SELECT id, video_id, watched_at FROM watch_history ORDER BY id DESC LIMIT 1"
            ).fetchone()
            merge_latest = False
            if latest is not None and int(latest["video_id"]) == int(video_id):
                try:
                    prev_dt = datetime.fromisoformat(str(latest["watched_at"]))
                    if abs((now_dt - prev_dt).total_seconds()) <= 300.0:
                        merge_latest = True
                except (ValueError, TypeError):
                    merge_latest = False

            if merge_latest and latest is not None:
                conn.execute(
                    """
                    UPDATE watch_history
                    SET watched_at = ?, position_sec = ?, watched_seconds = watched_seconds + ?
                    WHERE id = ?
                    """,
                    (now_iso, pos, delta, int(latest["id"])),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO watch_history (video_id, watched_at, position_sec, watched_seconds)
                    VALUES (?, ?, ?, ?)
                    """,
                    (int(video_id), now_iso, pos, delta),
                )

    def list_watch_history(self, limit: int = 100) -> list[WatchHistoryEntry]:
        if limit <= 0:
            return []
        with self.db.read() as conn:
            rows = conn.execute(
                """
                SELECT h.id, h.video_id, v.display_title, v.series_name,
                       v.season_number, v.episode_number,
                       h.watched_at, h.position_sec, h.watched_seconds
                FROM watch_history h
                JOIN videos v ON v.id = h.video_id
                ORDER BY h.watched_at DESC, h.id DESC
                LIMIT ?
                """,
                (int(limit),),
            ).fetchall()
            return [
                WatchHistoryEntry(
                    id=int(r["id"]),
                    video_id=int(r["video_id"]),
                    display_title=str(r["display_title"]),
                    series_name=str(r["series_name"] or ""),
                    season_number=int(r["season_number"]) if r["season_number"] is not None else None,
                    episode_number=int(r["episode_number"]) if r["episode_number"] is not None else None,
                    watched_at=str(r["watched_at"] or ""),
                    position_sec=float(r["position_sec"] or 0.0),
                    watched_seconds=float(r["watched_seconds"] or 0.0),
                )
                for r in rows
                if int(r["video_id"]) not in self._pending_deleted_videos
            ]

    def delete_watch_history_entry(self, entry_id: int) -> None:
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM watch_history WHERE id = ?", (int(entry_id),))

    def get_profile_stats(self) -> ProfileStats:
        videos = self.list_videos()
        bookmarks = self.list_bookmarks(None)
        with self.db.read() as conn:
            wh_rows = conn.execute("SELECT video_id, watched_seconds FROM watch_history").fetchall()
        total_watched = sum(
            float(r["watched_seconds"] or 0.0)
            for r in wh_rows
            if int(r["video_id"]) not in self._pending_deleted_videos
        )
        return ProfileStats(
            total_watched_seconds=total_watched,
            completed_movies=sum(1 for v in videos if v.is_completed and v.media_type == "movie"),
            completed_episodes=sum(1 for v in videos if v.is_completed and v.media_type == "series"),
            total_bookmarks=len(bookmarks),
            rated_count=sum(1 for v in videos if v.user_rating is not None),
            favorites_count=sum(1 for v in videos if v.is_favorite),
        )

    # ------------------------------------------------------------------
    # Watched Folders
    # ------------------------------------------------------------------

    @staticmethod
    def _row_to_watched_folder(row: sqlite3.Row) -> WatchedFolder:
        folder_str = str(row["folder_path"])
        return WatchedFolder(
            id=int(row["id"]),
            folder_path=folder_str,
            auto_scan=bool(row["auto_scan"]),
            last_scanned_at=str(row["last_scanned_at"]) if row["last_scanned_at"] is not None else None,
            exists=Path(folder_str).is_dir(),
        )

    def list_watched_folders(self) -> list[WatchedFolder]:
        with self.db.read() as conn:
            rows = conn.execute("SELECT * FROM watched_folders ORDER BY id ASC").fetchall()
            return [self._row_to_watched_folder(r) for r in rows]

    def add_watched_folder(self, folder_path: Path, auto_scan: bool = True) -> WatchedFolder:
        norm_folder = _normalize_path(folder_path)
        with self.db.transaction() as conn:
            existing = conn.execute(
                "SELECT * FROM watched_folders WHERE folder_path = ?",
                (norm_folder,),
            ).fetchone()
            if existing is None and os.name == "nt":
                target_cf = norm_folder.casefold()
                for row in conn.execute("SELECT * FROM watched_folders").fetchall():
                    if str(row["folder_path"]).casefold() == target_cf:
                        existing = row
                        break

            if existing is not None:
                conn.execute(
                    "UPDATE watched_folders SET auto_scan = ? WHERE id = ?",
                    (1 if auto_scan else 0, int(existing["id"])),
                )
                row = conn.execute(
                    "SELECT * FROM watched_folders WHERE id = ?",
                    (int(existing["id"]),),
                ).fetchone()
                return self._row_to_watched_folder(row)

            cur = conn.execute(
                "INSERT INTO watched_folders (folder_path, auto_scan) VALUES (?, ?)",
                (norm_folder, 1 if auto_scan else 0),
            )
            row = conn.execute("SELECT * FROM watched_folders WHERE id = ?", (cur.lastrowid,)).fetchone()
            return self._row_to_watched_folder(row)

    def remove_watched_folder(self, folder_id: int) -> None:
        with self.db.transaction() as conn:
            conn.execute("DELETE FROM watched_folders WHERE id = ?", (int(folder_id),))

    def touch_watched_folder_scanned(self, folder_id: int) -> None:
        with self.db.transaction() as conn:
            conn.execute(
                "UPDATE watched_folders SET last_scanned_at = ? WHERE id = ?",
                (_utc_now_iso(), int(folder_id)),
            )

    # ------------------------------------------------------------------
    # Series Preferences
    # ------------------------------------------------------------------

    def get_series_preference(self, series_name: str) -> SeriesPreference | None:
        cleaned = series_name.strip()
        if not cleaned:
            return None
        with self.db.read() as conn:
            row = conn.execute(
                "SELECT * FROM series_preferences WHERE series_name = ?",
                (cleaned,),
            ).fetchone()
            if row is None:
                target_cf = cleaned.casefold()
                for candidate in conn.execute("SELECT * FROM series_preferences").fetchall():
                    if str(candidate["series_name"]).casefold() == target_cf:
                        row = candidate
                        break
            if row is None:
                return None
            return SeriesPreference(
                series_name=str(row["series_name"]),
                preferred_audio_lang=str(row["preferred_audio_lang"] or ""),
                preferred_sub_lang=str(row["preferred_sub_lang"] or ""),
                skip_intro_sec=int(row["skip_intro_sec"]),
            )

    def save_series_preference(
        self,
        series_name: str,
        *,
        preferred_audio_lang: str = "",
        preferred_sub_lang: str = "",
        skip_intro_sec: int = 85,
    ) -> SeriesPreference:
        cleaned = series_name.strip()
        if not cleaned:
            raise ValueError("series_name cannot be empty.")
        intro_sec = max(0, min(600, int(skip_intro_sec)))
        audio_lang = preferred_audio_lang.strip().lower()
        sub_lang = preferred_sub_lang.strip().lower()

        with self.db.transaction() as conn:
            canonical_name = cleaned
            target_cf = cleaned.casefold()
            for candidate in conn.execute("SELECT series_name FROM series_preferences").fetchall():
                if str(candidate["series_name"]).casefold() == target_cf:
                    canonical_name = str(candidate["series_name"])
                    break

            conn.execute(
                """
                INSERT INTO series_preferences (
                    series_name, preferred_audio_lang, preferred_sub_lang, skip_intro_sec
                ) VALUES (?, ?, ?, ?)
                ON CONFLICT(series_name) DO UPDATE SET
                    preferred_audio_lang = excluded.preferred_audio_lang,
                    preferred_sub_lang = excluded.preferred_sub_lang,
                    skip_intro_sec = excluded.skip_intro_sec
                """,
                (canonical_name, audio_lang, sub_lang, intro_sec),
            )
            return SeriesPreference(
                series_name=canonical_name,
                preferred_audio_lang=audio_lang,
                preferred_sub_lang=sub_lang,
                skip_intro_sec=intro_sec,
            )
