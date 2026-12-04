# -*- coding: utf-8 -*-
"""Âm thanh cho nguồn video ở Live View: đọc từ sound card / 'Stereo Mix' (âm thanh Windows) qua DirectShow,
hoặc từ chính file video; tính mức âm (vạch VU) và phát ra loa qua winmm waveOut (ctypes – không cần thư viện ngoài).
Chỉ một nguồn được phát tiếng tại một thời điểm (AUDIO.play)."""
import ctypes
import math
import sys
import threading
import time
from collections import deque

RATE, CHANNELS = 48000, 2
CHUNK_S = 0.05                     # mỗi gói ~50 ms
MAX_QUEUED = 8                     # tối đa ~400 ms chờ phát (quá thì bỏ gói cũ để không trễ tiếng)


def rms_level(pcm):
    """PCM s16 (bytes) -> mức 0..1 (RMS)."""
    import array
    a = array.array("h")
    a.frombytes(pcm[:len(pcm) - len(pcm) % 2])
    if not a:
        return 0.0
    s = sum(v * v for v in a[::4]) / max(1, len(a[::4]))
    return min(1.0, math.sqrt(s) / 32768.0)


def level_db(level):
    return 20 * math.log10(level) if level > 1e-5 else -100.0


def audio_input(audio, video_url=""):
    """Cấu hình âm thanh của nguồn -> (đầu vào PyAV, format) hoặc None.
    audio: {"kind": "dshow", "device": tên} | {"kind": "file"} | {} (không tiếng)."""
    k = (audio or {}).get("kind")
    if k == "dshow" and audio.get("device"):
        return f"audio={audio['device']}", "dshow"
    if k == "file" and video_url:
        return video_url, None
    return None


# ---------------------------------------------------------------- phát tiếng: winmm waveOut
class _WAVEFORMATEX(ctypes.Structure):
    _fields_ = [("wFormatTag", ctypes.c_ushort), ("nChannels", ctypes.c_ushort), ("nSamplesPerSec", ctypes.c_uint),
                ("nAvgBytesPerSec", ctypes.c_uint), ("nBlockAlign", ctypes.c_ushort),
                ("wBitsPerSample", ctypes.c_ushort), ("cbSize", ctypes.c_ushort)]


class _WAVEHDR(ctypes.Structure):
    pass


_WAVEHDR._fields_ = [("lpData", ctypes.c_char_p), ("dwBufferLength", ctypes.c_uint), ("dwBytesRecorded", ctypes.c_uint),
                     ("dwUser", ctypes.c_void_p), ("dwFlags", ctypes.c_uint), ("dwLoops", ctypes.c_uint),
                     ("lpNext", ctypes.c_void_p), ("reserved", ctypes.c_void_p)]
WHDR_DONE = 1


class WaveOut:
    """Loa mặc định của Windows, PCM s16 stereo 48 kHz."""

    def __init__(self, volume=1.0):
        if sys.platform != "win32":
            raise OSError("Chỉ hỗ trợ Windows")
        self.w = ctypes.windll.winmm
        fmt = _WAVEFORMATEX(1, CHANNELS, RATE, RATE * CHANNELS * 2, CHANNELS * 2, 16, 0)
        self.h = ctypes.c_void_p()
        r = self.w.waveOutOpen(ctypes.byref(self.h), ctypes.c_uint(0xFFFFFFFF), ctypes.byref(fmt), None, None, 0)
        if r != 0:
            raise OSError(f"Không mở được loa (waveOutOpen lỗi {r})")
        self.pending = deque()
        self.set_volume(volume)

    def set_volume(self, v):
        v = int(max(0.0, min(1.0, v)) * 0xFFFF)
        self.w.waveOutSetVolume(self.h, ctypes.c_uint(v | (v << 16)))

    def _reap(self):
        while self.pending and (self.pending[0][0].dwFlags & WHDR_DONE):
            hdr, _buf = self.pending.popleft()
            self.w.waveOutUnprepareHeader(self.h, ctypes.byref(hdr), ctypes.sizeof(hdr))

    def write(self, pcm):
        self._reap()
        if len(self.pending) >= MAX_QUEUED:              # đang chậm: bỏ gói này để tiếng không trễ dần
            return False
        buf = ctypes.create_string_buffer(pcm, len(pcm))
        hdr = _WAVEHDR(ctypes.cast(buf, ctypes.c_char_p), len(pcm), 0, None, 0, 0, None, None)
        self.w.waveOutPrepareHeader(self.h, ctypes.byref(hdr), ctypes.sizeof(hdr))
        self.w.waveOutWrite(self.h, ctypes.byref(hdr), ctypes.sizeof(hdr))
        self.pending.append((hdr, buf))
        return True

    def close(self):
        try:
            self.w.waveOutReset(self.h)
            self._reap()
            self.w.waveOutClose(self.h)
        except Exception:
            pass


