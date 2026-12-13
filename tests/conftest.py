from __future__ import annotations

import faulthandler
import os
import subprocess
import sys
from pathlib import Path
from typing import Iterator

import imageio_ffmpeg
import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = PROJECT_ROOT / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers",
        "live_network: marks tests that hit real public subtitle endpoints (enabled when OFFLINEVIDEO_LIVE_SUB_TEST=1)",
    )


def pytest_sessionstart(session: pytest.Session) -> None:
    # libmpv/LuaJIT raises & catches internal Windows SEH 0xe24c4a02 on worker threads;
    # pytest's default faulthandler VEH hook walks GIL-less threads and can segfault.
    if faulthandler.is_enabled():
        faulthandler.disable()


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if os.environ.get("OFFLINEVIDEO_LIVE_SUB_TEST") == "1":
        return
    skip_live = pytest.mark.skip(
        reason="Live network subtitle tests require OFFLINEVIDEO_LIVE_SUB_TEST=1"
    )
    for item in items:
        if "live_network" in item.keywords:
            item.add_marker(skip_live)


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance()
    if app is None:
        if os.environ.get("OFFLINEVIDEO_QT_OFFSCREEN") == "1":
            os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        app = QApplication([])
    return app


@pytest.fixture()
def isolated_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    subtitles_dir = data_dir / "subtitles"
    thumbnails_dir = data_dir / "thumbnails"
    screenshots_dir = data_dir / "screenshots"
    subtitles_dir.mkdir(parents=True, exist_ok=True)
    thumbnails_dir.mkdir(parents=True, exist_ok=True)
    screenshots_dir.mkdir(parents=True, exist_ok=True)
    db_path = data_dir / "library.db"

    monkeypatch.setenv("OFFLINEVIDEO_DATA_DIR", str(data_dir))
    monkeypatch.setenv("OFFLINEVIDEO_BASE_DIR", str(PROJECT_ROOT))

    try:
        import offline_video.config as cfg

        monkeypatch.setattr(cfg, "DATA_DIR", data_dir, raising=False)
        monkeypatch.setattr(cfg, "DB_PATH", db_path, raising=False)
        monkeypatch.setattr(cfg, "SUBTITLES_DIR", subtitles_dir, raising=False)
        monkeypatch.setattr(cfg, "THUMBNAILS_DIR", thumbnails_dir, raising=False)
        monkeypatch.setattr(cfg, "SCREENSHOTS_DIR", screenshots_dir, raising=False)
    except ImportError:
        pass

    return {
        "tmp_path": tmp_path,
        "data_dir": data_dir,
        "db_path": db_path,
        "subtitles_dir": subtitles_dir,
        "thumbnails_dir": thumbnails_dir,
        "screenshots_dir": screenshots_dir,
    }


@pytest.fixture()
def library_service(isolated_env: dict[str, Path]):
    from offline_video.core.library_service import LibraryService

    return LibraryService(
        db_path=isolated_env["db_path"],
        data_dir=isolated_env["data_dir"],
    )


def _run_ffmpeg(args: list[str]) -> None:
    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
    proc = subprocess.run(
        [ffmpeg_exe, "-y", *args],
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg failed ({proc.returncode}):\n{proc.stderr}")


@pytest.fixture(scope="session")
def media_fixtures(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    base = tmp_path_factory.mktemp("media_fixtures")

    sub_en = base / "sample_en.srt"
    sub_en.write_text(
        "1\n00:00:00,500 --> 00:00:03,500\nEnglish subtitle line one\n\n"
        "2\n00:00:04,000 --> 00:00:07,500\nEnglish subtitle line two\n",
        encoding="utf-8",
    )

    sub_ru = base / "sample_ru.srt"
    sub_ru.write_text(
        "1\n00:00:00,500 --> 00:00:03,500\nРусская строка субтитров один\n\n"
        "2\n00:00:04,000 --> 00:00:07,500\nРусская строка субтитров два\n",
        encoding="utf-8",
    )

    sub_ass = base / "sample.ass"
    sub_ass.write_text(
        "[Script Info]\n"
        "Title: Sample ASS\n"
        "ScriptType: v4.00+\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        "Style: Default,Arial,24,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,2,0,2,10,10,10,1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        "Dialogue: 0,0:00:00.50,0:00:03.50,Default,,0,0,0,,Sample ASS dialogue\n",
        encoding="utf-8",
    )

    sample_mp4 = base / "sample.mp4"
    _run_ffmpeg(
        [
            "-f", "lavfi", "-i", "testsrc=duration=8:size=320x180:rate=24",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=8:sample_rate=44100",
            "-map", "0:v", "-map", "1:a",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast",
            "-c:a", "aac", "-ac", "2",
            "-movflags", "+faststart",
            str(sample_mp4),
        ]
    )

    multi_track_mkv = base / "multi_track.mkv"
    _run_ffmpeg(
        [
            "-f", "lavfi", "-i", "testsrc=duration=8:size=320x180:rate=24",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=8:sample_rate=44100",
            "-f", "lavfi", "-i", "sine=frequency=660:duration=8:sample_rate=44100",
            "-i", str(sub_en),
            "-i", str(sub_ru),
            "-map", "0:v", "-map", "1:a", "-map", "2:a", "-map", "3:s", "-map", "4:s",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "ultrafast",
            "-c:a", "aac", "-ac", "2",
            "-c:s", "srt",
            "-metadata:s:a:0", "language=eng",
            "-metadata:s:a:0", "title=English Audio",
            "-metadata:s:a:1", "language=rus",
            "-metadata:s:a:1", "title=Russian Audio",
            "-metadata:s:s:0", "language=eng",
            "-metadata:s:s:0", "title=English Sub",
            "-metadata:s:s:1", "language=rus",
            "-metadata:s:s:1", "title=Russian Sub",
            str(multi_track_mkv),
        ]
    )

    return {
        "dir": base,
        "sample_mp4": sample_mp4,
        "multi_track_mkv": multi_track_mkv,
        "sub_en_srt": sub_en,
        "sub_ru_srt": sub_ru,
        "sub_ass": sub_ass,
    }
