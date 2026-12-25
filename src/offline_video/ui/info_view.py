from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import QEvent, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from offline_video import config
from offline_video.core.library_service import LibraryService
from offline_video.core.models import (
    LocalSubtitle,
    ProbeResult,
    SubtitleCandidate,
    VideoBookmark,
    VideoItem,
)
from offline_video.core.parser import parse_search_query
from offline_video.media.prober import MediaProber
from offline_video.subtitles import languages as lang_mod
from offline_video.subtitles import storage as sub_storage
from offline_video.ui import i18n, theme
from offline_video.ui.widgets import (
    CompactStepper,
    ElidedLabel,
    HairlineDivider,
    StarRatingWidget,
    StatusBadge,
    SvgIconButton,
    UNDO_TOAST_DURATION_MS,
    find_undo_host,
)

_AUDIO_COMBO_CODES: tuple[str, ...] = ("en", "ja", "ko", "fr", "de", "es")


class _SubtitleSearchWorker(QThread):
    completed = Signal(list, list)
    failed = Signal(str, bool, str)

    def __init__(
        self,
        title: str,
        target_languages: list[str],
        media_type: str,
        season: int | None,
        episode: int | None,
        *,
        file_path: Path | None = None,
        file_size_bytes: int = 0,
        duration_sec: float = 0.0,
        fps: float = 0.0,
        original_filename: str = "",
        selected_imdb_id: str = "",
        ui_lang: str = "ru",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._title = title
        self._target_languages = target_languages
        self._media_type = media_type
        self._season = season
        self._episode = episode
        self._file_path = file_path
        self._file_size_bytes = file_size_bytes
        self._duration_sec = duration_sec
        self._fps = fps
        self._original_filename = original_filename
        self._selected_imdb_id = selected_imdb_id
        self._ui_lang = ui_lang

    def run(self) -> None:
        import offline_video.subtitles.providers as prov_mod

        imdb_cands: list[tuple[str, str, str, str, int | None]] = []
        try:
            try:
                results = prov_mod.search_subtitles(
                    self._title,
                    self._target_languages,
                    media_type=self._media_type,
                    season=self._season,
                    episode=self._episode,
                    file_path=self._file_path,
                    file_size_bytes=self._file_size_bytes,
                    duration_sec=self._duration_sec,
                    fps=self._fps,
                    original_filename=self._original_filename,
                    selected_imdb_id=self._selected_imdb_id,
                    ui_lang=self._ui_lang,
                    out_imdb_candidates=imdb_cands,
                )
            except TypeError:
                results = prov_mod.search_subtitles(
                    self._title,
                    self._target_languages,
                    media_type=self._media_type,
                    season=self._season,
                    episode=self._episode,
                )
            self.completed.emit(list(results), imdb_cands)
        except prov_mod.SubtitleSearchError as exc:
            self.failed.emit(
                str(exc),
                bool(getattr(exc, "is_offline", False)),
                str(getattr(exc, "error_code", "") or ""),
            )
        except Exception as exc:
            self.failed.emit(str(exc), False, "")


class _SubtitleResyncWorker(QThread):
    finished_result = Signal(str)

    def __init__(self, library_service, subtitle_id: int, parent=None) -> None:
        super().__init__(parent)
        self._svc = library_service
        self._sid = int(subtitle_id)

    def run(self) -> None:
        try:
            res = self._svc.resync_subtitle(self._sid)
            if res.applied:
                self.finished_result.emit("ok")
            elif res.reason.startswith("already in sync"):
                self.finished_result.emit("same")
            else:
                self.finished_result.emit("fail")
        except Exception:
            self.finished_result.emit("fail")


class _SubtitleDownloadWorker(QThread):
    completed = Signal(object, str, str, list, int)
    failed = Signal(str, bool, str)

    def __init__(
        self,
        candidate: SubtitleCandidate,
        video_id: int,
        data_dir: Path,
        *,
        series_videos: list[VideoItem] | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._candidate = candidate
        self._video_id = video_id
        self._subtitles_dir = Path(data_dir) / "subtitles"
        self._series_videos = list(series_videos or [])

    def run(self) -> None:
        import offline_video.subtitles.providers as prov_mod

        try:
            ext_hint = f".{self._candidate.file_format.lstrip('.')}" if self._candidate.file_format else ".srt"
            title_hint = self._candidate.title or self._candidate.release_info or "subtitle"
            if hasattr(prov_mod, "fetch_subtitle_raw_bytes"):
                raw_bytes = prov_mod.fetch_subtitle_raw_bytes(self._candidate)
                if len(self._series_videos) > 1:
                    dist = sub_storage.distribute_season_zip_bytes(
                        raw_bytes,
                        series_videos=self._series_videos,
                        language_code=self._candidate.language_code,
                        subtitles_dir=self._subtitles_dir,
                    )
                    if len(dist) >= 2:
                        serializable = [(vid, str(p), ext, ttl) for vid, p, ext, ttl in dist]
                        self.completed.emit(self._candidate, "", "", serializable, self._video_id)
                        return
                saved_path, fmt_ext = sub_storage.save_subtitle_bytes(
                    raw_bytes,
                    video_id=self._video_id,
                    language_code=self._candidate.language_code,
                    title=title_hint,
                    ext_hint=ext_hint,
                    subtitles_dir=self._subtitles_dir,
                    target_season=self._candidate.matched_season,
                    target_episode=self._candidate.matched_episode,
                )
            else:
                saved_path, fmt_ext = prov_mod.download_subtitle(
                    self._candidate,
                    self._video_id,
                    subtitles_dir=self._subtitles_dir,
                )
            self.completed.emit(self._candidate, str(saved_path), str(fmt_ext), [], self._video_id)
        except prov_mod.SubtitleSearchError as exc:
            self.failed.emit(
                str(exc),
                bool(getattr(exc, "is_offline", False)),
                str(getattr(exc, "error_code", "") or ""),
            )
        except Exception as exc:
            self.failed.emit(str(exc), False, "")


class _SeasonSubtitleBatchWorker(QThread):
    progress = Signal(int, int, str)
    completed = Signal(list, int)
    failed = Signal(str, bool, str)

    def __init__(
        self,
        episodes: list[VideoItem],
        series_query: str,
        target_languages: list[str],
        data_dir: Path,
        *,
        selected_imdb_id: str = "",
        ui_lang: str = "ru",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._episodes = list(episodes)
        self._series_query = series_query
        self._target_languages = list(target_languages)
        self._subtitles_dir = Path(data_dir) / "subtitles"
        self._selected_imdb_id = selected_imdb_id
        self._ui_lang = ui_lang

    def run(self) -> None:
        import offline_video.subtitles.providers as prov_mod

        saved_entries: list[tuple[int, SubtitleCandidate, str]] = []
        total = len(self._episodes)
        last_search_err: prov_mod.SubtitleSearchError | None = None

        for idx, ep in enumerate(self._episodes, start=1):
            if self.isInterruptionRequested():
                break
            self.progress.emit(idx, total, ep.display_title)
            try:
                results = prov_mod.search_subtitles(
                    self._series_query,
                    self._target_languages,
                    media_type="series",
                    season=ep.season_number,
                    episode=ep.episode_number,
                    file_path=Path(ep.file_path) if ep.file_path else None,
                    file_size_bytes=int(ep.file_size_bytes or 0),
                    duration_sec=float(ep.duration_sec or 0.0),
                    fps=float(getattr(ep, "fps", 0.0) or 0.0),
                    original_filename=ep.original_filename or "",
                    selected_imdb_id=self._selected_imdb_id,
                    ui_lang=self._ui_lang,
                )
            except prov_mod.SubtitleSearchError as exc:
                last_search_err = exc
                if getattr(exc, "is_offline", False):
                    self.failed.emit(str(exc), True, str(getattr(exc, "error_code", "") or ""))
                    return
                continue
            except Exception:
                continue

            if not results:
                continue
            best = next((c for c in results if getattr(c, "is_best_match", False)), results[0])
            try:
                saved_path, _ext = prov_mod.download_subtitle(
                    best,
                    ep.id,
                    subtitles_dir=self._subtitles_dir,
                )
                saved_entries.append((ep.id, best, str(saved_path)))
            except Exception:
                continue

        if not saved_entries and last_search_err is not None:
            self.failed.emit(
                str(last_search_err),
                bool(getattr(last_search_err, "is_offline", False)),
                str(getattr(last_search_err, "error_code", "") or ""),
            )
            return

        self.completed.emit(saved_entries, total)


class VideoInfoPanel(QWidget):
    """Shared Video Info & Subtitle Assistant panel used in InfoView and InfoDrawerOverlay."""

    play_requested = Signal(int)
    back_requested = Signal()
    subtitle_selected = Signal(int, str)
    subtitles_changed = Signal(int)
    subtitle_timing_reset = Signal(int)
    video_updated = Signal(int)
    video_deleted = Signal(int)
    bookmark_jump_requested = Signal(float)
    toast_requested = Signal(str, str)

    def __init__(
        self,
        library_service: LibraryService,
        *,
        compact_drawer: bool = False,
        position_provider: Callable[[], float] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.library_service = library_service
        self.compact_drawer = compact_drawer
        self._position_provider = position_provider
        self._video: VideoItem | None = None
        self._local_subs: list[LocalSubtitle] = []
        self._bookmarks: list[VideoBookmark] = []
        self._search_results: list[SubtitleCandidate] = []
        self._result_buttons: list[tuple[SubtitleCandidate, QPushButton]] = []
        self._imdb_candidates: list[tuple[str, str, str, str, int | None]] = []
        self._search_worker: _SubtitleSearchWorker | None = None
        self._download_worker: _SubtitleDownloadWorker | None = None
        self._season_worker: _SeasonSubtitleBatchWorker | None = None
        self._lang_checks: dict[str, QCheckBox] = {}
        self._syncing_form = False

        self._build_ui()
        self.retranslate_ui()

    def cleanup_workers(self) -> None:
        for attr in ("_search_worker", "_download_worker", "_season_worker"):
            worker = getattr(self, attr, None)
            if worker is not None:
                try:
                    if worker.isRunning():
                        worker.requestInterruption()
                        worker.wait(1500)
                except RuntimeError:
                    pass
                setattr(self, attr, None)

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        header_widget = QWidget(self)
        header_widget.setObjectName("InfoHeader")
        header_widget.setStyleSheet(
            f"QWidget#InfoHeader {{ background-color: {theme.BG_SURFACE}; border-bottom: 1px solid {theme.BORDER_HAIRLINE}; }}"
        )
        header = QHBoxLayout(header_widget)
        header.setContentsMargins(16 if self.compact_drawer else 24, 12, 16 if self.compact_drawer else 24, 12)
        header.setSpacing(10)

        self._back_btn: SvgIconButton | None = None
        self._close_btn: SvgIconButton | None = None
        if not self.compact_drawer:
            self._back_btn = SvgIconButton("back", "", icon_size=16, variant="ghost", parent=header_widget)
            self._back_btn.clicked.connect(self.back_requested.emit)
            header.addWidget(self._back_btn)

        self._header_title = ElidedLabel("", parent=header_widget)
        self._header_title.setProperty("role", "h2")
        header.addWidget(self._header_title, 1)

        if self.compact_drawer:
            self._close_btn = SvgIconButton("close", icon_size=16, min_size=(34, 34), parent=header_widget)
            self._close_btn.clicked.connect(self.back_requested.emit)
            header.addWidget(self._close_btn)
        else:
            self._watch_btn = QPushButton("", header_widget)
            self._watch_btn.setProperty("variant", "primary")
            self._watch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            self._watch_btn.setIcon(theme.render_svg_icon("play", size=15, color=theme.ON_ACCENT))
            self._watch_btn.clicked.connect(self._on_watch_clicked)
            header.addWidget(self._watch_btn)

        outer.addWidget(header_widget)

        self._scroll = QScrollArea(self)
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.viewport().installEventFilter(self)
        outer.addWidget(self._scroll, 1)

        self._scroll_body = QWidget(self._scroll)
        self._scroll.setWidget(self._scroll_body)
        body = self._scroll_body
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(16 if self.compact_drawer else 24, 18, 16 if self.compact_drawer else 24, 24)
        body_layout.setSpacing(16)

        self._missing_banner = QFrame(body)
        self._missing_banner.setObjectName("MissingBanner")
        self._missing_banner.setStyleSheet(
            "QFrame#MissingBanner { background-color: rgba(223, 95, 90, 0.10); "
            "border: 1px solid rgba(223, 95, 90, 0.45); border-radius: 8px; }"
        )
        miss_lay = QHBoxLayout(self._missing_banner)
        miss_lay.setContentsMargins(12, 10, 12, 10)
        miss_lay.setSpacing(10)
        self._missing_badge = StatusBadge("", kind="error", parent=self._missing_banner)
        miss_lay.addWidget(self._missing_badge)
        miss_lay.addStretch(1)
        self._relink_btn = QPushButton("", self._missing_banner)
        self._relink_btn.setIcon(theme.render_svg_icon("link", size=14))
        self._relink_btn.clicked.connect(self._on_relink_file)
        self._remove_missing_btn = QPushButton("", self._missing_banner)
        self._remove_missing_btn.setProperty("variant", "danger")
        self._remove_missing_btn.clicked.connect(self._on_delete_video)
        miss_lay.addWidget(self._relink_btn)
        miss_lay.addWidget(self._remove_missing_btn)
        self._missing_banner.setVisible(False)
        body_layout.addWidget(self._missing_banner)

        if self.compact_drawer:
            main_cols = QVBoxLayout()
            main_cols.setSpacing(18)
            self._right_col = QVBoxLayout()
            self._right_col.setSpacing(14)
            self._left_col = QVBoxLayout()
            self._left_col.setSpacing(14)
            main_cols.addLayout(self._right_col)
            main_cols.addWidget(HairlineDivider(parent=body))
            main_cols.addLayout(self._left_col)
            body_layout.addLayout(main_cols)
        else:
            cols = QHBoxLayout()
            cols.setSpacing(24)
            left_wrap = QWidget(body)
            left_wrap.setFixedWidth(340)
            self._left_col = QVBoxLayout(left_wrap)
            self._left_col.setContentsMargins(0, 0, 0, 0)
            self._left_col.setSpacing(14)

            self._right_col = QVBoxLayout()
            self._right_col.setSpacing(14)

            cols.addWidget(left_wrap, alignment=Qt.AlignmentFlag.AlignTop)
            cols.addWidget(HairlineDivider(vertical=True, parent=body))
            cols.addLayout(self._right_col, 1)
            body_layout.addLayout(cols)

        self._build_left_metadata_section()
        self._build_right_subtitles_and_bookmarks_section()
        body_layout.addStretch(1)

    def _build_left_metadata_section(self) -> None:
        if not self.compact_drawer:
            self._thumb_label = QLabel(self)
            self._thumb_label.setFixedSize(340, 191)
            self._thumb_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._thumb_label.setStyleSheet(
                f"background-color: {theme.BG_SURFACE}; border: 1px solid {theme.BORDER_HAIRLINE}; border-radius: 8px;"
            )
            self._left_col.addWidget(self._thumb_label)
        else:
            self._thumb_label = None

        curation_grid = QGridLayout()
        curation_grid.setSpacing(8)
        self._fav_btn = QPushButton("", self)
        self._fav_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._fav_btn.setIcon(theme.render_svg_icon("star", size=15))
        self._fav_btn.clicked.connect(self._on_toggle_favorite)

        self._queue_btn = QPushButton("", self)
        self._queue_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._queue_btn.setIcon(theme.render_svg_icon("queue", size=15))
        self._queue_btn.clicked.connect(self._on_toggle_queue)

        self._col_btn = QPushButton("", self)
        self._col_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._col_btn.setIcon(theme.render_svg_icon("layers", size=15))
        self._col_btn.clicked.connect(self._on_pick_collection)

        curation_grid.addWidget(self._fav_btn, 0, 0)
        curation_grid.addWidget(self._queue_btn, 0, 1)
        curation_grid.addWidget(self._col_btn, 1, 0, 1, 2)
        self._left_col.addLayout(curation_grid)

        self._rating_lbl = QLabel("", self)
        self._rating_lbl.setProperty("role", "muted")
        self._left_col.addWidget(self._rating_lbl)
        self._rating_widget = StarRatingWidget(parent=self)
        self._rating_widget.rating_changed.connect(self._on_rating_changed)
        self._left_col.addWidget(self._rating_widget)

        self._title_lbl = QLabel("", self)
        self._title_lbl.setProperty("role", "muted")
        self._left_col.addWidget(self._title_lbl)

        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        self._title_edit = QLineEdit(self)
        self._title_edit.setMinimumWidth(0)
        self._save_title_btn = QPushButton("", self)
        self._save_title_btn.clicked.connect(self._on_save_metadata)
        title_row.addWidget(self._title_edit, 1)
        title_row.addWidget(self._save_title_btn)
        self._left_col.addLayout(title_row)

        type_grid = QGridLayout()
        type_grid.setSpacing(8)
        self._type_lbl = QLabel("", self)
        type_grid.addWidget(self._type_lbl, 0, 0)
        self._type_combo = QComboBox(self)
        self._type_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._type_combo.setMinimumContentsLength(6)
        self._type_combo.setMinimumWidth(0)
        self._type_combo.addItem("", "movie")
        self._type_combo.addItem("", "series")
        self._type_combo.currentIndexChanged.connect(self._on_type_changed)
        type_grid.addWidget(self._type_combo, 0, 1, 1, 3)

        self._series_label = QLabel("", self)
        self._series_edit = QLineEdit(self)
        self._series_edit.setMinimumWidth(0)
        type_grid.addWidget(self._series_label, 1, 0)
        type_grid.addWidget(self._series_edit, 1, 1, 1, 3)

        self._season_label = QLabel("", self)
        self._season_spin = CompactStepper(min_val=0, max_val=99, fixed_width=88, parent=self)
        self._season_spin.valueChanged.connect(self._on_left_se_changed)
        self._episode_label = QLabel("", self)
        self._episode_spin = CompactStepper(min_val=0, max_val=999, fixed_width=96, parent=self)
        self._episode_spin.valueChanged.connect(self._on_left_se_changed)
        type_grid.addWidget(self._season_label, 2, 0)
        type_grid.addWidget(self._season_spin, 2, 1)
        type_grid.addWidget(self._episode_label, 2, 2)
        type_grid.addWidget(self._episode_spin, 2, 3)
        self._left_col.addLayout(type_grid)

        self._note_lbl = QLabel("", self)
        self._note_lbl.setProperty("role", "muted")
        self._left_col.addWidget(self._note_lbl)
        self._note_edit = QPlainTextEdit(self)
        self._note_edit.setFixedHeight(64)
        self._note_edit.setStyleSheet(
            f"background-color: {theme.BG_ELEVATED}; border: 1px solid {theme.BORDER_HAIRLINE}; border-radius: 7px; padding: 6px; font-size: 13px;"
        )
        self._left_col.addWidget(self._note_edit)

        self._save_note_btn = QPushButton("", self)
        self._save_note_btn.clicked.connect(self._on_save_metadata)
        self._left_col.addWidget(self._save_note_btn)

        self._left_col.addWidget(HairlineDivider(parent=self))

        self._meta_head = QLabel("", self)
        self._meta_head.setProperty("role", "section")
        self._left_col.addWidget(self._meta_head)

        self._meta_grid = QGridLayout()
        self._meta_grid.setHorizontalSpacing(12)
        self._meta_grid.setVerticalSpacing(5)
        self._meta_grid.setColumnStretch(1, 1)
        self._meta_captions: dict[str, QLabel] = {}
        self._meta_values: dict[str, QLabel] = {}
        for idx, key in enumerate(("format", "duration", "position", "size", "path")):
            k_lbl = QLabel("", self)
            k_lbl.setProperty("role", "muted")
            v_lbl = ElidedLabel("", mode=Qt.TextElideMode.ElideMiddle, parent=self)
            v_lbl.setStyleSheet(f"font-size: 13px; color: {theme.TEXT_PRIMARY};")
            if key in ("duration", "position"):
                v_lbl.setStyleSheet(f"font-family: {theme.FONT_MONO}; font-size: 13px; color: {theme.TEXT_PRIMARY};")
            self._meta_captions[key] = k_lbl
            self._meta_values[key] = v_lbl
            self._meta_grid.addWidget(k_lbl, idx, 0)
            self._meta_grid.addWidget(v_lbl, idx, 1)
        self._left_col.addLayout(self._meta_grid)

        pos_actions = QHBoxLayout()
        pos_actions.setSpacing(8)
        self._restart_btn = QPushButton("", self)
        self._restart_btn.setIcon(theme.render_svg_icon("refresh", size=14))
        self._restart_btn.clicked.connect(self._on_reset_progress)
        self._watched_btn = QPushButton("", self)
        self._watched_btn.setIcon(theme.render_svg_icon("check", size=14))
        self._watched_btn.clicked.connect(self._on_toggle_watched)
        pos_actions.addWidget(self._restart_btn)
        pos_actions.addWidget(self._watched_btn)
        self._left_col.addLayout(pos_actions)

        self._left_col.addWidget(HairlineDivider(parent=self))

        self._audio_head = QLabel("", self)
        self._audio_head.setProperty("role", "section")
        self._left_col.addWidget(self._audio_head)
        self._audio_tracks_box = QVBoxLayout()
        self._audio_tracks_box.setSpacing(4)
        self._left_col.addLayout(self._audio_tracks_box)

        self._series_pref_box = QWidget(self)
        sp_lay = QVBoxLayout(self._series_pref_box)
        sp_lay.setContentsMargins(0, 8, 0, 0)
        sp_lay.setSpacing(6)
        sp_lay.addWidget(HairlineDivider(parent=self._series_pref_box))
        self._sp_title = QLabel("", self._series_pref_box)
        self._sp_title.setProperty("role", "section")
        sp_lay.addWidget(self._sp_title)
        sp_grid = QGridLayout()
        sp_grid.setSpacing(6)
        self._sp_audio_lbl = QLabel("", self._series_pref_box)
        sp_grid.addWidget(self._sp_audio_lbl, 0, 0)
        self._sp_audio_edit = QLineEdit(self._series_pref_box)
        self._sp_audio_edit.setMinimumWidth(0)
        self._sp_audio_edit.setPlaceholderText("en, ja")
        sp_grid.addWidget(self._sp_audio_edit, 0, 1)
        self._sp_sub_lbl = QLabel("", self._series_pref_box)
        sp_grid.addWidget(self._sp_sub_lbl, 1, 0)
        self._sp_sub_edit = QLineEdit(self._series_pref_box)
        self._sp_sub_edit.setMinimumWidth(0)
        self._sp_sub_edit.setPlaceholderText("en")
        sp_grid.addWidget(self._sp_sub_edit, 1, 1)
        self._sp_intro_lbl = QLabel("", self._series_pref_box)
        sp_grid.addWidget(self._sp_intro_lbl, 2, 0)
        self._sp_intro_spin = QSpinBox(self._series_pref_box)
        self._sp_intro_spin.setRange(5, 300)
        self._sp_intro_spin.setValue(85)
        self._sp_intro_spin.setMaximumWidth(96)
        sp_grid.addWidget(self._sp_intro_spin, 2, 1)
        sp_lay.addLayout(sp_grid)
        self._sp_save_btn = QPushButton("", self._series_pref_box)
        self._sp_save_btn.clicked.connect(self._on_save_series_pref)
        sp_lay.addWidget(self._sp_save_btn, alignment=Qt.AlignmentFlag.AlignLeft)
        self._series_pref_box.setVisible(False)
        self._left_col.addWidget(self._series_pref_box)

        self._delete_btn: QPushButton | None = None
        if not self.compact_drawer:
            self._left_col.addWidget(HairlineDivider(parent=self))
            self._delete_btn = QPushButton("", self)
            self._delete_btn.setProperty("variant", "danger")
            self._delete_btn.setIcon(theme.render_svg_icon("trash", size=14, color=theme.STATUS_ERROR))
            self._delete_btn.clicked.connect(self._on_delete_video)
            self._left_col.addWidget(self._delete_btn, alignment=Qt.AlignmentFlag.AlignLeft)

    def _build_right_subtitles_and_bookmarks_section(self) -> None:
        sub_head_row = QHBoxLayout()
        sub_head_row.setSpacing(8)
        self._sub_head = QLabel("", self)
        self._sub_head.setProperty("role", "section")
        sub_head_row.addWidget(self._sub_head, 1)
        self._import_sub_btn = QPushButton("", self)
        self._import_sub_btn.setStyleSheet("padding: 5px 10px; font-size: 12px;")
        self._import_sub_btn.setIcon(theme.render_svg_icon("upload", size=14))
        self._import_sub_btn.clicked.connect(self._on_import_local_subtitle)
        sub_head_row.addWidget(self._import_sub_btn)
        self._right_col.addLayout(sub_head_row)

        self._local_subs_layout = QVBoxLayout()
        self._local_subs_layout.setSpacing(6)
        self._right_col.addLayout(self._local_subs_layout)

        self._right_col.addWidget(HairlineDivider(parent=self))

        self._assist_head = QLabel("", self)
        self._assist_head.setProperty("role", "section")
        self._right_col.addWidget(self._assist_head)

        self._assist_sub = QLabel("", self)
        self._assist_sub.setProperty("role", "muted")
        self._assist_sub.setWordWrap(True)
        self._right_col.addWidget(self._assist_sub)

        form = QGridLayout()
        form.setHorizontalSpacing(10)
        form.setVerticalSpacing(8)
        form.setColumnStretch(1, 1)

        self._search_title_lbl = QLabel("", self)
        form.addWidget(self._search_title_lbl, 0, 0)
        self._search_title_edit = QLineEdit(self)
        self._search_title_edit.setMinimumWidth(0)
        self._search_title_edit.returnPressed.connect(self._on_search_subtitles)
        form.addWidget(self._search_title_edit, 0, 1)

        self._search_se_lbl = QLabel("", self)
        form.addWidget(self._search_se_lbl, 1, 0, alignment=Qt.AlignmentFlag.AlignTop if self.compact_drawer else Qt.AlignmentFlag.AlignVCenter)
        self._search_type_combo = QComboBox(self)
        self._search_type_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._search_type_combo.setMinimumContentsLength(6)
        self._search_type_combo.setMinimumWidth(0)
        self._search_type_combo.addItem("", "movie")
        self._search_type_combo.addItem("", "series")
        self._search_type_combo.currentIndexChanged.connect(self._on_search_type_changed)
        self._search_season_spin = CompactStepper(min_val=0, max_val=99, fixed_width=86, parent=self)
        self._search_season_spin.valueChanged.connect(self._on_search_se_changed)
        self._search_episode_spin = CompactStepper(min_val=0, max_val=999, fixed_width=94, parent=self)
        self._search_episode_spin.valueChanged.connect(self._on_search_se_changed)
        if self.compact_drawer:
            se_wrap = QWidget(self)
            se_col = QVBoxLayout(se_wrap)
            se_col.setContentsMargins(0, 0, 0, 0)
            se_col.setSpacing(6)
            se_col.addWidget(self._search_type_combo)
            steppers_row = QHBoxLayout()
            steppers_row.setContentsMargins(0, 0, 0, 0)
            steppers_row.setSpacing(8)
            steppers_row.addWidget(self._search_season_spin)
            steppers_row.addWidget(self._search_episode_spin)
            steppers_row.addStretch(1)
            se_col.addLayout(steppers_row)
            form.addWidget(se_wrap, 1, 1)
        else:
            se_row = QHBoxLayout()
            se_row.setSpacing(8)
            se_row.addWidget(self._search_type_combo)
            se_row.addWidget(self._search_season_spin)
            se_row.addWidget(self._search_episode_spin)
            se_row.addStretch(1)
            form.addLayout(se_row, 1, 1)

        self._imdb_disambig_lbl = QLabel("", self)
        self._imdb_disambig_combo = QComboBox(self)
        self._imdb_disambig_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._imdb_disambig_combo.setMinimumContentsLength(8)
        self._imdb_disambig_combo.setMinimumWidth(0)
        self._imdb_disambig_combo.currentIndexChanged.connect(self._on_imdb_disambig_changed)
        self._imdb_disambig_lbl.setVisible(False)
        self._imdb_disambig_combo.setVisible(False)
        form.addWidget(self._imdb_disambig_lbl, 2, 0)
        form.addWidget(self._imdb_disambig_combo, 2, 1)

        self._audio_lang_lbl = QLabel("", self)
        form.addWidget(self._audio_lang_lbl, 3, 0)
        self._audio_lang_combo = QComboBox(self)
        self._audio_lang_combo.setEditable(True)
        self._audio_lang_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self._audio_lang_combo.setMinimumContentsLength(6)
        self._audio_lang_combo.setMinimumWidth(0)
        self._repopulate_audio_combo("en")
        if self._audio_lang_combo.lineEdit() is not None:
            self._audio_lang_combo.lineEdit().textChanged.connect(self._on_audio_input_changed)
        self._audio_lang_combo.currentTextChanged.connect(self._on_audio_input_changed)
        form.addWidget(self._audio_lang_combo, 3, 1)

        self._wanted_subs_lbl = QLabel("", self)
        form.addWidget(self._wanted_subs_lbl, 4, 0, alignment=Qt.AlignmentFlag.AlignTop)
        self._lang_checks_wrap = QHBoxLayout()
        self._lang_checks_wrap.setSpacing(12)
        self._rebuild_lang_checkboxes(["en"], checked=[])
        form.addLayout(self._lang_checks_wrap, 4, 1)

        if self.compact_drawer:
            for lbl in (
                self._search_title_lbl,
                self._search_se_lbl,
                self._imdb_disambig_lbl,
                self._audio_lang_lbl,
                self._wanted_subs_lbl,
            ):
                lbl.setWordWrap(True)
                lbl.setMaximumWidth(126)

        self._right_col.addLayout(form)

        self._pairing_hint = QLabel("", self)
        self._pairing_hint.setProperty("role", "muted")
        self._pairing_hint.setWordWrap(True)
        self._right_col.addWidget(self._pairing_hint)

        search_row = QHBoxLayout()
        search_row.setSpacing(8)
        self._search_btn = QPushButton("", self)
        self._search_btn.setProperty("variant", "primary")
        if self.compact_drawer:
            self._search_btn.setProperty("compact_hud", "true")
        self._search_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._search_btn.setIcon(theme.render_svg_icon("search", size=15, color=theme.ON_ACCENT))
        self._search_btn.clicked.connect(self._on_search_subtitles)
        self._download_season_btn = QPushButton("", self)
        if self.compact_drawer:
            self._download_season_btn.setProperty("compact_hud", "true")
        self._download_season_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._download_season_btn.setIcon(theme.render_svg_icon("layers", size=14))
        self._download_season_btn.clicked.connect(self._on_download_season_subtitles)
        self._download_season_btn.setVisible(False)
        search_row.addWidget(self._search_btn)
        search_row.addWidget(self._download_season_btn)
        search_row.addStretch(1)
        self._right_col.addLayout(search_row)

        best_row = QHBoxLayout()
        best_row.setSpacing(8)
        self._download_best_btn = QPushButton("", self)
        self._download_best_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._download_best_btn.setIcon(theme.render_svg_icon("download", size=14))
        self._download_best_btn.clicked.connect(self._on_download_best_match)
        self._download_best_btn.setVisible(False)
        best_row.addWidget(self._download_best_btn)
        best_row.addStretch(1)
        self._right_col.addLayout(best_row)

        self._search_status = QLabel("", self)
        self._search_status.setProperty("role", "muted")
        self._search_status.setWordWrap(True)
        self._right_col.addWidget(self._search_status)

        self._results_layout = QVBoxLayout()
        self._results_layout.setSpacing(6)
        self._right_col.addLayout(self._results_layout)

        self._right_col.addWidget(HairlineDivider(parent=self))

        bm_head_row = QHBoxLayout()
        bm_head_row.setSpacing(8)
        self._bm_head = QLabel("", self)
        self._bm_head.setProperty("role", "section")
        bm_head_row.addWidget(self._bm_head, 1)
        self._add_bm_btn = QPushButton("", self)
        self._add_bm_btn.setStyleSheet("padding: 5px 10px; font-size: 12px;")
        self._add_bm_btn.setIcon(theme.render_svg_icon("bookmark", size=14))
        self._add_bm_btn.clicked.connect(self._on_add_bookmark_here)
        bm_head_row.addWidget(self._add_bm_btn)
        self._right_col.addLayout(bm_head_row)

        self._bookmarks_layout = QVBoxLayout()
        self._bookmarks_layout.setSpacing(6)
        self._right_col.addLayout(self._bookmarks_layout)
        if not self.compact_drawer:
            self._right_col.addStretch(1)

    def retranslate_ui(self) -> None:
        if self._back_btn is not None:
            self._back_btn.setText(i18n.tr("info.back"))
            self._back_btn.setToolTip(i18n.tr("info.back"))
        if self._close_btn is not None:
            self._close_btn.setToolTip(i18n.tr("info.close_tip"))
        self._missing_badge.set_status(i18n.tr("info.missing_disk"), kind="error")
        self._relink_btn.setText(i18n.escape_mnemonic(i18n.tr("item.relink")))
        self._remove_missing_btn.setText(i18n.escape_mnemonic(i18n.tr("menu.delete")))
        self._col_btn.setText(i18n.escape_mnemonic(i18n.tr("info.add_col")))
        self._rating_lbl.setText(i18n.tr("info.rating_lbl"))
        self._rating_widget.set_rating(self._rating_widget.rating())
        self._title_lbl.setText(i18n.tr("info.title_lbl"))
        self._title_edit.setPlaceholderText(i18n.tr("info.title_ph"))
        self._save_title_btn.setText(i18n.escape_mnemonic(i18n.tr("info.save")))
        self._type_lbl.setText(i18n.tr("info.type"))
        self._type_combo.setItemText(0, i18n.tr("info.type_movie"))
        self._type_combo.setItemText(1, i18n.tr("info.type_series"))
        self._series_label.setText(i18n.tr("info.series"))
        self._series_edit.setPlaceholderText(i18n.tr("info.series_ph"))
        self._season_label.setText(i18n.tr("info.season"))
        self._episode_label.setText(i18n.tr("info.episode"))
        self._note_lbl.setText(i18n.tr("info.note_lbl"))
        self._note_edit.setPlaceholderText(i18n.tr("info.note_ph"))
        self._save_note_btn.setText(i18n.escape_mnemonic(i18n.tr("info.save_meta")))
        self._meta_head.setText(i18n.tr("info.meta_head"))
        for key in ("format", "duration", "position", "size", "path"):
            self._meta_captions[key].setText(i18n.tr(f"info.{key}"))
        self._restart_btn.setText(i18n.escape_mnemonic(i18n.tr("menu.restart")))
        self._audio_head.setText(i18n.tr("info.audio_head"))
        self._sp_title.setText(i18n.tr("info.series_pref"))
        self._sp_audio_lbl.setText(i18n.tr("info.sp_audio"))
        self._sp_sub_lbl.setText(i18n.tr("info.sp_sub"))
        self._sp_intro_lbl.setText(i18n.tr("info.sp_intro"))
        self._sp_save_btn.setText(i18n.escape_mnemonic(i18n.tr("info.sp_save")))
        if self._delete_btn is not None:
            self._delete_btn.setText(i18n.escape_mnemonic(i18n.tr("menu.delete")))
        self._sub_head.setText(i18n.tr("info.local_subs"))
        self._import_sub_btn.setText(i18n.escape_mnemonic(i18n.tr("info.import_sub")))
        self._assist_head.setText(i18n.tr("info.search_head"))
        self._assist_sub.setText(i18n.tr("info.search_desc"))
        self._search_title_lbl.setText(i18n.tr("info.search_title"))
        self._search_title_edit.setPlaceholderText(i18n.tr("info.search_title_ph"))
        self._search_se_lbl.setText(i18n.tr("info.search_se"))
        self._search_type_combo.setItemText(0, i18n.tr("info.type_movie"))
        self._search_type_combo.setItemText(1, i18n.tr("info.type_series"))
        self._search_season_spin.setPrefix(i18n.tr("info.search_s_prefix"))
        self._search_episode_spin.setPrefix(i18n.tr("info.search_e_prefix"))
        self._imdb_disambig_lbl.setText(i18n.tr("info.show_match"))
        if self._imdb_disambig_combo.count() > 0:
            self._imdb_disambig_combo.setItemText(0, i18n.tr("info.show_auto"))
        self._audio_lang_lbl.setText(i18n.tr("info.audio_track"))
        if self._audio_lang_combo.lineEdit() is not None:
            self._audio_lang_combo.lineEdit().setPlaceholderText(i18n.tr("info.audio_track_ph"))
        self._wanted_subs_lbl.setText(i18n.tr("info.wanted_subs"))
        self._search_btn.setText(i18n.escape_mnemonic(i18n.tr("info.btn_find_subs")))
        self._download_season_btn.setText(i18n.escape_mnemonic(i18n.tr("info.btn_download_season")))
        self._download_best_btn.setText(i18n.escape_mnemonic(i18n.tr("info.btn_download_best")))
        self._bm_head.setText(i18n.tr("info.bm_head"))
        self._add_bm_btn.setText(i18n.escape_mnemonic(i18n.tr("info.bm_add_here")))

        cur_sel = lang_mod.parse_audio_track_input(self._audio_lang_combo.currentText())
        cur_code = next((c for c in cur_sel.codes if c != "ru"), "en")
        self._repopulate_audio_combo(cur_code)

        if self._video is not None:
            self.load_video(self._video.id)
        else:
            self._header_title.setText(i18n.tr("btn.about_video_full"))
            self._on_audio_input_changed(self._audio_lang_combo.currentText())

    def _repopulate_audio_combo(self, preserve_code: str = "en") -> None:
        ui_lang = i18n.get_lang()
        target_code = preserve_code if preserve_code in _AUDIO_COMBO_CODES else "en"
        items = [lang_mod.language_display_name(c, ui_lang=ui_lang) for c in _AUDIO_COMBO_CODES]
        self._audio_lang_combo.blockSignals(True)
        try:
            self._audio_lang_combo.clear()
            self._audio_lang_combo.addItems(items)
            self._audio_lang_combo.setCurrentText(lang_mod.language_display_name(target_code, ui_lang=ui_lang))
        finally:
            self._audio_lang_combo.blockSignals(False)

    def _clamp_scroll_body(self) -> None:
        vw = self._scroll.viewport().width()
        if vw > 80:
            self._scroll_body.setMaximumWidth(vw)
            self._scroll.horizontalScrollBar().setValue(0)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if watched is self._scroll.viewport() and event.type() == QEvent.Type.Resize:
            self._clamp_scroll_body()
        return super().eventFilter(watched, event)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._clamp_scroll_body()

    def load_video(self, video_id: int) -> None:
        if hasattr(self.library_service, "refresh_video_if_changed_on_disk"):
            item = self.library_service.refresh_video_if_changed_on_disk(video_id)
        else:
            item = self.library_service.get_video(video_id)
        if item is None:
            return
        self._video = item
        self._syncing_form = True
        try:
            self._header_title.setText(item.display_title)
            if not self.compact_drawer and hasattr(self, "_watch_btn"):
                if item.playback_position_sec > 0.5 and not item.is_completed:
                    self._watch_btn.setText(
                        i18n.escape_mnemonic(
                            i18n.tr("btn.resume_from", time=theme.format_duration(item.playback_position_sec))
                        )
                    )
                else:
                    self._watch_btn.setText(i18n.escape_mnemonic(i18n.tr("btn.watch")))

            file_ok = bool(item.file_exists and Path(item.file_path).exists())
            self._missing_banner.setVisible(not file_ok)

            if self._thumb_label is not None:
                self._render_thumbnail(item)

            self._title_edit.setText(item.display_title)
            self._type_combo.setCurrentIndex(1 if item.media_type == "series" else 0)
            self._series_edit.setText(item.series_name or "")
            self._season_spin.setValue(int(item.season_number or 0))
            self._episode_spin.setValue(int(item.episode_number or 0))
            self._toggle_series_fields(item.media_type == "series")

            self._search_type_combo.setCurrentIndex(1 if item.media_type == "series" else 0)
            self._search_season_spin.setValue(int(item.season_number or 0))
            self._search_episode_spin.setValue(int(item.episode_number or 0))
            self._sync_search_se_visibility(item.media_type == "series")
            self._imdb_candidates = []
            self._imdb_disambig_combo.clear()
            self._imdb_disambig_lbl.setVisible(False)
            self._imdb_disambig_combo.setVisible(False)
            self._download_best_btn.setVisible(False)
            self._result_buttons.clear()

            self._rating_widget.set_rating(getattr(item, "user_rating", None))
            self._note_edit.setPlainText(getattr(item, "user_note", "") or "")
            self._refresh_curation_buttons()

            fmt_parts = [
                p
                for p in (
                    item.container.upper(),
                    f"{item.width}x{item.height}" if item.width and item.height else "",
                    item.video_codec.upper(),
                )
                if p
            ]
            self._meta_values["format"].setText(" ".join(fmt_parts) if fmt_parts else "-")
            self._meta_values["duration"].setText(theme.format_duration(item.duration_sec))
            pos_text = i18n.tr("item.watched") if item.is_completed else theme.format_duration(item.playback_position_sec)
            self._meta_values["position"].setText(pos_text)
            self._meta_values["size"].setText(i18n.format_size(item.file_size_bytes))
            self._meta_values["path"].setText(item.file_path)

            self._watched_btn.setText(
                i18n.escape_mnemonic(
                    i18n.tr("menu.mark_unwatched") if item.is_completed else i18n.tr("menu.mark_watched")
                )
            )

            self._populate_audio_tracks(item)
            self._populate_series_preference(item)

            ui_lang = i18n.get_lang()
            default_query = (
                item.series_name.strip()
                if (item.media_type == "series" and item.series_name.strip())
                else item.display_title
            )
            self._search_title_edit.setText(default_query)
            audio_label = item.audio_label.strip()
            target_audio_code = "en"
            if audio_label and audio_label.lower() not in {"дорожка (рус-англ)", "bilingual (ru-en)"}:
                parsed_lbl = lang_mod.parse_audio_track_input(audio_label)
                non_ru = [c for c in parsed_lbl.codes if c != "ru"]
                if non_ru:
                    target_audio_code = non_ru[0]
            elif item.audio_tracks:
                langs = [lang_mod.normalize_language_code(t.lang) for t in item.audio_tracks if t.lang]
                langs = [c for c in langs if c not in ("und", "ru")]
                if "en" not in langs and langs:
                    target_audio_code = langs[0]
            self._repopulate_audio_combo(target_audio_code)
            for cb in self._lang_checks.values():
                cb.setChecked(False)
        finally:
            self._syncing_form = False

        self._on_audio_input_changed(self._audio_lang_combo.currentText())
        self.refresh_local_subtitles()
        self.refresh_bookmarks()
        self._clamp_scroll_body()

    def _render_thumbnail(self, item: VideoItem) -> None:
        if self._thumb_label is None:
            return
        if item.thumbnail_path and Path(item.thumbnail_path).exists():
            pm = QPixmap(item.thumbnail_path)
            if not pm.isNull():
                scaled = pm.scaled(
                    self._thumb_label.size(),
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
                self._thumb_label.setPixmap(scaled)
                return
        self._thumb_label.setPixmap(theme.render_svg_pixmap(theme.ICONS["film"], size=40, color=theme.TEXT_MUTED))

    def _toggle_series_fields(self, is_series: bool) -> None:
        for w in (
            self._series_label,
            self._series_edit,
            self._season_label,
            self._season_spin,
            self._episode_label,
            self._episode_spin,
        ):
            w.setVisible(is_series)

    def _refresh_curation_buttons(self) -> None:
        if self._video is None:
            return
        is_fav = bool(getattr(self._video, "is_favorite", False))
        self._fav_btn.setText(i18n.escape_mnemonic(i18n.tr("info.in_fav") if is_fav else i18n.tr("info.add_fav")))
        self._fav_btn.setIcon(
            theme.render_svg_icon(
                "star_filled" if is_fav else "star",
                size=15,
                color=theme.ACCENT_PRIMARY if is_fav else theme.TEXT_PRIMARY,
            )
        )
        in_queue = False
        if hasattr(self.library_service, "list_queue"):
            try:
                in_queue = any(v.id == self._video.id for v in self.library_service.list_queue())
            except Exception:
                in_queue = False
        self._queue_btn.setText(i18n.escape_mnemonic(i18n.tr("info.in_queue") if in_queue else i18n.tr("info.add_queue")))

    def _populate_audio_tracks(self, item: VideoItem) -> None:
        self._clear_layout(self._audio_tracks_box)
        if not item.audio_tracks:
            empty = QLabel(i18n.tr("info.audio_empty"), self)
            empty.setProperty("role", "muted")
            empty.setWordWrap(True)
            self._audio_tracks_box.addWidget(empty)
            return

        ui_lang = i18n.get_lang()
        prefix = "Track" if ui_lang == "en" else "Дорожка"
        for idx, trk in enumerate(item.audio_tracks, start=1):
            lang_name = lang_mod.language_display_name(trk.lang, ui_lang=ui_lang) if trk.lang else "-"
            ch_str = f"{trk.channels}.0" if trk.channels in (1, 2) else ("5.1" if trk.channels == 6 else ("7.1" if trk.channels == 8 else (f"{trk.channels}ch" if trk.channels else "")))
            details = " ".join(p for p in (trk.codec.upper(), ch_str) if p)
            text = f"{prefix} {idx}: {lang_name}" + (f" ({details})" if details else "")
            if trk.title and trk.title.lower() not in text.lower():
                text += f" [{trk.title}]"
            lbl = QLabel(text, self)
            lbl.setWordWrap(True)
            lbl.setStyleSheet(f"font-size: 13px; color: {theme.TEXT_SECONDARY};")
            self._audio_tracks_box.addWidget(lbl)

    def _populate_series_preference(self, item: VideoItem) -> None:
        if item.media_type != "series" or not item.series_name.strip() or not hasattr(self.library_service, "get_series_preference"):
            self._series_pref_box.setVisible(False)
            return
        self._series_pref_box.setVisible(True)
        pref = self.library_service.get_series_preference(item.series_name)
        if pref is not None:
            self._sp_audio_edit.setText(pref.preferred_audio_lang)
            self._sp_sub_edit.setText(pref.preferred_sub_lang)
            self._sp_intro_spin.setValue(int(pref.skip_intro_sec or 85))
        else:
            self._sp_audio_edit.setText("")
            self._sp_sub_edit.setText("")
            self._sp_intro_spin.setValue(85)

    def refresh_local_subtitles(self) -> None:
        if self._video is None:
            return
        self._video = self.library_service.get_video(self._video.id) or self._video
        try:
            if self.library_service.dedupe_local_subtitles(self._video.id):
                self._video = self.library_service.get_video(self._video.id) or self._video
        except Exception:
            pass
        self._local_subs = self.library_service.list_local_subtitles(self._video.id)
        self._clear_layout(self._local_subs_layout)

        active_key = self._video.selected_subtitle_key or ""

        ui_lang = i18n.get_lang()
        off_rb = QRadioButton(i18n.escape_mnemonic(i18n.tr("info.sub_off")), self)
        off_rb.setChecked(active_key == "")
        off_rb.toggled.connect(lambda checked: checked and self._select_subtitle_key(""))
        self._local_subs_layout.addWidget(off_rb)

        for emb in self._video.embedded_subs:
            key = f"emb:{emb.id}"
            lang_lbl = lang_mod.language_display_name(emb.lang, ui_lang=ui_lang) if emb.lang else emb.lang or "Sub"
            title_part = f" ({emb.title})" if emb.title else ""
            rb = QRadioButton(i18n.escape_mnemonic(f"{lang_lbl}{title_part} [{emb.codec.upper()}]"), self)
            rb.setChecked(active_key == key)
            rb.toggled.connect(lambda checked, k=key: checked and self._select_subtitle_key(k))
            self._local_subs_layout.addWidget(rb)

        for sub in self._local_subs:
            key = f"ext:{sub.id}"
            row_frame = QFrame(self)
            row_frame.setObjectName("LocalSubRow")

            if sub.language_code and sub.language_code != "und":
                sub_lang = lang_mod.language_display_name(sub.language_code, ui_lang=ui_lang)
                sub_text = f"{sub_lang} ({sub.language_code})"
            else:
                sub_text = sub.title or i18n.tr("info.sub_local_badge")
            rb = QRadioButton(i18n.escape_mnemonic(sub_text), row_frame)
            rb.setChecked(active_key == key)
            rb.toggled.connect(lambda checked, k=key: checked and self._select_subtitle_key(k))

            exists = Path(sub.file_path).exists()
            badge = StatusBadge(
                i18n.tr("info.sub_local_badge") if exists else i18n.tr("info.sub_missing_badge"),
                kind="success" if exists else "error",
                parent=row_frame,
            )

            pick_btn = QPushButton(
                i18n.escape_mnemonic(i18n.tr("info.sub_active") if active_key == key else i18n.tr("info.sub_pick")),
                row_frame,
            )
            pick_btn.setProperty("variant", "primary" if active_key == key else "")
            if self.compact_drawer:
                pick_btn.setProperty("compact_hud", "true")
            pick_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            pick_btn.clicked.connect(lambda _=False, k=key: self._select_subtitle_key(k))

            sync_btn: QPushButton | None = None
            if exists and Path(sub.file_path).suffix.lower() in {".srt", ".vtt"}:
                sync_btn = QPushButton(i18n.escape_mnemonic(i18n.tr("info.sub_resync")), row_frame)
                if self.compact_drawer:
                    sync_btn.setProperty("compact_hud", "true")
                sync_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                sync_btn.clicked.connect(
                    lambda _=False, sid=sub.id, b=sync_btn: self._on_resync_local_sub(sid, b)
                )

            del_btn = SvgIconButton("close", icon_size=14, min_size=(30, 30), parent=row_frame)
            del_btn.clicked.connect(lambda _=False, sid=sub.id: self._on_remove_local_sub(sid))

            if self.compact_drawer:
                outer_col = QVBoxLayout(row_frame)
                outer_col.setContentsMargins(10, 7, 8, 7)
                outer_col.setSpacing(6)

                top_row = QHBoxLayout()
                top_row.setContentsMargins(0, 0, 0, 0)
                top_row.setSpacing(8)
                top_row.addWidget(rb, 1)
                top_row.addWidget(del_btn)
                outer_col.addLayout(top_row)

                act_row = QHBoxLayout()
                act_row.setContentsMargins(24, 0, 0, 0)
                act_row.setSpacing(8)
                if not exists:
                    act_row.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)
                else:
                    badge.hide()
                act_row.addWidget(pick_btn)
                if sync_btn is not None:
                    act_row.addWidget(sync_btn)
                act_row.addStretch(1)
                outer_col.addLayout(act_row)
            else:
                row = QHBoxLayout(row_frame)
                row.setContentsMargins(10, 6, 8, 6)
                row.setSpacing(8)
                row.addWidget(rb, 1)
                row.addWidget(badge, 0, Qt.AlignmentFlag.AlignVCenter)
                row.addWidget(pick_btn)
                if sync_btn is not None:
                    row.addWidget(sync_btn)
                row.addWidget(del_btn)
            self._local_subs_layout.addWidget(row_frame)

    def _on_resync_local_sub(self, subtitle_id: int, button: QPushButton) -> None:
        button.setEnabled(False)
        button.setText(i18n.escape_mnemonic(i18n.tr("info.sub_resync_busy")))
        worker = _SubtitleResyncWorker(self.library_service, subtitle_id, self)
        self._resync_worker = worker

        def _done(kind: str) -> None:
            try:
                button.setText(i18n.escape_mnemonic(i18n.tr(f"info.sub_resync_{kind}")))
                if kind == "ok":
                    style = self.library_service.get_subtitle_style()
                    style.delay_sec = 0.0
                    style.speed = 1.0
                    self.library_service.save_subtitle_style(style)
                    self.subtitle_timing_reset.emit(int(subtitle_id))
                    self._select_subtitle_key(f"ext:{subtitle_id}")
                button.setEnabled(True)
            except RuntimeError:
                pass

        worker.finished_result.connect(_done)
        worker.finished.connect(worker.deleteLater)
        worker.start()

    def refresh_bookmarks(self) -> None:
        if self._video is None:
            return
        self._clear_layout(self._bookmarks_layout)
        if not hasattr(self.library_service, "list_bookmarks"):
            return
        self._bookmarks = self.library_service.list_bookmarks(self._video.id)
        if not self._bookmarks:
            hint = QLabel(i18n.tr("info.bm_empty"), self)
            hint.setProperty("role", "muted")
            hint.setWordWrap(True)
            self._bookmarks_layout.addWidget(hint)
            return

        for bm in self._bookmarks:
            row = QFrame(self)
            row.setObjectName("BookmarkRow")
            row.setStyleSheet(
                f"QFrame#BookmarkRow {{ background-color: {theme.BG_SURFACE}; border: 1px solid {theme.BORDER_HAIRLINE}; border-radius: 7px; }}"
            )
            hl = QHBoxLayout(row)
            hl.setContentsMargins(10, 6, 8, 6)
            hl.setSpacing(10)

            jump_btn = QPushButton(theme.format_duration(bm.position_sec), row)
            jump_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            jump_btn.setStyleSheet(
                f"font-family: {theme.FONT_MONO}; font-size: 12px; color: {theme.ACCENT_PRIMARY}; padding: 4px 8px;"
            )
            jump_btn.clicked.connect(lambda _=False, pos=bm.position_sec: self._jump_to_bookmark(pos))
            hl.addWidget(jump_btn)

            lbl = ElidedLabel(bm.label or "Scene", parent=row)
            hl.addWidget(lbl, 1)

            del_btn = SvgIconButton("close", icon_size=14, min_size=(28, 28), parent=row)
            del_btn.clicked.connect(lambda _=False, bid=bm.id: self._on_delete_bookmark(bid))
            hl.addWidget(del_btn)
            self._bookmarks_layout.addWidget(row)

    def _rebuild_lang_checkboxes(self, codes: list[str], checked: list[str] | None = None) -> None:
        prev_checked = {code for code, cb in self._lang_checks.items() if cb.isChecked()}
        target_checked = set(checked) if checked is not None else prev_checked
        self._clear_layout(self._lang_checks_wrap)
        self._lang_checks.clear()

        ordered: list[str] = []
        for c in [*codes, "en"]:
            if c and c != "ru" and c not in ordered:
                ordered.append(c)

        ui_lang = i18n.get_lang()
        for code in ordered:
            label = "English" if code == "en" else lang_mod.language_display_name(code, ui_lang=ui_lang)
            cb = QCheckBox(i18n.escape_mnemonic(label), self)
            cb.setChecked(code in target_checked)
            cb.toggled.connect(lambda _checked: self._refresh_pairing_hint())
            self._lang_checks[code] = cb
            self._lang_checks_wrap.addWidget(cb)
        self._lang_checks_wrap.addStretch(1)

    def _on_audio_input_changed(self, text: str) -> None:
        suggested = lang_mod.suggest_subtitle_languages(text)
        prev_checked = [c for c, cb in self._lang_checks.items() if cb.isChecked() and c in suggested]
        self._rebuild_lang_checkboxes(suggested, checked=prev_checked)
        self._refresh_pairing_hint()

    def _refresh_pairing_hint(self) -> None:
        ui_lang = i18n.get_lang()
        checked_codes = [code for code, cb in self._lang_checks.items() if cb.isChecked()]
        if checked_codes:
            names = ", ".join(lang_mod.language_display_name(c, ui_lang=ui_lang) for c in checked_codes)
            self._pairing_hint.setText(i18n.tr("info.hint_checked", langs=names))
            return
        sel = lang_mod.parse_audio_track_input(self._audio_lang_combo.currentText())
        other_codes = [c for c in sel.codes if c not in ("en", "ru")]
        if other_codes:
            orig_name = lang_mod.language_display_name(other_codes[0], ui_lang=ui_lang)
            self._pairing_hint.setText(i18n.tr("info.hint_other", lang=orig_name))
        else:
            self._pairing_hint.setText(i18n.tr("info.hint_en"))

    def _sync_search_se_visibility(self, is_series: bool) -> None:
        self._search_season_spin.setVisible(is_series)
        self._search_episode_spin.setVisible(is_series)
        if hasattr(self, "_download_season_btn"):
            self._download_season_btn.setVisible(is_series)

    def _on_left_se_changed(self) -> None:
        if self._syncing_form:
            return
        self._syncing_form = True
        try:
            self._search_season_spin.setValue(self._season_spin.value())
            self._search_episode_spin.setValue(self._episode_spin.value())
        finally:
            self._syncing_form = False

    def _on_search_type_changed(self) -> None:
        if self._syncing_form:
            return
        self._syncing_form = True
        try:
            is_series = self._search_type_combo.currentData() == "series"
            self._type_combo.setCurrentIndex(1 if is_series else 0)
            self._toggle_series_fields(is_series)
            self._sync_search_se_visibility(is_series)
        finally:
            self._syncing_form = False

    def _on_search_se_changed(self) -> None:
        if self._syncing_form:
            return
        self._syncing_form = True
        try:
            self._season_spin.setValue(self._search_season_spin.value())
            self._episode_spin.setValue(self._search_episode_spin.value())
        finally:
            self._syncing_form = False

    def _on_imdb_disambig_changed(self) -> None:
        if self._syncing_form or self._video is None:
            return
        if self._imdb_disambig_combo.isVisible() and self._imdb_disambig_combo.currentIndex() >= 0:
            self._on_search_subtitles()

    def _on_search_subtitles(self) -> None:
        if self._video is None:
            return
        raw_query = self._search_title_edit.text().strip()
        if not raw_query:
            self._search_status.setText(i18n.tr("info.search_title_ph"))
            return

        media_type = str(self._search_type_combo.currentData() or self._video.media_type or "movie")
        season_val = int(self._search_season_spin.value())
        episode_val = int(self._search_episode_spin.value())
        season: int | None = season_val if season_val > 0 else None
        episode: int | None = episode_val if episode_val > 0 else None

        parsed_q = parse_search_query(raw_query)
        clean_query = raw_query
        if (
            parsed_q.media_type == "series"
            and parsed_q.series_name
            and parsed_q.season_number is not None
            and parsed_q.episode_number is not None
        ):
            clean_query = parsed_q.series_name
            media_type = "series"
            season = parsed_q.season_number
            episode = parsed_q.episode_number
            self._syncing_form = True
            try:
                self._search_type_combo.setCurrentIndex(1)
                self._type_combo.setCurrentIndex(1)
                self._toggle_series_fields(True)
                self._sync_search_se_visibility(True)
                self._search_season_spin.setValue(season)
                self._search_episode_spin.setValue(episode)
                self._season_spin.setValue(season)
                self._episode_spin.setValue(episode)
            finally:
                self._syncing_form = False

        if media_type == "series" and (season is None or episode is None):
            self._search_status.setText(i18n.tr("info.need_se_warn"))
            self._search_season_spin.setFocus()
            return

        langs = [code for code, cb in self._lang_checks.items() if cb.isChecked()]
        if not langs:
            langs = lang_mod.suggest_subtitle_languages(self._audio_lang_combo.currentText())

        selected_imdb_id = ""
        if self._imdb_disambig_combo.isVisible():
            selected_imdb_id = str(self._imdb_disambig_combo.currentData() or "")

        self._search_btn.setEnabled(False)
        self._download_best_btn.setVisible(False)
        self._search_status.setText(i18n.tr("info.searching"))
        self._clear_layout(self._results_layout)
        self._result_buttons.clear()

        if self._search_worker is not None and self._search_worker.isRunning():
            self._search_worker.requestInterruption()
            self._search_worker.wait(1000)

        worker = _SubtitleSearchWorker(
            clean_query,
            langs,
            media_type,
            season if media_type == "series" else None,
            episode if media_type == "series" else None,
            file_path=Path(self._video.file_path) if self._video.file_path else None,
            file_size_bytes=int(self._video.file_size_bytes or 0),
            duration_sec=float(self._video.duration_sec or 0.0),
            fps=float(getattr(self._video, "fps", 0.0) or 0.0),
            original_filename=self._video.original_filename or "",
            selected_imdb_id=selected_imdb_id,
            ui_lang=i18n.get_lang(),
            parent=self,
        )
        worker.completed.connect(self._on_search_completed)
        worker.failed.connect(self._on_search_failed)
        self._search_worker = worker
        worker.start()

    def _on_search_completed(
        self,
        results: list[SubtitleCandidate],
        imdb_candidates: list | None = None,
    ) -> None:
        self._search_btn.setEnabled(True)
        self._search_results = results
        self._clear_layout(self._results_layout)
        self._result_buttons.clear()

        if imdb_candidates:
            self._syncing_form = True
            try:
                prev_id = str(self._imdb_disambig_combo.currentData() or "")
                self._imdb_candidates = list(imdb_candidates)
                self._imdb_disambig_combo.clear()
                self._imdb_disambig_combo.addItem(i18n.tr("info.show_auto"), "")
                for tt_id, _num, title, kind, year in self._imdb_candidates:
                    yr = f" ({year})" if year else ""
                    k_str = f" [{kind}]" if kind else ""
                    self._imdb_disambig_combo.addItem(f"{title}{yr}{k_str}", tt_id)
                idx = next(
                    (i for i in range(self._imdb_disambig_combo.count()) if self._imdb_disambig_combo.itemData(i) == prev_id),
                    0,
                )
                self._imdb_disambig_combo.setCurrentIndex(idx)
                show_disambig = len(self._imdb_candidates) >= 2
                self._imdb_disambig_lbl.setVisible(show_disambig)
                self._imdb_disambig_combo.setVisible(show_disambig)
            finally:
                self._syncing_form = False

        if not results:
            self._download_best_btn.setVisible(False)
            self._search_status.setText(i18n.tr("info.none_found"))
            return

        has_best = any(getattr(c, "is_best_match", False) or getattr(c, "confidence_score", 0.0) >= 60.0 for c in results)
        self._download_best_btn.setVisible(has_best)
        self._search_status.setText(i18n.tr("info.found_count", count=len(results)))
        ui_lang = i18n.get_lang()

        for cand in results[:20]:
            is_best = bool(getattr(cand, "is_best_match", False))
            score_val = float(getattr(cand, "confidence_score", 0.0) or 0.0)
            reasons = list(getattr(cand, "match_reasons", None) or [])

            card = QFrame(self)
            card.setObjectName("SubCandidateCard")
            if is_best:
                card.setStyleSheet(
                    f"QFrame#SubCandidateCard {{ background-color: {theme.BG_ELEVATED}; border: 1px solid {theme.BORDER_FOCUS}; border-radius: 7px; }}"
                )
            else:
                card.setStyleSheet(
                    f"QFrame#SubCandidateCard {{ background-color: {theme.BG_SURFACE}; border: 1px solid {theme.BORDER_HAIRLINE}; border-radius: 7px; }}"
                )
            hl = QHBoxLayout(card)
            hl.setContentsMargins(10, 7, 10, 7)
            hl.setSpacing(10)

            info_col = QVBoxLayout()
            info_col.setSpacing(3)

            title_row = QHBoxLayout()
            title_row.setSpacing(8)
            t_lbl = ElidedLabel(cand.title or cand.release_info or "Subtitles", parent=card)
            t_lbl.setMinimumWidth(0)
            t_lbl.setStyleSheet("font-size: 13px; font-weight: 600;" if is_best else "font-size: 13px; font-weight: 500;")
            title_row.addWidget(t_lbl, 1)

            if is_best:
                pct = int(round(score_val)) if score_val > 0 else 80
                badge_kind = "success" if pct >= 85 else "warning"
                title_row.addWidget(
                    StatusBadge(i18n.tr("info.best_match_badge", pct=pct), kind=badge_kind, parent=card)
                )
            elif score_val >= 65.0:
                title_row.addWidget(
                    StatusBadge(
                        i18n.tr("info.strong_match_badge", pct=int(round(score_val))),
                        kind="neutral",
                        parent=card,
                    )
                )

            info_col.addLayout(title_row)

            lang_disp = lang_mod.language_display_name(cand.language_code, ui_lang=ui_lang) if cand.language_code else cand.language_label
            sub_parts = [lang_disp, cand.file_format.upper(), cand.provider]
            if reasons:
                sub_parts.extend(reasons)
            if cand.release_info and cand.release_info != cand.title:
                sub_parts.append(cand.release_info)
            meta_lbl = ElidedLabel(" / ".join(p for p in sub_parts if p), parent=card)
            meta_lbl.setMinimumWidth(0)
            meta_lbl.setProperty("role", "muted")
            info_col.addWidget(meta_lbl)
            hl.addLayout(info_col, 1)

            dl_btn = QPushButton(i18n.escape_mnemonic(i18n.tr("info.btn_download")), card)
            dl_btn.setStyleSheet("padding: 5px 10px; font-size: 12px;")
            if is_best:
                dl_btn.setProperty("variant", "primary")
                dl_btn.setIcon(theme.render_svg_icon("download", size=14, color=theme.ON_ACCENT))
            else:
                dl_btn.setIcon(theme.render_svg_icon("download", size=14))
            dl_btn.setCursor(Qt.CursorShape.PointingHandCursor)
            dl_btn.clicked.connect(lambda _=False, c=cand, b=dl_btn: self._on_download_candidate(c, b))
            hl.addWidget(dl_btn)

            self._result_buttons.append((cand, dl_btn))
            self._results_layout.addWidget(card)

    def _on_download_best_match(self) -> None:
        if not self._result_buttons:
            return
        target = next(
            ((c, b) for c, b in self._result_buttons if getattr(c, "is_best_match", False) and b.isEnabled()),
            None,
        )
        if target is None:
            target = next(
                ((c, b) for c, b in self._result_buttons if b.isEnabled()),
                None,
            )
        if target is not None:
            self._on_download_candidate(target[0], target[1])

    def _on_search_failed(self, error_msg: str, is_offline: bool, error_code: str = "") -> None:
        self._search_btn.setEnabled(True)
        self._download_best_btn.setVisible(False)
        if is_offline or error_code == "offline":
            self._search_status.setText(i18n.tr("info.offline_err"))
        elif error_code == "server_unavailable":
            self._search_status.setText(i18n.tr("info.server_err"))
        else:
            self._search_status.setText(error_msg or i18n.tr("info.none_found"))

    def _find_series_episodes(self, series_name: str, season: int | None = None) -> list[VideoItem]:
        norm_name = (series_name or "").strip().casefold()
        if not norm_name or not hasattr(self.library_service, "list_videos"):
            return []
        matches = []
        for vid in self.library_service.list_videos():
            v_series = (vid.series_name or "").strip().casefold()
            if not v_series or v_series != norm_name:
                continue
            if season is not None and int(season) > 0 and vid.season_number != int(season):
                continue
            matches.append(vid)
        matches.sort(key=lambda v: (int(v.season_number or 0), int(v.episode_number or 0), v.id))
        return matches

    def _resolve_target_video_for_search(self) -> VideoItem:
        assert self._video is not None
        media_type = str(self._search_type_combo.currentData() or self._video.media_type or "movie")
        if media_type != "series":
            return self._video
        s_val = int(self._search_season_spin.value())
        e_val = int(self._search_episode_spin.value())
        if s_val <= 0 or e_val <= 0:
            return self._video
        if self._video.season_number == s_val and self._video.episode_number == e_val:
            return self._video
        series_query = self._search_title_edit.text().strip() or self._video.series_name or self._video.display_title
        parsed_q = parse_search_query(series_query)
        clean_series = parsed_q.series_name.strip() if parsed_q.series_name else series_query
        for cand_ep in self._find_series_episodes(clean_series, season=s_val):
            if cand_ep.episode_number == e_val:
                return cand_ep
        return self._video

    def _on_download_candidate(self, candidate: SubtitleCandidate, btn: QPushButton) -> None:
        if self._video is None:
            return
        btn.setEnabled(False)
        btn.setText(i18n.escape_mnemonic(i18n.tr("info.saving_sub")))

        target_video = self._resolve_target_video_for_search()
        series_name = self._video.series_name or self._search_title_edit.text().strip()
        series_videos = self._find_series_episodes(series_name) if target_video.media_type == "series" else []

        worker = _SubtitleDownloadWorker(
            candidate,
            target_video.id,
            self.library_service.data_dir,
            series_videos=series_videos,
            parent=self,
        )
        worker.completed.connect(
            lambda cand, path_s, ext, batch, tv_id, b=btn: self._on_download_completed(cand, path_s, ext, b, batch, tv_id)
        )
        worker.failed.connect(lambda msg, off, code, b=btn: self._on_download_failed(msg, off, b, code))
        self._download_worker = worker
        worker.start()

    def _on_download_completed(
        self,
        cand: SubtitleCandidate,
        saved_path_str: str,
        fmt_ext: str,
        btn: QPushButton,
        batch_entries: list | None = None,
        target_video_id: int | None = None,
    ) -> None:
        if self._video is None:
            return
        ui_lang = i18n.get_lang()
        lang_lbl = cand.language_label or lang_mod.language_display_name(cand.language_code, ui_lang=ui_lang)

        if batch_entries:
            active_for_current = ""
            for ep_id, ep_path_str, _ext, ep_title in batch_entries:
                saved = self.library_service.add_local_subtitle(
                    int(ep_id),
                    language_code=cand.language_code,
                    language_label=lang_lbl,
                    title=ep_title or f"Subtitles ({cand.language_code})",
                    file_path=Path(ep_path_str),
                    source_provider=cand.provider,
                )
                new_key = f"ext:{saved.id}"
                self.library_service.update_playback_state(int(ep_id), selected_subtitle_key=new_key)
                if int(ep_id) == self._video.id:
                    active_for_current = new_key
                self.subtitles_changed.emit(int(ep_id))
            btn.setText(i18n.escape_mnemonic(i18n.tr("info.saved_local")))
            btn.setIcon(theme.render_svg_icon("check", size=14, color=theme.STATUS_SUCCESS))
            msg = i18n.tr("info.zip_season_saved", count=len(batch_entries))
            self._search_status.setText(msg)
            self.refresh_local_subtitles()
            if active_for_current:
                self.subtitle_selected.emit(self._video.id, active_for_current)
            self.toast_requested.emit(msg, "success")
            return

        dest_vid_id = int(target_video_id) if target_video_id is not None else self._video.id
        target_ep = self.library_service.get_video(dest_vid_id) or self._video
        saved_path = Path(saved_path_str)
        saved = self.library_service.add_local_subtitle(
            dest_vid_id,
            language_code=cand.language_code,
            language_label=lang_lbl,
            title=cand.title or cand.release_info or f"{target_ep.display_title} ({cand.language_code})",
            file_path=saved_path,
            source_provider=cand.provider,
        )
        new_key = f"ext:{saved.id}"
        self.library_service.update_playback_state(dest_vid_id, selected_subtitle_key=new_key)

        timing_warning = ""
        vid_dur = float(target_ep.duration_sec or 0.0)
        if vid_dur > 60.0 and saved_path.exists():
            try:
                cue_count, last_end = sub_storage.inspect_subtitle_timing(saved_path.read_text(encoding="utf-8"))
                if cue_count > 0 and (last_end > vid_dur * 1.35 or last_end < vid_dur * 0.25):
                    timing_warning = i18n.tr(
                        "info.timing_warn",
                        sub_dur=theme.format_duration(last_end),
                        vid_dur=theme.format_duration(vid_dur),
                    )
            except OSError:
                pass

        btn.setText(i18n.escape_mnemonic(i18n.tr("info.saved_local")))
        btn.setIcon(theme.render_svg_icon("check", size=14, color=theme.STATUS_SUCCESS))

        if dest_vid_id != self._video.id:
            status_msg = i18n.tr("info.saved_for_ep", title=target_ep.display_title)
            self._search_status.setText(timing_warning or status_msg)
            self.subtitles_changed.emit(dest_vid_id)
            self.toast_requested.emit(timing_warning or status_msg, "warning" if timing_warning else "success")
            return

        self._search_status.setText(timing_warning or i18n.tr("info.saved_offline"))
        self.refresh_local_subtitles()
        self.subtitle_selected.emit(self._video.id, new_key)
        self.subtitles_changed.emit(self._video.id)
        if timing_warning:
            self.toast_requested.emit(timing_warning, "warning")
        else:
            self.toast_requested.emit(i18n.tr("info.saved_local"), "success")

    def _on_download_season_subtitles(self) -> None:
        if self._video is None:
            return
        raw_query = self._search_title_edit.text().strip()
        if not raw_query:
            raw_query = self._video.series_name.strip() or self._video.display_title
        parsed_q = parse_search_query(raw_query)
        clean_series = parsed_q.series_name.strip() if parsed_q.series_name else raw_query

        season_val = int(self._search_season_spin.value()) or (self._video.season_number or 1)
        episodes = self._find_series_episodes(clean_series, season=season_val)
        if not episodes:
            episodes = [self._video]

        langs = [code for code, cb in self._lang_checks.items() if cb.isChecked()]
        if not langs:
            langs = lang_mod.suggest_subtitle_languages(self._audio_lang_combo.currentText())

        selected_imdb_id = ""
        if self._imdb_disambig_combo.isVisible():
            selected_imdb_id = str(self._imdb_disambig_combo.currentData() or "")

        if self._season_worker is not None and self._season_worker.isRunning():
            self._season_worker.requestInterruption()
            self._season_worker.wait(1000)

        self._download_season_btn.setEnabled(False)
        self._search_btn.setEnabled(False)
        self._search_status.setText(i18n.tr("info.season_searching", idx=1, total=len(episodes), name=episodes[0].display_title))

        worker = _SeasonSubtitleBatchWorker(
            episodes,
            clean_series,
            langs,
            self.library_service.data_dir,
            selected_imdb_id=selected_imdb_id,
            ui_lang=i18n.get_lang(),
            parent=self,
        )
        worker.progress.connect(self._on_season_progress)
        worker.completed.connect(self._on_season_completed)
        worker.failed.connect(self._on_season_failed)
        self._season_worker = worker
        worker.start()

    def _on_season_progress(self, idx: int, total: int, name: str) -> None:
        self._search_status.setText(i18n.tr("info.season_searching", idx=idx, total=total, name=name))

    def _on_season_completed(self, saved_entries: list, total: int) -> None:
        self._download_season_btn.setEnabled(True)
        self._search_btn.setEnabled(True)
        if self._video is None:
            return
        ui_lang = i18n.get_lang()
        current_key = ""
        for ep_id, cand, path_str in saved_entries:
            lang_lbl = cand.language_label or lang_mod.language_display_name(cand.language_code, ui_lang=ui_lang)
            saved = self.library_service.add_local_subtitle(
                int(ep_id),
                language_code=cand.language_code,
                language_label=lang_lbl,
                title=cand.title or cand.release_info or f"S{cand.matched_season or 0:02d}E{cand.matched_episode or 0:02d}",
                file_path=Path(path_str),
                source_provider=cand.provider,
            )
            new_key = f"ext:{saved.id}"
            self.library_service.update_playback_state(int(ep_id), selected_subtitle_key=new_key)
            if int(ep_id) == self._video.id:
                current_key = new_key
            self.subtitles_changed.emit(int(ep_id))

        msg = i18n.tr("info.season_saved_count", done=len(saved_entries), total=total)
        self._search_status.setText(msg)
        self.refresh_local_subtitles()
        if current_key:
            self.subtitle_selected.emit(self._video.id, current_key)
        self.toast_requested.emit(msg, "success" if saved_entries else "info")

    def _on_season_failed(self, msg: str, is_offline: bool, error_code: str = "") -> None:
        self._download_season_btn.setEnabled(True)
        self._search_btn.setEnabled(True)
        if is_offline or error_code == "offline":
            text = i18n.tr("info.offline_err")
        elif error_code == "server_unavailable":
            text = i18n.tr("info.server_err")
        else:
            text = msg or i18n.tr("info.none_found")
        self._search_status.setText(text)
        self.toast_requested.emit(text, "error")

    def _on_download_failed(self, msg: str, is_offline: bool, btn: QPushButton, error_code: str = "") -> None:
        btn.setEnabled(True)
        btn.setText(i18n.escape_mnemonic(i18n.tr("info.btn_download")))
        text = i18n.tr("info.offline_err") if (is_offline or error_code == "offline") else (msg or "Error")
        self._search_status.setText(text)
        self.toast_requested.emit(text, "error")

    def _select_subtitle_key(self, key: str) -> None:
        if self._video is None:
            return
        self.library_service.update_playback_state(self._video.id, selected_subtitle_key=key)
        self._video.selected_subtitle_key = key
        self.subtitle_selected.emit(self._video.id, key)
        self.refresh_local_subtitles()

    def _on_remove_local_sub(self, sub_id: int) -> None:
        if self._video is None:
            return
        vid = self._video.id
        removed_key = f"ext:{sub_id}"
        was_active = self._video.selected_subtitle_key == removed_key
        was_secondary = getattr(self._video, "selected_secondary_subtitle_key", "") == removed_key
        self.library_service.stage_remove_local_subtitle(sub_id)
        if was_active:
            self.library_service.update_playback_state(vid, selected_subtitle_key="")
            self._video.selected_subtitle_key = ""
            self.subtitle_selected.emit(vid, "")
        if was_secondary:
            try:
                self.library_service.update_playback_state(vid, selected_secondary_subtitle_key="")
            except TypeError:
                pass
            if hasattr(self._video, "selected_secondary_subtitle_key"):
                self._video.selected_secondary_subtitle_key = ""
        self.refresh_local_subtitles()
        self.subtitles_changed.emit(vid)

        host = find_undo_host(self)

        def _commit() -> None:
            self.library_service.commit_remove_local_subtitle(sub_id, delete_file=True)

        def _undo() -> None:
            self.library_service.undo_remove_local_subtitle(sub_id)
            cur_vid = self.library_service.get_video(vid)
            restore_active = was_active and cur_vid is not None and not cur_vid.selected_subtitle_key
            if restore_active:
                self.library_service.update_playback_state(vid, selected_subtitle_key=removed_key)
            if self._video is not None and self._video.id == vid:
                if restore_active:
                    self._video.selected_subtitle_key = removed_key
                self.refresh_local_subtitles()
            if host is not None:
                for pnl in (
                    getattr(getattr(host, "info_view", None), "panel", None),
                    getattr(getattr(getattr(host, "player_view", None), "info_drawer", None), "panel", None),
                ):
                    if pnl is not None and pnl is not self and getattr(pnl, "_video", None) is not None and pnl._video.id == vid:
                        if restore_active:
                            pnl._video.selected_subtitle_key = removed_key
                        pnl.refresh_local_subtitles()
            if restore_active:
                self.subtitle_selected.emit(vid, removed_key)
            self.subtitles_changed.emit(vid)

        if host is not None:
            host.schedule_undoable_action(
                i18n.tr("toast.sub_deleted"),
                commit_fn=_commit,
                undo_fn=_undo,
            )
        else:
            QTimer.singleShot(UNDO_TOAST_DURATION_MS, _commit)

    def _on_import_local_subtitle(self) -> None:
        if self._video is None:
            return
        file_str, _ = QFileDialog.getOpenFileName(
            self,
            i18n.tr("info.import_sub"),
            "",
            "Subtitles (*.srt *.ass *.ssa *.vtt *.zip);;All files (*.*)",
        )
        if not file_str:
            return
        src = Path(file_str)
        try:
            subs_dir = self.library_service.data_dir / "subtitles"
            if src.suffix.lower() == ".zip":
                series_name = self._video.series_name or self._search_title_edit.text().strip()
                series_eps = self._find_series_episodes(series_name) if self._video.media_type == "series" else []
                if len(series_eps) >= 2:
                    dist = sub_storage.distribute_season_zip_bytes(
                        src.read_bytes(),
                        series_videos=series_eps,
                        language_code="en",
                        subtitles_dir=subs_dir,
                    )
                    if dist:
                        active_cur = ""
                        for ep_id, saved_path, _ext, title in dist:
                            saved = self.library_service.add_local_subtitle(
                                int(ep_id),
                                language_code="en",
                                language_label=lang_mod.language_display_name("en", ui_lang=i18n.get_lang()),
                                title=title,
                                file_path=saved_path,
                                source_provider="local_file",
                            )
                            new_key = f"ext:{saved.id}"
                            self.library_service.update_playback_state(int(ep_id), selected_subtitle_key=new_key)
                            if int(ep_id) == self._video.id:
                                active_cur = new_key
                            self.subtitles_changed.emit(int(ep_id))
                        self.refresh_local_subtitles()
                        if active_cur:
                            self.subtitle_selected.emit(self._video.id, active_cur)
                        self.toast_requested.emit(i18n.tr("info.zip_season_saved", count=len(dist)), "success")
                        return

            saved_path, _ext = sub_storage.import_local_subtitle(
                src,
                video_id=self._video.id,
                language_code="und",
                title=src.stem,
                subtitles_dir=subs_dir,
            )
            saved = self.library_service.add_local_subtitle(
                self._video.id,
                language_code="und",
                language_label=i18n.tr("info.sub_local_badge"),
                title=src.stem,
                file_path=saved_path,
                source_provider="local_file",
            )
            new_key = f"ext:{saved.id}"
            self.library_service.update_playback_state(self._video.id, selected_subtitle_key=new_key)
            self.refresh_local_subtitles()
            self.subtitle_selected.emit(self._video.id, new_key)
            self.subtitles_changed.emit(self._video.id)
            self.toast_requested.emit(i18n.tr("info.saved_local"), "success")
        except Exception as exc:
            self.toast_requested.emit(str(exc), "error")

    def _on_watch_clicked(self) -> None:
        if self._video is not None:
            self.play_requested.emit(self._video.id)

    def _on_type_changed(self) -> None:
        if self._syncing_form:
            return
        self._syncing_form = True
        try:
            is_series = self._type_combo.currentData() == "series"
            self._toggle_series_fields(is_series)
            self._search_type_combo.setCurrentIndex(1 if is_series else 0)
            self._sync_search_se_visibility(is_series)
        finally:
            self._syncing_form = False

    def _on_save_metadata(self) -> None:
        if self._video is None:
            return
        new_title = self._title_edit.text().strip()
        if not new_title:
            return
        media_type = str(self._type_combo.currentData() or "movie")
        series_name = self._series_edit.text().strip()
        season = int(self._season_spin.value()) or None
        episode = int(self._episode_spin.value()) or None
        audio_lbl = self._audio_lang_combo.currentText().strip()

        self._video = self.library_service.update_video_metadata(
            self._video.id,
            display_title=new_title,
            media_type=media_type,
            series_name=series_name,
            season_number=season if media_type == "series" else None,
            episode_number=episode if media_type == "series" else None,
            audio_label=audio_lbl,
        )
        if hasattr(self.library_service, "set_rating_and_note"):
            self._video = self.library_service.set_rating_and_note(
                self._video.id,
                rating=self._rating_widget.rating(),
                note=self._note_edit.toPlainText().strip(),
            )
        self._header_title.setText(self._video.display_title)
        self._populate_series_preference(self._video)
        self.video_updated.emit(self._video.id)
        self.toast_requested.emit(i18n.tr("info.save"), "success")

    def _on_rating_changed(self, rating: int | None) -> None:
        if self._video is None or self._syncing_form:
            return
        if hasattr(self.library_service, "set_rating_and_note"):
            self._video = self.library_service.set_rating_and_note(
                self._video.id,
                rating=rating,
                note=self._note_edit.toPlainText().strip(),
            )
            self.video_updated.emit(self._video.id)

    def _on_toggle_favorite(self) -> None:
        if self._video is None or not hasattr(self.library_service, "set_favorite"):
            return
        new_val = not bool(getattr(self._video, "is_favorite", False))
        self._video = self.library_service.set_favorite(self._video.id, new_val)
        self._refresh_curation_buttons()
        self.video_updated.emit(self._video.id)

    def _on_toggle_queue(self) -> None:
        if self._video is None or not hasattr(self.library_service, "list_queue"):
            return
        in_queue = any(v.id == self._video.id for v in self.library_service.list_queue())
        if in_queue:
            self.library_service.remove_from_queue(self._video.id)
        else:
            self.library_service.add_to_queue(self._video.id)
        self._refresh_curation_buttons()
        self.video_updated.emit(self._video.id)

    def _on_pick_collection(self) -> None:
        if self._video is None or not hasattr(self.library_service, "list_collections"):
            return
        cols = self.library_service.list_collections()
        if not cols:
            name, ok = QInputDialog.getText(self, i18n.tr("qc.new_col_title"), i18n.tr("qc.new_col_prompt"))
            if ok and name.strip():
                col = self.library_service.create_collection(name.strip())
                self.library_service.add_to_collection(col.id, self._video.id)
                self.video_updated.emit(self._video.id)
            return

        member_ids = set(self.library_service.list_video_collection_ids(self._video.id))
        options = [f"{'[+] ' if c.id in member_ids else ''}{c.name}" for c in cols]
        create_opt = f"+ {i18n.tr('qc.create_col')}"
        options.append(create_opt)
        choice, ok = QInputDialog.getItem(self, i18n.tr("qc.collections"), i18n.tr("qc.new_col_prompt"), options, 0, False)
        if not ok or not choice:
            return
        if choice == create_opt:
            name, ok2 = QInputDialog.getText(self, i18n.tr("qc.new_col_title"), i18n.tr("qc.new_col_prompt"))
            if ok2 and name.strip():
                col = self.library_service.create_collection(name.strip())
                self.library_service.add_to_collection(col.id, self._video.id)
        else:
            col = cols[options.index(choice)]
            if col.id in member_ids:
                self.library_service.remove_from_collection(col.id, self._video.id)
            else:
                self.library_service.add_to_collection(col.id, self._video.id)
        self.video_updated.emit(self._video.id)

    def _on_reset_progress(self) -> None:
        if self._video is None:
            return
        if hasattr(self.library_service, "reset_progress"):
            self._video = self.library_service.reset_progress(self._video.id)
        else:
            self.library_service.update_playback_state(self._video.id, position_sec=0.0, is_completed=False)
        self.load_video(self._video.id)
        self.video_updated.emit(self._video.id)

    def _on_toggle_watched(self) -> None:
        if self._video is None:
            return
        target = not self._video.is_completed
        if hasattr(self.library_service, "mark_watched"):
            self._video = self.library_service.mark_watched(self._video.id, completed=target)
        else:
            self.library_service.update_playback_state(self._video.id, is_completed=target)
        self.load_video(self._video.id)
        self.video_updated.emit(self._video.id)

    def _on_save_series_pref(self) -> None:
        if self._video is None or not self._video.series_name.strip():
            return
        if hasattr(self.library_service, "save_series_preference"):
            self.library_service.save_series_preference(
                self._video.series_name.strip(),
                preferred_audio_lang=self._sp_audio_edit.text().strip(),
                preferred_sub_lang=self._sp_sub_edit.text().strip(),
                skip_intro_sec=int(self._sp_intro_spin.value()),
            )
            self.toast_requested.emit(i18n.tr("info.save"), "success")

    def _on_add_bookmark_here(self) -> None:
        if self._video is None or not hasattr(self.library_service, "add_bookmark"):
            return
        if self._position_provider is not None:
            try:
                pos = float(self._position_provider())
            except Exception:
                pos = float(self._video.playback_position_sec or 0.0)
        else:
            pos = float(self._video.playback_position_sec or 0.0)
        label, ok = QInputDialog.getText(
            self,
            i18n.tr("hud.bookmark"),
            i18n.tr("bm.title_at", t=theme.format_duration(pos)),
        )
        if not ok:
            return
        self.library_service.add_bookmark(self._video.id, pos, label=label.strip() or "Scene")
        self.refresh_bookmarks()
        self.video_updated.emit(self._video.id)

    def _jump_to_bookmark(self, pos_sec: float) -> None:
        if self._video is None:
            return
        if self.compact_drawer:
            self.bookmark_jump_requested.emit(pos_sec)
        else:
            self.library_service.update_playback_state(self._video.id, position_sec=pos_sec, is_completed=False)
            self.play_requested.emit(self._video.id)

    def _on_delete_bookmark(self, bookmark_id: int) -> None:
        if not hasattr(self.library_service, "stage_delete_bookmark"):
            return
        vid = self._video.id if self._video is not None else None
        self.library_service.stage_delete_bookmark(bookmark_id)
        self.refresh_bookmarks()
        if vid is not None:
            self.video_updated.emit(vid)

        host = find_undo_host(self)

        def _commit() -> None:
            self.library_service.commit_delete_bookmark(bookmark_id)

        def _undo() -> None:
            self.library_service.undo_delete_bookmark(bookmark_id)
            if self._video is not None and self._video.id == vid:
                self.refresh_bookmarks()
            if host is not None:
                for pnl in (
                    getattr(getattr(host, "info_view", None), "panel", None),
                    getattr(getattr(getattr(host, "player_view", None), "info_drawer", None), "panel", None),
                ):
                    if pnl is not None and pnl is not self and getattr(pnl, "_video", None) is not None and pnl._video.id == vid:
                        pnl.refresh_bookmarks()
                if hasattr(host, "profile_view"):
                    host.profile_view.refresh()
            if vid is not None:
                self.video_updated.emit(vid)

        if host is not None:
            host.schedule_undoable_action(
                i18n.tr("toast.bookmark_deleted"),
                commit_fn=_commit,
                undo_fn=_undo,
            )
        else:
            QTimer.singleShot(UNDO_TOAST_DURATION_MS, _commit)

    def _on_relink_file(self) -> None:
        if self._video is None:
            return
        exts = " ".join(f"*{e}" for e in config.SUPPORTED_VIDEO_EXTS)
        file_str, _ = QFileDialog.getOpenFileName(
            self,
            i18n.tr("dlg.locate_title"),
            "",
            i18n.tr("dlg.video_filter", exts=exts),
        )
        if not file_str:
            return
        new_path = Path(file_str)
        probe: ProbeResult | None = None
        try:
            probe = MediaProber.probe_file(new_path)
        except Exception:
            probe = None
        self._video = self.library_service.relink_file(self._video.id, new_path, probe_result=probe)
        self.load_video(self._video.id)
        self.video_updated.emit(self._video.id)

    def _on_delete_video(self) -> None:
        if self._video is None:
            return
        vid = self._video.id
        host = find_undo_host(self)
        if host is not None and hasattr(host, "request_delete_video"):
            host.request_delete_video(vid, from_info=True)
            return
        self.library_service.stage_delete_video(vid)
        QTimer.singleShot(
            UNDO_TOAST_DURATION_MS,
            lambda v=vid: self.library_service.commit_delete_video(v, delete_subtitles=True),
        )
        self.video_deleted.emit(vid)

    @staticmethod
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
                    VideoInfoPanel._clear_layout(sub)
                    sub.deleteLater()


class InfoView(QWidget):
    """Full-page Video Info & Subtitle Assistant view."""

    play_requested = Signal(int)
    back_requested = Signal()
    subtitle_selected = Signal(int, str)
    subtitles_changed = Signal(int)
    subtitle_timing_reset = Signal(int)
    video_updated = Signal(int)
    video_deleted = Signal(int)
    toast_requested = Signal(str, str)

    def __init__(self, library_service: LibraryService, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.library_service = library_service
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.panel = VideoInfoPanel(library_service, compact_drawer=False, parent=self)
        self.panel.play_requested.connect(self.play_requested.emit)
        self.panel.back_requested.connect(self.back_requested.emit)
        self.panel.subtitle_selected.connect(self.subtitle_selected.emit)
        self.panel.subtitles_changed.connect(self.subtitles_changed.emit)
        self.panel.subtitle_timing_reset.connect(self.subtitle_timing_reset.emit)
        self.panel.video_updated.connect(self.video_updated.emit)
        self.panel.video_deleted.connect(self.video_deleted.emit)
        self.panel.toast_requested.connect(self.toast_requested.emit)
        layout.addWidget(self.panel)

    def load_video(self, video_id: int) -> None:
        self.panel.load_video(video_id)

    def retranslate_ui(self) -> None:
        self.panel.retranslate_ui()

    def cleanup_workers(self) -> None:
        self.panel.cleanup_workers()