# ---------------------------------------------------------------- đọc âm thanh
class AudioTap(threading.Thread):
    """Đọc âm thanh của một nguồn, đo mức, (tuỳ chọn) phát ra loa."""

    def __init__(self, src, fmt=None, play=True, volume=1.0, player_factory=WaveOut):
        super().__init__(daemon=True, name="audio")
        self.src, self.fmt, self.play, self.volume = src, fmt, play, volume
        self.level, self.peak, self.error, self.frames = 0.0, 0.0, "", 0
        self._stop = threading.Event()
        self._factory = player_factory
        self.is_file = fmt is None

    def stop(self):
        self._stop.set()

    def run(self):
        import av
        player = None
        while not self._stop.is_set():
            try:
                if self.play and player is None:
                    try:
                        player = self._factory(self.volume)
                    except OSError as e:            # máy không có loa: vẫn đo mức âm, chỉ không phát
                        self.play, self.error = False, str(e)[:160]
                opts = {"rtbufsize": "16M", "audio_buffer_size": "50"} if self.fmt == "dshow" else None
                c = av.open(self.src, format=self.fmt, options=opts, timeout=(8.0, 5.0))
                try:
                    if not c.streams.audio:
                        self.error = "Nguồn không có âm thanh"
                        return
                    st = c.streams.audio[0]
                    rs = av.AudioResampler(format="s16", layout="stereo", rate=RATE)
                    t0, played = time.time(), 0.0
                    for packet in c.demux(st):
                        if self._stop.is_set():
                            break
                        for frame in packet.decode():
                            for out in rs.resample(frame):
                                pcm = bytes(out.planes[0])[:out.samples * CHANNELS * 2]
                                self.level = rms_level(pcm)
                                self.peak = max(self.level, self.peak * 0.9)
                                self.frames += 1
                                if self.play and player:
                                    player.write(pcm)
                                if self.is_file:                     # file: đọc theo đúng nhịp thời gian thật
                                    played += out.samples / RATE
                                    ahead = played - (time.time() - t0)
                                    if ahead > 0.15:
                                        time.sleep(ahead - 0.1)
                finally:
                    c.close()
                if not self.is_file:
                    break
            except Exception as e:      # noqa: BLE001
                self.error = str(e)[:160]
                self._stop.wait(3)
        if player:
            player.close()
        self.level = 0.0


class AudioManager:
    """Một nguồn được nghe tại một thời điểm: AUDIO.toggle(id, src, fmt) bật / tắt."""

    def __init__(self):
        self.current, self.tap = None, None
        self.volume = 1.0                         # selftest đặt 0 để không phát tiếng
        self.lock = threading.Lock()

    def playing(self, key):
        return self.current == key and self.tap is not None and self.tap.is_alive()

    def start(self, key, src, fmt=None, play=True, **kw):
        self.stop()
        with self.lock:
            kw.setdefault("volume", self.volume)
            self.tap = AudioTap(src, fmt, play=play, **kw)
            self.tap.start()
            self.current = key
        return self.tap

    def toggle(self, key, src, fmt=None, **kw):
        if self.playing(key):
            self.stop()
            return False
        self.start(key, src, fmt, **kw)
        return True

    def stop(self):
        with self.lock:
            if self.tap:
                self.tap.stop()
            self.tap, self.current = None, None

    def level(self, key):
        return self.tap.level if self.playing(key) else None


AUDIO = AudioManager()
