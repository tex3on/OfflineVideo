from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Iterable

from PySide6.QtCore import QEvent, QObject, QRunnable, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QPixmap, QResizeEvent, QShowEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from offline_video import config
from offline_video.core.library_service import LibraryService
from offline_video.core.models import ProbeResult, SeriesGroup, VideoItem
from offline_video.media.prober import MediaProber
from offline_video.ui import i18n, theme
from offline_video.ui.widgets import (
    ElidedLabel,
    EmptyStateWidget,
    HairlineDivider,
    StatusBadge,
    SvgIconButton,
    UNDO_TOAST_DURATION_MS,
    find_undo_host,
)


class _ImportSignals(QObject):
    progress = Signal(int, int, str)
    item_imported = Signal(int)
    finished = Signal(int, int)


class ImportFilesWorker(QRunnable):
    """Background QRunnable recursively scanning, probing, and thumbnailing video files."""

    def __init__(
        self,
        library_service: LibraryService,
        paths: Iterable[Path],
        folder_id: int = 0,
    ) -> None:
        super().__init__()
        self.library_service = library_service
        self._paths = [Path(p) for p in paths]
        self._folder_id = folder_id
        self.signals = _ImportSignals()

    def run(self) -> None:
        supported = {ext.lower() for ext in config.SUPPORTED_VIDEO_EXTS}
        files: list[Path] = []
        seen: set[str] = set()

        for raw in self._paths:
            if raw.is_dir():
                for child in sorted(raw.rglob("*"), key=lambda p: str(p).casefold()):
                    if child.is_file() and child.suffix.lower() in supported:
                        key = str(child.resolve(strict=False)).casefold()
                        if key not in seen:
                            seen.add(key)
                            files.append(child)
            elif raw.is_file() and raw.suffix.lower() in supported:
                key = str(raw.resolve(strict=False)).casefold()
                if key not in seen:
                    seen.add(key)
                    files.append(raw)

        thumbs_dir = self.library_service.data_dir / "thumbnails"
        thumbs_dir.mkdir(parents=True, exist_ok=True)
        total = len(files)
        added = 0

        for idx, file_path in enumerate(files, start=1):
            self.signals.progress.emit(idx, total, file_path.name)
            probe: ProbeResult | None = None
            try:
                probe = MediaProber.probe_file(file_path)
            except Exception:
                probe = None

            digest = hashlib.sha1(str(file_path).encode("utf-8", errors="ignore")).hexdigest()[:16]
            thumb_out = thumbs_dir / f"{digest}.jpg"
            existing_item = self.library_service.get_video_by_path(file_path)
            size_changed = (
                existing_item is not None
                and probe is not None
                and existing_item.file_size_bytes > 0
                and probe.file_size_bytes > 0
                and existing_item.file_size_bytes != probe.file_size_bytes
            )
            thumb_path_str = str(thumb_out) if (thumb_out.exists() and not size_changed) else ""
            if not thumb_path_str:
                try:
                    dur = probe.duration_sec if probe is not None else 0.0
                    if MediaProber.extract_thumbnail(file_path, thumb_out, duration_sec=dur):
                        thumb_path_str = str(thumb_out)
                except Exception:
                    thumb_path_str = str(thumb_out) if thumb_out.exists() else ""

            try:
                item = self.library_service.add_file(
                    file_path,
                    probe_result=probe,
                    thumbnail_path=thumb_path_str,
                )
                added += 1
                self.signals.item_imported.emit(item.id)
            except Exception:
                pass

        if self._folder_id and hasattr(self.library_service, "touch_watched_folder_scanned"):
            try:
                self.library_service.touch_watched_folder_scanned(self._folder_id)
            except Exception:
                pass

        self.signals.finished.emit(added, self._folder_id)


def _load_thumb_pixmap(thumb_path: str, width: int, height: int) -> QPixmap | None:
    if not thumb_path:
        return None
    p = Path(thumb_path)
    if not p.exists():
        return None
    pm = QPixmap(str(p))
    if pm.isNull():
        return None
    return pm.scaled(
        width,
        height,
        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
        Qt.TransformationMode.SmoothTransformation,
    )


def _item_subtitle_line(item: VideoItem, *, include_duration: bool = True) -> str:
    if not item.file_exists:
        return i18n.tr("item.missing")
    parts: list[str] = []
    if item.media_type == "series" and item.season_number is not None and item.episode_number is not None:
        parts.append(i18n.tr("item.season_ep", s=item.season_number, e=item.episode_number))
    if item.playback_position_sec > 0.5 and not item.is_completed and item.duration_sec > item.playback_position_sec:
        parts.append(i18n.format_remaining(item.duration_sec - item.playback_position_sec))
    elif item.is_completed:
        parts.append(i18n.tr("item.watched"))
    elif include_duration and item.duration_sec > 0.0:
        parts.append(theme.format_duration(item.duration_sec))
    if getattr(item, "user_rating", None):
        parts.append(i18n.tr("item.rating", r=item.user_rating))
    if parts:
        return " | ".join(parts)
    return item.container.upper() if include_duration else ""


_TRAILING_EP_CODE_RE = re.compile(r"^(?P<prefix>.*?)(?:\s+|^)(?P<code>S\d{1,2}E\d{1,3})$", re.IGNORECASE)


def _split_episode_title(item: VideoItem) -> tuple[str, str]:
    """Return (series_title_to_elide, always_visible_episode_code) for series episode items."""
    raw = (item.display_title or "").strip()
    if (
        item.media_type == "series"
        and item.season_number is not None
        and item.episode_number is not None
        and int(item.season_number) > 0
        and int(item.episode_number) > 0
    ):
        ep_code = f"S{int(item.season_number):02d}E{int(item.episode_number):02d}"
        m = _TRAILING_EP_CODE_RE.match(raw)
        if m is not None:
            prefix = m.group("prefix").strip() or item.series_name.strip()
            return (prefix, ep_code)
        if raw.casefold() == ep_code.casefold():
            return (item.series_name.strip(), ep_code)
        prefix = raw or item.series_name.strip()
        return (prefix, ep_code)

    m = _TRAILING_EP_CODE_RE.match(raw)
    if m is not None and m.group("prefix").strip():
        return (m.group("prefix").strip(), m.group("code").upper())
    return (raw, "")


