"""Subtitle validation, archive extraction, encoding normalization, and local storage."""

from __future__ import annotations

import gzip
import hashlib
import io
import os
from pathlib import Path
import re
from typing import Any, Final
import zipfile

from offline_video.core.parser import parse_filename
from offline_video.subtitles.languages import normalize_language_code

SUPPORTED_SUBTITLE_EXTS: Final[frozenset[str]] = frozenset({".srt", ".ass", ".ssa", ".vtt"})
_DECODE_CHAIN: Final[tuple[str, ...]] = ("utf-8-sig", "utf-8", "cp1251", "cp1252", "latin-1")

_HTML_PREFIXES: Final[tuple[str, ...]] = (
    "<!doctype",
    "<html",
    "<head",
    "<body",
    "<script",
)

_CHALLENGE_MARKERS: Final[tuple[str, ...]] = (
    "cf-browser-verification",
    "attention required! | cloudflare",
    "checking your browser before accessing",
    "just a moment...",
    "enable javascript and cookies to continue",
    "/cdn-cgi/challenge-platform",
    "g-recaptcha",
    "hcaptcha",
)

_TIMING_CUE_RE = re.compile(
    r"\d{1,2}:\d{2}(?::\d{2})?[.,]\d{2,3}\s*-->\s*\d{1,2}:\d{2}(?::\d{2})?[.,]\d{2,3}"
)
_TIMING_END_RE = re.compile(
    r"\d{1,2}:\d{2}(?::\d{2})?[.,]\d{2,3}\s*-->\s*(?:(\d{1,2}):)?(\d{1,2}):(\d{2})[.,](\d{2,3})"
)
_ASS_DIALOGUE_END_RE = re.compile(
    r"(?im)^dialogue\s*:[^,]*,[^,]*,\s*(\d{1,2}):(\d{2}):(\d{2})[.,](\d{2})\s*,"
)
_ASS_DIALOGUE_RE = re.compile(r"(?im)^dialogue\s*:")
_SAFE_SLUG_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f\s]+')


def _default_subtitles_dir() -> Path:
    try:
        from offline_video.config import SUBTITLES_DIR

        return Path(SUBTITLES_DIR)
    except ImportError:
        base = Path(os.environ.get("OFFLINEVIDEO_DATA_DIR", Path(__file__).resolve().parents[3] / "data"))
        return base / "subtitles"


def _slugify_title(title: str) -> str:
    cleaned = _SAFE_SLUG_RE.sub("_", (title or "").strip()).strip("._")
    cleaned = re.sub(r"_+", "_", cleaned)
    if len(cleaned) > 48:
        cleaned = cleaned[:48].rstrip("._")
    return cleaned or "subtitle"


def _unpack_archive(
    raw_bytes: bytes,
    ext_hint: str,
    *,
    target_season: int | None = None,
    target_episode: int | None = None,
) -> tuple[bytes, str]:
    payload = bytes(raw_bytes)
    hint = (ext_hint or ".srt").strip().lower()
    if hint and not hint.startswith("."):
        hint = f".{hint}"

    if payload.startswith(b"\x1f\x8b"):
        try:
            payload = gzip.decompress(payload)
        except (OSError, EOFError) as exc:
            raise ValueError("Invalid gzip subtitle archive") from exc

    if payload.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(payload)) as zf:
                members = [
                    zi
                    for zi in zf.infolist()
                    if not zi.is_dir() and Path(zi.filename).suffix.lower() in SUPPORTED_SUBTITLE_EXTS
                ]
                if not members:
                    raise ValueError("Zip archive does not contain any supported subtitle files")
                non_resource = [
                    zi
                    for zi in members
                    if not zi.filename.startswith("__MACOSX/")
                    and not Path(zi.filename).name.startswith("._")
                ]
                pool = non_resource or members
                chosen = None
                if target_season is not None and target_episode is not None and len(pool) > 1:
                    se_matches = []
                    for zi in pool:
                        parsed = parse_filename(Path(zi.filename))
                        if (
                            parsed.season_number == int(target_season)
                            and parsed.episode_number == int(target_episode)
                        ):
                            se_matches.append(zi)
                    if se_matches:
                        chosen = max(se_matches, key=lambda zi: zi.file_size)
                if chosen is None:
                    chosen = max(pool, key=lambda zi: zi.file_size)
                hint = Path(chosen.filename).suffix.lower()
                payload = zf.read(chosen)
        except zipfile.BadZipFile as exc:
            raise ValueError("Invalid zip subtitle archive") from exc

    return payload, hint


