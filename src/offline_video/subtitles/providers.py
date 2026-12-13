"""No-API-key multi-provider online subtitle search, research filtering, and Best-Match ranking."""

from __future__ import annotations

from contextlib import nullcontext
from pathlib import Path
import re
import struct
from typing import Any, Final
from urllib.parse import quote, urlparse

import httpx

from offline_video.core.models import SubtitleCandidate
from offline_video.core.parser import parse_search_query
from offline_video.subtitles.languages import (
    language_display_name,
    normalize_language_code,
    to_iso639_2b,
)
from offline_video.subtitles.storage import SUPPORTED_SUBTITLE_EXTS, save_subtitle_bytes

DEFAULT_TIMEOUT_SEC: Final[float] = 15.0
OPENSUBTITLES_USER_AGENT: Final[str] = "TemporaryUserAgent"
DEFAULT_USER_AGENT: Final[str] = "OfflineVideo/1.0"

_HASH_CHUNK_BYTES: Final[int] = 65536
_MIN_HASH_FILE_BYTES: Final[int] = _HASH_CHUNK_BYTES * 2

_MOVIE_KINDS: Final[frozenset[str]] = frozenset(
    {"feature", "tv movie", "video", "short", "tv special"}
)
_SERIES_KINDS: Final[frozenset[str]] = frozenset(
    {"tv series", "tv mini series", "tv short"}
)
_TRAILING_YEAR_RE = re.compile(r"\s*\((\d{4})\)\s*$")
_WORD_RE = re.compile(r"[a-z0-9а-яё]+", re.IGNORECASE)
_STOPWORDS: Final[frozenset[str]] = frozenset(
    {"the", "a", "an", "of", "and", "in", "on", "at", "to", "for", "series", "season", "episode"}
)
_RELEASE_MATCH_TOKENS: Final[tuple[str, ...]] = (
    "web-dl",
    "webdl",
    "webrip",
    "web-rip",
    "bluray",
    "blu-ray",
    "bdrip",
    "brrip",
    "hdtv",
    "hdrip",
    "dvdrip",
    "remux",
    "2160p",
    "1080p",
    "720p",
    "480p",
    "x265",
    "h265",
    "hevc",
    "x264",
    "h264",
    "avc",
    "amzn",
    "nf",
    "netflix",
    "dsnp",
    "hmax",
    "atvp",
    "repack",
    "proper",
)
_PROVIDER_ORDER: Final[dict[str, int]] = {
    "opensubtitles": 0,
    "gestdown": 1,
    "stremio": 2,
}


class SubtitleSearchError(Exception):
    """Raised when subtitle search or download fails across providers."""

    def __init__(self, message: str, *, is_offline: bool = False, error_code: str = "") -> None:
        super().__init__(message)
        self.is_offline = is_offline
        self.error_code = error_code


