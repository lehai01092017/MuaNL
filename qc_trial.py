# -*- coding: utf-8 -*-
"""Giới hạn thời gian cho bản dùng thử. Bản thường có DAYS = 0 nên không bị giới hạn gì.

tools/build_dung_thu.py đổi DAYS khi đóng gói bản dùng thử. Ngày mở đầu tiên được lưu (mã hoá DPAPI) ở hai chỗ:
registry của tài khoản Windows và thư mục dữ liệu của app; mất một chỗ thì lấy chỗ còn lại.
Vặn lùi đồng hồ không được thêm ngày, vì app nhớ thời điểm muộn nhất đã thấy.
"""
import json
import math
import os
import time

from qc_store import IS_WIN, app_dir, protect, unprotect

DAYS = 0
DAY = 86400
REG_KEY = "Software\\QuetCamera"
REG_VALUE = "Trial"


def _file():
    return os.path.join(app_dir(), "trial.dat")


def _read_raw():
    out = []
    try:
        with open(_file(), encoding="ascii") as f:
            out.append(f.read())
    except (OSError, UnicodeError):
        pass
    if IS_WIN:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_KEY) as k:
                out.append(str(winreg.QueryValueEx(k, REG_VALUE)[0]))
        except OSError:
            pass
    return out


def _load():
    """(lần mở đầu, lần muộn nhất đã thấy) gộp từ các chỗ lưu; None nếu chưa có chỗ nào đọc được."""
    items = []
    for raw in _read_raw():
        try:
            d = json.loads(unprotect(raw))
            items.append((float(d["first"]), float(d["last"])))
        except (ValueError, KeyError, TypeError):
            pass
    if not items:
        return None
    return min(i[0] for i in items), max(i[1] for i in items)


def _save(first, last):
    raw = protect(json.dumps({"first": first, "last": last}))
    try:
        with open(_file(), "w", encoding="ascii") as f:
            f.write(raw)
    except OSError:
        pass
    if IS_WIN:
        import winreg
        try:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, REG_KEY) as k:
                winreg.SetValueEx(k, REG_VALUE, 0, winreg.REG_SZ, raw)
        except OSError:
            pass


def days_left(now=None):
    """Số ngày còn lại (làm tròn lên); 0 = hết hạn; None = bản không giới hạn."""
    if not DAYS:
        return None
    now = time.time() if now is None else now
    first, last = _load() or (now, now)
    last = max(last, now)
    _save(first, last)
    return max(0, math.ceil((first + DAYS * DAY - last) / DAY))


def expired_message():
    return (f"Bản dùng thử {DAYS} ngày đã hết hạn.\n"
            "Vui lòng liên hệ người cung cấp để nhận bản đầy đủ.")
