from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from offline_video.ui import i18n, theme
from offline_video.ui.widgets import LanguageSegmentedControl


SHORTCUTS: list[tuple[str, str, str]] = [
    ("Space", "Пауза или воспроизведение", "Play or pause"),
    ("Left / Right", "Перемотка на 10 секунд назад или вперёд", "Seek 10 seconds back or forward"),
    ("Up / Down", "Громкость на 5% выше или ниже", "Volume 5% up or down"),
    ("[ / ]", "Уменьшить или увеличить скорость", "Decrease or increase speed"),
    ("S", "Переключить дорожку субтитров", "Cycle subtitle track"),
    ("Z / X", "Сдвиг субтитров на -0.5 с или +0.5 с", "Shift subtitles by -0.5s or +0.5s"),
    ("A", "Переключить аудиодорожку", "Cycle audio track"),
    ("N", "Ночной режим звука (ровная громкость речи)", "Night mode audio (clear dialogue)"),
    ("L", "Петля отрезка A-B (A, B, сброс)", "A-B segment loop (A, B, reset)"),
    ("K", "Пропустить заставку", "Skip intro"),
    ("I", "Открыть или закрыть панель «О видео»", "Toggle Video Info drawer"),
    ("B", "Добавить закладку на текущем моменте", "Add bookmark at current time"),
    ("Ctrl+S", "Сохранить снимок кадра", "Save frame snapshot"),
    ("M", "Выключить или включить звук", "Mute or unmute"),
    ("F / Esc", "Полный экран или выход из него", "Toggle or exit fullscreen"),
    ("F2", "Переименовать выбранное видео в библиотеке", "Rename selected library item"),
]


class AboutDialog(QDialog):
    """Minimalist Kino Slate About & Keyboard Shortcuts modal."""

    def __init__(
        self,
        *,
        logo_dir: Path | None,
        reduced_motion: bool = False,
        on_reduced_motion_changed=None,
        on_language_changed=None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._on_language_changed = on_language_changed
        self.setObjectName("AboutDialog")
        self.setModal(True)
        self.setFixedWidth(530)
        self.setStyleSheet(
            f"""
            QDialog#AboutDialog {{
                background-color: {theme.BG_SURFACE};
                border: 1px solid {theme.BORDER_HAIRLINE};
            }}
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(24, 22, 24, 20)
        root.setSpacing(14)

        header = QHBoxLayout()
        header.setSpacing(14)

        logo_label = QLabel(self)
        logo_label.setFixedSize(48, 48)
        logo_label.setPixmap(theme.load_logo_pixmap(logo_dir, filename="logo.svg", size=48))
        header.addWidget(logo_label, alignment=Qt.AlignmentFlag.AlignTop)

        title_col = QVBoxLayout()
        title_col.setSpacing(3)
        name_lbl = QLabel("OfflineVideo", self)
        name_lbl.setStyleSheet(
            f"font-family: {theme.FONT_DISPLAY}; font-size: 20px; font-weight: 600; color: {theme.TEXT_PRIMARY};"
        )
        self._ver_lbl = QLabel("", self)
        self._ver_lbl.setStyleSheet(f"font-size: 12px; color: {theme.TEXT_SECONDARY};")
        self._desc_lbl = QLabel("", self)
        self._desc_lbl.setWordWrap(True)
        self._desc_lbl.setStyleSheet(f"font-size: 13px; color: {theme.TEXT_SECONDARY};")

        title_col.addWidget(name_lbl)
        title_col.addWidget(self._ver_lbl)
        title_col.addWidget(self._desc_lbl)
        header.addLayout(title_col, 1)
        root.addLayout(header)

        sep1 = QFrame(self)
        sep1.setFrameShape(QFrame.Shape.HLine)
        sep1.setStyleSheet(f"background-color: {theme.BORDER_HAIRLINE}; max-height: 1px; border: none;")
        root.addWidget(sep1)

        self._shortcuts_title = QLabel("", self)
        self._shortcuts_title.setStyleSheet(
            f"font-size: 14px; font-weight: 600; color: {theme.TEXT_PRIMARY};"
        )
        root.addWidget(self._shortcuts_title)

        grid = QGridLayout()
        grid.setHorizontalSpacing(14)
        grid.setVerticalSpacing(6)
        grid.setColumnStretch(1, 1)
        self._shortcut_labels: list[tuple[QLabel, str, str]] = []

        for row, (key_text, ru_act, en_act) in enumerate(SHORTCUTS):
            key_lbl = QLabel(key_text, self)
            key_lbl.setStyleSheet(
                f"""
                font-family: {theme.FONT_MONO};
                font-size: 12px;
                color: {theme.ACCENT_PRIMARY};
                background-color: {theme.BG_ELEVATED};
                border: 1px solid {theme.BORDER_HAIRLINE};
                border-radius: 5px;
                padding: 2px 8px;
                """
            )
            key_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

            act_lbl = QLabel("", self)
            act_lbl.setStyleSheet(f"font-size: 13px; color: {theme.TEXT_SECONDARY};")
            self._shortcut_labels.append((act_lbl, ru_act, en_act))
            grid.addWidget(key_lbl, row, 0, alignment=Qt.AlignmentFlag.AlignLeft)
            grid.addWidget(act_lbl, row, 1, alignment=Qt.AlignmentFlag.AlignVCenter)

        root.addLayout(grid)

        sep2 = QFrame(self)
        sep2.setFrameShape(QFrame.Shape.HLine)
        sep2.setStyleSheet(f"background-color: {theme.BORDER_HAIRLINE}; max-height: 1px; border: none;")
        root.addWidget(sep2)

        footer = QHBoxLayout()
        footer.setSpacing(10)

        self._motion_cb = QCheckBox("", self)
        self._motion_cb.setChecked(reduced_motion)
        if on_reduced_motion_changed is not None:
            self._motion_cb.toggled.connect(on_reduced_motion_changed)
        footer.addWidget(self._motion_cb)
        footer.addStretch(1)

        # Mirrored RU / EN switcher
        self._lang_switch = LanguageSegmentedControl(parent=self)
        self._lang_switch.language_selected.connect(self._switch_lang)
        self._ru_btn = self._lang_switch.ru_btn
        self._en_btn = self._lang_switch.en_btn
        footer.addWidget(self._lang_switch, 0, Qt.AlignmentFlag.AlignVCenter)

        self._close_btn = QPushButton("", self)
        self._close_btn.setProperty("variant", "primary")
        self._close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._close_btn.clicked.connect(self.accept)
        footer.addWidget(self._close_btn)

        root.addLayout(footer)
        self.retranslate_ui()

    def _switch_lang(self, lang: str) -> None:
        if self._on_language_changed is not None:
            self._on_language_changed(lang)
        else:
            i18n.set_lang(lang)
        self.retranslate_ui()

    def retranslate_ui(self) -> None:
        lang = i18n.get_lang()
        self.setWindowTitle(i18n.tr("about.title"))
        self._ver_lbl.setText(i18n.tr("about.version"))
        self._desc_lbl.setText(i18n.tr("about.desc"))
        self._shortcuts_title.setText(i18n.tr("about.shortcuts"))
        self._motion_cb.setText(i18n.escape_mnemonic(i18n.tr("about.reduced_motion")))
        self._close_btn.setText(i18n.escape_mnemonic(i18n.tr("about.close")))
        for lbl, ru_act, en_act in self._shortcut_labels:
            lbl.setText(en_act if lang == "en" else ru_act)
        self._lang_switch.set_active_language(lang)