def extract_zip_subtitle_entries(raw_bytes: bytes) -> list[tuple[str, bytes, str]]:
    """Return all valid subtitle members from a multi-file zip archive (empty if < 2 files)."""
    payload = bytes(raw_bytes)
    if payload.startswith(b"\x1f\x8b"):
        try:
            payload = gzip.decompress(payload)
        except (OSError, EOFError):
            return []
    if not payload.startswith(b"PK\x03\x04"):
        return []
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as zf:
            members = [
                zi
                for zi in zf.infolist()
                if not zi.is_dir() and Path(zi.filename).suffix.lower() in SUPPORTED_SUBTITLE_EXTS
            ]
            non_resource = [
                zi
                for zi in members
                if not zi.filename.startswith("__MACOSX/")
                and not Path(zi.filename).name.startswith("._")
            ]
            pool = non_resource or members
            if len(pool) < 2:
                return []
            return [
                (zi.filename, zf.read(zi), Path(zi.filename).suffix.lower())
                for zi in pool
            ]
    except zipfile.BadZipFile:
        return []


def distribute_season_zip_bytes(
    raw_bytes: bytes,
    *,
    series_videos: list[Any],
    language_code: str = "en",
    subtitles_dir: Path | None = None,
) -> list[tuple[int, Path, str, str]]:
    """Match entries inside a multi-episode zip archive against library episodes and store each."""
    entries = extract_zip_subtitle_entries(raw_bytes)
    if not entries or not series_videos:
        return []

    by_se: dict[tuple[int, int], list[Any]] = {}
    for vid in series_videos:
        s_num = getattr(vid, "season_number", None)
        e_num = getattr(vid, "episode_number", None)
        if s_num is not None and e_num is not None:
            by_se.setdefault((int(s_num), int(e_num)), []).append(vid)

    saved_entries: list[tuple[int, Path, str, str]] = []
    assigned_vids: set[int] = set()
    for member_name, member_bytes, suffix in entries:
        parsed = parse_filename(Path(member_name))
        if parsed.season_number is None or parsed.episode_number is None:
            continue
        se_key = (int(parsed.season_number), int(parsed.episode_number))
        for vid_item in by_se.get(se_key, []):
            vid_id = int(vid_item.id)
            if vid_id in assigned_vids:
                continue
            member_title = Path(member_name).stem
            try:
                saved_path, canonical_ext = save_subtitle_bytes(
                    member_bytes,
                    video_id=vid_id,
                    language_code=language_code,
                    title=member_title,
                    ext_hint=suffix,
                    subtitles_dir=subtitles_dir,
                )
            except ValueError:
                continue
            assigned_vids.add(vid_id)
            saved_entries.append((vid_id, saved_path, canonical_ext, member_title))
    return saved_entries


def _decode_text(payload: bytes) -> str:
    for encoding in _DECODE_CHAIN:
        try:
            return payload.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("Unable to decode subtitle bytes")


def validate_and_decode_subtitle(
    raw_bytes: bytes,
    ext_hint: str = ".srt",
    *,
    target_season: int | None = None,
    target_episode: int | None = None,
) -> tuple[str, str]:
    """Decompress, validate, decode to UTF-8 text, and infer canonical subtitle extension."""
    if not raw_bytes or not bytes(raw_bytes).strip():
        raise ValueError("Subtitle payload is empty")

    payload, norm_hint = _unpack_archive(
        raw_bytes,
        ext_hint,
        target_season=target_season,
        target_episode=target_episode,
    )
    if not payload or not payload.strip():
        raise ValueError("Subtitle payload is empty after archive extraction")

    text = _decode_text(payload)
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if not text.strip():
        raise ValueError("Subtitle text is blank")

    head_lower = text.lstrip().lower()[:4096]
    if any(head_lower.startswith(prefix) for prefix in _HTML_PREFIXES):
        raise ValueError("Downloaded payload is HTML rather than a subtitle file")
    if any(marker in head_lower for marker in _CHALLENGE_MARKERS):
        raise ValueError("Downloaded payload is a captcha or challenge page")

    has_cues = bool(_TIMING_CUE_RE.search(text))
    has_ass_dialogue = bool(_ASS_DIALOGUE_RE.search(text))
    has_script_info = "[script info]" in text.lower()
    first_line = next((ln.strip() for ln in text.splitlines() if ln.strip()), "")
    has_vtt_header = first_line.upper().startswith("WEBVTT")

    if ("<html" in head_lower or "<!doctype" in head_lower or "<title>" in head_lower) and not (
        has_cues or (has_script_info and has_ass_dialogue)
    ):
        raise ValueError("Downloaded payload appears to be an HTML page")

    if has_vtt_header:
        canonical_ext = ".vtt"
    elif has_script_info and has_ass_dialogue:
        lower_text = text.lower()
        if norm_hint == ".ssa" or ("scripttype: v4.00" in lower_text and "scripttype: v4.00+" not in lower_text):
            canonical_ext = ".ssa"
        else:
            canonical_ext = ".ass"
    elif has_ass_dialogue:
        canonical_ext = ".ssa" if norm_hint == ".ssa" else ".ass"
    elif has_cues:
        canonical_ext = ".vtt" if norm_hint == ".vtt" else ".srt"
    else:
        raise ValueError("Subtitle payload does not contain valid subtitle timing cues or Dialogue lines")

    return text, canonical_ext


