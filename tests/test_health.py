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
