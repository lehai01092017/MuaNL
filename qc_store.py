# -*- coding: utf-8 -*-
"""Thiết lập, mã hoá mật khẩu (DPAPI) và danh sách camera dùng chung giữa các tab."""
import base64
import json
import os
import platform
import threading

IS_WIN = platform.system() == "Windows"


def app_dir():
    """Thư mục dữ liệu của app. Biến môi trường QUETCAMERA_HOME dùng cho test / selftest."""
    d = os.environ.get("QUETCAMERA_HOME") or os.path.join(
        os.environ.get("APPDATA") or os.path.expanduser("~"), "QuetCamera")
    os.makedirs(d, exist_ok=True)
    return d


def settings_path():
    return os.path.join(app_dir(), "settings.json")


def backup_dir():
    d = os.path.join(app_dir(), "backup")
    os.makedirs(d, exist_ok=True)
    return d


def load_settings():
    try:
        with open(settings_path(), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


_save_lock = threading.Lock()


def save_settings(data):
    """Gộp `data` vào file thiết lập (giữ các khoá khác, vd camera, bố cục)."""
    with _save_lock:
        try:
            cur = load_settings()
            cur.update(data)
            tmp = settings_path() + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(cur, f, ensure_ascii=False, indent=1)
            os.replace(tmp, settings_path())
        except Exception:
            pass


if IS_WIN:
    import ctypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_char))]

    def _dpapi(data, encrypt):
        buf = ctypes.create_string_buffer(data, len(data))
        inp = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
        out = _Blob()
        fn = ctypes.windll.crypt32.CryptProtectData if encrypt else ctypes.windll.crypt32.CryptUnprotectData
        if not fn(ctypes.byref(inp), None, None, None, None, 0x01, ctypes.byref(out)):
            raise OSError("DPAPI lỗi")
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            ctypes.windll.kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))


def protect(text):
    """Mã hoá mật khẩu theo tài khoản Windows (DPAPI) trước khi lưu ra file."""
    if IS_WIN:
        try:
            return "dpapi:" + base64.b64encode(_dpapi(text.encode("utf-8"), True)).decode()
        except Exception:
            pass
    return "b64:" + base64.b64encode(text.encode("utf-8")).decode()


def unprotect(s):
    try:
        kind, _, data = (s or "").partition(":")
        raw = base64.b64decode(data)
        if kind == "dpapi":
            return _dpapi(raw, False).decode("utf-8")
        if kind == "b64":
            return raw.decode("utf-8")
    except Exception:
        pass
    return ""


# ---------------------------------------------------------------- danh sách camera dùng chung
CAM_FIELDS = ("ip", "port", "web_port", "user", "maker", "model", "firmware", "serial",
              "xaddr", "main_token", "sub_token", "main_uri", "sub_uri", "snapshot_uri",
              "main_res", "sub_res", "vs_token", "imaging", "focus", "ptz", "manual", "fisheye",
              "optical_zoom", "zoom_via", "zoom_caps")


class CameraStore:
    """Camera dùng chung cho các tab. Khoá theo IP. Mật khẩu chỉ lưu dạng đã mã hoá."""

    def __init__(self):
        self._cams = {}
        self._listeners = []
        self.lock = threading.RLock()

    # --- truy cập ---
    def all(self):
        from ipaddress import ip_address
        def k(c):
            try:
                return int(ip_address(c["ip"]))
            except ValueError:
                return 0
        with self.lock:
            return sorted((dict(c) for c in self._cams.values()), key=k)

    def get(self, ip):
        with self.lock:
            c = self._cams.get(ip)
            return dict(c) if c else None

    def ips(self):
        return [c["ip"] for c in self.all()]

    def __len__(self):
        return len(self._cams)

    # --- thay đổi ---
    def upsert(self, cam, notify=True):
        with self.lock:
            cur = self._cams.get(cam["ip"], {})
            cur.update({k: v for k, v in cam.items() if v is not None})
            self._cams[cam["ip"]] = cur
        if notify:
            self.notify()

    def update(self, ip, **fields):
        with self.lock:
            if ip in self._cams:
                self._cams[ip].update(fields)
        self.notify()

    def remove(self, ip):
        with self.lock:
            self._cams.pop(ip, None)
        self.notify()

    def subscribe(self, fn):
        self._listeners.append(fn)

    def notify(self):
        for fn in list(self._listeners):
            try:
                fn()
            except Exception:
                pass

    # --- lưu / nạp ---
    def to_settings(self):
        out = []
        for c in self.all():
            d = {k: c[k] for k in CAM_FIELDS if k in c}
            d["password_enc"] = protect(c.get("password", ""))
            out.append(d)
        return out

    def load(self, items):
        with self.lock:
            self._cams = {}
            for d in items or []:
                if not d.get("ip"):
                    continue
                c = {k: d[k] for k in CAM_FIELDS if k in d}
                c["password"] = unprotect(d.get("password_enc", ""))
                self._cams[c["ip"]] = c
        self.notify()

    def save(self):
        save_settings({"cameras": self.to_settings()})
