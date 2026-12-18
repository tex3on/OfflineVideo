from __future__ import annotations

import ctypes
import sys
from typing import Callable

from PySide6.QtCore import (
    QAbstractAnimation,
    QEasingCurve,
    QParallelAnimationGroup,
    QPoint,
    QPropertyAnimation,
    Qt,
)
from PySide6.QtWidgets import QGraphicsOpacityEffect, QStackedWidget, QWidget

SPI_GETCLIENTAREAANIMATION = 0x1042

_GLOBAL_REDUCED_MOTION: bool = False


def set_reduced_motion(enabled: bool) -> None:
    global _GLOBAL_REDUCED_MOTION
    _GLOBAL_REDUCED_MOTION = bool(enabled)


def system_animations_enabled() -> bool:
    """Query Windows SPI_GETCLIENTAREAANIMATION (0x1042); defaults True if unavailable."""
    if sys.platform != "win32":
        return True
    try:
        enabled = ctypes.c_int(1)
        ok = ctypes.windll.user32.SystemParametersInfoW(
            SPI_GETCLIENTAREAANIMATION,
            0,
            ctypes.byref(enabled),
            0,
        )
        if ok:
            return bool(enabled.value)
    except Exception:
        pass
    return True


def is_reduced_motion_enabled(user_reduced_motion: bool = False) -> bool:
    if _GLOBAL_REDUCED_MOTION or user_reduced_motion:
        return True
    return not system_animations_enabled()


def is_reduced_motion(library_service=None) -> bool:
    user_flag = False
    if library_service is not None and hasattr(library_service, "get_setting"):
        try:
            user_flag = bool(library_service.get_setting("reduced_motion", False))
        except Exception:
            user_flag = False
    return is_reduced_motion_enabled(user_flag)


def effective_duration(ms: int, *, reduced_motion: bool | None = None) -> int:
    if reduced_motion is True:
        return 0
    if reduced_motion is None and is_reduced_motion_enabled(False):
        return 0
    if _GLOBAL_REDUCED_MOTION:
        return 0
    return max(0, int(ms))


def spring_curve(overshoot: float = 1.07) -> QEasingCurve:
    """Tuned physical spring curve with subtle overshoot (no rubbery bounce)."""
    curve = QEasingCurve(QEasingCurve.Type.OutBack)
    curve.setOvershoot(max(0.4, float(overshoot)))
    return curve


class MotionController:
    """Shared motion timing helper honoring both user setting and OS animation preference."""

    def __init__(self, user_reduced_motion: bool = False) -> None:
        self.user_reduced_motion = bool(user_reduced_motion)

    @property
    def reduced_motion(self) -> bool:
        return is_reduced_motion_enabled(self.user_reduced_motion)

    def duration(self, ms: int) -> int:
        if self.reduced_motion:
            return 0
        return max(0, int(ms))


