"""Qt-integrated libmpv player engine with exact resume and live subtitle styling."""

from __future__ import annotations

import locale
import math
import os
import re
import sys
import threading
import time
from pathlib import Path
from typing import Any

from PySide6.QtCore import QCoreApplication, QObject, QTimer, Signal, Slot

from offline_video.core.models import (
    AudioTrackInfo,
    EmbeddedSubInfo,
    LocalSubtitle,
    SubtitleStyle,
)
from offline_video.media.dll_loader import ensure_libmpv_loaded

_LOAD_TIMEOUT_SEC = 5.0
_PERSIST_INTERVAL_MS = 4000
_INTRO_CHAPTER_RE = re.compile(
    r"(?:^|[\s\-_:\[\(])(intro|opening|op(?:\s*\d+)?|заставка|опенинг)(?:$|[\s\-_:\]\)])",
    re.IGNORECASE,
)


def _norm_path_key(path: str | Path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def _is_end_file_error(event: Any, mpv_mod: Any) -> tuple[bool, int]:
    reason: Any = None
    error_code = 0
    try:
        if isinstance(event, dict):
            ev_data = event.get("event")
            src = ev_data if isinstance(ev_data, dict) else event
            reason = src.get("reason")
            error_code = int(src.get("error", 0) or 0)
        elif hasattr(event, "data"):
            data = getattr(event, "data", None)
            if data is not None:
                reason = getattr(data, "reason", None)
                error_code = int(getattr(data, "error", 0) or 0)
        if reason is None and hasattr(event, "as_dict"):
            d = event.as_dict()
            if isinstance(d, dict):
                ev_data = d.get("event")
                src = ev_data if isinstance(ev_data, dict) else d
                reason = src.get("reason")
                error_code = int(src.get("error", 0) or 0)
    except Exception:
        return False, 0

    err_enum = getattr(getattr(mpv_mod, "MpvEventEndFile", None), "ERROR", 4)
    return reason in ("error", b"error", 4, err_enum), error_code


class PlayerEngine(QObject):
    """Manages libmpv playback, track restoration, subtitle styling, and position persistence."""

    position_changed = Signal(float)
    duration_changed = Signal(float)
    paused_changed = Signal(bool)
    eof_reached = Signal()
    tracks_loaded = Signal(list, list)
    error_occurred = Signal(str)
    persist_requested = Signal(int, float, bool)

    _sig_time_pos = Signal(float, int)
    _sig_duration = Signal(float, int)
    _sig_pause = Signal(bool, int)
    _sig_eof = Signal(bool, int)
    _sig_error = Signal(str, int)

    def __init__(
        self,
        wid: int | None = None,
        headless: bool = False,
        parent: QObject | None = None,
    ) -> None:
        super().__init__(parent)
        self._wid = wid
        self._headless = bool(headless)
        self._mpv_mod: Any | None = None
        self._mpv: Any | None = None

        self._gen_lock = threading.Lock()
        self._generation: int = 0
        self._current_video_id: int | None = None
        self._current_file_path: Path | None = None
        self._seek_settled: bool = False
        self._target_start: float = 0.0
        self._last_pos: float = 0.0
        self._duration: float = 0.0
        self._is_paused: bool = False
        self._eof_handled: bool = False
        self._volume: int = 100
        self._speed: float = 1.0
        self._night_mode: bool = False
        self._subtitle_style: SubtitleStyle = SubtitleStyle()
        self._applied_mpv_style: SubtitleStyle | None = None

        self._external_sub_sids: dict[int, int] = {}
        self._external_sub_paths: dict[str, int] = {}
        self._external_sub_mtimes: dict[int, int] = {}

        self._file_loaded_event = threading.Event()
        self._load_error: str = ""

        self._persist_timer = QTimer(self)
        self._persist_timer.setInterval(_PERSIST_INTERVAL_MS)
        self._persist_timer.timeout.connect(self._on_persist_tick)

        self._sig_time_pos.connect(self._on_mpv_time_pos)
        self._sig_duration.connect(self._on_mpv_duration)
        self._sig_pause.connect(self._on_mpv_pause)
        self._sig_eof.connect(self._on_mpv_eof)
        self._sig_error.connect(self._on_mpv_error)

        self._ensure_mpv()

    def _ensure_mpv(self) -> Any:
        if self._mpv is not None:
            return self._mpv

        mpv_mod = ensure_libmpv_loaded()
        self._mpv_mod = mpv_mod

        if self._headless:
            kwargs: dict[str, Any] = {
                "vo": "null",
                "ao": "null",
                "volume": 0,
                "keep_open": "yes",
                "hr_seek": "yes",
                "sub_auto": "no",
                "load_scripts": False,
                "ytdl": False,
            }
        else:
            vo_target = os.environ.get("OFFLINEVIDEO_MPV_VO", "").strip() or "gpu"
            kwargs = {
                "vo": vo_target,
                "keep_open": "yes",
                "hwdec": "auto-safe",
                "hr_seek": "yes",
                "sub_auto": "no",
                "osc": False,
                "load_scripts": False,
                "ytdl": False,
                "input_default_bindings": False,
                "input_vo_keyboard": False,
            }
            if sys.platform == "win32":
                kwargs["ao"] = "wasapi"
                kwargs["d3d11_flip"] = "no"
                kwargs["d3d11_exclusive_fs"] = "no"
            elif sys.platform == "darwin":
                kwargs["ao"] = "coreaudio"
            gpu_ctx = os.environ.get("OFFLINEVIDEO_MPV_GPU_CONTEXT", "").strip()
            if gpu_ctx:
                kwargs["gpu_context"] = gpu_ctx
            if self._wid is not None:
                kwargs["wid"] = str(int(self._wid))

        if sys.platform != "win32":
            try:
                locale.setlocale(locale.LC_NUMERIC, "C")
            except locale.Error:
                pass
        player = mpv_mod.MPV(**kwargs)
        self._mpv = player
        self._applied_mpv_style = None
        self._attach_callbacks(player, mpv_mod)
        return player

    def _attach_callbacks(self, player: Any, mpv_mod: Any) -> None:
        @player.event_callback("file-loaded")
        def _on_file_loaded(_event: Any) -> None:
            self._file_loaded_event.set()

        @player.event_callback("end-file")
        def _on_end_file(event: Any) -> None:
            is_err, err_code = _is_end_file_error(event, mpv_mod)
            if is_err:
                with self._gen_lock:
                    gen = self._generation
                err_msg = f"Playback error (code={err_code})"
                self._load_error = err_msg
                self._file_loaded_event.set()
                self._dispatch_signal(self._sig_error, self._on_mpv_error, err_msg, gen)

        @player.property_observer("time-pos")
        def _obs_time_pos(_name: str, value: Any) -> None:
            if value is None:
                return
            try:
                pos = float(value)
            except (TypeError, ValueError):
                return
            if math.isfinite(pos) and pos >= 0.0:
                with self._gen_lock:
                    gen = self._generation
                self._dispatch_signal(self._sig_time_pos, self._on_mpv_time_pos, pos, gen)

        @player.property_observer("duration")
        def _obs_duration(_name: str, value: Any) -> None:
            if value is None:
                return
            try:
                dur = float(value)
            except (TypeError, ValueError):
                return
            if math.isfinite(dur) and dur >= 0.0:
                with self._gen_lock:
                    gen = self._generation
                self._dispatch_signal(self._sig_duration, self._on_mpv_duration, dur, gen)

        @player.property_observer("pause")
        def _obs_pause(_name: str, value: Any) -> None:
            if value is None:
                return
            with self._gen_lock:
                gen = self._generation
            self._dispatch_signal(self._sig_pause, self._on_mpv_pause, bool(value), gen)

        @player.property_observer("eof-reached")
        def _obs_eof(_name: str, value: Any) -> None:
            if bool(value):
                with self._gen_lock:
                    gen = self._generation
                self._dispatch_signal(self._sig_eof, self._on_mpv_eof, True, gen)

    @staticmethod
    def _dispatch_signal(signal_obj: Any, direct_fn: Any, arg: Any, gen: int) -> None:
        if QCoreApplication.instance() is not None:
            signal_obj.emit(arg, gen)
        else:
            direct_fn(arg, gen)

    def _is_current_generation(self, gen: int) -> bool:
        with self._gen_lock:
            return gen == self._generation

    @Slot(float, int)
    def _on_mpv_time_pos(self, pos: float, gen: int) -> None:
        if not self._is_current_generation(gen) or not self._seek_settled or self._current_video_id is None:
            return
        self._last_pos = pos
        self.position_changed.emit(pos)
        if self._duration > 30.0 and pos >= self._duration - 3.0 and not self._eof_handled:
            self._eof_handled = True
            self._last_pos = 0.0
            self._persist_timer.stop()
            self.persist_requested.emit(self._current_video_id, 0.0, True)
            self.eof_reached.emit()

    @Slot(float, int)
    def _on_mpv_duration(self, dur: float, gen: int) -> None:
        if not self._is_current_generation(gen):
            return
        self._duration = dur
        self.duration_changed.emit(dur)

    @Slot(bool, int)
    def _on_mpv_pause(self, paused: bool, gen: int) -> None:
        if not self._is_current_generation(gen):
            return
        was_paused = self._is_paused
        self._is_paused = paused
        self.paused_changed.emit(paused)
        if paused and not was_paused and self._seek_settled and not self._eof_handled:
            self.flush_position()

    @Slot(bool, int)
    def _on_mpv_eof(self, reached: bool, gen: int) -> None:
        if (
            not self._is_current_generation(gen)
            or not reached
            or not self._seek_settled
            or self._current_video_id is None
            or self._eof_handled
        ):
            return
        self._eof_handled = True
        self._last_pos = 0.0
        self._persist_timer.stop()
        self.persist_requested.emit(self._current_video_id, 0.0, True)
        self.eof_reached.emit()

    @Slot(str, int)
    def _on_mpv_error(self, message: str, gen: int) -> None:
        if not self._is_current_generation(gen):
            return
        self.error_occurred.emit(message)

    @Slot()
    def _on_persist_tick(self) -> None:
        self.flush_position()

    def _safe_float_prop(self, prop_name: str, default: float | None = None) -> float | None:
        if self._mpv is None:
            return default
        try:
            val = getattr(self._mpv, prop_name.replace("-", "_"))
            if val is None:
                return default
            fval = float(val)
            return fval if math.isfinite(fval) else default
        except Exception:
            return default

    def _extract_tracks(self) -> tuple[list[AudioTrackInfo], list[EmbeddedSubInfo]]:
        audio_tracks: list[AudioTrackInfo] = []
        embedded_subs: list[EmbeddedSubInfo] = []
        if self._mpv is None:
            return audio_tracks, embedded_subs
        try:
            track_list = self._mpv.track_list or []
        except Exception:
            return audio_tracks, embedded_subs

        for track in track_list:
            if not isinstance(track, dict):
                continue
            t_type = str(track.get("type") or "")
            if t_type == "audio":
                channels_raw = track.get("demux-channel-count")
                if channels_raw is None:
                    channels_raw = track.get("audio-channels")
                try:
                    channels = max(0, int(channels_raw or 0))
                except (TypeError, ValueError):
                    channels = 0
                audio_tracks.append(
                    AudioTrackInfo(
                        id=int(track.get("id", 0)),
                        lang=str(track.get("lang") or ""),
                        title=str(track.get("title") or ""),
                        codec=str(track.get("codec") or ""),
                        channels=channels,
                    )
                )
            elif t_type == "sub" and not bool(track.get("external")):
                embedded_subs.append(
                    EmbeddedSubInfo(
                        id=int(track.get("id", 0)),
                        lang=str(track.get("lang") or ""),
                        title=str(track.get("title") or ""),
                        codec=str(track.get("codec") or ""),
                    )
                )
        return audio_tracks, embedded_subs

    def _find_external_sid(self, file_path: Path) -> int | None:
        if self._mpv is None:
            return None
        target_norm = _norm_path_key(file_path)
        if target_norm in self._external_sub_paths:
            return self._external_sub_paths[target_norm]

        try:
            track_list = self._mpv.track_list or []
        except Exception:
            return None

        for track in track_list:
            if not isinstance(track, dict):
                continue
            if str(track.get("type") or "") != "sub":
                continue
            ext_name = track.get("external-filename")
            if ext_name and _norm_path_key(str(ext_name)) == target_norm:
                sid = int(track.get("id", 0))
                if sid > 0:
                    self._external_sub_paths[target_norm] = sid
                    return sid
        return None

    def _register_external_subtitle(self, local_sub: LocalSubtitle, *, select: bool) -> int | None:
        if self._mpv is None:
            return None
        sub_path = Path(local_sub.file_path)
        if not sub_path.exists() or not sub_path.is_file():
            return None

        existing_sid = self._find_external_sid(sub_path)
        if existing_sid is not None:
            self._external_sub_sids[local_sub.id] = existing_sid
            if select:
                try:
                    self._mpv.sid = existing_sid
                except Exception:
                    pass
            return existing_sid

        try:
            before_ids = {
                int(t.get("id", 0))
                for t in (self._mpv.track_list or [])
                if isinstance(t, dict) and t.get("type") == "sub"
            }
        except Exception:
            before_ids = set()

        try:
            self._mpv.sub_add(
                str(sub_path),
                flags="select" if select else "auto",
                title=local_sub.title or None,
                lang=local_sub.language_code or None,
            )
        except Exception:
            return None

        sid = self._find_external_sid(sub_path)
        if sid is None:
            try:
                for t in self._mpv.track_list or []:
                    if not isinstance(t, dict) or t.get("type") != "sub":
                        continue
                    tid = int(t.get("id", 0))
                    if tid > 0 and tid not in before_ids:
                        sid = tid
                        break
            except Exception:
                sid = None

        if sid is not None and sid > 0:
            self._external_sub_sids[local_sub.id] = sid
            self._external_sub_paths[_norm_path_key(sub_path)] = sid
            try:
                self._external_sub_mtimes[local_sub.id] = sub_path.stat().st_mtime_ns
            except OSError:
                pass
            if select:
                try:
                    self._mpv.sid = sid
                except Exception:
                    pass
        return sid

    def reload_external_subtitle(self, sub_id: int, local_sub: LocalSubtitle | None = None) -> bool:
        """Reload a modified external subtitle file from disk into the active mpv session."""
        if self._mpv is None:
            return False
        sid = self._external_sub_sids.get(int(sub_id))
        if sid is None:
            if local_sub is not None:
                return self._register_external_subtitle(local_sub, select=True) is not None
            return False
        reloaded = False
        try:
            self._mpv.command("sub-reload", sid)
            self._mpv.sid = sid
            reloaded = True
        except Exception:
            if local_sub is not None:
                try:
                    self._mpv.command("sub-remove", sid)
                except Exception:
                    pass
                self._external_sub_sids.pop(int(sub_id), None)
                self._external_sub_paths.pop(_norm_path_key(Path(local_sub.file_path)), None)
                reloaded = self._register_external_subtitle(local_sub, select=True) is not None
        if reloaded and local_sub is not None:
            try:
                self._external_sub_mtimes[int(sub_id)] = Path(local_sub.file_path).stat().st_mtime_ns
            except OSError:
                pass
        return reloaded

    def _reset_ab_loop_props(self, player: Any | None = None) -> None:
        target_player = player if player is not None else self._mpv
        if target_player is None:
            return
        for prop in ("ab-loop-a", "ab-loop-b"):
            try:
                target_player[prop] = "no"
            except Exception:
                pass

    def load(
        self,
        video_id: int,
        file_path: Path,
        *,
        start_pos_sec: float = 0.0,
        speed: float = 1.0,
        audio_track_id: int | None = None,
        subtitle_key: str = "",
        local_subtitles: list[LocalSubtitle] | None = None,
        subtitle_style: SubtitleStyle | None = None,
        secondary_subtitle_key: str = "",
        night_mode: bool = False,
    ) -> bool:
        path = Path(file_path)
        if not path.exists() or not path.is_file():
            self.error_occurred.emit(f"Файл не найден: {path}")
            return False

        self._persist_timer.stop()
        if (
            self._current_video_id is not None
            and self._current_video_id != video_id
            and self._seek_settled
            and not self._eof_handled
        ):
            self.flush_position()

        player = self._ensure_mpv()

        with self._gen_lock:
            self._generation += 1

        self._seek_settled = False
        self._eof_handled = False
        self._current_video_id = int(video_id)
        self._current_file_path = path

        target = float(start_pos_sec) if (start_pos_sec and float(start_pos_sec) > 0.5) else 0.0
        self._target_start = target
        self._last_pos = target
        self._duration = 0.0
        self._is_paused = False
        self._external_sub_sids.clear()
        self._external_sub_paths.clear()
        self._external_sub_mtimes.clear()
        self._load_error = ""
        self._file_loaded_event.clear()

        try:
            player.start = f"{target:.3f}" if target > 0.5 else "none"
            player.pause = False
            self._reset_ab_loop_props(player)
            clamped_speed = max(0.25, min(4.0, float(speed or 1.0)))
            self._speed = clamped_speed
            player.speed = clamped_speed
            player.volume = 0 if self._headless else self._volume
            self.set_night_mode(night_mode)
            if subtitle_style is not None:
                self.apply_subtitle_style(subtitle_style, force=True)
            else:
                self.apply_subtitle_style(self._subtitle_style, force=True)
        except Exception as exc:
            self.error_occurred.emit(f"Ошибка инициализации плеера: {exc}")
            return False

        try:
            player.play(str(path))
        except Exception as exc:
            self.error_occurred.emit(f"Не удалось воспроизвести файл: {exc}")
            return False

        if not self._file_loaded_event.wait(timeout=_LOAD_TIMEOUT_SEC):
            self.error_occurred.emit(f"Таймаут загрузки файла: {path.name}")
            return False

        if self._load_error:
            self.error_occurred.emit(self._load_error)
            return False

        dur = self._safe_float_prop("duration", 0.0) or 0.0
        self._duration = dur
        if dur > 0.0:
            self.duration_changed.emit(dur)

        # Verify exact resume position after file-loaded (B5)
        cur_pos = self._safe_float_prop("time-pos", None)
        if cur_pos is None:
            deadline = time.monotonic() + 0.3
            while time.monotonic() < deadline:
                cur_pos = self._safe_float_prop("time-pos", None)
                if cur_pos is not None:
                    break
                time.sleep(0.015)

        if target > 0.5:
            if cur_pos is None or abs(cur_pos - target) > 1.0:
                try:
                    player.seek(target, reference="absolute", precision="exact")
                except Exception:
                    pass
                deadline = time.monotonic() + 1.0
                while time.monotonic() < deadline:
                    cur_pos = self._safe_float_prop("time-pos", None)
                    if cur_pos is not None and abs(cur_pos - target) <= 2.0:
                        break
                    time.sleep(0.02)
            self._last_pos = cur_pos if cur_pos is not None else target
        else:
            self._last_pos = cur_pos if cur_pos is not None else 0.0

        audio_tracks, embedded_subs = self._extract_tracks()

        if audio_track_id is not None:
            valid_aids = {t.id for t in audio_tracks}
            if not valid_aids or int(audio_track_id) in valid_aids:
                self.set_audio_track(int(audio_track_id))

        matched_sub: LocalSubtitle | None = None
        target_ext_id: int | None = None
        if subtitle_key and subtitle_key.startswith("ext:"):
            try:
                target_ext_id = int(subtitle_key.split(":", 1)[1])
            except ValueError:
                target_ext_id = None

        matched_secondary_sub: LocalSubtitle | None = None
        target_sec_ext_id: int | None = None
        if secondary_subtitle_key and secondary_subtitle_key.startswith("ext:"):
            try:
                target_sec_ext_id = int(secondary_subtitle_key.split(":", 1)[1])
            except ValueError:
                target_sec_ext_id = None

        for sub in local_subtitles or []:
            if target_ext_id is not None and sub.id == target_ext_id:
                matched_sub = sub
            if target_sec_ext_id is not None and sub.id == target_sec_ext_id:
                matched_secondary_sub = sub
            self._register_external_subtitle(sub, select=False)

        self.set_subtitle(subtitle_key, matched_sub)
        self.set_secondary_subtitle(secondary_subtitle_key, matched_secondary_sub)

        self._seek_settled = True
        self._persist_timer.start()
        self.tracks_loaded.emit(audio_tracks, embedded_subs)
        self.position_changed.emit(self._last_pos)
        return True

    def play(self) -> None:
        if self._mpv is None or self._current_video_id is None:
            return
        try:
            if self._eof_handled:
                self._eof_handled = False
                self._mpv.seek(0.0, reference="absolute", precision="exact")
                self._last_pos = 0.0
            self._mpv.pause = False
        except Exception:
            pass

    def pause(self) -> None:
        if self._mpv is None or self._current_video_id is None:
            return
        try:
            self._mpv.pause = True
        except Exception:
            pass
        self.flush_position()

    def toggle_pause(self) -> bool:
        if self._mpv is None or self._current_video_id is None:
            return False
        try:
            currently_paused = bool(self._mpv.pause)
        except Exception:
            currently_paused = self._is_paused

        if currently_paused:
            self.play()
            return False
        self.pause()
        return True

    def seek(self, pos_sec: float) -> None:
        if self._mpv is None or self._current_video_id is None:
            return
        target = max(0.0, float(pos_sec))
        if self._duration > 0.0:
            target = min(target, self._duration)
        if self._eof_handled and (self._duration <= 0.0 or target < self._duration - 0.1):
            self._eof_handled = False
        try:
            self._mpv.seek(target, reference="absolute", precision="exact")
            self._last_pos = target
            self.position_changed.emit(target)
        except Exception:
            pass

    def seek_relative(self, delta_sec: float) -> None:
        if self._mpv is None or self._current_video_id is None:
            return
        current = self.get_position()
        self.seek(max(0.0, current + float(delta_sec)))

    def set_volume(self, volume: int) -> None:
        clamped = max(0, min(100, int(volume)))
        self._volume = clamped
        if self._mpv is not None:
            try:
                self._mpv.volume = 0 if self._headless else clamped
            except Exception:
                pass

    def set_speed(self, speed: float) -> None:
        clamped = max(0.25, min(4.0, float(speed)))
        self._speed = clamped
        if self._mpv is not None:
            try:
                self._mpv.speed = clamped
            except Exception:
                pass

    def set_audio_track(self, aid: int) -> None:
        if self._mpv is None:
            return
        try:
            self._mpv.aid = int(aid)
        except Exception:
            pass

    def set_subtitle(self, key: str, local_sub: LocalSubtitle | None = None) -> None:
        if self._mpv is None:
            return
        clean_key = (key or "").strip()
        if not clean_key:
            try:
                self._mpv.sid = False
            except Exception:
                pass
            return

        if clean_key.startswith("emb:"):
            try:
                track_id = int(clean_key.split(":", 1)[1])
                self._mpv.sid = track_id
            except Exception:
                pass
            return

        if clean_key.startswith("ext:"):
            try:
                sub_id = int(clean_key.split(":", 1)[1])
            except ValueError:
                return

            sid = self._external_sub_sids.get(sub_id)
            if sid is not None:
                if local_sub is not None:
                    try:
                        cur_mtime = Path(local_sub.file_path).stat().st_mtime_ns
                        if cur_mtime != self._external_sub_mtimes.get(sub_id):
                            self.reload_external_subtitle(sub_id, local_sub)
                            return
                    except OSError:
                        pass
                try:
                    self._mpv.sid = sid
                except Exception:
                    pass
                return

            if local_sub is not None:
                self._register_external_subtitle(local_sub, select=True)

    def set_secondary_subtitle(self, key: str, local_sub: LocalSubtitle | None = None) -> None:
        if self._mpv is None:
            return
        clean_key = (key or "").strip()
        if not clean_key:
            try:
                self._mpv["secondary-sid"] = "no"
            except Exception:
                pass
            return

        if clean_key.startswith("emb:"):
            try:
                track_id = int(clean_key.split(":", 1)[1])
                self._mpv["secondary-sid"] = track_id
            except Exception:
                pass
            return

        if clean_key.startswith("ext:"):
            try:
                sub_id = int(clean_key.split(":", 1)[1])
            except ValueError:
                return

            sid = self._external_sub_sids.get(sub_id)
            if sid is None and local_sub is not None:
                sid = self._register_external_subtitle(local_sub, select=False)

            if sid is not None and sid > 0:
                try:
                    self._mpv["secondary-sid"] = sid
                except Exception:
                    pass

    def set_night_mode(self, enabled: bool) -> None:
        self._night_mode = bool(enabled)
        if self._mpv is None:
            return
        try:
            self._mpv["audio-normalize-downmix"] = "yes" if self._night_mode else "no"
        except Exception:
            pass
        try:
            self._mpv["af"] = "lavfi=[dynaudnorm=f=500:g=31]" if self._night_mode else ""
        except Exception:
            pass

    def set_ab_loop_a(self, pos_sec: float | None = None) -> float | None:
        if self._mpv is None or self._current_video_id is None:
            self._reset_ab_loop_props()
            return None
        target = self.get_position() if pos_sec is None else max(0.0, float(pos_sec))
        try:
            self._mpv["ab-loop-a"] = target
        except Exception:
            return None
        return target

    def set_ab_loop_b(self, pos_sec: float | None = None) -> float | None:
        if self._mpv is None or self._current_video_id is None:
            self._reset_ab_loop_props()
            return None
        target = self.get_position() if pos_sec is None else max(0.0, float(pos_sec))
        try:
            self._mpv["ab-loop-b"] = target
        except Exception:
            return None
        return target

    def clear_ab_loop(self) -> None:
        self._reset_ab_loop_props()

    def capture_screenshot(self, out_path: Path, include_subs: bool = True) -> bool:
        if self._mpv is None or self._current_video_id is None:
            return False
        dst = Path(out_path)
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            mode = "subtitles" if include_subs else "video"
            self._mpv.command("screenshot-to-file", str(dst), mode)
            return dst.exists() and dst.stat().st_size > 0
        except Exception:
            return False

    def get_chapters(self) -> list[dict[str, Any]]:
        if self._mpv is None:
            return []
        try:
            raw_chapters = self._mpv.chapter_list or []
        except Exception:
            return []

        chapters: list[dict[str, Any]] = []
        for entry in raw_chapters:
            if not isinstance(entry, dict):
                continue
            try:
                ch_time = float(entry.get("time") or 0.0)
            except (TypeError, ValueError):
                ch_time = 0.0
            if not math.isfinite(ch_time) or ch_time < 0.0:
                ch_time = 0.0
            chapters.append(
                {
                    "title": str(entry.get("title") or ""),
                    "time": ch_time,
                }
            )
        chapters.sort(key=lambda ch: ch["time"])
        return chapters

    def _seek_and_settle(self, target: float, timeout_sec: float = 0.5) -> None:
        self.seek(target)
        deadline = time.monotonic() + timeout_sec
        while time.monotonic() < deadline:
            cur = self._safe_float_prop("time-pos", None)
            if cur is not None and abs(cur - target) <= 1.0:
                self._last_pos = cur
                return
            time.sleep(0.015)

    def skip_intro(self, default_sec: int = 85) -> float:
        if self._mpv is None or self._current_video_id is None:
            return 0.0
        cur_pos = self.get_position()
        chapters = self.get_chapters()

        for idx, chapter in enumerate(chapters):
            title = str(chapter.get("title") or "").strip()
            if not title or not _INTRO_CHAPTER_RE.search(title):
                continue
            if idx + 1 >= len(chapters):
                continue
            ch_start = float(chapter["time"])
            next_start = float(chapters[idx + 1]["time"])
            if (ch_start - 5.0) <= cur_pos < next_start:
                target = next_start
                if self._duration > 0.5:
                    target = min(target, max(0.0, self._duration - 0.5))
                elif self._duration > 0.0:
                    target = min(target, max(0.0, self._duration - 0.05))
                self._seek_and_settle(target)
                return target

        target = cur_pos + float(default_sec)
        if self._duration > 0.5:
            target = min(target, max(0.0, self._duration - 0.5))
        elif self._duration > 0.0:
            target = min(target, max(0.0, self._duration - 0.05))
        self._seek_and_settle(target)
        return target

    def apply_subtitle_style(self, style: SubtitleStyle, *, force: bool = False) -> None:
        clamped = style.clamped() if hasattr(style, "clamped") else SubtitleStyle(
            font_size=max(16, min(44, int(style.font_size))),
            text_color=str(style.text_color or "#F2F0EC"),
            back_opacity=max(0, min(100, int(style.back_opacity))),
            bottom_margin_pct=max(2, min(30, int(style.bottom_margin_pct))),
            delay_sec=max(-300.0, min(300.0, float(style.delay_sec))),
            speed=max(0.80, min(1.25, float(getattr(style, "speed", 1.0) or 1.0))),
        )
        self._subtitle_style = clamped
        if self._mpv is None:
            self._applied_mpv_style = None
            return

        prev = None if force else self._applied_mpv_style
        mpv_font_size = int(clamped.font_size * 1.5)
        try:
            if prev is None or prev.font_size != clamped.font_size:
                self._mpv["sub-font-size"] = mpv_font_size
            if prev is None or prev.text_color.upper() != clamped.text_color.upper():
                self._mpv["sub-color"] = clamped.text_color
            if prev is None or (prev.back_opacity > 0) != (clamped.back_opacity > 0):
                self._mpv["sub-border-style"] = "opaque-box" if clamped.back_opacity > 0 else "outline-and-shadow"
            if prev is None or prev.back_opacity != clamped.back_opacity:
                if clamped.back_opacity > 0:
                    alpha = round(clamped.back_opacity * 255 / 100)
                    self._mpv["sub-back-color"] = f"#{alpha:02X}000000"
                else:
                    self._mpv["sub-back-color"] = "#00000000"
            if prev is None or prev.bottom_margin_pct != clamped.bottom_margin_pct:
                self._mpv["sub-pos"] = 100 - clamped.bottom_margin_pct
            if prev is None or abs(prev.delay_sec - clamped.delay_sec) > 1e-6:
                self._mpv["sub-delay"] = clamped.delay_sec
            if prev is None or abs(float(getattr(prev, "speed", 1.0)) - clamped.speed) > 1e-6:
                self._mpv["sub-speed"] = clamped.speed
            self._applied_mpv_style = clamped
        except Exception:
            pass

    def get_position(self) -> float:
        if self._mpv is not None and self._seek_settled:
            pos = self._safe_float_prop("time-pos", None)
            if pos is not None and pos >= 0.0:
                self._last_pos = pos
                return pos
        return self._last_pos

    def flush_position(self) -> None:
        if not self._seek_settled or self._current_video_id is None:
            return

        if self._eof_handled:
            self.persist_requested.emit(self._current_video_id, 0.0, True)
            return

        pos = self.get_position()
        if self._duration > 30.0 and pos >= self._duration - 3.0:
            self._eof_handled = True
            self._last_pos = 0.0
            self.persist_requested.emit(self._current_video_id, 0.0, True)
            return

        self.persist_requested.emit(self._current_video_id, max(0.0, pos), False)

    def unload(self) -> None:
        self._persist_timer.stop()
        if self._seek_settled and self._current_video_id is not None:
            self.flush_position()

        with self._gen_lock:
            self._generation += 1

        self._seek_settled = False
        self._current_video_id = None
        self._current_file_path = None
        self._target_start = 0.0
        self._last_pos = 0.0
        self._duration = 0.0
        self._is_paused = False
        self._eof_handled = False
        self._applied_mpv_style = None
        self._external_sub_sids.clear()
        self._external_sub_paths.clear()
        self._external_sub_mtimes.clear()

        if self._mpv is not None:
            self._reset_ab_loop_props()
            try:
                self._mpv.command("stop")
            except Exception:
                pass
            try:
                self._mpv.start = "none"
            except Exception:
                pass

    def shutdown(self) -> None:
        self.unload()
        if self._mpv is not None:
            try:
                self._mpv.terminate()
            except Exception:
                pass
            self._mpv = None
            self._applied_mpv_style = None