class VideoCard(QFrame):
    """16:9 Kino Slate media item card with subtle hover border and zero card-soup."""

    play_requested = Signal(int)
    info_requested = Signal(int)
    context_action = Signal(str, int)

    def __init__(
        self,
        item: VideoItem,
        *,
        card_width: int = 260,
        show_dismiss_continue: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.item = item
        self.setFixedWidth(card_width)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setObjectName("VideoCard")
        self._pressed = False
        self._apply_card_style(pressed=False)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 10)
        lay.setSpacing(6)

        thumb_h = int(round(card_width * 9 / 16))
        thumb_wrap = QWidget(self)
        thumb_wrap.setObjectName("ThumbWrap")
        thumb_wrap.setFixedSize(card_width - 2, thumb_h)
        thumb_wrap.setStyleSheet(
            "QWidget#ThumbWrap { background-color: #0D0E10; border-top-left-radius: 7px; border-top-right-radius: 7px; }"
        )
        thumb_lbl = QLabel(thumb_wrap)
        thumb_lbl.setGeometry(0, 0, card_width - 2, thumb_h)
        thumb_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pm = _load_thumb_pixmap(item.thumbnail_path, card_width - 2, thumb_h)
        if pm is not None:
            thumb_lbl.setPixmap(pm)
        else:
            thumb_lbl.setPixmap(theme.render_svg_pixmap(theme.ICONS["film"], size=30, color=theme.TEXT_MUTED))

        if item.duration_sec > 0.0 and item.playback_position_sec > 0.5 and not item.is_completed:
            ratio = max(0.02, min(1.0, item.playback_position_sec / item.duration_sec))
            bar_bg = QFrame(thumb_wrap)
            bar_bg.setGeometry(0, thumb_h - 3, card_width - 2, 3)
            bar_bg.setStyleSheet("background-color: rgba(17, 18, 20, 0.75); border: none;")
            bar_fg = QFrame(thumb_wrap)
            bar_fg.setGeometry(0, thumb_h - 3, max(4, int((card_width - 2) * ratio)), 3)
            bar_fg.setStyleSheet(f"background-color: {theme.ACCENT_PRIMARY}; border: none;")

        if show_dismiss_continue:
            dismiss_btn = SvgIconButton(
                "close",
                icon_size=13,
                min_size=(26, 26),
                tooltip=i18n.tr("tip.hide_continue"),
                parent=thumb_wrap,
            )
            dismiss_btn.setGeometry(card_width - 34, 6, 26, 26)
            dismiss_btn.setStyleSheet("background-color: rgba(17, 18, 20, 0.84); border-radius: 13px; border: 1px solid #2A2E35;")
            dismiss_btn.clicked.connect(lambda: self.context_action.emit("hide_continue", self.item.id))

        lay.addWidget(thumb_wrap)

        title_row = QHBoxLayout()
        title_row.setContentsMargins(10, 2, 8, 0)
        title_row.setSpacing(4)
        title_prefix, ep_code = _split_episode_title(item)
        title_lbl = ElidedLabel(title_prefix, parent=self, preserved_suffix=ep_code)
        title_lbl.setStyleSheet(f"font-size: 14px; font-weight: 600; color: {theme.TEXT_PRIMARY};")
        self.title_label = title_lbl
        title_row.addWidget(title_lbl, 1)

        fav_btn = SvgIconButton(
            "star_filled" if getattr(item, "is_favorite", False) else "star",
            icon_size=14,
            min_size=(26, 26),
            icon_color=theme.ACCENT_PRIMARY if getattr(item, "is_favorite", False) else theme.TEXT_MUTED,
            tooltip=i18n.tr("nav.favorites"),
            parent=self,
        )
        fav_btn.clicked.connect(lambda _=False, b=fav_btn: self._on_fav_clicked(b))
        title_row.addWidget(fav_btn)

        info_btn = SvgIconButton(
            "info",
            icon_size=14,
            min_size=(26, 26),
            icon_color=theme.TEXT_SECONDARY,
            tooltip=i18n.tr("btn.about_video_full"),
            parent=self,
        )
        info_btn.clicked.connect(lambda: self.info_requested.emit(self.item.id))
        title_row.addWidget(info_btn)
        lay.addLayout(title_row)

        meta_row = QHBoxLayout()
        meta_row.setContentsMargins(10, 0, 10, 0)
        meta_row.setSpacing(6)
        if not item.file_exists:
            badge = StatusBadge(i18n.tr("item.missing"), kind="error", parent=self)
            meta_row.addWidget(badge)
            relink_btn = QPushButton(i18n.escape_mnemonic(i18n.tr("item.relink")), self)
            relink_btn.setStyleSheet("padding: 3px 8px; font-size: 12px;")
            relink_btn.clicked.connect(lambda: self.context_action.emit("relink", self.item.id))
            meta_row.addWidget(relink_btn)
        else:
            sub_lbl = ElidedLabel(_item_subtitle_line(item), parent=self)
            sub_lbl.setProperty("role", "muted")
            meta_row.addWidget(sub_lbl, 1)
        lay.addLayout(meta_row)

    def _apply_card_style(self, *, pressed: bool) -> None:
        border_hover = theme.ACCENT_PRIMARY if pressed else theme.BORDER_HOVER
        bg_hover = theme.BG_SURFACE if pressed else theme.BG_CARD_HOVER
        self.setStyleSheet(
            f"""
            QFrame#VideoCard {{
                background-color: {theme.BG_SURFACE};
                border: 1px solid {theme.BORDER_HAIRLINE};
                border-radius: 8px;
            }}
            QFrame#VideoCard:hover {{
                background-color: {bg_hover};
                border: 1px solid {border_hover};
            }}
            """
        )

    def _on_fav_clicked(self, btn: SvgIconButton) -> None:
        def _restore() -> None:
            try:
                btn.setIconSize(QSize(14, 14))
            except RuntimeError:
                pass

        btn.setIconSize(QSize(17, 17))
        QTimer.singleShot(130, _restore)
        self.context_action.emit("toggle_favorite", self.item.id)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressed = True
            self._apply_card_style(pressed=True)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            was_pressed = self._pressed
            self._pressed = False
            self._apply_card_style(pressed=False)
            if was_pressed and self.rect().contains(event.position().toPoint()):
                if self.item.file_exists:
                    self.play_requested.emit(self.item.id)
                else:
                    self.info_requested.emit(self.item.id)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        menu = _build_video_context_menu(self.item, self, self.context_action.emit)
        menu.exec(event.globalPos())


class VideoListRow(QFrame):
    """Compact table row for list view and episode lists."""

    play_requested = Signal(int)
    info_requested = Signal(int)
    context_action = Signal(str, int)

    def __init__(self, item: VideoItem, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.item = item
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setObjectName("VideoListRow")
        self.setStyleSheet(
            f"""
            QFrame#VideoListRow {{
                background-color: {theme.BG_SURFACE};
                border: 1px solid {theme.BORDER_HAIRLINE};
                border-radius: 7px;
            }}
            QFrame#VideoListRow:hover {{
                background-color: {theme.BG_ELEVATED};
                border-color: {theme.BORDER_HOVER};
            }}
            """
        )

        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 8, 10, 8)
        lay.setSpacing(12)

        play_btn = SvgIconButton(
            "play",
            icon_size=14,
            min_size=(32, 32),
            icon_color=theme.ACCENT_PRIMARY if item.file_exists else theme.TEXT_MUTED,
            tooltip=i18n.tr("btn.watch"),
            parent=self,
        )
        play_btn.clicked.connect(lambda: self.play_requested.emit(self.item.id))
        lay.addWidget(play_btn)

        title_prefix, ep_code = _split_episode_title(item)
        title_lbl = ElidedLabel(title_prefix, parent=self, preserved_suffix=ep_code)
        title_lbl.setStyleSheet(f"font-size: 14px; font-weight: 500; color: {theme.TEXT_PRIMARY};")
        self.title_label = title_lbl
        lay.addWidget(title_lbl, 1)

        if not item.file_exists:
            lay.addWidget(StatusBadge(i18n.tr("item.missing"), kind="error", parent=self))
            relink = QPushButton(i18n.escape_mnemonic(i18n.tr("item.relink")), self)
            relink.setStyleSheet("padding: 4px 10px; font-size: 12px;")
            relink.clicked.connect(lambda: self.context_action.emit("relink", self.item.id))
            lay.addWidget(relink)
        else:
            meta_text = _item_subtitle_line(item, include_duration=False)
            if meta_text:
                meta_lbl = QLabel(meta_text, self)
                meta_lbl.setProperty("role", "muted")
                lay.addWidget(meta_lbl)

        dur_lbl = QLabel(theme.format_duration(item.duration_sec), self)
        dur_lbl.setStyleSheet(f"font-family: {theme.FONT_MONO}; font-size: 12px; color: {theme.TEXT_SECONDARY};")
        lay.addWidget(dur_lbl)

        fav_btn = SvgIconButton(
            "star_filled" if getattr(item, "is_favorite", False) else "star",
            icon_size=14,
            min_size=(30, 30),
            icon_color=theme.ACCENT_PRIMARY if getattr(item, "is_favorite", False) else theme.TEXT_MUTED,
            tooltip=i18n.tr("nav.favorites"),
            parent=self,
        )
        fav_btn.clicked.connect(lambda _=False, b=fav_btn: self._on_fav_clicked(b))
        lay.addWidget(fav_btn)

        info_btn = QPushButton(i18n.escape_mnemonic(i18n.tr("btn.about_video")), self)
        info_btn.setStyleSheet("padding: 4px 10px; font-size: 12px;")
        info_btn.clicked.connect(lambda: self.info_requested.emit(self.item.id))
        lay.addWidget(info_btn)

    def mouseDoubleClickEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.item.file_exists:
            self.play_requested.emit(self.item.id)
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def contextMenuEvent(self, event) -> None:  # noqa: N802
        menu = _build_video_context_menu(self.item, self, self.context_action.emit)
        menu.exec(event.globalPos())


def _build_video_context_menu(item: VideoItem, parent: QWidget, emit_fn) -> QMenu:
    menu = QMenu(parent)
    if item.file_exists:
        act_play = QAction(i18n.escape_mnemonic(i18n.tr("btn.watch")), menu)
        act_play.triggered.connect(lambda: emit_fn("play", item.id))
        menu.addAction(act_play)
        if item.playback_position_sec > 0.5:
            act_restart = QAction(i18n.escape_mnemonic(i18n.tr("menu.restart")), menu)
            act_restart.triggered.connect(lambda: emit_fn("restart", item.id))
            menu.addAction(act_restart)
    else:
        act_relink = QAction(i18n.escape_mnemonic(i18n.tr("item.relink")), menu)
        act_relink.triggered.connect(lambda: emit_fn("relink", item.id))
        menu.addAction(act_relink)

    act_info = QAction(i18n.escape_mnemonic(i18n.tr("btn.about_video_full")), menu)
    act_info.triggered.connect(lambda: emit_fn("info", item.id))
    menu.addAction(act_info)

    menu.addSeparator()
    act_queue = QAction(i18n.escape_mnemonic(i18n.tr("menu.add_queue")), menu)
    act_queue.triggered.connect(lambda: emit_fn("add_queue", item.id))
    menu.addAction(act_queue)

    act_fav = QAction(
        i18n.escape_mnemonic(i18n.tr("menu.fav_remove") if getattr(item, "is_favorite", False) else i18n.tr("menu.fav_add")),
        menu,
    )
    act_fav.triggered.connect(lambda: emit_fn("toggle_favorite", item.id))
    menu.addAction(act_fav)

    act_watched = QAction(
        i18n.escape_mnemonic(i18n.tr("menu.mark_unwatched") if item.is_completed else i18n.tr("menu.mark_watched")),
        menu,
    )
    act_watched.triggered.connect(lambda: emit_fn("toggle_watched", item.id))
    menu.addAction(act_watched)

    act_rename = QAction(i18n.escape_mnemonic(i18n.tr("menu.rename")), menu)
    act_rename.triggered.connect(lambda: emit_fn("rename", item.id))
    menu.addAction(act_rename)

    menu.addSeparator()
    act_del = QAction(i18n.escape_mnemonic(i18n.tr("menu.delete")), menu)
    act_del.triggered.connect(lambda: emit_fn("delete", item.id))
    menu.addAction(act_del)
    return menu


