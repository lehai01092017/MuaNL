# -*- coding: utf-8 -*-
"""Sửa cảnh báo của phần Phân tích hệ thống + đồng bộ giờ toàn bộ thiết bị.

Nguồn giờ: máy tính này | một thiết bị (đầu ghi / server ONVIF) | máy chủ NTP.
Cài đặt video được sao lưu trước khi ghi (qc_onvif.apply_video); giờ cũ được ghi vào backup/<ip>_time_<ts>.json."""
import datetime as dt
import json
import os
import re
import socket
import struct
import time

import qc_onvif as O

NTP_EPOCH = 2208988800          # 1900-01-01 -> 1970-01-01 (giây)


def now_utc():
    return dt.datetime.now(dt.timezone.utc)


def sntp_query(server, timeout=2.0):
    """Hỏi giờ máy chủ NTP (SNTP, UDP 123). Trả độ lệch (timedelta) = giờ máy chủ - giờ máy tính."""
    pkt = b"\x1b" + 47 * b"\0"
    addr = socket.getaddrinfo(server.strip(), 123, socket.AF_INET, socket.SOCK_DGRAM)[0][4]
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.settimeout(timeout)
        t0 = time.time()
        s.sendto(pkt, addr)
        data, _ = s.recvfrom(512)
        t3 = time.time()
    if len(data) < 48:
        raise OSError("Trả lời NTP không hợp lệ")
    sec, frac = struct.unpack("!II", data[40:48])
    if sec == 0:
        raise OSError("Máy chủ NTP chưa đồng bộ")
    server_t = sec - NTP_EPOCH + frac / 2 ** 32
    return dt.timedelta(seconds=server_t - (t0 + t3) / 2)


def tz_offset_s(tz):
    """Giây lệch so với UTC (dương = phía đông) từ chuỗi POSIX TZ ('GMT-07:00', 'CST-7:00:00', 'UTC+7'?). None nếu không đọc được.
    POSIX đảo dấu: 'GMT-07:00' = UTC+7."""
    m = re.match(r"\s*([A-Za-z]{3,}|<[^>]+>)([+-]?)(\d{1,2})(?::(\d{2}))?(?::\d{2})?", tz or "")
    if not m:
        return None
    s = -1 if m.group(2) != "-" else 1
    return s * (int(m.group(3)) * 3600 + int(m.group(4) or 0) * 60)


def tz_label(off_s):
    if off_s is None:
        return "?"
    a = abs(off_s) // 60
    return f"GMT{'+' if off_s >= 0 else '-'}{a // 60}" + (f":{a % 60:02d}" if a % 60 else "")


def pc_tz_offset_s():
    return time.localtime().tm_gmtoff or 0


def tz_differs(tz, pc_off=None):
    """Múi giờ thiết bị khác máy tính? Chỉ khác DẤU (vd 'GMT+07:00' – có hãng không theo POSIX) coi như giống,
    tránh sửa nhầm. Không đọc được -> False."""
    pc_off = pc_tz_offset_s() if pc_off is None else pc_off
    off = tz_offset_s(tz)
    return off is not None and off != pc_off and abs(off) != abs(pc_off)


class TimeSource:
    """kind: 'pc' | 'device' (device = info dict) | 'ntp' (server)."""

    def __init__(self, kind="pc", device=None, server="", set_tz=True):
        self.kind, self.device, self.server, self.set_tz = kind, device, (server or "").strip(), set_tz
        self.delta = dt.timedelta(0)
        self.note = ""

    def label(self):
        if self.kind == "device":
            d = self.device or {}
            return f"thiết bị {d.get('ip', '?')} {d.get('model', '')}".strip()
        if self.kind == "ntp":
            return f"máy chủ NTP {self.server}"
        return "máy tính này"

    def prepare(self, timeout=4):
        """Đọc giờ nguồn một lần (độ lệch so với máy tính). Lỗi -> OnvifError/OSError."""
        self.delta, self.note = dt.timedelta(0), ""
        if self.kind == "device":
            if not self.device:
                raise O.OnvifError("Chưa chọn thiết bị làm nguồn giờ")
            t = O.Camera.from_info(self.device, timeout=timeout).get_time()
            if t["utc"] is None:
                raise O.OnvifError(f"{self.device['ip']} không trả giờ")
            self.delta = t["utc"] - now_utc()
        elif self.kind == "ntp":
            if not self.server:
                raise O.OnvifError("Chưa nhập máy chủ NTP")
            try:
                self.delta = sntp_query(self.server, timeout=2.0)
            except OSError as e:
                self.note = f"máy tính không hỏi được NTP ({e}), đặt tạm theo giờ máy tính rồi chuyển thiết bị sang NTP"
        return self

    def now(self):
        return now_utc() + self.delta


