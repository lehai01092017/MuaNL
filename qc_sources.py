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
KIND_LABEL = {"webcam": "Webcam / USB / OBS VirtualCam", "mediamtx": "OBS qua mediamtx", "url": "URL luồng",
              "file": "Video (file)", "screen": "Màn hình máy tính"}
SCREEN = "screen:"
# Loại file video chọn được làm nguồn phát (FFmpeg trong app đọc được)
VIDEO_EXTS = ("mp4", "m4v", "mkv", "avi", "mov", "ts", "m2ts", "mts", "flv", "wmv", "asf", "webm", "mpg", "mpeg",
              "m2v", "3gp", "3g2", "vob", "ogv", "ogg", "mxf", "dv", "h264", "264", "h265", "265", "hevc", "gif",
              "rm", "rmvb", "wtv", "y4m", "ivf", "nut", "mjpeg", "mjpg")


def video_filetypes():
    """Bộ lọc cho hộp chọn file: tất cả video, rồi từng nhóm, rồi tất cả file."""
    star = lambda exts: " ".join(f"*.{e}" for e in exts)      # noqa: E731
    return [("Tất cả video", star(VIDEO_EXTS)), ("MP4 / M4V / MOV", star(("mp4", "m4v", "mov"))),
            ("MKV / WEBM", star(("mkv", "webm"))), ("AVI / WMV / ASF", star(("avi", "wmv", "asf"))),
            ("TS / M2TS / MTS (camera, đầu ghi)", star(("ts", "m2ts", "mts"))),
            ("MPEG / VOB", star(("mpg", "mpeg", "m2v", "vob"))), ("FLV / 3GP / OGV / MXF / DV", star(("flv", "3gp", "3g2", "ogv", "ogg", "mxf", "dv"))),
            ("RealMedia / WTV / Y4M / IVF / NUT / MJPEG", star(("rm", "rmvb", "wtv", "y4m", "ivf", "nut", "mjpeg", "mjpg"))),
            ("Luồng thô H.264 / H.265", star(("h264", "264", "h265", "265", "hevc"))), ("GIF động", "*.gif"),
            ("Tất cả file", "*.*")]


def is_source(info):
    return (info or {}).get("kind") == "source"


def cameras_only(infos):
    """Bỏ nguồn video (chỉ giữ camera IP có ONVIF)."""
    return [c for c in infos if not is_source(c)]


# ---------------------------------------------------------------- Webcam / OBS VirtualCam (DirectShow)
def parse_dshow_list(lines, kind="video"):
    """Dòng log 'list_devices' của FFmpeg dshow -> [tên thiết bị video] (kind='audio': thiết bị thu âm)."""
    text = "".join(str(x[2]) if isinstance(x, tuple) else str(x) for x in lines)
    out = []
    for name, kind_ in re.findall(r'"([^"\n]+)"\s*\((video|audio|none)\)', text):
        if kind_ == kind and name not in out:
            out.append(name)
    if not out and kind == "video":               # FFmpeg cũ: mục "DirectShow video devices" rồi tới audio
        part = text.split("DirectShow audio devices")[0]
        if "DirectShow video devices" in part:
            for name in re.findall(r'"([^"@\n]+)"', part.split("DirectShow video devices", 1)[1]):
                if name not in out:
                    out.append(name)
    return out


def _dshow_logs():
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
    return logs


def list_webcams():
    """Tên các thiết bị video DirectShow: webcam USB, OBS Virtual Camera… ([] nếu không có / lỗi)."""
    return parse_dshow_list(_dshow_logs())


def list_audio_inputs():
    """Thiết bị thu âm DirectShow: sound card (Line-in, Mic), 'Stereo Mix' (= âm thanh Windows đang phát)."""
    return parse_dshow_list(_dshow_logs(), "audio")


def is_windows_mix(name):
    """Thiết bị thu lại âm thanh Windows đang phát (Stereo Mix / What U Hear / Wave Out Mix)."""
    low = (name or "").lower()
    return any(k in low for k in ("stereo mix", "what u hear", "wave out", "loopback", "trộn âm"))