class AnimatedStack(QStackedWidget):
    """
    Smooth view transition container.

    Crossfades non-native views (e.g. LibraryView <-> InfoView) via QGraphicsOpacityEffect
    (220ms OutCubic) and switches immediately without QGraphicsOpacityEffect whenever
    a protected native-HWND widget (PlayerView / WA_NativeWindow) is involved.
    """

    def __init__(self, motion: MotionController | None = None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._motion = motion or MotionController()
        self._protected_widgets: set[int] = set()
        self._active_anim: QAbstractAnimation | None = None
        self._anim_target: QWidget | None = None
        self._anim_rest_pos: QPoint | None = None

    def set_motion_controller(self, motion: MotionController) -> None:
        self._motion = motion

    def mark_native_protected(self, widget: QWidget) -> None:
        """Mark a widget (e.g. PlayerView) as containing a WA_NativeWindow child."""
        self._protected_widgets.add(id(widget))

    def _is_protected(self, widget: QWidget | None) -> bool:
        if widget is None:
            return False
        if id(widget) in self._protected_widgets:
            return True
        if widget.testAttribute(Qt.WidgetAttribute.WA_NativeWindow):
            return True
        return False

    def _cleanup_active(self) -> None:
        if self._active_anim is not None:
            if self._active_anim.state() == QAbstractAnimation.State.Running:
                self._active_anim.stop()
            self._active_anim.deleteLater()
            self._active_anim = None
        if self._anim_target is not None:
            if not self._is_protected(self._anim_target):
                self._anim_target.setGraphicsEffect(None)
                if self._anim_rest_pos is not None:
                    self._anim_target.move(self._anim_rest_pos)
            self._anim_target = None
            self._anim_rest_pos = None

    def switch_to(
        self,
        target: QWidget,
        duration_ms: int = 230,
        *,
        direction: str = "auto",
    ) -> None:
        idx = self.indexOf(target)
        if idx < 0:
            return
        current = self.currentWidget()
        if current is target:
            return
        old_idx = self.indexOf(current) if current is not None else -1

        self._cleanup_active()

        eff_duration = self._motion.duration(duration_ms)
        if (
            eff_duration <= 0
            or self._is_protected(target)
            or self._is_protected(current)
            or not self.isVisible()
        ):
            self.setCurrentWidget(target)
            return

        effect = QGraphicsOpacityEffect(target)
        effect.setOpacity(0.0)
        target.setGraphicsEffect(effect)
        self.setCurrentWidget(target)

        rest_pos = self.contentsRect().topLeft()
        if direction == "push":
            offset = QPoint(12, 0)
        elif direction == "pop":
            offset = QPoint(-12, 0)
        else:
            dy = 7 if (old_idx < 0 or idx >= old_idx) else -7
            offset = QPoint(0, dy)

        start_pos = rest_pos + offset
        target.move(start_pos)

        group = QParallelAnimationGroup(self)
        op_anim = QPropertyAnimation(effect, b"opacity", group)
        op_anim.setDuration(eff_duration)
        op_anim.setStartValue(0.0)
        op_anim.setEndValue(1.0)
        op_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        group.addAnimation(op_anim)

        pos_anim = QPropertyAnimation(target, b"pos", group)
        pos_anim.setDuration(eff_duration)
        pos_anim.setStartValue(start_pos)
        pos_anim.setEndValue(rest_pos)
        pos_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        group.addAnimation(pos_anim)

        self._active_anim = group
        self._anim_target = target
        self._anim_rest_pos = rest_pos

        def _on_finished() -> None:
            if self._anim_target is target and not self._is_protected(target):
                target.setGraphicsEffect(None)
                target.move(self.contentsRect().topLeft())
            if self._active_anim is group:
                self._active_anim = None
                self._anim_target = None
                self._anim_rest_pos = None
            group.deleteLater()

        group.finished.connect(_on_finished)
        group.start()


def stop_overlay_animation(widget: QWidget) -> None:
    anim = getattr(widget, "_ov_active_anim", None)
    if anim is not None:
        try:
            if anim.state() == QAbstractAnimation.State.Running:
                anim.stop()
            anim.deleteLater()
        except RuntimeError:
            pass
        setattr(widget, "_ov_active_anim", None)


def animate_overlay_show(
    widget: QWidget,
    *,
    motion: MotionController,
    duration_ms: int = 160,
    start_pos: QPoint | None = None,
    end_pos: QPoint | None = None,
    target_opacity: float = 1.0,
    easing: QEasingCurve | QEasingCurve.Type = QEasingCurve.Type.OutCubic,
    pos_easing: QEasingCurve | QEasingCurve.Type | None = None,
    on_finished: Callable[[], None] | None = None,
) -> None:
    stop_overlay_animation(widget)
    eff_ms = motion.duration(duration_ms)

    if end_pos is not None and eff_ms <= 0:
        widget.move(end_pos)
    elif start_pos is not None and eff_ms > 0:
        widget.move(start_pos)

    if eff_ms <= 0:
        widget.setWindowOpacity(target_opacity)
        if not widget.isVisible():
            widget.show()
        if on_finished:
            on_finished()
        return

    if not widget.isVisible():
        widget.setWindowOpacity(0.0)
        widget.show()

    group = QParallelAnimationGroup(widget)
    op_anim = QPropertyAnimation(widget, b"windowOpacity", group)
    op_anim.setDuration(eff_ms)
    op_anim.setStartValue(float(widget.windowOpacity()))
    op_anim.setEndValue(float(target_opacity))
    op_anim.setEasingCurve(easing)
    group.addAnimation(op_anim)

    if start_pos is not None and end_pos is not None and start_pos != end_pos:
        pos_anim = QPropertyAnimation(widget, b"pos", group)
        pos_anim.setDuration(eff_ms)
        pos_anim.setStartValue(start_pos)
        pos_anim.setEndValue(end_pos)
        pos_anim.setEasingCurve(pos_easing if pos_easing is not None else easing)
        group.addAnimation(pos_anim)

    setattr(widget, "_ov_active_anim", group)

    def _done() -> None:
        if getattr(widget, "_ov_active_anim", None) is group:
            setattr(widget, "_ov_active_anim", None)
        group.deleteLater()
        if on_finished:
            on_finished()

    group.finished.connect(_done)
    group.start()


def animate_overlay_hide(
    widget: QWidget,
    *,
    motion: MotionController,
    duration_ms: int = 200,
    end_pos: QPoint | None = None,
    easing: QEasingCurve.Type = QEasingCurve.Type.InCubic,
    hide_on_done: bool = True,
    on_finished: Callable[[], None] | None = None,
) -> None:
    stop_overlay_animation(widget)
    eff_ms = motion.duration(duration_ms)

    if eff_ms <= 0 or not widget.isVisible():
        widget.setWindowOpacity(0.0)
        if hide_on_done and widget.isVisible():
            widget.hide()
        if on_finished:
            on_finished()
        return

    group = QParallelAnimationGroup(widget)
    op_anim = QPropertyAnimation(widget, b"windowOpacity", group)
    op_anim.setDuration(eff_ms)
    op_anim.setStartValue(float(widget.windowOpacity()))
    op_anim.setEndValue(0.0)
    op_anim.setEasingCurve(easing)
    group.addAnimation(op_anim)

    if end_pos is not None and end_pos != widget.pos():
        pos_anim = QPropertyAnimation(widget, b"pos", group)
        pos_anim.setDuration(eff_ms)
        pos_anim.setStartValue(widget.pos())
        pos_anim.setEndValue(end_pos)
        pos_anim.setEasingCurve(easing)
        group.addAnimation(pos_anim)

    setattr(widget, "_ov_active_anim", group)

    def _done() -> None:
        if getattr(widget, "_ov_active_anim", None) is group:
            setattr(widget, "_ov_active_anim", None)
        if hide_on_done:
            widget.hide()
        group.deleteLater()
        if on_finished:
            on_finished()

    group.finished.connect(_done)
    group.start()
