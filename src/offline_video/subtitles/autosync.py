"""Automatic subtitle synchronisation against the speech timeline of the video.

Handles constant offsets, standard FPS mismatches (23.976 / 24 / 25 fps), and
piecewise commercial-break / scene-cut jumps via an alass-style O(M * W)
non-overlapping split-penalty dynamic programming aligner.
"""

from __future__ import annotations

import array
from collections import deque
from dataclasses import dataclass
import math
from pathlib import Path
import re
import subprocess
import sys
import threading

RES: float = 0.1
MAX_OFFSET_SEC: float = 150.0
DP_RADIUS_SEC: float = 30.0
_FPS = (23.976, 24.0, 25.0)
SPEED_CANDIDATES: tuple[float, ...] = tuple(
    sorted({1.0} | {a / b for a in _FPS for b in _FPS if a != b})
)

_TS = r"(?:(\d+):)?(\d{1,2}):(\d{2})([.,])(\d{2,3})"
_TIME_LINE_RE = re.compile(rf"({_TS})(\s*-->\s*)({_TS})")
_run_lock = threading.Lock()


@dataclass(frozen=True)
class SyncResult:
    applied: bool
    speed: float = 1.0
    offset_sec: float = 0.0
    score: float = 0.0
    reason: str = ""
    margin: float = 0.0
    segments: int = 1
    cue_offsets: tuple[float, ...] = ()


def _to_sec(h: str | None, m: str, s: str, frac: str) -> float:
    f = int(frac) / (1000.0 if len(frac) == 3 else 100.0)
    return int(h or 0) * 3600.0 + int(m) * 60.0 + int(s) + f


