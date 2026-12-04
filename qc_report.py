# -*- coding: utf-8 -*-
"""Nhập nhiều dải IP (mỗi dòng một dải, '# tên' cuối dòng) và Excel tổng hợp nhiều sheet (Ping + ONVIF).
Chỉ dùng thư viện chuẩn – hàm thuần để test."""
import datetime as dt
import ipaddress
import platform
import re


class RangeError(ValueError):
    pass


def _expand(part):
    """Một dải: 192.168.1.1-254 | 192.168.1.10-192.168.2.50 | 10.0.0.0/24 | 192.168.1.25."""
    if "/" in part:
        net = ipaddress.ip_network(part, strict=False)
        return [str(ip) for ip in (list(net.hosts()) or [net.network_address])]
    if "-" in part:
        a, b = part.split("-", 1)
        start = ipaddress.ip_address(a.strip())
        b = b.strip()
        end = ipaddress.ip_address(b) if "." in b else ipaddress.ip_address(".".join(a.strip().split(".")[:3] + [b]))
        if int(end) < int(start):
            start, end = end, start
        if int(end) - int(start) > 65535:
            raise ValueError("dải quá lớn (tối đa 65.536 địa chỉ)")
        return [str(ipaddress.ip_address(n)) for n in range(int(start), int(end) + 1)]
    return [str(ipaddress.ip_address(part))]


