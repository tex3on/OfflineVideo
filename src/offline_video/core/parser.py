"""Filename parser for movies and TV series episodes (Latin & Cyrillic)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from offline_video import config


@dataclass(slots=True)
class ParsedFilename:
    display_title: str
    media_type: str = "movie"  # "movie" | "series"
    series_name: str = ""
    season_number: int | None = None
    episode_number: int | None = None
    year: int | None = None


# Season/episode patterns ordered from most explicit to general
_SEASON_EP_PATTERNS: tuple[re.Pattern[str], ...] = (
    # S01E03, s1e3, S01.E03, S01_E03, S01-E03
    re.compile(
        r"(?i)(?:^|[\s._\-\[\(])s(\d{1,2})[\s._\-]*e(\d{1,3})(?:[\s._\-]*e\d{1,3})?(?=$|[\s._\-\]\)])"
    ),
    # 1x03, 01x03
    re.compile(
        r"(?i)(?:^|[\s._\-\[\(])(\d{1,2})x(\d{1,3})(?=$|[\s._\-\]\)])"
    ),
    # Season 2 Episode 05 / Season.2.Ep.5
    re.compile(
        r"(?i)(?:^|[\s._\-\[\(])season[\s._\-]*(\d{1,2})[\s._\-,]*(?:episode|ep)[\s._\-]*(\d{1,3})(?=$|[\s._\-\]\)])"
    ),
    # Сезон 1 Серия 4 / Сезон.1.Эпизод.4
    re.compile(
        r"(?i)(?:^|[\s._\-\[\(])сезон[\s._\-]*(\d{1,2})[\s._\-,]*(?:серия|эпизод)[\s._\-]*(\d{1,3})(?=$|[\s._\-\]\)])"
    ),
    # 1 сезон 4 серия
    re.compile(
        r"(?i)(?:^|[\s._\-\[\(])(\d{1,2})[\s._\-]*сезон[\s._\-,]*(\d{1,3})[\s._\-]*(?:серия|эпизод)(?=$|[\s._\-\]\)])"
    ),
)

_YEAR_PATTERN = re.compile(r"(?:^|[\s._\-\(\[])((?:19[2-9]\d|20[0-4]\d))(?=$|[\s._\-\)\]])")

# Release/codec/source/language tokens commonly found in downloaded video filenames
_NOISE_REGEX = re.compile(
    r"(?i)(?:^|[\s._\-\[\(])("
    r"2160p|1080p|1080i|720p|576p|480p|4k|8k|uhd|fhd|qhd|"
    r"blu[\s._\-]?ray|bd[\s._\-]?rip|br[\s._\-]?rip|bdremux|remux|"
    r"web[\s._\-]?dl|webdl|web[\s._\-]?rip|webrip|hd[\s._\-]?rip|dvd[\s._\-]?rip|"
    r"hdtv|tvrip|satrip|camrip|hdcam|telesync|"
    r"x264|x265|h[\s._]?264|h[\s._]?265|hevc|avc|av1|vp9|xvid|divx|mpeg2|"
    r"aac|ac3|eac3|e[\s._\-]?ac3|ddp(?:5\.1|7\.1|2\.0)?|dd(?:5\.1|2\.0)?|"
    r"dts(?:[\s._\-]?hd(?:[\s._\-]?ma)?)?|truehd|atmos|flac|mp3|opus|lpcm|"
    r"10bit|8bit|hdr10\+?|hdr|dolby[\s._\-]?vision|dovi|sdr|"
    r"rus|eng|jpn|kor|fra|fre|ger|deu|spa|ita|ukr|sub|subs|dub|multi|dual|"
    r"repack|proper|extended|unrated|directors[\s._\-]?cut|theatrical|remastered|"
    r"criterion|amzn|nf|netflix|dsnp|hmax|atvp|itunes|lostfilm|novafilm|baibako|"
    r"hdrezka|newstudio|coldfilm|jaskier|alexfilm|anilibria|anidub"
    r")(?=$|[\s._\-\)\]])"
)

_BRACKET_BLOCK_RE = re.compile(r"\[[^\]]*\]|\([^)]*\)")
_LEADING_SERIES_TAG_RE = re.compile(r"^(?:\((?:series|сериал)\)|\[(?:series|сериал)\])\s*", re.IGNORECASE)
_MULTI_SPACE_RE = re.compile(r"\s+")
_HAS_ALPHA_RE = re.compile(r"[A-Za-zА-Яа-яЁё]")
_DASH_SEASON_EP_RE = re.compile(
    r"(?:^|[\s._\[\(\-])(\d{1,2})-(\d{1,3})(?:-\d{1,3})?(?=$|[\s._\]\)\-])"
)
_TECH_PREFIX_WORDS = frozenset({"h", "x", "dd", "ddp", "dts", "aac", "ac3", "eac3", "audio", "ch"})
_TECH_SUFFIX_WORDS = frozenset({"ch", "bit", "fps", "hz", "khz"})
_AMBIGUOUS_DASH_PAIRS = frozenset({(9, 11)})


def _clean_title_fragment(raw: str) -> str:
    text = _LEADING_SERIES_TAG_RE.sub("", raw).strip() or raw
    # Strip bracketed release tags like [1080p], [LostFilm], (WEB-DL)
    def _bracket_repl(match: re.Match[str]) -> str:
        inner = match.group(0)[1:-1].strip()
        if not inner:
            return " "
        if _NOISE_REGEX.search(f" {inner} ") or re.fullmatch(r"(?:19[2-9]\d|20[0-4]\d)", inner):
            return " "
        return f" {inner} "

    text = _BRACKET_BLOCK_RE.sub(_bracket_repl, text)

    # Remove noise tokens iteratively (cut from first noise tag onwards if preceded by real words,
    # or strip individual tokens)
    first_noise = _NOISE_REGEX.search(text)
    if first_noise and first_noise.start() > 1:
        prefix = text[: first_noise.start()].strip(" ._-")
        if prefix:
            text = prefix
    else:
        text = _NOISE_REGEX.sub(" ", text)

    # Replace underscores and dots with spaces, preserving word-internal hyphens
    text = text.replace("_", " ").replace(".", " ")
    text = re.sub(r"(?:\s+-\s+|\s+-$|^-\s+)", " ", text)
    text = _MULTI_SPACE_RE.sub(" ", text).strip(" ._-")
    return text


def _is_valid_dash_episode_match(
    stem: str,
    match: re.Match[str],
    *,
    has_series_tag: bool,
    sibling_names: Iterable[str] | None,
) -> tuple[int, int] | None:
    season = int(match.group(1))
    episode = int(match.group(2))
    if not (1 <= season <= 40 and 1 <= episode <= 999):
        return None

    # Reject dates like 2024-05-12 or 12-05-2024 where another hyphenated number touches this token
    prefix = stem[: match.start(1)]
    suffix = stem[match.end(2) :]
    if re.search(r"(?:^|[\s._\[\(\-])\d{1,4}-$", prefix):
        return None
    if re.match(r"^-\d{2,4}(?=$|[\s._\]\)\-])", suffix):
        return None

    # Reject hyphenated codec/channel tags like H-264, x-265, DD-5-1, 5-1ch
    prev_word_m = re.search(r"([A-Za-z0-9]+)[-\s._]*$", prefix)
    if prev_word_m and prev_word_m.group(1).lower() in _TECH_PREFIX_WORDS:
        return None
    next_word_m = re.match(r"^[\s._\-]*([A-Za-z]+)", suffix)
    if next_word_m and next_word_m.group(1).lower() in _TECH_SUFFIX_WORDS:
        return None

    if (season, episode) in _AMBIGUOUS_DASH_PAIRS and not has_series_tag:
        siblings = list(sibling_names or ())
        has_other_ep = any(
            m2 is not None and (int(m2.group(1)), int(m2.group(2))) != (season, episode)
            for sname in siblings
            for m2 in [_DASH_SEASON_EP_RE.search(Path(sname).stem)]
        )
        if not has_other_ep:
            return None

    return season, episode


def _extract_year(text: str) -> tuple[str, int | None]:
    matches = list(_YEAR_PATTERN.finditer(text))
    if not matches:
        return text, None
    # Prefer a year that has non-empty title content before it
    for m in reversed(matches):
        before = text[: m.start()].strip(" ._-([")
        if before:
            year_val = int(m.group(1))
            cleaned = (text[: m.start()] + " " + text[m.end() :]).strip()
            return cleaned, year_val
    return text, None


def _parse_stem(
    stem: str,
    *,
    sibling_names: Iterable[str] | None = None,
) -> ParsedFilename:
    cleaned_stem = stem.strip()
    if not cleaned_stem:
        return ParsedFilename(display_title="Untitled Video")

    # 1. Check explicit TV series season & episode markers
    for pattern in _SEASON_EP_PATTERNS:
        match = pattern.search(cleaned_stem)
        if match:
            season = int(match.group(1))
            episode = int(match.group(2))
            raw_series = cleaned_stem[: match.start()]
            raw_series_no_year, year = _extract_year(raw_series)
            series_name = _clean_title_fragment(raw_series_no_year)
            if not series_name:
                series_name = _clean_title_fragment(cleaned_stem[match.end() :]) or cleaned_stem
            display_title = f"{series_name} S{season:02d}E{episode:02d}"
            return ParsedFilename(
                display_title=display_title,
                media_type="series",
                series_name=series_name,
                season_number=season,
                episode_number=episode,
                year=year,
            )

    # 1b. Check "<Series> <Season>-<Episode>" format (e.g., "Suits 1-1")
    has_series_tag = bool(_LEADING_SERIES_TAG_RE.search(cleaned_stem))
    for match in _DASH_SEASON_EP_RE.finditer(cleaned_stem):
        pair = _is_valid_dash_episode_match(
            cleaned_stem,
            match,
            has_series_tag=has_series_tag,
            sibling_names=sibling_names,
        )
        if pair is None:
            continue
        season, episode = pair
        raw_series = cleaned_stem[: match.start(1)]
        raw_series_no_year, year = _extract_year(raw_series)
        series_name = _clean_title_fragment(raw_series_no_year)
        if not series_name and has_series_tag:
            series_name = "Series"
        if not series_name or not _HAS_ALPHA_RE.search(series_name):
            continue
        display_title = f"{series_name} S{season:02d}E{episode:02d}"
        return ParsedFilename(
            display_title=display_title,
            media_type="series",
            series_name=series_name,
            season_number=season,
            episode_number=episode,
            year=year,
        )

    # 2. Movie / standalone video
    # First cut off trailing release noise so year detection isn't tricked by bitrate/codec numbers
    first_noise = _NOISE_REGEX.search(cleaned_stem)
    core = cleaned_stem[: first_noise.start()] if (first_noise and first_noise.start() > 1) else cleaned_stem
    core_no_year, year = _extract_year(core)
    title = _clean_title_fragment(core_no_year)
    if not title:
        title = _clean_title_fragment(cleaned_stem)
    if not title:
        title = _MULTI_SPACE_RE.sub(" ", cleaned_stem.replace("_", " ").replace(".", " ")).strip() or cleaned_stem

    return ParsedFilename(
        display_title=title,
        media_type="movie",
        series_name="",
        season_number=None,
        episode_number=None,
        year=year,
    )


def parse_filename(
    filename_or_path: str | Path,
    *,
    sibling_names: Iterable[str] | None = None,
) -> ParsedFilename:
    """Parse a video filename or path into movie/series metadata."""
    p = Path(filename_or_path)
    stem = p.stem.strip()
    if sibling_names is None and _DASH_SEASON_EP_RE.search(stem):
        try:
            if p.parent.exists() and p.parent.is_dir():
                sibling_names = [
                    child.name
                    for child in p.parent.iterdir()
                    if child.is_file() and child.name != p.name
                ][:64]
        except OSError:
            sibling_names = None
    return _parse_stem(stem, sibling_names=sibling_names)


def parse_search_query(raw_query: str) -> ParsedFilename:
    """Parse a raw search input string (preserving internal dots like 'Mr. Robot 1-1')."""
    text = (raw_query or "").strip()
    if not text:
        return ParsedFilename(display_title="")
    lower = text.lower()
    for ext in config.SUPPORTED_VIDEO_EXTS:
        if lower.endswith(ext.lower()):
            text = text[: -len(ext)].strip()
            break
    return _parse_stem(text)