class _LibraryContextHandlerMixin:
    library_service: LibraryService

    def handle_item_action(self, action: str, video_id: int) -> None:
        item = self.library_service.get_video(video_id)
        if item is None:
            return
        if action == "play":
            self.play_requested.emit(video_id, None)  # type: ignore[attr-defined]
        elif action == "restart":
            if hasattr(self.library_service, "reset_progress"):
                self.library_service.reset_progress(video_id)
            else:
                self.library_service.update_playback_state(video_id, position_sec=0.0, is_completed=False)
            self.play_requested.emit(video_id, 0.0)  # type: ignore[attr-defined]
        elif action == "info":
            self.info_requested.emit(video_id)  # type: ignore[attr-defined]
        elif action == "toggle_favorite" and hasattr(self.library_service, "set_favorite"):
            self.library_service.set_favorite(video_id, not bool(getattr(item, "is_favorite", False)))
            self.refresh()  # type: ignore[attr-defined]
        elif action == "add_queue" and hasattr(self.library_service, "add_to_queue"):
            self.library_service.add_to_queue(video_id)
            self.toast_requested.emit(i18n.tr("info.in_queue"), "success")  # type: ignore[attr-defined]
        elif action == "hide_continue" and hasattr(self.library_service, "set_hide_from_continue"):
            self.library_service.set_hide_from_continue(video_id, True)
            self.refresh()  # type: ignore[attr-defined]
        elif action == "toggle_watched":
            if hasattr(self.library_service, "mark_watched"):
                self.library_service.mark_watched(video_id, completed=not item.is_completed)
            else:
                self.library_service.update_playback_state(video_id, is_completed=not item.is_completed)
            self.refresh()  # type: ignore[attr-defined]
        elif action == "rename":
            new_title, ok = QInputDialog.getText(
                self,  # type: ignore[arg-type]
                i18n.tr("dlg.rename_title"),
                i18n.tr("dlg.rename_prompt"),
                text=item.display_title,
            )
            if ok and new_title.strip():
                self.library_service.rename_video(video_id, new_title.strip())
                self.refresh()  # type: ignore[attr-defined]
        elif action == "relink":
            exts = " ".join(f"*{e}" for e in config.SUPPORTED_VIDEO_EXTS)
            file_str, _ = QFileDialog.getOpenFileName(
                self,  # type: ignore[arg-type]
                i18n.tr("dlg.locate_title"),
                "",
                i18n.tr("dlg.video_filter", exts=exts),
            )
            if file_str:
                p = Path(file_str)
                probe = None
                try:
                    probe = MediaProber.probe_file(p)
                except Exception:
                    probe = None
                self.library_service.relink_file(video_id, p, probe_result=probe)
                self.refresh()  # type: ignore[attr-defined]
        elif action == "delete":
            host = find_undo_host(self if isinstance(self, QWidget) else None)
            if host is not None and hasattr(host, "request_delete_video"):
                host.request_delete_video(video_id, from_info=False)
            else:
                self.library_service.stage_delete_video(video_id)
                self.refresh()  # type: ignore[attr-defined]
                QTimer.singleShot(
                    UNDO_TOAST_DURATION_MS,
                    lambda vid=video_id: self.library_service.commit_delete_video(vid, delete_subtitles=True),
                )
                self.toast_requested.emit(i18n.tr("toast.deleted"), "info")  # type: ignore[attr-defined]


