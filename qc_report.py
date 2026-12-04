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


# ---------------------------------------------------------------- nạp danh sách IP từ Excel / CSV
IP_HEADERS = {"ip", "địa chỉ ip", "dia chi ip", "ip address", "ip camera", "địa chỉ", "address"}
NAME_HEADERS = {"dải", "tên dải", "nhóm", "khu vực", "khu", "range", "group", "zone"}
_IP_LIKE = re.compile(r"^\d{1,3}(\.\d{1,3}){3}(\s*-\s*[\d.]+|/\d{1,2})?$")
_XNS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_RNS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def _col_index(ref):
    n = 0
    for ch in ref:
        if not ch.isalpha():
            break
        n = n * 26 + ord(ch.upper()) - 64
    return n - 1


def read_xlsx(path):
    """Đọc .xlsx/.xlsm không cần thư viện ngoài: [(tên_sheet, [[ô dạng chữ…]…])]."""
    import posixpath
    import zipfile
    import xml.etree.ElementTree as ET
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        shared = []
        if "xl/sharedStrings.xml" in names:
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(_XNS + "si"):
                shared.append("".join(t.text or "" for t in si.iter(_XNS + "t")))
        rels = {}
        if "xl/_rels/workbook.xml.rels" in names:
            for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels")):
                t = r.get("Target", "")
                rels[r.get("Id")] = t.lstrip("/") if t.startswith("/") else posixpath.normpath("xl/" + t)
        out = []
        for sh in ET.fromstring(z.read("xl/workbook.xml")).iter(_XNS + "sheet"):
            part = rels.get(sh.get(_RNS + "id"))
            if not part or part not in names:
                continue
            rows = []
            for row in ET.fromstring(z.read(part)).iter(_XNS + "row"):
                cells = []
                for c in row.iter(_XNS + "c"):
                    i = _col_index(c.get("r", "")) if c.get("r") else len(cells)
                    t, v = c.get("t"), c.find(_XNS + "v")
                    if t == "s" and v is not None:
                        val = shared[int(v.text)] if v.text and int(v.text) < len(shared) else ""
                    elif t == "inlineStr":
                        val = "".join(x.text or "" for x in c.iter(_XNS + "t"))
                    else:
                        val = v.text if v is not None and v.text else ""
                    cells += [""] * (i - len(cells) + 1) if i >= len(cells) else []
                    cells[i] = val
                rows.append(cells)
            out.append((sh.get("name", ""), rows))
    return out


def read_table_file(path):
    """.xlsx/.xlsm/.csv/.txt -> [(tên_sheet, rows)]. File .xls (Excel 97-2003) báo lỗi rõ ràng."""
    import csv
    import os
    ext = os.path.splitext(path)[1].lower()
    if ext == ".xls":
        raise ValueError("File .xls (Excel 97-2003) chưa đọc được: mở bằng Excel rồi lưu lại thành .xlsx")
    if ext in (".xlsx", ".xlsm"):
        return read_xlsx(path)
    with open(path, encoding="utf-8-sig", errors="replace", newline="") as fh:
        text = fh.read()
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    return [(os.path.splitext(os.path.basename(path))[0], list(csv.reader(text.splitlines(), dialect)))]


def _compress(ips):
    """['192.168.1.1', '…2', '…3', '…9'] -> ['192.168.1.1-3', '192.168.1.9'] (giữ IP liên tiếp thành dải)."""
    nums = sorted({int(ipaddress.ip_address(ip)) for ip in ips})
    out, i = [], 0
    while i < len(nums):
        j = i
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        a, b = ipaddress.ip_address(nums[i]), ipaddress.ip_address(nums[j])
        if i == j:
            out.append(str(a))
        elif str(a).rsplit(".", 1)[0] == str(b).rsplit(".", 1)[0]:
            out.append(f"{a}-{str(b).rsplit('.', 1)[1]}")
        else:
            out.append(f"{a}-{b}")
        i = j + 1
    return out


def ip_lines_from_tables(sheets, default_name=""):
    """Lấy IP từ bảng (nhiều sheet). Sheet có cột tiêu đề 'IP' thì chỉ đọc cột đó; không có thì nhận mọi ô
    trông như IP/dải. Cột 'Dải'/'Nhóm'/'Khu vực' (nếu có) thành tên dải, không có thì dùng default_name.
    Trả (văn_bản_cho_ô_nhập, số_IP, số_ô_bỏ_qua). IP trùng chỉ lấy lần đầu."""
    groups, order, seen, skipped = {}, [], set(), 0
    plan = []
    for _sheet, rows in sheets:
        ip_col = name_col = None
        start = 0
        for ri, row in enumerate(rows[:20]):                        # tìm hàng tiêu đề trong 20 hàng đầu
            low = [str(c).strip().lower() for c in row]
            if any(c in IP_HEADERS for c in low):
                ip_col = next(i for i, c in enumerate(low) if c in IP_HEADERS)
                name_col = next((i for i, c in enumerate(low) if c in NAME_HEADERS), None)
                start = ri + 1
                break
        plan.append((rows, ip_col, name_col, start))
    if any(p[1] is not None for p in plan):
        # Có sheet mang cột 'IP' (vd file app xuất): bỏ sheet không có cột IP (thống kê theo dải/hãng…),
        # tránh nạp nhầm cả dải từ ô "Dải".
        plan = [p for p in plan if p[1] is not None]
    for rows, ip_col, name_col, start in plan:
        for row in rows[start:]:
            cells = [row[ip_col]] if ip_col is not None and ip_col < len(row) else ([] if ip_col is not None else row)
            name = ""
            if name_col is not None and name_col < len(row):
                name = str(row[name_col]).replace("#", " ").strip()
            for cell in cells:
                s = str(cell).strip()
                if not s:
                    continue
                if not _IP_LIKE.match(s):
                    if ip_col is not None:
                        skipped += 1                                 # ô trong cột IP nhưng không phải IP
                    continue
                try:
                    ips = _expand(re.sub(r"\s+", "", s))
                except ValueError:
                    skipped += 1
                    continue
                key = name or default_name
                if key not in groups:
                    groups[key] = []
                    order.append(key)
                for ip in ips:
                    if ip not in seen:
                        seen.add(ip)
                        groups[key].append(ip)
    lines = []
    for key in order:
        for part in _compress(groups[key]):
            lines.append(f"{part}  # {key}" if key else part)
    return "\n".join(lines), len(seen), skipped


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
