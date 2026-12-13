"""Deterministic brand asset generator: docs/banner.png (1280x640) and assets/logo/app_icon.icns."""

from __future__ import annotations

import os
from pathlib import Path
import sys

os.environ.pop("QT_QPA_PLATFORM", None)

from PIL import Image
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtSvg import QSvgRenderer

ROOT_DIR = Path(__file__).resolve().parents[1]
LOGO_DIR = ROOT_DIR / "assets" / "logo"
DOCS_DIR = ROOT_DIR / "docs"


def generate_icns() -> Path:
    icns_out = LOGO_DIR / "app_icon.icns"
    png_src = LOGO_DIR / "app_icon.png"
    svg_src = LOGO_DIR / "logo.svg"

    if svg_src.exists():
        img_qt = QImage(1024, 1024, QImage.Format.Format_ARGB32_Premultiplied)
        img_qt.fill(Qt.GlobalColor.transparent)
        painter = QPainter(img_qt)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

        bg_path = QPainterPath()
        bg_path.addRoundedRect(QRectF(72, 72, 880, 880), 200, 200)
        grad = QLinearGradient(72, 72, 72, 952)
        grad.setColorAt(0.0, QColor("#202329"))
        grad.setColorAt(1.0, QColor("#131519"))
        painter.fillPath(bg_path, grad)
        pen = QPen(QColor("#2E333C"))
        pen.setWidthF(4.0)
        painter.setPen(pen)
        painter.drawPath(bg_path)

        renderer = QSvgRenderer(str(svg_src))
        renderer.render(painter, QRectF(192, 192, 640, 640))
        painter.end()

        tmp_png = LOGO_DIR / "_tmp_icns_1024.png"
        img_qt.save(str(tmp_png))
        pil_img = Image.open(tmp_png).convert("RGBA")
        pil_img.save(icns_out, format="ICNS")
        tmp_png.unlink(missing_ok=True)
    else:
        pil_img = Image.open(png_src).convert("RGBA").resize((1024, 1024), Image.Resampling.LANCZOS)
        pil_img.save(icns_out, format="ICNS")

    return icns_out


def generate_banner() -> Path:
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    out_path = DOCS_DIR / "banner.png"

    w, h = 1280, 640
    image = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(QColor("#111214"))

    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)

    # Warm Kino Slate ambient radial glow
    glow = QRadialGradient(QPointF(w * 0.5, h * 0.36), 440.0)
    glow.setColorAt(0.0, QColor(226, 168, 75, 42))
    glow.setColorAt(0.55, QColor(226, 168, 75, 12))
    glow.setColorAt(1.0, QColor(17, 18, 20, 0))
    painter.fillRect(QRectF(0, 0, w, h), glow)

    # Recessed outer cinema frame
    frame_rect = QRectF(28, 28, w - 56, h - 56)
    frame_path = QPainterPath()
    frame_path.addRoundedRect(frame_rect, 20, 20)
    painter.setPen(QPen(QColor("#2A2E35"), 1.5))
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawPath(frame_path)

    # Top subtle accent bar
    top_bar = QPainterPath()
    top_bar.addRoundedRect(QRectF(w * 0.5 - 36, 62, 72, 3.5), 1.75, 1.75)
    painter.fillPath(top_bar, QColor("#E2A84B"))

    # Logo tile
    tile_rect = QRectF(w * 0.5 - 64, 96, 128, 128)
    tile_path = QPainterPath()
    tile_path.addRoundedRect(tile_rect, 28, 28)
    tile_grad = QLinearGradient(tile_rect.topLeft(), tile_rect.bottomLeft())
    tile_grad.setColorAt(0.0, QColor("#202329"))
    tile_grad.setColorAt(1.0, QColor("#17191D"))
    painter.fillPath(tile_path, tile_grad)
    painter.setPen(QPen(QColor("#323741"), 1.5))
    painter.drawPath(tile_path)

    svg_path = LOGO_DIR / "logo.svg"
    if svg_path.exists():
        renderer = QSvgRenderer(str(svg_path))
        renderer.render(painter, QRectF(w * 0.5 - 42, 118, 84, 84))

    # Title
    title_font = QFont("Segoe UI", 42, QFont.Weight.DemiBold)
    title_font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, -0.5)
    painter.setFont(title_font)
    painter.setPen(QColor("#F2F0EC"))
    painter.drawText(QRectF(80, 246, w - 160, 68), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter, "OfflineVideo")

    # Subtitle
    sub_font = QFont("Segoe UI", 16, QFont.Weight.Normal)
    painter.setFont(sub_font)
    painter.setPen(QColor("#9CA2AC"))
    painter.drawText(
        QRectF(120, 318, w - 240, 40),
        Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
        "Offline movie and TV series player for Windows and macOS",
    )

    sub2_font = QFont("Segoe UI", 13, QFont.Weight.Normal)
    painter.setFont(sub2_font)
    painter.setPen(QColor("#848B96"))
    painter.drawText(
        QRectF(140, 356, w - 280, 32),
        Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
        "Exact playback resume  |  Best-match & full-season subtitles  |  libmpv cinema engine",
    )

    # Feature pills
    pills = [
        "Windows 10/11 & macOS",
        "Exact Position Resume",
        "Season Subtitle Fetch",
        "100% Local SQLite Library",
    ]
    pill_font = QFont("Segoe UI", 11, QFont.Weight.Medium)
    painter.setFont(pill_font)
    fm = QFontMetrics(pill_font)
    gap = 12
    widths = [fm.horizontalAdvance(text) + 34 for text in pills]
    total_w = sum(widths) + gap * (len(pills) - 1)
    cur_x = (w - total_w) / 2.0
    pill_y = 442.0
    pill_h = 36.0

    for text, pw in zip(pills, widths):
        rect = QRectF(cur_x, pill_y, pw, pill_h)
        p_path = QPainterPath()
        p_path.addRoundedRect(rect, 9, 9)
        painter.fillPath(p_path, QColor("#181A1E"))
        painter.setPen(QPen(QColor("#2A2E35"), 1.0))
        painter.drawPath(p_path)

        dot_path = QPainterPath()
        dot_path.addEllipse(QPointF(cur_x + 13, pill_y + pill_h / 2.0), 3.0, 3.0)
        painter.fillPath(dot_path, QColor("#E2A84B"))

        painter.setPen(QColor("#F2F0EC"))
        painter.drawText(
            QRectF(cur_x + 22, pill_y, pw - 28, pill_h),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            text,
        )
        cur_x += pw + gap

    # Footer caption
    foot_font = QFont("Consolas", 10)
    painter.setFont(foot_font)
    painter.setPen(QColor("#848B96"))
    painter.drawText(
        QRectF(80, 548, w - 160, 26),
        Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter,
        "PySide6  /  libmpv  /  SQLite WAL  /  Bilingual RU & EN UI",
    )

    painter.end()
    image.save(str(out_path))
    return out_path


def main() -> int:
    app = QGuiApplication.instance() or QGuiApplication(sys.argv)
    del app
    icns = generate_icns()
    banner = generate_banner()
    print(f"Generated: {icns} ({icns.stat().st_size} bytes)")
    print(f"Generated: {banner} ({banner.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
