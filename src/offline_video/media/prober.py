"""Headless libmpv media probing and ffmpeg thumbnail extraction."""

from __future__ import annotations

import locale
import math
import os
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any

from offline_video.core.models import AudioTrackInfo, EmbeddedSubInfo, ProbeResult
from offline_video.media.dll_loader import ensure_libmpv_loaded

_PROBE_TIMEOUT_SEC = 5.0
_THUMB_TIMEOUT_SEC = 15.0


def _is_end_file_error(event: Any, mpv_mod: Any) -> bool:
    reason: Any = None
    try:
        if isinstance(event, dict):
            ev_data = event.get("event")
            reason = ev_data.get("reason") if isinstance(ev_data, dict) else event.get("reason")
        elif hasattr(event, "data"):
            data = getattr(event, "data", None)
            if data is not None:
                reason = getattr(data, "reason", None)
        if reason is None and hasattr(event, "as_dict"):
            d = event.as_dict()
            if isinstance(d, dict):
                ev_data = d.get("event")
                reason = ev_data.get("reason") if isinstance(ev_data, dict) else d.get("reason")
    except Exception:
        return False

    err_enum = getattr(getattr(mpv_mod, "MpvEventEndFile", None), "ERROR", 4)
    return reason in ("error", b"error", 4, err_enum)


def _safe_prop(player: Any, name: str, default: Any = None) -> Any:
    try:
        attr_name = name.replace("-", "_")
        val = getattr(player, attr_name)
        return default if val is None else val
    except Exception:
        return default


def _safe_int(value: Any, default: int = 0) -> int:
    try:
        if value is None:
            return default
        return int(value)
    except (TypeError, ValueError):
        return default


