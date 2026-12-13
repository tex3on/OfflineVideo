from __future__ import annotations

import argparse
import math
import struct
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageDraw

COLOR_SLATE = "#F2F0EC"
COLOR_AMBER = "#E2A84B"
COLOR_TILE_BG = (17, 18, 20, 255)
COLOR_TILE_BORDER = (42, 46, 53, 255)
RGB_SLATE = (242, 240, 236, 255)
RGB_AMBER = (226, 168, 75, 255)

ICO_SIZES = [16, 24, 32, 48, 64, 256]


def _rot_pt(
    x: float,
    y: float,
    px: float,
    py: float,
    deg: float,
) -> tuple[float, float]:
    rad = math.radians(deg)
    c, s = math.cos(rad), math.sin(rad)
    dx, dy = x - px, y - py
    return (round(px + dx * c - dy * s, 2), round(py + dx * s + dy * c, 2))


def _rounded_rect_path(x: float, y: float, w: float, h: float, r: float) -> str:
    return (
        f"M{x + r} {y}H{x + w - r}"
        f"Q{x + w} {y} {x + w} {y + r}"
        f"V{y + h - r}"
        f"Q{x + w} {y + h} {x + w - r} {y + h}"
        f"H{x + r}"
        f"Q{x} {y + h} {x} {y + h - r}"
        f"V{y + r}"
        f"Q{x} {y} {x + r} {y}Z"
    )


def _round_corner(
    p_prev: tuple[float, float],
    p_curr: tuple[float, float],
    p_next: tuple[float, float],
    radius: float,
) -> tuple[tuple[float, float], tuple[float, float], tuple[float, float]]:
    v1 = (p_prev[0] - p_curr[0], p_prev[1] - p_curr[1])
    v2 = (p_next[0] - p_curr[0], p_next[1] - p_curr[1])
    l1 = math.hypot(*v1)
    l2 = math.hypot(*v2)
    return (
        (round(p_curr[0] + v1[0] / l1 * radius, 2), round(p_curr[1] + v1[1] / l1 * radius, 2)),
        p_curr,
        (round(p_curr[0] + v2[0] / l2 * radius, 2), round(p_curr[1] + v2[1] / l2 * radius, 2)),
    )


def _poly_to_path(pts: Iterable[tuple[float, float]]) -> str:
    return "M" + "L".join(f"{x} {y}" for x, y in pts) + "Z"


def _build_svg_paths() -> tuple[str, list[str], str]:
    # 1. Cinema Slate Frame (x: 9..55, y: 24..53, rx: 5) with evenodd inner window cutout
    slate_d = (
        _rounded_rect_path(9, 24, 46, 29, 5)
        + _rounded_rect_path(13.5, 28.5, 37, 20, 2.5)
    )

    # 2. Hinged Upper Clapper Bar (-9.5 deg open cut angle around left pivot (9.0, 22.8))
    #    3 bold diagonal parallelogram chevrons separated by 4.5-unit gaps
    pivot = (9.0, 22.8)
    angle = -9.5
    y_t, y_b = 15.0, 22.2
    slant = 3.5
    raw_chevs = [
        [(9.0 + slant, y_t), (20.5 + slant, y_t), (20.5, y_b), (9.0, y_b)],
        [(25.0 + slant, y_t), (36.5 + slant, y_t), (36.5, y_b), (25.0, y_b)],
        [(41.0 + slant, y_t), (52.5 + slant, y_t), (52.5, y_b), (41.0, y_b)],
    ]
    chev_polys = [[_rot_pt(x, y, *pivot, angle) for x, y in ch] for ch in raw_chevs]
    chev_paths = [_poly_to_path(pts) for pts in chev_polys]

    # 3. Centered Cut-Scene Play Aperture inside slate window (cx ~ 32, cy = 38.5)
    a, b, c = (26.5, 31.5), (39.5, 38.5), (26.5, 45.5)
    ca = _round_corner(c, a, b, 1.8)
    cb = _round_corner(a, b, c, 1.8)
    cc = _round_corner(b, c, a, 1.8)
    play_d = (
        f"M{ca[0][0]} {ca[0][1]}"
        f"Q{ca[1][0]} {ca[1][1]} {ca[2][0]} {ca[2][1]}"
        f"L{cb[0][0]} {cb[0][1]}"
        f"Q{cb[1][0]} {cb[1][1]} {cb[2][0]} {cb[2][1]}"
        f"L{cc[0][0]} {cc[0][1]}"
        f"Q{cc[1][0]} {cc[1][1]} {cc[2][0]} {cc[2][1]}Z"
    )
    return slate_d, chev_paths, play_d


