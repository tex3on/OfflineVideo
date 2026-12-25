from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import tempfile

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer

# Kino Slate palette (DESIGN_SPEC.md §4)
BG_CANVAS = "#111214"
BG_SURFACE = "#181A1E"
BG_CARD_HOVER = "#1D2026"
BG_ELEVATED = "#202329"
BG_ELEVATED_HOVER = "#262A31"
BG_PLAYER_HUD = "rgba(17, 18, 20, 0.88)"
BORDER_HAIRLINE = "#2A2E35"
BORDER_HOVER = "#404652"
BORDER_FOCUS = "#E2A84B"

TEXT_PRIMARY = "#F2F0EC"
TEXT_SECONDARY = "#9CA2AC"
TEXT_MUTED = "#848B96"

ACCENT_PRIMARY = "#E2A84B"
ACCENT_HOVER = "#ECBA68"
ACCENT_PRESS = "#C9923B"
ON_ACCENT = "#111214"

# Unified motion tokens (humanized-ui-craft + deck-design-and-motion)
MOTION_PRESS_MS = 95
MOTION_FAST_MS = 140
MOTION_POPOVER_MS = 175
MOTION_PILL_MS = 220
MOTION_VIEW_MS = 230
SPRING_OVERSHOOT = 1.07

STATUS_SUCCESS = "#4EA874"
STATUS_WARNING = "#D99B38"
STATUS_ERROR = "#DF5F5A"

SUBTITLE_COLOR_WHITE = "#F2F0EC"
SUBTITLE_COLOR_YELLOW = "#F4D06F"
SUBTITLE_COLOR_GRAY = "#B8BEC8"

FONT_DISPLAY = '"Segoe UI Variable Display", "Bahnschrift", "Segoe UI", -apple-system, "SF Pro Display", "Helvetica Neue", sans-serif'
FONT_UI = '"Segoe UI Variable Text", "Segoe UI", -apple-system, "SF Pro Text", "Helvetica Neue", sans-serif'
FONT_MONO = '"Cascadia Mono", "Consolas", "SF Mono", "Menlo", monospace'


