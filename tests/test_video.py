"""L1/L2: đọc luồng (PyAV và OpenCV dự phòng) từ video thử, StreamPool dùng chung / tạm dừng / dọn."""
import time

import pytest

import qc_video as V
from mock_onvif import make_test_video


@pytest.fixture(scope="module")
def video(tmp_path_factory):
    return make_test_video(str(tmp_path_factory.mktemp("v") / "t.mp4"), 320, 180, seconds=2, label="T")


@pytest.mark.parametrize("backend", ["av", "cv2"])
def test_reader_gets_frames(video, backend):
    if backend == "av" and V.av is None:
        pytest.skip("không có PyAV")
    r = V.StreamReader(video, "t", backend=backend)
    r.start()
    t0 = time.time()
    while r.frames < 3 and time.time() - t0 < 10:
        time.sleep(0.05)
    r.stop()
    f, _ = r.latest()
    assert r.frames >= 3 and f.shape == (180, 320, 3)


def test_reader_bad_url_reports_lost():
    r = V.StreamReader("rtsp://127.0.0.1:1/khongco", "x")
    r.start()
    t0 = time.time()
    while r.status != "Mất kết nối" and time.time() - t0 < 12:
        time.sleep(0.1)
    r.stop()
    assert r.status == "Mất kết nối" and r.frame is None


def test_pool_share_pause_sweep(video):
    pool = V.StreamPool(linger=0.2)
    a = pool.acquire(video)
    b = pool.acquire(video)
    assert a is b and pool.active() == {video: 2}
    pool.release(video)
    assert not a.paused
    pool.release(video)
    assert a.paused and pool.active() == {}
    time.sleep(0.3)
    pool.sweep()
    assert pool.get(video) is None
    pool.close()


def test_fit_into_keeps_aspect():
    import numpy as np
    out = V.fit_into(np.full((100, 200, 3), 255, np.uint8), 100, 100)
    assert out.shape == (100, 100, 3) and out[0, 50].sum() == 0 and out[50, 50].sum() == 765