def compute_opensubtitles_hash(file_path: Path | None) -> tuple[str, int] | None:
    """Compute standard 64-bit OpenSubtitles (moviehash_hex, file_size_bytes) or None."""
    if file_path is None:
        return None
    p = Path(file_path)
    try:
        if not p.is_file():
            return None
        file_size = p.stat().st_size
        if file_size < _MIN_HASH_FILE_BYTES:
            return None
        longlong_fmt = "<q"
        longlong_size = struct.calcsize(longlong_fmt)
        total = file_size
        with p.open("rb") as fh:
            for _ in range(_HASH_CHUNK_BYTES // longlong_size):
                chunk = fh.read(longlong_size)
                (val,) = struct.unpack(longlong_fmt, chunk)
                total = (total + val) & 0xFFFFFFFFFFFFFFFF
            fh.seek(max(0, file_size - _HASH_CHUNK_BYTES), 0)
            for _ in range(_HASH_CHUNK_BYTES // longlong_size):
                chunk = fh.read(longlong_size)
                (val,) = struct.unpack(longlong_fmt, chunk)
                total = (total + val) & 0xFFFFFFFFFFFFFFFF
        return f"{total:016x}", int(file_size)
    except OSError:
        return None


def _is_network_exception(exc: BaseException) -> bool:
    return isinstance(
        exc,
        (
            httpx.ConnectError,
            httpx.ConnectTimeout,
            httpx.ReadTimeout,
            httpx.WriteTimeout,
            httpx.PoolTimeout,
            httpx.TimeoutException,
            httpx.NetworkError,
            httpx.TransportError,
            OSError,
        ),
    )


def _request_with_retry(
    client: httpx.Client,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    max_attempts: int = 2,
) -> httpx.Response:
    last_exc: Exception | None = None
    last_resp: httpx.Response | None = None

    for attempt in range(max_attempts):
        try:
            resp = client.get(url, headers=headers)
            if resp.status_code >= 500 and attempt < max_attempts - 1:
                last_resp = resp
                continue
            return resp
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_exc = exc
            if attempt >= max_attempts - 1:
                raise

    if last_resp is not None:
        return last_resp
    if last_exc is not None:
        raise last_exc
    raise RuntimeError("Unexpected retry loop exit")


def _extract_title_and_year(title: str, year: int | None) -> tuple[str, int | None]:
    cleaned = (title or "").strip()
    resolved_year = year
    match = _TRAILING_YEAR_RE.search(cleaned)
    if match:
        if resolved_year is None:
            resolved_year = int(match.group(1))
        cleaned = cleaned[: match.start()].strip()
    return cleaned, resolved_year


def _infer_format_from_url(url: str, default: str = "srt") -> str:
    path = urlparse(url).path.lower()
    for ext in SUPPORTED_SUBTITLE_EXTS:
        if path.endswith(ext):
            return ext.lstrip(".")
    return default


def _significant_tokens(text: str) -> set[str]:
    tokens = {tok.casefold() for tok in _WORD_RE.findall(text or "")}
    return {t for t in tokens if t not in _STOPWORDS and (len(t) > 1 or t.isdigit())}


def _title_overlap_ratio(query_title: str, candidate_title: str) -> float:
    q_tokens = _significant_tokens(query_title)
    c_tokens = _significant_tokens(candidate_title)
    if not q_tokens:
        raw_q = (query_title or "").strip().casefold()
        raw_c = (candidate_title or "").strip().casefold()
        return 1.0 if raw_q and raw_q in raw_c else 0.0
    if not c_tokens:
        return 0.0
    shared = q_tokens & c_tokens
    return len(shared) / len(q_tokens)


def _normalize_imdb_id(raw: Any) -> str:
    s = str(raw or "").strip().lower()
    if not s:
        return ""
    if s.startswith("tt") and s[2:].isdigit():
        return f"tt{int(s[2:]):07d}"
    if s.isdigit() and int(s) > 0:
        return f"tt{int(s):07d}"
    return ""


def _safe_pos_int(raw: Any) -> int | None:
    try:
        val = int(str(raw).strip())
        return val if val > 0 else None
    except (TypeError, ValueError):
        return None


def _safe_pos_float(raw: Any) -> float | None:
    try:
        val = float(str(raw).strip())
        return val if val > 0.0 else None
    except (TypeError, ValueError):
        return None


def _extract_se_from_text(text: str) -> tuple[int, int] | None:
    if not text:
        return None
    parsed = parse_search_query(text)
    if parsed.media_type == "series" and parsed.season_number is not None and parsed.episode_number is not None:
        return parsed.season_number, parsed.episode_number
    return None


def _candidate_matches_target(
    cand: SubtitleCandidate,
    *,
    clean_title: str,
    media_type: str,
    season: int | None,
    episode: int | None,
    require_title_overlap: bool = False,
) -> bool:
    if cand.hash_matched:
        return True

    if media_type == "series" and season is not None and episode is not None:
        target_se = (int(season), int(episode))
        if cand.matched_season is not None and cand.matched_episode is not None:
            if (cand.matched_season, cand.matched_episode) != target_se:
                return False

        rel_se = _extract_se_from_text(cand.release_info)
        if rel_se is not None and rel_se != target_se:
            return False

        title_se = _extract_se_from_text(cand.title)
        if title_se is not None and title_se != target_se:
            return False

        if require_title_overlap:
            # In fallback query searches, require explicit target S/E evidence if any S/E marker exists
            # AND reject unrelated shows that only mention the keyword in an episode title
            best_title_overlap = _title_overlap_ratio(clean_title, cand.title)
            rel_prefix = cand.release_info.split(".")[0] if "." in cand.release_info else cand.release_info
            best_rel_overlap = _title_overlap_ratio(clean_title, rel_prefix)
            if max(best_title_overlap, best_rel_overlap) < 0.6:
                return False
            if cand.matched_season is None and rel_se is None and title_se is None:
                return False
    elif require_title_overlap:
        overlap = max(
            _title_overlap_ratio(clean_title, cand.title),
            _title_overlap_ratio(clean_title, cand.release_info),
        )
        if overlap < 0.5:
            return False

    return True


def resolve_imdb_candidates(
    title: str,
    *,
    media_type: str = "movie",
    year: int | None = None,
    client: httpx.Client,
    limit: int = 5,
) -> list[tuple[str, str, str, str, int | None]]:
    """Query IMDb autocomplete (/suggestion/x/) and return top (tt_id, imdb_num, title, kind, year)."""
    clean_title, resolved_year = _extract_title_and_year(title, year)
    if not clean_title:
        return []

    encoded = quote(clean_title, safe="")
    url = f"https://v3.sg.media-imdb.com/suggestion/x/{encoded}.json"
    resp = _request_with_retry(
        client,
        url,
        headers={"User-Agent": DEFAULT_USER_AGENT, "Accept": "application/json"},
    )
    if resp.status_code >= 400:
        return []

    payload = resp.json()
    entries = payload.get("d") if isinstance(payload, dict) else None
    if not isinstance(entries, list):
        return []

    norm_query = clean_title.casefold()
    is_series = media_type == "series"
    allowed_kinds = _SERIES_KINDS if is_series else _MOVIE_KINDS

    scored: list[tuple[float, tuple[str, str, str, str, int | None]]] = []
    for idx, item in enumerate(entries):
        if not isinstance(item, dict):
            continue
        tt_id = str(item.get("id") or "").strip()
        if not tt_id.startswith("tt") or not tt_id[2:].isdigit():
            continue

        kind = str(item.get("q") or "").strip()
        kind_lower = kind.lower()
        if kind_lower and kind_lower not in allowed_kinds:
            continue

        imdb_num = str(int(tt_id[2:]))
        entry_title = str(item.get("l") or "").strip()
        entry_year_raw = item.get("y")
        entry_year = int(entry_year_raw) if isinstance(entry_year_raw, int) else None

        score = 0.0
        entry_lower = entry_title.casefold()
        if entry_lower == norm_query:
            score += 100.0
        elif entry_lower.startswith(norm_query):
            score += 50.0
        elif norm_query in entry_lower:
            score += 20.0

        if resolved_year is not None and entry_year is not None:
            if entry_year == resolved_year:
                score += 40.0
            elif abs(entry_year - resolved_year) <= 1:
                score += 10.0

        rank_val = item.get("rank")
        if isinstance(rank_val, (int, float)) and rank_val > 0:
            score += min(15.0, 5000.0 / (float(rank_val) + 100.0))
        else:
            score += max(0.0, 10.0 - idx)

        scored.append((score, (tt_id, imdb_num, entry_title, kind, entry_year)))

    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [pair[1] for pair in scored[:limit]]


def _parse_opensubtitles_items(
    data: Any,
    fallback_lang: str,
    fallback_title: str,
    *,
    ui_lang: str = "ru",
    force_hash_matched: bool = False,
) -> list[SubtitleCandidate]:
    if not isinstance(data, list):
        return []

    results: list[SubtitleCandidate] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        if str(item.get("SubBad") or "0").strip() not in ("", "0", "false", "False"):
            continue

        download_url = str(item.get("SubDownloadLink") or "").strip()
        if not download_url:
            continue

        raw_lang = str(item.get("ISO639") or item.get("SubLanguageID") or fallback_lang)
        lang_code = normalize_language_code(raw_lang)
        if lang_code == "und":
            lang_code = fallback_lang

        fmt = str(item.get("SubFormat") or "srt").strip().lower().lstrip(".")
        if f".{fmt}" not in SUPPORTED_SUBTITLE_EXTS:
            fmt = "srt"

        title_str = str(
            item.get("MovieName")
            or item.get("MovieReleaseName")
            or item.get("SubFileName")
            or fallback_title
        ).strip()
        release_info = str(item.get("MovieReleaseName") or item.get("SubFileName") or "").strip()

        try:
            rating = float(item.get("SubRating") or 0.0)
        except (TypeError, ValueError):
            rating = 0.0

        imdb_id = _normalize_imdb_id(item.get("IDMovieImdb"))
        matched_season = _safe_pos_int(item.get("SeriesSeason"))
        matched_episode = _safe_pos_int(item.get("SeriesEpisode"))
        if matched_season is None or matched_episode is None:
            parsed_se = _extract_se_from_text(release_info) or _extract_se_from_text(title_str)
            if parsed_se is not None:
                matched_season, matched_episode = parsed_se

        fps = _safe_pos_float(item.get("MovieFPS"))
        matched_by = str(item.get("MatchedBy") or "").strip().lower()
        hash_matched = force_hash_matched or (matched_by == "moviehash")

        results.append(
            SubtitleCandidate(
                provider="opensubtitles",
                language_code=lang_code,
                language_label=language_display_name(lang_code, ui_lang=ui_lang),
                title=title_str,
                download_url=download_url,
                file_format=fmt,
                release_info=release_info,
                rating=rating,
                imdb_id=imdb_id,
                matched_season=matched_season,
                matched_episode=matched_episode,
                fps=fps,
                hash_matched=hash_matched,
            )
        )
    return results


def _search_opensubtitles_rest(
    client: httpx.Client,
    *,
    clean_title: str,
    target_languages: list[str],
    imdb_candidates: list[tuple[str, str, str, str, int | None]],
    media_type: str,
    season: int | None,
    episode: int | None,
    os_hash_pair: tuple[str, int] | None = None,
    selected_imdb_id: str = "",
    ui_lang: str = "ru",
) -> tuple[list[SubtitleCandidate], bool, bool, bool]:
    """Return (candidates, any_succeeded, had_network_error, had_server_error)."""
    headers = {
        "User-Agent": OPENSUBTITLES_USER_AGENT,
        "Accept": "application/json",
    }
    candidates: list[SubtitleCandidate] = []
    any_succeeded = False
    had_network_error = False
    had_server_error = False

    norm_selected_imdb = _normalize_imdb_id(selected_imdb_id)
    ordered_imdb = list(imdb_candidates)
    if norm_selected_imdb:
        sel_num = str(int(norm_selected_imdb[2:]))
        ordered_imdb = [(norm_selected_imdb, sel_num, clean_title, "", None)] + [
            c for c in imdb_candidates if c[0] != norm_selected_imdb
        ]

    for lang_code in target_languages:
        lang_2b = to_iso639_2b(lang_code)
        if lang_2b == "und":
            continue

        lang_hits: list[SubtitleCandidate] = []

        # 1. Exact 64-bit OpenSubtitles moviehash + moviebytesize lookup (alphabetical path segments)
        if os_hash_pair is not None:
            os_hash, byte_size = os_hash_pair
            hash_url = (
                f"https://rest.opensubtitles.org/search/"
                f"moviebytesize-{int(byte_size)}/moviehash-{os_hash}/sublanguageid-{lang_2b}"
            )
            try:
                resp = _request_with_retry(client, hash_url, headers=headers)
                if resp.status_code >= 500:
                    had_server_error = True
                else:
                    any_succeeded = True
                    if resp.status_code == 200:
                        try:
                            hash_parsed = _parse_opensubtitles_items(
                                resp.json(),
                                lang_code,
                                clean_title,
                                ui_lang=ui_lang,
                                force_hash_matched=True,
                            )
                        except ValueError:
                            hash_parsed = []
                        lang_hits.extend(hash_parsed)
            except Exception as exc:
                if _is_network_exception(exc):
                    had_network_error = True
                else:
                    had_server_error = True

        # 2. IMDb-scoped lookup across resolved candidates (filtering before breaking)
        imdb_hits: list[SubtitleCandidate] = []
        for tt_id, imdb_num, _cand_title, _kind, _cand_year in ordered_imdb[: (1 if norm_selected_imdb else 3)]:
            if media_type == "series" and season is not None and episode is not None:
                url = (
                    f"https://rest.opensubtitles.org/search/"
                    f"episode-{int(episode)}/imdbid-{imdb_num}/season-{int(season)}/"
                    f"sublanguageid-{lang_2b}"
                )
            else:
                url = f"https://rest.opensubtitles.org/search/imdbid-{imdb_num}/sublanguageid-{lang_2b}"

            try:
                resp = _request_with_retry(client, url, headers=headers)
            except Exception as exc:
                if _is_network_exception(exc):
                    had_network_error = True
                else:
                    had_server_error = True
                continue

            if resp.status_code >= 500:
                had_server_error = True
                continue
            any_succeeded = True
            if resp.status_code == 200:
                try:
                    parsed = _parse_opensubtitles_items(
                        resp.json(), lang_code, clean_title, ui_lang=ui_lang
                    )
                except ValueError:
                    parsed = []
                filtered = [
                    c
                    for c in parsed
                    if _candidate_matches_target(
                        c,
                        clean_title=clean_title,
                        media_type=media_type,
                        season=season,
                        episode=episode,
                        require_title_overlap=False,
                    )
                ]
                if filtered:
                    for c in filtered:
                        # OpenSubtitles episode queries return the episode's own IMDb ID;
                        # preserve the queried series/movie tt_id when it differs so scoring aligns.
                        if not c.imdb_id or (media_type == "series" and c.imdb_id != tt_id):
                            c.imdb_id = tt_id
                    imdb_hits.extend(filtered)
                    break

        lang_hits.extend(imdb_hits)

        # 3. Safe query fallback (with episode/season constraints + strict title/S/E validation)
        if not lang_hits and clean_title and not norm_selected_imdb:
            if media_type == "series" and season is not None and episode is not None:
                query_url = (
                    f"https://rest.opensubtitles.org/search/"
                    f"episode-{int(episode)}/query-{quote(clean_title, safe='')}/"
                    f"season-{int(season)}/sublanguageid-{lang_2b}"
                )
            else:
                query_url = (
                    f"https://rest.opensubtitles.org/search/"
                    f"query-{quote(clean_title, safe='')}/sublanguageid-{lang_2b}"
                )
            try:
                resp = _request_with_retry(client, query_url, headers=headers)
                if resp.status_code >= 500:
                    had_server_error = True
                else:
                    any_succeeded = True
                    if resp.status_code == 200:
                        try:
                            raw_fallback = _parse_opensubtitles_items(
                                resp.json(), lang_code, clean_title, ui_lang=ui_lang
                            )
                        except ValueError:
                            raw_fallback = []
                        lang_hits.extend(
                            c
                            for c in raw_fallback
                            if _candidate_matches_target(
                                c,
                                clean_title=clean_title,
                                media_type=media_type,
                                season=season,
                                episode=episode,
                                require_title_overlap=True,
                            )
                        )
            except Exception as exc:
                if _is_network_exception(exc):
                    had_network_error = True
                else:
                    had_server_error = True

        candidates.extend(lang_hits)

    return candidates, any_succeeded, had_network_error, had_server_error


def _search_stremio(
    client: httpx.Client,
    *,
    clean_title: str,
    target_set: set[str],
    imdb_candidates: list[tuple[str, str, str, str, int | None]],
    media_type: str,
    season: int | None,
    episode: int | None,
    selected_imdb_id: str = "",
    ui_lang: str = "ru",
) -> tuple[list[SubtitleCandidate], bool, bool, bool]:
    norm_selected = _normalize_imdb_id(selected_imdb_id)
    ordered_imdb = list(imdb_candidates)
    if norm_selected:
        sel_num = str(int(norm_selected[2:]))
        ordered_imdb = [(norm_selected, sel_num, clean_title, "", None)] + [
            c for c in imdb_candidates if c[0] != norm_selected
        ]
    if not ordered_imdb:
        return [], False, False, False

    headers = {"User-Agent": DEFAULT_USER_AGENT, "Accept": "application/json"}
    candidates: list[SubtitleCandidate] = []
    any_succeeded = False
    had_network_error = False
    had_server_error = False

    is_series = media_type == "series" and season is not None and episode is not None

    for tt_id, _imdb_num, cand_title, _kind, _cand_year in ordered_imdb[: (1 if norm_selected else 3)]:
        if is_series:
            url = f"https://opensubtitles-v3.strem.io/subtitles/series/{tt_id}:{int(season)}:{int(episode)}.json"
        else:
            url = f"https://opensubtitles-v3.strem.io/subtitles/movie/{tt_id}.json"

        try:
            resp = _request_with_retry(client, url, headers=headers)
        except Exception as exc:
            if _is_network_exception(exc):
                had_network_error = True
            else:
                had_server_error = True
            continue

        if resp.status_code >= 500:
            had_server_error = True
            continue

        any_succeeded = True
        if resp.status_code != 200:
            continue

        try:
            payload = resp.json()
        except ValueError:
            continue

        items = payload.get("subtitles") if isinstance(payload, dict) else None
        if not isinstance(items, list):
            continue

        matched: list[SubtitleCandidate] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            dl_url = str(item.get("url") or "").strip()
            if not dl_url:
                continue
            lang_code = normalize_language_code(str(item.get("lang") or ""))
            if lang_code not in target_set:
                continue

            fmt = _infer_format_from_url(dl_url, default="srt")
            matched.append(
                SubtitleCandidate(
                    provider="stremio",
                    language_code=lang_code,
                    language_label=language_display_name(lang_code, ui_lang=ui_lang),
                    title=cand_title or clean_title,
                    download_url=dl_url,
                    file_format=fmt,
                    release_info=str(item.get("id") or ""),
                    rating=0.0,
                    imdb_id=tt_id,
                    matched_season=int(season) if is_series and season is not None else None,
                    matched_episode=int(episode) if is_series and episode is not None else None,
                )
            )

        if matched:
            candidates.extend(matched)
            break

    return candidates, any_succeeded, had_network_error, had_server_error


def _pick_best_gestdown_show(shows: list[Any], clean_title: str) -> dict[str, Any] | None:
    norm_query = clean_title.casefold()
    best_show: dict[str, Any] | None = None
    best_score = -1.0

    for show in shows:
        if not isinstance(show, dict):
            continue
        name = str(show.get("name") or "").strip()
        if not name:
            continue
        name_cf = name.casefold()
        score = _title_overlap_ratio(clean_title, name)
        if name_cf == norm_query:
            score += 2.0
        elif name_cf.startswith(norm_query):
            score += 0.5
        if score > best_score:
            best_score = score
            best_show = show

    if best_show is None or _title_overlap_ratio(clean_title, str(best_show.get("name") or "")) < 0.5:
        return None
    return best_show


def _search_gestdown(
    client: httpx.Client,
    *,
    clean_title: str,
    target_languages: list[str],
    season: int,
    episode: int,
    ui_lang: str = "ru",
) -> tuple[list[SubtitleCandidate], bool, bool, bool]:
    if not clean_title:
        return [], False, False, False

    headers = {"User-Agent": DEFAULT_USER_AGENT, "Accept": "application/json"}
    search_url = f"https://api.gestdown.info/shows/search/{quote(clean_title, safe='')}"

    try:
        search_resp = _request_with_retry(client, search_url, headers=headers)
    except Exception as exc:
        return [], False, _is_network_exception(exc), not _is_network_exception(exc)

    if search_resp.status_code >= 500:
        return [], False, False, True
    if search_resp.status_code != 200:
        return [], True, False, False

    try:
        search_data = search_resp.json()
    except ValueError:
        return [], True, False, False

    shows = search_data.get("shows") if isinstance(search_data, dict) else None
    if not isinstance(shows, list) or not shows:
        return [], True, False, False

    chosen_show = _pick_best_gestdown_show(shows, clean_title)
    if chosen_show is None:
        return [], True, False, False

    show_id = chosen_show.get("id")
    if not show_id:
        return [], True, False, False

    show_name = str(chosen_show.get("name") or clean_title).strip()
    candidates: list[SubtitleCandidate] = []
    any_succeeded = True
    had_network_error = False
    had_server_error = False

    for lang_code in target_languages:
        subs_url = (
            f"https://api.gestdown.info/subtitles/get/{show_id}/{int(season)}/{int(episode)}/{lang_code}"
        )
        try:
            subs_resp = _request_with_retry(client, subs_url, headers=headers)
        except Exception as exc:
            if _is_network_exception(exc):
                had_network_error = True
            else:
                had_server_error = True
            continue

        if subs_resp.status_code >= 500:
            had_server_error = True
            continue
        any_succeeded = True
        if subs_resp.status_code != 200:
            continue

        try:
            subs_data = subs_resp.json()
        except ValueError:
            continue

        matching = subs_data.get("matchingSubtitles") if isinstance(subs_data, dict) else None
        if not isinstance(matching, list):
            continue

        for sub in matching:
            if not isinstance(sub, dict):
                continue
            dl_uri = str(sub.get("downloadUri") or "").strip()
            if not dl_uri:
                continue
            if dl_uri.startswith("http://") or dl_uri.startswith("https://"):
                dl_url = dl_uri
            else:
                dl_url = f"https://api.gestdown.info{dl_uri if dl_uri.startswith('/') else '/' + dl_uri}"

            release_info = str(sub.get("version") or sub.get("release") or "").strip()
            cand = SubtitleCandidate(
                provider="gestdown",
                language_code=lang_code,
                language_label=language_display_name(lang_code, ui_lang=ui_lang),
                title=f"{show_name} S{int(season):02d}E{int(episode):02d}",
                download_url=dl_url,
                file_format="srt",
                release_info=release_info,
                rating=0.0,
                matched_season=int(season),
                matched_episode=int(episode),
            )
            if _candidate_matches_target(
                cand,
                clean_title=clean_title,
                media_type="series",
                season=season,
                episode=episode,
                require_title_overlap=False,
            ):
                candidates.append(cand)

    return candidates, any_succeeded, had_network_error, had_server_error


def _extract_release_tokens(text: str) -> set[str]:
    low = (text or "").lower()
    found = {tok for tok in _RELEASE_MATCH_TOKENS if tok in low}
    # Normalize hyphen variants
    if "web-dl" in found or "webdl" in found:
        found.add("web-dl")
    if "web-rip" in found or "webrip" in found:
        found.add("webrip")
    if "blu-ray" in found or "bluray" in found:
        found.add("bluray")
    return found


def score_subtitle_candidate(
    cand: SubtitleCandidate,
    *,
    clean_title: str,
    media_type: str,
    season: int | None,
    episode: int | None,
    target_imdb_id: str = "",
    original_filename: str = "",
    video_fps: float = 0.0,
    ui_lang: str = "ru",
) -> None:
    """Compute confidence_score (0..100), confidence_tier, and concise match_reasons in-place."""
    is_en = (ui_lang or "ru").strip().lower() == "en"
    score = 0.0
    reasons: list[str] = []

    if cand.hash_matched:
        score += 55.0
        reasons.append("Exact File Hash" if is_en else "Точный хеш файла")

    if target_imdb_id and cand.imdb_id and cand.imdb_id == target_imdb_id:
        score += 25.0
    elif cand.imdb_id:
        score += 12.0

    if media_type == "series" and season is not None and episode is not None:
        target_se = (int(season), int(episode))
        rel_se = _extract_se_from_text(cand.release_info)
        if cand.matched_season == target_se[0] and cand.matched_episode == target_se[1]:
            if cand.provider == "opensubtitles" or rel_se == target_se:
                score += 25.0
            else:
                score += 15.0
            reasons.append(f"S{target_se[0]:02d}E{target_se[1]:02d}")
        elif rel_se == target_se:
            score += 22.0
            reasons.append(f"S{target_se[0]:02d}E{target_se[1]:02d}")
    else:
        overlap = max(
            _title_overlap_ratio(clean_title, cand.title),
            _title_overlap_ratio(clean_title, cand.release_info),
        )
        if overlap >= 0.8:
            score += 24.0

    title_overlap = max(
        _title_overlap_ratio(clean_title, cand.title),
        _title_overlap_ratio(clean_title, cand.release_info),
    )
    if title_overlap >= 0.99:
        score += 15.0
        reasons.append("Title Match" if is_en else "Точное название")
    elif title_overlap >= 0.5:
        score += 8.0

    if original_filename and cand.release_info:
        src_tokens = _extract_release_tokens(original_filename)
        sub_tokens = _extract_release_tokens(cand.release_info)
        shared_rel = src_tokens & sub_tokens
        if shared_rel:
            score += min(10.0, 4.0 * len(shared_rel))
            reasons.append("Release Match" if is_en else "Совпадение релиза")

    if video_fps > 0.0 and cand.fps is not None and cand.fps > 0.0:
        diff = abs(video_fps - cand.fps)
        if diff <= 0.06:
            score += 5.0
            reasons.append(f"{cand.fps:g} FPS")
        elif diff >= 0.5:
            score -= 15.0
            reasons.append("FPS mismatch" if is_en else "Другой FPS")

    if cand.rating > 0.0:
        score += min(5.0, cand.rating / 2.0)

    if not reasons:
        reasons.append(cand.provider)

    bounded = max(0.0, min(100.0, round(score, 1)))
    cand.confidence_score = bounded
    if bounded >= 85.0:
        cand.confidence_tier = "exact"
    elif bounded >= 65.0:
        cand.confidence_tier = "high"
    elif bounded >= 40.0:
        cand.confidence_tier = "medium"
    else:
        cand.confidence_tier = "low"
    cand.match_reasons = reasons[:4]


def search_subtitles(
    title: str,
    target_languages: list[str],
    *,
    media_type: str = "movie",
    season: int | None = None,
    episode: int | None = None,
    year: int | None = None,
    file_path: Path | None = None,
    file_size_bytes: int = 0,
    duration_sec: float = 0.0,
    fps: float = 0.0,
    original_filename: str = "",
    selected_imdb_id: str = "",
    ui_lang: str = "ru",
    out_imdb_candidates: list[tuple[str, str, str, str, int | None]] | None = None,
    client: httpx.Client | None = None,
) -> list[SubtitleCandidate]:
    """Search online subtitle providers without API keys and return ranked Best-Match candidates."""
    del file_size_bytes, duration_sec  # reserved for provider heuristics & future matchers
    clean_title, resolved_year = _extract_title_and_year(title, year)
    os_hash_pair = compute_opensubtitles_hash(file_path)
    if not clean_title and os_hash_pair is None:
        return []

    norm_langs: list[str] = []
    for raw_lang in target_languages:
        code = normalize_language_code(raw_lang)
        if code != "und" and code not in norm_langs:
            norm_langs.append(code)
    if not norm_langs:
        return []

    target_set = set(norm_langs)
    norm_media = "series" if media_type == "series" else "movie"
    norm_selected_imdb = _normalize_imdb_id(selected_imdb_id)

    client_ctx = (
        nullcontext(client)
        if client is not None
        else httpx.Client(timeout=DEFAULT_TIMEOUT_SEC, follow_redirects=True)
    )

    with client_ctx as http_client:
        imdb_candidates: list[tuple[str, str, str, str, int | None]] = []
        imdb_network_err = False
        if clean_title:
            try:
                imdb_candidates = resolve_imdb_candidates(
                    clean_title,
                    media_type=norm_media,
                    year=resolved_year,
                    client=http_client,
                )
            except Exception as exc:
                if _is_network_exception(exc):
                    imdb_network_err = True

        if out_imdb_candidates is not None and imdb_candidates:
            out_imdb_candidates.clear()
            out_imdb_candidates.extend(imdb_candidates)

        os_hits, os_ok, os_net_err, os_srv_err = _search_opensubtitles_rest(
            http_client,
            clean_title=clean_title,
            target_languages=norm_langs,
            imdb_candidates=imdb_candidates,
            media_type=norm_media,
            season=season,
            episode=episode,
            os_hash_pair=os_hash_pair,
            selected_imdb_id=norm_selected_imdb,
            ui_lang=ui_lang,
        )

        st_hits, st_ok, st_net_err, st_srv_err = _search_stremio(
            http_client,
            clean_title=clean_title,
            target_set=target_set,
            imdb_candidates=imdb_candidates,
            media_type=norm_media,
            season=season,
            episode=episode,
            selected_imdb_id=norm_selected_imdb,
            ui_lang=ui_lang,
        )

        gd_hits: list[SubtitleCandidate] = []
        gd_ok = False
        gd_net_err = False
        gd_srv_err = False
        if norm_media == "series" and season is not None and episode is not None:
            gd_hits, gd_ok, gd_net_err, gd_srv_err = _search_gestdown(
                http_client,
                clean_title=clean_title,
                target_languages=norm_langs,
                season=season,
                episode=episode,
                ui_lang=ui_lang,
            )

    any_provider_ok = os_ok or st_ok or gd_ok
    any_network_err = imdb_network_err or os_net_err or st_net_err or gd_net_err
    any_server_err = os_srv_err or st_srv_err or gd_srv_err

    if not any_provider_ok:
        if any_network_err and not any_server_err:
            raise SubtitleSearchError(
                "Нет подключения к сети или серверы субтитров недоступны.",
                is_offline=True,
                error_code="offline",
            )
        if any_network_err:
            raise SubtitleSearchError(
                "Серверы субтитров недоступны.",
                is_offline=True,
                error_code="offline",
            )
        if any_server_err:
            raise SubtitleSearchError(
                "Серверы субтитров временно недоступны.",
                is_offline=False,
                error_code="server_unavailable",
            )

    deduped: dict[tuple[str, str], SubtitleCandidate] = {}
    for cand in (*os_hits, *gd_hits, *st_hits):
        key = (cand.download_url.strip(), cand.language_code)
        existing = deduped.get(key)
        if existing is None:
            deduped[key] = cand
        else:
            if cand.hash_matched:
                existing.hash_matched = True
            if cand.rating > existing.rating:
                existing.rating = cand.rating
            if not existing.imdb_id and cand.imdb_id:
                existing.imdb_id = cand.imdb_id

    primary_imdb = norm_selected_imdb or (imdb_candidates[0][0] if imdb_candidates else "")
    for cand in deduped.values():
        score_subtitle_candidate(
            cand,
            clean_title=clean_title,
            media_type=norm_media,
            season=season,
            episode=episode,
            target_imdb_id=primary_imdb,
            original_filename=original_filename or (file_path.name if file_path else ""),
            video_fps=fps,
            ui_lang=ui_lang,
        )

    lang_rank = {code: idx for idx, code in enumerate(norm_langs)}
    ordered = sorted(
        deduped.values(),
        key=lambda c: (
            lang_rank.get(c.language_code, 999),
            -c.confidence_score,
            -c.rating,
            _PROVIDER_ORDER.get(c.provider, 99),
        ),
    )

    best_marked_langs: set[str] = set()
    for cand in ordered:
        cand.is_best_match = False
        if cand.language_code not in best_marked_langs and cand.confidence_score >= 60.0:
            cand.is_best_match = True
            best_marked_langs.add(cand.language_code)

    return ordered


def fetch_subtitle_raw_bytes(
    candidate: SubtitleCandidate,
    *,
    client: httpx.Client | None = None,
) -> bytes:
    """Download raw subtitle (or subtitle archive) bytes for a candidate."""
    if not candidate.download_url:
        raise SubtitleSearchError(
            "У выбранных субтитров отсутствует ссылка для загрузки.",
            error_code="missing_url",
        )

    is_opensubtitles = (
        candidate.provider == "opensubtitles"
        or "opensubtitles.org" in candidate.download_url.lower()
    )
    headers = {
        "User-Agent": OPENSUBTITLES_USER_AGENT if is_opensubtitles else DEFAULT_USER_AGENT
    }

    client_ctx = (
        nullcontext(client)
        if client is not None
        else httpx.Client(timeout=DEFAULT_TIMEOUT_SEC, follow_redirects=True)
    )

    try:
        with client_ctx as http_client:
            resp = _request_with_retry(http_client, candidate.download_url, headers=headers)
            resp.raise_for_status()
            return resp.content
    except httpx.HTTPStatusError as exc:
        raise SubtitleSearchError(
            f"Ошибка загрузки субтитров (HTTP {exc.response.status_code}).",
            is_offline=False,
            error_code="http_error",
        ) from exc
    except Exception as exc:
        if _is_network_exception(exc):
            raise SubtitleSearchError(
                "Не удалось загрузить субтитры: отсутствует подключение к сети.",
                is_offline=True,
                error_code="offline",
            ) from exc
        raise SubtitleSearchError(
            f"Ошибка загрузки субтитров: {exc}",
            is_offline=False,
            error_code="download_error",
        ) from exc


def download_subtitle(
    candidate: SubtitleCandidate,
    video_id: int,
    subtitles_dir: Path | None = None,
    *,
    client: httpx.Client | None = None,
) -> tuple[Path, str]:
    """Download, validate, decode, and store a subtitle candidate locally."""
    raw_bytes = fetch_subtitle_raw_bytes(candidate, client=client)
    ext_hint = f".{candidate.file_format.lstrip('.')}" if candidate.file_format else ".srt"
    title_hint = candidate.title or candidate.release_info or "subtitle"
    return save_subtitle_bytes(
        raw_bytes,
        video_id=video_id,
        language_code=candidate.language_code,
        title=title_hint,
        ext_hint=ext_hint,
        subtitles_dir=subtitles_dir,
        target_season=candidate.matched_season,
        target_episode=candidate.matched_episode,
    )