# Crisp monochrome inline SVGs (24x24 viewBox, 1.5px stroke, zero emojis or generator comments)
ICONS: dict[str, str] = {
    "back": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M15 18l-6-6 6-6"/>'
        "</svg>"
    ),
    "play": (
        '<svg viewBox="0 0 24 24" fill="currentColor" stroke="none">'
        '<path d="M7 5.5v13l11-6.5-11-6.5z"/>'
        "</svg>"
    ),
    "pause": (
        '<svg viewBox="0 0 24 24" fill="currentColor" stroke="none">'
        '<rect x="6.5" y="5" width="4" height="14" rx="1"/>'
        '<rect x="13.5" y="5" width="4" height="14" rx="1"/>'
        "</svg>"
    ),
    "skip_back": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M11 19l-7-7 7-7"/>'
        '<path d="M19 19l-7-7 7-7"/>'
        "</svg>"
    ),
    "skip_forward": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M13 5l7 7-7 7"/>'
        '<path d="M5 5l7 7-7 7"/>'
        "</svg>"
    ),
    "volume": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/>'
        '<path d="M15.5 8.5a5 5 0 0 1 0 7"/>'
        '<path d="M18.5 6a9 9 0 0 1 0 12"/>'
        "</svg>"
    ),
    "volume_mute": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5"/>'
        '<line x1="22" y1="9" x2="16" y2="15"/>'
        '<line x1="16" y1="9" x2="22" y2="15"/>'
        "</svg>"
    ),
    "speed": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M12 14l4-4"/>'
        '<path d="M3.34 17a9.5 9.5 0 1 1 17.32 0"/>'
        "</svg>"
    ),
    "audio_track": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M9 18V5l12-2v13"/>'
        '<circle cx="6" cy="18" r="3"/>'
        '<circle cx="18" cy="16" r="3"/>'
        "</svg>"
    ),
    "subtitles": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<rect x="2" y="5" width="20" height="14" rx="2"/>'
        '<path d="M6 13h4"/>'
        '<path d="M14 13h4"/>'
        '<path d="M6 16h8"/>'
        '<path d="M16 16h2"/>'
        "</svg>"
    ),
    "sliders": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<line x1="4" y1="7" x2="20" y2="7"/>'
        '<line x1="4" y1="17" x2="20" y2="17"/>'
        '<circle cx="9" cy="7" r="2.2" fill="#181A1E"/>'
        '<circle cx="15" cy="17" r="2.2" fill="#181A1E"/>'
        "</svg>"
    ),
    "fullscreen": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<polyline points="15 3 21 3 21 9"/>'
        '<polyline points="9 21 3 21 3 15"/>'
        '<line x1="21" y1="3" x2="14" y2="10"/>'
        '<line x1="3" y1="21" x2="10" y2="14"/>'
        "</svg>"
    ),
    "fullscreen_exit": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<polyline points="4 14 10 14 10 20"/>'
        '<polyline points="20 10 14 10 14 4"/>'
        '<line x1="14" y1="10" x2="21" y2="3"/>'
        '<line x1="3" y1="21" x2="10" y2="14"/>'
        "</svg>"
    ),
    "info": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<circle cx="12" cy="12" r="9"/>'
        '<line x1="12" y1="16" x2="12" y2="12"/>'
        '<line x1="12" y1="8.2" x2="12.01" y2="8.2"/>'
        "</svg>"
    ),
    "plus": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">'
        '<line x1="12" y1="5" x2="12" y2="19"/>'
        '<line x1="5" y1="12" x2="19" y2="12"/>'
        "</svg>"
    ),
    "search": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<circle cx="11" cy="11" r="7"/>'
        '<line x1="20" y1="20" x2="16.2" y2="16.2"/>'
        "</svg>"
    ),
    "grid": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<rect x="3" y="3" width="7" height="7" rx="1"/>'
        '<rect x="14" y="3" width="7" height="7" rx="1"/>'
        '<rect x="14" y="14" width="7" height="7" rx="1"/>'
        '<rect x="3" y="14" width="7" height="7" rx="1"/>'
        "</svg>"
    ),
    "list": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<line x1="8" y1="6" x2="20" y2="6"/>'
        '<line x1="8" y1="12" x2="20" y2="12"/>'
        '<line x1="8" y1="18" x2="20" y2="18"/>'
        '<line x1="4" y1="6" x2="4.01" y2="6"/>'
        '<line x1="4" y1="12" x2="4.01" y2="12"/>'
        '<line x1="4" y1="18" x2="4.01" y2="18"/>'
        "</svg>"
    ),
    "folder": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M3 6a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6z"/>'
        "</svg>"
    ),
    "film": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<rect x="3" y="4" width="18" height="16" rx="2"/>'
        '<line x1="7" y1="4" x2="7" y2="20"/>'
        '<line x1="17" y1="4" x2="17" y2="20"/>'
        '<line x1="3" y1="9" x2="7" y2="9"/>'
        '<line x1="3" y1="15" x2="7" y2="15"/>'
        '<line x1="17" y1="9" x2="21" y2="9"/>'
        '<line x1="17" y1="15" x2="21" y2="15"/>'
        "</svg>"
    ),
    "tv": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<rect x="3" y="6" width="18" height="13" rx="2"/>'
        '<path d="M8 21h8"/>'
        '<path d="M12 19v2"/>'
        "</svg>"
    ),
    "check": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'
        '<polyline points="20 6 9 17 4 12"/>'
        "</svg>"
    ),
    "warning": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/>'
        '<line x1="12" y1="9" x2="12" y2="13"/>'
        '<line x1="12" y1="17" x2="12.01" y2="17"/>'
        "</svg>"
    ),
    "error": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<circle cx="12" cy="12" r="9"/>'
        '<line x1="15" y1="9" x2="9" y2="15"/>'
        '<line x1="9" y1="9" x2="15" y2="15"/>'
        "</svg>"
    ),
    "trash": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<polyline points="3 6 5 6 21 6"/>'
        '<path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/>'
        '<path d="M10 11v6"/>'
        '<path d="M14 11v6"/>'
        '<path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/>'
        "</svg>"
    ),
    "edit": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M12 20h9"/>'
        '<path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4 12.5-12.5z"/>'
        "</svg>"
    ),
    "link": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71"/>'
        '<path d="M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71"/>'
        "</svg>"
    ),
    "close": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">'
        '<line x1="18" y1="6" x2="6" y2="18"/>'
        '<line x1="6" y1="6" x2="18" y2="18"/>'
        "</svg>"
    ),
    "clock": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<circle cx="12" cy="12" r="9"/>'
        '<polyline points="12 7 12 12 15.5 14"/>'
        "</svg>"
    ),
    "bookmark": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M19 21l-7-5-7 5V5a2 2 0 0 1 2-2h10a2 2 0 0 1 2 2z"/>'
        "</svg>"
    ),
    "moon": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/>'
        "</svg>"
    ),
    "chevron_down": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">'
        '<polyline points="6 9 12 15 18 9"/>'
        "</svg>"
    ),
    "chevron_right": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round">'
        '<polyline points="9 18 15 12 9 6"/>'
        "</svg>"
    ),
    "refresh": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<polyline points="23 4 23 10 17 10"/>'
        '<path d="M20.49 15a9 9 0 1 1-2.12-9.36L23 10"/>'
        "</svg>"
    ),
    "keyboard": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<rect x="2" y="5" width="20" height="14" rx="2"/>'
        '<line x1="6" y1="9" x2="6.01" y2="9"/>'
        '<line x1="10" y1="9" x2="10.01" y2="9"/>'
        '<line x1="14" y1="9" x2="14.01" y2="9"/>'
        '<line x1="18" y1="9" x2="18.01" y2="9"/>'
        '<line x1="7" y1="15" x2="17" y2="15"/>'
        "</svg>"
    ),
    "upload": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>'
        '<polyline points="17 8 12 3 7 8"/>'
        '<line x1="12" y1="3" x2="12" y2="15"/>'
        "</svg>"
    ),
    "download": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/>'
        '<polyline points="7 10 12 15 17 10"/>'
        '<line x1="12" y1="15" x2="12" y2="3"/>'
        "</svg>"
    ),
    "star": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<polygon points="12 3 14.9 8.8 21.3 9.7 16.6 14.2 17.7 20.6 12 17.6 6.3 20.6 7.4 14.2 2.7 9.7 9.1 8.8 12 3"/>'
        "</svg>"
    ),
    "star_filled": (
        '<svg viewBox="0 0 24 24" fill="currentColor" stroke="currentColor" '
        'stroke-width="1.2" stroke-linecap="round" stroke-linejoin="round">'
        '<polygon points="12 3 14.9 8.8 21.3 9.7 16.6 14.2 17.7 20.6 12 17.6 6.3 20.6 7.4 14.2 2.7 9.7 9.1 8.8 12 3"/>'
        "</svg>"
    ),
    "eye_off": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M17.94 17.94A10.94 10.94 0 0 1 12 20c-7 0-11-8-11-8a21.8 21.8 0 0 1 5.06-5.94"/>'
        '<path d="M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a21.8 21.8 0 0 1-3.17 4.41"/>'
        '<line x1="1" y1="1" x2="23" y2="23"/>'
        "</svg>"
    ),
    "next_episode": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<polygon points="5 4 15 12 5 20 5 4"/>'
        '<line x1="19" y1="5" x2="19" y2="19"/>'
        "</svg>"
    ),
    "user_profile": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2"/>'
        '<circle cx="12" cy="7" r="4"/>'
        "</svg>"
    ),
    "home": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M3 10.5L12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1v-9.5z"/>'
        "</svg>"
    ),
    "layers": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<polygon points="12 2 2 7 12 12 22 7 12 2"/>'
        '<polyline points="2 12 12 17 22 12"/>'
        '<polyline points="2 17 12 22 22 17"/>'
        "</svg>"
    ),
    "camera": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<path d="M23 19a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h4l2-3h6l2 3h4a2 2 0 0 1 2 2z"/>'
        '<circle cx="12" cy="13" r="4"/>'
        "</svg>"
    ),
    "repeat": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<polyline points="17 1 21 5 17 9"/>'
        '<path d="M3 11V9a4 4 0 0 1 4-4h14"/>'
        '<polyline points="7 23 3 19 7 15"/>'
        '<path d="M21 13v2a4 4 0 0 1-4 4H3"/>'
        "</svg>"
    ),
    "shuffle": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<polyline points="16 3 21 3 21 8"/>'
        '<line x1="4" y1="20" x2="21" y2="3"/>'
        '<polyline points="21 16 21 21 16 21"/>'
        '<line x1="15" y1="15" x2="21" y2="21"/>'
        '<line x1="4" y1="4" x2="9" y2="9"/>'
        "</svg>"
    ),
    "queue": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<line x1="8" y1="6" x2="21" y2="6"/>'
        '<line x1="8" y1="12" x2="21" y2="12"/>'
        '<line x1="8" y1="18" x2="15" y2="18"/>'
        '<polyline points="3 6 4 7 6 5"/>'
        '<polyline points="3 12 4 13 6 11"/>'
        "</svg>"
    ),
    "skip_intro": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">'
        '<polygon points="4 5 12 12 4 19 4 5"/>'
        '<polygon points="12 5 20 12 12 19 12 5"/>'
        '<line x1="21" y1="5" x2="21" y2="19"/>'
        "</svg>"
    ),
    "arrow_up": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">'
        '<polyline points="18 15 12 9 6 15"/>'
        "</svg>"
    ),
    "arrow_down": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">'
        '<polyline points="6 9 12 15 18 9"/>'
        "</svg>"
    ),
    "minus": (
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" '
        'stroke-width="1.85" stroke-linecap="round" stroke-linejoin="round">'
        '<line x1="5" y1="12" x2="19" y2="12"/>'
        "</svg>"
    ),
}