def save_subtitle_bytes(
    raw_bytes: bytes,
    video_id: int,
    language_code: str,
    title: str,
    ext_hint: str = ".srt",
    subtitles_dir: Path | None = None,
    *,
    target_season: int | None = None,
    target_episode: int | None = None,
) -> tuple[Path, str]:
    """Validate, normalize, and store subtitle bytes locally without overwriting distinct files."""
    text, canonical_ext = validate_and_decode_subtitle(
        raw_bytes,
        ext_hint=ext_hint,
        target_season=target_season,
        target_episode=target_episode,
    )
    base_dir = Path(subtitles_dir) if subtitles_dir is not None else _default_subtitles_dir()
    video_dir = base_dir / str(video_id)
    video_dir.mkdir(parents=True, exist_ok=True)

    lang = normalize_language_code(language_code)
    safe_slug = _slugify_title(title)
    short_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]

    stem_base = f"{lang}_{safe_slug}_{short_hash}"
    target = video_dir / f"{stem_base}{canonical_ext}"
    suffix_idx = 1
    while target.exists():
        try:
            if target.read_text(encoding="utf-8") == text:
                return target, canonical_ext
        except OSError:
            pass
        target = video_dir / f"{stem_base}_{suffix_idx}{canonical_ext}"
        suffix_idx += 1

    target.write_text(text, encoding="utf-8", newline="\n")
    return target, canonical_ext


def import_local_subtitle(
    src_path: Path,
    video_id: int,
    language_code: str = "und",
    title: str = "",
    subtitles_dir: Path | None = None,
) -> tuple[Path, str]:
    """Import an existing local subtitle file into managed storage."""
    src = Path(src_path)
    if not src.is_file():
        raise FileNotFoundError(f"Subtitle file not found: {src}")
    raw_bytes = src.read_bytes()
    ext_hint = src.suffix.lower() or ".srt"
    effective_title = (title or "").strip() or src.stem
    return save_subtitle_bytes(
        raw_bytes,
        video_id=video_id,
        language_code=language_code,
        title=effective_title,
        ext_hint=ext_hint,
        subtitles_dir=subtitles_dir,
    )


def inspect_subtitle_timing(text: str) -> tuple[int, float]:
    """Return (cue_count, last_cue_end_seconds) for SRT, VTT, ASS, or SSA subtitle text."""
    if not text:
        return 0, 0.0
    cue_count = 0
    max_end = 0.0

    for m in _TIMING_END_RE.finditer(text):
        cue_count += 1
        hrs = int(m.group(1) or 0)
        mins = int(m.group(2))
        secs = int(m.group(3))
        frac_str = m.group(4)
        frac = int(frac_str) / (1000.0 if len(frac_str) == 3 else 100.0)
        end_sec = hrs * 3600.0 + mins * 60.0 + secs + frac
        if end_sec > max_end:
            max_end = end_sec

    if cue_count == 0:
        for m in _ASS_DIALOGUE_END_RE.finditer(text):
            cue_count += 1
            hrs = int(m.group(1))
            mins = int(m.group(2))
            secs = int(m.group(3))
            cs = int(m.group(4)) / 100.0
            end_sec = hrs * 3600.0 + mins * 60.0 + secs + cs
            if end_sec > max_end:
                max_end = end_sec

    return cue_count, max_end


def delete_subtitle_file(file_path: Path) -> None:
    """Safely remove a stored subtitle file from disk."""
    target = Path(file_path)
    if target.exists() and target.is_file():
        target.unlink(missing_ok=True)