def _fmt(sec: float, sep: str, ms3: bool = True) -> str:
    sec = max(0.0, sec)
    total_ms = int(round(sec * 1000.0))
    h, rem = divmod(total_ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def parse_cues(text: str) -> list[tuple[float, float]]:
    cues: list[tuple[float, float]] = []
    for m in _TIME_LINE_RE.finditer(text):
        g = m.groups()
        start = _to_sec(g[1], g[2], g[3], g[5])
        end = _to_sec(g[8], g[9], g[10], g[12])
        if end > start:
            cues.append((start, end))
    return cues


def apply_sync_to_text(text: str, speed: float, offset_sec: float) -> str:
    def repl(m: re.Match[str]) -> str:
        g = m.groups()
        a = _to_sec(g[1], g[2], g[3], g[5]) * speed + offset_sec
        b = _to_sec(g[8], g[9], g[10], g[12]) * speed + offset_sec
        return f"{_fmt(a, g[4])}{g[6]}{_fmt(b, g[11])}"

    return _TIME_LINE_RE.sub(repl, text)


def apply_piecewise_sync_to_text(
    text: str,
    speed: float,
    cue_offsets: list[float] | tuple[float, ...],
) -> str:
    """Apply per-cue offsets (plus optional speed factor) while preserving cue order."""
    idx = 0
    prev_end = 0.0
    n_off = len(cue_offsets)

    def repl(m: re.Match[str]) -> str:
        nonlocal idx, prev_end
        g = m.groups()
        orig_a = _to_sec(g[1], g[2], g[3], g[5])
        orig_b = _to_sec(g[8], g[9], g[10], g[12])
        if orig_b > orig_a and idx < n_off:
            off = cue_offsets[idx]
            idx += 1
        else:
            off = cue_offsets[idx - 1] if idx > 0 and n_off > 0 else 0.0
        a = max(0.0, orig_a * speed + off)
        b = max(a + 0.1, orig_b * speed + off)
        if a < prev_end:
            dur = b - a
            a = prev_end
            b = a + max(0.1, dur)
        prev_end = b
        return f"{_fmt(a, g[4])}{g[6]}{_fmt(b, g[11])}"

    return _TIME_LINE_RE.sub(repl, text)


def _bitset(intervals: list[tuple[float, float]], speed: float, offset: float, nbins: int) -> int:
    buf = bytearray(b"0" * nbins)
    for a, b in intervals:
        i = max(0, int(round((a * speed + offset) / RES)))
        j = min(nbins, int(round((b * speed + offset) / RES)))
        if j > i:
            buf[i:j] = b"1" * (j - i)
    return int(buf[::-1].decode(), 2)


def _bitset_from_signal(signal: list[float], nbins: int) -> int:
    buf = bytearray(b"0" * nbins)
    lim = min(len(signal), nbins)
    for i in range(lim):
        if signal[i] > 0.0:
            buf[i] = 49  # ord('1')
    return int(buf[::-1].decode(), 2)


def _popcount(x: int) -> int:
    return x.bit_count() if hasattr(int, "bit_count") else bin(x).count("1")


def _pearson(c: int, na: int, nb: int, n: int) -> float:
    den = math.sqrt(na * (n - na) * nb * (n - nb)) if 0 < na < n and 0 < nb < n else 0.0
    return (c * n - na * nb) / den if den > 0 else 0.0


def _coarse_global_search(
    audio_bits: int,
    audio_n: int,
    n_eff: int,
    nbins: int,
    cues: list[tuple[float, float]],
    *,
    max_offset: float = MAX_OFFSET_SEC,
) -> tuple[tuple[float, float, int], tuple[float, float, int]]:
    """Fast bitset correlation across standard FPS speeds and ±max_offset.

    Returns (best_overall, best_for_speed_1) where each tuple is (pearson_r, speed, k_bin).
    """
    kmax = int(max_offset / RES)
    pad = kmax + 200
    best_all = (-2.0, 1.0, 0)
    best_s1 = (-2.0, 1.0, 0)

    for sp in SPEED_CANDIDATES:
        base = _bitset(cues, sp, pad * RES, nbins + 2 * pad)
        base_n = _popcount(base)
        if base_n == 0:
            continue
        sp_best_sc = -2.0
        sp_best_k = 0
        for k in range(-kmax, kmax + 1):
            shifted = base >> (pad - k)
            sc = _pearson(_popcount(audio_bits & shifted), audio_n, base_n, n_eff)
            if sc > sp_best_sc:
                sp_best_sc = sc
                sp_best_k = k
        cand = (sp_best_sc, sp, sp_best_k)
        if cand[0] > best_all[0]:
            best_all = cand
        if abs(sp - 1.0) < 1e-9:
            best_s1 = cand
    return best_all, best_s1


def _alass_dp_l1(
    signal: list[float],
    cues: list[tuple[float, float]],
    *,
    speed: float = 1.0,
    center_k: int = 0,
    radius_bins: int = 300,
    split_penalty: float = 45.0,
    dist_penalty_per_sec: float = 6.0,
) -> tuple[float, float, list[int]]:
    """O(M * W) non-overlapping piecewise DP with split + L1 jump-distance penalty.

    Returns (best_dp_score, best_constant_offset_score, per_cue_k_bins).
    """
    n = len(signal)
    pref = [0.0] * (n + 1)
    acc = 0.0
    for i, v in enumerate(signal):
        acc += v
        pref[i + 1] = acc

    k_lo = center_k - radius_bins
    k_hi = center_k + radius_bins
    W = k_hi - k_lo + 1
    alpha = dist_penalty_per_sec * RES

    cue_bins = []
    for s, e in cues:
        a_i = int(round((s * speed) / RES))
        b_i = max(a_i + 1, int(round((e * speed) / RES)))
        cue_bins.append((a_i, b_i))

    M = len(cue_bins)
    dp_prev = [0.0] * W
    const_tot = [0.0] * W
    back_ptr = [array.array("h", [-1] * W) for _ in range(M)]

    a0, b0 = cue_bins[0]
    dur0 = b0 - a0
    for j in range(W):
        k = k_lo + j
        ca, cb = a0 + k, b0 + k
        if cb <= 0 or ca >= n:
            sc = -0.25 * dur0
        else:
            sc = pref[n if cb > n else cb] - pref[0 if ca < 0 else ca]
        dp_prev[j] = sc
        const_tot[j] = sc

    for i in range(1, M):
        ai, bi = cue_bins[i]
        prev_b = cue_bins[i - 1][1]
        gap_bins = max(0, ai - prev_b)
        gap_sec = gap_bins * RES
        if gap_sec >= 8.0:
            pen = split_penalty * 0.50
        elif gap_sec >= 4.0:
            pen = split_penalty * 0.75
        elif gap_sec >= 2.0:
            pen = split_penalty
        else:
            pen = split_penalty * 1.6

        # Forward L1 envelope: max_{j' <= j} (dp_prev[j'] - alpha * (j - j'))
        fwd_val = [0.0] * W
        fwd_idx = [0] * W
        fv = dp_prev[0]
        fi = 0
        fwd_val[0] = fv
        fwd_idx[0] = fi
        for j in range(1, W):
            cand = fv - alpha
            if dp_prev[j] >= cand:
                fv = dp_prev[j]
                fi = j
            else:
                fv = cand
            fwd_val[j] = fv
            fwd_idx[j] = fi

        # Backward L1 envelope with non-overlap bound j' <= j + gap_bins
        bwd_val = [-1e18] * W
        bwd_idx = [0] * W
        if gap_bins > 0:
            dq: deque[tuple[int, float]] = deque()
            for j in range(W - 1, -1, -1):
                key_v = dp_prev[j] - alpha * j
                while dq and dq[-1][1] <= key_v:
                    dq.pop()
                dq.append((j, key_v))
                while dq[0][0] > j + gap_bins:
                    dq.popleft()
                bwd_idx[j] = dq[0][0]
                bwd_val[j] = dq[0][1] + alpha * j

        dp_cur = [0.0] * W
        bp = back_ptr[i]
        dur = bi - ai
        for j in range(W):
            k = k_lo + j
            ca, cb = ai + k, bi + k
            if cb <= 0 or ca >= n:
                sc = -0.25 * dur
            else:
                sc = pref[n if cb > n else cb] - pref[0 if ca < 0 else ca]
            const_tot[j] += sc

            best_jump = fwd_val[j]
            best_src = fwd_idx[j]
            if bwd_val[j] > best_jump:
                best_jump = bwd_val[j]
                best_src = bwd_idx[j]

            jump_v = best_jump - pen
            stay_v = dp_prev[j]
            if stay_v >= jump_v:
                dp_cur[j] = stay_v + sc
                bp[j] = -1
            else:
                dp_cur[j] = jump_v + sc
                bp[j] = best_src
        dp_prev = dp_cur

    best_j = max(range(W), key=lambda j: dp_prev[j])
    best_total = dp_prev[best_j]
    best_const = max(const_tot)
    ks = [0] * M
    j = best_j
    for i in range(M - 1, -1, -1):
        ks[i] = k_lo + j
        if i > 0 and back_ptr[i][j] >= 0:
            j = back_ptr[i][j]
    return best_total, best_const, ks


def _normalize_signal(signal: list[float]) -> list[float]:
    n = len(signal)
    if n == 0:
        return []
    mean = sum(signal) / n
    var = sum((v - mean) ** 2 for v in signal) / n
    sd = math.sqrt(var)
    if sd < 1e-9:
        return [0.0] * n
    return [(v - mean) / sd for v in signal]


def _peak_sharpness(
    signal: list[float],
    aligned: list[tuple[float, float]],
) -> tuple[float, float]:
    """Return (s0, drop) measuring how sharply S(0) stands above ±1.5s..±5.0s shifts."""
    n = len(signal)
    pref = [0.0] * (n + 1)
    acc = 0.0
    for i, v in enumerate(signal):
        acc += v
        pref[i + 1] = acc

    bins = [
        (int(round(s / RES)), max(int(round(s / RES)) + 1, int(round(e / RES))))
        for s, e in aligned
    ]
    tot = sum(b - a_ for a_, b in bins) or 1

    def score_shift(dk: int) -> float:
        s = 0.0
        for ai, bi in bins:
            ca, cb = ai + dk, bi + dk
            if cb <= 0 or ca >= n:
                continue
            s += pref[n if cb > n else cb] - pref[0 if ca < 0 else ca]
        return s / tot

    s0 = score_shift(0)
    flank_max = max(score_shift(dk) for dk in range(-50, 51) if abs(dk) >= 15)
    return s0, s0 - flank_max


def _count_segments(ks: list[int]) -> int:
    if not ks:
        return 0
    return 1 + sum(1 for i in range(1, len(ks)) if ks[i] != ks[i - 1])


def estimate_piecewise_sync(
    signal: list[float],
    cues: list[tuple[float, float]],
    *,
    max_offset: float = MAX_OFFSET_SEC,
) -> SyncResult:
    """Align cues to a zero-mean per-0.1s speech signal (handles FPS drift + ad-break jumps)."""
    if len(signal) < 200 or len(cues) < 20:
        return SyncResult(False, reason="not enough data")

    norm_sig = _normalize_signal(signal)
    n_eff = len(norm_sig)
    span = max(len(norm_sig) * RES, cues[-1][1])
    nbins = int(span / RES) + int(max_offset / RES) + 200
    audio_bits = _bitset_from_signal(norm_sig, nbins)
    audio_n = _popcount(audio_bits)
    if audio_n == 0:
        return SyncResult(False, reason="no speech")

    best_all, best_s1 = _coarse_global_search(
        audio_bits, audio_n, n_eff, nbins, cues, max_offset=max_offset
    )

    # Penalties calibrated for unit-variance signal (std = 1.0).
    split_pen = 135.0
    dist_pen = 18.0
    radius_bins = int(DP_RADIUS_SEC / RES)

    dp_s1, _c1, ks_s1 = _alass_dp_l1(
        norm_sig,
        cues,
        speed=1.0,
        center_k=best_s1[2],
        radius_bins=radius_bins,
        split_penalty=split_pen,
        dist_penalty_per_sec=dist_pen,
    )
    chosen_speed = 1.0
    chosen_dp = dp_s1
    chosen_ks = ks_s1

    if abs(best_all[1] - 1.0) > 1e-6:
        dp_fps, _cf, ks_fps = _alass_dp_l1(
            norm_sig,
            cues,
            speed=best_all[1],
            center_k=best_all[2],
            radius_bins=radius_bins,
            split_penalty=split_pen,
            dist_penalty_per_sec=dist_pen,
        )
        # Prefer standard speed=1.0 unless the FPS ratio beats it decisively.
        if dp_fps > dp_s1 * 1.10:
            chosen_speed = best_all[1]
            chosen_dp = dp_fps
            chosen_ks = ks_fps

    # Untouched score (speed=1.0, offset=0.0)
    n_sig = len(norm_sig)
    k0_score = 0.0
    tot_cue_bins = 0
    for s, e in cues:
        a_i = int(round(s / RES))
        b_i = max(a_i + 1, int(round(e / RES)))
        tot_cue_bins += b_i - a_i
        if b_i <= 0 or a_i >= n_sig:
            k0_score += -0.25 * (b_i - a_i)
        else:
            ca = 0 if a_i < 0 else a_i
            cb = n_sig if b_i > n_sig else b_i
            k0_score += sum(norm_sig[ca:cb])

    # Aligned Pearson r over active audio span + Bartlett lag-5 autocorrelation guard
    aligned_intervals = [
        (s * chosen_speed + k * RES, e * chosen_speed + k * RES)
        for (s, e), k in zip(cues, chosen_ks)
    ]
    audio_active_bits = _bitset_from_signal(norm_sig, n_eff)
    aligned_bits = _bitset(aligned_intervals, 1.0, 0.0, n_eff)
    aligned_r = _pearson(
        _popcount(audio_active_bits & aligned_bits),
        _popcount(audio_active_bits),
        _popcount(aligned_bits),
        n_eff,
    )
    rho5 = max(
        0.0,
        min(
            0.90,
            sum(norm_sig[i] * norm_sig[i - 5] for i in range(5, n_eff)) / max(1, n_eff - 5),
        ),
    )
    min_r = 0.12 + 0.40 * max(0.0, rho5 - 0.35)
    _s0, peak_drop = _peak_sharpness(norm_sig, aligned_intervals)

    avg_per_bin = chosen_dp / max(1, tot_cue_bins)
    segs = _count_segments(chosen_ks)
    offsets = tuple(round(k * RES, 3) for k in chosen_ks)
    sorted_off = sorted(offsets)
    median_off = sorted_off[len(sorted_off) // 2]
    max_abs_off = max(abs(o) for o in offsets)
    note = f"segs={segs} r={aligned_r:.2f} drop={peak_drop:.3f} avg={avg_per_bin:.3f}"

    if peak_drop < 0.015 or avg_per_bin < 0.015 or aligned_r < min_r:
        return SyncResult(False, chosen_speed, median_off, aligned_r, f"low confidence {note}", peak_drop, segs)
    if abs(chosen_speed - 1.0) < 1e-6 and max_abs_off <= 0.25:
        return SyncResult(False, 1.0, 0.0, aligned_r, f"already in sync {note}", peak_drop, segs)
    if chosen_dp < k0_score + 40.0:
        return SyncResult(False, chosen_speed, median_off, aligned_r, f"no clear gain {note}", peak_drop, segs)
    return SyncResult(
        True,
        chosen_speed,
        median_off,
        aligned_r,
        f"ok {note}",
        peak_drop,
        segs,
        offsets,
    )


def estimate_sync(
    speech: list[tuple[float, float]],
    cues: list[tuple[float, float]],
    *,
    max_offset: float = MAX_OFFSET_SEC,
) -> SyncResult:
    """Align cues to binary speech intervals (used directly by unit tests and callers)."""
    if len(speech) < 20 or len(cues) < 20:
        return SyncResult(False, reason="not enough data")
    span = max(speech[-1][1], cues[-1][1] * 1.1) + 5.0
    n = int(span / RES) + 1
    prob = [0.0] * n
    for a, b in speech:
        i = max(0, int(round(a / RES)))
        j = min(n, int(round(b / RES)))
        for t in range(i, j):
            prob[t] = 1.0
    mean_p = sum(prob) / n
    signal = [p - mean_p for p in prob]
    return estimate_piecewise_sync(signal, cues, max_offset=max_offset)


def _ffmpeg_exe() -> str:
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def extract_speech_signal(video_path: Path, step_sec: float = RES) -> list[float]:
    """Extract zero-mean dialogue-band speech activity per 0.1s bin via ffmpeg PCM.

    Uses a 30s local rolling-window baseline (so quiet dialogue scenes after loud
    music transitions stay clearly visible) plus short-term syllabic modulation
    weighting to suppress steady background music stings.
    """
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
    sr = 8000
    cmd = [
        _ffmpeg_exe(), "-hide_banner", "-nostdin", "-vn", "-sn",
        "-i", str(video_path),
        "-map", "0:a:0",
        "-ac", "1", "-ar", str(sr),
        "-af", "highpass=f=280,lowpass=f=3200",
        "-f", "s16le", "pipe:1",
    ]
    proc = subprocess.run(cmd, capture_output=True, creationflags=flags)
    raw = proc.stdout
    n_samples = len(raw) // 2
    if n_samples < sr * 10:
        return []
    samples = array.array("h")
    samples.frombytes(raw[: n_samples * 2])

    # Compute 0.05s sub-frames (2 per 0.1s bin) to capture 3-8 Hz speech syllable modulation
    sub_hop = int(sr * (step_sec * 0.5))
    n_sub = n_samples // sub_hop
    n_frames = n_sub // 2
    if n_frames < 100:
        return []

    sub_db = [0.0] * n_sub
    for sf in range(n_sub):
        base = sf * sub_hop
        seg = samples[base : base + sub_hop : 2]
        acc = 0.0
        for x in seg:
            acc += x * x
        rms = math.sqrt(acc / len(seg)) / 32768.0
        sub_db[sf] = max(-70.0, 20.0 * math.log10(rms + 1e-6))

    # Downsample to 0.1s RMS + short-term syllabic modulation (mean |delta dB| over ±0.25s)
    rms_db = [0.5 * (sub_db[2 * f] + sub_db[2 * f + 1]) for f in range(n_frames)]
    mod = [0.0] * n_frames
    for f in range(n_frames):
        s0 = max(1, 2 * f - 4)
        s1 = min(n_sub, 2 * f + 6)
        if s1 > s0:
            mod[f] = sum(abs(sub_db[j] - sub_db[j - 1]) for j in range(s0, s1)) / (s1 - s0)

    # Global floor & ceiling
    s_db = sorted(rms_db)
    p15 = s_db[int(n_frames * 0.15)]
    p85 = s_db[int(n_frames * 0.85)]
    g_span = max(6.0, p85 - p15)
    g_mid = p15 + 0.40 * g_span
    g_scale = max(2.5, 0.22 * g_span)

    # Fast O(N) 30-second rolling local mean of rms_db
    win_half = 150  # ±15s
    pref = [0.0] * (n_frames + 1)
    acc = 0.0
    for i, v in enumerate(rms_db):
        acc += v
        pref[i + 1] = acc

    s_mod = sorted(mod)
    mod_ref = max(1.5, s_mod[int(n_frames * 0.65)])

    prob = [0.0] * n_frames
    for f in range(n_frames):
        lo = 0 if f < win_half else f - win_half
        hi = n_frames if f + win_half + 1 > n_frames else f + win_half + 1
        loc_mean = (pref[hi] - pref[lo]) / (hi - lo)
        # Local speech contrast (positive when louder than surrounding 30s average)
        loc_p = 1.0 / (1.0 + math.exp(-max(-8.0, min(8.0, (rms_db[f] - (loc_mean - 1.0)) / 3.8))))
        # Global loudness guard (keeps deep silence near 0)
        glob_p = 1.0 / (1.0 + math.exp(-max(-8.0, min(8.0, (rms_db[f] - g_mid) / g_scale))))
        # Syllabic modulation boost (steady music has low mod; speech has crisp bursts)
        mod_w = 0.72 + 0.28 * min(1.5, mod[f] / mod_ref)
        prob[f] = (0.62 * loc_p + 0.38 * glob_p) * mod_w

    mean_p = sum(prob) / n_frames
    return [p - mean_p for p in prob]


def autosync_subtitle_file(video_path: Path, sub_path: Path) -> SyncResult:
    """Align `sub_path` (.srt/.vtt) to `video_path` in place; keeps `<name>.orig` backup."""
    if sub_path.suffix.lower() not in {".srt", ".vtt"}:
        return SyncResult(False, reason="unsupported format")
    if not video_path.is_file() or not sub_path.is_file():
        return SyncResult(False, reason="file missing")
    with _run_lock:
        text = sub_path.read_text(encoding="utf-8", errors="replace")
        cues = parse_cues(text)
        signal = extract_speech_signal(video_path)
        res = estimate_piecewise_sync(signal, cues)
        if res.applied:
            backup = sub_path.with_suffix(sub_path.suffix + ".orig")
            if not backup.exists():
                backup.write_text(text, encoding="utf-8")
            if res.cue_offsets and len(res.cue_offsets) == len(cues):
                updated = apply_piecewise_sync_to_text(text, res.speed, res.cue_offsets)
            else:
                updated = apply_sync_to_text(text, res.speed, res.offset_sec)
            sub_path.write_text(updated, encoding="utf-8")
        return res