class MediaProber:
    """Probes media metadata with headless libmpv and generates 16:9 thumbnails."""

    @staticmethod
    def probe_file(file_path: Path) -> ProbeResult:
        path = Path(file_path)
        if not path.exists() or not path.is_file():
            raise FileNotFoundError(f"Media file not found: {path}")

        try:
            file_size_bytes = path.stat().st_size
        except OSError:
            file_size_bytes = 0

        fallback_container = path.suffix.lstrip(".").lower()
        result = ProbeResult(
            file_size_bytes=file_size_bytes,
            container=fallback_container,
        )

        mpv_mod = ensure_libmpv_loaded()
        player: Any | None = None
        done_event = threading.Event()
        state = {"loaded": False, "error": False}

        try:
            if sys.platform != "win32":
                try:
                    locale.setlocale(locale.LC_NUMERIC, "C")
                except locale.Error:
                    pass
            player = mpv_mod.MPV(
                vo="null",
                ao="null",
                pause=True,
                sub_auto="no",
                load_scripts=False,
                ytdl=False,
            )

            @player.event_callback("file-loaded")
            def _on_file_loaded(_event: Any) -> None:
                state["loaded"] = True
                done_event.set()

            @player.event_callback("end-file")
            def _on_end_file(event: Any) -> None:
                if _is_end_file_error(event, mpv_mod):
                    state["error"] = True
                    done_event.set()

            player.play(str(path))
            done_event.wait(timeout=_PROBE_TIMEOUT_SEC)

            if state["error"] and not state["loaded"]:
                return result

            raw_duration = _safe_prop(player, "duration", 0.0)
            try:
                dur = float(raw_duration)
                if math.isfinite(dur) and dur >= 0.0:
                    result.duration_sec = dur
            except (TypeError, ValueError):
                pass

            fmt = _safe_prop(player, "file-format", "")
            if isinstance(fmt, str) and fmt.strip():
                result.container = fmt.strip()

            vp = _safe_prop(player, "video-params", None)
            if isinstance(vp, dict):
                result.width = max(0, _safe_int(vp.get("w"), 0))
                result.height = max(0, _safe_int(vp.get("h"), 0))
                result.video_codec = str(vp.get("codec") or "")

            for fps_prop in ("container-fps", "estimated-vf-fps"):
                raw_fps = _safe_prop(player, fps_prop, 0.0)
                try:
                    fps_val = float(raw_fps)
                    if math.isfinite(fps_val) and fps_val > 0.0:
                        result.fps = round(fps_val, 3)
                        break
                except (TypeError, ValueError):
                    pass

            track_list = _safe_prop(player, "track-list", [])
            audio_tracks: list[AudioTrackInfo] = []
            embedded_subs: list[EmbeddedSubInfo] = []

            if isinstance(track_list, list):
                for track in track_list:
                    if not isinstance(track, dict):
                        continue
                    t_type = str(track.get("type") or "")
                    if t_type == "video":
                        if result.width <= 0:
                            result.width = max(0, _safe_int(track.get("demux-w"), 0))
                        if result.height <= 0:
                            result.height = max(0, _safe_int(track.get("demux-h"), 0))
                        if not result.video_codec:
                            result.video_codec = str(track.get("codec") or "")
                        if result.fps <= 0.0:
                            try:
                                tr_fps = float(track.get("demux-fps") or 0.0)
                                if math.isfinite(tr_fps) and tr_fps > 0.0:
                                    result.fps = round(tr_fps, 3)
                            except (TypeError, ValueError):
                                pass
                    elif t_type == "audio":
                        channels = _safe_int(
                            track.get("demux-channel-count")
                            if track.get("demux-channel-count") is not None
                            else track.get("audio-channels"),
                            0,
                        )
                        audio_tracks.append(
                            AudioTrackInfo(
                                id=_safe_int(track.get("id"), 0),
                                lang=str(track.get("lang") or ""),
                                title=str(track.get("title") or ""),
                                codec=str(track.get("codec") or ""),
                                channels=max(0, channels),
                            )
                        )
                    elif t_type == "sub":
                        embedded_subs.append(
                            EmbeddedSubInfo(
                                id=_safe_int(track.get("id"), 0),
                                lang=str(track.get("lang") or ""),
                                title=str(track.get("title") or ""),
                                codec=str(track.get("codec") or ""),
                            )
                        )

            if result.width <= 0:
                result.width = max(0, _safe_int(_safe_prop(player, "width", 0), 0))
            if result.height <= 0:
                result.height = max(0, _safe_int(_safe_prop(player, "height", 0), 0))
            if not result.video_codec:
                result.video_codec = str(_safe_prop(player, "video-codec", "") or "")

            result.audio_tracks = audio_tracks
            result.embedded_subs = embedded_subs
            return result
        except Exception:
            return result
        finally:
            if player is not None:
                try:
                    player.terminate()
                except Exception:
                    pass

    @staticmethod
    def extract_thumbnail(file_path: Path, out_jpg: Path, duration_sec: float = 0.0) -> bool:
        src = Path(file_path)
        dst = Path(out_jpg)
        if not src.exists() or not src.is_file():
            return False

        try:
            import imageio_ffmpeg  # type: ignore[import-untyped]

            ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
        except Exception:
            return False

        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            dur = float(duration_sec) if duration_sec else 0.0
            seek_sec = dur * 0.15 if (math.isfinite(dur) and dur > 2.0) else 0.0
            seek_arg = f"{seek_sec:.3f}" if seek_sec > 0.0 else "0"

            cmd = [
                ffmpeg_exe,
                "-ss",
                seek_arg,
                "-i",
                str(src),
                "-frames:v",
                "1",
                "-vf",
                "scale=480:-2",
                "-q:v",
                "4",
                "-y",
                str(dst),
            ]
            creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            proc = subprocess.run(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=_THUMB_TIMEOUT_SEC,
                creationflags=creationflags,
                check=False,
            )
            return proc.returncode == 0 and dst.exists() and dst.stat().st_size > 0
        except Exception:
            return False