def _render_svg_to_pil(svg_bytes: bytes, canvas_size: int, margin_px: float, y_shift: float) -> Image.Image:
    try:
        from PySide6.QtCore import QRectF, Qt
        from PySide6.QtGui import QImage, QPainter
        from PySide6.QtSvg import QSvgRenderer

        renderer = QSvgRenderer(svg_bytes)
        if renderer.isValid():
            qimg = QImage(canvas_size, canvas_size, QImage.Format.Format_RGBA8888)
            qimg.fill(Qt.GlobalColor.transparent)
            painter = QPainter(qimg)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            side = canvas_size - 2.0 * margin_px
            renderer.render(painter, QRectF(margin_px, margin_px + y_shift, side, side))
            painter.end()
            return Image.frombytes("RGBA", (canvas_size, canvas_size), bytes(qimg.constBits()))
    except ImportError:
        pass

    return _render_mark_pillow(canvas_size, margin_px, y_shift)


def _sample_quad(
    p0: tuple[float, float],
    p1: tuple[float, float],
    p2: tuple[float, float],
    steps: int = 16,
) -> list[tuple[float, float]]:
    pts = []
    for i in range(1, steps + 1):
        t = i / steps
        u = 1.0 - t
        pts.append((
            u**2 * p0[0] + 2.0 * u * t * p1[0] + t**2 * p2[0],
            u**2 * p0[1] + 2.0 * u * t * p1[1] + t**2 * p2[1],
        ))
    return pts


def _rounded_rect_poly(x: float, y: float, w: float, h: float, r: float) -> list[tuple[float, float]]:
    pts = [(x + r, y), (x + w - r, y)]
    pts.extend(_sample_quad((x + w - r, y), (x + w, y), (x + w, y + r)))
    pts.append((x + w, y + h - r))
    pts.extend(_sample_quad((x + w, y + h - r), (x + w, y + h), (x + w - r, y + h)))
    pts.append((x + r, y + h))
    pts.extend(_sample_quad((x + r, y + h), (x, y + h), (x, y + h - r)))
    pts.append((x, y + r))
    pts.extend(_sample_quad((x, y + r), (x, y), (x + r, y)))
    return pts


def _render_mark_pillow(canvas_size: int, margin_px: float, y_shift: float) -> Image.Image:
    scale = (canvas_size - 2.0 * margin_px) / 64.0
    ox = margin_px
    oy = margin_px + y_shift

    def tx(pts: Iterable[tuple[float, float]]) -> list[tuple[float, float]]:
        return [(px * scale + ox, py * scale + oy) for px, py in pts]

    img = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Outer slate
    draw.polygon(tx(_rounded_rect_poly(9, 24, 46, 29, 5)), fill=RGB_SLATE)
    # Cut out inner window via alpha mask
    mask = Image.new("L", (canvas_size, canvas_size), 255)
    ImageDraw.Draw(mask).polygon(tx(_rounded_rect_poly(13.5, 28.5, 37, 20, 2.5)), fill=0)
    r, g, b, a = img.split()
    a = Image.composite(a, Image.new("L", (canvas_size, canvas_size), 0), mask)
    img = Image.merge("RGBA", (r, g, b, a))
    draw = ImageDraw.Draw(img)

    pivot = (9.0, 22.8)
    angle = -9.5
    y_t, y_b = 15.0, 22.2
    slant = 3.5
    raw_chevs = [
        [(9.0 + slant, y_t), (20.5 + slant, y_t), (20.5, y_b), (9.0, y_b)],
        [(25.0 + slant, y_t), (36.5 + slant, y_t), (36.5, y_b), (25.0, y_b)],
        [(41.0 + slant, y_t), (52.5 + slant, y_t), (52.5, y_b), (41.0, y_b)],
    ]
    for idx, ch in enumerate(raw_chevs):
        pts = [_rot_pt(px, py, *pivot, angle) for px, py in ch]
        draw.polygon(tx(pts), fill=RGB_AMBER if idx == 1 else RGB_SLATE)

    a_pt, b_pt, c_pt = (26.5, 31.5), (39.5, 38.5), (26.5, 45.5)
    play_pts: list[tuple[float, float]] = []
    for p0, p1, p2 in ((c_pt, a_pt, b_pt), (a_pt, b_pt, c_pt), (b_pt, c_pt, a_pt)):
        ps, pc, pe = _round_corner(p0, p1, p2, 1.8)
        play_pts.append(ps)
        play_pts.extend(_sample_quad(ps, pc, pe))
    draw.polygon(tx(play_pts), fill=RGB_AMBER)
    return img


