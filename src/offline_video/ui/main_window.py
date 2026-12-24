from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, Qt, QThreadPool, QTimer
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QIcon, QKeyEvent
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from offline_video import config
from offline_video.core.library_service import LibraryService
from offline_video.media.player_engine import PlayerEngine  # noqa: F401
from offline_video.ui import animations, i18n, theme
from offline_video.ui.about_dialog import AboutDialog
from offline_video.ui.animations import AnimatedStack, MotionController
from offline_video.ui.info_view import InfoView
from offline_video.ui.library_view import (
    HomeSectionView,
    ImportFilesWorker,
    LibraryView,
    ProfileHistoryView,
    QueueCollectionsView,
    WatchedFoldersView,
)
from offline_video.ui.player_view import PlayerView
from offline_video.ui.widgets import (
    HairlineDivider,
    LanguageSegmentedControl,
    NavRailButton,
    NavRailFrame,
    ToastOverlay,
    UNDO_TOAST_DURATION_MS,
)


class MainWindow(QMainWindow):
    """Standalone Kino Slate Windows desktop window for OfflineVideo."""

    def __init__(
        self,
        library_service: LibraryService | None = None,
        *,
        headless: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.library_service = library_service or LibraryService()
        self._headless = bool(headless)

        saved_lang = str(self.library_service.get_setting("ui_language", "ru") or "ru")
        i18n.set_lang(saved_lang)

        user_rm = bool(self.library_service.get_setting("reduced_motion", False))
        animations.set_reduced_motion(user_rm)
        self.motion = MotionController(user_reduced_motion=user_rm)

        self._active_workers: list[ImportFilesWorker] = []
        self._was_maximized_before_fs = False
        self._last_workspace_section = "home"
        self._pending_undo_actions: dict[int, tuple[QTimer, object, object]] = {}
        self._next_undo_token: int = 1

        self.setWindowTitle("OfflineVideo")
        self.setMinimumSize(1024, 640)
        self.resize(1280, 780)
        self.setAcceptDrops(True)
        self._apply_window_icon()

        self.toast = ToastOverlay(self, motion=self.motion)

        self.outer_stack = AnimatedStack(motion=self.motion, parent=self)
        self.setCentralWidget(self.outer_stack)

        self.workspace_shell = QWidget(self.outer_stack)
        ws_root = QHBoxLayout(self.workspace_shell)
        ws_root.setContentsMargins(0, 0, 0, 0)
        ws_root.setSpacing(0)

        self._nav_rail = self._build_left_nav_rail()
        ws_root.addWidget(self._nav_rail)
        ws_root.addWidget(HairlineDivider(vertical=True, parent=self.workspace_shell))

        right_col = QWidget(self.workspace_shell)
        right_lay = QVBoxLayout(right_col)
        right_lay.setContentsMargins(0, 0, 0, 0)
        right_lay.setSpacing(0)

        self._top_bar = self._build_top_bar(right_col)
        right_lay.addWidget(self._top_bar)
        right_lay.addWidget(HairlineDivider(parent=right_col))

        self.workspace_stack = AnimatedStack(motion=self.motion, parent=right_col)
        right_lay.addWidget(self.workspace_stack, 1)
        ws_root.addWidget(right_col, 1)

        self.home_view = HomeSectionView(self.library_service, parent=self.workspace_stack)
        self.library_view = LibraryView(self.library_service, parent=self.workspace_stack)
        self.collections_view = QueueCollectionsView(self.library_service, parent=self.workspace_stack)
        self.profile_view = ProfileHistoryView(self.library_service, parent=self.workspace_stack)
        self.folders_view = WatchedFoldersView(self.library_service, parent=self.workspace_stack)
        self.info_view = InfoView(self.library_service, parent=self.workspace_stack)

        for v in (
            self.home_view,
            self.library_view,
            self.collections_view,
            self.profile_view,
            self.folders_view,
            self.info_view,
        ):
            self.workspace_stack.addWidget(v)

        self.player_view = PlayerView(
            self.library_service,
            owner_window=self,
            motion=self.motion,
            headless=self._headless,
            parent=self.outer_stack,
        )
        self.outer_stack.mark_native_protected(self.player_view)
        self.outer_stack.addWidget(self.workspace_shell)
        self.outer_stack.addWidget(self.player_view)
        self.outer_stack.setCurrentWidget(self.workspace_shell)

        self._connect_signals()
        self.retranslate_ui()
        self._select_nav_section("home")
        self.refresh_library()

        app = QApplication.instance()
        if app is not None:
            app.installEventFilter(self)

        if not self._headless and bool(self.library_service.get_setting("auto_scan_folders", True)):
            QTimer.singleShot(450, self._run_startup_folder_scan)

    def _apply_window_icon(self) -> None:
        ico_path = config.LOGO_DIR / "app_icon.ico"
        png_path = config.LOGO_DIR / "app_icon.png"
        if ico_path.exists():
            self.setWindowIcon(QIcon(str(ico_path)))
        elif png_path.exists():
            self.setWindowIcon(QIcon(str(png_path)))
        else:
            self.setWindowIcon(QIcon(theme.load_logo_pixmap(config.LOGO_DIR, size=64)))

    def _build_left_nav_rail(self) -> NavRailFrame:
        rail = NavRailFrame(motion=self.motion, parent=self.workspace_shell)
        rail.setObjectName("LeftNavRail")
        rail.setFixedWidth(234)
        rail.setStyleSheet(f"QFrame#LeftNavRail {{ background-color: {theme.BG_SURFACE}; }}")

        lay = QVBoxLayout(rail)
        lay.setContentsMargins(12, 14, 12, 14)
        lay.setSpacing(6)

        brand_btn = QPushButton(rail)
        brand_btn.setFlat(True)
        brand_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        brand_btn.setStyleSheet(
            "QPushButton { background: transparent; border: none; padding: 4px 6px; text-align: left; }"
        )
        brand_lay = QHBoxLayout(brand_btn)
        brand_lay.setContentsMargins(4, 2, 4, 6)
        brand_lay.setSpacing(10)

        logo_lbl = QLabel(brand_btn)
        logo_lbl.setFixedSize(24, 24)
        logo_lbl.setPixmap(theme.load_logo_pixmap(config.LOGO_DIR, filename="logo.svg", size=24))
        name_lbl = QLabel("OfflineVideo", brand_btn)
        name_lbl.setStyleSheet(
            f"font-family: {theme.FONT_DISPLAY}; font-size: 16px; font-weight: 600; color: {theme.TEXT_PRIMARY};"
        )
        brand_lay.addWidget(logo_lbl)
        brand_lay.addWidget(name_lbl)
        brand_lay.addStretch(1)
        brand_btn.setFixedHeight(38)
        brand_btn.clicked.connect(lambda: self._select_nav_section("library"))
        lay.addWidget(brand_btn)

        lay.addWidget(HairlineDivider(parent=rail))
        lay.addSpacing(4)

        self._nav_buttons: dict[str, NavRailButton] = {}
        self._nav_i18n_keys: dict[str, str] = {
            "home": "nav.home",
            "library": "nav.library",
            "collections": "nav.collections",
            "profile": "nav.profile",
            "folders": "nav.folders",
        }
        for key, icon_name in (
            ("home", "home"),
            ("library", "film"),
            ("collections", "layers"),
            ("profile", "user_profile"),
            ("folders", "folder"),
        ):
            btn = NavRailButton(icon_name, i18n.tr(self._nav_i18n_keys[key]), shared_pill=True, parent=rail)
            btn.clicked.connect(lambda _=False, k=key: self._select_nav_section(k))
            self._nav_buttons[key] = btn
            lay.addWidget(btn)

        lay.addSpacing(10)
        lay.addWidget(HairlineDivider(parent=rail))
        lay.addSpacing(6)

        self._qf_lbl = QLabel("", rail)
        self._qf_lbl.setStyleSheet(f"font-size: 12px; font-weight: 600; color: {theme.TEXT_MUTED}; padding-left: 8px;")
        lay.addWidget(self._qf_lbl)

        self._fav_qbtn = NavRailButton("star", "", shared_pill=True, parent=rail)
        self._fav_qbtn.clicked.connect(self._open_favorites_quick)
        self._nav_buttons["quick_favorites"] = self._fav_qbtn
        lay.addWidget(self._fav_qbtn)

        self._unfin_qbtn = NavRailButton("clock", "", shared_pill=True, parent=rail)
        self._unfin_qbtn.clicked.connect(self._open_unfinished_quick)
        self._nav_buttons["quick_unfinished"] = self._unfin_qbtn
        lay.addWidget(self._unfin_qbtn)

        lay.addStretch(1)
        lay.addWidget(HairlineDivider(parent=rail))

        # Compact RU / EN language switcher
        lang_row = QHBoxLayout()
        lang_row.setContentsMargins(6, 4, 2, 4)
        lang_row.setSpacing(8)
        self._lang_lbl = QLabel("", rail)
        self._lang_lbl.setStyleSheet(
            f"font-size: 12px; font-weight: 500; color: {theme.TEXT_SECONDARY};"
        )
        lang_row.addWidget(self._lang_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        lang_row.addStretch(1)

        self._lang_switch = LanguageSegmentedControl(motion=self.motion, parent=rail)
        self._lang_switch.language_selected.connect(self.set_ui_language)
        self._ru_lang_btn = self._lang_switch.ru_btn
        self._en_lang_btn = self._lang_switch.en_btn
        lang_row.addWidget(self._lang_switch, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addLayout(lang_row)

        self._about_btn = NavRailButton("keyboard", "", parent=rail)
        self._about_btn.clicked.connect(self.open_about_dialog)
        lay.addWidget(self._about_btn)
        return rail

    def _build_top_bar(self, parent: QWidget) -> QFrame:
        bar = QFrame(parent)
        bar.setObjectName("TopBar")
        bar.setFixedHeight(58)
        bar.setStyleSheet(f"QFrame#TopBar {{ background-color: {theme.BG_SURFACE}; }}")
        hl = QHBoxLayout(bar)
        hl.setContentsMargins(20, 10, 20, 10)
        hl.setSpacing(12)

        self._search_edit = QLineEdit(bar)
        self._search_edit.setClearButtonEnabled(True)
        self._search_edit.setMaximumWidth(360)
        self._search_edit.textChanged.connect(self._on_search_changed)
        hl.addWidget(self._search_edit, 1)

        self._import_status = QLabel("", bar)
        self._import_status.setProperty("role", "muted")
        self._import_status.setVisible(False)
        hl.addWidget(self._import_status)

        hl.addStretch(1)

        self._add_files_btn = QPushButton("", bar)
        self._add_files_btn.setProperty("variant", "primary")
        self._add_files_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._add_files_btn.setIcon(theme.render_svg_icon("plus", size=15, color=theme.ON_ACCENT))
        self._add_files_btn.clicked.connect(self.prompt_add_files)
        hl.addWidget(self._add_files_btn)
        return bar

    def _connect_signals(self) -> None:
        self.home_view.play_requested.connect(self.open_player)
        self.home_view.info_requested.connect(self.open_info)
        self.home_view.add_files_requested.connect(self.prompt_add_files)
        self.home_view.connect_folder_requested.connect(lambda: self._select_nav_section("folders"))
        self.home_view.toast_requested.connect(self.show_toast)

        self.library_view.play_requested.connect(self.open_player)
        self.library_view.info_requested.connect(self.open_info)
        self.library_view.add_files_requested.connect(self.prompt_add_files)
        self.library_view.toast_requested.connect(self.show_toast)

        self.collections_view.play_requested.connect(self.open_player)
        self.collections_view.info_requested.connect(self.open_info)
        self.collections_view.toast_requested.connect(self.show_toast)

        self.profile_view.play_requested.connect(self.open_player)
        self.profile_view.info_requested.connect(self.open_info)

        self.folders_view.scan_requested.connect(self._start_import_paths)
        self.folders_view.toast_requested.connect(self.show_toast)

        self.info_view.play_requested.connect(lambda vid: self.open_player(vid, None))
        self.info_view.back_requested.connect(self._return_from_info)
        self.info_view.video_updated.connect(lambda _vid: self.refresh_library())
        self.info_view.video_deleted.connect(self._on_video_deleted)
        self.info_view.toast_requested.connect(self.show_toast)

        self.player_view.back_requested.connect(self._return_from_player)
        self.player_view.fullscreen_requested.connect(self.toggle_fullscreen)
        self.player_view.toast_requested.connect(self.show_toast)
        self.player_view.video_state_changed.connect(lambda _vid: self.refresh_library())

    def set_ui_language(self, lang: str) -> None:
        resolved = i18n.set_lang(lang)
        self.library_service.set_setting("ui_language", resolved)
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        lang = i18n.get_lang()
        for key, str_key in self._nav_i18n_keys.items():
            self._nav_buttons[key].setText(i18n.tr(str_key))
        self._qf_lbl.setText(i18n.tr("nav.quick_filters"))
        self._fav_qbtn.setText(i18n.tr("nav.favorites"))
        self._unfin_qbtn.setText(i18n.tr("nav.in_progress"))
        self._lang_lbl.setText(i18n.tr("nav.language"))
        self._about_btn.setText(i18n.tr("nav.help"))
        self._search_edit.setPlaceholderText(i18n.tr("search.placeholder"))
        self._add_files_btn.setText(i18n.escape_mnemonic(i18n.tr("btn.add_files")))
        self._lang_switch.set_active_language(lang)

        self.home_view.retranslate_ui()
        self.library_view.retranslate_ui()
        self.collections_view.retranslate_ui()
        self.profile_view.retranslate_ui()
        self.folders_view.retranslate_ui()
        self.info_view.retranslate_ui()
        self.player_view.retranslate_ui()

    def _set_active_nav_key(self, active_key: str) -> None:
        active_btn: NavRailButton | None = None
        for k, btn in self._nav_buttons.items():
            is_act = k == active_key
            btn.set_active(is_act)
            if is_act:
                active_btn = btn
        self._nav_rail.set_active_button(active_btn, animate=True)

    def _select_nav_section(self, key: str, *, direction: str = "auto") -> None:
        self._last_workspace_section = key
        self._set_active_nav_key(key)

        target_map = {
            "home": self.home_view,
            "library": self.library_view,
            "collections": self.collections_view,
            "profile": self.profile_view,
            "folders": self.folders_view,
        }
        target = target_map.get(key, self.home_view)
        self.outer_stack.switch_to(self.workspace_shell, duration_ms=0)
        self.workspace_stack.switch_to(target, duration_ms=theme.MOTION_VIEW_MS, direction=direction)
        self._refresh_section(key)

    def _refresh_section(self, key: str) -> None:
        q = self._search_edit.text().strip()
        if key == "home":
            self.home_view.refresh(search_query=q)
        elif key == "library":
            self.library_view.refresh()
        elif key == "collections":
            self.collections_view.refresh()
        elif key == "profile":
            self.profile_view.refresh()
        elif key == "folders":
            self.folders_view.refresh()

    def _open_favorites_quick(self) -> None:
        self._select_nav_section("library")
        self._set_active_nav_key("quick_favorites")
        self.library_view.apply_quick_filter(media_type=None, status="favorites")

    def _open_unfinished_quick(self) -> None:
        self._select_nav_section("library")
        self._set_active_nav_key("quick_unfinished")
        self.library_view.apply_quick_filter(media_type=None, status="in_progress")

    def refresh_library(self) -> None:
        q = self._search_edit.text().strip()
        self.home_view.refresh(search_query=q)
        self.library_view.refresh()
        self.collections_view.refresh()
        self.profile_view.refresh()
        self.folders_view.refresh()

    def open_info(self, video_id: int) -> None:
        self.info_view.load_video(video_id)
        self._set_active_nav_key("library")
        self.outer_stack.switch_to(self.workspace_shell, duration_ms=0)
        self.workspace_stack.switch_to(self.info_view, duration_ms=theme.MOTION_VIEW_MS, direction="push")

    def open_player(self, video_id: int, start_pos_override: float | None = None) -> None:
        self.outer_stack.switch_to(self.player_view, duration_ms=0)
        ok = self.player_view.load_video(video_id, start_pos_override=start_pos_override)
        if not ok:
            self.outer_stack.switch_to(self.workspace_shell, duration_ms=0)
            self.open_info(video_id)
            return
        self.player_view.sync_overlays()

    def _return_from_info(self) -> None:
        self._select_nav_section(self._last_workspace_section, direction="pop")

    def _return_from_player(self) -> None:
        if self.isFullScreen():
            self._exit_fullscreen()
        self.outer_stack.switch_to(self.workspace_shell, duration_ms=0)
        self.refresh_library()

    def _on_video_deleted(self, video_id: int) -> None:
        self.request_delete_video(video_id, from_info=True)

    def request_delete_video(self, video_id: int, *, from_info: bool = False) -> int:
        vid = int(video_id)
        if getattr(self.player_view, "_video", None) is not None and self.player_view._video.id == vid:
            self.player_view.engine.stop()
        self.library_service.stage_delete_video(vid)
        self.refresh_library()
        if from_info or self.workspace_stack.currentWidget() is self.info_view:
            self._select_nav_section("library", direction="pop")

        def _commit() -> None:
            self.library_service.commit_delete_video(vid, delete_subtitles=True)

        def _undo() -> None:
            self.library_service.undo_delete_video(vid)
            self.refresh_library()

        return self.schedule_undoable_action(
            i18n.tr("toast.deleted"),
            commit_fn=_commit,
            undo_fn=_undo,
        )

    def schedule_undoable_action(
        self,
        message: str,
        *,
        commit_fn,
        undo_fn,
        duration_ms: int = UNDO_TOAST_DURATION_MS,
    ) -> int:
        token = self._next_undo_token
        self._next_undo_token += 1

        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda tok=token: self._commit_undo_action(tok))
        self._pending_undo_actions[token] = (timer, commit_fn, undo_fn)
        timer.start(max(600, int(duration_ms)))

        bottom_off = 104 if self.outer_stack.currentWidget() is self.player_view else 24
        self.toast.show_message(
            message,
            kind="info",
            bottom_offset=bottom_off,
            duration_ms=int(duration_ms),
            action_text=i18n.tr("toast.undo"),
            on_action=lambda tok=token: self.trigger_undo_action(tok),
        )
        return token

    def _commit_undo_action(self, token: int) -> bool:
        entry = self._pending_undo_actions.pop(int(token), None)
        if entry is None:
            return False
        timer, commit_fn, _undo_fn = entry
        timer.stop()
        commit_fn()
        return True

    def trigger_undo_action(self, token: int) -> bool:
        entry = self._pending_undo_actions.pop(int(token), None)
        if entry is None:
            return False
        timer, _commit_fn, undo_fn = entry
        timer.stop()
        undo_fn()
        return True

    def flush_pending_undo_actions(self) -> None:
        for tok in list(self._pending_undo_actions.keys()):
            self._commit_undo_action(tok)
        if hasattr(self.library_service, "flush_pending_deletions"):
            self.library_service.flush_pending_deletions()

    def _on_search_changed(self, text: str) -> None:
        self.library_view.set_search_query(text)
        if self.workspace_stack.currentWidget() is self.home_view:
            self.home_view.refresh(search_query=text)
        elif self.workspace_stack.currentWidget() is not self.library_view and text.strip():
            self._select_nav_section("library")

    def show_toast(self, message: str, kind: str = "success") -> None:
        bottom_off = 104 if self.outer_stack.currentWidget() is self.player_view else 24
        self.toast.show_message(message, kind=kind, bottom_offset=bottom_off)

    def open_about_dialog(self) -> None:
        dlg = AboutDialog(
            logo_dir=config.LOGO_DIR,
            reduced_motion=self.motion.user_reduced_motion,
            on_reduced_motion_changed=self._on_reduced_motion_changed,
            on_language_changed=self.set_ui_language,
            parent=self,
        )
        dlg.exec()

    def _on_reduced_motion_changed(self, enabled: bool) -> None:
        flag = bool(enabled)
        self.library_service.set_setting("reduced_motion", flag)
        self.motion.user_reduced_motion = flag
        animations.set_reduced_motion(flag)

    def toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self._exit_fullscreen()
        else:
            self._was_maximized_before_fs = self.isMaximized()
            self.showFullScreen()
            self.player_view.bottom_hud.fs_btn.set_icon_name("fullscreen_exit")
        QTimer.singleShot(20, self.player_view.sync_overlays)

    def _exit_fullscreen(self) -> None:
        if self._was_maximized_before_fs:
            self.showMaximized()
        else:
            self.showNormal()
        self.player_view.bottom_hud.fs_btn.set_icon_name("fullscreen")

    def prompt_add_files(self) -> None:
        exts = " ".join(f"*{e}" for e in config.SUPPORTED_VIDEO_EXTS)
        files, _ = QFileDialog.getOpenFileNames(
            self,
            i18n.tr("dlg.pick_videos"),
            "",
            i18n.tr("dlg.video_filter", exts=exts),
        )
        if files:
            self._start_import_paths([Path(f) for f in files], folder_id=0)

    def _run_startup_folder_scan(self) -> None:
        if not hasattr(self.library_service, "list_watched_folders"):
            return
        for wf in self.library_service.list_watched_folders():
            if wf.auto_scan and wf.exists:
                self._start_import_paths([Path(wf.folder_path)], folder_id=wf.id)

    def _start_import_paths(self, paths: list[Path], folder_id: int = 0) -> None:
        if not paths:
            return
        worker = ImportFilesWorker(self.library_service, paths, folder_id=folder_id)
        worker.signals.progress.connect(self._on_import_progress)
        worker.signals.item_imported.connect(lambda _vid: self.refresh_library())
        worker.signals.finished.connect(lambda count, fid, w=worker: self._on_import_finished(count, fid, w))
        self._active_workers.append(worker)
        self._import_status.setText(i18n.tr("status.scanning"))
        self._import_status.setVisible(True)
        QThreadPool.globalInstance().start(worker)

    def _on_import_progress(self, idx: int, total: int, filename: str) -> None:
        self._import_status.setText(i18n.tr("status.adding", idx=idx, total=total, name=filename))
        self._import_status.setVisible(True)

    def _on_import_finished(self, count: int, _folder_id: int, worker: ImportFilesWorker) -> None:
        if worker in self._active_workers:
            self._active_workers.remove(worker)
        if not self._active_workers:
            self._import_status.setVisible(False)
        self.refresh_library()
        if count > 0:
            self.show_toast(i18n.tr("toast.added_count", count=count), "success")

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            return
        super().dragEnterEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        urls = event.mimeData().urls()
        paths = [Path(u.toLocalFile()) for u in urls if u.isLocalFile()]
        if paths:
            self._start_import_paths(paths, folder_id=0)
            event.acceptProposedAction()
            return
        super().dropEvent(event)

    @staticmethod
    def _focus_in_text_input() -> bool:
        fw = QApplication.focusWidget()
        if fw is None:
            return False
        if isinstance(fw, (QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox)):
            return True
        if isinstance(fw, QComboBox) and fw.isEditable():
            return True
        return False

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.KeyPress and self.isActiveWindow():
            if self._focus_in_text_input():
                return False

            key_ev: QKeyEvent = event
            key = key_ev.key()
            mods = key_ev.modifiers()

            if self.outer_stack.currentWidget() is self.player_view:
                if key == Qt.Key.Key_Space:
                    self.player_view.toggle_pause()
                    return True
                if key == Qt.Key.Key_Left:
                    self.player_view.seek_relative(-10.0)
                    return True
                if key == Qt.Key.Key_Right:
                    self.player_view.seek_relative(10.0)
                    return True
                if key == Qt.Key.Key_Up:
                    self.player_view.adjust_volume(5)
                    return True
                if key == Qt.Key.Key_Down:
                    self.player_view.adjust_volume(-5)
                    return True
                if key == Qt.Key.Key_BracketLeft:
                    self.player_view.cycle_speed(-1)
                    return True
                if key == Qt.Key.Key_BracketRight:
                    self.player_view.cycle_speed(1)
                    return True
                if key == Qt.Key.Key_S and (mods & Qt.KeyboardModifier.ControlModifier):
                    self.player_view.capture_screenshot()
                    return True
                if key == Qt.Key.Key_S and not mods:
                    self.player_view.cycle_subtitle()
                    return True
                if key == Qt.Key.Key_A and not mods:
                    self.player_view.cycle_audio_track()
                    return True
                if key == Qt.Key.Key_I and not mods:
                    self.player_view.toggle_info_drawer()
                    return True
                if key == Qt.Key.Key_B and not mods:
                    self.player_view.prompt_bookmark()
                    return True
                if key == Qt.Key.Key_N and not mods:
                    self.player_view.toggle_night_mode()
                    return True
                if key == Qt.Key.Key_L and not mods:
                    self.player_view.cycle_ab_loop()
                    return True
                if key == Qt.Key.Key_K and not mods:
                    self.player_view.skip_intro()
                    return True
                if key == Qt.Key.Key_M and not mods:
                    self.player_view.toggle_mute()
                    return True
                if key == Qt.Key.Key_F and not mods:
                    self.toggle_fullscreen()
                    return True
                if key == Qt.Key.Key_Z and not mods:
                    self.player_view.nudge_subtitle_delay(-0.5)
                    return True
                if key == Qt.Key.Key_X and not mods:
                    self.player_view.nudge_subtitle_delay(0.5)
                    return True
                if key == Qt.Key.Key_Escape:
                    if self.player_view._drawer_open:
                        self.player_view.close_info_drawer()
                        return True
                    if self.isFullScreen():
                        self.toggle_fullscreen()
                        return True
            else:
                if key == Qt.Key.Key_F2:
                    vid = self.library_view.selected_video_id()
                    if vid is not None:
                        self.library_view.handle_item_action("rename", vid)
                        return True

        return super().eventFilter(watched, event)

    def moveEvent(self, event) -> None:  # noqa: N802
        super().moveEvent(event)
        pv = getattr(self, "player_view", None)
        if pv is not None and self.outer_stack.currentWidget() is pv:
            pv.sync_overlays()
        toast = getattr(self, "toast", None)
        if toast is not None:
            toast.sync_position()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        pv = getattr(self, "player_view", None)
        if pv is not None and self.outer_stack.currentWidget() is pv:
            pv.sync_overlays()
        toast = getattr(self, "toast", None)
        if toast is not None:
            toast.sync_position()

    def changeEvent(self, event) -> None:  # noqa: N802
        super().changeEvent(event)
        ev_type = event.type()
        pv = getattr(self, "player_view", None)
        toast = getattr(self, "toast", None)
        if ev_type == QEvent.Type.WindowStateChange:
            if self.isMinimized():
                if pv is not None:
                    pv._cursor_timer.stop()
                    pv.hide_all_overlays()
                if toast is not None:
                    toast.hide_immediately()
            elif pv is not None and self.outer_stack.currentWidget() is pv:
                pv._cursor_timer.start()
                QTimer.singleShot(10, pv.sync_overlays)
        elif ev_type == QEvent.Type.ActivationChange:
            if not self.isActiveWindow():
                active = QApplication.activeWindow()
                if active is None or (active is not self and active.parent() is not self):
                    if pv is not None:
                        pv._cursor_timer.stop()
                        pv.hide_all_overlays()
                    if toast is not None:
                        toast.hide_immediately()
            elif pv is not None and self.outer_stack.currentWidget() is pv and not self.isMinimized():
                pv._cursor_timer.start()
                QTimer.singleShot(10, pv.sync_overlays)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        pv = getattr(self, "player_view", None)
        if pv is not None and self.outer_stack.currentWidget() is pv:
            QTimer.singleShot(10, pv.sync_overlays)

    def hideEvent(self, event) -> None:  # noqa: N802
        pv = getattr(self, "player_view", None)
        if pv is not None:
            pv.hide_all_overlays()
        toast = getattr(self, "toast", None)
        if toast is not None:
            toast.hide_immediately()
        super().hideEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802
        app = QApplication.instance()
        if app is not None:
            app.removeEventFilter(self)
        self.flush_pending_undo_actions()
        self.info_view.cleanup_workers()
        self.player_view.shutdown()
        self.toast.hide_immediately()
        super().closeEvent(event)
