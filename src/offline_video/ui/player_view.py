from __future__ import annotations

from datetime import datetime
from pathlib import Path
import time

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QMouseEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from offline_video import config
from offline_video.core.library_service import LibraryService
from offline_video.core.models import (
    AudioTrackInfo,
    EmbeddedSubInfo,
    LocalSubtitle,
    SubtitleStyle,
    VideoItem,
)
from offline_video.media.player_engine import PlayerEngine
from offline_video.subtitles import languages as lang_mod
from offline_video.ui import i18n, theme
from offline_video.ui.animations import MotionController, stop_overlay_animation
from offline_video.ui.info_view import VideoInfoPanel
from offline_video.ui.widgets import (
    ElidedLabel,
    FloatingOverlayWindow,
    FloatingPopover,
    HairlineDivider,
    SeekSlider,
    SvgIconButton,
)

SPEED_PRESETS: tuple[float, ...] = (0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0)


class TopHudOverlay(FloatingOverlayWindow):
    back_clicked = Signal()
    bookmark_clicked = Signal()
    screenshot_clicked = Signal()
    info_clicked = Signal()

    def __init__(self, owner: QWidget, motion: MotionController) -> None:
        super().__init__(owner, motion=motion, non_activating=True)
        self.setObjectName("TopHudOverlay")
        self.setFixedHeight(56)
        self.setStyleSheet(
            f"""
            QWidget#TopHudOverlay {{
                background-color: {theme.BG_PLAYER_HUD};
                border-bottom: 1px solid {theme.BORDER_HAIRLINE};
            }}
            """
        )

        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 8, 16, 8)
        lay.setSpacing(10)

        self.back_btn = SvgIconButton("back", "", icon_size=16, variant="ghost", parent=self)
        self.back_btn.clicked.connect(self.back_clicked.emit)
        lay.addWidget(self.back_btn)

        self.title_label = ElidedLabel("", parent=self)
        self.title_label.setStyleSheet(
            f"font-family: {theme.FONT_DISPLAY}; font-size: 16px; font-weight: 600; color: {theme.TEXT_PRIMARY};"
        )
        lay.addWidget(self.title_label, 1)

        self.saved_chip = QLabel("", self)
        self.saved_chip.setStyleSheet(
            f"""
            font-family: {theme.FONT_MONO};
            font-size: 12px;
            color: {theme.TEXT_SECONDARY};
            background-color: {theme.BG_ELEVATED};
            border: 1px solid {theme.BORDER_HAIRLINE};
            border-radius: 6px;
            padding: 4px 9px;
            """
        )
        self.saved_chip.setVisible(False)
        lay.addWidget(self.saved_chip)

        self.ab_chip = QLabel("", self)
        self.ab_chip.setStyleSheet(
            f"""
            font-family: {theme.FONT_MONO};
            font-size: 12px;
            color: {theme.ACCENT_PRIMARY};
            background-color: {theme.BG_ELEVATED};
            border: 1px solid {theme.ACCENT_PRIMARY};
            border-radius: 6px;
            padding: 4px 9px;
            """
        )
        self.ab_chip.setVisible(False)
        lay.addWidget(self.ab_chip)

        self.sleep_chip = QLabel("", self)
        self.sleep_chip.setStyleSheet(
            f"""
            font-family: {theme.FONT_MONO};
            font-size: 12px;
            color: {theme.TEXT_SECONDARY};
            background-color: {theme.BG_ELEVATED};
            border: 1px solid {theme.BORDER_HAIRLINE};
            border-radius: 6px;
            padding: 4px 9px;
            """
        )
        self.sleep_chip.setVisible(False)
        lay.addWidget(self.sleep_chip)

        self.bookmark_btn = SvgIconButton("bookmark", "", icon_size=16, parent=self)
        self.bookmark_btn.clicked.connect(self.bookmark_clicked.emit)
        lay.addWidget(self.bookmark_btn)

        self.screenshot_btn = SvgIconButton("camera", "", icon_size=16, parent=self)
        self.screenshot_btn.clicked.connect(self.screenshot_clicked.emit)
        lay.addWidget(self.screenshot_btn)

        self.info_btn = SvgIconButton("info", "", icon_size=16, parent=self)
        self.info_btn.clicked.connect(self.info_clicked.emit)
        lay.addWidget(self.info_btn)
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        self.back_btn.setText(i18n.tr("hud.back"))
        self.bookmark_btn.setText(i18n.tr("hud.bookmark"))
        self.screenshot_btn.setText(i18n.tr("hud.snapshot"))
        self.info_btn.setText(i18n.tr("hud.info"))


