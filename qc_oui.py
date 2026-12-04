# -*- coding: utf-8 -*-
"""Tra hãng theo MAC từ dữ liệu IEEE (MA-L 24 bit, MA-M 28 bit, MA-S 36 bit) – khớp tiền tố dài nhất.
Dữ liệu: data/oui_db.txt.gz đi kèm exe; bản tải mới hơn (menu "Cập nhật dữ liệu hãng MAC") nằm ở
%APPDATA%\\QuetCamera\\oui_db.txt.gz – app dùng bản nào mới hơn.
Định dạng file: dòng đầu '# date=YYYY-MM-DD source=...', mỗi dòng sau 'TIỀN_TỐ_HEX<TAB>SỐ_BIT<TAB>Tên tổ chức'."""
import csv
import datetime as dt
import gzip
import hashlib
import io
import json
import os
import re
import sys
import threading
import urllib.request

IEEE_SOURCES = [("MA-L", 24, "https://standards-oui.ieee.org/oui/oui.csv"),
                ("MA-M", 28, "https://standards-oui.ieee.org/oui28/mam.csv"),
                ("MA-S", 36, "https://standards-oui.ieee.org/oui36/oui36.csv")]
WIRESHARK_MANUF = "https://www.wireshark.org/download/automated/data/manuf"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/120.0 Safari/537.36")
DB_NAME = "oui_db.txt.gz"


# ---------------------------------------------------------------- MAC
def norm(mac):
    """'aabb.ccdd.eeff' | 'aa-bb-…' | 'aa:bb:…' -> 'AABBCCDDEEFF' (12 hex) hoặc '' nếu không hợp lệ."""
    h = re.sub(r"[^0-9a-fA-F]", "", mac or "").upper()
    return h if len(h) == 12 else ""


def pretty(mac):
    h = norm(mac)
    return ":".join(h[i:i + 2] for i in range(0, 12, 2)) if h else (mac or "")


def mac_kind(mac):
    """'normal' | 'random' (quản trị cục bộ / MAC riêng tư) | 'multicast' | 'invalid'."""
    h = norm(mac)
    if not h or h in ("000000000000", "FFFFFFFFFFFF"):
        return "invalid"
    b0 = int(h[:2], 16)
    if b0 & 0x01:
        return "multicast"
    if b0 & 0x02:
        return "random"
    return "normal"


KIND_LABEL = {"random": "MAC ngẫu nhiên / quản trị cục bộ", "multicast": "Multicast (không phải thiết bị)",
              "invalid": "MAC không hợp lệ"}


# ---------------------------------------------------------------- tải + gộp dữ liệu
def _get(url, timeout=60):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/csv,text/plain,*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def parse_ieee_csv(data, bits):
    """CSV IEEE: Registry,Assignment,Organization Name,Organization Address -> [(tiền_tố, bits, tên)]."""
    out = []
    rd = csv.reader(io.StringIO(data.decode("utf-8", errors="replace")))
    next(rd, None)
    want = bits // 4
    for row in rd:
        if len(row) < 3:
            continue
        pre = re.sub(r"[^0-9A-Fa-f]", "", row[1]).upper()
        name = " ".join(row[2].split())
        if len(pre) == want and name:
            out.append((pre, bits, name))
    return out