def _secs(td):
    return f"{int(round(td.total_seconds())):+d} giây"


def backup_time(ip, t, ntp, folder):
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{ip}_time_{dt.datetime.now():%Y%m%d_%H%M%S}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"type": t.get("type"), "tz": t.get("tz"), "dst": t.get("dst"), "ntp": ntp,
                   "utc": t["utc"].isoformat() if t.get("utc") else None}, f, ensure_ascii=False, indent=1)
    return path


def sync_time(info, src, folder, timeout=4):
    """Đặt giờ 1 thiết bị theo `src` (đã prepare). Trả câu kết quả; lỗi -> exception."""
    if src.kind == "device" and src.device and src.device.get("ip") == info["ip"]:
        return "Nguồn giờ (giữ nguyên)"
    cam = O.Camera.from_info(info, timeout=timeout)
    before = cam.get_time()
    try:
        ntp_old = cam.get_ntp()
    except O.OnvifError:
        ntp_old = []
    backup_time(info["ip"], before, ntp_old, folder)
    old = (before["utc"] - src.now()) if before["utc"] else None
    tz, notes = before["tz"], []
    pc_off = pc_tz_offset_s()
    if src.set_tz and tz_differs(tz, pc_off):
        notes.append(f"múi giờ {tz_label(tz_offset_s(tz))} -> {tz_label(pc_off)}")
        tz = O.posix_tz(pc_off)
    cam.set_time(src.now(), tz=tz, dst=before["dst"] if tz == before["tz"] else False, mode="Manual")
    if src.kind == "ntp":
        try:
            cam.set_ntp(src.server)
            cam.set_time(None, tz=tz, dst=before["dst"] if tz == before["tz"] else False, mode="NTP")
            notes.append(f"bật NTP {src.server}")
        except O.NotSupported:
            notes.append("thiết bị không cho đặt NTP qua ONVIF – đã đặt giờ tay")
    after = cam.get_time()
    new = (after["utc"] - src.now()) if after["utc"] else None
    msg = "OK"
    if old is not None:
        msg += f", lệch {_secs(old)}"
    if new is not None:
        msg += f" -> {_secs(new)}"
    return msg + (f" ({'; '.join(notes)})" if notes else "")


# ---------------------------------------------------------------- sửa cảnh báo
def enc_text(c):
    rc = "" if c.get("cbr") is None else (" CBR" if c["cbr"] else " VBR")
    q = f" Q{O.fmt(c['quality'])}" if c.get("quality") is not None else ""
    return (f"{O.ENC_LABEL.get(c['encoding'], c['encoding'])} {c['width']}x{c['height']} "
            f"{O.fmt(c.get('fps') or 0)} fps {c.get('bitrate') or '?'} kbps{rc}{q}")


def plan_fixes(info, kinds, timeout=4):
    """Lập danh sách việc sửa cho 1 thiết bị. kinds: tập {'clock', 'video'} có cảnh báo.
    Trả [{ip, kind, item, before, after, cfg?, changes?}] – chưa ghi gì."""
    out = []
    if "clock" in kinds:
        out.append({"ip": info["ip"], "kind": "clock", "item": "Đồng hồ", "before": "lệch giờ / sai múi giờ",
                    "after": "đặt theo nguồn giờ đã chọn"})
    if "video" in kinds:
        cam = O.Camera.from_info(info, timeout=timeout)
        for i, cfg in enumerate(cam.video_encoders()):
            main = i == 0
            if not O.check_encoder(cfg, main):
                continue
            try:
                opts = cam.video_encoder_options(cfg)
            except O.OnvifError:
                opts = {}
            ch = O.recommend_encoder(cfg, opts, main)
            new = {**cfg, **ch}
            if all(cfg.get(k) == v for k, v in ch.items()):
                continue
            out.append({"ip": info["ip"], "kind": "video", "item": cfg["stream"], "before": enc_text(cfg),
                        "after": enc_text(new), "cfg": cfg, "changes": ch})
    return out


def apply_fix(info, fix, src, folder, timeout=4):
    if fix["kind"] == "clock":
        return sync_time(info, src, folder, timeout)
    if fix["kind"] == "video":
        cam = O.Camera.from_info(info, timeout=timeout)
        return O.apply_video(cam, fix["cfg"], fix["changes"], folder)
    raise O.NotSupported("Không tự sửa được mục này")
