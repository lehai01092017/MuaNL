# -*- coding: utf-8 -*-
"""Nguồn video không phải camera IP: Webcam / USB, OBS Virtual Camera (DirectShow), OBS qua mediamtx (SRT / RTMP),
URL trực tiếp (RTSP / RTMP / HTTP / file). Thêm vào danh sách camera dùng chung -> xem ở Live view / Video Wall /
Xem & điều khiển như camera. Không có ONVIF (không chỉnh hình ảnh / cài đặt video / PTZ).

mediamtx (https://github.com/bluenviron/mediamtx) nhận luồng OBS đẩy lên rồi phát lại:
  OBS đẩy SRT : Server  srt://<máy mediamtx>:8890?streamid=publish:<đường dẫn>
  OBS đẩy RTMP: Server  rtmp://<máy mediamtx>:1935   ·  Stream Key  <đường dẫn>
  App đọc     : rtsp://<máy mediamtx>:8554/<đường dẫn>  (hoặc rtmp://<máy mediamtx>:1935/<đường dẫn>)"""
import re
import time

DSHOW = "dshow:"
KIND_LABEL = {"webcam": "Webcam / USB / OBS VirtualCam", "mediamtx": "OBS qua mediamtx", "url": "URL luồng"}


def is_source(info):
    return (info or {}).get("kind") == "source"


def cameras_only(infos):
    """Bỏ nguồn video (chỉ giữ camera IP có ONVIF)."""
    return [c for c in infos if not is_source(c)]


# ---------------------------------------------------------------- Webcam / OBS VirtualCam (DirectShow)
def parse_dshow_list(lines):
    """Dòng log 'list_devices' của FFmpeg dshow -> [tên thiết bị video]."""
    text = "".join(str(x[2]) if isinstance(x, tuple) else str(x) for x in lines)
    out = []
    for name, kind in re.findall(r'"([^"\n]+)"\s*\((video|audio|none)\)', text):
        if kind == "video" and name not in out:
            out.append(name)
    if not out:                                   # FFmpeg cũ: mục "DirectShow video devices" rồi tới audio
        part = text.split("DirectShow audio devices")[0]
        if "DirectShow video devices" in part:
            for name in re.findall(r'"([^"@\n]+)"', part.split("DirectShow video devices", 1)[1]):
                if name not in out:
                    out.append(name)
    return out


def list_webcams():
    """Tên các thiết bị video DirectShow: webcam USB, OBS Virtual Camera… ([] nếu không có / lỗi)."""
    try:
        import av
    except Exception:
        return []
    old = av.logging.get_level()
    av.logging.set_level(av.logging.INFO)
    try:
        with av.logging.Capture(True) as logs:
            try:
                av.open("dummy", format="dshow", options={"list_devices": "true"}, timeout=5)
            except Exception:
                pass
    finally:
        av.logging.set_level(old if old is not None else av.logging.PANIC)
    return parse_dshow_list(logs)


def webcam_url(name):
    return f"{DSHOW}video={name}"


def is_obs_virtualcam(name):
    return "obs" in (name or "").lower() and "virtual" in (name or "").lower()


# ---------------------------------------------------------------- OBS qua mediamtx
def mediamtx_urls(host, path="obs", push="srt", read="rtsp"):
    """Trả (cấu hình cho OBS (dict Server / Stream Key), URL app đọc)."""
    host, path = (host or "").strip(), (path or "obs").strip().strip("/") or "obs"
    if not host:
        raise ValueError("Nhập IP máy chạy mediamtx")
    if not re.fullmatch(r"[A-Za-z0-9._\-/]+", path):
        raise ValueError("Đường dẫn chỉ gồm chữ, số, . _ - /")
    if push == "srt":
        obs = {"Server": f"srt://{host}:8890?streamid=publish:{path}", "Stream Key": "(để trống)"}
    else:
        obs = {"Server": f"rtmp://{host}:1935", "Stream Key": path}
    url = f"rtsp://{host}:8554/{path}" if read == "rtsp" else f"rtmp://{host}:1935/{path}"
    return obs, url


# ---------------------------------------------------------------- tạo nguồn trong danh sách camera
def source_id(kind, key):
    """Mã nguồn dùng như 'IP' trong danh sách: webcam:<tên>, obs:<host>/<path>, url:<url>."""
    if kind == "webcam":
        return f"webcam:{key}"
    if kind == "mediamtx":
        m = re.match(r"\w+://([^/:]+)(?::\d+)?/(.+)", key)
        return f"obs:{m.group(1)}/{m.group(2)}" if m else f"obs:{key}"
    return f"url:{key}"


def make_source(kind, url, name="", note=""):
    """Bản ghi cho CameraStore (main_uri = sub_uri = url) – Live view / Video Wall đọc như camera."""
    url = (url or "").strip()
    if not url:
        raise ValueError("Thiếu địa chỉ luồng")
    if kind == "url" and not re.match(r"(rtsp|rtsps|rtmp|rtmps|http|https|udp|rtp|srt|file)://", url, re.I) \
            and not url.startswith(DSHOW):
        import os
        if not os.path.exists(url):
            raise ValueError("URL phải bắt đầu bằng rtsp:// rtmp:// http:// udp:// … hoặc là file video có sẵn")
    key = url[len(DSHOW) + 6:] if kind == "webcam" and url.startswith(DSHOW + "video=") else url
    maker = {"webcam": "OBS" if is_obs_virtualcam(key) else "Webcam", "mediamtx": "OBS", "url": "Luồng"}.get(kind, "")
    model = name.strip() or (key if kind == "webcam" else KIND_LABEL.get(kind, kind))
    return {"ip": source_id(kind, key), "kind": "source", "src_kind": kind, "maker": maker, "model": model,
            "main_uri": url, "sub_uri": url, "note": note, "status": "Nguồn video", "ptz": False, "zoom": False,
            "focus": False}


def probe(url, timeout=10.0):
    """Mở thử luồng, chờ khung đầu tiên. Trả (ok, câu báo)."""
    from qc_video import StreamReader
    r = StreamReader(url, "thu")
    r.start()
    t0 = time.time()
    try:
        while time.time() - t0 < timeout:
            f, _ = r.latest()
            if f is not None:
                h, w = f.shape[:2]
                return True, f"OK – có hình {w}x{h} sau {time.time() - t0:.1f} s"
            time.sleep(0.1)
        return False, "Không có hình" + (f": {r.error}" if r.error else " (kiểm tra OBS đã bật phát / mediamtx đang chạy)")
    finally:
        r.stop()