class BottomHudOverlay(FloatingOverlayWindow):
    play_pause_clicked = Signal()
    skip_back_clicked = Signal()
    skip_forward_clicked = Signal()
    skip_intro_clicked = Signal()
    volume_mute_clicked = Signal()
    volume_changed = Signal(int)
    speed_clicked = Signal()
    audio_clicked = Signal()
    subtitles_clicked = Signal()
    sub_style_clicked = Signal()
    fullscreen_clicked = Signal()

    def __init__(self, owner: QWidget, motion: MotionController) -> None:
        super().__init__(owner, motion=motion, non_activating=True)
        self.setObjectName("BottomHudOverlay")
        self.setFixedHeight(88)
        self.setStyleSheet(
            f"""
            QWidget#BottomHudOverlay {{
                background-color: {theme.BG_PLAYER_HUD};
                border-top: 1px solid {theme.BORDER_HAIRLINE};
            }}
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 6, 16, 10)
        root.setSpacing(6)

        self.seek_slider = SeekSlider(owner_window=owner, parent=self)
        root.addWidget(self.seek_slider)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)

        self.play_btn = SvgIconButton("pause", icon_size=20, min_size=(40, 40), parent=self)
        self.play_btn.clicked.connect(self.play_pause_clicked.emit)
        row.addWidget(self.play_btn)

        self.back10_btn = SvgIconButton("skip_back", "", icon_size=16, min_size=(34, 34), parent=self)
        self.back10_btn.setProperty("compact_hud", "true")
        self.back10_btn.clicked.connect(self.skip_back_clicked.emit)
        row.addWidget(self.back10_btn)

        self.fwd10_btn = SvgIconButton("skip_forward", "", icon_size=16, min_size=(34, 34), parent=self)
        self.fwd10_btn.setProperty("compact_hud", "true")
        self.fwd10_btn.clicked.connect(self.skip_forward_clicked.emit)
        row.addWidget(self.fwd10_btn)

        self.skip_intro_btn = SvgIconButton("skip_intro", "", icon_size=16, min_size=(34, 34), parent=self)
        self.skip_intro_btn.setProperty("compact_hud", "true")
        self.skip_intro_btn.clicked.connect(self.skip_intro_clicked.emit)
        row.addWidget(self.skip_intro_btn)

        self.time_label = QLabel("00:00 / 00:00", self)
        self.time_label.setStyleSheet(
            f"font-family: {theme.FONT_MONO}; font-size: 13px; color: {theme.TEXT_PRIMARY}; padding: 0 6px;"
        )
        row.addWidget(self.time_label)

        row.addStretch(1)

        self.mute_btn = SvgIconButton("volume", icon_size=18, min_size=(36, 36), parent=self)
        self.mute_btn.clicked.connect(self.volume_mute_clicked.emit)
        row.addWidget(self.mute_btn)

        self.volume_slider = QSlider(Qt.Orientation.Horizontal, self)
        self.volume_slider.setRange(0, 100)
        self.volume_slider.setValue(100)
        self.volume_slider.setFixedWidth(82)
        self.volume_slider.valueChanged.connect(self.volume_changed.emit)
        row.addWidget(self.volume_slider)

        self.speed_btn = SvgIconButton("speed", "1.0x", icon_size=16, min_size=(34, 34), parent=self)
        self.speed_btn.setProperty("compact_hud", "true")
        self.speed_btn.clicked.connect(self.speed_clicked.emit)
        row.addWidget(self.speed_btn)

        self.audio_btn = SvgIconButton("audio_track", "", icon_size=16, min_size=(34, 34), parent=self)
        self.audio_btn.setProperty("compact_hud", "true")
        self.audio_btn.clicked.connect(self.audio_clicked.emit)
        row.addWidget(self.audio_btn)

        self.subs_btn = SvgIconButton("subtitles", "", icon_size=16, min_size=(34, 34), parent=self)
        self.subs_btn.setProperty("compact_hud", "true")
        self.subs_btn.clicked.connect(self.subtitles_clicked.emit)
        row.addWidget(self.subs_btn)

        self.style_btn = SvgIconButton("sliders", icon_size=16, min_size=(36, 36), parent=self)
        self.style_btn.clicked.connect(self.sub_style_clicked.emit)
        row.addWidget(self.style_btn)

        self.fs_btn = SvgIconButton("fullscreen", icon_size=17, min_size=(36, 36), parent=self)
        self.fs_btn.clicked.connect(self.fullscreen_clicked.emit)
        row.addWidget(self.fs_btn)

        root.addLayout(row)
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        self.back10_btn.setText(i18n.tr("hud.back10"))
        self.fwd10_btn.setText(i18n.tr("hud.fwd10"))
        self.skip_intro_btn.setText(i18n.tr("hud.skip_intro"))
        self.audio_btn.setText(i18n.tr("hud.audio"))
        self.subs_btn.setText(i18n.tr("hud.subtitles"))


class InfoDrawerOverlay(FloatingOverlayWindow):
    def __init__(
        self,
        owner: QWidget,
        library_service: LibraryService,
        motion: MotionController,
        position_provider=None,
    ) -> None:
        super().__init__(owner, motion=motion, non_activating=False)
        self.setObjectName("InfoDrawerOverlay")
        self.setFixedWidth(448)
        self.setStyleSheet(
            f"""
            QWidget#InfoDrawerOverlay {{
                background-color: {theme.BG_SURFACE};
                border-left: 1px solid {theme.BORDER_HAIRLINE};
            }}
            """
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.panel = VideoInfoPanel(
            library_service,
            compact_drawer=True,
            position_provider=position_provider,
            parent=self,
        )
        lay.addWidget(self.panel)


class NextEpisodeOverlay(FloatingOverlayWindow):
    watch_now_clicked = Signal()
    cancelled_clicked = Signal()

    def __init__(self, owner: QWidget, motion: MotionController) -> None:
        super().__init__(owner, motion=motion, non_activating=False)
        self.setObjectName("NextEpisodeOverlay")
        self.setFixedWidth(330)
        self.setStyleSheet(
            f"""
            QWidget#NextEpisodeOverlay {{
                background-color: {theme.BG_ELEVATED};
                border: 1px solid {theme.BORDER_HAIRLINE};
                border-radius: 10px;
            }}
            """
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        self._countdown_lbl = QLabel("", self)
        self._countdown_lbl.setStyleSheet(f"font-size: 12px; color: {theme.ACCENT_PRIMARY}; font-weight: 600;")
        self._title_lbl = ElidedLabel("", parent=self)
        self._title_lbl.setStyleSheet(f"font-size: 14px; font-weight: 600; color: {theme.TEXT_PRIMARY};")

        btns = QHBoxLayout()
        btns.setSpacing(8)
        self._watch_btn = QPushButton("", self)
        self._watch_btn.setProperty("variant", "primary")
        self._watch_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._watch_btn.clicked.connect(self.watch_now_clicked.emit)
        self._cancel_btn = QPushButton("", self)
        self._cancel_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._cancel_btn.clicked.connect(self.cancelled_clicked.emit)
        btns.addWidget(self._watch_btn, 1)
        btns.addWidget(self._cancel_btn)

        lay.addWidget(self._countdown_lbl)
        lay.addWidget(self._title_lbl)
        lay.addLayout(btns)
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        self._watch_btn.setText(i18n.escape_mnemonic(i18n.tr("next.watch_now")))
        self._cancel_btn.setText(i18n.escape_mnemonic(i18n.tr("next.cancel")))

    def set_next_info(self, title: str, seconds_left: int) -> None:
        self._title_lbl.setText(title)
        self._countdown_lbl.setText(i18n.tr("next.countdown", sec=max(0, seconds_left)))


class BookmarkInputPopover(FloatingOverlayWindow):
    submitted = Signal(float, str)

    def __init__(self, owner: QWidget, motion: MotionController) -> None:
        super().__init__(owner, motion=motion, non_activating=False)
        self.setObjectName("BookmarkInputPopover")
        self.setFixedWidth(320)
        self.setStyleSheet(
            f"""
            QWidget#BookmarkInputPopover {{
                background-color: {theme.BG_ELEVATED};
                border: 1px solid {theme.BORDER_HAIRLINE};
                border-radius: 10px;
            }}
            """
        )
        self._pos_sec = 0.0
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        self._header = QLabel("", self)
        self._header.setStyleSheet(f"font-size: 13px; font-weight: 600; color: {theme.TEXT_PRIMARY};")
        self._edit = QLineEdit(self)
        self._edit.returnPressed.connect(self._on_submit)

        row = QHBoxLayout()
        row.setSpacing(8)
        self._save_btn = QPushButton("", self)
        self._save_btn.setProperty("variant", "primary")
        self._save_btn.clicked.connect(self._on_submit)
        self._cancel_btn = QPushButton("", self)
        self._cancel_btn.clicked.connect(lambda: self.hide_animated(duration_ms=120))
        row.addStretch(1)
        row.addWidget(self._cancel_btn)
        row.addWidget(self._save_btn)

        lay.addWidget(self._header)
        lay.addWidget(self._edit)
        lay.addLayout(row)
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        self._edit.setPlaceholderText(i18n.tr("bm.ph"))
        self._save_btn.setText(i18n.escape_mnemonic(i18n.tr("info.save")))
        self._cancel_btn.setText(i18n.escape_mnemonic(i18n.tr("next.cancel")))

    def open_at_position(self, pos_sec: float, anchor_widget: QWidget) -> None:
        self._pos_sec = max(0.0, float(pos_sec))
        self._header.setText(i18n.tr("bm.title_at", t=theme.format_duration(self._pos_sec)))
        self._edit.clear()
        self.adjustSize()
        top_left = anchor_widget.mapToGlobal(QPoint(0, 0))
        end_pos = self.clamp_to_screen(
            top_left,
            QPoint(top_left.x() - self.width() + anchor_widget.width(), top_left.y() + anchor_widget.height() + 10),
            self.size(),
        )
        self.show_animated(duration_ms=140, start_pos=QPoint(end_pos.x(), end_pos.y() - 4), end_pos=end_pos)
        self.raise_()
        self._edit.setFocus()

    def _on_submit(self) -> None:
        label = self._edit.text().strip() or "Scene"
        self.hide_animated(duration_ms=120)
        self.submitted.emit(self._pos_sec, label)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.hide_animated(duration_ms=120)
            event.accept()
            return
        super().keyPressEvent(event)


class SpeedAndToolsPopover(FloatingPopover):
    speed_selected = Signal(float)
    ab_cycle_clicked = Signal()
    ab_clear_clicked = Signal()
    sleep_selected = Signal(int)

    def __init__(self, owner: QWidget, motion: MotionController) -> None:
        super().__init__(owner, motion=motion, width_px=416)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        self._s_head = QLabel("", self)
        self._s_head.setProperty("role", "section")
        lay.addWidget(self._s_head)

        self._speed_btns: dict[float, QPushButton] = {}
        speed_grid = QHBoxLayout()
        speed_grid.setSpacing(4)
        for sp in SPEED_PRESETS:
            btn = QPushButton(f"{sp:g}x", self)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet("padding: 5px 4px; font-size: 12px;")
            btn.clicked.connect(lambda _=False, val=sp: self.speed_selected.emit(val))
            self._speed_btns[sp] = btn
            speed_grid.addWidget(btn)
        lay.addLayout(speed_grid)

        lay.addWidget(HairlineDivider(parent=self))

        self._ab_head = QLabel("", self)
        self._ab_head.setProperty("role", "section")
        lay.addWidget(self._ab_head)
        ab_row = QHBoxLayout()
        ab_row.setSpacing(6)
        self._ab_btn = QPushButton("", self)
        self._ab_btn.clicked.connect(self.ab_cycle_clicked.emit)
        self._ab_clear = QPushButton("", self)
        self._ab_clear.clicked.connect(self.ab_clear_clicked.emit)
        ab_row.addWidget(self._ab_btn, 1)
        ab_row.addWidget(self._ab_clear)
        lay.addLayout(ab_row)

        lay.addWidget(HairlineDivider(parent=self))

        self._sl_head = QLabel("", self)
        self._sl_head.setProperty("role", "section")
        lay.addWidget(self._sl_head)
        sl_row = QHBoxLayout()
        sl_row.setSpacing(4)
        self._sleep_end_btn: QPushButton | None = None
        self._sleep_off_btn: QPushButton | None = None
        for mins, caption in ((15, "15m"), (30, "30m"), (45, "45m"), (60, "60m"), (-1, ""), (0, "")):
            b = QPushButton(caption, self)
            b.setStyleSheet("padding: 4px 6px; font-size: 12px;")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, m=mins: self.sleep_selected.emit(m))
            if mins == -1:
                self._sleep_end_btn = b
            elif mins == 0:
                self._sleep_off_btn = b
            sl_row.addWidget(b)
        lay.addLayout(sl_row)
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        self._s_head.setText(i18n.tr("pop.speed"))
        self._ab_head.setText(i18n.tr("pop.ab_loop"))
        self._ab_clear.setText(i18n.escape_mnemonic(i18n.tr("pop.ab_clear")))
        self._sl_head.setText(i18n.tr("pop.sleep"))
        if self._sleep_end_btn is not None:
            self._sleep_end_btn.setText(i18n.escape_mnemonic(i18n.tr("pop.sleep_end")))
        if self._sleep_off_btn is not None:
            self._sleep_off_btn.setText(i18n.escape_mnemonic(i18n.tr("pop.sleep_off")))

    def sync_state(self, speed: float, ab_a: float | None, ab_b: float | None) -> None:
        for sp, btn in self._speed_btns.items():
            active = abs(speed - sp) < 0.02
            btn.setProperty("variant", "primary" if active else "")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        if ab_a is None:
            self._ab_btn.setText(i18n.escape_mnemonic(i18n.tr("pop.ab_set_a")))
            self._ab_clear.setEnabled(False)
        elif ab_b is None:
            self._ab_btn.setText(i18n.escape_mnemonic(i18n.tr("pop.ab_set_b", t=theme.format_duration(ab_a))))
            self._ab_clear.setEnabled(True)
        else:
            self._ab_btn.setText(
                i18n.escape_mnemonic(
                    f"{i18n.tr('pop.ab_clear')} ({theme.format_duration(ab_a)}-{theme.format_duration(ab_b)})"
                )
            )
            self._ab_clear.setEnabled(True)


class AudioPopover(FloatingPopover):
    audio_selected = Signal(int)
    night_mode_toggled = Signal(bool)

    def __init__(self, owner: QWidget, motion: MotionController) -> None:
        super().__init__(owner, motion=motion, width_px=356)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        self._head = QLabel("", self)
        self._head.setProperty("role", "section")
        lay.addWidget(self._head)

        self._tracks_box = QVBoxLayout()
        self._tracks_box.setSpacing(4)
        lay.addLayout(self._tracks_box)

        lay.addWidget(HairlineDivider(parent=self))

        self._night_cb = QCheckBox("", self)
        self._night_cb.toggled.connect(self.night_mode_toggled.emit)
        lay.addWidget(self._night_cb)
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        self._head.setText(i18n.tr("pop.audio_head"))
        self._night_cb.setText(i18n.escape_mnemonic(i18n.tr("pop.night_mode")))

    def populate(
        self,
        tracks: list[AudioTrackInfo],
        active_aid: int | None,
        night_mode: bool,
    ) -> None:
        while self._tracks_box.count():
            item = self._tracks_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        if not tracks:
            lbl = QLabel(i18n.tr("pop.audio_empty"), self)
            lbl.setProperty("role", "muted")
            self._tracks_box.addWidget(lbl)
        else:
            ui_lang = i18n.get_lang()
            prefix = "Track" if ui_lang == "en" else "Дорожка"
            for idx, trk in enumerate(tracks, start=1):
                lang_name = lang_mod.language_display_name(trk.lang, ui_lang=ui_lang) if trk.lang else "-"
                ch = f"{trk.channels}ch" if trk.channels else ""
                text = f"{prefix} {idx}: {lang_name}" + (f" ({trk.codec.upper()} {ch})" if (trk.codec or ch) else "")
                rb = QRadioButton(i18n.escape_mnemonic(text), self)
                rb.setChecked(active_aid == trk.id or (active_aid is None and idx == 1))
                rb.toggled.connect(lambda checked, aid=trk.id: checked and self.audio_selected.emit(aid))
                self._tracks_box.addWidget(rb)

        self._night_cb.blockSignals(True)
        self._night_cb.setChecked(bool(night_mode))
        self._night_cb.blockSignals(False)


class SubtitleTrackPopover(FloatingPopover):
    primary_selected = Signal(str)
    open_assistant_requested = Signal()

    def __init__(self, owner: QWidget, motion: MotionController) -> None:
        super().__init__(owner, motion=motion, width_px=356)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        self._head1 = QLabel("", self)
        self._head1.setProperty("role", "section")
        lay.addWidget(self._head1)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setMaximumHeight(220)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget(scroll)
        self._inner_lay = QVBoxLayout(inner)
        self._inner_lay.setContentsMargins(0, 0, 0, 0)
        self._inner_lay.setSpacing(4)
        scroll.setWidget(inner)
        lay.addWidget(scroll)

        self._find_btn = QPushButton("", self)
        self._find_btn.setIcon(theme.render_svg_icon("search", size=14))
        self._find_btn.clicked.connect(self.open_assistant_requested.emit)
        lay.addWidget(self._find_btn)
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        self._head1.setText(i18n.tr("pop.subs_primary"))
        self._find_btn.setText(i18n.escape_mnemonic(i18n.tr("pop.subs_find")))

    def populate(
        self,
        embedded: list[EmbeddedSubInfo],
        local_subs: list[LocalSubtitle],
        active_key: str,
        secondary_key: str,
    ) -> None:
        for box in (self._inner_lay,):
            while box.count():
                item = box.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()

        ui_lang = i18n.get_lang()
        options: list[tuple[str, str]] = [("", i18n.tr("info.sub_off"))]
        for emb in embedded:
            lbl = lang_mod.language_display_name(emb.lang, ui_lang=ui_lang) if emb.lang else emb.lang or "Sub"
            extra = f" ({emb.title})" if emb.title else ""
            options.append((f"emb:{emb.id}", f"{lbl}{extra}"))
        for sub in local_subs:
            if sub.language_code and sub.language_code != "und":
                sub_lang = lang_mod.language_display_name(sub.language_code, ui_lang=ui_lang)
                sub_lbl = f"{sub_lang} ({sub.language_code})"
            else:
                sub_lbl = sub.title or i18n.tr("info.sub_local_badge")
            options.append((f"ext:{sub.id}", sub_lbl))

        for key, label in options:
            rb = QRadioButton(i18n.escape_mnemonic(label), self)
            rb.setChecked((active_key or "") == key)
            rb.toggled.connect(lambda checked, k=key: checked and self.primary_selected.emit(k))
            self._inner_lay.addWidget(rb)


class SubtitleStylePopover(FloatingPopover):
    style_changed = Signal(object)

    def __init__(self, owner: QWidget, motion: MotionController) -> None:
        super().__init__(owner, motion=motion, width_px=440)
        self._style = SubtitleStyle()
        self._syncing = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(10)

        self._head = QLabel("", self)
        self._head.setProperty("role", "section")
        lay.addWidget(self._head)

        size_row = QHBoxLayout()
        self._size_lbl = QLabel("", self)
        size_row.addWidget(self._size_lbl)
        self._size_val = QLabel("26 px", self)
        self._size_val.setProperty("role", "mono")
        size_row.addStretch(1)
        size_row.addWidget(self._size_val)
        lay.addLayout(size_row)

        self._size_slider = QSlider(Qt.Orientation.Horizontal, self)
        self._size_slider.setRange(16, 44)
        self._size_slider.valueChanged.connect(self._emit_style)
        lay.addWidget(self._size_slider)

        color_row = QHBoxLayout()
        self._color_lbl = QLabel("", self)
        color_row.addWidget(self._color_lbl)
        color_row.addStretch(1)
        self._color_btns: dict[str, QPushButton] = {}
        for hex_code in (theme.SUBTITLE_COLOR_WHITE, theme.SUBTITLE_COLOR_YELLOW, theme.SUBTITLE_COLOR_GRAY):
            b = QPushButton("", self)
            b.setStyleSheet("padding: 4px 8px; font-size: 12px;")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, c=hex_code: self._on_pick_color(c))
            self._color_btns[hex_code] = b
            color_row.addWidget(b)
        lay.addLayout(color_row)

        op_row = QHBoxLayout()
        self._op_lbl = QLabel("", self)
        op_row.addWidget(self._op_lbl)
        self._op_val = QLabel("55%", self)
        self._op_val.setProperty("role", "mono")
        op_row.addStretch(1)
        op_row.addWidget(self._op_val)
        lay.addLayout(op_row)

        self._op_slider = QSlider(Qt.Orientation.Horizontal, self)
        self._op_slider.setRange(0, 100)
        self._op_slider.valueChanged.connect(self._emit_style)
        lay.addWidget(self._op_slider)

        margin_row = QHBoxLayout()
        self._margin_lbl = QLabel("", self)
        margin_row.addWidget(self._margin_lbl)
        self._margin_val = QLabel("10%", self)
        self._margin_val.setProperty("role", "mono")
        margin_row.addStretch(1)
        margin_row.addWidget(self._margin_val)
        lay.addLayout(margin_row)

        self._margin_slider = QSlider(Qt.Orientation.Horizontal, self)
        self._margin_slider.setRange(2, 30)
        self._margin_slider.valueChanged.connect(self._emit_style)
        lay.addWidget(self._margin_slider)

        delay_row = QHBoxLayout()
        delay_row.setSpacing(4)
        self._delay_caption = QLabel("", self)
        self._delay_caption.setSizePolicy(QSizePolicy.Policy.MinimumExpanding, QSizePolicy.Policy.Preferred)
        delay_row.addWidget(self._delay_caption, 1)
        m5_btn = QPushButton("-5", self)
        m5_btn.setAutoRepeat(True)
        m5_btn.setStyleSheet("padding: 3px 6px; font-size: 12px;")
        m5_btn.clicked.connect(lambda: self._adjust_delay(-5.0))
        minus_btn = QPushButton("-0.5", self)
        minus_btn.setAutoRepeat(True)
        minus_btn.setStyleSheet("padding: 3px 7px; font-size: 12px;")
        minus_btn.clicked.connect(lambda: self._adjust_delay(-0.5))
        self._delay_val = QLabel("0.0", self)
        self._delay_val.setProperty("role", "mono")
        self._delay_val.setMinimumWidth(62)
        self._delay_val.setAlignment(Qt.AlignmentFlag.AlignCenter)
        plus_btn = QPushButton("+0.5", self)
        plus_btn.setAutoRepeat(True)
        plus_btn.setStyleSheet("padding: 3px 7px; font-size: 12px;")
        plus_btn.clicked.connect(lambda: self._adjust_delay(0.5))
        p5_btn = QPushButton("+5", self)
        p5_btn.setAutoRepeat(True)
        p5_btn.setStyleSheet("padding: 3px 6px; font-size: 12px;")
        p5_btn.clicked.connect(lambda: self._adjust_delay(5.0))
        delay_row.addWidget(m5_btn)
        delay_row.addWidget(minus_btn)
        delay_row.addWidget(self._delay_val)
        delay_row.addWidget(plus_btn)
        delay_row.addWidget(p5_btn)
        lay.addLayout(delay_row)

        speed_row = QHBoxLayout()
        speed_row.setSpacing(4)
        self._sub_speed_caption = QLabel("", self)
        self._sub_speed_caption.setSizePolicy(QSizePolicy.Policy.MinimumExpanding, QSizePolicy.Policy.Preferred)
        speed_row.addWidget(self._sub_speed_caption, 1)
        sp_minus = QPushButton("-0.01", self)
        sp_minus.setAutoRepeat(True)
        sp_minus.setStyleSheet("padding: 3px 7px; font-size: 12px;")
        sp_minus.clicked.connect(lambda: self._adjust_sub_speed(-0.01))
        self._sub_speed_val = QLabel("1.000x", self)
        self._sub_speed_val.setProperty("role", "mono")
        self._sub_speed_val.setMinimumWidth(62)
        self._sub_speed_val.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sp_plus = QPushButton("+0.01", self)
        sp_plus.setAutoRepeat(True)
        sp_plus.setStyleSheet("padding: 3px 7px; font-size: 12px;")
        sp_plus.clicked.connect(lambda: self._adjust_sub_speed(0.01))
        self._sync_reset_btn = QPushButton("1.0x", self)
        self._sync_reset_btn.setStyleSheet("padding: 3px 7px; font-size: 12px;")
        self._sync_reset_btn.clicked.connect(self._reset_sync)
        speed_row.addWidget(sp_minus)
        speed_row.addWidget(self._sub_speed_val)
        speed_row.addWidget(sp_plus)
        speed_row.addWidget(self._sync_reset_btn)
        lay.addLayout(speed_row)
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        self._head.setText(i18n.tr("pop.style_head"))
        self._size_lbl.setText(i18n.tr("pop.font_size"))
        self._color_lbl.setText(i18n.tr("pop.text_color"))
        self._color_btns[theme.SUBTITLE_COLOR_WHITE].setText(i18n.escape_mnemonic(i18n.tr("pop.color_white")))
        self._color_btns[theme.SUBTITLE_COLOR_YELLOW].setText(i18n.escape_mnemonic(i18n.tr("pop.color_yellow")))
        self._color_btns[theme.SUBTITLE_COLOR_GRAY].setText(i18n.escape_mnemonic(i18n.tr("pop.color_gray")))
        self._op_lbl.setText(i18n.tr("pop.back_opacity"))
        self._margin_lbl.setText(i18n.tr("pop.bottom_margin"))
        cap = i18n.tr("pop.sync_offset")
        self._delay_caption.setText(cap)
        self._delay_caption.setMinimumWidth(
            max(130, self._delay_caption.fontMetrics().horizontalAdvance(cap) + 12)
        )
        sp_cap = i18n.tr("pop.sub_speed")
        self._sub_speed_caption.setText(sp_cap)
        self._sub_speed_caption.setMinimumWidth(
            max(130, self._sub_speed_caption.fontMetrics().horizontalAdvance(sp_cap) + 12)
        )
        self._sync_reset_btn.setText(i18n.escape_mnemonic(i18n.tr("pop.reset_short")))
        self._refresh_labels()

    def load_style(self, style: SubtitleStyle) -> None:
        self._syncing = True
        try:
            cap = self._delay_caption.text()
            if cap:
                self._delay_caption.setMinimumWidth(
                    max(130, self._delay_caption.fontMetrics().horizontalAdvance(cap) + 12)
                )
            self._style = style.clamped() if hasattr(style, "clamped") else style
            self._size_slider.setValue(self._style.font_size)
            self._op_slider.setValue(self._style.back_opacity)
            self._margin_slider.setValue(self._style.bottom_margin_pct)
            self._refresh_labels()
        finally:
            self._syncing = False

    def _on_pick_color(self, hex_code: str) -> None:
        self._style.text_color = hex_code
        self._emit_style()

    def _adjust_delay(self, delta: float) -> None:
        self._style.delay_sec = max(-300.0, min(300.0, round(self._style.delay_sec + delta, 1)))
        self._emit_style()

    def _adjust_sub_speed(self, delta: float) -> None:
        cur = float(getattr(self._style, "speed", 1.0) or 1.0)
        self._style.speed = max(0.80, min(1.25, round(cur + delta, 3)))
        self._emit_style()

    def _reset_sync(self) -> None:
        self._style.delay_sec = 0.0
        self._style.speed = 1.0
        self._emit_style()

    def _refresh_labels(self) -> None:
        size_txt = f"{self._size_slider.value()} px"
        if self._size_val.text() != size_txt:
            self._size_val.setText(size_txt)
        op_txt = f"{self._op_slider.value()}%"
        if self._op_val.text() != op_txt:
            self._op_val.setText(op_txt)
        margin_txt = f"{self._margin_slider.value()}%"
        if self._margin_val.text() != margin_txt:
            self._margin_val.setText(margin_txt)
        unit = "s" if i18n.get_lang() == "en" else "с"
        delay_txt = f"{self._style.delay_sec:+.1f} {unit}"
        if self._delay_val.text() != delay_txt:
            self._delay_val.setText(delay_txt)
        spd_txt = f"{float(getattr(self._style, 'speed', 1.0) or 1.0):.3f}x"
        if self._sub_speed_val.text() != spd_txt:
            self._sub_speed_val.setText(spd_txt)
        for code, btn in self._color_btns.items():
            active = code.upper() == self._style.text_color.upper()
            desired = "primary" if active else ""
            if (btn.property("variant") or "") != desired:
                btn.setProperty("variant", desired)
                btn.style().unpolish(btn)
                btn.style().polish(btn)

    def _emit_style(self) -> None:
        if self._syncing:
            return
        self._style = SubtitleStyle(
            font_size=self._size_slider.value(),
            text_color=self._style.text_color,
            back_opacity=self._op_slider.value(),
            bottom_margin_pct=self._margin_slider.value(),
            delay_sec=self._style.delay_sec,
            speed=float(getattr(self._style, "speed", 1.0) or 1.0),
        ).clamped()
        self._refresh_labels()
        self.style_changed.emit(self._style)


class PlayerView(QWidget):
    back_requested = Signal()
    fullscreen_requested = Signal()
    toast_requested = Signal(str, str)
    video_state_changed = Signal(int)

    def __init__(
        self,
        library_service: LibraryService,
        *,
        owner_window: QWidget,
        motion: MotionController,
        headless: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.library_service = library_service
        self._owner_window = owner_window
        self._motion = motion
        self._headless = bool(headless)

        self._video: VideoItem | None = None
        self._audio_tracks: list[AudioTrackInfo] = []
        self._embedded_subs: list[EmbeddedSubInfo] = []
        self._local_subs: list[LocalSubtitle] = []
        self._paused: bool = False
        self._muted: bool = False
        self._saved_volume: int = int(self.library_service.get_setting("volume", 100) or 100)
        self._night_mode: bool = bool(self.library_service.get_setting("night_mode_audio", False))
        self._skip_intro_sec: int = int(self.library_service.get_setting("skip_intro_sec", 85) or 85)
        self._auto_next_enabled: bool = bool(self.library_service.get_setting("auto_next_episode", True))
        self._ab_a: float | None = None
        self._ab_b: float | None = None
        self._last_pos_for_delta: float = 0.0
        self._pending_watch_delta: float = 0.0
        self._sleep_remaining_sec: int = 0
        self._sleep_on_eof: bool = False
        self._next_candidate: VideoItem | None = None
        self._next_countdown: int = 0
        self._next_dismissed_for_vid: int | None = None
        self._drawer_open: bool = False
        self._hud_visible: bool = False
        self._hud_hide_cooldown_until: float = 0.0
        self._last_cursor_pos: QPoint = QCursor.pos()

        self.setObjectName("PlayerCanvas")
        self.setStyleSheet("QWidget#PlayerCanvas { background-color: #000000; }")
        self.video_surface = QWidget(self)
        self.video_surface.setObjectName("VideoSurface")
        self.video_surface.setAttribute(Qt.WidgetAttribute.WA_NativeWindow, True)
        self.video_surface.setAttribute(Qt.WidgetAttribute.WA_DontCreateNativeAncestors, True)
        self.video_surface.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.video_surface.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.video_surface.setStyleSheet("QWidget#VideoSurface { background-color: #000000; }")

        self.engine = PlayerEngine(
            wid=int(self.video_surface.winId()),
            headless=self._headless,
            parent=self,
        )
        self._connect_engine()

        self.top_hud = TopHudOverlay(owner_window, motion)
        self.bottom_hud = BottomHudOverlay(owner_window, motion)
        self.info_drawer = InfoDrawerOverlay(
            owner_window,
            library_service,
            motion,
            position_provider=self.engine.get_position,
        )
        self.next_overlay = NextEpisodeOverlay(owner_window, motion)
        self.bookmark_popover = BookmarkInputPopover(owner_window, motion)

        self.speed_popover = SpeedAndToolsPopover(owner_window, motion)
        self.audio_popover = AudioPopover(owner_window, motion)
        self.subs_popover = SubtitleTrackPopover(owner_window, motion)
        self.style_popover = SubtitleStylePopover(owner_window, motion)

        self._connect_overlays()

        self._cursor_timer = QTimer(self)
        self._cursor_timer.setInterval(100)
        self._cursor_timer.timeout.connect(self._poll_cursor_activity)

        self._idle_timer = QTimer(self)
        self._idle_timer.setSingleShot(True)
        self._idle_timer.setInterval(2500)
        self._idle_timer.timeout.connect(self._on_hud_idle_timeout)

        self._sleep_timer = QTimer(self)
        self._sleep_timer.setInterval(1000)
        self._sleep_timer.timeout.connect(self._on_sleep_tick)

        self._next_timer = QTimer(self)
        self._next_timer.setInterval(1000)
        self._next_timer.timeout.connect(self._on_next_countdown_tick)

        self._click_timer = QTimer(self)
        self._click_timer.setSingleShot(True)
        self._click_timer.setInterval(210)
        self._click_timer.timeout.connect(self.toggle_pause)

        self._pending_subtitle_style: SubtitleStyle | None = None
        self._style_save_timer = QTimer(self)
        self._style_save_timer.setSingleShot(True)
        self._style_save_timer.setInterval(250)
        self._style_save_timer.timeout.connect(self.flush_pending_subtitle_style)

        self._pending_volume_save: int | None = None
        self._volume_save_timer = QTimer(self)
        self._volume_save_timer.setSingleShot(True)
        self._volume_save_timer.setInterval(250)
        self._volume_save_timer.timeout.connect(self._flush_pending_volume)

    def retranslate_ui(self) -> None:
        self.top_hud.retranslate_ui()
        self.bottom_hud.retranslate_ui()
        self.info_drawer.panel.retranslate_ui()
        self.next_overlay.retranslate_ui()
        self.bookmark_popover.retranslate_ui()
        self.speed_popover.retranslate_ui()
        self.audio_popover.retranslate_ui()
        self.subs_popover.retranslate_ui()
        self.style_popover.retranslate_ui()

    def _connect_engine(self) -> None:
        self.engine.position_changed.connect(self._on_position_changed)
        self.engine.duration_changed.connect(self._on_duration_changed)
        self.engine.paused_changed.connect(self._on_paused_changed)
        self.engine.eof_reached.connect(self._on_eof_reached)
        self.engine.tracks_loaded.connect(self._on_tracks_loaded)
        self.engine.persist_requested.connect(self._on_persist_requested)
        self.engine.error_occurred.connect(lambda msg: self.toast_requested.emit(msg, "error"))

    def _connect_overlays(self) -> None:
        self.top_hud.back_clicked.connect(self.leave_player)
        self.top_hud.bookmark_clicked.connect(self.prompt_bookmark)
        self.top_hud.screenshot_clicked.connect(self.capture_screenshot)
        self.top_hud.info_clicked.connect(self.toggle_info_drawer)

        self.bottom_hud.play_pause_clicked.connect(self.toggle_pause)
        self.bottom_hud.skip_back_clicked.connect(lambda: self.seek_relative(-10.0))
        self.bottom_hud.skip_forward_clicked.connect(lambda: self.seek_relative(10.0))
        self.bottom_hud.skip_intro_clicked.connect(self.skip_intro)
        self.bottom_hud.volume_mute_clicked.connect(self.toggle_mute)
        self.bottom_hud.volume_changed.connect(self._on_volume_slider)
        self.bottom_hud.speed_clicked.connect(self._open_speed_popover)
        self.bottom_hud.audio_clicked.connect(self._open_audio_popover)
        self.bottom_hud.subtitles_clicked.connect(self._open_subs_popover)
        self.bottom_hud.sub_style_clicked.connect(self._open_style_popover)
        self.bottom_hud.fullscreen_clicked.connect(self.fullscreen_requested.emit)
        self.bottom_hud.seek_slider.seek_requested.connect(self._on_seek_requested)

        self.speed_popover.speed_selected.connect(self._on_speed_selected)
        self.speed_popover.ab_cycle_clicked.connect(self.cycle_ab_loop)
        self.speed_popover.ab_clear_clicked.connect(self.clear_ab_loop)
        self.speed_popover.sleep_selected.connect(self._on_sleep_selected)

        self.audio_popover.audio_selected.connect(self._on_audio_selected)
        self.audio_popover.night_mode_toggled.connect(self._on_night_mode_toggled)

        self.subs_popover.primary_selected.connect(self._on_primary_sub_selected)
        self.subs_popover.open_assistant_requested.connect(self._open_drawer_from_popover)

        self.style_popover.style_changed.connect(self._on_style_changed)
        self.style_popover.closed.connect(self.flush_pending_subtitle_style)

        self.info_drawer.panel.back_requested.connect(self.close_info_drawer)
        self.info_drawer.panel.subtitle_selected.connect(self._on_drawer_subtitle_selected)
        self.info_drawer.panel.subtitles_changed.connect(self._on_drawer_subtitles_changed)
        self.info_drawer.panel.subtitle_timing_reset.connect(self._on_subtitle_timing_reset)
        self.info_drawer.panel.bookmark_jump_requested.connect(self._on_seek_requested)
        self.info_drawer.panel.video_updated.connect(self._on_drawer_video_updated)
        self.info_drawer.panel.toast_requested.connect(self.toast_requested.emit)

        self.bookmark_popover.submitted.connect(self._on_bookmark_submitted)
        self.next_overlay.watch_now_clicked.connect(self._play_next_up)
        self.next_overlay.cancelled_clicked.connect(self._cancel_next_countdown)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.video_surface.setGeometry(self.rect())
        if self.isVisible():
            self.sync_overlays()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.video_surface.setGeometry(self.rect())
        self._cursor_timer.start()
        self.sync_overlays()
        self.wake_hud()

    def hideEvent(self, event) -> None:  # noqa: N802
        self._cursor_timer.stop()
        self._idle_timer.stop()
        self.flush_pending_subtitle_style()
        self._flush_pending_volume()
        self.hide_all_overlays()
        super().hideEvent(event)

    def sync_overlays(self) -> None:
        if not self.isVisible() or not self._owner_window.isVisible() or self._owner_window.isMinimized():
            return
        top_left = self.mapToGlobal(QPoint(0, 0))
        w = max(200, self.width())
        h = max(200, self.height())

        self.top_hud.setFixedWidth(w)
        self.top_hud.move(top_left.x(), top_left.y())

        self.bottom_hud.setFixedWidth(w)
        self.bottom_hud.move(top_left.x(), top_left.y() + h - self.bottom_hud.height())

        drawer_w = min(468, max(424, int(w * 0.40)))
        drawer_h = max(200, h - self.top_hud.height() - self.bottom_hud.height())
        self.info_drawer.setFixedWidth(drawer_w)
        self.info_drawer.setFixedHeight(drawer_h)
        if self._drawer_open and self.info_drawer.isVisible():
            self.info_drawer.move(top_left.x() + w - self.info_drawer.width(), top_left.y() + self.top_hud.height())

        if self.next_overlay.isVisible():
            nx = top_left.x() + w - self.next_overlay.width() - 20
            ny = top_left.y() + h - self.bottom_hud.height() - self.next_overlay.height() - 16
            self.next_overlay.move(nx, ny)

    def hide_all_overlays(self) -> None:
        self._hud_visible = False
        self._idle_timer.stop()
        self.unsetCursor()
        self.bottom_hud.seek_slider.hide_preview()
        for w in (
            self.top_hud,
            self.bottom_hud,
            self.info_drawer,
            self.next_overlay,
            self.bookmark_popover,
            self.speed_popover,
            self.audio_popover,
            self.subs_popover,
            self.style_popover,
        ):
            stop_overlay_animation(w)
            w.hide()
        self._drawer_open = False

    def _any_popover_open(self) -> bool:
        return any(
            w.isVisible()
            for w in (
                self.speed_popover,
                self.audio_popover,
                self.subs_popover,
                self.style_popover,
                self.bookmark_popover,
            )
        )

    def _close_popovers(self) -> None:
        for pop in (self.speed_popover, self.audio_popover, self.subs_popover, self.style_popover):
            if pop.isVisible():
                pop.close_popover()
        if self.bookmark_popover.isVisible():
            self.bookmark_popover.hide()

    def wake_hud(self) -> None:
        if not self.isVisible() or not self._owner_window.isVisible() or self._owner_window.isMinimized():
            return
        self.unsetCursor()
        self._last_cursor_pos = QCursor.pos()
        self.sync_overlays()
        if not self._hud_visible:
            self._hud_visible = True
            self.top_hud.show_animated(duration_ms=160)
            self.bottom_hud.show_animated(duration_ms=160)
            self.top_hud.raise_()
            self.bottom_hud.raise_()
            if self._drawer_open:
                self.info_drawer.raise_()
        self._idle_timer.start()

    def _on_hud_idle_timeout(self) -> None:
        if self._paused or self._drawer_open or self._any_popover_open():
            self._idle_timer.start()
            return
        cur = QCursor.pos()
        if (self.top_hud.isVisible() and self.top_hud.geometry().contains(cur)) or (
            self.bottom_hud.isVisible() and self.bottom_hud.geometry().contains(cur)
        ):
            self._idle_timer.start()
            return
        self._hud_visible = False
        self._last_cursor_pos = cur
        self._hud_hide_cooldown_until = time.monotonic() + 0.50
        self.setCursor(Qt.CursorShape.BlankCursor)
        self.bottom_hud.seek_slider.hide_preview()
        dur_ms = 0 if self._owner_window.isFullScreen() else 280
        self.top_hud.hide_animated(duration_ms=dur_ms)
        self.bottom_hud.hide_animated(duration_ms=dur_ms)

    def _poll_cursor_activity(self) -> None:
        if not self.isVisible() or not self._owner_window.isActiveWindow():
            return
        cur = QCursor.pos()
        if time.monotonic() < self._hud_hide_cooldown_until:
            self._last_cursor_pos = cur
            return
        if (cur - self._last_cursor_pos).manhattanLength() >= 5:
            self._last_cursor_pos = cur
            top_left = self.video_surface.mapToGlobal(QPoint(0, 0))
            surface_rect = QRect(top_left, self.video_surface.size())
            if surface_rect.contains(cur):
                self.wake_hud()

    def load_video(self, video_id: int, start_pos_override: float | None = None) -> bool:
        if hasattr(self.library_service, "refresh_video_if_changed_on_disk"):
            item = self.library_service.refresh_video_if_changed_on_disk(video_id)
        else:
            item = self.library_service.get_video(video_id)
        if item is None:
            return False
        if not Path(item.file_path).exists():
            self.toast_requested.emit(i18n.tr("info.missing_disk"), "error")
            return False

        self._flush_watch_delta()
        self.flush_pending_subtitle_style()
        self._flush_pending_volume()
        self._video = item
        self._ab_a = None
        self._ab_b = None
        self._next_candidate = None
        self._next_dismissed_for_vid = None
        self._next_timer.stop()
        if self.next_overlay.isVisible():
            self.next_overlay.hide()
        self.bottom_hud.seek_slider.set_ab_loop(None, None)
        self.top_hud.ab_chip.setVisible(False)

        self._local_subs = self.library_service.list_local_subtitles(item.id)
        style = self.library_service.get_subtitle_style()
        self.style_popover.load_style(style)

        start_pos = (
            float(start_pos_override)
            if start_pos_override is not None
            else (0.0 if item.is_completed else float(item.playback_position_sec or 0.0))
        )
        self._last_pos_for_delta = start_pos
        self._pending_watch_delta = 0.0

        self.top_hud.title_label.setText(item.display_title)
        if start_pos > 0.5:
            self.top_hud.saved_chip.setText(i18n.tr("hud.saved", time=theme.format_duration(start_pos)))
            self.top_hud.saved_chip.setVisible(True)
        else:
            self.top_hud.saved_chip.setVisible(False)

        self.bottom_hud.speed_btn.setText(f"{item.playback_speed:g}x")
        self.bottom_hud.volume_slider.blockSignals(True)
        self.bottom_hud.volume_slider.setValue(0 if self._muted else self._saved_volume)
        self.bottom_hud.volume_slider.blockSignals(False)
        self.engine.set_volume(0 if self._muted else self._saved_volume)

        self._refresh_seekbar_bookmarks()

        self._skip_intro_sec = int(self.library_service.get_setting("skip_intro_sec", 85) or 85)
        if item.series_name and hasattr(self.library_service, "get_series_preference"):
            pref = self.library_service.get_series_preference(item.series_name)
            if pref is not None and pref.skip_intro_sec > 0:
                self._skip_intro_sec = pref.skip_intro_sec

        secondary_key = ""
        load_kwargs = {
            "start_pos_sec": start_pos,
            "speed": item.playback_speed or 1.0,
            "audio_track_id": item.selected_audio_track_id,
            "subtitle_key": item.selected_subtitle_key or "",
            "local_subtitles": self._local_subs,
            "subtitle_style": style,
        }
        try:
            ok = self.engine.load(
                item.id,
                Path(item.file_path),
                secondary_subtitle_key=secondary_key,
                night_mode=self._night_mode,
                **load_kwargs,
            )
        except TypeError:
            ok = self.engine.load(item.id, Path(item.file_path), **load_kwargs)
            if hasattr(self.engine, "set_night_mode"):
                self.engine.set_night_mode(self._night_mode)
            if secondary_key and hasattr(self.engine, "set_secondary_subtitle"):
                self.engine.set_secondary_subtitle(secondary_key, self._find_local_sub_by_key(secondary_key))

        if not ok:
            return False

        self.library_service.update_playback_state(item.id, touch_watched=True)
        if self._drawer_open:
            self.info_drawer.panel.load_video(item.id)
        self.wake_hud()
        return True

    def leave_player(self) -> None:
        self._flush_watch_delta()
        self.flush_pending_subtitle_style()
        self._flush_pending_volume()
        self.engine.unload()
        self.hide_all_overlays()
        self.back_requested.emit()

    def shutdown(self) -> None:
        self._cursor_timer.stop()
        self._idle_timer.stop()
        self._sleep_timer.stop()
        self._next_timer.stop()
        self.flush_pending_subtitle_style()
        self._flush_pending_volume()
        self.info_drawer.panel.cleanup_workers()
        self._flush_watch_delta()
        self.engine.shutdown()
        self.hide_all_overlays()

    def _on_tracks_loaded(self, audio_tracks: list, embedded_subs: list) -> None:
        self._audio_tracks = list(audio_tracks or [])
        self._embedded_subs = list(embedded_subs or [])
        if self._video is None:
            return

        if self._video.media_type == "series" and self._video.series_name and hasattr(self.library_service, "get_series_preference"):
            pref = self.library_service.get_series_preference(self._video.series_name)
            if pref is not None:
                if self._video.selected_audio_track_id is None and pref.preferred_audio_lang:
                    target_a = lang_mod.normalize_language_code(pref.preferred_audio_lang)
                    for trk in self._audio_tracks:
                        if lang_mod.normalize_language_code(trk.lang) == target_a:
                            self.engine.set_audio_track(trk.id)
                            self.library_service.update_playback_state(self._video.id, selected_audio_track_id=trk.id)
                            self._video.selected_audio_track_id = trk.id
                            break
                if not self._video.selected_subtitle_key and pref.preferred_sub_lang:
                    target_s = lang_mod.normalize_language_code(pref.preferred_sub_lang)
                    matched_key = ""
                    matched_sub: LocalSubtitle | None = None
                    for sub in self._local_subs:
                        if lang_mod.normalize_language_code(sub.language_code) == target_s:
                            matched_key = f"ext:{sub.id}"
                            matched_sub = sub
                            break
                    if not matched_key:
                        for emb in self._embedded_subs:
                            if lang_mod.normalize_language_code(emb.lang) == target_s:
                                matched_key = f"emb:{emb.id}"
                                break
                    if matched_key:
                        self.engine.set_subtitle(matched_key, matched_sub)
                        self.library_service.update_playback_state(self._video.id, selected_subtitle_key=matched_key)
                        self._video.selected_subtitle_key = matched_key

    def _on_position_changed(self, pos: float) -> None:
        if self._video is None:
            return
        if not self._paused:
            delta = pos - self._last_pos_for_delta
            if 0.0 < delta <= 5.0:
                self._pending_watch_delta += delta
        self._last_pos_for_delta = pos

        self.bottom_hud.seek_slider.set_position(pos)
        dur = self._video.duration_sec or 0.0
        self.bottom_hud.time_label.setText(f"{theme.format_duration(pos)} / {theme.format_duration(dur)}")

        if (
            self._auto_next_enabled
            and not self._sleep_on_eof
            and dur > 15.0
            and (dur - pos) <= 10.0
            and self._next_dismissed_for_vid != self._video.id
            and not self.next_overlay.isVisible()
        ):
            self._maybe_start_next_countdown()

    def _on_duration_changed(self, dur: float) -> None:
        self.bottom_hud.seek_slider.set_duration(dur)
        if self._video is not None:
            self._video.duration_sec = dur

    def _on_paused_changed(self, paused: bool) -> None:
        self._paused = bool(paused)
        self.bottom_hud.play_btn.set_icon_name("play" if paused else "pause")
        if paused:
            self._flush_watch_delta()
            self.wake_hud()
        else:
            self._idle_timer.start()

    def _on_persist_requested(self, video_id: int, pos_sec: float, completed: bool) -> None:
        self.library_service.update_playback_state(
            video_id,
            position_sec=pos_sec,
            is_completed=completed,
            touch_watched=True,
        )
        if self._video is not None and self._video.id == video_id:
            self._video.playback_position_sec = pos_sec
            self._video.is_completed = completed
        self._flush_watch_delta()
        self.video_state_changed.emit(video_id)

    def _on_eof_reached(self) -> None:
        self._flush_watch_delta()
        if self._sleep_on_eof:
            self._sleep_on_eof = False
            self.top_hud.sleep_chip.setVisible(False)
            return
        if self._auto_next_enabled and self._video is not None and self._next_dismissed_for_vid != self._video.id:
            if not self.next_overlay.isVisible():
                self._maybe_start_next_countdown()

    def toggle_pause(self) -> None:
        self.engine.toggle_pause()
        self.wake_hud()

    def seek_relative(self, delta_sec: float) -> None:
        self.engine.seek_relative(delta_sec)
        self.wake_hud()

    def _on_seek_requested(self, target_sec: float) -> None:
        self.engine.seek(target_sec)
        self._last_pos_for_delta = target_sec
        self.wake_hud()

    def toggle_mute(self) -> None:
        self._muted = not self._muted
        vol = 0 if self._muted else self._saved_volume
        self.engine.set_volume(vol)
        self.bottom_hud.mute_btn.set_icon_name("volume_mute" if self._muted else "volume")
        self.bottom_hud.volume_slider.blockSignals(True)
        self.bottom_hud.volume_slider.setValue(vol)
        self.bottom_hud.volume_slider.blockSignals(False)

    def adjust_volume(self, delta: int) -> None:
        self._muted = False
        new_vol = max(0, min(100, self._saved_volume + delta))
        self._saved_volume = new_vol
        self.bottom_hud.volume_slider.setValue(new_vol)
        self.wake_hud()

    def _on_volume_slider(self, value: int) -> None:
        self._muted = value == 0
        if value > 0:
            self._saved_volume = value
            self._pending_volume_save = value
            self._volume_save_timer.start()
        self.engine.set_volume(value)
        self.bottom_hud.mute_btn.set_icon_name("volume_mute" if value == 0 else "volume")

    def _flush_pending_volume(self) -> None:
        self._volume_save_timer.stop()
        if self._pending_volume_save is not None:
            vol = self._pending_volume_save
            self._pending_volume_save = None
            self.library_service.set_setting("volume", vol)

    def cycle_speed(self, step: int) -> None:
        cur = self._video.playback_speed if self._video else 1.0
        idx = min(range(len(SPEED_PRESETS)), key=lambda i: abs(SPEED_PRESETS[i] - cur))
        new_idx = max(0, min(len(SPEED_PRESETS) - 1, idx + step))
        self._on_speed_selected(SPEED_PRESETS[new_idx])

    def _on_speed_selected(self, speed: float) -> None:
        self.engine.set_speed(speed)
        self.bottom_hud.speed_btn.setText(f"{speed:g}x")
        if self._video is not None:
            self._video.playback_speed = speed
            self.library_service.update_playback_state(self._video.id, speed=speed)
        self.speed_popover.sync_state(speed, self._ab_a, self._ab_b)

    def _on_audio_selected(self, aid: int) -> None:
        self.engine.set_audio_track(aid)
        if self._video is not None:
            self._video.selected_audio_track_id = aid
            self.library_service.update_playback_state(self._video.id, selected_audio_track_id=aid)

    def cycle_audio_track(self) -> None:
        if not self._audio_tracks or self._video is None:
            return
        ids = [t.id for t in self._audio_tracks]
        cur = self._video.selected_audio_track_id
        idx = (ids.index(cur) + 1) % len(ids) if cur in ids else 0
        self._on_audio_selected(ids[idx])

    def toggle_night_mode(self) -> None:
        self._on_night_mode_toggled(not self._night_mode)

    def _on_night_mode_toggled(self, enabled: bool) -> None:
        self._night_mode = bool(enabled)
        self.library_service.set_setting("night_mode_audio", self._night_mode)
        if hasattr(self.engine, "set_night_mode"):
            self.engine.set_night_mode(self._night_mode)

    def _find_local_sub_by_key(self, key: str) -> LocalSubtitle | None:
        if not key.startswith("ext:"):
            return None
        try:
            sub_id = int(key.split(":", 1)[1])
        except ValueError:
            return None
        return next((s for s in self._local_subs if s.id == sub_id), None)

    def _on_primary_sub_selected(self, key: str) -> None:
        if self._video is None:
            return
        sub = self._find_local_sub_by_key(key)
        self.engine.set_subtitle(key, sub)
        self._video.selected_subtitle_key = key
        self.library_service.update_playback_state(self._video.id, selected_subtitle_key=key)
        if self._drawer_open:
            self.info_drawer.panel.refresh_local_subtitles()

    def _on_secondary_sub_selected(self, key: str) -> None:
        if self._video is None:
            return
        sub = self._find_local_sub_by_key(key)
        if hasattr(self.engine, "set_secondary_subtitle"):
            self.engine.set_secondary_subtitle(key, sub)
        try:
            self.library_service.update_playback_state(self._video.id, selected_secondary_subtitle_key=key)
        except TypeError:
            pass
        if hasattr(self._video, "selected_secondary_subtitle_key"):
            self._video.selected_secondary_subtitle_key = key

    def cycle_subtitle(self) -> None:
        if self._video is None:
            return
        keys = [""] + [f"emb:{e.id}" for e in self._embedded_subs] + [f"ext:{s.id}" for s in self._local_subs]
        cur = self._video.selected_subtitle_key or ""
        idx = (keys.index(cur) + 1) % len(keys) if cur in keys else 0
        self._on_primary_sub_selected(keys[idx])

    def _on_style_changed(self, style: SubtitleStyle) -> None:
        self.engine.apply_subtitle_style(style)
        self._pending_subtitle_style = style
        self._style_save_timer.start()

    def _on_subtitle_timing_reset(self, subtitle_id: int = 0) -> None:
        """After an auto re-sync, reset manual delay/speed and reload the rewritten subtitle in mpv."""
        self._style_save_timer.stop()
        self._pending_subtitle_style = None
        style = self.library_service.get_subtitle_style()
        self.engine.apply_subtitle_style(style)
        self.style_popover.load_style(style)
        if subtitle_id and hasattr(self.engine, "reload_external_subtitle"):
            sub = self._find_local_sub_by_key(f"ext:{int(subtitle_id)}")
            self.engine.reload_external_subtitle(int(subtitle_id), sub)

    def nudge_subtitle_delay(self, delta_sec: float) -> None:
        """Quick hotkey nudge (-0.5s / +0.5s) for live subtitle sync with toast feedback."""
        style = self._pending_subtitle_style or self.library_service.get_subtitle_style()
        style.delay_sec = max(-300.0, min(300.0, round(float(style.delay_sec) + float(delta_sec), 2)))
        self.style_popover.load_style(style)
        self._on_style_changed(style)
        self.toast_requested.emit(f"{i18n.tr('pop.sync_offset')}: {style.delay_sec:+.1f}s", "info")

    def flush_pending_subtitle_style(self) -> None:
        self._style_save_timer.stop()
        if self._pending_subtitle_style is not None:
            pending = self._pending_subtitle_style
            self._pending_subtitle_style = None
            self.library_service.save_subtitle_style(pending)

    def cycle_ab_loop(self) -> None:
        pos = self.engine.get_position()
        if self._ab_a is None:
            self._ab_a = pos
            self._ab_b = None
            if hasattr(self.engine, "set_ab_loop_a"):
                self.engine.set_ab_loop_a(pos)
            self.top_hud.ab_chip.setText(f"A: {theme.format_duration(pos)}")
            self.top_hud.ab_chip.setVisible(True)
        elif self._ab_b is None:
            if pos <= self._ab_a + 0.3:
                pos = self._ab_a + 1.0
            self._ab_b = pos
            if hasattr(self.engine, "set_ab_loop_b"):
                self.engine.set_ab_loop_b(pos)
            self.top_hud.ab_chip.setText(
                f"A-B: {theme.format_duration(self._ab_a)} - {theme.format_duration(pos)}"
            )
            self.top_hud.ab_chip.setVisible(True)
        else:
            self.clear_ab_loop()
            return
        self.bottom_hud.seek_slider.set_ab_loop(self._ab_a, self._ab_b)
        self.speed_popover.sync_state(self._video.playback_speed if self._video else 1.0, self._ab_a, self._ab_b)

    def clear_ab_loop(self) -> None:
        self._ab_a = None
        self._ab_b = None
        if hasattr(self.engine, "clear_ab_loop"):
            self.engine.clear_ab_loop()
        self.bottom_hud.seek_slider.set_ab_loop(None, None)
        self.top_hud.ab_chip.setVisible(False)
        self.speed_popover.sync_state(self._video.playback_speed if self._video else 1.0, None, None)

    def skip_intro(self) -> None:
        if hasattr(self.engine, "skip_intro"):
            self.engine.skip_intro(self._skip_intro_sec)
        else:
            self.engine.seek_relative(float(self._skip_intro_sec))
        self.wake_hud()

    def capture_screenshot(self) -> None:
        if self._video is None or not hasattr(self.engine, "capture_screenshot"):
            return
        screenshots_dir = getattr(config, "SCREENSHOTS_DIR", self.library_service.data_dir / "screenshots")
        screenshots_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        out_path = screenshots_dir / f"shot_{self._video.id}_{stamp}.png"
        if self.engine.capture_screenshot(out_path, include_subs=True):
            self.toast_requested.emit(out_path.name, "success")

    def prompt_bookmark(self) -> None:
        if self._video is None or not hasattr(self.library_service, "add_bookmark"):
            return
        self.wake_hud()
        self.bookmark_popover.open_at_position(self.engine.get_position(), self.top_hud.bookmark_btn)

    def _on_bookmark_submitted(self, pos_sec: float, label: str) -> None:
        if self._video is None or not hasattr(self.library_service, "add_bookmark"):
            return
        self.library_service.add_bookmark(self._video.id, pos_sec, label=label)
        self._refresh_seekbar_bookmarks()
        if self._drawer_open:
            self.info_drawer.panel.refresh_bookmarks()
        self.video_state_changed.emit(self._video.id)

    def _refresh_seekbar_bookmarks(self) -> None:
        if self._video is None or not hasattr(self.library_service, "list_bookmarks"):
            self.bottom_hud.seek_slider.set_bookmarks([])
            return
        bms = self.library_service.list_bookmarks(self._video.id)
        self.bottom_hud.seek_slider.set_bookmarks([b.position_sec for b in bms])

    def _on_sleep_selected(self, minutes: int) -> None:
        self._sleep_timer.stop()
        self._sleep_on_eof = False
        self._sleep_remaining_sec = 0
        if minutes == 0:
            self.top_hud.sleep_chip.setVisible(False)
        elif minutes == -1:
            self._sleep_on_eof = True
            self.top_hud.sleep_chip.setText(i18n.tr("pop.sleep_end"))
            self.top_hud.sleep_chip.setVisible(True)
        else:
            self._sleep_remaining_sec = minutes * 60
            self._sleep_timer.start()
            self.top_hud.sleep_chip.setText(f"{minutes}m")
            self.top_hud.sleep_chip.setVisible(True)
        self.speed_popover.close_popover()

    def _on_sleep_tick(self) -> None:
        if self._sleep_remaining_sec <= 0:
            self._sleep_timer.stop()
            return
        self._sleep_remaining_sec -= 1
        mins_left = max(1, (self._sleep_remaining_sec + 59) // 60)
        self.top_hud.sleep_chip.setText(f"{mins_left}m")
        if self._sleep_remaining_sec <= 0:
            self._sleep_timer.stop()
            self.top_hud.sleep_chip.setVisible(False)
            self.engine.pause()
            self.engine.flush_position()

    def _open_speed_popover(self) -> None:
        self._close_popovers()
        self.speed_popover.sync_state(self._video.playback_speed if self._video else 1.0, self._ab_a, self._ab_b)
        self.speed_popover.open_above(self.bottom_hud.speed_btn)

    def _open_audio_popover(self) -> None:
        self._close_popovers()
        self.audio_popover.populate(
            self._audio_tracks,
            self._video.selected_audio_track_id if self._video else None,
            self._night_mode,
        )
        self.audio_popover.open_above(self.bottom_hud.audio_btn)

    def _open_subs_popover(self) -> None:
        self._close_popovers()
        if self._video is not None:
            self._local_subs = self.library_service.list_local_subtitles(self._video.id)
        self.subs_popover.populate(
            self._embedded_subs,
            self._local_subs,
            self._video.selected_subtitle_key if self._video else "",
            getattr(self._video, "selected_secondary_subtitle_key", "") if self._video else "",
        )
        self.subs_popover.open_above(self.bottom_hud.subs_btn)

    def _open_style_popover(self) -> None:
        self._close_popovers()
        self.style_popover.load_style(self.library_service.get_subtitle_style())
        self.style_popover.open_above(self.bottom_hud.style_btn)

    def _open_drawer_from_popover(self) -> None:
        self.subs_popover.close_popover()
        self.open_info_drawer()

    def toggle_info_drawer(self) -> None:
        if self._drawer_open:
            self.close_info_drawer()
        else:
            self.open_info_drawer()

    def open_info_drawer(self) -> None:
        if self._video is None or self._drawer_open:
            return
        self._close_popovers()
        self._drawer_open = True
        self.info_drawer.panel.load_video(self._video.id)

        top_left = self.mapToGlobal(QPoint(0, 0))
        w = max(200, self.width())
        h = max(200, self.height())
        drawer_w = min(468, max(424, int(w * 0.40)))
        drawer_h = max(200, h - self.top_hud.height() - self.bottom_hud.height())
        self.info_drawer.setFixedWidth(drawer_w)
        self.info_drawer.setFixedHeight(drawer_h)

        end_x = top_left.x() + w - self.info_drawer.width()
        end_y = top_left.y() + self.top_hud.height()
        start_pos = QPoint(end_x + 36, end_y)
        end_pos = QPoint(end_x, end_y)

        self.wake_hud()
        self.info_drawer.show_animated(duration_ms=200, start_pos=start_pos, end_pos=end_pos)
        self.info_drawer.raise_()

    def close_info_drawer(self) -> None:
        if not self._drawer_open:
            return
        self._drawer_open = False
        end_pos = QPoint(self.info_drawer.x() + 36, self.info_drawer.y())
        self.info_drawer.hide_animated(duration_ms=200, end_pos=end_pos)
        self._idle_timer.start()

    def _on_drawer_subtitle_selected(self, video_id: int, key: str) -> None:
        if self._video is None or self._video.id != video_id:
            return
        self._local_subs = self.library_service.list_local_subtitles(video_id)
        sub = self._find_local_sub_by_key(key)
        self.engine.set_subtitle(key, sub)
        self._video.selected_subtitle_key = key

    def _on_drawer_subtitles_changed(self, video_id: int) -> None:
        if self._video is None or self._video.id != video_id:
            return
        self._local_subs = self.library_service.list_local_subtitles(video_id)
        self.video_state_changed.emit(video_id)

    def _on_drawer_video_updated(self, video_id: int) -> None:
        if self._video is not None and self._video.id == video_id:
            self._video = self.library_service.get_video(video_id) or self._video
            self.top_hud.title_label.setText(self._video.display_title)
            self._refresh_seekbar_bookmarks()
        self.video_state_changed.emit(video_id)

    def _maybe_start_next_countdown(self) -> None:
        if self._video is None:
            return
        nxt = (
            self.library_service.get_up_next(self._video.id)
            if hasattr(self.library_service, "get_up_next")
            else self.library_service.get_next_episode(self._video.id)
        )
        if nxt is None or not Path(nxt.file_path).exists():
            return
        self._next_candidate = nxt
        self._next_countdown = 8
        self.next_overlay.set_next_info(nxt.display_title, self._next_countdown)
        self.sync_overlays()
        self.next_overlay.show_animated(duration_ms=180)
        self.next_overlay.raise_()
        self._next_timer.start()

    def _on_next_countdown_tick(self) -> None:
        self._next_countdown -= 1
        if self._next_candidate is None:
            self._next_timer.stop()
            return
        if self._next_countdown <= 0:
            self._next_timer.stop()
            self._play_next_up()
            return
        self.next_overlay.set_next_info(self._next_candidate.display_title, self._next_countdown)

    def _play_next_up(self) -> None:
        self._next_timer.stop()
        if self.next_overlay.isVisible():
            self.next_overlay.hide()
        if self._next_candidate is not None:
            self.load_video(self._next_candidate.id)

    def _cancel_next_countdown(self) -> None:
        self._next_timer.stop()
        if self._video is not None:
            self._next_dismissed_for_vid = self._video.id
        self._next_candidate = None
        self.next_overlay.hide_animated(duration_ms=150)

    def _flush_watch_delta(self) -> None:
        if (
            self._video is not None
            and self._pending_watch_delta >= 1.0
            and hasattr(self.library_service, "record_watch_progress")
        ):
            self.library_service.record_watch_progress(
                self._video.id,
                self._last_pos_for_delta,
                self._pending_watch_delta,
            )
            self._pending_watch_delta = 0.0

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.wake_hud()
            self._click_timer.start()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self._click_timer.stop()
            self.fullscreen_requested.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)