def render_tile(size: int, svg_bytes: bytes) -> Image.Image:
    canvas_size = max(512, size * 4)
    tile = Image.new("RGBA", (canvas_size, canvas_size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(tile)

    border_px = max(1.0, canvas_size / size) if size <= 24 else canvas_size / 256.0
    inset = border_px / 2.0
    radius = canvas_size * 0.1875  # 48px on 256x256

    draw.rounded_rectangle(
        [inset, inset, canvas_size - 1.0 - inset, canvas_size - 1.0 - inset],
        radius=radius,
        fill=COLOR_TILE_BG,
        outline=COLOR_TILE_BORDER,
        width=max(1, round(border_px)),
    )

    if size <= 24:
        margin_px = 0.0
        y_shift = canvas_size * 0.015
    else:
        margin_px = canvas_size * 0.085
        y_shift = canvas_size * 0.015

    mark = _render_svg_to_pil(svg_bytes, canvas_size, margin_px, y_shift)
    tile.alpha_composite(mark)
    return tile.resize((size, size), Image.Resampling.LANCZOS)


def _strip_png_metadata(png_path: Path) -> None:
    raw = png_path.read_bytes()
    if raw[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError(f"Invalid PNG signature in {png_path}")

    allowed_chunks = {b"IHDR", b"PLTE", b"tRNS", b"IDAT", b"IEND"}
    kept = [raw[:8]]
    pos = 8
    while pos < len(raw):
        length = struct.unpack(">I", raw[pos : pos + 4])[0]
        ctype = raw[pos + 4 : pos + 8]
        chunk_end = pos + 12 + length
        if ctype in allowed_chunks:
            kept.append(raw[pos:chunk_end])
        pos = chunk_end

    png_path.write_bytes(b"".join(kept))


def generate_assets(out_dir: Path) -> dict[str, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    slate_d, chev_paths, play_d = _build_svg_paths()

    # 3 clean vector <path> primitives in both variants
    logo_svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" fill="none">\n'
        f'  <path fill="{COLOR_SLATE}" fill-rule="evenodd" d="{slate_d}"/>\n'
        f'  <path fill="{COLOR_SLATE}" d="{chev_paths[0]}{chev_paths[2]}"/>\n'
        f'  <path fill="{COLOR_AMBER}" d="{chev_paths[1]}{play_d}"/>\n'
        "</svg>\n"
    )
    logo_mono_svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64" fill="none">\n'
        f'  <path fill="currentColor" fill-rule="evenodd" d="{slate_d}"/>\n'
        f'  <path fill="currentColor" d="{"".join(chev_paths)}"/>\n'
        f'  <path fill="currentColor" d="{play_d}"/>\n'
        "</svg>\n"
    )

    logo_svg_path = out_dir / "logo.svg"
    logo_mono_path = out_dir / "logo-mono.svg"
    app_png_path = out_dir / "app_icon.png"
    app_ico_path = out_dir / "app_icon.ico"

    logo_svg_bytes = logo_svg.encode("utf-8")
    logo_svg_path.write_bytes(logo_svg_bytes)
    logo_mono_path.write_text(logo_mono_svg, encoding="utf-8", newline="\n")

    layers = {sz: render_tile(sz, logo_svg_bytes) for sz in ICO_SIZES}
    layers[256].save(app_png_path, format="PNG", optimize=True)
    _strip_png_metadata(app_png_path)

    ordered = [layers[sz] for sz in reversed(ICO_SIZES)]
    ordered[0].save(
        app_ico_path,
        format="ICO",
        sizes=[(sz, sz) for sz in ICO_SIZES],
        append_images=ordered[1:],
    )

    return {
        "logo_svg": logo_svg_path,
        "logo_mono_svg": logo_mono_path,
        "app_icon_png": app_png_path,
        "app_icon_ico": app_ico_path,
    }


def main() -> None:
    default_out = Path(__file__).resolve().parents[1] / "assets" / "logo"
    parser = argparse.ArgumentParser(description="Generate OfflineVideo Kino Clap logo assets.")
    parser.add_argument("--out-dir", type=Path, default=default_out)
    args = parser.parse_args()
    outputs = generate_assets(args.out_dir)
    for name, path in outputs.items():
        print(f"{name}: {path} ({path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
