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
    if kbps >= 1e6:
        return f"{kbps / 1e6:.2f} Gbps".replace(".", ",").replace(",00 ", " ")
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


# ---------------------------------------------------------------- GPU + mạng: bộ đếm hiệu năng Windows (PDH)
class _PdhValue(ctypes.Structure):
    _fields_ = [("CStatus", ctypes.c_ulong), ("pad", ctypes.c_ulong), ("doubleValue", ctypes.c_double)]


class _PdhItem(ctypes.Structure):
    _fields_ = [("szName", ctypes.c_wchar_p), ("FmtValue", _PdhValue)]


PDH_FMT_DOUBLE, PDH_MORE_DATA, PDH_FMT_NOCAP100 = 0x200, 0x800007D2, 0x8000


class PdhCounters:
    """Bộ đếm có dấu * (nhiều instance): {đường dẫn: {instance: giá trị}}. Mỗi lần read() là một lần thu."""

    def __init__(self, paths):
        self.ok = False
        self.counters = {}
        if sys.platform != "win32":
            return
        try:
            self.pdh = ctypes.WinDLL("pdh")
            self.q = ctypes.c_void_p()
            if self.pdh.PdhOpenQueryW(None, None, ctypes.byref(self.q)) != 0:
                return
            for p in paths:
                h = ctypes.c_void_p()
                if self.pdh.PdhAddEnglishCounterW(self.q, ctypes.c_wchar_p(p), None, ctypes.byref(h)) == 0:
                    self.counters[p] = h
            self.pdh.PdhCollectQueryData(self.q)
            self.ok = bool(self.counters)
        except (OSError, AttributeError):
            self.ok = False

    def read(self):
        out = {}
        if not self.ok or self.pdh.PdhCollectQueryData(self.q) != 0:
            return out
        fmt = PDH_FMT_DOUBLE | PDH_FMT_NOCAP100
        for p, h in self.counters.items():
            size, count = ctypes.c_ulong(0), ctypes.c_ulong(0)
            r = self.pdh.PdhGetFormattedCounterArrayW(h, fmt, ctypes.byref(size), ctypes.byref(count), None)
            if (r & 0xFFFFFFFF) != PDH_MORE_DATA or not size.value:
                continue
            buf = ctypes.create_string_buffer(size.value)
            if self.pdh.PdhGetFormattedCounterArrayW(h, fmt, ctypes.byref(size), ctypes.byref(count), buf) != 0:
                continue
            items = ctypes.cast(buf, ctypes.POINTER(_PdhItem))
            out[p] = {items[i].szName: items[i].FmtValue.doubleValue for i in range(count.value)
                      if items[i].FmtValue.CStatus in (0, 1)}
        return out


GPU_UTIL = r"\GPU Engine(*)\Utilization Percentage"
GPU_MEM = r"\GPU Adapter Memory(*)\Dedicated Usage"
NET_RX = r"\Network Interface(*)\Bytes Received/sec"
NET_TX = r"\Network Interface(*)\Bytes Sent/sec"
NET_BW = r"\Network Interface(*)\Current Bandwidth"


def gpu_util(engines):
    """{'pid_.._engtype_3D': %, …} -> % GPU như Task Manager: cộng theo loại engine, lấy loại cao nhất."""
    by = {}
    for name, v in (engines or {}).items():
        t = name.rsplit("engtype_", 1)[-1] if "engtype_" in name else "?"
        by[t] = by.get(t, 0.0) + v
    return max(0.0, min(100.0, max(by.values()))) if by else None


def net_summary(rx, tx, bw):
    """Byte/s theo card mạng -> {'up': số card có kết nối, 'rx'/'tx': kbps, 'bw': kbps lớn nhất, 'pct': % dùng}."""
    names = [n for n, b in (bw or {}).items() if b > 0 and "isatap" not in n.lower() and "loopback" not in n.lower()]
    r = sum((rx or {}).get(n, 0.0) for n in names) * 8 / 1000
    t = sum((tx or {}).get(n, 0.0) for n in names) * 8 / 1000
    cap = max([bw[n] for n in names] or [0]) / 1000
    return {"up": len(names), "rx": r, "tx": t, "bw": cap, "pct": max(r, t) / cap * 100 if cap else None}


_GPU_NAME = None


def gpu_name():
    """Tên card màn hình (lấy 1 lần qua EnumDisplayDevicesW)."""
    global _GPU_NAME
    if _GPU_NAME is None:
        _GPU_NAME = ""
        if sys.platform == "win32":
            class _DD(ctypes.Structure):
                _fields_ = [("cb", ctypes.c_ulong), ("DeviceName", ctypes.c_wchar * 32),
                            ("DeviceString", ctypes.c_wchar * 128), ("StateFlags", ctypes.c_ulong),
                            ("DeviceID", ctypes.c_wchar * 128), ("DeviceKey", ctypes.c_wchar * 128)]
            d = _DD()
            d.cb = ctypes.sizeof(d)
            i = 0
            while ctypes.windll.user32.EnumDisplayDevicesW(None, i, ctypes.byref(d), 0):
                if d.StateFlags & 4 or not _GPU_NAME:          # 4 = card chính
                    _GPU_NAME = d.DeviceString
                i += 1
    return _GPU_NAME


def short_gpu(name):
    for w in ("NVIDIA ", "AMD ", "(R)", "(TM)", " Series", " Graphics"):
        name = name.replace(w, " " if w.startswith("(") else "")
    return " ".join(name.split())[:24]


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
        self.pdh = PdhCounters([GPU_UTIL, GPU_MEM, NET_RX, NET_TX, NET_BW])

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
        c = self.pdh.read()
        gpu = None
        if GPU_UTIL in c or GPU_MEM in c:
            gpu = {"name": short_gpu(gpu_name()), "pct": gpu_util(c.get(GPU_UTIL)),
                   "mem": sum((c.get(GPU_MEM) or {}).values()) or None}
        net = net_summary(c.get(NET_RX), c.get(NET_TX), c.get(NET_BW)) if NET_BW in c else None
        return {"cpu": cpu, "app_cpu": app_cpu, "mem": memory(), "app_mem": process_memory(), "disks": self._disks,
                "gpu": gpu, "net": net}


def summary_parts(s):
    """[(chữ, mức)] cho thanh sức khoẻ: CPU, RAM, App, từng ổ đĩa."""
    parts = []
    cpu = s.get("cpu")
    parts.append((f"CPU {cpu:.0f}%" if cpu is not None else "CPU ?", level(cpu)))
    m = s.get("mem")
    if m:
        parts.append((f"RAM {m['pct']:.0f}%", level(m["pct"])))
    ac, am = s.get("app_cpu"), s.get("app_mem")
    if ac is not None or am:
        parts.append(("App " + (f"{ac:.0f}% CPU" if ac is not None else "") + (f" · {am / 1024 ** 2:.0f} MB" if am else ""),
                      "ok"))
    g = s.get("gpu")
    if g:
        parts.append(("GPU " + (f"{g['pct']:.0f}%" if g.get("pct") is not None else "?"), level(g.get("pct"))))
    n = s.get("net")
    if n:
        if not n["up"]:
            parts.append(("Mạng: mất kết nối", "crit"))
        else:
            parts.append((f"Mạng ↓{fmt_rate(n['rx'])} ↑{fmt_rate(n['tx'])}", level(n.get("pct"))))
    for d in s.get("disks") or []:
        lv = level(d["pct"])
        parts.append((f"{d['drive']} {d['pct']:.0f}%", lv))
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
