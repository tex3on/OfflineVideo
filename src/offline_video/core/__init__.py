"""Core domain models, filename parser, SQLite persistence, and library service."""

from offline_video.core.database import Database
from offline_video.core.library_service import LibraryService
from offline_video.core.models import (
    AudioTrackInfo,
    Collection,
    EmbeddedSubInfo,
    LocalSubtitle,
    ProbeResult,
    ProfileStats,
    SeriesGroup,
    SeriesPreference,
    SubtitleCandidate,
    SubtitleStyle,
    VideoBookmark,
    VideoItem,
    WatchedFolder,
    WatchHistoryEntry,
)
from offline_video.core.parser import ParsedFilename, parse_filename

__all__ = [
    "AudioTrackInfo",
    "Collection",
    "Database",
    "EmbeddedSubInfo",
    "LibraryService",
    "LocalSubtitle",
    "ParsedFilename",
    "ProbeResult",
    "ProfileStats",
    "SeriesGroup",
    "SeriesPreference",
    "SubtitleCandidate",
    "SubtitleStyle",
    "VideoBookmark",
    "VideoItem",
    "WatchedFolder",
    "WatchHistoryEntry",
    "parse_filename",
]