@lru_cache(maxsize=256)
def render_svg_pixmap(
    svg_markup: str,
    size: int = 20,
    color: str = TEXT_PRIMARY,
    dpr: float = 2.0,
) -> QPixmap:
    tinted = svg_markup.replace("currentColor", color)
    px_size = max(1, int(round(size * dpr)))
    pixmap = QPixmap(px_size, px_size)
    pixmap.fill(Qt.GlobalColor.transparent)

    renderer = QSvgRenderer(QByteArray(tinted.encode("utf-8")))
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    renderer.render(painter, QRectF(0, 0, px_size, px_size))
    painter.end()
    pixmap.setDevicePixelRatio(dpr)
    return pixmap


def render_svg_icon(name: str, size: int = 18, color: str = TEXT_PRIMARY) -> QIcon:
    markup = ICONS.get(name, ICONS["film"])
    icon = QIcon()
    icon.addPixmap(render_svg_pixmap(markup, size=size, color=color, dpr=2.0))
    return icon


def _draw_fallback_logo(size: int, color: str | None = None, dpr: float = 2.0) -> QPixmap:
    """Crisp geometric 'Suspended Frame' fallback if logo assets are absent at import time."""
    px_size = max(1, int(round(size * dpr)))
    pixmap = QPixmap(px_size, px_size)
    pixmap.fill(Qt.GlobalColor.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    scale = px_size / 64.0
    painter.scale(scale, scale)

    arch_color = QColor(color if color else TEXT_PRIMARY)
    pen = QPen(arch_color)
    pen.setWidthF(5.5)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    arch = QPainterPath()
    arch.moveTo(12, 52)
    arch.cubicTo(12, 24, 21, 12, 32, 12)
    arch.cubicTo(43, 12, 52, 24, 52, 52)
    painter.drawPath(arch)

    tri_color = QColor(color if color else ACCENT_PRIMARY)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(tri_color)
    tri = QPainterPath()
    tri.moveTo(27.5, 29.0)
    tri.lineTo(40.5, 36.5)
    tri.lineTo(27.5, 44.0)
    tri.closeSubpath()
    painter.drawPath(tri)

    painter.end()
    pixmap.setDevicePixelRatio(dpr)
    return pixmap


def load_logo_pixmap(
    logo_dir: Path | None,
    filename: str = "logo.svg",
    size: int = 24,
    color: str | None = None,
    dpr: float = 2.0,
) -> QPixmap:
    if logo_dir is not None:
        svg_path = logo_dir / filename
        if svg_path.exists():
            try:
                raw = svg_path.read_text(encoding="utf-8")
                if color:
                    raw = raw.replace("currentColor", color)
                px_size = max(1, int(round(size * dpr)))
                pixmap = QPixmap(px_size, px_size)
                pixmap.fill(Qt.GlobalColor.transparent)
                renderer = QSvgRenderer(QByteArray(raw.encode("utf-8")))
                if renderer.isValid():
                    painter = QPainter(pixmap)
                    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
                    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
                    renderer.render(painter, QRectF(0, 0, px_size, px_size))
                    painter.end()
                    pixmap.setDevicePixelRatio(dpr)
                    return pixmap
            except OSError:
                pass
    return _draw_fallback_logo(size=size, color=color, dpr=dpr)


def format_duration(seconds: float) -> str:
    total = max(0, int(round(seconds)))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def format_remaining_ru(remaining_sec: float) -> str:
    total = max(0, int(round(remaining_sec)))
    if total < 60:
        return "Осталось менее 1 мин"
    minutes = total // 60
    hours, mins = divmod(minutes, 60)
    if hours > 0:
        if mins > 0:
            return f"Осталось {hours} ч {mins} мин"
        return f"Осталось {hours} ч"
    return f"Осталось {mins} мин"


def format_file_size(num_bytes: int) -> str:
    if num_bytes <= 0:
        return "0 МБ"
    mb = num_bytes / (1024 * 1024)
    if mb >= 1024:
        return f"{mb / 1024:.2f} ГБ"
    return f"{mb:.1f} МБ"


@lru_cache(maxsize=1)
def _ensure_control_arrow_svgs() -> tuple[str, str]:
    out_dir = Path(tempfile.gettempdir()) / "offline_video_qss_icons"
    out_dir.mkdir(parents=True, exist_ok=True)
    up_path = out_dir / "arrow_up.svg"
    down_path = out_dir / "arrow_down.svg"
    up_svg = ICONS["arrow_up"].replace("currentColor", TEXT_SECONDARY).replace("<svg ", '<svg width="12" height="12" ', 1)
    down_svg = ICONS["arrow_down"].replace("currentColor", TEXT_SECONDARY).replace("<svg ", '<svg width="12" height="12" ', 1)
    if not up_path.exists() or up_path.read_text(encoding="utf-8") != up_svg:
        up_path.write_text(up_svg, encoding="utf-8")
    if not down_path.exists() or down_path.read_text(encoding="utf-8") != down_svg:
        down_path.write_text(down_svg, encoding="utf-8")
    return up_path.as_posix(), down_path.as_posix()


@lru_cache(maxsize=1)
def _ensure_checkbox_check_svg() -> str:
    out_dir = Path(tempfile.gettempdir()) / "offline_video_qss_icons"
    out_dir.mkdir(parents=True, exist_ok=True)
    check_path = out_dir / "checkbox_check.svg"
    check_svg = (
        f'<svg width="12" height="12" xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="0 0 24 24" fill="none" stroke="{ON_ACCENT}" stroke-width="3.1" '
        f'stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>'
    )
    if not check_path.exists() or check_path.read_text(encoding="utf-8") != check_svg:
        check_path.write_text(check_svg, encoding="utf-8")
    return check_path.as_posix()


def build_app_stylesheet() -> str:
    up_svg, down_svg = _ensure_control_arrow_svgs()
    check_svg = _ensure_checkbox_check_svg()
    return f"""
    QMainWindow, QDialog {{
        background-color: {BG_CANVAS};
        color: {TEXT_PRIMARY};
        font-family: {FONT_UI};
        font-size: 14px;
    }}
    QWidget {{
        color: {TEXT_PRIMARY};
        font-family: {FONT_UI};
        font-size: 14px;
    }}
    QScrollArea {{
        background-color: transparent;
        border: none;
    }}
    QScrollArea > QWidget > QWidget {{
        background-color: transparent;
    }}
    QLabel {{
        background-color: transparent;
        color: {TEXT_PRIMARY};
    }}
    QLabel[role="h1"] {{
        font-family: {FONT_DISPLAY};
        font-size: 22px;
        font-weight: 600;
        color: {TEXT_PRIMARY};
    }}
    QLabel[role="h2"] {{
        font-family: {FONT_DISPLAY};
        font-size: 17px;
        font-weight: 600;
        color: {TEXT_PRIMARY};
    }}
    QLabel[role="section"] {{
        font-family: {FONT_UI};
        font-size: 14px;
        font-weight: 600;
        color: {TEXT_PRIMARY};
    }}
    QLabel[role="muted"] {{
        font-size: 12px;
        color: {TEXT_SECONDARY};
    }}
    QLabel[role="hint"] {{
        font-size: 12px;
        color: {TEXT_MUTED};
    }}
    QLabel[role="mono"] {{
        font-family: {FONT_MONO};
        font-size: 13px;
        color: {TEXT_PRIMARY};
    }}
    QPushButton {{
        background-color: {BG_ELEVATED};
        color: {TEXT_PRIMARY};
        border: 1px solid {BORDER_HAIRLINE};
        border-radius: 7px;
        padding: 7px 14px;
        font-size: 13px;
        font-weight: 500;
        min-height: 20px;
    }}
    QPushButton:hover {{
        background-color: {BG_ELEVATED_HOVER};
        border-color: {BORDER_HOVER};
    }}
    QPushButton:pressed {{
        background-color: {BG_SURFACE};
        padding-top: 8px;
        padding-bottom: 6px;
    }}
    QPushButton:focus-visible {{
        border: 2px solid {BORDER_FOCUS};
    }}
    QPushButton:disabled {{
        color: {TEXT_MUTED};
        border-color: {BORDER_HAIRLINE};
        background-color: {BG_SURFACE};
    }}
    QPushButton[variant="primary"] {{
        background-color: {ACCENT_PRIMARY};
        color: {ON_ACCENT};
        border: 1px solid {ACCENT_PRIMARY};
        font-weight: 600;
    }}
    QPushButton[variant="primary"]:hover {{
        background-color: {ACCENT_HOVER};
        border-color: {ACCENT_HOVER};
    }}
    QPushButton[variant="primary"]:pressed {{
        background-color: {ACCENT_PRESS};
        border-color: {ACCENT_PRESS};
        padding-top: 8px;
        padding-bottom: 6px;
    }}
    QPushButton[variant="primary"]:disabled {{
        background-color: {BG_ELEVATED};
        color: {TEXT_MUTED};
        border-color: {BORDER_HAIRLINE};
    }}
    QPushButton[variant="ghost"] {{
        background-color: transparent;
        color: {TEXT_SECONDARY};
        border: 1px solid transparent;
    }}
    QPushButton[variant="ghost"]:hover {{
        background-color: {BG_ELEVATED};
        color: {TEXT_PRIMARY};
        border-color: {BORDER_HAIRLINE};
    }}
    QPushButton[variant="danger"] {{
        background-color: {BG_ELEVATED};
        color: {STATUS_ERROR};
        border: 1px solid {BORDER_HAIRLINE};
    }}
    QPushButton[variant="danger"]:hover {{
        border-color: {STATUS_ERROR};
        background-color: rgba(223, 95, 90, 0.12);
    }}
    QPushButton[compact_hud="true"] {{
        padding: 5px 9px;
        font-size: 12px;
    }}
    QPushButton[segmented="true"] {{
        background-color: transparent;
        color: {TEXT_SECONDARY};
        border: 1px solid transparent;
        border-radius: 6px;
        min-height: 18px;
        padding: 5px 12px;
        font-size: 13px;
        font-weight: 500;
    }}
    QPushButton[segmented="true"]:hover {{
        color: {TEXT_PRIMARY};
        background-color: {BG_ELEVATED};
    }}
    QPushButton[segmented="true"][active="true"] {{
        background-color: {BG_ELEVATED};
        color: {TEXT_PRIMARY};
        border: 1px solid {BORDER_HOVER};
        font-weight: 600;
    }}
    QLineEdit, QSpinBox, QComboBox {{
        background-color: {BG_ELEVATED};
        color: {TEXT_PRIMARY};
        border: 1px solid {BORDER_HAIRLINE};
        border-radius: 7px;
        padding: 6px 10px;
        min-height: 22px;
        font-size: 13px;
        selection-background-color: {ACCENT_PRIMARY};
        selection-color: {ON_ACCENT};
    }}
    QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{
        border: 2px solid {BORDER_FOCUS};
    }}
    QComboBox {{
        padding-right: 26px;
    }}
    QComboBox::drop-down {{
        subcontrol-origin: padding;
        subcontrol-position: center right;
        border: none;
        width: 22px;
    }}
    QComboBox::down-arrow {{
        image: url({down_svg});
        width: 12px;
        height: 12px;
    }}
    QSpinBox {{
        padding-right: 24px;
    }}
    QSpinBox::up-button {{
        subcontrol-origin: border;
        subcontrol-position: top right;
        width: 20px;
        border: none;
        border-left: 1px solid {BORDER_HAIRLINE};
        border-top-right-radius: 6px;
        background-color: transparent;
    }}
    QSpinBox::down-button {{
        subcontrol-origin: border;
        subcontrol-position: bottom right;
        width: 20px;
        border: none;
        border-left: 1px solid {BORDER_HAIRLINE};
        border-top: 1px solid {BORDER_HAIRLINE};
        border-bottom-right-radius: 6px;
        background-color: transparent;
    }}
    QSpinBox::up-button:hover, QSpinBox::down-button:hover {{
        background-color: {BG_ELEVATED_HOVER};
    }}
    QSpinBox::up-arrow {{
        image: url({up_svg});
        width: 10px;
        height: 10px;
    }}
    QSpinBox::down-arrow {{
        image: url({down_svg});
        width: 10px;
        height: 10px;
    }}
    QComboBox QAbstractItemView {{
        background-color: {BG_ELEVATED};
        color: {TEXT_PRIMARY};
        border: 1px solid {BORDER_HAIRLINE};
        selection-background-color: {BG_ELEVATED_HOVER};
        selection-color: {ACCENT_PRIMARY};
        outline: none;
    }}
    QCheckBox {{
        spacing: 8px;
        color: {TEXT_PRIMARY};
        font-size: 13px;
    }}
    QCheckBox::indicator {{
        width: 16px;
        height: 16px;
        border-radius: 4px;
        border: 1px solid {BORDER_HOVER};
        background-color: {BG_ELEVATED};
    }}
    QCheckBox::indicator:hover {{
        border-color: {ACCENT_PRIMARY};
    }}
    QCheckBox::indicator:checked {{
        background-color: {ACCENT_PRIMARY};
        border-color: {ACCENT_PRIMARY};
        image: url({check_svg});
    }}
    QRadioButton {{
        spacing: 8px;
        color: {TEXT_PRIMARY};
        font-size: 13px;
    }}
    QRadioButton::indicator {{
        width: 16px;
        height: 16px;
        border-radius: 8px;
        border: 1px solid #3A3F48;
        background-color: {BG_ELEVATED};
    }}
    QRadioButton::indicator:hover {{
        border-color: {ACCENT_PRIMARY};
    }}
    QRadioButton::indicator:checked {{
        border: 4px solid {ACCENT_PRIMARY};
        background-color: {BG_CANVAS};
    }}
    QSlider::groove:horizontal {{
        height: 4px;
        background: {BORDER_HAIRLINE};
        border-radius: 2px;
    }}
    QSlider::sub-page:horizontal {{
        background: {ACCENT_PRIMARY};
        border-radius: 2px;
    }}
    QSlider::handle:horizontal {{
        background: {TEXT_PRIMARY};
        border: 2px solid {ACCENT_PRIMARY};
        width: 12px;
        height: 12px;
        margin: -5px 0;
        border-radius: 7px;
    }}
    QScrollBar:vertical {{
        background: transparent;
        width: 8px;
        margin: 2px;
    }}
    QScrollBar::handle:vertical {{
        background: {BORDER_HAIRLINE};
        border-radius: 4px;
        min-height: 32px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: {BORDER_HOVER};
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
        background: none;
        height: 0px;
    }}
    QScrollBar:horizontal {{
        background: transparent;
        height: 8px;
        margin: 2px;
    }}
    QScrollBar::handle:horizontal {{
        background: {BORDER_HAIRLINE};
        border-radius: 4px;
        min-width: 32px;
    }}
    QScrollBar::handle:horizontal:hover {{
        background: {BORDER_HOVER};
    }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
    QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
        background: none;
        width: 0px;
    }}
    QMenu {{
        background-color: {BG_ELEVATED};
        color: {TEXT_PRIMARY};
        border: 1px solid {BORDER_HAIRLINE};
        border-radius: 8px;
        padding: 4px;
    }}
    QMenu::item {{
        padding: 7px 14px;
        border-radius: 5px;
        font-size: 13px;
    }}
    QMenu::item:selected {{
        background-color: {BG_ELEVATED_HOVER};
        color: {ACCENT_PRIMARY};
    }}
    QMenu::separator {{
        height: 1px;
        background-color: {BORDER_HAIRLINE};
        margin: 4px 8px;
    }}
    QToolTip {{
        background-color: {BG_ELEVATED};
        color: {TEXT_PRIMARY};
        border: 1px solid {BORDER_HAIRLINE};
        padding: 4px 8px;
        font-size: 12px;
    }}
    QFrame#LocalSubRow {{
        background-color: {BG_SURFACE};
        border: 1px solid {BORDER_HAIRLINE};
        border-radius: 7px;
    }}
    """
