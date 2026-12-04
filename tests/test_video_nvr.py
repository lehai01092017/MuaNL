"""L2: cài đặt video ONVIF (Media1/Media2, sao lưu/khôi phục, khuyến nghị), đầu ghi Hikvision/Dahua giả,
phân tích hệ thống, phục hồi bản gốc hình ảnh."""
import os
import time

import pytest

import qc_analyze as A
import qc_nvr as N
import qc_onvif as O
from mock_onvif import MockCamera


@pytest.fixture
def cam2():
    m = MockCamera(host="127.0.0.61", kind="motor").start()
    yield m, O.Camera("127.0.0.61", m.port, "admin", "test123", timeout=3)
    m.stop()


@pytest.fixture
def cam1():
    m = MockCamera(host="127.0.0.62", kind="fixed", media2=False).start()
    yield m, O.Camera("127.0.0.62", m.port, "admin", "test123", timeout=3)
    m.stop()


def test_media2_read_options_and_write(cam2, tmp_path):
    m, cam = cam2
    encs = cam.video_encoders()
    assert [c["stream"] for c in encs] == ["Luồng chính", "Luồng phụ"]
    main = encs[0]
    assert main["api"] == "media2" and (main["width"], main["height"]) == (1280, 720)
    assert main["fps"] == 25 and main["bitrate"] == 4096 and main["cbr"] is True
    opts = cam.video_encoder_options(main)
    assert set(opts) == {"H264", "H265"} and (1920, 1080) in opts["H265"]["res"] and 15 in opts["H265"]["fps"]
    rec = O.recommend_encoder(main, opts, main=True)
    assert rec["encoding"] == "H265" and (rec["width"], rec["height"]) == (1920, 1080)
    assert rec["fps"] == 15 and rec["cbr"] is False and rec["quality"] == 5 and rec["bitrate"] == 1536
    msg = O.apply_video(cam, main, rec, str(tmp_path))
    assert msg == "OK"
    e = m.encoders["ve_main"]
    assert (e["encoding"], e["w"], e["fps"], e["bitrate"], e["cbr"]) == ("H265", 1920, 15, 1536, False)
    assert len(O.video_backups(cam.ip, str(tmp_path))) == 1
    out = O.restore_video(cam, str(tmp_path))
    assert out.startswith("Đã khôi phục")
    e = m.encoders["ve_main"]
    assert (e["encoding"], e["w"], e["fps"], e["bitrate"], e["cbr"]) == ("H264", 1280, 25, 4096, True)


def test_media1_fallback_keeps_extra_fields(cam1, tmp_path):
    m, cam = cam1
    encs = cam.video_encoders()
    assert encs[0]["api"] == "media" and encs[0]["gov"] == 50
    opts = cam.video_encoder_options(encs[0])
    assert list(opts) == ["H264"] and opts["H264"]["bitrate"] == (128, 8192)
    O.apply_video(cam, encs[0], {"fps": 12, "bitrate": 2048, "gov": 24}, str(tmp_path))
    e = m.encoders["ve_main"]
    assert (e["fps"], e["bitrate"], e["gov"]) == (12, 2048, 24)
    body = m.bodies("SetVideoEncoderConfiguration")[-1]
    assert "Multicast" in body and "SessionTimeout" in body and "ForcePersistence" in body


def test_apply_rejects_unsupported(cam1, tmp_path):
    m, cam = cam1
    main = cam.video_encoders()[0]
    with pytest.raises(O.NotSupported):
        O.apply_video(cam, main, {"encoding": "H265"}, str(tmp_path))
    with pytest.raises(O.NotSupported):
        O.apply_video(cam, main, {"width": 800, "height": 600}, str(tmp_path))
    assert O.apply_video(cam, main, {"bitrate": 99999}, str(tmp_path)).startswith("OK (bitrate")
    assert m.encoders["ve_main"]["bitrate"] == 4096


def test_check_encoder_warnings():
    c = {"encoding": "H264", "width": 1920, "height": 1080, "fps": 30, "bitrate": 8192}
    w = O.check_encoder(c, True)
    assert any("fps" in x[1] for x in w) and any("kbps" in x[1] for x in w)
    assert O.check_encoder({"encoding": "H264", "width": 1920, "height": 1080, "fps": 15, "bitrate": 2048}, True) == []


