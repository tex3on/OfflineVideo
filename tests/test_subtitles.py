from __future__ import annotations

import gzip
import io
import json
import shutil
import time
import zipfile
from pathlib import Path

import httpx
import pytest
from PySide6.QtCore import QCoreApplication

from offline_video.core.library_service import LibraryService
from offline_video.core.models import SubtitleCandidate
from offline_video.media.player_engine import PlayerEngine
from offline_video.subtitles.languages import (
    normalize_language_code,
    parse_audio_track_input,
    suggest_subtitle_languages,
    to_iso639_2b,
    to_iso639_2t,
)
from offline_video.subtitles.providers import (
    SubtitleSearchError,
    compute_opensubtitles_hash,
    download_subtitle,
    search_subtitles,
)
from offline_video.subtitles.storage import inspect_subtitle_timing, validate_and_decode_subtitle


def _wait_until(predicate, timeout_sec: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout_sec
    while time.monotonic() < deadline:
        QCoreApplication.processEvents()
        if predicate():
            return True
        time.sleep(0.025)
    QCoreApplication.processEvents()
    return bool(predicate())


def test_language_normalization_and_pairing_rules() -> None:
    bilingual = parse_audio_track_input("дорожка (рус-англ)")
    assert bilingual.is_bilingual_ru_en is True
    assert bilingual.codes == ["ru", "en"]
    assert suggest_subtitle_languages("дорожка (рус-англ)") == ["en"]
    assert suggest_subtitle_languages("Русский") == ["en"]
    assert suggest_subtitle_languages("") == ["en"]

    for eng in ("English", "английская", "англ", "eng"):
        parsed = parse_audio_track_input(eng)
        assert parsed.codes == ["en"]
        assert suggest_subtitle_languages(eng) == ["en"]

    for jpn in ("Japanese", "японская", "японский", "日本語"):
        parsed = parse_audio_track_input(jpn)
        assert parsed.codes == ["ja"]
        assert suggest_subtitle_languages(jpn) == ["ja", "en"]

    for fre in ("French", "французская", "французский", "français"):
        parsed = parse_audio_track_input(fre)
        assert parsed.codes == ["fr"]
        assert suggest_subtitle_languages(fre) == ["fr", "en"]

    assert to_iso639_2b("fr") == "fre"
    assert to_iso639_2t("fr") == "fra"
    assert to_iso639_2b("de") == "ger"
    assert to_iso639_2t("de") == "deu"
    assert normalize_language_code("fra") == "fr"
    assert normalize_language_code("fre") == "fr"
    assert normalize_language_code("pob") == "pt"


def test_mocked_imdb_cyrillic_opensubtitles_gzip_cp1251_and_stremio_fra(
    isolated_env: dict[str, Path],
) -> None:
    seen_urls: list[str] = []
    srt_cp1251 = (
        "1\r\n00:00:01,000 --> 00:00:04,000\r\nПривет, брат!\r\n"
    ).encode("cp1251")
    srt_gz = gzip.compress(srt_cp1251)

    ass_text = (
        "[Script Info]\nTitle: French ASS\nScriptType: v4.00+\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        "Dialogue: 0,0:00:01.00,0:00:04.00,Default,,0,0,0,,Bonjour Amelie\n"
    ).encode("utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        seen_urls.append(url)
        host = request.url.host

        if host == "v3.sg.media-imdb.com":
            assert "/suggestion/x/" in request.url.path
            return httpx.Response(
                200,
                json={
                    "d": [
                        {
                            "id": "tt0118767",
                            "l": "Брат",
                            "q": "feature",
                            "y": 1997,
                        }
                    ]
                },
            )

        if host == "rest.opensubtitles.org":
            if "sublanguageid-rus" in url:
                return httpx.Response(
                    200,
                    json=[
                        {
                            "SubFileName": "Brat.1997.RU.srt",
                            "SubLanguageID": "rus",
                            "SubFormat": "srt",
                            "SubDownloadLink": "https://dl.opensubtitles.org/brat_ru.srt.gz",
                            "SubRating": "9.0",
                        }
                    ],
                )
            return httpx.Response(200, json=[])

        if url == "https://dl.opensubtitles.org/brat_ru.srt.gz":
            return httpx.Response(200, content=srt_gz)

        if url == "https://opensubtitles-v3.strem.io/subtitles/fr-1.ass":
            return httpx.Response(200, content=ass_text)

        if host == "opensubtitles-v3.strem.io":
            return httpx.Response(
                200,
                json={
                    "subtitles": [
                        {
                            "id": "strem-fr-1",
                            "lang": "fra",
                            "url": "https://opensubtitles-v3.strem.io/subtitles/fr-1.ass",
                        }
                    ]
                },
            )

        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport) as client:
        candidates = search_subtitles(
            "Брат",
            ["ru", "fr"],
            media_type="movie",
            client=client,
        )
        assert any("/suggestion/x/" in u for u in seen_urls)
        assert any("imdbid-118767" in u for u in seen_urls)
        langs = {c.language_code for c in candidates}
        assert "ru" in langs
        assert "fr" in langs

        ru_cand = next(c for c in candidates if c.language_code == "ru")
        fr_cand = next(c for c in candidates if c.language_code == "fr")

        ru_path, ru_ext = download_subtitle(
            ru_cand,
            video_id=10,
            subtitles_dir=isolated_env["subtitles_dir"],
            client=client,
        )
        assert ru_ext == ".srt"
        assert ru_path.exists()
        assert "Привет, брат!" in ru_path.read_text(encoding="utf-8")

        fr_path, fr_ext = download_subtitle(
            fr_cand,
            video_id=10,
            subtitles_dir=isolated_env["subtitles_dir"],
            client=client,
        )
        assert fr_ext == ".ass"
        assert fr_path.exists()
        assert "Bonjour Amelie" in fr_path.read_text(encoding="utf-8")


def test_mocked_gestdown_series_zip_extraction_and_html_rejection(
    isolated_env: dict[str, Path],
) -> None:
    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w") as zf:
        zf.writestr("notes.txt", "release info")
        zf.writestr(
            "Severance.S01E01.EN.srt",
            "1\n00:00:01,000 --> 00:00:03,000\nWelcome to Lumon\n",
        )
    zip_bytes = zip_buf.getvalue()

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        host = request.url.host

        if host == "v3.sg.media-imdb.com":
            return httpx.Response(200, json={"d": []})
        if host == "rest.opensubtitles.org":
            return httpx.Response(200, json=[])
        if host == "api.gestdown.info":
            if "/shows/search/" in url:
                return httpx.Response(
                    200,
                    json={"shows": [{"id": "show-123", "name": "Severance"}]},
                )
            if "/subtitles/get/show-123/1/1/en" in url:
                return httpx.Response(
                    200,
                    json={
                        "matchingSubtitles": [
                            {
                                "subtitleId": "sub-999",
                                "version": "WEB-DL",
                                "downloadUri": "/subtitles/download/sub-999",
                            }
                        ]
                    },
                )
            if "/subtitles/download/sub-999" in url:
                return httpx.Response(200, content=zip_bytes)
        if url == "https://bad.example.com/captcha.srt":
            return httpx.Response(
                200,
                content=b"<!DOCTYPE html><html><head><title>Just a moment...</title></head><body>Captcha</body></html>",
            )
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        cands = search_subtitles(
            "Severance",
            ["en"],
            media_type="series",
            season=1,
            episode=1,
            client=client,
        )
        assert len(cands) >= 1
        path, ext = download_subtitle(
            cands[0],
            video_id=20,
            subtitles_dir=isolated_env["subtitles_dir"],
            client=client,
        )
        assert ext == ".srt"
        assert "Welcome to Lumon" in path.read_text(encoding="utf-8")

        # HTML captcha rejection
        bad_cand = SubtitleCandidate(
            provider="test",
            language_code="en",
            language_label="English",
            title="Captcha",
            download_url="https://bad.example.com/captcha.srt",
        )
        with pytest.raises(Exception):
            download_subtitle(
                bad_cand,
                video_id=20,
                subtitles_dir=isolated_env["subtitles_dir"],
                client=client,
            )

    with pytest.raises(Exception):
        validate_and_decode_subtitle(b"<html><head><title>Blocked</title></head></html>")


def test_offline_search_raises_is_offline_true() -> None:
    def failing_handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("Network unreachable", request=request)

    with httpx.Client(transport=httpx.MockTransport(failing_handler)) as client:
        with pytest.raises(SubtitleSearchError) as exc_info:
            search_subtitles("Inception", ["en", "ru"], client=client)
        assert exc_info.value.is_offline is True


def test_end_to_end_download_save_and_offline_playback_after_restart(
    qapp,
    media_fixtures: dict[str, Path],
    library_service: LibraryService,
    isolated_env: dict[str, Path],
) -> None:
    mkv_copy = isolated_env["tmp_path"] / "offline_sub_test.mkv"
    shutil.copy2(media_fixtures["multi_track_mkv"], mkv_copy)
    item = library_service.add_file(mkv_copy)

    srt_payload = b"1\n00:00:00,500 --> 00:00:03,500\nOffline saved subtitle works\n"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "v3.sg.media-imdb.com":
            return httpx.Response(200, json={"d": [{"id": "tt1375666", "l": "Inception", "q": "feature"}]})
        if request.url.host == "rest.opensubtitles.org":
            if "sublanguageid-rus" in str(request.url):
                return httpx.Response(
                    200,
                    json=[
                        {
                            "SubFileName": "Inception.RU.srt",
                            "SubLanguageID": "rus",
                            "SubFormat": "srt",
                            "SubDownloadLink": "https://dl.opensubtitles.org/inc_ru.srt",
                        }
                    ],
                )
            return httpx.Response(200, json=[])
        if request.url.host == "opensubtitles-v3.strem.io":
            return httpx.Response(200, json={"subtitles": []})
        if str(request.url) == "https://dl.opensubtitles.org/inc_ru.srt":
            return httpx.Response(200, content=srt_payload)
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        cands = search_subtitles("Inception", ["ru"], client=client)
        assert len(cands) >= 1
        saved_path, fmt = download_subtitle(
            cands[0],
            video_id=item.id,
            subtitles_dir=isolated_env["subtitles_dir"],
            client=client,
        )

    local_sub = library_service.add_local_subtitle(
        item.id,
        language_code="ru",
        language_label="Русский",
        title=cands[0].title,
        file_path=saved_path,
        source_provider=cands[0].provider,
    )
    library_service.update_playback_state(
        item.id,
        selected_subtitle_key=f"ext:{local_sub.id}",
    )

    # Simulate app restart with zero network connectivity
    offline_lib = LibraryService(
        db_path=isolated_env["db_path"],
        data_dir=isolated_env["data_dir"],
    )
    reloaded = offline_lib.get_video(item.id)
    local_subs = offline_lib.list_local_subtitles(item.id)
    assert reloaded is not None
    assert reloaded.selected_subtitle_key == f"ext:{local_sub.id}"
    assert len(local_subs) == 1
    assert Path(local_subs[0].file_path).exists()

    engine = PlayerEngine(headless=True)
    try:
        assert engine.load(
            reloaded.id,
            Path(reloaded.file_path),
            subtitle_key=reloaded.selected_subtitle_key,
            local_subtitles=local_subs,
        ) is True
        mpv_obj = getattr(engine, "_mpv", None) or getattr(engine, "mpv", None)
        assert mpv_obj is not None
        assert _wait_until(
            lambda: isinstance(mpv_obj.sid, int) and mpv_obj.sid >= 1,
            timeout_sec=4.0,
        )
    finally:
        engine.shutdown()


@pytest.mark.live_network
def test_live_online_no_api_key_subtitle_search_and_download(
    isolated_env: dict[str, Path],
) -> None:
    # English film -> en (Russian subtitles removed)
    en_only = search_subtitles("Inception", ["en"], media_type="movie", year=2010)
    assert len(en_only) > 0
    en_cand = next((c for c in en_only if c.language_code == "en"), None)
    assert en_cand is not None
    p1, ext1 = download_subtitle(
        en_cand,
        video_id=101,
        subtitles_dir=isolated_env["subtitles_dir"],
    )
    assert p1.exists() and ext1 in {".srt", ".ass", ".ssa", ".vtt"}
    assert len(p1.read_text(encoding="utf-8").strip()) > 20

    # Non-English film -> ja + en
    ja_en = search_subtitles("Spirited Away", ["ja", "en"], media_type="movie", year=2001)
    assert len(ja_en) > 0
    cand2 = next((c for c in ja_en if c.language_code in ("ja", "en")), None)
    assert cand2 is not None
    p2, ext2 = download_subtitle(
        cand2,
        video_id=102,
        subtitles_dir=isolated_env["subtitles_dir"],
    )
    assert p2.exists() and ext2 in {".srt", ".ass", ".ssa", ".vtt"}


def test_opensubtitles_hash_strict_episode_filtering_and_best_match_ranking(
    isolated_env: dict[str, Path],
) -> None:
    vid = isolated_env["tmp_path"] / "Suits.1-1.1080p.WEB-DL.x264.mp4"
    # 150 KB deterministic binary file (>= 128 KB required for OpenSubtitles hash)
    vid.write_bytes((b"SUITS0101" * 17000)[:150000])
    hash_pair = compute_opensubtitles_hash(vid)
    assert hash_pair is not None
    expected_hash, expected_size = hash_pair
    assert len(expected_hash) == 16 and expected_size == 150000

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        host = request.url.host
        if host == "v3.sg.media-imdb.com":
            return httpx.Response(
                200,
                json={"d": [{"id": "tt1632701", "l": "Suits", "q": "TV series", "y": 2011}]},
            )
        if host == "rest.opensubtitles.org":
            if f"moviehash-{expected_hash}" in url:
                return httpx.Response(
                    200,
                    json=[
                        {
                            "SubFileName": "Suits.S01E01.1080p.WEB-DL.srt",
                            "MovieReleaseName": "Suits.S01E01.1080p.WEB-DL",
                            "MovieName": '"Suits" Pilot',
                            "IDMovieImdb": "1632701",
                            "SeriesSeason": "1",
                            "SeriesEpisode": "1",
                            "MovieFPS": "23.976",
                            "SubLanguageID": "eng",
                            "SubFormat": "srt",
                            "SubDownloadLink": "https://dl.opensubtitles.org/suits_hash.srt",
                            "SubRating": "9.0",
                            "MatchedBy": "moviehash",
                        }
                    ],
                )
            return httpx.Response(
                200,
                json=[
                    # Wrong episode (S02E06)
                    {
                        "SubFileName": "Suits.S02E06.HDTV.x264-FQM.srt",
                        "MovieReleaseName": "Suits.S02E06.HDTV.x264-FQM",
                        "MovieName": '"Suits" All In',
                        "IDMovieImdb": "1632701",
                        "SeriesSeason": "2",
                        "SeriesEpisode": "6",
                        "SubLanguageID": "eng",
                        "SubFormat": "srt",
                        "SubDownloadLink": "https://dl.opensubtitles.org/suits_s02e06.srt",
                        "SubRating": "10.0",
                    },
                    # Wrong show mentioning Suits in episode title
                    {
                        "SubFileName": "Sons.of.Anarchy.S07E11.Suits.of.Woe.srt",
                        "MovieReleaseName": "Sons.of.Anarchy.S07E11.Suits.of.Woe",
                        "MovieName": '"Sons of Anarchy" Suits of Woe',
                        "IDMovieImdb": "1124373",
                        "SeriesSeason": "7",
                        "SeriesEpisode": "11",
                        "SubLanguageID": "eng",
                        "SubFormat": "srt",
                        "SubDownloadLink": "https://dl.opensubtitles.org/soa.srt",
                        "SubRating": "9.5",
                    },
                    # Valid non-hash S01E01 fallback
                    {
                        "SubFileName": "Suits.S01E01.HDTV.srt",
                        "MovieReleaseName": "Suits.S01E01.HDTV",
                        "MovieName": '"Suits" Pilot',
                        "IDMovieImdb": "1632701",
                        "SeriesSeason": "1",
                        "SeriesEpisode": "1",
                        "MovieFPS": "23.976",
                        "SubLanguageID": "eng",
                        "SubFormat": "srt",
                        "SubDownloadLink": "https://dl.opensubtitles.org/suits_s01e01.srt",
                        "SubRating": "7.5",
                    },
                ],
            )
        if host == "opensubtitles-v3.strem.io":
            return httpx.Response(200, json={"subtitles": []})
        if host == "api.gestdown.info":
            return httpx.Response(200, json={"shows": []})
        return httpx.Response(404)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        cands = search_subtitles(
            "Suits",
            ["en"],
            media_type="series",
            season=1,
            episode=1,
            file_path=vid,
            fps=23.976,
            original_filename=vid.name,
            ui_lang="en",
            client=client,
        )

    urls = {c.download_url for c in cands}
    assert "https://dl.opensubtitles.org/suits_s02e06.srt" not in urls
    assert "https://dl.opensubtitles.org/soa.srt" not in urls
    assert len(cands) >= 2
    assert cands[0].download_url == "https://dl.opensubtitles.org/suits_hash.srt"
    assert cands[0].hash_matched is True
    assert cands[0].is_best_match is True
    assert cands[0].confidence_score >= 85.0
    assert cands[0].language_label == "English"

    cues, end_sec = inspect_subtitle_timing(
        "1\n00:00:01,000 --> 00:00:04,000\nLine 1\n\n2\n01:20:05,500 --> 01:20:08,500\nLine 2\n"
    )
    assert cues == 2
    assert end_sec == pytest.approx(4808.5)


def test_refresh_video_if_changed_on_disk_updates_replaced_file(
    library_service: LibraryService,
    tmp_path: Path,
) -> None:
    from offline_video.core.models import AudioTrackInfo, ProbeResult

    video_path = tmp_path / "Suits 1-1.mp4"
    video_path.write_bytes(b"A" * 2048)

    initial_probe = ProbeResult(
        duration_sec=2400.0,
        file_size_bytes=2048,
        container="mp4",
        video_codec="h264",
        width=1920,
        height=1080,
        fps=23.976,
        audio_tracks=[AudioTrackInfo(id=1, lang="ru", codec="aac", channels=2)],
    )
    item = library_service.add_file(video_path, probe_result=initial_probe)
    library_service.update_playback_state(item.id, selected_audio_track_id=1)

    calls: list[Path] = []

    def unexpected_probe(p: Path) -> ProbeResult:
        calls.append(p)
        return initial_probe

    unchanged = library_service.refresh_video_if_changed_on_disk(
        item.id,
        probe_fn=unexpected_probe,
        thumb_fn=lambda *_a: False,
    )
    assert unchanged is not None
    assert len(calls) == 0

    # Simulate user overwriting the file with an original-English download of different byte size
    video_path.write_bytes(b"B" * 4096)
    updated_probe = ProbeResult(
        duration_sec=2520.0,
        file_size_bytes=4096,
        container="mp4",
        video_codec="hevc",
        width=1920,
        height=1080,
        fps=24.0,
        audio_tracks=[AudioTrackInfo(id=2, lang="en", codec="aac", channels=6)],
    )

    refreshed = library_service.refresh_video_if_changed_on_disk(
        item.id,
        probe_fn=lambda _p: updated_probe,
        thumb_fn=lambda _p, out, _dur: (out.parent.mkdir(parents=True, exist_ok=True), out.write_bytes(b"jpg"), True)[2],
    )
    assert refreshed is not None
    assert refreshed.file_size_bytes == 4096
    assert refreshed.video_codec == "hevc"
    assert refreshed.fps == pytest.approx(24.0)
    assert refreshed.selected_audio_track_id is None
    assert [t.lang for t in refreshed.audio_tracks] == ["en"]


def test_season_zip_archive_matches_episode_and_distributes_across_series(
    library_service: LibraryService,
    tmp_path: Path,
) -> None:
    from offline_video.subtitles.storage import distribute_season_zip_bytes, validate_and_decode_subtitle

    eps = []
    for n in (1, 2, 3):
        p = tmp_path / f"Suits 1-{n}.mp4"
        p.write_bytes(b"V" * 1024)
        eps.append(library_service.add_file(p))

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("Suits.S01E01.srt", "1\n00:00:01,000 --> 00:00:03,000\nEpisode one\n")
        zf.writestr("Suits.S01E02.srt", "1\n00:00:01,000 --> 00:00:03,000\nEpisode two\n" + (" " * 40))
        zf.writestr("Suits.S01E03.srt", "1\n00:00:01,000 --> 00:00:03,000\nEpisode three\n")
    zip_bytes = buf.getvalue()

    # Single-target extraction picks matching S01E01 instead of largest S01E02
    text_ep1, ext = validate_and_decode_subtitle(zip_bytes, ".zip", target_season=1, target_episode=1)
    assert ext == ".srt"
    assert "Episode one" in text_ep1

    # Season pack distribution maps every matching SxxExx file to its episode in the library
    dist = distribute_season_zip_bytes(
        zip_bytes,
        series_videos=eps,
        language_code="en",
        subtitles_dir=tmp_path / "subs",
    )
    assert len(dist) == 3
    by_id = {vid_id: path.read_text(encoding="utf-8") for vid_id, path, _ext, _ttl in dist}
    assert "Episode one" in by_id[eps[0].id]
    assert "Episode two" in by_id[eps[1].id]
    assert "Episode three" in by_id[eps[2].id]
