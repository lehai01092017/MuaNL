# -*- coding: utf-8 -*-
"""Sức khoẻ máy tính (CPU, RAM, ổ đĩa, CPU/RAM của app) qua Windows API (ctypes – không cần psutil)
và đánh giá cảnh báo từng luồng camera cho lớp "Thông tin camera" ở Live view."""
import ctypes
import os
import shutil
import string
import sys
import time

WARN, CRIT = 80.0, 90.0          # % dùng: cảnh báo / nguy cấp


def level(pct):
    if pct is None:
        return "?"
    return "crit" if pct >= CRIT else "warn" if pct >= WARN else "ok"


def fmt_gb(b):
    return f"{b / 1024 ** 3:.1f}".replace(".", ",")


def fmt_rate(kbps):
    if kbps is None:
        return "?"
    if kbps >= 1000:
        return f"{kbps / 1000:.2f} Mbps".replace(".", ",")
    return f"{kbps:.0f} kbps"


# ---------------------------------------------------------------- Windows API
if sys.platform == "win32":
    from ctypes import wintypes

    class _FT(ctypes.Structure):
        _fields_ = [("lo", wintypes.DWORD), ("hi", wintypes.DWORD)]

    class _MEM(ctypes.Structure):
        _fields_ = [("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD), ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

    class _PMC(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t), ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t), ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t)]

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    try:
        _psapi = ctypes.WinDLL("psapi")
    except OSError:
        _psapi = None
    _k32.GetCurrentProcess.restype = wintypes.HANDLE
    _k32.GetProcessTimes.argtypes = [wintypes.HANDLE] + [ctypes.c_void_p] * 4
    if _psapi:
        _psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD]

    def _ft(f):
        return (f.hi << 32 | f.lo) / 1e7            # 100 ns -> giây

    def _system_times():
        idle, kern, user = _FT(), _FT(), _FT()
        if not _k32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user)):
            return None
        return _ft(idle), _ft(kern), _ft(user)       # kernel đã gồm idle

    def _process_times():
        c, e, k, u = _FT(), _FT(), _FT(), _FT()
        if not _k32.GetProcessTimes(_k32.GetCurrentProcess(), ctypes.byref(c), ctypes.byref(e), ctypes.byref(k),
                                    ctypes.byref(u)):
            return None
        return _ft(k) + _ft(u)

    def memory():
        m = _MEM()
        m.dwLength = ctypes.sizeof(_MEM)
        if not _k32.GlobalMemoryStatusEx(ctypes.byref(m)):
            return None
        return {"total": m.ullTotalPhys, "used": m.ullTotalPhys - m.ullAvailPhys, "pct": float(m.dwMemoryLoad)}

    def process_memory():
        if not _psapi:
            return None
        p = _PMC()
        p.cb = ctypes.sizeof(_PMC)
        if not _psapi.GetProcessMemoryInfo(_k32.GetCurrentProcess(), ctypes.byref(p), p.cb):
            return None
        return p.WorkingSetSize

    def fixed_drives():
        mask = _k32.GetLogicalDrives()
        out = []
        for i, letter in enumerate(string.ascii_uppercase):
            if mask >> i & 1:
                root = f"{letter}:\\"
                if _k32.GetDriveTypeW(ctypes.c_wchar_p(root)) == 3:     # DRIVE_FIXED
                    out.append(root)
        return out
else:                                                # pragma: no cover – app chỉ chạy Windows
    def _system_times():
        return None

    def _process_times():
        return None

    def memory():
        return None

    def process_memory():
        return None

    def fixed_drives():
        return ["/"]


def disks():
    out = []
    for root in fixed_drives():
        try:
            u = shutil.disk_usage(root)
        except OSError:
            continue
        out.append({"drive": root.rstrip("\\"), "total": u.total, "used": u.used, "free": u.free,
                    "pct": u.used / u.total * 100 if u.total else 0.0})
    return out


class Monitor:
    """Lấy mẫu CPU (máy + app) giữa hai lần gọi sample(); RAM, ổ đĩa (ổ đĩa đọc 10 s / lần)."""

    def __init__(self):
        self.ncpu = os.cpu_count() or 1
        self._sys = _system_times()
        self._proc = (_process_times(), time.time())
        self._disks, self._disk_t = [], 0.0

    def sample(self):
        cpu = app_cpu = None
        st = _system_times()
        if st and self._sys:
            idle = st[0] - self._sys[0]
            total = (st[1] - self._sys[1]) + (st[2] - self._sys[2])
            cpu = max(0.0, min(100.0, (1 - idle / total) * 100)) if total > 0 else None
        self._sys = st
        pt, now = _process_times(), time.time()
        if pt is not None and self._proc[0] is not None and now > self._proc[1]:
            app_cpu = max(0.0, min(100.0, (pt - self._proc[0]) / ((now - self._proc[1]) * self.ncpu) * 100))
        self._proc = (pt, now)
        if now - self._disk_t > 10:
            self._disks, self._disk_t = disks(), now
        return {"cpu": cpu, "app_cpu": app_cpu, "mem": memory(), "app_mem": process_memory(), "disks": self._disks}