def parse_range_lines(text):
    """Mỗi dòng một dải (một dòng có thể nhiều dải cách nhau ',' ';' hoặc dấu cách).
    Dòng bắt đầu '#' là ghi chú; '# tên' ở cuối dòng là tên dải (mọi dải trên dòng đó dùng chung tên).
    Trả về [(tên_dải, [ip…])] theo thứ tự, IP không trùng (IP thuộc nhiều dải thì lấy dải đầu tiên);
    cùng tên thì gộp. Lỗi: RangeError("Dòng 3: '192.168.1.300' không hợp lệ")."""
    groups, order, seen, errors = {}, [], set(), []
    for no, raw in enumerate((text or "").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        body, _, name = line.partition("#")
        name = name.strip()
        parts = [p for p in re.split(r"[,;\s]+", body.strip()) if p]
        for part in parts:
            try:
                ips = _expand(part)
            except ValueError as e:
                msg = str(e) if "dải quá lớn" in str(e) else "không hợp lệ"
                errors.append(f"Dòng {no}: '{part}' {msg}")
                continue
            key = name or part
            if key not in groups:
                groups[key] = []
                order.append(key)
            for ip in ips:
                if ip not in seen:
                    seen.add(ip)
                    groups[key].append(ip)
    if errors:
        raise RangeError("; ".join(errors))
    return [(k, groups[k]) for k in order]


def range_summary(text):
    """Dòng đếm sống dưới ô nhập: ('N dải, M địa chỉ', lỗi_hay_không)."""
    try:
        g = parse_range_lines(text)
    except RangeError as e:
        return str(e), True
    n = f"{sum(len(ips) for _, ips in g):,}".replace(",", ".")      # 1.024 địa chỉ (kiểu Việt Nam)
    return f"{len(g)} dải, {n} địa chỉ", False


def ip_map(groups):
    return {ip: name for name, ips in groups for ip in ips}


def all_ips(groups):
    return [ip for _, ips in groups for ip in ips]


def saved_line(item):
    """{text, name} -> dòng ô nhập."""
    t = item.get("text", "").strip()
    return f"{t}  # {item['name']}" if item.get("name") else t


def migrate_history(cfg):
    """Chuyển cam_history / ping_history cũ thành saved_ranges [{text, name}] (lần đầu mở bản mới)."""
    if cfg.get("saved_ranges") is not None:
        return cfg["saved_ranges"]
    out, seen = [], set()
    for h in (cfg.get("cam_history") or []) + (cfg.get("ping_history") or []):
        h = (h or "").strip()
        if h and h not in seen:
            seen.add(h)
            out.append({"text": h, "name": ""})
    return out


# ---------------------------------------------------------------- Excel tổng hợp
SUM_COLUMNS = ["STT", "Dải", "IP", "MAC", "Hãng (MAC)", "Loại (đoán)", "Tin cậy", "Căn cứ", "Nguồn MAC", "Tên máy",
               "Trạng thái ping", "Phản hồi (ms)", "Mất (%)", "Hãng", "Model", "Firmware", "Serial", "Cổng ONVIF",
               "Tài khoản", "Trạng thái ONVIF"]
BY_BRAND_COLUMNS = ["STT", "Dải", "Hãng (MAC)", "Số thiết bị", "Online (ping)", "Camera ONVIF OK"]
BY_RANGE_COLUMNS = ["STT", "Dải", "Số địa chỉ", "Online (ping)", "Camera ONVIF OK", "Sai tài khoản", "Không có ONVIF"]
INFO_COLUMNS = ["STT", "Mục", "Giá trị"]
NO_DATA = "Chưa có dữ liệu"


def _ipkey(ip):
    try:
        return int(ipaddress.ip_address(ip))
    except ValueError:
        return 0


def _empty(cols):
    return [{cols[1]: NO_DATA}]


def summary_sheets(cam_rows, ping_rows, groups, cam_columns, ping_columns, version="", scanned_at=None):
    """6 sheet: Tong_hop, Camera_ONVIF, Ping_IP, Theo_dai, Theo_hang, Thong_tin -> [(tên, cột, dòng)].
    Không bao giờ ghi mật khẩu (chỉ cột 'Tài khoản' = tên user)."""
    rmap = ip_map(groups)
    cam = {r["IP"]: r for r in cam_rows}
    ping = {r["IP"]: r for r in ping_rows}
    ips = sorted(set(cam) | set(ping), key=_ipkey)
    tong = []
    for ip in ips:
        c, p = cam.get(ip, {}), ping.get(ip, {})
        src = c if c.get("Hãng (MAC)") or c.get("MAC") else p
        tong.append({"Dải": c.get("Dải") or p.get("Dải") or rmap.get(ip, ""), "IP": ip,
                     "MAC": c.get("MAC") or p.get("MAC", ""), "Tên máy": p.get("Tên máy", ""),
                     "Hãng (MAC)": src.get("Hãng (MAC)", ""), "Loại (đoán)": c.get("Loại (đoán)") or p.get("Loại (đoán)", ""),
                     "Tin cậy": c.get("Tin cậy") or p.get("Tin cậy", ""), "Căn cứ": c.get("Căn cứ") or p.get("Căn cứ", ""),
                     "Nguồn MAC": src.get("Nguồn MAC", ""),
                     "Trạng thái ping": p.get("Trạng thái", ""), "Phản hồi (ms)": p.get("Phản hồi (ms)", ""),
                     "Mất (%)": p.get("Mất (%)", ""), "Hãng": c.get("Hãng", ""), "Model": c.get("Model", ""),
                     "Firmware": c.get("Firmware", ""), "Serial": c.get("Serial", ""),
                     "Cổng ONVIF": c.get("Cổng ONVIF", ""), "Tài khoản": c.get("Tài khoản", ""),
                     "Trạng thái ONVIF": c.get("Trạng thái", "")})
    by = []
    names = [n for n, _ in groups] or sorted({r.get("Dải", "") for r in cam_rows + ping_rows})
    sizes = {n: len(ips_) for n, ips_ in groups}
    for n in names:
        cr = [r for r in cam_rows if (r.get("Dải") or rmap.get(r["IP"])) == n]
        pr = [r for r in ping_rows if (r.get("Dải") or rmap.get(r["IP"])) == n]
        by.append({"Dải": n, "Số địa chỉ": sizes.get(n, len({r["IP"] for r in cr + pr})),
                   "Online (ping)": sum(1 for r in pr if r.get("Trạng thái") == "Online"),
                   "Camera ONVIF OK": sum(1 for r in cr if str(r.get("Trạng thái", "")).startswith("OK")),
                   "Sai tài khoản": sum(1 for r in cr if str(r.get("Trạng thái", "")).startswith("Sai")),
                   "Không có ONVIF": sum(1 for r in cr if "không thấy ONVIF" in str(r.get("Trạng thái", "")))})
    from qc_brands import by_brand_rows
    brand_rows = by_brand_rows(cam_rows, ping_rows, rmap)
    try:
        import qc_oui
        oui_date = qc_oui.db().date
    except Exception:
        oui_date = ""
    when = scanned_at or dt.datetime.now()
    info = [{"Mục": "Thời điểm xuất", "Giá trị": when.strftime("%d/%m/%Y %H:%M")},
            {"Mục": "Máy quét", "Giá trị": platform.node()},
            {"Mục": "Phiên bản QuetCamera", "Giá trị": version},
            {"Mục": "Số camera ONVIF / số IP ping", "Giá trị": f"{len(cam_rows)} / {len(ping_rows)}"},
            {"Mục": "Ngày dữ liệu hãng MAC (IEEE)", "Giá trị": oui_date}]
    info += [{"Mục": f"Dải {i + 1}", "Giá trị": f"{n} ({len(ips_)} địa chỉ)"} for i, (n, ips_) in enumerate(groups)]
    clean = lambda rows: [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows]   # noqa: E731
    cam_sorted = sorted(clean(cam_rows), key=lambda r: _ipkey(r["IP"]))
    ping_sorted = sorted(clean(ping_rows), key=lambda r: _ipkey(r["IP"]))
    return [("Tong_hop", SUM_COLUMNS, tong or _empty(SUM_COLUMNS)),
            ("Camera_ONVIF", cam_columns, cam_sorted or _empty(cam_columns)),
            ("Ping_IP", ping_columns, ping_sorted or _empty(ping_columns)),
            ("Theo_dai", BY_RANGE_COLUMNS, by or _empty(BY_RANGE_COLUMNS)),
            ("Theo_hang", BY_BRAND_COLUMNS, brand_rows or _empty(BY_BRAND_COLUMNS)),
            ("Thong_tin", INFO_COLUMNS, info)]


def default_summary_name(now=None):
    return "QuetCamera_TongHop_" + (now or dt.datetime.now()).strftime("%Y%m%d_%H%M") + ".xlsx"