def parse_wireshark_manuf(data):
    """File manuf của Wireshark: 'AA:BB:CC<tab>Ngắn<tab>Đầy đủ' hoặc 'AA:BB:CC:D0:00:00/28 ...'."""
    out = []
    for line in data.decode("utf-8", errors="replace").splitlines():
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        m = re.match(r"([0-9A-Fa-f:.-]+)(?:/(\d+))?$", parts[0].strip())
        if not m:
            continue
        hexs = re.sub(r"[^0-9A-Fa-f]", "", m.group(1)).upper()
        bits = int(m.group(2) or len(hexs) * 4)
        if bits not in (24, 28, 36):
            continue
        name = (parts[2] if len(parts) > 2 and parts[2].strip() else parts[1]).strip()
        out.append((hexs[:bits // 4], bits, " ".join(name.split())))
    return out


def download_entries(log=print):
    """Tải 3 file IEEE; IEEE chặn thì dùng file manuf của Wireshark. Trả về (entries, nguồn)."""
    entries, used = [], []
    try:
        for reg, bits, url in IEEE_SOURCES:
            e = parse_ieee_csv(_get(url), bits)
            if not e:
                raise ValueError(f"{reg}: không đọc được dòng nào")
            entries += e
            used.append(f"IEEE {reg} ({len(e)})")
            log(f"{reg}: {len(e)} dòng")
        return entries, "; ".join(used)
    except Exception as ex:
        log(f"IEEE lỗi ({ex}) – dùng Wireshark manuf")
    e = parse_wireshark_manuf(_get(WIRESHARK_MANUF))
    if not e:
        raise RuntimeError("Không tải được dữ liệu hãng MAC từ IEEE lẫn Wireshark")
    return e, f"Wireshark manuf ({len(e)})"


def write_db(path, entries, source, date=None):
    """Ghi oui_db.txt.gz (sắp xếp, không trùng) + trả về meta."""
    date = date or dt.date.today().isoformat()
    seen, rows = set(), []
    for pre, bits, name in sorted(entries):
        if (pre, bits) in seen:
            continue
        seen.add((pre, bits))
        rows.append(f"{pre}\t{bits}\t{name}")
    text = f"# date={date} source={source}\n" + "\n".join(rows) + "\n"
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with gzip.open(tmp, "wt", encoding="utf-8", compresslevel=9) as f:
        f.write(text)
    os.replace(tmp, path)
    counts = {b: sum(1 for r in rows if f"\t{b}\t" in r) for b in (24, 28, 36)}
    return {"date": date, "source": source, "rows": len(rows), "by_bits": counts,
            "sha256": hashlib.sha256(open(path, "rb").read()).hexdigest()}


# ---------------------------------------------------------------- nạp + tra
def bundled_path():
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base, "data", DB_NAME)


def user_path():
    from qc_store import app_dir
    return os.path.join(app_dir(), DB_NAME)


def read_date(path):
    try:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            m = re.search(r"date=(\d{4}-\d{2}-\d{2})", f.readline())
            return m.group(1) if m else ""
    except Exception:
        return ""


class OuiDB:
    def __init__(self, path=None, entries=None):
        self.tables = {24: {}, 28: {}, 36: {}}
        self.date, self.source, self.path = "", "", path
        if entries is not None:
            for pre, bits, name in entries:
                self.tables[bits][pre] = name
        elif path:
            self._load(path)

    def _load(self, path):
        with gzip.open(path, "rt", encoding="utf-8") as f:
            head = f.readline()
            m = re.search(r"date=(\S+)\s+source=(.*)", head)
            if m:
                self.date, self.source = m.group(1), m.group(2).strip()
            for line in f:
                p = line.rstrip("\n").split("\t", 2)
                if len(p) == 3 and p[1] in ("24", "28", "36"):
                    self.tables[int(p[1])][p[0]] = p[2]

    def __len__(self):
        return sum(len(t) for t in self.tables.values())

    def lookup(self, mac):
        """{"org", "prefix" (AA:BB:CC[:D…]), "bits"} – khớp tiền tố dài nhất (36 -> 28 -> 24 bit); None nếu không thấy."""
        h = norm(mac)
        if not h:
            return None
        for bits in (36, 28, 24):
            pre = h[:bits // 4]
            org = self.tables[bits].get(pre)
            if org:
                shown = ":".join(pre[i:i + 2] for i in range(0, len(pre), 2))
                return {"org": org, "prefix": shown, "bits": bits}
        return None


_db, _lock = None, threading.Lock()


def db():
    """Nạp một lần: bản trong exe hoặc bản tải về, bản nào mới hơn."""
    global _db
    with _lock:
        if _db is None:
            cands = [p for p in (bundled_path(), user_path()) if os.path.exists(p)]
            cands.sort(key=read_date)
            _db = OuiDB(cands[-1]) if cands else OuiDB(entries=[])
        return _db


def reload():
    global _db
    with _lock:
        _db = None
    return db()


def lookup(mac):
    return db().lookup(mac)


def update_user_db(log=lambda s: None):
    """Menu "Cập nhật dữ liệu hãng MAC": tải lại vào %APPDATA%\\QuetCamera\\oui_db.txt.gz. Lỗi thì giữ bản cũ."""
    entries, source = download_entries(log)
    meta = write_db(user_path(), entries, source)
    reload()
    return meta


def save_meta(path, meta):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=1)


# ---------------------------------------------------------------- bảng ARP/MAC dán từ switch
_IP = re.compile(r"\b((?:25[0-5]|2[0-4]\d|1?\d?\d)(?:\.(?:25[0-5]|2[0-4]\d|1?\d?\d)){3})\b")
_MAC = re.compile(r"(?<![0-9A-Fa-f])((?:[0-9A-Fa-f]{4}\.){2}[0-9A-Fa-f]{4}|(?:[0-9A-Fa-f]{2}[:-]){5}[0-9A-Fa-f]{2}"
                  r"|[0-9A-Fa-f]{12})(?![0-9A-Fa-f])")


def parse_arp_text(text):
    """Kết quả 'show arp' / 'show ip arp' (Cisco, Hirschmann MTS, DrayTek), Windows 'arp -a', hoặc CSV có cột IP và MAC.
    MAC viết aabb.ccdd.eeff | aa-bb-… | aa:bb:… | aabbccddeeff đều nhận.
    Trả về ({ip: 'AA:BB:CC:DD:EE:FF'}, số_dòng_bỏ_qua). Dòng trống / dòng tiêu đề không có số không tính là bỏ qua.
    Bỏ MAC broadcast/multicast/toàn 0 (ARP chưa hoàn tất)."""
    pairs, skipped = {}, 0
    for line in (text or "").splitlines():
        s = line.strip()
        if not s:
            continue
        ip, mac = _IP.search(s), _MAC.search(s)
        if ip and mac and mac_kind(mac.group(1)) in ("normal", "random"):
            pairs.setdefault(ip.group(1), pretty(mac.group(1)))
        elif re.search(r"\d", s):
            skipped += 1
    return pairs, skipped
