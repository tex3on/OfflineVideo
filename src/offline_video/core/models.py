"""Core dataclasses and serialization helpers for OfflineVideo."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Any


@dataclass(slots=True)
class AudioTrackInfo:
    id: int
    lang: str = ""
    title: str = ""
    codec: str = ""
    channels: int = 0  # mapped from mpv "demux-channel-count"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AudioTrackInfo:
        return cls(
            id=int(data.get("id", 0)),
            lang=str(data.get("lang") or ""),
            title=str(data.get("title") or ""),
            codec=str(data.get("codec") or ""),
            channels=int(data.get("channels") or 0),
        )


@dataclass(slots=True)
class EmbeddedSubInfo:
    id: int
    lang: str = ""
    title: str = ""
    codec: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> EmbeddedSubInfo:
        return cls(
            id=int(data.get("id", 0)),
            lang=str(data.get("lang") or ""),
            title=str(data.get("title") or ""),
            codec=str(data.get("codec") or ""),
        )


@dataclass(slots=True)
class LocalSubtitle:
    id: int
    video_id: int
    language_code: str
    language_label: str
    title: str
    file_path: str
    source_provider: str = "local_file"
    created_at: str = ""


@dataclass(slots=True)
class SubtitleStyle:
    font_size: int = 26          # UI px strictly clamped 16..44; mpv sub-font-size = int(font_size * 1.5)
    text_color: str = "#F2F0EC"  # "#F2F0EC" | "#F4D06F" | "#B8BEC8"
    back_opacity: int = 55       # 0..100%
    bottom_margin_pct: int = 10  # 2..30% -> mpv sub-pos = 100 - bottom_margin_pct
    delay_sec: float = 0.0       # -300.0..+300.0s
    speed: float = 1.0           # 0.80..1.25x -> mpv sub-speed

    def clamped(self) -> SubtitleStyle:
        font_size = max(16, min(44, int(self.font_size)))
        text_color = str(self.text_color or "#F2F0EC").strip()
        if not text_color.startswith("#") or len(text_color) not in (4, 7, 9):
            text_color = "#F2F0EC"
        back_opacity = max(0, min(100, int(self.back_opacity)))
        bottom_margin_pct = max(2, min(30, int(self.bottom_margin_pct)))
        delay_sec = max(-300.0, min(300.0, round(float(self.delay_sec), 2)))
        speed = max(0.80, min(1.25, round(float(getattr(self, "speed", 1.0) or 1.0), 4)))
        return SubtitleStyle(
            font_size=font_size,
            text_color=text_color,
            back_opacity=back_opacity,
            bottom_margin_pct=bottom_margin_pct,
            delay_sec=delay_sec,
            speed=speed,
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self.clamped())

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> SubtitleStyle:
        if not isinstance(data, dict):
            return cls()
        return cls(
            font_size=int(data.get("font_size", 26)),
            text_color=str(data.get("text_color", "#F2F0EC")),
            back_opacity=int(data.get("back_opacity", 55)),
            bottom_margin_pct=int(data.get("bottom_margin_pct", 10)),
            delay_sec=float(data.get("delay_sec", 0.0)),
            speed=float(data.get("speed", 1.0)),
        ).clamped()


@dataclass(slots=True)
class ProbeResult:
    duration_sec: float = 0.0
    container: str = ""
    video_codec: str = ""
    width: int = 0
    height: int = 0
    file_size_bytes: int = 0
    audio_tracks: list[AudioTrackInfo] = field(default_factory=list)
    embedded_subs: list[EmbeddedSubInfo] = field(default_factory=list)
    fps: float = 0.0


@dataclass(slots=True)
class VideoItem:
    id: int
    file_path: str
    original_filename: str
    display_title: str
    media_type: str = "movie"
    series_name: str = ""
    season_number: int | None = None
    episode_number: int | None = None
    duration_sec: float = 0.0
    file_size_bytes: int = 0
    container: str = ""
    video_codec: str = ""
    width: int = 0
    height: int = 0
    audio_tracks: list[AudioTrackInfo] = field(default_factory=list)
    embedded_subs: list[EmbeddedSubInfo] = field(default_factory=list)
    audio_label: str = ""
    thumbnail_path: str = ""
    added_at: str = ""
    last_watched_at: str | None = None
    playback_position_sec: float = 0.0
    playback_speed: float = 1.0
    selected_audio_track_id: int | None = None
    selected_subtitle_key: str = ""
    is_completed: bool = False
    file_exists: bool = True
    is_favorite: bool = False
    user_rating: int | None = None          # 1..5 or None
    user_note: str = ""
    hide_from_continue: bool = False
    selected_secondary_subtitle_key: str = ""
    fps: float = 0.0


@dataclass(slots=True)
class VideoBookmark:
    id: int
    video_id: int
    position_sec: float
    label: str = ""
    note: str = ""
    created_at: str = ""


@dataclass(slots=True)
class Collection:
    id: int
    name: str
    description: str = ""
    created_at: str = ""
    item_count: int = 0


@dataclass(slots=True)
class WatchHistoryEntry:
    id: int
    video_id: int
    display_title: str
    series_name: str = ""
    season_number: int | None = None
    episode_number: int | None = None
    watched_at: str = ""
    position_sec: float = 0.0
    watched_seconds: float = 0.0


@dataclass(slots=True)
class WatchedFolder:
    id: int
    folder_path: str
    auto_scan: bool = True
    last_scanned_at: str | None = None
    exists: bool = True


@dataclass(slots=True)
class SeriesPreference:
    series_name: str
    preferred_audio_lang: str = ""
    preferred_sub_lang: str = ""
    skip_intro_sec: int = 85


@dataclass(slots=True)
class ProfileStats:
    total_watched_seconds: float = 0.0
    completed_movies: int = 0
    completed_episodes: int = 0
    total_bookmarks: int = 0
    rated_count: int = 0
    favorites_count: int = 0


@dataclass(slots=True)
class SeriesGroup:
    series_name: str
    seasons: dict[int, list[VideoItem]]
    total_episodes: int


@dataclass(slots=True)
class SubtitleCandidate:
    provider: str
    language_code: str
    language_label: str
    title: str
    download_url: str
    file_format: str = "srt"
    release_info: str = ""
    rating: float = 0.0
    confidence_score: float = 0.0
    confidence_tier: str = ""
    match_reasons: list[str] = field(default_factory=list)
    is_best_match: bool = False
    imdb_id: str = ""
    matched_season: int | None = None
    matched_episode: int | None = None
    fps: float | None = None
    hash_matched: bool = False


def serialize_audio_tracks(tracks: list[AudioTrackInfo]) -> str:
    return json.dumps([t.to_dict() for t in tracks], ensure_ascii=False)


def deserialize_audio_tracks(raw_json: str) -> list[AudioTrackInfo]:
    if not raw_json:
        return []
    try:
        items = json.loads(raw_json)
    except (ValueError, TypeError):
        return []
    if not isinstance(items, list):
        return []
    return [AudioTrackInfo.from_dict(item) for item in items if isinstance(item, dict)]


def serialize_embedded_subs(subs: list[EmbeddedSubInfo]) -> str:
    return json.dumps([s.to_dict() for s in subs], ensure_ascii=False)


def deserialize_embedded_subs(raw_json: str) -> list[EmbeddedSubInfo]:
    if not raw_json:
        return []
    try:
        items = json.loads(raw_json)
    except (ValueError, TypeError):
        return []
    if not isinstance(items, list):
        return []
    return [EmbeddedSubInfo.from_dict(item) for item in items if isinstance(item, dict)]