# ---------------------------------------------------------------- Màn hình máy tính / Video (file)
def screen_url(rect):
    x, y, w, h = (int(v) for v in rect)
    return f"{SCREEN}{x},{y},{w},{h}"


def parse_screen_url(url):
    """'screen:x,y,w,h' -> (x, y, w, h) hoặc None."""
    if not (url or "").startswith(SCREEN):
        return None
    try:
        x, y, w, h = (int(v) for v in url[len(SCREEN):].split(","))
    except ValueError:
        return None
    return (x, y, w, h) if w > 0 and h > 0 else None


def make_screen_source(mon, label, audio=None, block=True):
    """Nguồn 'Màn hình máy tính': quay đúng vùng màn hình `mon` (gdigrab). block: không cho Live View vào màn hình này."""
    url = screen_url(mon["rect"])
    return {"ip": f"screen:{mon['name']}", "kind": "source", "src_kind": "screen", "maker": "Màn hình",
            "model": label, "main_uri": url, "sub_uri": url, "monitor": mon["name"], "block": bool(block),
            "audio": audio or {}, "status": "Nguồn video", "ptz": False, "zoom": False, "focus": False}


def blocked_monitors(infos):
    """Tên màn hình đang làm nguồn phát (nguồn 'Màn hình máy tính' có bật chặn Live View)."""
    return {c.get("monitor") for c in infos or [] if c.get("src_kind") == "screen" and c.get("block", True)
            and c.get("monitor")}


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


CLOUD_ONLY = 0x400000 | 0x40000 | 0x1000        # RECALL_ON_DATA_ACCESS | RECALL_ON_OPEN | OFFLINE (OneDrive "chỉ trên mây")


def check_video_file(path):
    """Mở thử file video: đọc được không (OneDrive chưa tải về), có hình không, giải mã được không.
    Lỗi -> ValueError với câu dễ hiểu."""
    import os
    try:
        with open(path, "rb") as fh:
            fh.read(16)
    except OSError:
        attrs = getattr(os.stat(path), "st_file_attributes", 0)
        if attrs & CLOUD_ONLY:
            raise ValueError("File chỉ nằm trên OneDrive (chưa tải về máy) – chuột phải file → "
                             "'Always keep on this device' / 'Luôn giữ trên thiết bị này', chờ tải xong rồi thêm lại")
        raise ValueError("Không đọc được file (đang bị chương trình khác khoá hoặc không có quyền)")
    try:
        import av
    except ImportError:
        return
    try:
        c = av.open(path, timeout=(5.0, 5.0))
    except Exception as e:      # noqa: BLE001
        raise ValueError(f"FFmpeg không mở được file: {str(e)[:120]}")
    try:
        if not c.streams.video:
            raise ValueError("File không có hình (chỉ có tiếng)")
        st = c.streams.video[0]
        name = st.codec_context.name if st.codec_context else "?"
        try:
            for frame in c.decode(st):
                frame.to_ndarray(format="bgr24")
                return
        except Exception as e:  # noqa: BLE001
            raise ValueError(f"Không giải mã được hình (codec {name}): {str(e)[:100]}")
        raise ValueError(f"Không giải mã được hình (codec {name}) – file hỏng hoặc chưa ghi xong")
    finally:
        c.close()


def make_source(kind, url, name="", note=""):
    """Bản ghi cho CameraStore (main_uri = sub_uri = url) – Live view / Video Wall đọc như camera."""
    url = (url or "").strip()
    if not url:
        raise ValueError("Thiếu địa chỉ luồng")
    if kind == "file":
        import os
        if not os.path.isfile(url):
            raise ValueError("Không thấy file video")
        check_video_file(url)
        name = name or os.path.splitext(os.path.basename(url))[0]
        return {"ip": f"file:{url}", "kind": "source", "src_kind": "file", "maker": "Video", "model": name,
                "main_uri": url, "sub_uri": url, "note": note, "audio": {"kind": "file"}, "status": "Nguồn video",
                "ptz": False, "zoom": False, "focus": False}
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
