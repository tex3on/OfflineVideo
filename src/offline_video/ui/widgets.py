from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Callable, Iterable

from PySide6.QtCore import (
    QAbstractAnimation,
    QEasingCurve,
    QEvent,
    QPoint,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPen,
)
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from offline_video.ui import i18n, theme
from offline_video.ui.animations import (
    MotionController,
    animate_overlay_hide,
    animate_overlay_show,
    spring_curve,
    stop_overlay_animation,
)


class SvgIconButton(QPushButton):
    """Accessible button (>=36x36) with crisp monochrome SVG icon."""

    def __init__(
        self,
        icon_name: str,
        text: str = "",
        *,
        icon_size: int = 18,
        min_size: tuple[int, int] = (36, 36),
        icon_color: str = theme.TEXT_PRIMARY,
        variant: str = "ghost",
        tooltip: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(i18n.escape_mnemonic(text), parent)
        self._icon_name = icon_name
        self._icon_size = icon_size
        self._icon_color = icon_color
        self._has_tooltip = bool(tooltip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumSize(min_size[0], min_size[1])
        if variant:
            self.setProperty("variant", variant)
        if tooltip:
            self.setToolTip(tooltip)
            self.setAccessibleName(tooltip)
        elif text:
            self.setAccessibleName(text)
        self._refresh_icon()

    def setText(self, text: str) -> None:  # noqa: N802
        super().setText(i18n.escape_mnemonic(text))
        if not self._has_tooltip and text:
            self.setAccessibleName(text)

    def set_icon_name(self, icon_name: str, color: str | None = None) -> None:
        self._icon_name = icon_name
        if color is not None:
            self._icon_color = color
        self._refresh_icon()

    def set_icon_color(self, color: str) -> None:
        self._icon_color = color
        self._refresh_icon()

    def _refresh_icon(self) -> None:
        self.setIcon(theme.render_svg_icon(self._icon_name, size=self._icon_size, color=self._icon_color))
        self.setIconSize(QSize(self._icon_size, self._icon_size))


class StatusBadge(QFrame):
    """Status badge pairing a crisp SVG icon with direct text (never blinking dots)."""

    _STYLES = {
        "success": (theme.STATUS_SUCCESS, "rgba(78, 168, 116, 0.14)", "rgba(78, 168, 116, 0.40)", "check"),
        "warning": (theme.STATUS_WARNING, "rgba(217, 155, 56, 0.14)", "rgba(217, 155, 56, 0.40)", "warning"),
        "error": (theme.STATUS_ERROR, "rgba(223, 95, 90, 0.14)", "rgba(223, 95, 90, 0.40)", "error"),
        "neutral": (theme.TEXT_SECONDARY, theme.BG_ELEVATED, theme.BORDER_HAIRLINE, "info"),
    }

    def __init__(
        self,
        text: str,
        *,
        kind: str = "neutral",
        icon_name: str | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        fg, bg, border, default_icon = self._STYLES.get(kind, self._STYLES["neutral"])
        icon_key = icon_name or default_icon
        self.setStyleSheet(
            f"StatusBadge {{ background-color: {bg}; border: 1px solid {border}; border-radius: 6px; }}"
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 3, 9, 3)
        layout.setSpacing(5)

        self._icon_label = QLabel(self)
        self._icon_label.setPixmap(theme.render_svg_pixmap(theme.ICONS[icon_key], size=13, color=fg))
        self._icon_label.setFixedSize(14, 14)

        self._text_label = QLabel(text, self)
        self._text_label.setStyleSheet(f"color: {fg}; font-size: 12px; font-weight: 500;")

        layout.addWidget(self._icon_label)
        layout.addWidget(self._text_label)

    def set_status(self, text: str, kind: str = "neutral", icon_name: str | None = None) -> None:
        fg, bg, border, default_icon = self._STYLES.get(kind, self._STYLES["neutral"])
        icon_key = icon_name or default_icon
        self.setStyleSheet(
            f"StatusBadge {{ background-color: {bg}; border: 1px solid {border}; border-radius: 6px; }}"
        )
        self._icon_label.setPixmap(theme.render_svg_pixmap(theme.ICONS[icon_key], size=13, color=fg))
        self._text_label.setText(text)
        self._text_label.setStyleSheet(f"color: {fg}; font-size: 12px; font-weight: 500;")


class ElidedLabel(QLabel):
    """Single-line label that elides gracefully on resize, optionally preserving a trailing suffix (e.g. S01E04)."""

    def __init__(
        self,
        text: str = "",
        mode: Qt.TextElideMode = Qt.TextElideMode.ElideRight,
        parent: QWidget | None = None,
        *,
        preserved_suffix: str = "",
    ) -> None:
        self._elide_mode = mode
        self._prefix_text = text
        self._preserved_suffix = preserved_suffix.strip()
        self._full_text = (
            f"{self._prefix_text} {self._preserved_suffix}".strip()
            if self._preserved_suffix
            else text
        )
        self._laid_out = False
        super().__init__(self._full_text, parent)
        self.setMinimumWidth(0)
        self._sync_min_width()

    def _sync_min_width(self) -> None:
        if self._preserved_suffix:
            metrics = QFontMetrics(self.font())
            self.setMinimumWidth(metrics.horizontalAdvance(self._preserved_suffix) + 4)
        else:
            self.setMinimumWidth(0)

    def setText(self, text: str) -> None:  # noqa: N802
        self._prefix_text = text
        self._full_text = (
            f"{self._prefix_text} {self._preserved_suffix}".strip()
            if self._preserved_suffix
            else text
        )
        self._update_elided()

    def set_episode_parts(self, series_prefix: str, episode_code: str) -> None:
        self._prefix_text = series_prefix.strip()
        self._preserved_suffix = episode_code.strip()
        self._full_text = (
            f"{self._prefix_text} {self._preserved_suffix}".strip()
            if self._preserved_suffix
            else self._prefix_text
        )
        self._sync_min_width()
        self._update_elided()

    def fullText(self) -> str:
        return self._full_text

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._sync_min_width()
            self._update_elided()

    def resizeEvent(self, event) -> None:  # noqa: N802
        self._laid_out = True
        super().resizeEvent(event)
        self._update_elided()

    def _update_elided(self) -> None:
        if not self._laid_out:
            super().setText(self._full_text)
            return
        width = max(10, self.width() - 2)
        metrics = QFontMetrics(self.font())
        if self._preserved_suffix:
            if not self._prefix_text:
                super().setText(self._preserved_suffix)
                self.setToolTip("")
                return
            sep_suffix = f" {self._preserved_suffix}"
            suffix_w = metrics.horizontalAdvance(sep_suffix)
            if width <= suffix_w + 8:
                super().setText(self._preserved_suffix)
                self.setToolTip(self._full_text)
                return
            prefix_budget = width - suffix_w
            elided_prefix = metrics.elidedText(
                self._prefix_text,
                Qt.TextElideMode.ElideRight,
                prefix_budget,
            )
            super().setText(f"{elided_prefix}{sep_suffix}")
            self.setToolTip(self._full_text if elided_prefix != self._prefix_text else "")
            return
        elided = metrics.elidedText(self._full_text, self._elide_mode, width)
        super().setText(elided)
        self.setToolTip(self._full_text if elided != self._full_text else "")


class FloatingOverlayWindow(QWidget):
    """
    MainWindow-owned Win32-safe overlay (Qt.Tool | Qt.FramelessWindowHint).
    Renders cleanly above WA_NativeWindow surfaces without resizing video_surface.
    """

    def __init__(
        self,
        owner: QWidget,
        *,
        motion: MotionController | None = None,
        non_activating: bool = False,
        transparent_for_input: bool = False,
    ) -> None:
        flags = Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
        super().__init__(owner, flags)
        self._owner = owner
        self._motion = motion or MotionController()
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        if non_activating:
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        if transparent_for_input:
            self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_motion_controller(self, motion: MotionController) -> None:
        self._motion = motion

    @staticmethod
    def clamp_to_screen(anchor_global: QPoint, desired_pos: QPoint, size: QSize) -> QPoint:
        screen = QGuiApplication.screenAt(anchor_global) or QGuiApplication.primaryScreen()
        if screen is None:
            return desired_pos
        avail = screen.availableGeometry()
        max_x = max(avail.left(), avail.right() - size.width() + 1)
        max_y = max(avail.top(), avail.bottom() - size.height() + 1)
        x = max(avail.left() + 8, min(desired_pos.x(), max_x - 8))
        y = max(avail.top() + 8, min(desired_pos.y(), max_y - 8))
        return QPoint(x, y)

    def show_animated(
        self,
        *,
        duration_ms: int = 160,
        start_pos: QPoint | None = None,
        end_pos: QPoint | None = None,
        target_opacity: float = 1.0,
        pos_easing: QEasingCurve | QEasingCurve.Type | None = None,
    ) -> None:
        animate_overlay_show(
            self,
            motion=self._motion,
            duration_ms=duration_ms,
            start_pos=start_pos,
            end_pos=end_pos,
            target_opacity=target_opacity,
            pos_easing=pos_easing,
        )

    def hide_animated(
        self,
        *,
        duration_ms: int = 200,
        end_pos: QPoint | None = None,
        hide_on_done: bool = True,
    ) -> None:
        animate_overlay_hide(
            self,
            motion=self._motion,
            duration_ms=duration_ms,
            end_pos=end_pos,
            hide_on_done=hide_on_done,
        )


class FloatingPopover(FloatingOverlayWindow):
    """Interactive floating popover anchored 12px above control bar buttons."""

    closed = Signal()

    def __init__(
        self,
        owner: QWidget,
        *,
        motion: MotionController | None = None,
        width_px: int = 280,
    ) -> None:
        super().__init__(owner, motion=motion, non_activating=False)
        self.setFixedWidth(width_px)
        self.setObjectName("FloatingPopover")
        self.setStyleSheet(
            f"""
            QWidget#FloatingPopover {{
                background-color: {theme.BG_ELEVATED};
                border: 1px solid {theme.BORDER_HAIRLINE};
                border-radius: 10px;
            }}
            """
        )
        self._installed_filter = False
        self._last_origin_dx = 0

    def open_above(self, anchor_widget: QWidget) -> None:
        self.adjustSize()
        anchor_top_left = anchor_widget.mapToGlobal(QPoint(0, 0))
        anchor_center_x = anchor_top_left.x() + (anchor_widget.width() // 2)
        desired_x = anchor_center_x - (self.width() // 2)
        desired_y = anchor_top_left.y() - self.height() - 12

        # Clamp horizontally inside owner window when owner fits horizontally
        if self._owner is not None and self._owner.isVisible():
            owner_tl = self._owner.mapToGlobal(QPoint(0, 0))
            owner_w = self._owner.width()
            if owner_w >= self.width() + 16:
                min_ox = owner_tl.x() + 8
                max_ox = owner_tl.x() + owner_w - self.width() - 8
                desired_x = max(min_ox, min(desired_x, max_ox))

        end_pos = self.clamp_to_screen(anchor_top_left, QPoint(desired_x, desired_y), self.size())
        pop_center_x = end_pos.x() + (self.width() // 2)
        self._last_origin_dx = max(-24, min(24, int(round((anchor_center_x - pop_center_x) * 0.22))))
        start_pos = QPoint(end_pos.x() + self._last_origin_dx, end_pos.y() + 10)

        app = QApplication.instance()
        if app is not None and not self._installed_filter:
            app.installEventFilter(self)
            self._installed_filter = True

        self.show_animated(
            duration_ms=theme.MOTION_POPOVER_MS,
            start_pos=start_pos,
            end_pos=end_pos,
            pos_easing=spring_curve(1.06),
        )
        self.raise_()
        self.setFocus(Qt.FocusReason.PopupFocusReason)

    def close_popover(self) -> None:
        self._remove_filter()
        if self.isVisible():
            exit_pos = QPoint(self.x() + int(round(self._last_origin_dx * 0.5)), self.y() + 5)
            self.hide_animated(duration_ms=110, end_pos=exit_pos)
        self.closed.emit()

    def _remove_filter(self) -> None:
        if self._installed_filter:
            app = QApplication.instance()
            if app is not None:
                app.removeEventFilter(self)
            self._installed_filter = False

    def hideEvent(self, event) -> None:  # noqa: N802
        self._remove_filter()
        super().hideEvent(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.close_popover()
            event.accept()
            return
        super().keyPressEvent(event)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if self.isVisible() and event.type() == QEvent.Type.MouseButtonPress:
            global_pos = QCursor.pos()
            if not self.geometry().contains(global_pos):
                self.close_popover()
        return False


UNDO_TOAST_DURATION_MS = 6000


def find_undo_host(widget: QWidget | None) -> Any | None:
    """Locate the owning MainWindow (including across Qt.Tool floating overlays)."""
    cur: QWidget | None = widget
    visited: set[int] = set()
    while cur is not None and id(cur) not in visited:
        visited.add(id(cur))
        if hasattr(cur, "schedule_undoable_action"):
            return cur
        owner = getattr(cur, "_owner", None)
        if isinstance(owner, QWidget) and id(owner) not in visited:
            cur = owner
            continue
        cur = cur.parentWidget()
    return None


class ToastOverlay(FloatingOverlayWindow):
    """Non-activating bottom-left feedback toast with optional interactive Undo button."""

    def __init__(self, owner: QWidget, *, motion: MotionController | None = None) -> None:
        super().__init__(owner, motion=motion, non_activating=True, transparent_for_input=False)
        self.setObjectName("ToastOverlay")
        self.setStyleSheet(
            f"""
            QWidget#ToastOverlay {{
                background-color: rgba(24, 26, 30, 0.96);
                border: 1px solid {theme.BORDER_HAIRLINE};
                border-radius: 8px;
            }}
            """
        )
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(10)

        self._icon = QLabel(self)
        self._icon.setFixedSize(16, 16)
        self._label = QLabel("", self)
        self._label.setStyleSheet(f"color: {theme.TEXT_PRIMARY}; font-size: 13px; font-weight: 500;")
        layout.addWidget(self._icon)
        layout.addWidget(self._label)

        self._action_cb: Callable[[], None] | None = None
        self._action_btn = QPushButton("", self)
        self._action_btn.setObjectName("ToastActionBtn")
        self._action_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._action_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        # Nested corner radius: outer 8px - (1px border + 3px margin) => 5px (>= 8/2)
        self._action_btn.setStyleSheet(
            f"""
            QPushButton#ToastActionBtn {{
                background-color: rgba(226, 168, 75, 0.14);
                color: {theme.ACCENT_PRIMARY};
                border: 1px solid rgba(226, 168, 75, 0.42);
                border-radius: 5px;
                padding: 3px 10px;
                min-height: 22px;
                font-size: 12px;
                font-weight: 600;
            }}
            QPushButton#ToastActionBtn:hover {{
                background-color: rgba(226, 168, 75, 0.24);
                border-color: {theme.ACCENT_PRIMARY};
            }}
            QPushButton#ToastActionBtn:pressed {{
                background-color: rgba(226, 168, 75, 0.32);
            }}
            """
        )
        self._action_btn.setVisible(False)
        self._action_btn.clicked.connect(self.trigger_action)
        layout.addWidget(self._action_btn)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._on_timeout)
        self._bottom_offset = 24

    @property
    def action_button(self) -> QPushButton:
        return self._action_btn

    def has_active_action(self) -> bool:
        return self._action_cb is not None and self._action_btn.isVisible()

    def trigger_action(self) -> bool:
        cb = self._action_cb
        if cb is None:
            return False
        self._action_cb = None
        self._timer.stop()
        self.hide_animated(duration_ms=140)
        cb()
        return True

    def show_message(
        self,
        text: str,
        *,
        kind: str = "success",
        bottom_offset: int = 24,
        duration_ms: int = 2200,
        action_text: str = "",
        on_action: Callable[[], None] | None = None,
    ) -> None:
        color = {
            "success": theme.STATUS_SUCCESS,
            "warning": theme.STATUS_WARNING,
            "error": theme.STATUS_ERROR,
            "info": theme.ACCENT_PRIMARY,
        }.get(kind, theme.STATUS_SUCCESS)
        icon_name = {
            "success": "check",
            "warning": "warning",
            "error": "error",
            "info": "info",
        }.get(kind, "check")

        self._bottom_offset = bottom_offset
        self._icon.setPixmap(theme.render_svg_pixmap(theme.ICONS[icon_name], size=15, color=color))
        self._label.setText(text)
        if on_action is not None and action_text:
            self._action_cb = on_action
            self._action_btn.setText(i18n.escape_mnemonic(action_text))
            self._action_btn.setVisible(True)
        else:
            self._action_cb = None
            self._action_btn.setVisible(False)
        self.adjustSize()
        self.sync_position()
        self.show_animated(duration_ms=180)
        self.raise_()
        self._timer.start(max(600, duration_ms))

    def sync_position(self) -> None:
        if self._owner is None or not self._owner.isVisible():
            return
        owner_top_left = self._owner.mapToGlobal(QPoint(0, 0))
        left_offset = 20
        nav = self._owner.findChild(QWidget, "LeftNavRail")
        if nav is not None and nav.isVisible():
            left_offset = nav.width() + 25
        desired_x = owner_top_left.x() + left_offset
        desired_y = owner_top_left.y() + self._owner.height() - self.height() - self._bottom_offset
        pos = self.clamp_to_screen(owner_top_left, QPoint(desired_x, desired_y), self.size())
        self.move(pos)

    def _on_timeout(self) -> None:
        self._action_cb = None
        self.hide_animated(duration_ms=220)

    def hide_immediately(self) -> None:
        self._timer.stop()
        self._action_cb = None
        stop_overlay_animation(self)
        self.hide()


class _SeekHoverPill(FloatingOverlayWindow):
    def __init__(self, owner: QWidget) -> None:
        super().__init__(owner, non_activating=True, transparent_for_input=True)
        self.setObjectName("SeekHoverPill")
        self._tilt_deg: float = 0.0
        self._text: str = "00:00"
        self.setFixedSize(64, 24)
        self.setStyleSheet("QWidget#SeekHoverPill { background: transparent; border: none; }")

    def show_time(self, text: str, global_anchor: QPoint, tilt_deg: float = 0.0) -> None:
        self._text = text
        self._tilt_deg = max(-14.0, min(14.0, float(tilt_deg)))
        fm = QFontMetrics(self.font())
        w = max(56, fm.horizontalAdvance(text) + 20)
        if self.width() != w:
            self.setFixedSize(w, 26)
        lag_px = int(round(self._tilt_deg * 0.35))
        desired = QPoint(global_anchor.x() - self.width() // 2 + lag_px, global_anchor.y() - self.height() - 8)
        self.move(self.clamp_to_screen(global_anchor, desired, self.size()))
        if not self.isVisible():
            self.setWindowOpacity(1.0)
            self.show()
        self.update()
        self.raise_()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        w, h = float(self.width()), float(self.height())
        painter.translate(w / 2.0, h)
        if abs(self._tilt_deg) > 0.15:
            painter.shear(self._tilt_deg * -0.012, 0.0)
        painter.translate(-w / 2.0, -h)

        box = QRectF(2.0, 1.5, w - 4.0, h - 3.0)
        painter.setBrush(QColor(theme.BG_ELEVATED))
        painter.setPen(QPen(QColor(theme.BORDER_HOVER), 1.0))
        painter.drawRoundedRect(box, 5.0, 5.0)

        font = QFont(self.font())
        font.setPixelSize(12)
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(theme.TEXT_PRIMARY))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, self._text)
        painter.end()


class SeekSlider(QWidget):
    """
    Custom-painted cinema seekbar:
    - 4px track thickening to 6px on hover
    - Amber (#E2A84B) fill and thumb
    - Optional bookmark tick markers along the timeline
    - Hover timestamp preview pill
    """

    seek_requested = Signal(float)
    scrub_started = Signal()
    scrub_finished = Signal(float)

    def __init__(self, owner_window: QWidget | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._duration: float = 0.0
        self._position: float = 0.0
        self._bookmarks: list[float] = []
        self._ab_a: float | None = None
        self._ab_b: float | None = None
        self._hovered: bool = False
        self._dragging: bool = False
        self._drag_pos_sec: float = 0.0
        self._hover_t: float = 0.0
        self._tilt_deg: float = 0.0
        self._last_hover_x: float | None = None
        self._last_hover_ts: float = 0.0
        self._hover_pill: _SeekHoverPill | None = (
            _SeekHoverPill(owner_window) if owner_window is not None else None
        )
        self._anim_timer = QTimer(self)
        self._anim_timer.setInterval(16)
        self._anim_timer.timeout.connect(self._tick_visual_spring)
        self.setFixedHeight(22)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def _tick_visual_spring(self) -> None:
        target_t = 1.0 if (self._hovered or self._dragging) else 0.0
        self._hover_t += (target_t - self._hover_t) * 0.34
        self._tilt_deg *= 0.78
        if abs(target_t - self._hover_t) < 0.015 and abs(self._tilt_deg) < 0.15:
            self._hover_t = target_t
            self._tilt_deg = 0.0
            self._anim_timer.stop()
        if self._hover_pill is not None and self._hover_pill.isVisible() and self._last_hover_x is not None:
            pad = 7.0
            clamped_x = max(pad, min(self.width() - pad, self._last_hover_x))
            sec = self._x_to_seconds(clamped_x)
            global_pt = self.mapToGlobal(QPoint(int(round(clamped_x)), 0))
            self._hover_pill.show_time(theme.format_duration(sec), global_pt, self._tilt_deg)
        self.update()

    def set_duration(self, duration_sec: float) -> None:
        self._duration = max(0.0, float(duration_sec))
        self.update()

    def set_position(self, pos_sec: float) -> None:
        if not self._dragging:
            self._position = max(0.0, float(pos_sec))
            self.update()

    def set_bookmarks(self, timestamps_sec: Iterable[float]) -> None:
        self._bookmarks = sorted(max(0.0, float(t)) for t in timestamps_sec)
        self.update()

    def set_ab_loop(self, a_sec: float | None, b_sec: float | None) -> None:
        self._ab_a = float(a_sec) if a_sec is not None else None
        self._ab_b = float(b_sec) if b_sec is not None else None
        self.update()

    def hide_preview(self) -> None:
        if self._hover_pill is not None and self._hover_pill.isVisible():
            self._hover_pill.hide()

    def _x_to_seconds(self, x: float) -> float:
        pad = 7.0
        usable = max(1.0, self.width() - pad * 2.0)
        ratio = max(0.0, min(1.0, (x - pad) / usable))
        return ratio * self._duration

    def enterEvent(self, event) -> None:  # noqa: N802
        self._hovered = True
        if not self._anim_timer.isActive():
            self._anim_timer.start()
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802
        self._hovered = False
        self._last_hover_x = None
        self.hide_preview()
        if not self._anim_timer.isActive():
            self._anim_timer.start()
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._duration > 0.0:
            self._dragging = True
            self._drag_pos_sec = self._x_to_seconds(event.position().x())
            self.scrub_started.emit()
            self._update_hover_pill(event.position().x())
            self.update()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._duration > 0.0:
            self._update_hover_pill(event.position().x())
        if self._dragging and self._duration > 0.0:
            self._drag_pos_sec = self._x_to_seconds(event.position().x())
            self.seek_requested.emit(self._drag_pos_sec)
            self.update()
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self._dragging:
            self._dragging = False
            target = self._x_to_seconds(event.position().x())
            self._position = target
            self.seek_requested.emit(target)
            self.scrub_finished.emit(target)
            self.update()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _update_hover_pill(self, local_x: float) -> None:
        if self._hover_pill is None or self._duration <= 0.0:
            return
        now = time.perf_counter()
        if self._last_hover_x is not None and self._last_hover_ts > 0.0:
            dt_ms = max(4.0, (now - self._last_hover_ts) * 1000.0)
            vel = (local_x - self._last_hover_x) / dt_ms
            inst_tilt = max(-14.0, min(14.0, -vel * 18.0))
            self._tilt_deg = self._tilt_deg * 0.55 + inst_tilt * 0.45
            if not self._anim_timer.isActive():
                self._anim_timer.start()
        self._last_hover_x = local_x
        self._last_hover_ts = now
        pad = 7.0
        clamped_x = max(pad, min(self.width() - pad, local_x))
        sec = self._x_to_seconds(clamped_x)
        global_pt = self.mapToGlobal(QPoint(int(round(clamped_x)), 0))
        self._hover_pill.show_time(theme.format_duration(sec), global_pt, self._tilt_deg)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        pad = 7.0
        track_w = max(1.0, self.width() - pad * 2.0)
        t_vis = self._hover_t if self._anim_timer.isActive() else (1.0 if (self._hovered or self._dragging) else 0.0)
        track_h = 4.0 + 2.4 * t_vis
        track_y = (self.height() - track_h) / 2.0

        # Background track
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.BORDER_HAIRLINE))
        painter.drawRoundedRect(QRectF(pad, track_y, track_w, track_h), track_h / 2.0, track_h / 2.0)

        active_pos = self._drag_pos_sec if self._dragging else self._position
        ratio = max(0.0, min(1.0, active_pos / self._duration)) if self._duration > 0.0 else 0.0
        fill_w = track_w * ratio

        if fill_w > 0.0:
            painter.setBrush(QColor(theme.ACCENT_PRIMARY))
            painter.drawRoundedRect(QRectF(pad, track_y, fill_w, track_h), track_h / 2.0, track_h / 2.0)

        # A-B loop range highlight
        if self._duration > 0.0 and self._ab_a is not None:
            a_ratio = max(0.0, min(1.0, self._ab_a / self._duration))
            ax = pad + track_w * a_ratio
            if self._ab_b is not None and self._ab_b > self._ab_a:
                b_ratio = max(0.0, min(1.0, self._ab_b / self._duration))
                bx = pad + track_w * b_ratio
                painter.setBrush(QColor(236, 186, 104, 130))
                painter.drawRect(QRectF(ax, track_y - 1.5, max(2.0, bx - ax), track_h + 3.0))
                painter.setBrush(QColor(theme.ACCENT_HOVER))
                painter.drawRect(QRectF(bx - 1.5, track_y - 3.0, 3.0, track_h + 6.0))
            painter.setBrush(QColor(theme.ACCENT_HOVER))
            painter.drawRect(QRectF(ax - 1.5, track_y - 3.0, 3.0, track_h + 6.0))

        # Bookmark ticks on timeline
        if self._duration > 0.0 and self._bookmarks:
            painter.setBrush(QColor(theme.TEXT_PRIMARY))
            for ts in self._bookmarks:
                bm_ratio = max(0.0, min(1.0, ts / self._duration))
                bx = pad + track_w * bm_ratio - 1.0
                painter.drawRect(QRectF(bx, track_y - 2.0, 2.0, track_h + 4.0))

        # Thumb
        if self._hovered or self._dragging or t_vis > 0.02 or ratio > 0.0:
            cx = pad + fill_w
            cy = self.height() / 2.0
            radius = 4.5 + 2.3 * t_vis
            painter.setBrush(QColor(theme.TEXT_PRIMARY))
            painter.setPen(QPen(QColor(theme.ACCENT_PRIMARY), 2.0))
            painter.drawEllipse(QRectF(cx - radius, cy - radius, radius * 2.0, radius * 2.0))

        painter.end()


class EmptyStateWidget(QWidget):
    """Calm, direct empty state with monochrome Suspended Frame logo and clear CTA."""

    action_triggered = Signal()

    def __init__(
        self,
        *,
        logo_dir: Path | None,
        title: str,
        subtitle: str = "",
        action_text: str = "",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 44, 24, 44)
        outer.setSpacing(0)

        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.addStretch(1)

        self._box = QWidget(self)
        self._box.setMaximumWidth(540)
        self._box.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        layout = QVBoxLayout(self._box)
        layout.setContentsMargins(8, 0, 8, 0)
        layout.setSpacing(12)

        logo_label = QLabel(self._box)
        logo_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo_label.setPixmap(
            theme.load_logo_pixmap(
                logo_dir,
                filename="logo-mono.svg",
                size=48,
                color=theme.TEXT_MUTED,
            )
        )
        layout.addWidget(logo_label, 0, Qt.AlignmentFlag.AlignHCenter)

        self._title = QLabel(title, self._box)
        self._title.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self._title.setWordWrap(True)
        self._title.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self._title.setStyleSheet(
            f"font-family: {theme.FONT_DISPLAY}; font-size: 18px; font-weight: 600; color: {theme.TEXT_PRIMARY};"
        )
        layout.addWidget(self._title)

        self._subtitle = QLabel(subtitle, self._box)
        self._subtitle.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
        self._subtitle.setWordWrap(True)
        self._subtitle.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        self._subtitle.setStyleSheet(f"font-size: 13px; color: {theme.TEXT_SECONDARY};")
        self._subtitle.setVisible(bool(subtitle))
        layout.addWidget(self._subtitle)

        self._cta: QPushButton | None = None
        if action_text:
            self._cta = QPushButton(i18n.escape_mnemonic(action_text), self._box)
            self._cta.setProperty("variant", "primary")
            self._cta.setCursor(Qt.CursorShape.PointingHandCursor)
            self._cta.setIcon(theme.render_svg_icon("plus", size=16, color=theme.ON_ACCENT))
            self._cta.clicked.connect(self.action_triggered.emit)
            layout.addWidget(self._cta, 0, Qt.AlignmentFlag.AlignHCenter)

        row.addWidget(self._box, 1)
        row.addStretch(1)
        outer.addLayout(row)
        self._sync_text_heights()

    def _sync_text_heights(self) -> None:
        avail_w = self._box.width() - 16
        if avail_w < 180:
            avail_w = min(520, max(240, self.width() - 64))
        for lbl in (self._title, self._subtitle):
            txt = lbl.text().strip()
            if not txt:
                lbl.setMinimumHeight(0)
                continue
            fm = QFontMetrics(lbl.font())
            rect = fm.boundingRect(
                QRect(0, 0, max(180, avail_w - 8), 2000),
                int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignHCenter),
                txt,
            )
            lbl.setMinimumHeight(rect.height() + 6)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._sync_text_heights()

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._sync_text_heights()

    def set_text(self, title: str, subtitle: str = "") -> None:
        self._title.setText(title)
        self._subtitle.setText(subtitle)
        self._subtitle.setVisible(bool(subtitle))
        self._sync_text_heights()


class HairlineDivider(QFrame):
    """Crisp 1px #2A2E35 structural hairline divider."""

    def __init__(self, vertical: bool = False, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        if vertical:
            self.setFrameShape(QFrame.Shape.VLine)
            self.setFixedWidth(1)
            self.setStyleSheet(f"background-color: {theme.BORDER_HAIRLINE}; border: none;")
        else:
            self.setFrameShape(QFrame.Shape.HLine)
            self.setFixedHeight(1)
            self.setStyleSheet(f"background-color: {theme.BORDER_HAIRLINE}; border: none;")


class StarRatingWidget(QWidget):
    """Personal 1-5 star hairline rating control (click active star again to clear)."""

    rating_changed = Signal(object)  # int | None

    def __init__(self, initial_rating: int | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._rating: int | None = initial_rating
        self._hover_idx: int = 0
        self._buttons: list[QPushButton] = []

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        for idx in range(1, 6):
            btn = QPushButton(self)
            btn.setFlat(True)
            btn.setFixedSize(26, 26)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setToolTip(f"Оценка {idx} из 5")
            btn.setAccessibleName(f"Оценка {idx} из 5")
            btn.setStyleSheet(
                "QPushButton { background: transparent; border: none; padding: 2px; border-radius: 5px; }"
                f"QPushButton:hover {{ background: {theme.BG_ELEVATED}; }}"
            )
            btn.clicked.connect(lambda _=False, val=idx: self._on_clicked(val))
            btn.installEventFilter(self)
            self._buttons.append(btn)
            layout.addWidget(btn)

        self._value_label = QLabel("", self)
        self._value_label.setStyleSheet(
            f"font-family: {theme.FONT_MONO}; font-size: 12px; color: {theme.TEXT_SECONDARY}; margin-left: 4px;"
        )
        layout.addWidget(self._value_label)
        layout.addStretch(1)
        self._refresh()

    def set_rating(self, rating: int | None) -> None:
        self._rating = rating if rating in (1, 2, 3, 4, 5) else None
        self._refresh()

    def rating(self) -> int | None:
        return self._rating

    def _on_clicked(self, val: int) -> None:
        new_val = None if self._rating == val else val
        self._rating = new_val
        self._refresh()
        self.rating_changed.emit(new_val)

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if watched in self._buttons:
            idx = self._buttons.index(watched) + 1
            if event.type() == QEvent.Type.Enter:
                self._hover_idx = idx
                self._refresh()
            elif event.type() == QEvent.Type.Leave:
                self._hover_idx = 0
                self._refresh()
        return super().eventFilter(watched, event)

    def _refresh(self) -> None:
        effective = self._hover_idx if self._hover_idx > 0 else (self._rating or 0)
        for idx, btn in enumerate(self._buttons, start=1):
            filled = idx <= effective
            icon_name = "star_filled" if filled else "star"
            color = theme.ACCENT_PRIMARY if filled else theme.TEXT_MUTED
            btn.setIcon(theme.render_svg_icon(icon_name, size=16, color=color))
            btn.setIconSize(QSize(16, 16))
            tip = i18n.tr("info.star_tip", idx=idx)
            btn.setToolTip(tip)
            btn.setAccessibleName(tip)
        self._value_label.setText(f"{self._rating}/5" if self._rating else i18n.tr("info.no_rating"))


class _NavGlidePill(QWidget):
    """Single shared active-tab indicator that glides and resizes across nav items."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.hide()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        box = QRectF(0.5, 0.5, max(1.0, self.width() - 1.0), max(1.0, self.height() - 1.0))
        painter.setBrush(QColor(theme.BG_ELEVATED))
        painter.setPen(QPen(QColor(theme.BORDER_HAIRLINE), 1.0))
        painter.drawRoundedRect(box, 6.0, 6.0)

        pill_h = 16.0
        pill_y = (self.height() - pill_h) / 2.0
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.ACCENT_PRIMARY))
        painter.drawRoundedRect(QRectF(3.0, pill_y, 3.0, pill_h), 1.5, 1.5)
        painter.end()


class NavRailFrame(QFrame):
    """Left navigation rail hosting a single spring-gliding active pill (Tap pill glide)."""

    def __init__(
        self,
        motion: MotionController | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._motion = motion or MotionController()
        self._pill = _NavGlidePill(self)
        self._pill.lower()
        self._active_btn: NavRailButton | None = None
        self._anim: QPropertyAnimation | None = None

    def set_active_button(self, button: NavRailButton | None, *, animate: bool = True) -> None:
        prev = self._active_btn
        self._active_btn = button
        if button is None:
            if self._anim is not None and self._anim.state() == QAbstractAnimation.State.Running:
                self._anim.stop()
            self._pill.hide()
            return

        target_rect = button.geometry()
        if target_rect.width() <= 4 or target_rect.height() <= 4:
            QTimer.singleShot(0, lambda: self.sync_pill(animate=False))
            return

        eff_ms = self._motion.duration(theme.MOTION_PILL_MS) if animate else 0
        if not self._pill.isVisible() or prev is None or prev is button or eff_ms <= 0 or not self.isVisible():
            if self._anim is not None and self._anim.state() == QAbstractAnimation.State.Running:
                self._anim.stop()
            self._pill.setGeometry(target_rect)
            self._pill.show()
            self._pill.lower()
            return

        start_rect = self._pill.geometry()
        if self._anim is not None and self._anim.state() == QAbstractAnimation.State.Running:
            self._anim.stop()
        anim = QPropertyAnimation(self._pill, b"geometry", self)
        anim.setDuration(eff_ms)
        anim.setStartValue(start_rect)
        anim.setEndValue(target_rect)
        anim.setEasingCurve(spring_curve(1.06))
        self._anim = anim
        self._pill.show()
        self._pill.lower()
        anim.start()

    def sync_pill(self, *, animate: bool = False) -> None:
        if self._active_btn is not None:
            self.set_active_button(self._active_btn, animate=animate)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        if self._active_btn is not None and (
            self._anim is None or self._anim.state() != QAbstractAnimation.State.Running
        ):
            self._pill.setGeometry(self._active_btn.geometry())
            self._pill.lower()

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        QTimer.singleShot(0, lambda: self.sync_pill(animate=False))


class NavRailButton(QPushButton):
    """Left navigation rail item with 3px rounded amber active bar and crisp monochrome SVG."""

    def __init__(
        self,
        icon_name: str,
        label: str,
        *,
        shared_pill: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(i18n.escape_mnemonic(label), parent)
        self._icon_name = icon_name
        self._active = False
        self._shared_pill = bool(shared_pill)
        self.setAccessibleName(label)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setCheckable(True)
        self.setMinimumHeight(36)
        self.setIconSize(QSize(17, 17))
        self._apply_style()

    def setText(self, text: str) -> None:  # noqa: N802
        super().setText(i18n.escape_mnemonic(text))
        self.setAccessibleName(text)

    def set_active(self, active: bool) -> None:
        self._active = bool(active)
        self.setChecked(self._active)
        self._apply_style()
        self.update()

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802
        super().paintEvent(event)
        if self._active and not self._shared_pill:
            painter = QPainter(self)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(theme.ACCENT_PRIMARY))
            pill_h = 16.0
            pill_y = (self.height() - pill_h) / 2.0
            painter.drawRoundedRect(QRectF(3.0, pill_y, 3.0, pill_h), 1.5, 1.5)
            painter.end()

    def _apply_style(self) -> None:
        color = theme.ACCENT_PRIMARY if self._active else theme.TEXT_SECONDARY
        self.setIcon(theme.render_svg_icon(self._icon_name, size=17, color=color))
        if self._active:
            bg = "transparent" if self._shared_pill else theme.BG_ELEVATED
            border = "1px solid transparent" if self._shared_pill else f"1px solid {theme.BORDER_HAIRLINE}"
            self.setStyleSheet(
                f"""
                NavRailButton {{
                    background-color: {bg};
                    color: {theme.TEXT_PRIMARY};
                    border: {border};
                    border-radius: 6px;
                    text-align: left;
                    padding: 7px 12px 7px 12px;
                    font-size: 13px;
                    font-weight: 600;
                }}
                NavRailButton:pressed {{
                    padding: 8px 12px 6px 12px;
                }}
                """
            )
        else:
            self.setStyleSheet(
                f"""
                NavRailButton {{
                    background-color: transparent;
                    color: {theme.TEXT_SECONDARY};
                    border: 1px solid transparent;
                    border-radius: 6px;
                    text-align: left;
                    padding: 7px 12px 7px 12px;
                    font-size: 13px;
                    font-weight: 500;
                }}
                NavRailButton:hover {{
                    background-color: rgba(32, 35, 41, 0.65);
                    color: {theme.TEXT_PRIMARY};
                }}
                NavRailButton:pressed {{
                    padding: 8px 12px 6px 12px;
                }}
                """
            )


class CompactStepper(QFrame):
    """Sleek recessed capsule stepper (- | value | +) replacing native QSpinBox double-rectangles."""

    valueChanged = Signal(int)

    def __init__(
        self,
        *,
        min_val: int = 0,
        max_val: int = 999,
        prefix: str = "",
        fixed_width: int = 96,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("CompactStepper")
        self._base_width = int(fixed_width)
        self.setFixedSize(self._base_width, 32)
        self._focused = False

        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(0)

        self.minus_btn = QPushButton(self)
        self.minus_btn.setFixedSize(22, 26)
        self.minus_btn.setAutoRepeat(True)
        self.minus_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.minus_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.minus_btn.setIconSize(QSize(11, 11))
        self.minus_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; border-radius: 5px; padding: 0px; min-height: 0px; }}"
            f"QPushButton:hover:enabled {{ background-color: {theme.BG_ELEVATED_HOVER}; }}"
        )

        self._spin = QSpinBox(self)
        self._spin.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        self._spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._spin.setRange(min_val, max_val)
        if prefix:
            self._spin.setPrefix(prefix)
        self._spin.setMinimumWidth(0)
        self._spin.setStyleSheet(
            f"QSpinBox {{ background: transparent; border: none; padding: 0px 1px; min-height: 0px; "
            f"font-size: 13px; font-weight: 600; color: {theme.TEXT_PRIMARY}; }}"
        )
        self._spin.installEventFilter(self)

        self.plus_btn = QPushButton(self)
        self.plus_btn.setFixedSize(22, 26)
        self.plus_btn.setAutoRepeat(True)
        self.plus_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.plus_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.plus_btn.setIconSize(QSize(11, 11))
        self.plus_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; border: none; border-radius: 5px; padding: 0px; min-height: 0px; }}"
            f"QPushButton:hover:enabled {{ background-color: {theme.BG_ELEVATED_HOVER}; }}"
        )

        self.minus_btn.clicked.connect(self._spin.stepDown)
        self.plus_btn.clicked.connect(self._spin.stepUp)
        self._spin.valueChanged.connect(self._on_val_changed)

        lay.addWidget(self.minus_btn)
        lay.addWidget(self._spin, 1)
        lay.addWidget(self.plus_btn)

        self._apply_frame_style()
        self._refresh_buttons()
        self._sync_width()

    def _sync_width(self) -> None:
        fm = QFontMetrics(self._spin.font())
        max_digits = max(abs(self._spin.maximum()), abs(self._spin.minimum()), 99)
        sample = f"{self._spin.prefix()}{max_digits}"
        needed = fm.horizontalAdvance(sample) + 58
        self.setFixedWidth(max(self._base_width, needed))

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._sync_width()

    @property
    def spinbox(self) -> QSpinBox:
        return self._spin

    def value(self) -> int:
        return self._spin.value()

    def setValue(self, val: int) -> None:  # noqa: N802
        self._spin.setValue(int(val))

    def setRange(self, lo: int, hi: int) -> None:  # noqa: N802
        self._spin.setRange(int(lo), int(hi))
        self._refresh_buttons()
        self._sync_width()

    def minimum(self) -> int:
        return self._spin.minimum()

    def maximum(self) -> int:
        return self._spin.maximum()

    def setPrefix(self, prefix: str) -> None:  # noqa: N802
        self._spin.setPrefix(prefix)
        self._sync_width()

    def prefix(self) -> str:
        return self._spin.prefix()

    def setFocus(self, reason: Qt.FocusReason = Qt.FocusReason.OtherFocusReason) -> None:  # noqa: N802
        self._spin.setFocus(reason)

    def blockSignals(self, block: bool) -> bool:  # noqa: N802
        prev = super().blockSignals(block)
        self._spin.blockSignals(block)
        return prev

    def eventFilter(self, watched, event) -> bool:  # noqa: N802
        if watched is self._spin:
            if event.type() == QEvent.Type.FocusIn:
                self._focused = True
                self._apply_frame_style()
            elif event.type() == QEvent.Type.FocusOut:
                self._focused = False
                self._apply_frame_style()
        return super().eventFilter(watched, event)

    def _apply_frame_style(self) -> None:
        if self._focused:
            border = f"2px solid {theme.BORDER_FOCUS}"
        else:
            border = f"1px solid {theme.BORDER_HAIRLINE}"
        self.setStyleSheet(
            f"CompactStepper#CompactStepper {{ background-color: {theme.BG_ELEVATED}; border: {border}; border-radius: 7px; }}"
        )

    def _refresh_buttons(self) -> None:
        val = self._spin.value()
        can_down = val > self._spin.minimum()
        can_up = val < self._spin.maximum()
        self.minus_btn.setEnabled(can_down)
        self.plus_btn.setEnabled(can_up)
        self.minus_btn.setIcon(
            theme.render_svg_icon("minus", size=11, color=theme.TEXT_SECONDARY if can_down else theme.TEXT_MUTED)
        )
        self.plus_btn.setIcon(
            theme.render_svg_icon("plus", size=11, color=theme.TEXT_SECONDARY if can_up else theme.TEXT_MUTED)
        )

    def _on_val_changed(self, val: int) -> None:
        self._refresh_buttons()
        self.valueChanged.emit(val)


class LanguageSegmentedControl(QFrame):
    """Compact recessed RU | EN segmented pill switcher with gliding active capsule."""

    language_selected = Signal(str)

    def __init__(
        self,
        motion: MotionController | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._motion = motion or MotionController()
        self._anim: QPropertyAnimation | None = None
        self._active_code: str = ""
        self.setObjectName("LanguageSegmentedControl")
        self.setFixedSize(78, 28)
        self.setStyleSheet(
            f"""
            QFrame#LanguageSegmentedControl {{
                background-color: {theme.BG_CANVAS};
                border: 1px solid {theme.BORDER_HAIRLINE};
                border-radius: 7px;
            }}
            """
        )

        self._pill = QFrame(self)
        self._pill.setObjectName("LangGlidePill")
        self._pill.setFixedSize(35, 22)
        self._pill.move(3, 3)
        self._pill.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self._pill.setStyleSheet(
            f"""
            QFrame#LangGlidePill {{
                background-color: {theme.BG_ELEVATED_HOVER};
                border: 1px solid {theme.BORDER_HOVER};
                border-radius: 5px;
            }}
            """
        )

        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(2)

        self.ru_btn = QPushButton("RU", self)
        self.ru_btn.setFixedSize(35, 22)
        self.ru_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.ru_btn.clicked.connect(lambda: self.language_selected.emit("ru"))

        self.en_btn = QPushButton("EN", self)
        self.en_btn.setFixedSize(35, 22)
        self.en_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.en_btn.clicked.connect(lambda: self.language_selected.emit("en"))

        lay.addWidget(self.ru_btn)
        lay.addWidget(self.en_btn)
        self._pill.lower()
        self.set_active_language(i18n.get_lang(), animate=False)

    def set_active_language(self, lang: str, *, animate: bool = True) -> None:
        norm = "en" if (lang or "").strip().lower() == "en" else "ru"
        changed = bool(self._active_code) and (self._active_code != norm)
        self._active_code = norm
        target_x = 3 if norm == "ru" else 40
        target_pos = QPoint(target_x, 3)

        eff_ms = self._motion.duration(180) if (animate and changed and self.isVisible()) else 0
        if self._anim is not None and self._anim.state() == QAbstractAnimation.State.Running:
            self._anim.stop()
        if eff_ms > 0:
            anim = QPropertyAnimation(self._pill, b"pos", self)
            anim.setDuration(eff_ms)
            anim.setStartValue(self._pill.pos())
            anim.setEndValue(target_pos)
            anim.setEasingCurve(spring_curve(1.08))
            self._anim = anim
            anim.start()
        else:
            self._pill.move(target_pos)

        for code, btn in (("ru", self.ru_btn), ("en", self.en_btn)):
            active = code == norm
            btn.setProperty("active", "true" if active else "false")
            fg = theme.TEXT_PRIMARY if active else theme.TEXT_MUTED
            weight = 600 if active else 500
            hover_bg = "transparent" if active else "rgba(38, 42, 49, 0.45)"
            btn.setStyleSheet(
                f"""
                QPushButton {{
                    background-color: transparent;
                    color: {fg};
                    border: 1px solid transparent;
                    border-radius: 5px;
                    min-height: 0px;
                    padding: 0px;
                    font-size: 11px;
                    font-weight: {weight};
                }}
                QPushButton:hover {{
                    color: {theme.TEXT_PRIMARY};
                    background-color: {hover_bg};
                }}
                """
            )