@pytest.mark.parametrize("kind", ["hik", "dahua"])
def test_nvr_status(kind):
    m = MockCamera(host="127.0.0.63", kind="fixed", nvr=kind, maker="Hikvision" if kind == "hik" else "Dahua",
                   model="DS-7608NI-K2" if kind == "hik" else "DHI-NVR4108").start()
    try:
        cam = O.Camera("127.0.0.63", m.port, "admin", "test123", timeout=3, web_port=m.port)
        st = N.nvr_status(cam, {"maker": m.maker, "model": m.model})
        assert [d["ok"] for d in st["hdd"]] == [True, False]
        assert st["hdd"][0]["total_gb"] == pytest.approx(3815447 / 1024, rel=0.01)
        assert [(c["ch"], c["online"], c["record"]) for c in st["channels"]] == \
               [(1, True, True), (2, False, False), (3, True, False)]
    finally:
        m.stop()


def test_analyze_camera_and_nvr():
    cams = [MockCamera(host="127.0.0.64", kind="motor", snapshot=b"\xff\xd8\xff\xe0" + b"0" * 2000).start(),
            MockCamera(host="127.0.0.65", kind="fixed", nvr="hik", maker="Hikvision", model="DS-7608NI-K2").start()]
    try:
        rows, sums = [], {}
        for m in cams:
            info = O.enrich(m.host, m.port, "admin", "test123", web_port=m.port, timeout=3)
            r, s = A.analyze_device(info, timeout=3)
            rows += r
            sums[m.host] = s
        by = {(r["IP"], r["Hạng mục"]): r for r in rows}
        assert by[("127.0.0.64", "Kết nối ONVIF")]["Kết quả"] == A.OK
        assert by[("127.0.0.64", "Đồng hồ")]["Kết quả"] == A.OK
        assert by[("127.0.0.64", "Luồng chính")]["Kết quả"] == A.WARN          # 25 fps, 4096 kbps 720p
        assert "12–15 fps" in by[("127.0.0.64", "Luồng chính")]["Khuyến nghị"]
        assert by[("127.0.0.64", "Ảnh snapshot")]["Kết quả"] == A.OK
        assert sums["127.0.0.65"]["kind"] == "Đầu ghi"
        hdd = [r for r in rows if r["IP"] == "127.0.0.65" and r["Hạng mục"] == "HDD"]
        assert [r["Kết quả"] for r in hdd] == [A.OK, A.ERR]
        assert by[("127.0.0.65", "Kênh camera")]["Kết quả"] == A.ERR and "K2" in by[("127.0.0.65", "Kênh camera")]["Chi tiết"]
        assert "K3" in by[("127.0.0.65", "Ghi hình")]["Chi tiết"]
        assert "lỗi" in A.summarize(rows)
    finally:
        for m in cams:
            m.stop()


def test_analyze_wrong_password():
    m = MockCamera(host="127.0.0.66", kind="fixed").start()
    try:
        rows, _ = A.analyze_device({"ip": m.host, "port": m.port, "user": "admin", "password": "sai"}, timeout=3)
        assert rows[0]["Kết quả"] == A.ERR and "tài khoản" in rows[0]["Chi tiết"]
    finally:
        m.stop()


def test_cross_firmware():
    rows = A.cross_checks({"1.1.1.1": {"model": "X", "firmware": "V1"}, "1.1.1.2": {"model": "X", "firmware": "V2"},
                           "1.1.1.3": {"model": "Y", "firmware": "V1"}})
    assert len(rows) == 1 and "V2" in rows[0]["Khuyến nghị"]


def test_imaging_original_backup_and_pick(cam2, tmp_path):
    m, cam = cam2
    folder = str(tmp_path)
    cam.discover()
    O.apply_imaging(cam, "vs0", {"Brightness": 70}, folder)          # bản gốc: 50
    time.sleep(0.05)
    os.utime(O.latest_backup(cam.ip, folder), (time.time() - 10, time.time() - 10))
    O.apply_imaging(cam, "vs0", {"Brightness": 90}, folder)          # sao lưu 70
    assert m.imaging["Brightness"] == 90
    bk = O.imaging_backups(cam.ip, folder)
    assert len(bk) == 2
    O.restore_imaging(cam, "vs0", folder)                            # gần nhất -> 70
    assert m.imaging["Brightness"] == 70
    O.restore_imaging(cam, "vs0", folder, O.original_backup(cam.ip, folder))
    assert m.imaging["Brightness"] == 50