def summary_parts(s):
    """[(chữ, mức)] cho thanh sức khoẻ: CPU, RAM, App, từng ổ đĩa."""
    parts = []
    cpu = s.get("cpu")
    parts.append((f"CPU {cpu:.0f}%" if cpu is not None else "CPU ?", level(cpu)))
    m = s.get("mem")
    if m:
        parts.append((f"RAM {m['pct']:.0f}% ({fmt_gb(m['used'])}/{fmt_gb(m['total'])} GB)", level(m["pct"])))
    ac, am = s.get("app_cpu"), s.get("app_mem")
    if ac is not None or am:
        parts.append(("App " + (f"{ac:.0f}% CPU" if ac is not None else "") + (f" · {am / 1024 ** 2:.0f} MB" if am else ""),
                      "ok"))
    for d in s.get("disks") or []:
        lv = level(d["pct"])
        parts.append((f"{d['drive']} {d['pct']:.0f}% (trống {fmt_gb(d['free'])} GB)", lv))
    return parts


# ---------------------------------------------------------------- cảnh báo từng luồng camera
def short_error(err):
    """Lỗi FFmpeg -> câu ngắn dễ đọc."""
    import re
    e = re.sub(r"\[Errno -?\d+\]\s*", "", err or "")
    low = e.lower()
    for key, msg in (("refused", "thiết bị từ chối kết nối"), ("timed out", "quá thời gian chờ"),
                     ("timeout", "quá thời gian chờ"), ("401", "sai tài khoản"), ("unauthorized", "sai tài khoản"),
                     ("404", "sai đường dẫn luồng"), ("not found", "không tìm thấy luồng"),
                     ("unreachable", "không tới được thiết bị"), ("error number -138", "không kết nối được")):
        if key in low:
            return msg
    return e.split(":")[0][:50]


def stream_warnings(st):
    """Danh sách cảnh báo (câu ngắn) từ thống kê StreamReader.stats()."""
    if not st:
        return []
    w = []
    age = st.get("age")
    if st.get("status") == "Mất kết nối":
        w.append("Mất kết nối" + (f": {short_error(st['error'])}" if st.get("error") else ""))
    elif st.get("status") == "Đang kết nối" and age is None:
        w.append("Đang kết nối…")
    elif age is not None and age > 5:
        w.append(f"Không có hình mới {age:.0f} s")
    if st.get("reconnects"):
        w.append(f"Đã kết nối lại {st['reconnects']} lần")
    fps = st.get("fps") or 0
    if age is not None and age < 5 and 0 < fps < 5:
        w.append(f"FPS thấp ({fps:.1f})")
    kb = st.get("kbps")
    if kb is not None and age is not None and age < 5 and 0 < kb < 64:
        w.append(f"Tốc độ truyền rất thấp ({kb:.0f} kbps)")
    return w


def status_badge(st, small=False):
    """Nhãn góc phải dưới mỗi ô: (chữ, mức 'ok' | 'warn' | 'crit').
    OK: '● Đang phát · 2,35 Mbps · 15 fps'; mất kết nối: '● Mất kết nối (lần 3)'; đang kết nối: '● Đang kết nối…'."""
    if not st:
        return "", "?"
    status, age = st.get("status"), st.get("age")
    if status == "Mất kết nối" or (age is not None and age > 6 and status != "OK"):
        return "● Mất kết nối" + (f" (lần {st['reconnects']})" if st.get("reconnects") else ""), "crit"
    if age is None or status == "Đang kết nối":
        return "● Đang kết nối…", "warn"
    if status == "Tạm dừng":
        return "● Tạm dừng", "warn"
    if age > 5:
        return f"● Không có hình mới {age:.0f} s", "warn"
    rate = fmt_rate(st.get("kbps")) if st.get("kbps") is not None else ""
    fps = f"{st['fps']:.0f} fps" if st.get("fps") else ""
    if small:
        return "● " + (rate or fps or "OK"), "ok"
    lv = "warn" if (st.get("fps") or 0) and st["fps"] < 5 else "ok"
    return "● Đang phát" + "".join(f" · {x}" for x in (rate, fps) if x), lv


def stream_line(st):
    """'H.264 1920×1080 · 15 fps · 2,35 Mbps' – dòng thông tin cơ bản."""
    if not st:
        return ""
    bits = []
    if st.get("codec") or st.get("w"):
        bits.append(" ".join(x for x in (st.get("codec", ""), f"{st['w']}×{st['h']}" if st.get("w") else "") if x))
    if st.get("fps"):
        bits.append(f"{st['fps']:.0f} fps")
    if st.get("kbps") is not None:
        bits.append(fmt_rate(st["kbps"]))
    return " · ".join(bits)
