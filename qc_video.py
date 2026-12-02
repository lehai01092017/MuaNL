# -*- coding: utf-8 -*-
"""Đọc luồng video (RTSP hoặc file) bằng OpenCV chạy nền: mỗi luồng một thread, chỉ giữ khung mới nhất,
tự kết nối lại sau 5 s. StreamPool dùng chung luồng giữa các tab/ô (đếm tham chiếu)."""
import os
import threading
import time

os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp|timeout;5000000")

import cv2  # noqa: E402

RECONNECT_S = 5.0


class StreamReader(threading.Thread):
    def __init__(self, url, name=""):
        super().__init__(daemon=True, name=f"stream-{name or url[-20:]}")
        self.url, self.label = url, name
        self.frame, self.frame_time, self.frames = None, 0.0, 0
        self.status = "Đang kết nối"
        self.error = ""
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._run = threading.Event()
        self._run.set()
        self.is_file = os.path.exists(url)

    # --- điều khiển ---
    def pause(self):
        self._run.clear()

    def resume(self):
        self._run.set()

    @property
    def paused(self):
        return not self._run.is_set()

    def stop(self):
        self._stop.set()
        self._run.set()

    def latest(self):
        with self._lock:
            return self.frame, self.frame_time

    def alive(self, max_age=3.0):
        return self.frame is not None and time.time() - self.frame_time < max_age

    # --- vòng đọc ---
    def _open(self):
        cap = cv2.VideoCapture(self.url) if self.is_file else cv2.VideoCapture(self.url, cv2.CAP_FFMPEG)
        try:
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
        except Exception:
            pass
        return cap

    def run(self):
        cap = None
        fps_sleep = 0.0
        while not self._stop.is_set():
            if not self._run.is_set():
                if cap is not None:            # tạm ngừng: nhả kết nối để không tốn băng thông/CPU
                    cap.release()
                    cap = None
                self.status = "Tạm dừng"
                self._run.wait()
                continue
            if cap is None:
                self.status = "Đang kết nối"
                cap = self._open()
                if not cap.isOpened():
                    cap.release()
                    cap = None
                    self.status = "Mất kết nối"
                    self._stop.wait(RECONNECT_S)
                    continue
                fps = cap.get(cv2.CAP_PROP_FPS) or 0
                fps_sleep = 1.0 / fps if self.is_file and 1 <= fps <= 60 else 0.0
            ok, frame = cap.read()
            if not ok or frame is None:
                if self.is_file:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)     # file thử: chạy vòng lặp
                    ok, frame = cap.read()
                if not ok or frame is None:
                    cap.release()
                    cap = None
                    self.status = "Mất kết nối"
                    self._stop.wait(RECONNECT_S)
                    continue
            with self._lock:
                self.frame, self.frame_time = frame, time.time()
                self.frames += 1
            self.status = "OK"
            if fps_sleep:
                time.sleep(fps_sleep)
        if cap is not None:
            cap.release()


class StreamPool:
    """Dùng chung StreamReader theo URL. acquire/release đếm tham chiếu; hết người dùng thì dừng sau `linger` s."""

    def __init__(self, linger=3.0):
        self._readers, self._refs, self._idle = {}, {}, {}
        self._lock = threading.Lock()
        self.linger = linger

    def acquire(self, url, name=""):
        with self._lock:
            r = self._readers.get(url)
            if r is None:
                r = StreamReader(url, name)
                self._readers[url] = r
                r.start()
            self._refs[url] = self._refs.get(url, 0) + 1
            self._idle.pop(url, None)
            r.resume()
            return r

    def release(self, url):
        with self._lock:
            if url not in self._refs:
                return
            self._refs[url] -= 1
            if self._refs[url] <= 0:
                self._refs[url] = 0
                self._idle[url] = time.time()
                self._readers[url].pause()

    def get(self, url):
        return self._readers.get(url)

    def sweep(self):
        """Dừng hẳn các luồng không ai dùng quá `linger` giây."""
        now = time.time()
        with self._lock:
            for url, t in list(self._idle.items()):
                if now - t >= self.linger:
                    self._readers.pop(url).stop()
                    self._refs.pop(url, None)
                    self._idle.pop(url)

    def active(self):
        with self._lock:
            return {u: n for u, n in self._refs.items() if n > 0}

    def close(self):
        with self._lock:
            for r in self._readers.values():
                r.stop()
            self._readers.clear()
            self._refs.clear()
            self._idle.clear()


POOL = StreamPool()


def to_photo_array(frame):
    """BGR -> RGB cho PIL."""
    return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)


def fit_into(frame, w, h, keep_aspect=True):
    """Co/giãn khung hình vào ô w x h (giữ tỷ lệ, viền đen)."""
    import numpy as np
    if frame is None or w <= 0 or h <= 0:
        return None
    ih, iw = frame.shape[:2]
    if not keep_aspect:
        return cv2.resize(frame, (w, h), interpolation=cv2.INTER_AREA if iw > w else cv2.INTER_LINEAR)
    s = min(w / iw, h / ih)
    nw, nh = max(1, int(iw * s)), max(1, int(ih * s))
    small = cv2.resize(frame, (nw, nh), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
    out = np.zeros((h, w, 3), dtype=np.uint8)
    ox, oy = (w - nw) // 2, (h - nh) // 2
    out[oy:oy + nh, ox:ox + nw] = small
    return out
