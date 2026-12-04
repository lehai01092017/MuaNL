"""Nguồn 'Màn hình máy tính' + 'Video (file)' có âm thanh; chặn cửa sổ Live View khỏi màn hình đang làm nguồn phát."""
import time

import numpy as np
import pytest

import qc_audio as A
import qc_liveview as L
import qc_sources as S

FOUR = L._fake_monitors("0,0,1920,1080;1920,0,1920,1080;3840,0,1920,1080;0,1080,1920,1080")


def _video_with_audio(path):
    import av
    c = av.open(path, "w")
    v = c.add_stream("libx264", rate=15)
    v.width, v.height, v.pix_fmt = 320, 240, "yuv420p"
    a = c.add_stream("aac", rate=48000)
    a.layout = "stereo"
    for i in range(45):
        for pk in v.encode(av.VideoFrame.from_ndarray(np.full((240, 320, 3), i * 5 % 255, np.uint8), format="bgr24")):
            c.mux(pk)
    t = np.arange(48000 * 3) / 48000
    s = (0.4 * np.sin(2 * np.pi * 440 * t) * 32767).astype(np.int16)
    af = av.AudioFrame.from_ndarray(np.stack([s, s]).reshape(1, -1, order="F"), format="s16", layout="stereo")
    af.sample_rate = 48000
    for pk in a.encode(af):
        c.mux(pk)
    for st in (a, v):
        for pk in st.encode(None):
            c.mux(pk)
    c.close()
    return path


def test_screen_source_and_blocked():
    m3 = FOUR[2]
    src = S.make_screen_source(m3, "Màn hình 3", {"kind": "dshow", "device": "Stereo Mix (Realtek)"})
    assert src["main_uri"] == "screen:3840,0,1920,1080" and S.parse_screen_url(src["main_uri"]) == (3840, 0, 1920, 1080)
    assert S.blocked_monitors([src, {"ip": "1.1.1.1"}]) == {m3["name"]}
    assert S.blocked_monitors([dict(src, block=False)]) == set()
    assert S.is_windows_mix("Stereo Mix (Realtek High Definition Audio)") and not S.is_windows_mix("Microphone (USB)")
    assert S.parse_screen_url("screen:x") is None and S.parse_screen_url("rtsp://a") is None


def test_choose_and_guard_rect_with_4_monitors():
    blocked = {FOUR[1]["name"]}                                   # màn hình 2 đang làm nguồn phát
    for _ in range(5):
        m = L.choose_monitor(FOUR, used={FOUR[0]["name"]}, blocked=blocked)
        assert m["name"] != FOUR[1]["name"]
    assert L.choose_monitor(FOUR, set(), {m["name"] for m in FOUR}) is None
    inside = [2100, 100, 800, 600]                                # cửa sổ kéo vào màn hình 2
    back = L.guard_rect(inside, FOUR, blocked, last_ok=[100, 100, 800, 600])
    assert back == [100, 100, 800, 600]
    moved = L.guard_rect(inside, FOUR, blocked)                   # không có vị trí cũ -> giữa màn hình được phép đầu tiên
    assert L.monitor_of(moved, FOUR) not in blocked
    assert L.guard_rect([100, 100, 800, 600], FOUR, blocked) is None
    assert L.guard_rect(inside, FOUR, set()) is None


def test_file_source_with_audio(tmp_path):
    p = _video_with_audio(str(tmp_path / "av.mp4"))
    src = S.make_source("file", p)
    assert src["src_kind"] == "file" and src["audio"] == {"kind": "file"} and src["model"] == "av"
    inp = A.audio_input(src["audio"], src["main_uri"])
    assert inp == (p, None)
    assert A.audio_input({}, p) is None and A.audio_input({"kind": "dshow", "device": "Mic"}) == ("audio=Mic", "dshow")
    with pytest.raises(ValueError):
        S.make_source("file", str(tmp_path / "khong_co.mp4"))
    bad = tmp_path / "hong.mp4"                                    # file hỏng / không phải video
    bad.write_bytes(bytes(4096))
    with pytest.raises(ValueError, match="FFmpeg|giải mã|không có hình"):
        S.make_source("file", str(bad))

    class Quiet:                                                   # loa giả: không phát tiếng khi chạy test
        def __init__(self, v):
            self.n = 0

        def write(self, pcm):
            self.n += 1

        def close(self):
            pass
    t = A.AudioTap(p, None, play=True, player_factory=Quiet)
    t.start()
    try:
        for _ in range(40):
            if t.level > 0.1:
                break
            time.sleep(0.1)
        assert 0.2 < t.level < 0.35 and not t.error                 # sin 0,4 -> RMS ~0,28
    finally:
        t.stop()