class HomeSectionView(QWidget, _LibraryContextHandlerMixin):
    play_requested = Signal(int, object)
    info_requested = Signal(int)
    add_files_requested = Signal()
    connect_folder_requested = Signal()
    toast_requested = Signal(str, str)

    _RECENT_CARD_WIDTH = 250
    _RECENT_GRID_SPACING = 14

    def __init__(self, library_service: LibraryService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.library_service = library_service
        self._last_query = ""
        self._recent_grid: QGridLayout | None = None
        self._recent_cards: list[VideoCard] = []
        self._recent_cols: int = 0
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self._scroll = QScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(self._scroll)

        self._container = QWidget(self._scroll)
        self._scroll.setWidget(self._container)
        self._lay = QVBoxLayout(self._container)
        self._lay.setContentsMargins(24, 20, 24, 28)
        self._lay.setSpacing(20)
        self._scroll.viewport().installEventFilter(self)

    def _available_recent_width(self) -> int:
        margins = self._lay.contentsMargins()
        h_pad = margins.left() + margins.right()
        vp_w = self._scroll.viewport().width()
        own_w = self.width()
        win = self.window()
        if own_w >= 300:
            base_w = vp_w if (vp_w >= self._RECENT_CARD_WIDTH and abs(own_w - vp_w) <= 32) else own_w
        elif win is not None and win is not self and win.width() >= 400:
            nav = win.findChild(QWidget, "LeftNavRail")
            rail_w = (nav.width() + 1) if (nav is not None and nav.width() >= 100) else 235
            base_w = max(self._RECENT_CARD_WIDTH, win.width() - rail_w)
        else:
            base_w = max(own_w, vp_w, self._RECENT_CARD_WIDTH)
        return max(self._RECENT_CARD_WIDTH, base_w - h_pad)

    def compute_recent_columns(self) -> int:
        avail = self._available_recent_width()
        return max(
            1,
            (avail + self._RECENT_GRID_SPACING)
            // (self._RECENT_CARD_WIDTH + self._RECENT_GRID_SPACING),
        )

    def _reflow_recent_grid(self, cols: int) -> None:
        if self._recent_grid is None or not self._recent_cards:
            return
        max_prev = max(self._recent_grid.columnCount(), self._recent_cols, cols) + 1
        for c in range(max_prev):
            self._recent_grid.setColumnStretch(c, 0)
        for card in self._recent_cards:
            self._recent_grid.removeWidget(card)
        self._recent_cols = cols
        for idx, card in enumerate(self._recent_cards):
            self._recent_grid.addWidget(
                card,
                idx // cols,
                idx % cols,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
            )
        self._recent_grid.setColumnStretch(cols, 1)

    def _sync_recent_columns(self) -> None:
        if self._recent_grid is None or not self._recent_cards:
            return
        cols = self.compute_recent_columns()
        if cols != self._recent_cols:
            self._reflow_recent_grid(cols)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self._scroll.viewport() and event.type() == QEvent.Type.Resize:
            self._sync_recent_columns()
        return super().eventFilter(watched, event)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._sync_recent_columns()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._sync_recent_columns()

    def retranslate_ui(self) -> None:
        self.refresh(search_query=self._last_query)

    def refresh(self, search_query: str = "") -> None:
        self._last_query = search_query
        self._recent_grid = None
        self._recent_cards = []
        self._recent_cols = 0
        _clear_layout(self._lay)
        q = search_query.strip()
        all_unfiltered = self.library_service.list_videos(sort_by="last_watched")
        if not all_unfiltered:
            empty = EmptyStateWidget(
                logo_dir=config.LOGO_DIR,
                title=i18n.tr("home.empty_title"),
                subtitle=i18n.tr("home.empty_sub"),
                action_text=i18n.tr("btn.add_files"),
                parent=self._container,
            )
            empty.action_triggered.connect(self.add_files_requested.emit)
            self._lay.addWidget(empty)
            folder_btn = QPushButton(i18n.escape_mnemonic(i18n.tr("home.connect_folder")), self._container)
            folder_btn.setIcon(theme.render_svg_icon("folder", size=15))
            folder_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            folder_btn.clicked.connect(self.connect_folder_requested.emit)
            self._lay.addWidget(folder_btn, alignment=Qt.AlignmentFlag.AlignCenter)
            self._lay.addStretch(1)
            return

        all_videos = (
            self.library_service.list_videos(search_query=q, sort_by="last_watched")
            if q
            else all_unfiltered
        )
        if not all_videos:
            no_match = EmptyStateWidget(
                logo_dir=config.LOGO_DIR,
                title=i18n.tr("home.no_matches_title"),
                subtitle=i18n.tr("home.no_matches_sub", q=q),
                parent=self._container,
            )
            self._lay.addWidget(no_match)
            self._lay.addStretch(1)
            return

        matched_ids = {v.id for v in all_videos}

        cont = [v for v in self.library_service.list_continue_watching(limit=8) if v.id in matched_ids]
        hero_item = cont[0] if cont else all_videos[0]
        self._lay.addWidget(self._build_hero_strip(hero_item))

        if cont:
            head = QLabel(i18n.tr("home.continue"), self._container)
            head.setProperty("role", "h2")
            self._lay.addWidget(head)
            strip_scroll = QScrollArea(self._container)
            strip_scroll.setWidgetResizable(True)
            strip_scroll.setFixedHeight(236)
            strip_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            strip_scroll.setFrameShape(QFrame.Shape.NoFrame)
            strip_inner = QWidget(strip_scroll)
            strip_lay = QHBoxLayout(strip_inner)
            strip_lay.setContentsMargins(0, 0, 0, 4)
            strip_lay.setSpacing(14)
            for item in cont:
                card = VideoCard(item, card_width=240, show_dismiss_continue=True, parent=strip_inner)
                card.play_requested.connect(lambda vid: self.play_requested.emit(vid, None))
                card.info_requested.connect(self.info_requested.emit)
                card.context_action.connect(self.handle_item_action)
                strip_lay.addWidget(card)
            strip_lay.addStretch(1)
            strip_scroll.setWidget(strip_inner)
            self._lay.addWidget(strip_scroll)

        if hasattr(self.library_service, "list_queue"):
            queue = [v for v in self.library_service.list_queue() if v.id in matched_ids]
            if queue:
                q_head = QLabel(i18n.tr("home.queue"), self._container)
                q_head.setProperty("role", "h2")
                self._lay.addWidget(q_head)
                for q_item in queue[:4]:
                    row = VideoListRow(q_item, parent=self._container)
                    row.play_requested.connect(lambda vid: self.play_requested.emit(vid, None))
                    row.info_requested.connect(self.info_requested.emit)
                    row.context_action.connect(self.handle_item_action)
                    self._lay.addWidget(row)

        recent_source = (
            self.library_service.list_recently_added(limit=24 if q else 12)
            if hasattr(self.library_service, "list_recently_added")
            else all_videos[:12]
        )
        recent = [v for v in recent_source if v.id in matched_ids][:12]
        r_head = QLabel(i18n.tr("home.recent"), self._container)
        r_head.setProperty("role", "h2")
        self._lay.addWidget(r_head)

        grid = QGridLayout()
        grid.setHorizontalSpacing(self._RECENT_GRID_SPACING)
        grid.setVerticalSpacing(self._RECENT_GRID_SPACING)
        self._recent_grid = grid
        for item in recent:
            card = VideoCard(item, card_width=self._RECENT_CARD_WIDTH, parent=self._container)
            card.play_requested.connect(lambda vid: self.play_requested.emit(vid, None))
            card.info_requested.connect(self.info_requested.emit)
            card.context_action.connect(self.handle_item_action)
            self._recent_cards.append(card)
        self._reflow_recent_grid(self.compute_recent_columns())
        self._lay.addLayout(grid)
        self._lay.addStretch(1)

    def _build_hero_strip(self, item: VideoItem) -> QFrame:
        hero = QFrame(self._container)
        hero.setObjectName("HeroCard")
        hero.setStyleSheet(
            f"QFrame#HeroCard {{ background-color: {theme.BG_SURFACE}; border: 1px solid {theme.BORDER_HAIRLINE}; border-radius: 10px; }}"
        )
        hl = QHBoxLayout(hero)
        hl.setContentsMargins(14, 14, 18, 14)
        hl.setSpacing(18)

        thumb = QLabel(hero)
        thumb.setFixedSize(288, 162)
        thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        thumb.setStyleSheet("background-color: #0D0E10; border-radius: 7px;")
        pm = _load_thumb_pixmap(item.thumbnail_path, 288, 162)
        if pm is not None:
            thumb.setPixmap(pm)
        else:
            thumb.setPixmap(theme.render_svg_pixmap(theme.ICONS["film"], size=36, color=theme.TEXT_MUTED))
        hl.addWidget(thumb)

        info = QVBoxLayout()
        info.setSpacing(8)
        title_prefix, ep_code = _split_episode_title(item)
        title = ElidedLabel(title_prefix, parent=hero, preserved_suffix=ep_code)
        title.setProperty("role", "h1")
        info.addWidget(title)

        sub = QLabel(_item_subtitle_line(item), hero)
        sub.setProperty("role", "muted")
        info.addWidget(sub)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        if item.playback_position_sec > 0.5 and not item.is_completed:
            cta_text = i18n.tr("btn.resume_from", time=theme.format_duration(item.playback_position_sec))
        else:
            cta_text = i18n.tr("btn.watch")
        play_btn = QPushButton(i18n.escape_mnemonic(cta_text), hero)
        play_btn.setProperty("variant", "primary")
        play_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        play_btn.setIcon(theme.render_svg_icon("play", size=15, color=theme.ON_ACCENT))
        play_btn.clicked.connect(lambda: self.play_requested.emit(item.id, None))

        info_btn = QPushButton(i18n.escape_mnemonic(i18n.tr("btn.about_video")), hero)
        info_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        info_btn.setIcon(theme.render_svg_icon("info", size=15))
        info_btn.clicked.connect(lambda: self.info_requested.emit(item.id))

        btn_row.addWidget(play_btn)
        btn_row.addWidget(info_btn)
        btn_row.addStretch(1)
        info.addLayout(btn_row)
        info.addStretch(1)
        hl.addLayout(info, 1)
        return hero


class LibraryView(QWidget, _LibraryContextHandlerMixin):
    play_requested = Signal(int, object)
    info_requested = Signal(int)
    add_files_requested = Signal()
    toast_requested = Signal(str, str)

    _GRID_CARD_WIDTH = 250
    _GRID_SPACING = 14

    def __init__(self, library_service: LibraryService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.library_service = library_service
        self._media_filter: str | None = None
        self._status_filter: str = "all"
        self._favorites_only: bool = False
        self._hide_watched: bool = False
        self._search_query: str = ""
        self._sort_by: str = str(self.library_service.get_setting("sort_by", "last_watched") or "last_watched")
        self._view_mode: str = str(self.library_service.get_setting("view_mode", "grid") or "grid")
        self._selected_series: str | None = None
        self._selected_season: int | None = None
        self._selected_video_id: int | None = None
        self._active_grid: QGridLayout | None = None
        self._active_grid_cards: list[QWidget] = []
        self._active_grid_cols: int = 0

        self._build_ui()
        self.retranslate_ui()

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(24, 18, 24, 0)
        root.setSpacing(12)

        top_row = QHBoxLayout()
        top_row.setSpacing(12)
        self._title_lbl = QLabel("", self)
        self._title_lbl.setProperty("role", "h1")
        top_row.addWidget(self._title_lbl)
        top_row.addStretch(1)

        self._sort_lbl = QLabel("", self)
        top_row.addWidget(self._sort_lbl)
        self._sort_combo = QComboBox(self)
        for key in ("last_watched", "title_asc", "added_desc", "duration_desc", "unfinished_first", "rating_desc"):
            self._sort_combo.addItem("", key)
        idx = next((i for i in range(self._sort_combo.count()) if self._sort_combo.itemData(i) == self._sort_by), 0)
        self._sort_combo.setCurrentIndex(idx)
        self._sort_combo.currentIndexChanged.connect(self._on_sort_changed)
        top_row.addWidget(self._sort_combo)

        self._grid_btn = SvgIconButton("grid", icon_size=16, min_size=(34, 34), parent=self)
        self._grid_btn.clicked.connect(lambda: self._set_view_mode("grid"))
        self._list_btn = SvgIconButton("list", icon_size=16, min_size=(34, 34), parent=self)
        self._list_btn.clicked.connect(lambda: self._set_view_mode("list"))
        top_row.addWidget(self._grid_btn)
        top_row.addWidget(self._list_btn)
        root.addLayout(top_row)

        filter_row = QHBoxLayout()
        filter_row.setSpacing(8)
        self._media_btns: dict[str | None, QPushButton] = {}
        for key in (None, "movie", "series"):
            b = QPushButton("", self)
            b.setProperty("segmented", "true")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self._set_media_filter(k))
            self._media_btns[key] = b
            filter_row.addWidget(b)

        filter_row.addWidget(HairlineDivider(vertical=True, parent=self))

        self._status_btns: dict[str, QPushButton] = {}
        for key in ("all", "in_progress", "unwatched", "favorites"):
            b = QPushButton("", self)
            b.setProperty("segmented", "true")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self._set_status_filter(k))
            self._status_btns[key] = b
            filter_row.addWidget(b)

        filter_row.addStretch(1)

        self._hide_watched_cb = QCheckBox("", self)
        self._hide_watched_cb.toggled.connect(self._on_hide_watched_toggled)
        filter_row.addWidget(self._hide_watched_cb)
        root.addLayout(filter_row)

        root.addWidget(HairlineDivider(parent=self))

        self._scroll = QScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._content = QWidget(self._scroll)
        self._content_lay = QVBoxLayout(self._content)
        self._content_lay.setContentsMargins(0, 8, 0, 28)
        self._content_lay.setSpacing(14)
        self._scroll.setWidget(self._content)
        self._scroll.viewport().installEventFilter(self)
        root.addWidget(self._scroll, 1)

        self._sync_filter_styles()

    def _available_grid_width(self) -> int:
        # root has 24px left + 24px right margins (=48px); _content_lay has 0px horizontal margins
        vp_w = self._scroll.viewport().width()
        own_w = self.width()
        win = self.window()
        if own_w >= 300:
            inner_own = max(self._GRID_CARD_WIDTH, own_w - 48)
            if vp_w >= self._GRID_CARD_WIDTH and abs(inner_own - vp_w) <= 32:
                return vp_w
            return inner_own
        if win is not None and win is not self and win.width() >= 400:
            nav = win.findChild(QWidget, "LeftNavRail")
            rail_w = (nav.width() + 1) if (nav is not None and nav.width() >= 100) else 235
            return max(self._GRID_CARD_WIDTH, win.width() - rail_w - 48)
        return max(self._GRID_CARD_WIDTH, vp_w, own_w - 48)

    def compute_grid_columns(self) -> int:
        avail = self._available_grid_width()
        return max(
            1,
            (avail + self._GRID_SPACING)
            // (self._GRID_CARD_WIDTH + self._GRID_SPACING),
        )

    def _reflow_active_grid(self, cols: int) -> None:
        if self._active_grid is None or not self._active_grid_cards:
            return
        max_prev = max(self._active_grid.columnCount(), self._active_grid_cols, cols) + 1
        for c in range(max_prev):
            self._active_grid.setColumnStretch(c, 0)
        for card in self._active_grid_cards:
            self._active_grid.removeWidget(card)
        self._active_grid_cols = cols
        for idx, card in enumerate(self._active_grid_cards):
            self._active_grid.addWidget(
                card,
                idx // cols,
                idx % cols,
                Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
            )
        self._active_grid.setColumnStretch(cols, 1)

    def _sync_grid_columns(self) -> None:
        if self._active_grid is None or not self._active_grid_cards:
            return
        cols = self.compute_grid_columns()
        if cols != self._active_grid_cols:
            self._reflow_active_grid(cols)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched is self._scroll.viewport() and event.type() == QEvent.Type.Resize:
            self._sync_grid_columns()
        return super().eventFilter(watched, event)

    def resizeEvent(self, event: QResizeEvent) -> None:
        super().resizeEvent(event)
        self._sync_grid_columns()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._sync_grid_columns()

    def retranslate_ui(self) -> None:
        self._sort_lbl.setText(i18n.tr("lib.sort_label"))
        for i in range(self._sort_combo.count()):
            key = str(self._sort_combo.itemData(i))
            self._sort_combo.setItemText(i, i18n.tr(f"sort.{key}"))
        self._grid_btn.setToolTip(i18n.tr("tip.grid"))
        self._list_btn.setToolTip(i18n.tr("tip.list"))
        self._media_btns[None].setText(i18n.escape_mnemonic(i18n.tr("filter.all")))
        self._media_btns["movie"].setText(i18n.escape_mnemonic(i18n.tr("filter.movies")))
        self._media_btns["series"].setText(i18n.escape_mnemonic(i18n.tr("filter.series")))
        self._status_btns["all"].setText(i18n.escape_mnemonic(i18n.tr("filter.all_status")))
        self._status_btns["in_progress"].setText(i18n.escape_mnemonic(i18n.tr("filter.in_progress")))
        self._status_btns["unwatched"].setText(i18n.escape_mnemonic(i18n.tr("filter.unwatched")))
        self._status_btns["favorites"].setText(i18n.escape_mnemonic(i18n.tr("filter.favorites")))
        self._hide_watched_cb.setText(i18n.escape_mnemonic(i18n.tr("filter.hide_watched")))
        self.refresh()

    def set_search_query(self, query: str) -> None:
        self._search_query = query.strip()
        self.refresh()

    def apply_quick_filter(self, *, media_type: str | None = None, status: str = "all") -> None:
        self._media_filter = media_type
        self._status_filter = status
        self._favorites_only = status == "favorites"
        self._selected_series = None
        self._sync_filter_styles()
        self.refresh()

    def selected_video_id(self) -> int | None:
        return self._selected_video_id

    def _set_media_filter(self, media_type: str | None) -> None:
        self._media_filter = media_type
        self._selected_series = None
        self._sync_filter_styles()
        self.refresh()

    def _set_status_filter(self, status: str) -> None:
        self._status_filter = status
        self._favorites_only = status == "favorites"
        self._sync_filter_styles()
        self.refresh()

    def _on_hide_watched_toggled(self, checked: bool) -> None:
        self._hide_watched = bool(checked)
        self.refresh()

    def _on_sort_changed(self) -> None:
        self._sort_by = str(self._sort_combo.currentData() or "last_watched")
        self.library_service.set_setting("sort_by", self._sort_by)
        self.refresh()

    def _set_view_mode(self, mode: str) -> None:
        self._view_mode = mode
        self.library_service.set_setting("view_mode", mode)
        self._sync_filter_styles()
        self.refresh()

    def _sync_filter_styles(self) -> None:
        for k, b in self._media_btns.items():
            b.setProperty("active", "true" if k == self._media_filter else "false")
            b.style().unpolish(b)
            b.style().polish(b)
        for k, b in self._status_btns.items():
            b.setProperty("active", "true" if k == self._status_filter else "false")
            b.style().unpolish(b)
            b.style().polish(b)
        self._grid_btn.set_icon_color(theme.ACCENT_PRIMARY if self._view_mode == "grid" else theme.TEXT_SECONDARY)
        self._list_btn.set_icon_color(theme.ACCENT_PRIMARY if self._view_mode == "list" else theme.TEXT_SECONDARY)

    def refresh(self) -> None:
        self._active_grid = None
        self._active_grid_cards = []
        self._active_grid_cols = 0
        _clear_layout(self._content_lay)
        effective_status = "all" if self._status_filter == "favorites" else self._status_filter

        try:
            items = self.library_service.list_videos(
                media_type=self._media_filter,
                search_query=self._search_query,
                sort_by=self._sort_by,
                favorites_only=self._favorites_only,
                hide_watched=self._hide_watched,
                status_filter=effective_status,
            )
        except TypeError:
            items = self.library_service.list_videos(
                media_type=self._media_filter,
                search_query=self._search_query,
                sort_by=self._sort_by,
            )

        self._title_lbl.setText(i18n.tr("lib.header", count=len(items)))
        if items and self._selected_video_id is None:
            self._selected_video_id = items[0].id

        if not items:
            empty = EmptyStateWidget(
                logo_dir=config.LOGO_DIR,
                title=i18n.tr("lib.empty_title") if not self._search_query else i18n.tr("home.no_matches_title"),
                subtitle=i18n.tr("lib.empty_sub"),
                action_text=i18n.tr("btn.add_files") if not self._search_query else "",
                parent=self._content,
            )
            empty.action_triggered.connect(self.add_files_requested.emit)
            self._content_lay.addWidget(empty)
            self._content_lay.addStretch(1)
            return

        if self._selected_series is not None:
            self._render_series_detail(self._selected_series)
            return

        if self._media_filter == "series" and not self._search_query:
            groups = self.library_service.group_series(items)
            if groups:
                self._render_series_groups(groups)
                return

        self._render_items(items)

    def _render_items(self, items: list[VideoItem]) -> None:
        if self._view_mode == "list":
            for item in items:
                row = VideoListRow(item, parent=self._content)
                row.play_requested.connect(self._on_play_item)
                row.info_requested.connect(self.info_requested.emit)
                row.context_action.connect(self.handle_item_action)
                self._content_lay.addWidget(row)
        else:
            grid = QGridLayout()
            grid.setHorizontalSpacing(self._GRID_SPACING)
            grid.setVerticalSpacing(self._GRID_SPACING)
            self._active_grid = grid
            for item in items:
                card = VideoCard(item, card_width=self._GRID_CARD_WIDTH, parent=self._content)
                card.play_requested.connect(self._on_play_item)
                card.info_requested.connect(self.info_requested.emit)
                card.context_action.connect(self.handle_item_action)
                self._active_grid_cards.append(card)
            self._reflow_active_grid(self.compute_grid_columns())
            self._content_lay.addLayout(grid)
        self._content_lay.addStretch(1)

    def _render_series_groups(self, groups: list[SeriesGroup]) -> None:
        grid = QGridLayout()
        grid.setHorizontalSpacing(self._GRID_SPACING)
        grid.setVerticalSpacing(self._GRID_SPACING)
        self._active_grid = grid
        for grp in groups:
            first_ep = next(iter(grp.seasons.values()))[0]
            card = QFrame(self._content)
            card.setObjectName("SeriesGroupCard")
            card.setFixedWidth(self._GRID_CARD_WIDTH)
            card.setCursor(Qt.CursorShape.PointingHandCursor)
            card.setStyleSheet(
                f"QFrame#SeriesGroupCard {{ background-color: {theme.BG_SURFACE}; border: 1px solid {theme.BORDER_HAIRLINE}; border-radius: 8px; }}"
            )
            vl = QVBoxLayout(card)
            vl.setContentsMargins(0, 0, 0, 10)
            vl.setSpacing(6)

            thumb = QLabel(card)
            thumb.setFixedSize(248, 140)
            thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
            thumb.setStyleSheet("background-color: #0D0E10; border-top-left-radius: 7px; border-top-right-radius: 7px;")
            pm = _load_thumb_pixmap(first_ep.thumbnail_path, 248, 140)
            if pm is not None:
                thumb.setPixmap(pm)
            else:
                thumb.setPixmap(theme.render_svg_pixmap(theme.ICONS["tv"], size=32, color=theme.TEXT_MUTED))
            vl.addWidget(thumb)

            name_lbl = ElidedLabel(grp.series_name, parent=card)
            name_lbl.setStyleSheet("font-size: 14px; font-weight: 600; padding: 2px 10px;")
            vl.addWidget(name_lbl)

            meta = QLabel(i18n.tr("series.meta", seasons=len(grp.seasons), episodes=grp.total_episodes), card)
            meta.setProperty("role", "muted")
            meta.setStyleSheet("padding: 0 10px; font-size: 12px;")
            vl.addWidget(meta)

            open_btn = QPushButton(i18n.escape_mnemonic(i18n.tr("series.open")), card)
            open_btn.setStyleSheet("margin: 2px 10px 0 10px;")
            open_btn.clicked.connect(lambda _=False, s=grp.series_name: self._open_series(s))
            vl.addWidget(open_btn)
            self._active_grid_cards.append(card)

        self._reflow_active_grid(self.compute_grid_columns())
        self._content_lay.addLayout(grid)
        self._content_lay.addStretch(1)

    def _open_series(self, series_name: str) -> None:
        self._selected_series = series_name
        self._selected_season = None
        self.refresh()

    def _render_series_detail(self, series_name: str) -> None:
        groups = self.library_service.group_series()
        grp = next((g for g in groups if g.series_name.casefold() == series_name.casefold()), None)
        if grp is None:
            self._selected_series = None
            self.refresh()
            return

        top = QHBoxLayout()
        back = SvgIconButton("back", i18n.tr("series.all"), icon_size=15, variant="ghost", parent=self._content)
        back.clicked.connect(self._open_series_back)
        top.addWidget(back)

        head = QLabel(grp.series_name, self._content)
        head.setProperty("role", "h2")
        top.addWidget(head)
        top.addStretch(1)

        shuffle_btn = QPushButton(i18n.escape_mnemonic(i18n.tr("series.shuffle")), self._content)
        shuffle_btn.setIcon(theme.render_svg_icon("shuffle", size=14))
        shuffle_btn.clicked.connect(lambda: self._play_random_episode(grp.series_name))
        top.addWidget(shuffle_btn)
        self._content_lay.addLayout(top)

        seasons_row = QHBoxLayout()
        seasons = sorted(grp.seasons.keys())
        if self._selected_season not in seasons:
            self._selected_season = seasons[0]
        for s_num in seasons:
            b = QPushButton(i18n.escape_mnemonic(i18n.tr("series.season", num=s_num)), self._content)
            b.setProperty("segmented", "true")
            b.setProperty("active", "true" if s_num == self._selected_season else "false")
            b.clicked.connect(lambda _=False, s=s_num: self._select_season(s))
            seasons_row.addWidget(b)
        seasons_row.addStretch(1)
        self._content_lay.addLayout(seasons_row)

        for ep in grp.seasons.get(self._selected_season, []):
            row = VideoListRow(ep, parent=self._content)
            row.play_requested.connect(self._on_play_item)
            row.info_requested.connect(self.info_requested.emit)
            row.context_action.connect(self.handle_item_action)
            self._content_lay.addWidget(row)
        self._content_lay.addStretch(1)

    def _open_series_back(self) -> None:
        self._selected_series = None
        self.refresh()

    def _select_season(self, season_num: int) -> None:
        self._selected_season = season_num
        self.refresh()

    def _play_random_episode(self, series_name: str) -> None:
        if hasattr(self.library_service, "get_random_episode"):
            ep = self.library_service.get_random_episode(series_name)
            if ep is not None:
                self.play_requested.emit(ep.id, None)

    def _on_play_item(self, video_id: int) -> None:
        self._selected_video_id = video_id
        self.play_requested.emit(video_id, None)


