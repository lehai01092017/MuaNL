# -*- coding: utf-8 -*-
"""Tính đường truyền và dung lượng HDD lưu trữ cho hệ thống camera (hàm thuần, test được).

Đơn vị: bitrate Mbps (10^6 bit/s); dung lượng GB/TB thập phân như hãng HDD ghi trên nhãn (1 TB = 10^12 byte).
Đầu ghi hiện dung lượng theo TiB (nhỏ hơn ~9%) – đã tính vào hệ số "hao hụt định dạng".
"""
import math

# Bitrate tham khảo (Mbps) H.264, 25 fps, chất lượng trung bình – dùng khi chưa biết bitrate thật của camera.
RESOLUTIONS = {
    "D1 (720x576)": 1.0,
    "HD 720p (1280x720)": 2.0,
    "2MP 1080p (1920x1080)": 4.0,
    "3MP (2304x1296)": 5.0,
    "4MP (2560x1440)": 6.0,
    "5MP (2592x1944)": 8.0,
    "6MP (3072x2048)": 9.0,
    "8MP 4K (3840x2160)": 12.0,
    "12MP (4000x3000)": 16.0,
}
CODECS = {"H.264": 1.0, "H.264+ (smart)": 0.5, "H.265": 0.55, "H.265+ (smart)": 0.3, "MJPEG": 4.0}
QUALITY = {"Thấp": 0.6, "Trung bình": 1.0, "Cao": 1.3, "Rất cao": 1.6}
RAID = {
    # tên: (số ổ tối thiểu, số ổ chẵn?, hàm số ổ dùng được, số ổ hỏng chịu được)
    "Không RAID": (1, False, lambda n: n, "0 (hỏng 1 ổ mất dữ liệu ổ đó)"),
    "RAID 1": (2, True, lambda n: n // 2, "1 ổ mỗi cặp"),
    "RAID 5": (3, False, lambda n: n - 1, "1 ổ"),
    "RAID 6": (4, False, lambda n: n - 2, "2 ổ"),
    "RAID 10": (4, True, lambda n: n // 2, "1 ổ mỗi cặp"),
}
HDD_SIZES_TB = [1, 2, 3, 4, 6, 8, 10, 12, 14, 16, 18, 20, 22, 24]
FORMAT_LOSS = 0.07          # TB nhãn -> dung lượng đầu ghi dùng được (TiB, hệ thống file)


def estimate_bitrate(resolution, codec="H.264", fps=25, quality="Trung bình"):
    """Bitrate ước tính (Mbps) theo độ phân giải / chuẩn nén / fps / chất lượng.
    fps không tỉ lệ thẳng (khung P nhỏ): hệ số (fps/25)^0.75."""
    base = RESOLUTIONS.get(resolution)
    if base is None:
        raise ValueError(f"Không biết độ phân giải '{resolution}'")
    fps = max(1.0, float(fps))
    return round(base * CODECS.get(codec, 1.0) * QUALITY.get(quality, 1.0) * (fps / 25.0) ** 0.75, 2)


def group_bitrate(g):
    """Bitrate 1 camera của nhóm: lấy 'bitrate' nếu có (>0), không thì ước tính."""
    b = float(g.get("bitrate") or 0)
    if b > 0:
        return b
    return estimate_bitrate(g.get("resolution", "2MP 1080p (1920x1080)"), g.get("codec", "H.264"),
                            g.get("fps", 25), g.get("quality", "Trung bình"))


def gb_per_day(mbps, hours=24.0, activity=100.0):
    """GB/ngày của luồng `mbps`: ghi `hours` giờ/ngày, `activity`% thời gian (ghi theo chuyển động)."""
    return mbps * 1e6 / 8 * 3600 * float(hours) * float(activity) / 100.0 / 1e9


def raid_usable(n, size_tb, level):
    """Dung lượng dùng được (TB nhãn) của n ổ size_tb theo RAID. None nếu số ổ không hợp lệ."""
    mn, even, fn, _ = RAID[level]
    if n < mn or (even and n % 2):
        return None
    return fn(n) * size_tb


def disks_needed(need_tb, size_tb, level, max_bays=None):
    """Số ổ ít nhất để có >= need_tb (TB nhãn, đã cộng hao hụt). None nếu vượt max_bays."""
    mn, even, _, _ = RAID[level]
    n = mn
    while True:
        if max_bays and n > max_bays:
            return None
        u = raid_usable(n, size_tb, level)
        if u is not None and u >= need_tb:
            return n
        n += 1
        if n > 1000:
            return None


def calc(groups, days=30, raid="Không RAID", hdd_tb=8, reserve=10.0, max_bays=None, viewers=0,
         view_mbps=0.5):
    """Tính toàn hệ thống.
    groups: [{name, count, bitrate|resolution+codec+fps+quality, hours, activity}]
    days: số ngày cần lưu; reserve: % dự phòng; viewers: số luồng xem trực tiếp qua mạng (luồng phụ view_mbps)."""
    rows, total_mbps, total_day = [], 0.0, 0.0
    for g in groups:
        n = int(g.get("count") or 0)
        if n <= 0:
            continue
        b = group_bitrate(g)
        hours = float(g.get("hours", 24) or 24)
        act = float(g.get("activity", 100) or 100)
        mbps = b * n
        day = gb_per_day(mbps, hours, act)
        rows.append({"name": g.get("name") or "", "count": n, "bitrate": b, "mbps": mbps,
                     "gb_day": day, "tb_month": day * 30 / 1000, "tb_total": day * days / 1000,
                     "estimated": not float(g.get("bitrate") or 0) > 0})
        total_mbps += mbps
        total_day += day
    store_tb = total_day * days / 1000
    need_tb = store_tb * (1 + reserve / 100.0) / (1 - FORMAT_LOSS)    # TB nhãn cần mua (dùng được)
    n = disks_needed(need_tb, hdd_tb, raid, max_bays) if need_tb > 0 else RAID[raid][0]
    usable = raid_usable(n, hdd_tb, raid) if n else None
    view = viewers * view_mbps
    rec_in = total_mbps
    return {
        "rows": rows,
        "cameras": sum(r["count"] for r in rows),
        "mbps": total_mbps,                                  # camera -> đầu ghi (luồng ghi)
        "view_mbps": view,                                   # đầu ghi -> người xem
        "uplink_mbps": rec_in + view,
        "gb_day": total_day,
        "tb_month": total_day * 30 / 1000,
        "store_tb": store_tb,                                # dữ liệu thật cần lưu cho `days` ngày
        "need_tb": need_tb,                                  # dung lượng HDD (nhãn) cần dùng được
        "disks": n,
        "raw_tb": n * hdd_tb if n else None,
        "usable_tb": usable,
        "raid_loss_tb": (n * hdd_tb - usable) if n and usable is not None else None,
        "days_fit": (usable * (1 - FORMAT_LOSS) / (1 + reserve / 100.0) * 1000 / total_day)
        if usable and total_day else None,
        "fault": RAID[raid][3],
        "switch": switch_advice(rec_in + view),
    }


def switch_advice(mbps):
    """Gợi ý cổng uplink: dùng tối đa ~70% băng thông cổng."""
    for cap, name in ((70, "100 Mbps"), (700, "1 Gbps"), (7000, "10 Gbps")):
        if mbps <= cap:
            return f"cổng {name} đủ (≤ 70% tải)"
    return f"cần nhiều cổng 10 Gbps / chia nhiều đầu ghi ({math.ceil(mbps / 7000)} × 10 Gbps)"


def days_for_disks(groups, raid, hdd_tb, n_disks, reserve=10.0):
    """Có sẵn n_disks ổ hdd_tb: lưu được bao nhiêu ngày."""
    usable = raid_usable(n_disks, hdd_tb, raid)
    day = sum(gb_per_day(group_bitrate(g) * int(g.get("count") or 0), float(g.get("hours", 24) or 24),
                         float(g.get("activity", 100) or 100)) for g in groups)
    if not usable or not day:
        return None
    return usable * (1 - FORMAT_LOSS) / (1 + reserve / 100.0) * 1000 / day


def fmt_size(gb):
    """GB -> chuỗi gọn kiểu Việt Nam: 812,5 GB / 3,25 TB."""
    if gb is None:
        return "—"
    s = f"{gb / 1000:.2f} TB" if gb >= 1000 else f"{gb:.1f} GB"
    return s.replace(".", ",")


def fmt_num(v, nd=1):
    return "—" if v is None else f"{v:.{nd}f}".replace(".", ",")