def test_audio_manager_one_at_a_time(tmp_path):
    p = _video_with_audio(str(tmp_path / "b.mp4"))

    class Quiet:
        def __init__(self, v):
            pass

        def write(self, pcm):
            pass

        def close(self):
            pass
    try:
        assert A.AUDIO.toggle("a", p, None, player_factory=Quiet) is True
        assert A.AUDIO.playing("a")
        A.AUDIO.start("b", p, None, player_factory=Quiet)
        assert not A.AUDIO.playing("a") and A.AUDIO.playing("b")
        assert A.AUDIO.toggle("b", p, None, player_factory=Quiet) is False and A.AUDIO.level("b") is None
    finally:
        A.AUDIO.stop()


def test_rms_and_waveout_silent():
    s = (np.sin(np.arange(4800) / 10) * 16000).astype(np.int16).tobytes()
    assert 0.3 < A.rms_level(s) < 0.4 and A.rms_level(b"") == 0.0
    try:
        w = A.WaveOut(volume=0.0)                                  # mở loa nhưng âm lượng 0
    except OSError:
        pytest.skip("Máy không có thiết bị phát tiếng (vd máy build GitHub)")
    try:
        assert w.write(b"\0" * 9600)
    finally:
        w.close()


def test_real_screen_capture():
    """Quay thật màn hình chính (chỉ giữ trong bộ nhớ, không lưu)."""
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass
    mons = L.monitors()
    if not mons:
        pytest.skip("không đọc được màn hình")
    ok, msg = S.probe(S.screen_url(L.primary(mons)["rect"]), timeout=10)
    assert ok, msg


def test_video_filetypes_and_formats(tmp_path):
    ft = S.video_filetypes()
    assert ft[0][0] == "Tất cả video" and ft[-1] == ("Tất cả file", "*.*")
    for e in ("mp4", "mkv", "avi", "mov", "ts", "m2ts", "flv", "wmv", "webm", "mpg", "3gp", "mxf", "h264", "hevc"):
        assert f"*.{e}" in ft[0][1]
    import av
    import numpy as np
    for ext, codec in (("mkv", "libx264"), ("avi", "mpeg4"), ("webm", "libvpx"), ("ts", "libx264"), ("flv", "flv")):
        p = str(tmp_path / f"v.{ext}")
        try:
            c = av.open(p, "w")
            v = c.add_stream(codec, rate=15)
        except Exception:
            continue                                   # bộ mã hoá không có trong bản FFmpeg này: bỏ qua loại đó
        v.width, v.height, v.pix_fmt = 160, 120, "yuv420p"
        for i in range(20):
            for pk in v.encode(av.VideoFrame.from_ndarray(np.full((120, 160, 3), i * 10, np.uint8), format="bgr24")):
                c.mux(pk)
        for pk in v.encode(None):
            c.mux(pk)
        c.close()
        src = S.make_source("file", p)
        ok, msg = S.probe(src["main_uri"], timeout=8)
        assert ok, (ext, msg)


def test_audio_tap_without_speaker(tmp_path):
    """Không mở được loa (máy không có thiết bị tiếng) -> vẫn đọc và đo mức âm, không treo."""
    p = _video_with_audio(str(tmp_path / "av2.mp4"))

    def no_speaker(v):
        raise OSError("Không mở được loa (waveOutOpen lỗi 2)")
    t = A.AudioTap(p, None, play=True, player_factory=no_speaker)
    t.start()
    try:
        deadline = time.time() + 10
        while time.time() < deadline and t.frames < 3:
            time.sleep(0.1)
        assert t.frames >= 3 and t.play is False and "loa" in t.error
    finally:
        t.stop()
