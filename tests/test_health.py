"""Sức khoẻ máy (CPU/RAM/ổ đĩa qua Windows API) + thống kê / cảnh báo luồng camera."""
import os
import time

import pytest

import qc_health as H
from qc_video import StreamReader


def test_levels_and_format():
    assert H.level(10) == "ok" and H.level(80) == "warn" and H.level(95) == "crit" and H.level(None) == "?"
    assert H.fmt_rate(2350) == "2,35 Mbps" and H.fmt_rate(512) == "512 kbps" and H.fmt_rate(None) == "?"


def test_monitor_reads_machine():
    m = H.Monitor()
    sum(i * i for i in range(200000))
    time.sleep(0.3)
    s = m.sample()
    assert s["cpu"] is not None and 0 <= s["cpu"] <= 100
    assert s["app_cpu"] is not None and 0 <= s["app_cpu"] <= 100
    assert s["mem"]["total"] > 1024 ** 3 and 0 < s["mem"]["pct"] <= 100
    assert s["app_mem"] > 10 * 1024 ** 2
    assert s["disks"] and all(0 <= d["pct"] <= 100 and d["drive"].endswith(":") for d in s["disks"])
    parts = H.summary_parts(s)
    assert parts[0][0].startswith("CPU ") and any(p[0].startswith("RAM ") for p in parts)


def test_stream_warnings_and_line():
    ok = {"status": "OK", "kbps": 2048, "fps": 15, "codec": "H.264", "w": 1920, "h": 1080, "age": 0.1,
          "reconnects": 0, "error": ""}
    assert H.stream_warnings(ok) == []
    assert H.stream_line(ok) == "H.264 1920×1080 · 15 fps · 2,05 Mbps"
    lost = dict(ok, status="Mất kết nối", age=12, reconnects=2, error="Connection refused")
    w = H.stream_warnings(lost)
    assert w[0] == "Mất kết nối: thiết bị từ chối kết nối" and "Đã kết nối lại 2 lần" in w
    assert H.short_error("[Errno 138] Error number -138 occurred: 'rtmp://x'") == "không kết nối được"
    stale = dict(ok, age=8)
    assert H.stream_warnings(stale) == ["Không có hình mới 8 s"]
    slow = dict(ok, fps=2, kbps=30)
    assert "FPS thấp (2.0)" in H.stream_warnings(slow) and any("rất thấp" in x for x in H.stream_warnings(slow))


def test_stream_reader_stats_from_file(tmp_path):
    from qc_mock import make_test_video
    path = make_test_video(str(tmp_path / "v.mp4"), 640, 360, label="T")
    r = StreamReader(path, "t")
    r.start()
    try:
        for _ in range(40):
            st = r.stats()
            if st["fps"] and st["kbps"]:
                break
            time.sleep(0.1)
        assert st["w"] == 640 and st["h"] == 360 and st["codec"] and st["fps"] > 3 and st["kbps"] > 0, st
    finally:
        r.stop()


def test_stream_reader_bad_url_counts_errors():
    r = StreamReader("rtmp://127.0.0.1:1/khong", "x")
    r.start()
    try:
        for _ in range(60):
            if r.status == "Mất kết nối":
                break
            time.sleep(0.1)
        st = r.stats()
        assert st["status"] == "Mất kết nối" and st["age"] is None
        assert H.stream_warnings(st)[0].startswith("Mất kết nối")
    finally:
        r.stop()


def test_status_badge():
    ok = {"status": "OK", "kbps": 2350, "fps": 15, "age": 0.2, "reconnects": 0}
    assert H.status_badge(ok) == ("● Đang phát · 2,35 Mbps · 15 fps", "ok")
    assert H.status_badge(ok, small=True) == ("● 2,35 Mbps", "ok")
    assert H.status_badge(dict(ok, status="Mất kết nối", age=None, reconnects=3)) == ("● Mất kết nối (lần 3)", "crit")
    assert H.status_badge(dict(ok, status="Đang kết nối", age=None)) == ("● Đang kết nối…", "warn")
    assert H.status_badge(dict(ok, age=7))[1] == "warn"
    assert H.status_badge(dict(ok, fps=3))[1] == "warn"
    assert H.status_badge(dict(ok, kbps=None)) == ("● Đang phát · 15 fps", "ok")
    assert H.status_badge(None) == ("", "?")


def test_gpu_and_network_helpers():
    eng = {"pid_1_luid_0x1_phys_0_eng_0_engtype_3D": 30.0, "pid_2_luid_0x1_phys_0_eng_0_engtype_3D": 15.0,
           "pid_1_luid_0x1_phys_0_eng_3_engtype_VideoDecode": 20.0}
    assert H.gpu_util(eng) == 45.0 and H.gpu_util({}) is None
    n = H.net_summary({"Ethernet": 125000.0, "isatap.x": 9e9}, {"Ethernet": 12500.0}, {"Ethernet": 1e9, "isatap.x": 1e5})
    assert n["up"] == 1 and n["rx"] == 1000 and n["tx"] == 100 and n["bw"] == 1e6 and n["pct"] == pytest.approx(0.1)
    assert H.net_summary({}, {}, {})["up"] == 0
    parts = H.summary_parts({"cpu": 10, "gpu": {"name": "RX 570", "pct": 85, "mem": 2 * 1024 ** 3},
                             "net": n})
    txt = dict(parts)
    assert txt["GPU 85%"] == "warn"
    assert txt["Mạng ↓1,00 Mbps ↑100 kbps"] == "ok"
    assert ("Mạng: mất kết nối", "crit") in H.summary_parts({"net": H.net_summary({}, {}, {})})
    assert H.short_gpu("AMD Radeon RX 570 Series") == "Radeon RX 570"


def test_monitor_reads_gpu_and_network():
    m = H.Monitor()
    time.sleep(0.5)
    s = m.sample()
    if not m.pdh.ok:
        pytest.skip("Máy không có bộ đếm PDH")
    assert s["net"] is not None and s["net"]["up"] >= 1
    if s["gpu"]:
        assert s["gpu"]["pct"] is None or 0 <= s["gpu"]["pct"] <= 100
