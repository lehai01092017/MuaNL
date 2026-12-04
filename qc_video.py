# -*- coding: utf-8 -*-
"""Đọc luồng video (RTSP hoặc file) chạy nền: mỗi luồng một thread, chỉ giữ khung mới nhất,
tự kết nối lại sau 5 s. StreamPool dùng chung luồng giữa các tab/ô (đếm tham chiếu).

Giải mã bằng PyAV (FFmpeg) – mở được NHIỀU luồng song song. OpenCV (cv2.VideoCapture) chỉ là dự phòng:
OpenCV khoá chung khi mở luồng nên mở tuần tự (đo trên LAN TNN: 7 camera mất ~17 s, PyAV ~1.2 s)."""
import os
import threading
import time

os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS",
                      "rtsp_transport;tcp|timeout;5000000|analyzeduration;500000|probesize;1000000")

import cv2  # noqa: E402

try:
    import av  # noqa: E402
    av.logging.set_level(av.logging.PANIC)       # không in cảnh báo giải mã ra màn hình
except Exception:                                 # pragma: no cover
    av = None

RECONNECT_S = 5.0
MAX_FPS = 16           # chỉ đổi khung sang ảnh tối đa 16 lần/giây (vẫn giải mã mọi khung cho đúng H.264)
AV_OPTS = {"rtsp_transport": "tcp", "analyzeduration": "500000", "probesize": "1000000", "fflags": "nobuffer"}


class StreamReader(threading.Thread):
    def __init__(self, url, name="", backend=None):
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
        self.backend = backend or ("av" if av is not None else "cv2")
        # thống kê cho lớp "Thông tin camera" ở Live view
        self.codec, self.size = "", (0, 0)
        self.kbps, self.fps = None, 0.0
        self.reconnects, self.connected_once = 0, False
        self._win_t, self._win_bytes, self._win_frames = time.time(), 0, 0

    def _count(self, nbytes=0, frames=0):
        """Cộng dồn byte / khung trong cửa sổ ~1 s rồi tính kbps, fps."""
        self._win_bytes += nbytes
        self._win_frames += frames
        dt_ = time.time() - self._win_t
        if dt_ >= 1.0:
            self.kbps = self._win_bytes * 8 / dt_ / 1000 if self._win_bytes else (None if self.backend != "av" else 0.0)
            self.fps = self._win_frames / dt_
            self._win_t, self._win_bytes, self._win_frames = time.time(), 0, 0

    def stats(self):
        """{status, kbps, fps, codec, w, h, age (giây từ khung gần nhất), reconnects, error}."""
        age = time.time() - self.frame_time if self.frame_time else None
        return {"status": self.status, "kbps": self.kbps, "fps": self.fps, "codec": self.codec, "w": self.size[0],
                "h": self.size[1], "age": age, "reconnects": self.reconnects, "error": self.error}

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

    def _keep_going(self):
        return not self._stop.is_set() and self._run.is_set()

    def _put(self, img):
        with self._lock:
            self.frame, self.frame_time = img, time.time()
            self.frames += 1
        self.status = "OK"

    def _wait_paused(self):
        self.status = "Tạm dừng"
        self._run.wait()

    # --- vòng đọc ---
    def run(self):
        while not self._stop.is_set():
            if not self._run.is_set():
                self._wait_paused()
                continue
            self.status = "Đang kết nối"
            try:
                got = self._read_av() if self.backend == "av" else self._read_cv2()
            except Exception as e:      # noqa: BLE001
                self.error = str(e)[:200]
                got = False
            if not self._keep_going():
                continue
            if self.is_file and got:
                continue                # file thử: chạy vòng lặp
            self.status = "Mất kết nối"
            self.kbps, self.fps = 0.0 if self.backend == "av" else None, 0.0
            if self.connected_once:
                self.reconnects += 1
            self._stop.wait(RECONNECT_S)

    def _read_av(self):
        """Đọc tới khi hết luồng / lỗi / tạm dừng. Trả về True nếu đã có ít nhất một khung."""
        got = False
        if self.url.startswith("screen:"):          # Màn hình máy tính (quay vùng màn hình bằng gdigrab)
            x, y, w, h = (int(v) for v in self.url[7:].split(","))
            container = av.open("desktop", format="gdigrab", options={
                "offset_x": str(x), "offset_y": str(y), "video_size": f"{w}x{h}", "framerate": "12",
                "draw_mouse": "1"}, timeout=(8.0, 5.0))
        elif self.url.startswith("dshow:"):          # Webcam / USB / OBS Virtual Camera (DirectShow)
            container = av.open(self.url[6:], format="dshow", options={"rtbufsize": "64M"}, timeout=(8.0, 5.0))
        elif self.url.lower().startswith(("rtmp://", "rtmps://", "http://", "https://", "udp://", "srt://")):
            container = av.open(self.url, options={"analyzeduration": "1000000", "probesize": "1000000"},
                                timeout=(8.0, 8.0))
        else:
            container = av.open(self.url, options=None if self.is_file else AV_OPTS, timeout=(5.0, 5.0))
        try:
            stream = container.streams.video[0]
            try:
                self.codec = (stream.codec_context.name or "").upper().replace("HEVC", "H.265").replace("H264", "H.264")
            except Exception:
                self.codec = ""
            # KHÔNG dùng frame-threading: thoát giữa chừng (tạm dừng) khi có luồng giải mã con làm treo cả app.
            stream.codec_context.thread_type = "SLICE"
            rate = float(stream.average_rate or 0) if self.is_file else 0
            step = 1.0 / rate if 1 <= rate <= 60 else 0
            last = 0.0
            for packet in container.demux(stream):      # đọc từng gói, tự giải mã -> dừng sạch sẽ
                if not self._keep_going():
                    break
                self._count(packet.size or 0)
                for frame in packet.decode():
                    self._count(0, 1)
                    self.connected_once = True
                    self.size = (frame.width, frame.height)
                    now = time.time()
                    if now - last >= 1.0 / MAX_FPS:
                        self._put(frame.to_ndarray(format="bgr24"))
                        last = now
                        got = True
                    if step:
                        time.sleep(step)
        finally:
            container.close()
        return got

    def _read_cv2(self):
        got = False
        if self.url.startswith("dshow:"):
            return False                            # webcam chỉ đọc qua PyAV (theo tên thiết bị)
        cap = cv2.VideoCapture(self.url) if self.is_file else cv2.VideoCapture(self.url, cv2.CAP_FFMPEG)
        try:
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            if not cap.isOpened():
                return False
            fps = cap.get(cv2.CAP_PROP_FPS) or 0
            step = 1.0 / fps if self.is_file and 1 <= fps <= 60 else 0
            while self._keep_going():
                ok, frame = cap.read()
                if not ok or frame is None:
                    break
                self._count(0, 1)
                self.connected_once = True
                self.size = (frame.shape[1], frame.shape[0])
                self._put(frame)
                got = True
                if step:
                    time.sleep(step)
        finally:
            cap.release()
        return got


class StreamPool:
    """Dùng chung StreamReader theo URL. acquire/release đếm tham chiếu; hết người dùng thì tạm dừng,
    quá `linger` giây thì dừng hẳn (sweep)."""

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
