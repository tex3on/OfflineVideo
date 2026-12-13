from __future__ import annotations

import ast
import re
import struct
import xml.etree.ElementTree as ET
from pathlib import Path

from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parents[1]
LOGO_DIR = PROJECT_ROOT / "assets" / "logo"
UI_DIR = PROJECT_ROOT / "src" / "offline_video" / "ui"

SHAPE_TAGS = {"path", "rect", "circle", "ellipse", "polygon", "polyline", "line"}
BANNED_SVG_TAGS = {"lineargradient", "radialgradient", "filter", "fegaussianblur"}
PROVENANCE_MARKERS = (b"exif", b"xmp", b"c2pa", b"synthid", b"digitalsourcetype")

BANNED_HEX_COLORS = (
    "#4f46e5",
    "#312e81",
    "#1e1b4b",
    "#6366f1",
    "#8b5cf6",
    "#a855f7",
    "#00ffff",
    "#d97757",
)

BANNED_HYPE_PHRASES = (
    "seamless",
    "elevate",
    "unlock",
    "delve",
    "tapestry",
    "empower",
    "effortless",
    "supercharge",
    "smart assistant",
    "ai-powered",
    "бесшовн",
    "умный ассистент",
    "разблокируй",
    "осуществить поиск",
)

EMOJI_PATTERN = re.compile(
    "["
    "\U0001F300-\U0001FAFF"
    "\U00002600-\U000027BF"
    "\U00002B50"
    "\U0000FE0F"
    "]+"
)


def _strip_ns(tag: str) -> str:
    if "}" in tag:
        return tag.split("}", 1)[1].lower()
    return tag.lower()


def _iter_png_chunks(raw: bytes) -> list[bytes]:
    assert raw[:8] == b"\x89PNG\r\n\x1a\n", "Invalid PNG header"
    pos = 8
    chunks: list[bytes] = []
    while pos + 8 <= len(raw):
        length = struct.unpack(">I", raw[pos : pos + 4])[0]
        ctype = raw[pos + 4 : pos + 8]
        chunks.append(ctype)
        pos += 12 + length
        if ctype == b"IEND":
            break
    return chunks


def _extract_ico_sizes(raw: bytes) -> set[tuple[int, int]]:
    reserved, img_type, count = struct.unpack("<HHH", raw[:6])
    assert reserved == 0 and img_type == 1 and count >= 2
    sizes: set[tuple[int, int]] = set()
    for i in range(count):
        offset = 6 + i * 16
        w, h = raw[offset], raw[offset + 1]
        sizes.add((256 if w == 0 else w, 256 if h == 0 else h))
    return sizes


def _iter_ui_non_docstring_strings(source: str) -> list[str]:
    tree = ast.parse(source)
    docstring_ids: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if (
                node.body
                and isinstance(node.body[0], ast.Expr)
                and isinstance(node.body[0].value, ast.Constant)
                and isinstance(node.body[0].value.value, str)
            ):
                docstring_ids.add(id(node.body[0].value))

    strings: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if id(node) not in docstring_ids:
                strings.append(node.value)
    return strings


def test_logo_svgs_minimalist_and_clean() -> None:
    for name in ("logo.svg", "logo-mono.svg"):
        svg_path = LOGO_DIR / name
        assert svg_path.exists(), f"Missing {svg_path}"
        raw = svg_path.read_text(encoding="utf-8")
        assert len(raw.encode("utf-8")) <= 2048
        low = raw.lower()
        assert "<!-- generated" not in low
        assert "created with" not in low
        assert "adobe" not in low

        root = ET.fromstring(raw)
        assert _strip_ns(root.tag) == "svg"
        tags = [_strip_ns(el.tag) for el in root.iter()]
        for banned in BANNED_SVG_TAGS:
            assert banned not in tags, f"Banned SVG tag <{banned}> in {name}"

        shape_count = sum(1 for t in tags if t in SHAPE_TAGS)
        assert 1 <= shape_count <= 6, f"{name} has {shape_count} shapes (expected 1..6)"


def test_logo_png_and_ico_metadata_free_and_multires() -> None:
    png_path = LOGO_DIR / "app_icon.png"
    ico_path = LOGO_DIR / "app_icon.ico"
    assert png_path.exists(), f"Missing {png_path}"
    assert ico_path.exists(), f"Missing {ico_path}"

    png_bytes = png_path.read_bytes()
    chunks = _iter_png_chunks(png_bytes)
    for banned_chunk in (b"tEXt", b"iTXt", b"zTXt", b"eXIf"):
        assert banned_chunk not in chunks, f"Found provenance chunk {banned_chunk!r} in app_icon.png"
    png_low = png_bytes.lower()
    for marker in PROVENANCE_MARKERS:
        assert marker not in png_low, f"Found provenance marker {marker!r} in app_icon.png"

    with Image.open(png_path) as im:
        assert im.size == (256, 256)

    ico_bytes = ico_path.read_bytes()
    ico_low = ico_bytes.lower()
    for marker in PROVENANCE_MARKERS:
        assert marker not in ico_low, f"Found provenance marker {marker!r} in app_icon.ico"
    sizes = _extract_ico_sizes(ico_bytes)
    assert (16, 16) in sizes, f"Missing 16x16 layer in app_icon.ico: {sizes}"
    assert (256, 256) in sizes, f"Missing 256x256 layer in app_icon.ico: {sizes}"


def test_ui_source_has_zero_aimarks() -> None:
    assert UI_DIR.exists(), f"Missing UI directory {UI_DIR}"
    py_files = sorted(UI_DIR.rglob("*.py"))
    assert len(py_files) > 0

    for py_file in py_files:
        content = py_file.read_text(encoding="utf-8")
        content_low = content.lower()

        for hex_code in BANNED_HEX_COLORS:
            assert hex_code not in content_low, f"Banned color {hex_code} in {py_file.name}"

        ui_strings = _iter_ui_non_docstring_strings(content)
        for s in ui_strings:
            assert not EMOJI_PATTERN.search(s), f"Banned emoji in {py_file.name}: {s!r}"
            assert " — " not in s, f"Banned spaced em-dash in {py_file.name}: {s!r}"
            assert "·" not in s, f"Banned middle-dot separator in {py_file.name}: {s!r}"
            assert "→" not in s, f"Banned trailing arrow in {py_file.name}: {s!r}"
            s_low = s.lower()
            for phrase in BANNED_HYPE_PHRASES:
                assert phrase not in s_low, f"Banned AI hype phrase {phrase!r} in {py_file.name}: {s!r}"
