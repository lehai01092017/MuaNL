"""Nguồn video OBS / Webcam / URL: liệt kê DirectShow, cấu hình mediamtx, tạo nguồn, thử kết nối RTMP (máy chủ giả)
và webcam thật nếu máy có."""
import threading
import time

import numpy as np
import pytest

import qc_sources as S
from qc_tabs import stream_url


def test_parse_dshow_list_new_and_old():
    new = [(32, "dshow", '"USB2.0 PC CAMERA"'), (32, "dshow", " (video"), (32, "dshow", ")"), (32, "dshow", "\n"),
           (32, "dshow", '  Alternative name "@device_pnp_\\\\?\\usb#vid"\n'),
           (32, "dshow", '"OBS Virtual Camera" (video)\n'), (32, "dshow", '"Microphone (Realtek)" (audio)\n')]
    assert S.parse_dshow_list(new) == ["USB2.0 PC CAMERA", "OBS Virtual Camera"]
    old = ["DirectShow video devices\n", ' "Integrated Webcam"\n', '    Alternative name "@device_pnp_x"\n',
           "DirectShow audio devices\n", ' "Mic"\n']
    assert S.parse_dshow_list(old) == ["Integrated Webcam"]
    assert S.parse_dshow_list([]) == []


def test_mediamtx_urls():
    obs, url = S.mediamtx_urls("192.168.1.20", "obs", "srt", "rtsp")
    assert obs["Server"] == "srt://192.168.1.20:8890?streamid=publish:obs" and url == "rtsp://192.168.1.20:8554/obs"
    obs, url = S.mediamtx_urls("10.0.0.5", "/san-khau/cam1/", "rtmp", "rtmp")
    assert obs == {"Server": "rtmp://10.0.0.5:1935", "Stream Key": "san-khau/cam1"} and url == "rtmp://10.0.0.5:1935/san-khau/cam1"
    with pytest.raises(ValueError):
        S.mediamtx_urls("", "obs")
    with pytest.raises(ValueError):
        S.mediamtx_urls("1.2.3.4", "có dấu cách")


def test_make_source_and_filters():
    w = S.make_source("webcam", S.webcam_url("OBS Virtual Camera"))
    assert w["ip"] == "webcam:OBS Virtual Camera" and w["maker"] == "OBS" and w["model"] == "OBS Virtual Camera"
    assert stream_url(w, "main") == stream_url(w, "sub") == "dshow:video=OBS Virtual Camera"
    u = S.make_source("webcam", S.webcam_url("USB2.0 PC CAMERA"), "Bàn lễ tân")
    assert u["maker"] == "Webcam" and u["model"] == "Bàn lễ tân"
    m = S.make_source("mediamtx", "rtsp://192.168.1.20:8554/obs")
    assert m["ip"] == "obs:192.168.1.20/obs" and S.is_source(m)
    x = S.make_source("url", "rtmp://1.2.3.4/live/a")
    assert x["ip"] == "url:rtmp://1.2.3.4/live/a"
    with pytest.raises(ValueError):
        S.make_source("url", "abc")
    with pytest.raises(ValueError):
        S.make_source("url", "")
    assert S.cameras_only([w, {"ip": "1.1.1.1"}]) == [{"ip": "1.1.1.1"}]


def _rtmp_server(url, seconds=8):
    import av
    out = av.open(url, mode="w", format="flv", options={"listen": "1"}, timeout=20)
    st = out.add_stream("libx264", rate=15)
    st.width, st.height, st.pix_fmt = 320, 240, "yuv420p"
    st.options = {"tune": "zerolatency", "preset": "ultrafast", "g": "15"}
    try:
        for i in range(seconds * 15):
            img = np.full((240, 320, 3), (i * 5) % 255, np.uint8)
            for p in st.encode(av.VideoFrame.from_ndarray(img, format="bgr24")):
                out.mux(p)
            time.sleep(1 / 15)
    except Exception:
        pass
    finally:
        try:
            out.close()
        except Exception:
            pass


def test_probe_rtmp_like_obs_mediamtx():
    pytest.importorskip("av")
    url = "rtmp://127.0.0.1:19361/live/obs"
    threading.Thread(target=_rtmp_server, args=(url,), daemon=True).start()
    time.sleep(1.0)
    ok, msg = S.probe(url, timeout=10)
    assert ok and "320x240" in msg, msg


def test_probe_bad_url_fails():
    ok, msg = S.probe("rtmp://127.0.0.1:1/khong/co", timeout=3)
    assert not ok and msg.startswith("Không có hình")


def test_real_webcam_if_present():
    """L4: webcam thật trên máy – chỉ chạy khi đặt QC_TEST_WEBCAM=1 (không tự bật camera của máy)."""
    import os
    if os.environ.get("QC_TEST_WEBCAM") != "1":
        pytest.skip("đặt QC_TEST_WEBCAM=1 để thử webcam thật")
    names = S.list_webcams()
    if not names:
        pytest.skip("máy không có webcam / OBS Virtual Camera")
    ok, msg = S.probe(S.webcam_url(names[0]), timeout=12)
    assert ok, msg
