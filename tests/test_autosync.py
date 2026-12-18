import random

from offline_video.subtitles import autosync as a


def _speech(seed=3, n=400):
    rnd = random.Random(seed)
    t, out = 20.0, []
    for _ in range(n):
        d = rnd.uniform(0.8, 4.0)
        out.append((t, t + d))
        t += d + rnd.uniform(0.4, 6.0)
    return out


def _srt(cues):
    return "\n".join(
        f"{i}\n{a._fmt(s, ',')} --> {a._fmt(e, ',')}\nx\n" for i, (s, e) in enumerate(cues, 1)
    )


def test_recovers_offset_and_fps_stretch():
    speech = _speech()
    speed0, off0 = 25.0 / 23.976, 7.3
    cues = [((s - off0) / speed0, (e - off0) / speed0) for s, e in speech]
    res = a.estimate_sync(speech, a.parse_cues(_srt(cues)))
    assert res.applied
    assert abs(res.speed - speed0) < 1e-3
    assert abs(res.offset_sec - off0) <= 0.25


def test_recovers_piecewise_commercial_break_jumps():
    speech = _speech(seed=11, n=480)
    # 4 acts with commercial-break jumps: +1.0s, +2.6s, +5.0s, +8.4s
    true_offsets = []
    cues = []
    for idx, (s, e) in enumerate(speech):
        if idx < 120:
            off = 1.0
        elif idx < 240:
            off = 2.6
        elif idx < 360:
            off = 5.0
        else:
            off = 8.4
        true_offsets.append(off)
        cues.append((s - off, e - off))
    res = a.estimate_sync(speech, a.parse_cues(_srt(cues)))
    assert res.applied
    assert abs(res.speed - 1.0) < 1e-6
    assert res.segments >= 4
    assert len(res.cue_offsets) == len(cues)
    # Check interior cues of each act are within 0.2s of true offset
    for idx in (60, 180, 300, 420):
        assert abs(res.cue_offsets[idx] - true_offsets[idx]) <= 0.25


def test_already_in_sync_is_untouched():
    speech = _speech(seed=5)
    res = a.estimate_sync(speech, a.parse_cues(_srt(speech)))
    assert not res.applied


def test_garbage_is_rejected():
    res = a.estimate_sync(_speech(seed=1), a.parse_cues(_srt(_speech(seed=99))))
    assert not res.applied


def test_rewrite_text_roundtrip():
    src = "1\n00:00:10,000 --> 00:00:12,500\nhi\n"
    out = a.apply_sync_to_text(src, 1.0, 2.0)
    assert "00:00:12,000 --> 00:00:14,500" in out


def test_piecewise_rewrite_preserves_monotonic_order():
    src = (
        "1\n00:00:10,000 --> 00:00:12,000\nfirst\n\n"
        "2\n00:00:13,000 --> 00:00:15,000\nsecond\n"
    )
    out = a.apply_piecewise_sync_to_text(src, 1.0, [3.0, 1.0])
    cues = a.parse_cues(out)
    assert len(cues) == 2
    assert cues[0] == (13.0, 15.0)
    assert cues[1][0] >= cues[0][1]