class QueueCollectionsView(QWidget, _LibraryContextHandlerMixin):
    play_requested = Signal(int, object)
    info_requested = Signal(int)
    toast_requested = Signal(str, str)

    def __init__(self, library_service: LibraryService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.library_service = library_service
        self._selected_col_id: int | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self._scroll = QScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(self._scroll)

        self._container = QWidget(self._scroll)
        self._scroll.setWidget(self._container)
        self._lay = QVBoxLayout(self._container)
        self._lay.setContentsMargins(24, 20, 24, 28)
        self._lay.setSpacing(18)

    def retranslate_ui(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        _clear_layout(self._lay)
        title = QLabel(i18n.tr("qc.title"), self._container)
        title.setProperty("role", "h1")
        self._lay.addWidget(title)

        q_head_row = QHBoxLayout()
        q_head = QLabel(i18n.tr("home.queue"), self._container)
        q_head.setProperty("role", "h2")
        q_head_row.addWidget(q_head)
        q_head_row.addStretch(1)
        queue = self.library_service.list_queue() if hasattr(self.library_service, "list_queue") else []
        if queue:
            clear_btn = QPushButton(i18n.escape_mnemonic(i18n.tr("qc.clear")), self._container)
            clear_btn.clicked.connect(self._on_clear_queue)
            q_head_row.addWidget(clear_btn)
        self._lay.addLayout(q_head_row)

        if not queue:
            q_empty = QLabel(i18n.tr("qc.empty"), self._container)
            q_empty.setProperty("role", "muted")
            self._lay.addWidget(q_empty)
        else:
            for item in queue:
                row = QFrame(self._container)
                row.setObjectName("QueueRow")
                row.setStyleSheet(
                    f"QFrame#QueueRow {{ background-color: {theme.BG_SURFACE}; border: 1px solid {theme.BORDER_HAIRLINE}; border-radius: 7px; }}"
                )
                hl = QHBoxLayout(row)
                hl.setContentsMargins(10, 7, 10, 7)
                hl.setSpacing(8)
                q_prefix, q_ep = _split_episode_title(item)
                lbl = ElidedLabel(q_prefix, parent=row, preserved_suffix=q_ep)
                hl.addWidget(lbl, 1)

                dur_lbl = QLabel(theme.format_duration(item.duration_sec), row)
                dur_lbl.setStyleSheet(f"font-family: {theme.FONT_MONO}; font-size: 12px; color: {theme.TEXT_SECONDARY};")
                hl.addWidget(dur_lbl)

                up_btn = SvgIconButton("arrow_up", icon_size=14, min_size=(30, 30), parent=row)
                up_btn.clicked.connect(lambda _=False, vid=item.id: self._move_queue(vid, -1))
                dn_btn = SvgIconButton("arrow_down", icon_size=14, min_size=(30, 30), parent=row)
                dn_btn.clicked.connect(lambda _=False, vid=item.id: self._move_queue(vid, 1))
                play_btn = QPushButton(i18n.escape_mnemonic(i18n.tr("btn.watch")), row)
                play_btn.setProperty("variant", "primary")
                play_btn.clicked.connect(lambda _=False, vid=item.id: self.play_requested.emit(vid, None))
                rm_btn = SvgIconButton("close", icon_size=14, min_size=(30, 30), parent=row)
                rm_btn.clicked.connect(lambda _=False, vid=item.id: self._remove_queue(vid))
                hl.addWidget(up_btn)
                hl.addWidget(dn_btn)
                hl.addWidget(play_btn)
                hl.addWidget(rm_btn)
                self._lay.addWidget(row)

        self._lay.addWidget(HairlineDivider(parent=self._container))

        fav_head = QLabel(i18n.tr("nav.favorites"), self._container)
        fav_head.setProperty("role", "h2")
        self._lay.addWidget(fav_head)
        favs = (
            self.library_service.list_videos(favorites_only=True)
            if hasattr(self.library_service, "set_favorite")
            else []
        )
        if not favs:
            f_empty = QLabel(i18n.tr("qc.fav_empty"), self._container)
            f_empty.setProperty("role", "muted")
            self._lay.addWidget(f_empty)
        else:
            for item in favs:
                row = VideoListRow(item, parent=self._container)
                row.play_requested.connect(lambda vid: self.play_requested.emit(vid, None))
                row.info_requested.connect(self.info_requested.emit)
                row.context_action.connect(self.handle_item_action)
                self._lay.addWidget(row)

        self._lay.addWidget(HairlineDivider(parent=self._container))

        col_head_row = QHBoxLayout()
        col_head = QLabel(i18n.tr("qc.collections"), self._container)
        col_head.setProperty("role", "h2")
        col_head_row.addWidget(col_head)
        col_head_row.addStretch(1)
        new_col_btn = QPushButton(i18n.escape_mnemonic(i18n.tr("qc.create_col")), self._container)
        new_col_btn.setIcon(theme.render_svg_icon("plus", size=14))
        new_col_btn.clicked.connect(self._on_create_collection)
        col_head_row.addWidget(new_col_btn)
        self._lay.addLayout(col_head_row)

        cols = self.library_service.list_collections() if hasattr(self.library_service, "list_collections") else []
        if not cols:
            c_empty = QLabel(i18n.tr("qc.col_empty"), self._container)
            c_empty.setProperty("role", "muted")
            self._lay.addWidget(c_empty)
        else:
            tabs = QHBoxLayout()
            tabs.setSpacing(8)
            if self._selected_col_id not in [c.id for c in cols]:
                self._selected_col_id = cols[0].id
            for col in cols:
                b = QPushButton(i18n.escape_mnemonic(f"{col.name} ({col.item_count})"), self._container)
                b.setProperty("segmented", "true")
                b.setProperty("active", "true" if col.id == self._selected_col_id else "false")
                b.clicked.connect(lambda _=False, cid=col.id: self._select_collection(cid))
                tabs.addWidget(b)
            tabs.addStretch(1)
            del_col = QPushButton(i18n.escape_mnemonic(i18n.tr("qc.del_col")), self._container)
            del_col.setProperty("variant", "danger")
            del_col.clicked.connect(self._on_delete_selected_collection)
            tabs.addWidget(del_col)
            self._lay.addLayout(tabs)

            if self._selected_col_id is not None:
                col_items = self.library_service.list_collection_videos(self._selected_col_id)
                if not col_items:
                    ce = QLabel(i18n.tr("qc.col_items_empty"), self._container)
                    ce.setProperty("role", "muted")
                    self._lay.addWidget(ce)
                else:
                    for item in col_items:
                        row = VideoListRow(item, parent=self._container)
                        row.play_requested.connect(lambda vid: self.play_requested.emit(vid, None))
                        row.info_requested.connect(self.info_requested.emit)
                        row.context_action.connect(self.handle_item_action)
                        self._lay.addWidget(row)

        self._lay.addStretch(1)

    def _move_queue(self, video_id: int, delta: int) -> None:
        self.library_service.move_queue_item(video_id, delta)
        self.refresh()

    def _remove_queue(self, video_id: int) -> None:
        self.library_service.remove_from_queue(video_id)
        self.refresh()

    def _on_clear_queue(self) -> None:
        staged_ids = (
            self.library_service.stage_clear_queue()
            if hasattr(self.library_service, "stage_clear_queue")
            else []
        )
        if not staged_ids:
            return
        host = find_undo_host(self)
        if host is not None and hasattr(host, "refresh_library"):
            host.refresh_library()
        else:
            self.refresh()

        def _commit() -> None:
            self.library_service.commit_clear_queue(staged_ids)

        def _undo() -> None:
            self.library_service.undo_clear_queue(staged_ids)
            if host is not None and hasattr(host, "refresh_library"):
                host.refresh_library()
            else:
                self.refresh()

        if host is not None:
            host.schedule_undoable_action(
                i18n.tr("toast.queue_cleared"),
                commit_fn=_commit,
                undo_fn=_undo,
            )
        else:
            QTimer.singleShot(UNDO_TOAST_DURATION_MS, _commit)

    def _on_create_collection(self) -> None:
        name, ok = QInputDialog.getText(self, i18n.tr("qc.new_col_title"), i18n.tr("qc.new_col_prompt"))
        if ok and name.strip():
            col = self.library_service.create_collection(name.strip())
            self._selected_col_id = col.id
            self.refresh()

    def _select_collection(self, col_id: int) -> None:
        self._selected_col_id = col_id
        self.refresh()

    def _on_delete_selected_collection(self) -> None:
        if self._selected_col_id is not None:
            self.library_service.delete_collection(self._selected_col_id)
            self._selected_col_id = None
            self.refresh()


class ProfileHistoryView(QWidget):
    play_requested = Signal(int, object)
    info_requested = Signal(int)

    def __init__(self, library_service: LibraryService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.library_service = library_service
        self._active_tab: str = "all"

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self._scroll = QScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(self._scroll)

        self._container = QWidget(self._scroll)
        self._scroll.setWidget(self._container)
        self._lay = QVBoxLayout(self._container)
        self._lay.setContentsMargins(24, 20, 24, 28)
        self._lay.setSpacing(16)

    def retranslate_ui(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        _clear_layout(self._lay)
        head = QLabel(i18n.tr("prof.title"), self._container)
        head.setProperty("role", "h1")
        self._lay.addWidget(head)

        if hasattr(self.library_service, "get_profile_stats"):
            stats = self.library_service.get_profile_stats()
            mins_total = int(round(stats.total_watched_seconds / 60.0))
            hrs, mins = divmod(mins_total, 60)
            if i18n.get_lang() == "en":
                time_str = f"{hrs} h {mins} min" if hrs > 0 else f"{mins} min"
            else:
                time_str = f"{hrs} ч {mins} мин" if hrs > 0 else f"{mins} мин"

            strip = QFrame(self._container)
            strip.setObjectName("ProfileStatsStrip")
            strip.setStyleSheet(
                f"QFrame#ProfileStatsStrip {{ background-color: {theme.BG_SURFACE}; border-top: 1px solid {theme.BORDER_HAIRLINE}; border-bottom: 1px solid {theme.BORDER_HAIRLINE}; }}"
            )
            sl = QHBoxLayout(strip)
            sl.setContentsMargins(16, 12, 16, 12)
            sl.setSpacing(24)
            for caption, val in (
                (i18n.tr("prof.watch_time"), time_str),
                (i18n.tr("prof.completed_movies"), str(stats.completed_movies)),
                (i18n.tr("prof.completed_eps"), str(stats.completed_episodes)),
                (i18n.tr("prof.bookmarks"), str(stats.total_bookmarks)),
                (i18n.tr("prof.rated"), str(stats.rated_count)),
            ):
                col = QVBoxLayout()
                col.setSpacing(2)
                v_lbl = QLabel(val, strip)
                v_lbl.setStyleSheet(f"font-family: {theme.FONT_MONO}; font-size: 16px; font-weight: 600; color: {theme.TEXT_PRIMARY};")
                c_lbl = QLabel(caption, strip)
                c_lbl.setProperty("role", "muted")
                col.addWidget(v_lbl)
                col.addWidget(c_lbl)
                sl.addLayout(col)
            sl.addStretch(1)
            self._lay.addWidget(strip)

        tabs = QHBoxLayout()
        tabs.setSpacing(8)
        for key, caption in (
            ("all", i18n.tr("prof.tab_all")),
            ("history", i18n.tr("prof.tab_history")),
            ("bookmarks", i18n.tr("prof.tab_bookmarks")),
            ("ratings", i18n.tr("prof.tab_ratings")),
        ):
            b = QPushButton(i18n.escape_mnemonic(caption), self._container)
            b.setProperty("segmented", "true")
            b.setProperty("active", "true" if self._active_tab == key else "false")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self._set_tab(k))
            tabs.addWidget(b)
        tabs.addStretch(1)
        self._lay.addLayout(tabs)

        if self._active_tab == "all":
            h_head = QLabel(i18n.tr("prof.tab_history"), self._container)
            h_head.setProperty("role", "h2")
            self._lay.addWidget(h_head)
            self._render_history(limit=10)
            b_head = QLabel(i18n.tr("prof.tab_bookmarks"), self._container)
            b_head.setProperty("role", "h2")
            self._lay.addWidget(b_head)
            self._render_bookmarks(limit=10)
            r_head = QLabel(i18n.tr("prof.tab_ratings"), self._container)
            r_head.setProperty("role", "h2")
            self._lay.addWidget(r_head)
            self._render_ratings(limit=10)
        elif self._active_tab == "history":
            self._render_history()
        elif self._active_tab == "bookmarks":
            self._render_bookmarks()
        else:
            self._render_ratings()

        self._lay.addStretch(1)

    def _set_tab(self, tab: str) -> None:
        self._active_tab = tab
        self.refresh()

    def _render_history(self, limit: int = 100) -> None:
        entries = self.library_service.list_watch_history(limit=limit) if hasattr(self.library_service, "list_watch_history") else []
        if not entries:
            lbl = QLabel(i18n.tr("prof.hist_empty"), self._container)
            lbl.setProperty("role", "muted")
            self._lay.addWidget(lbl)
            return

        for entry in entries:
            row = QFrame(self._container)
            row.setObjectName("HistoryRow")
            row.setStyleSheet(
                f"QFrame#HistoryRow {{ background-color: {theme.BG_SURFACE}; border: 1px solid {theme.BORDER_HAIRLINE}; border-radius: 7px; }}"
            )
            hl = QHBoxLayout(row)
            hl.setContentsMargins(12, 8, 10, 8)
            hl.setSpacing(10)

            t_lbl = ElidedLabel(entry.display_title, parent=row)
            t_lbl.setStyleSheet("font-size: 14px; font-weight: 500;")
            hl.addWidget(t_lbl, 1)

            pos_lbl = QLabel(i18n.tr("prof.pos_prefix", pos=theme.format_duration(entry.position_sec)), row)
            pos_lbl.setProperty("role", "muted")
            hl.addWidget(pos_lbl)

            date_lbl = QLabel(entry.watched_at[:10], row)
            date_lbl.setStyleSheet(f"font-family: {theme.FONT_MONO}; font-size: 12px; color: {theme.TEXT_MUTED};")
            hl.addWidget(date_lbl)

            go_btn = QPushButton(i18n.escape_mnemonic(i18n.tr("prof.continue_btn")), row)
            go_btn.clicked.connect(lambda _=False, vid=entry.video_id: self.play_requested.emit(vid, None))
            hl.addWidget(go_btn)

            del_btn = SvgIconButton("close", icon_size=14, min_size=(28, 28), parent=row)
            del_btn.clicked.connect(lambda _=False, eid=entry.id: self._delete_history(eid))
            hl.addWidget(del_btn)
            self._lay.addWidget(row)

    def _delete_history(self, entry_id: int) -> None:
        self.library_service.delete_watch_history_entry(entry_id)
        self.refresh()

    def _render_bookmarks(self, limit: int | None = None) -> None:
        bms = self.library_service.list_bookmarks(None) if hasattr(self.library_service, "list_bookmarks") else []
        if limit is not None:
            bms = bms[:limit]
        if not bms:
            lbl = QLabel(i18n.tr("prof.bm_empty"), self._container)
            lbl.setProperty("role", "muted")
            self._lay.addWidget(lbl)
            return

        video_cache: dict[int, str] = {}
        for bm in bms:
            if bm.video_id not in video_cache:
                v = self.library_service.get_video(bm.video_id)
                video_cache[bm.video_id] = v.display_title if v else f"#{bm.video_id}"

            row = QFrame(self._container)
            row.setObjectName("ProfileBookmarkRow")
            row.setStyleSheet(
                f"QFrame#ProfileBookmarkRow {{ background-color: {theme.BG_SURFACE}; border: 1px solid {theme.BORDER_HAIRLINE}; border-radius: 7px; }}"
            )
            hl = QHBoxLayout(row)
            hl.setContentsMargins(12, 8, 10, 8)
            hl.setSpacing(10)

            ts_btn = QPushButton(theme.format_duration(bm.position_sec), row)
            ts_btn.setProperty("variant", "primary")
            ts_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            ts_btn.setStyleSheet(
                f"font-family: {theme.FONT_MONO}; padding: 4px 10px; "
                f"background-color: {theme.ACCENT_PRIMARY}; color: {theme.ON_ACCENT}; "
                f"border: 1px solid {theme.ACCENT_PRIMARY}; font-weight: 600;"
            )
            ts_btn.clicked.connect(lambda _=False, vid=bm.video_id, pos=bm.position_sec: self.play_requested.emit(vid, pos))
            hl.addWidget(ts_btn)

            lbl = ElidedLabel(f"{video_cache[bm.video_id]}  {bm.label or 'Scene'}", parent=row)
            hl.addWidget(lbl, 1)

            del_btn = SvgIconButton("close", icon_size=14, min_size=(28, 28), parent=row)
            del_btn.clicked.connect(lambda _=False, bid=bm.id: self._delete_bookmark(bid))
            hl.addWidget(del_btn)
            self._lay.addWidget(row)

    def _delete_bookmark(self, bm_id: int) -> None:
        self.library_service.stage_delete_bookmark(bm_id)
        self.refresh()
        host = find_undo_host(self)
        if host is not None:
            info_panel = getattr(getattr(host, "info_view", None), "panel", None)
            drawer_panel = getattr(getattr(getattr(host, "player_view", None), "info_drawer", None), "panel", None)
            for pnl in (info_panel, drawer_panel):
                if pnl is not None and getattr(pnl, "_video", None) is not None:
                    pnl.refresh_bookmarks()

        def _commit() -> None:
            self.library_service.commit_delete_bookmark(bm_id)

        def _undo() -> None:
            self.library_service.undo_delete_bookmark(bm_id)
            self.refresh()
            if host is not None:
                info_panel = getattr(getattr(host, "info_view", None), "panel", None)
                drawer_panel = getattr(getattr(getattr(host, "player_view", None), "info_drawer", None), "panel", None)
                for pnl in (info_panel, drawer_panel):
                    if pnl is not None and getattr(pnl, "_video", None) is not None:
                        pnl.refresh_bookmarks()

        if host is not None:
            host.schedule_undoable_action(
                i18n.tr("toast.bookmark_deleted"),
                commit_fn=_commit,
                undo_fn=_undo,
            )
        else:
            QTimer.singleShot(UNDO_TOAST_DURATION_MS, _commit)

    def _render_ratings(self, limit: int | None = None) -> None:
        videos = self.library_service.list_videos(sort_by="rating_desc")
        rated = [v for v in videos if getattr(v, "user_rating", None) or getattr(v, "user_note", "")]
        if limit is not None:
            rated = rated[:limit]
        if not rated:
            lbl = QLabel(i18n.tr("prof.rat_empty"), self._container)
            lbl.setProperty("role", "muted")
            self._lay.addWidget(lbl)
            return

        for item in rated:
            row = QFrame(self._container)
            row.setObjectName("RatingRow")
            row.setStyleSheet(
                f"QFrame#RatingRow {{ background-color: {theme.BG_SURFACE}; border: 1px solid {theme.BORDER_HAIRLINE}; border-radius: 7px; }}"
            )
            vl = QVBoxLayout(row)
            vl.setContentsMargins(12, 9, 12, 9)
            vl.setSpacing(4)
            top = QHBoxLayout()
            t_lbl = ElidedLabel(item.display_title, parent=row)
            t_lbl.setStyleSheet("font-size: 14px; font-weight: 600;")
            top.addWidget(t_lbl, 1)
            if getattr(item, "user_rating", None):
                r_lbl = QLabel(i18n.tr("prof.rating_prefix", r=item.user_rating), row)
                r_lbl.setStyleSheet(f"font-family: {theme.FONT_MONO}; font-size: 12px; color: {theme.ACCENT_PRIMARY};")
                top.addWidget(r_lbl)
            info_btn = QPushButton(i18n.escape_mnemonic(i18n.tr("btn.about_video")), row)
            info_btn.clicked.connect(lambda _=False, vid=item.id: self.info_requested.emit(vid))
            top.addWidget(info_btn)
            vl.addLayout(top)
            if getattr(item, "user_note", ""):
                note_lbl = QLabel(item.user_note, row)
                note_lbl.setProperty("role", "muted")
                note_lbl.setWordWrap(True)
                vl.addWidget(note_lbl)
            self._lay.addWidget(row)


class WatchedFoldersView(QWidget):
    scan_requested = Signal(list, int)
    toast_requested = Signal(str, str)

    def __init__(self, library_service: LibraryService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.library_service = library_service

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self._scroll = QScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(self._scroll)

        self._container = QWidget(self._scroll)
        self._scroll.setWidget(self._container)
        self._lay = QVBoxLayout(self._container)
        self._lay.setContentsMargins(24, 20, 24, 28)
        self._lay.setSpacing(16)

    def retranslate_ui(self) -> None:
        self.refresh()

    def refresh(self) -> None:
        _clear_layout(self._lay)
        top = QHBoxLayout()
        head = QLabel(i18n.tr("folders.title"), self._container)
        head.setProperty("role", "h1")
        top.addWidget(head)
        top.addStretch(1)

        rescan_all = QPushButton(i18n.escape_mnemonic(i18n.tr("folders.rescan_all")), self._container)
        rescan_all.setIcon(theme.render_svg_icon("refresh", size=14))
        rescan_all.clicked.connect(self._on_rescan_all)
        top.addWidget(rescan_all)

        add_btn = QPushButton(i18n.escape_mnemonic(i18n.tr("folders.add")), self._container)
        add_btn.setProperty("variant", "primary")
        add_btn.setIcon(theme.render_svg_icon("folder", size=15, color=theme.ON_ACCENT))
        add_btn.clicked.connect(self.prompt_add_folder)
        top.addWidget(add_btn)
        self._lay.addLayout(top)

        auto_cb = QCheckBox(i18n.escape_mnemonic(i18n.tr("folders.auto_scan")), self._container)
        auto_cb.setChecked(bool(self.library_service.get_setting("auto_scan_folders", True)))
        auto_cb.toggled.connect(lambda val: self.library_service.set_setting("auto_scan_folders", bool(val)))
        self._lay.addWidget(auto_cb)

        folders = self.library_service.list_watched_folders() if hasattr(self.library_service, "list_watched_folders") else []
        if not folders:
            empty = EmptyStateWidget(
                logo_dir=config.LOGO_DIR,
                title=i18n.tr("folders.empty_title"),
                subtitle=i18n.tr("folders.empty_sub"),
                action_text=i18n.tr("folders.add"),
                parent=self._container,
            )
            empty.action_triggered.connect(self.prompt_add_folder)
            self._lay.addWidget(empty)
            self._lay.addStretch(1)
            return

        for f in folders:
            row = QFrame(self._container)
            row.setObjectName("WatchedFolderRow")
            row.setStyleSheet(
                f"QFrame#WatchedFolderRow {{ background-color: {theme.BG_SURFACE}; border: 1px solid {theme.BORDER_HAIRLINE}; border-radius: 7px; }}"
            )
            hl = QHBoxLayout(row)
            hl.setContentsMargins(12, 10, 10, 10)
            hl.setSpacing(10)

            path_lbl = ElidedLabel(f.folder_path, mode=Qt.TextElideMode.ElideMiddle, parent=row)
            path_lbl.setStyleSheet("font-size: 14px; font-weight: 500;")
            hl.addWidget(path_lbl, 1)

            if not f.exists:
                hl.addWidget(StatusBadge(i18n.tr("folders.missing"), kind="error", parent=row))

            scan_btn = QPushButton(i18n.escape_mnemonic(i18n.tr("folders.scan")), row)
            scan_btn.setEnabled(f.exists)
            scan_btn.clicked.connect(lambda _=False, p=Path(f.folder_path), fid=f.id: self.scan_requested.emit([p], fid))
            hl.addWidget(scan_btn)

            rm_btn = SvgIconButton("trash", icon_size=14, min_size=(32, 32), parent=row)
            rm_btn.clicked.connect(lambda _=False, fid=f.id: self._remove_folder(fid))
            hl.addWidget(rm_btn)
            self._lay.addWidget(row)

        self._lay.addStretch(1)

    def prompt_add_folder(self) -> None:
        folder_str = QFileDialog.getExistingDirectory(self, i18n.tr("folders.pick_title"))
        if not folder_str:
            return
        folder = Path(folder_str)
        if hasattr(self.library_service, "add_watched_folder"):
            wf = self.library_service.add_watched_folder(folder, auto_scan=True)
            self.refresh()
            self.scan_requested.emit([folder], wf.id)
        else:
            self.scan_requested.emit([folder], 0)

    def _on_rescan_all(self) -> None:
        if not hasattr(self.library_service, "list_watched_folders"):
            return
        folders = [f for f in self.library_service.list_watched_folders() if f.exists]
        for f in folders:
            self.scan_requested.emit([Path(f.folder_path)], f.id)

    def _remove_folder(self, folder_id: int) -> None:
        self.library_service.remove_watched_folder(folder_id)
        self.refresh()


def _clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        w = item.widget()
        if w is not None:
            w.hide()
            w.setParent(None)
            w.deleteLater()
        else:
            sub = item.layout()
            if sub is not None:
                _clear_layout(sub)
                sub.deleteLater()
