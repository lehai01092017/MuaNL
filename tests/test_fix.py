"""L1/L2: sửa cảnh báo phân tích + đồng bộ giờ (máy tính / thiết bị / NTP) trên camera giả."""
import json
import os
import socket
import struct
import threading
import time

import pytest

import qc_analyze as A
import qc_fix as F
import qc_onvif as O
from mock_onvif import MockCamera


def info_of(m):
    return O.enrich(m.host, m.port, "admin", "test123", web_port=m.port, timeout=3)


def test_tz_parse():
    assert F.tz_offset_s("GMT-07:00") == 7 * 3600
    assert F.tz_offset_s("CST-7:00:00") == 7 * 3600
    assert F.tz_offset_s("UTC0") == 0
    assert F.tz_offset_s("EST+5") == -5 * 3600
    assert F.tz_offset_s("") is None and F.tz_offset_s("???") is None
    assert O.posix_tz(7 * 3600) == "GMT-07:00" and O.posix_tz(-5 * 3600 - 1800) == "GMT+05:30"
    assert F.tz_label(7 * 3600) == "GMT+7" and F.tz_label(19800) == "GMT+5:30"
    pc = 7 * 3600
    assert F.tz_differs("GMT0", pc) and not F.tz_differs("CST-7:00:00", pc)
    assert not F.tz_differs("GMT+07:00", pc)        # chỉ khác dấu (hãng không theo POSIX): không sửa nhầm
    assert not F.tz_differs("", pc)


@pytest.fixture
def fake_ntp():
    """Máy chủ NTP giả trên 127.0.0.1, nhanh hơn máy tính 100 giây."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    s.settimeout(0.2)
    stop = threading.Event()

    def serve():
        while not stop.is_set():
            try:
                data, addr = s.recvfrom(512)
            except OSError:
                continue
            t = time.time() + 100 + F.NTP_EPOCH
            resp = bytearray(48)
            resp[0] = 0x24
            resp[40:48] = struct.pack("!II", int(t), int((t % 1) * 2 ** 32))
            s.sendto(bytes(resp), addr)
    th = threading.Thread(target=serve, daemon=True)
    th.start()
    yield s.getsockname()[1]
    stop.set()
    th.join()
    s.close()


def test_sntp_query(fake_ntp, monkeypatch):
    real = socket.getaddrinfo
    monkeypatch.setattr(socket, "getaddrinfo", lambda h, p, *a: real(h, fake_ntp if p == 123 else p, *a))
    off = F.sntp_query("127.0.0.1", timeout=2).total_seconds()
    assert 99 < off < 101


def test_analyze_marks_clock_and_tz(monkeypatch):
    m = MockCamera(host="127.0.0.71", kind="fixed", clock_offset=-400).start()
    try:
        m.tz = "GMT0"
        monkeypatch.setattr(F, "pc_tz_offset_s", lambda: 7 * 3600)
        rows, _ = A.analyze_device(info_of(m), timeout=3, check_snapshot=False)
        by = {r["Hạng mục"]: r for r in rows}
        assert by["Đồng hồ"]["Kết quả"] == A.WARN and by["Đồng hồ"]["fix"] == "clock"
        assert by["Múi giờ"]["Kết quả"] == A.WARN and "GMT+7" in by["Múi giờ"]["Chi tiết"]
        assert by["Luồng chính"]["fix"] == "video"
        assert A.fixable(rows) == {"127.0.0.71": {"clock", "video"}}
    finally:
        m.stop()


def test_sync_time_from_pc_with_tz(tmp_path, monkeypatch):
    m = MockCamera(host="127.0.0.72", kind="fixed", clock_offset=900).start()
    try:
        m.tz = "GMT0"
        monkeypatch.setattr(F, "pc_tz_offset_s", lambda: 7 * 3600)
        msg = F.sync_time(info_of(m), F.TimeSource("pc").prepare(), str(tmp_path))
        assert msg.startswith("OK") and ("+900" in msg or "+899" in msg or "+901" in msg) and "GMT+0" in msg and "GMT+7" in msg
        assert abs(m.clock_offset) < 3 and m.tz == "GMT-07:00" and m.dt_type == "Manual"
        bk = [f for f in os.listdir(tmp_path) if "_time_" in f]
        assert len(bk) == 1
        with open(tmp_path / bk[0], encoding="utf-8") as f:
            assert json.load(f)["tz"] == "GMT0"
    finally:
        m.stop()


def test_sync_time_from_device_nvr(tmp_path):
    nvr = MockCamera(host="127.0.0.73", kind="fixed", nvr="hik", maker="Hikvision", model="DS-7608NI-K2",
                     clock_offset=45).start()
    cam = MockCamera(host="127.0.0.74", kind="fixed", clock_offset=-1000).start()
    try:
        src = F.TimeSource("device", device=info_of(nvr), set_tz=False).prepare()
        assert 43 < src.delta.total_seconds() < 47
        assert F.sync_time(info_of(nvr), src, str(tmp_path)) == "Nguồn giờ (giữ nguyên)"
        assert F.sync_time(info_of(cam), src, str(tmp_path)).startswith("OK")
        assert 42 < cam.clock_offset < 48            # theo đầu ghi, không theo máy tính
        assert nvr.clock_offset == 45
    finally:
        nvr.stop()
        cam.stop()


def test_sync_time_ntp(tmp_path, fake_ntp, monkeypatch):
    real = socket.getaddrinfo
    monkeypatch.setattr(socket, "getaddrinfo", lambda h, p, *a: real(h, fake_ntp if p == 123 else p, *a))
    m = MockCamera(host="127.0.0.75", kind="fixed", clock_offset=-300).start()
    try:
        src = F.TimeSource("ntp", server="127.0.0.1").prepare()
        assert 99 < src.delta.total_seconds() < 101 and not src.note
        msg = F.sync_time(info_of(m), src, str(tmp_path))
        assert "bật NTP 127.0.0.1" in msg
        assert m.ntp == ["127.0.0.1"] and m.dt_type == "NTP"
        assert O.Camera.from_info(info_of(m)).get_ntp() == ["127.0.0.1"]
    finally:
        m.stop()


def test_ntp_unreachable_still_sets(tmp_path, monkeypatch):
    def boom(*a, **k):
        raise OSError("timed out")
    monkeypatch.setattr(F, "sntp_query", boom)
    src = F.TimeSource("ntp", server="10.255.255.1").prepare()
    assert "không hỏi được NTP" in src.note and src.delta.total_seconds() == 0


def test_plan_and_apply_video_fix(tmp_path):
    m = MockCamera(host="127.0.0.76", kind="motor").start()
    try:
        info = info_of(m)
        plan = F.plan_fixes(info, {"video", "clock"})
        kinds = [(p["kind"], p["item"]) for p in plan]
        assert ("clock", "Đồng hồ") in kinds and ("video", "Luồng chính") in kinds
        v = next(p for p in plan if p["item"] == "Luồng chính")
        assert "25 fps" in v["before"] and "15 fps" in v["after"]
        assert F.apply_fix(info, v, F.TimeSource(), str(tmp_path)).startswith("OK")
        e = m.encoders["ve_main"]
        assert e["fps"] == 15 and e["encoding"] == "H265"
        assert len(O.video_backups(m.host, str(tmp_path))) == 1
        rows, _ = A.analyze_device(info, timeout=3, check_snapshot=False)
        assert {r["Hạng mục"]: r["Kết quả"] for r in rows}["Luồng chính"] == A.OK
    finally:
        m.stop()


def test_source_device_missing():
    with pytest.raises(O.OnvifError):
        F.TimeSource("device").prepare()
    with pytest.raises(O.OnvifError):
        F.TimeSource("ntp", server="").prepare()
