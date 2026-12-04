# -*- coding: utf-8 -*-
"""Tên hãng gọn + nhóm thiết bị theo TÊN tổ chức IEEE (regex, không theo tiền tố MAC), và đoán loại thiết bị.
Bảng dễ sửa: thêm dòng (tên gọn, nhóm, regex). Test kiểm mỗi regex khớp ít nhất một tổ chức trong dữ liệu IEEE."""
import re

G_CAMERA = "Camera/đầu ghi"
G_ACCESS = "Kiểm soát vào ra / liên lạc"
G_NET = "Mạng"
G_SERVER = "Máy chủ / lưu trữ"
G_VM = "Máy ảo"
G_PRINTER = "Máy in"
G_AV = "AV / hội nghị"
G_PC = "PC / điện thoại / module"

# (tên gọn, nhóm, regex trên tên tổ chức IEEE – không phân biệt hoa thường).
# Không có trong IEEE (đã kiểm 04/12/2026): Pelco, Xiongmai, Aruba (MAC đăng ký dưới tên HPE), QEMU/KVM
# (dùng MAC quản trị cục bộ 52:54:00 -> hiện "MAC ngẫu nhiên"). Imou đăng ký dưới tên Hangzhou Huacheng Network.
BRANDS = [
    # --- camera / đầu ghi ---
    ("Hikvision", G_CAMERA, r"hikvision"),
    ("Dahua", G_CAMERA, r"dahua"),
    ("Uniview", G_CAMERA, r"uniview"),
    ("Honeywell", G_CAMERA, r"honeywell"),
    ("Vivotek", G_CAMERA, r"vivotek"),
    ("Axis", G_CAMERA, r"axis communications"),
    ("Hanwha Vision", G_CAMERA, r"hanwha|samsung techwin"),
    ("Bosch", G_CAMERA, r"bosch security|robert bosch"),
    ("Avigilon", G_CAMERA, r"avigilon"),
    ("i-PRO", G_CAMERA, r"\bi-pro co"),
    ("Sony", G_CAMERA, r"\bsony\b"),
    ("Milesight", G_CAMERA, r"milesight"),
    ("Tiandy", G_CAMERA, r"tiandy"),
    ("Ezviz", G_CAMERA, r"ezviz"),
    ("Imou (Huacheng/Dahua)", G_CAMERA, r"huacheng network"),
    ("KBVision", G_CAMERA, r"kbvision|kb vision"),
    ("Avonic", G_CAMERA, r"avonic"),
    ("Scati", G_CAMERA, r"scati"),
    ("Comelit", G_CAMERA, r"comelit"),
    ("Mobotix", G_CAMERA, r"mobotix"),
    ("GeoVision", G_CAMERA, r"geovision"),
    # --- kiểm soát vào ra / chấm công / liên lạc nội bộ ---
    ("ZKTeco", G_ACCESS, r"zkteco|zk technology"),
    ("Suprema", G_ACCESS, r"suprema"),
    ("HID", G_ACCESS, r"\bhid global|\bhid corporation"),
    ("Akuvox", G_ACCESS, r"akuvox"),
    ("Fanvil", G_ACCESS, r"fanvil"),
    ("Yealink", G_ACCESS, r"yealink"),
    ("Grandstream", G_ACCESS, r"grandstream"),
    # --- mạng ---
    ("Cisco", G_NET, r"\bcisco\b"),
    ("Hirschmann", G_NET, r"hirschmann|belden"),
    ("Allied Telesis", G_NET, r"allied telesis"),
    ("Ruijie", G_NET, r"\bruijie\b"),
    ("DrayTek", G_NET, r"draytek"),
    ("TP-Link", G_NET, r"tp-link|tp link"),
    ("Ubiquiti", G_NET, r"ubiquiti"),
    ("MikroTik", G_NET, r"mikrotik|routerboard"),
    ("Juniper", G_NET, r"juniper"),
    ("Fortinet", G_NET, r"fortinet"),
    ("Huawei", G_NET, r"huawei"),
    ("ZTE", G_NET, r"\bzte\b"),
    ("Netgear", G_NET, r"netgear"),
    ("D-Link", G_NET, r"d-link"),
    ("Linksys", G_NET, r"linksys"),
    ("Tenda", G_NET, r"tenda"),
    ("Moxa", G_NET, r"\bmoxa\b"),
    ("Planet", G_NET, r"planet technology"),
    # --- máy chủ / lưu trữ / máy ảo ---
    ("Synology", G_SERVER, r"synology"),
    ("QNAP", G_SERVER, r"\bqnap"),
    ("Dell", G_SERVER, r"\bdell\b"),
    ("HP / HPE", G_SERVER, r"hewlett|\bhp inc"),
    ("Lenovo", G_SERVER, r"lenovo"),
    ("Supermicro", G_SERVER, r"super micro|supermicro"),
    ("VMware", G_VM, r"vmware"),
    ("Proxmox", G_VM, r"proxmox"),
    ("Nutanix", G_VM, r"nutanix"),
    ("VirtualBox", G_VM, r"pcs systemtechnik|oracle"),
    ("Hyper-V", G_VM, r"microsoft"),
    # --- máy in ---
    ("Canon", G_PRINTER, r"\bcanon\b"),
    ("Epson", G_PRINTER, r"seiko epson|\bepson\b"),
    ("Brother", G_PRINTER, r"brother industries"),
    ("Ricoh", G_PRINTER, r"ricoh"),
    ("Kyocera", G_PRINTER, r"kyocera"),
    ("Xerox / Fujifilm", G_PRINTER, r"xerox|fujifilm business|fuji xerox"),
    # --- AV / hội nghị ---
    ("AMX / Harman", G_AV, r"harman"),
    ("Crestron", G_AV, r"crestron"),
    ("Extron", G_AV, r"extron electronics"),
    ("Biamp", G_AV, r"biamp"),
    ("Shure", G_AV, r"\bshure\b"),
    ("Bose", G_AV, r"\bbose\b"),
    ("Yamaha", G_AV, r"yamaha corporation"),
    ("Poly", G_AV, r"polycom|\bpoly\b|plantronics"),
    ("Logitech", G_AV, r"logitech"),
    ("Panasonic", G_AV, r"panasonic"),
    ("Kramer", G_AV, r"\bkramer\b"),
    # --- PC / điện thoại / module ---
    ("Intel", G_PC, r"\bintel\b"),
    ("Realtek", G_PC, r"realtek"),
    ("Apple", G_PC, r"\bapple\b"),
    ("Samsung", G_PC, r"samsung electronics|samsung electro"),
    ("Xiaomi", G_PC, r"xiaomi"),
    ("Oppo", G_PC, r"\boppo\b|guangdong oppo"),
    ("Vivo", G_PC, r"vivo mobile"),
    ("Espressif", G_PC, r"espressif"),
    ("Raspberry Pi", G_PC, r"raspberry"),
    ("ASUS", G_PC, r"asustek"),
    ("Gigabyte", G_PC, r"giga-byte"),
    ("Shuttle", G_PC, r"\bshuttle\b"),
    ("MSI", G_PC, r"micro-star"),
]
_COMPILED = [(n, g, re.compile(rx, re.I)) for n, g, rx in BRANDS]

# hãng mạng -> loại thiết bị hay gặp
NET_KIND = {"DrayTek": "Router", "MikroTik": "Router", "Fortinet": "Router", "Ubiquiti": "Access point",
            "Hirschmann": "Switch", "Allied Telesis": "Switch", "Moxa": "Switch",
            "Planet": "Switch", "Cisco": "Switch", "Ruijie": "Switch", "Juniper": "Switch"}

_SUFFIX = re.compile(r"[,.]?\s*\b(co|corp|corporation|inc|incorporated|ltd|limited|llc|l\.l\.c|gmbh|ag|s\.?a|s\.?p\.?a|"
                     r"b\.?v|bv|plc|pte|pty|oy|ab|kg|k\.k|srl|sas|company|technology|technologies|tech|electronics|"
                     r"electronic|digital|network|networks|communication|communications|systems|system|international|"
                     r"intl|group|holdings?|industrial|industries|manufacturing|trading|science|sci|development)\b\.?",
                     re.I)


def short_org(org):
    """Rút gọn tên pháp nhân IEEE: bỏ Co., Ltd, Inc., Technology…; bỏ địa danh đầu 'Hangzhou …', 'Shenzhen …'."""
    s = re.sub(r"\(.*?\)", " ", org or "")
    s = re.sub(r"^(zhejiang|hangzhou|shenzhen|guangzhou|guangdong|beijing|shanghai|xiamen|fujian|jiangsu|"
               r"suzhou|ningbo|chengdu|wuhan|dongguan|qingdao|tianjin|taiwan)\s+", "", s.strip(), flags=re.I)
    prev = None
    while prev != s:
        prev = s
        s = _SUFFIX.sub("", s).strip(" ,.-&")
    s = " ".join(s.split())
    return s or (org or "").strip()


def brand_of(org):
    """Tên tổ chức IEEE -> (tên gọn, nhóm). Không có trong bảng -> (short_org, "")."""
    if not org:
        return "", ""
    for name, group, rx in _COMPILED:
        if rx.search(org):
            return name, group
    return short_org(org), ""


def mac_brand(mac, lookup=None):
    """MAC -> {"brand", "group", "org", "prefix", "kind"}."""
    import qc_oui
    kind = qc_oui.mac_kind(mac)
    out = {"brand": "", "group": "", "org": "", "prefix": "", "kind": kind}
    if kind != "normal":
        out["brand"] = qc_oui.KIND_LABEL.get(kind, "") if kind != "invalid" or qc_oui.norm(mac) else ""
        return out
    hit = (lookup or qc_oui.lookup)(mac)
    if hit:
        out["brand"], out["group"] = brand_of(hit["org"])
        out.update(org=hit["org"], prefix=hit["prefix"])
    return out


# ---------------------------------------------------------------- đoán loại thiết bị
CAM_PORTS = {554, 37777, 8000, 34567}
PRINTER_PORTS = {9100, 631, 515}
WIN_PORTS = {3389, 445, 135}
NET_PORTS = {22, 23, 80, 443}
SCAN_PORTS = [22, 23, 80, 135, 443, 445, 515, 554, 631, 3389, 5000, 5001, 8000, 8080, 9100, 34567, 37777]
GROUP_KIND = {G_CAMERA: "Camera", G_ACCESS: "Kiểm soát vào ra", G_NET: "Switch", G_SERVER: "Máy chủ",
              G_VM: "Máy chủ", G_PRINTER: "Máy in", G_AV: "Thiết bị AV", G_PC: "PC"}
NVR_HINT = re.compile(r"\b(nvr|dvr|xvr|hvr|nvs)\b|^(hen|hrn|hrg|ds-[0-9]*n|ds-7|ds-9|nvr)", re.I)


def guess_device(mac_info=None, onvif=None, ports=None, hostname=""):
    """mac_info: kết quả mac_brand; onvif: {"ok", "maker", "model", "sources"}; ports: cổng mở; hostname.
    -> (Loại, Tin cậy, Căn cứ)."""
    mi = mac_info or {}
    ports = set(ports or [])
    brand, group = mi.get("brand", ""), mi.get("group", "")
    why = [f"MAC {brand}"] if brand and mi.get("kind") == "normal" else []
    pstr = lambda ps: "cổng " + ",".join(str(p) for p in sorted(ps))   # noqa: E731
    on = onvif or {}
    if on.get("maker") and brand and mi.get("kind") == "normal":
        omaker = on["maker"].strip()
        if omaker and brand.split()[0].lower() not in omaker.lower() and omaker.split()[0].lower() not in brand.lower():
            why = [f"MAC: {brand} · ONVIF: {omaker}"]
    if on.get("ok") and not (on.get("maker") or on.get("model")) and group != G_CAMERA:
        # trả lời ONVIF nhưng không cho biết hãng/model (gặp ở thiết bị không phải camera): không khẳng định camera
        why.append("ONVIF không có hãng/model")
        return "Thiết bị ONVIF (không rõ)", "Trung bình", " + ".join(why)
    if on.get("ok"):
        model = f"{on.get('maker', '')} {on.get('model', '')}"
        nvr = bool(NVR_HINT.search(on.get("model", "") or "")) or (on.get("sources") or 1) > 1 or "nvr" in model.lower()
        why.append("ONVIF")
        cp = ports & CAM_PORTS
        if cp:
            why.append(pstr(cp))
        return ("Đầu ghi" if nvr else "Camera"), "Cao", " + ".join(why)
    if mi.get("kind") == "random":
        return "Điện thoại/Laptop (MAC riêng tư)", "Thấp", "MAC ngẫu nhiên"
    hn = (hostname or "").lower()
    if ports & PRINTER_PORTS:
        return "Máy in", "Cao" if group == G_PRINTER else "Trung bình", " + ".join(why + [pstr(ports & PRINTER_PORTS)])
    if brand == "Synology" and ports & {5000, 5001} or brand == "QNAP" and 8080 in ports:
        return "NAS", "Cao", " + ".join(why + [pstr(ports & {5000, 5001, 8080})])
    if group == G_CAMERA:
        cp = ports & CAM_PORTS
        nvr = bool(NVR_HINT.search(hn))
        if cp:
            return ("Đầu ghi" if nvr else "Camera/Đầu ghi"), "Trung bình", " + ".join(why + [pstr(cp)])
        return "Camera/Đầu ghi", "Thấp", " + ".join(why) or "hãng camera"
    if group == G_ACCESS:
        return "Kiểm soát vào ra / IP phone", "Thấp" if not ports else "Trung bình", " + ".join(why) or "hãng KSVR"
    if group == G_NET:
        np_ = ports & NET_PORTS
        kind = NET_KIND.get(brand, "Thiết bị mạng")
        return kind, "Trung bình" if np_ else "Thấp", " + ".join(why + ([pstr(np_)] if np_ else []))
    if ports & WIN_PORTS:
        return ("Máy chủ" if group in (G_SERVER, G_VM) else "PC"), "Trung bình", " + ".join(why + [pstr(ports & WIN_PORTS)])
    if group == G_VM:
        return "Máy ảo", "Trung bình", " + ".join(why)
    if group == G_SERVER:
        return "Máy chủ / PC", "Thấp", " + ".join(why)
    if group == G_PRINTER:
        return "Máy in", "Thấp", " + ".join(why)
    if group == G_AV:
        return "Thiết bị AV", "Thấp", " + ".join(why)
    if group == G_PC:
        if brand in ("Apple", "Samsung", "Xiaomi", "Oppo", "Vivo"):
            return "Điện thoại / PC", "Thấp", " + ".join(why)
        if brand in ("Espressif", "Raspberry Pi"):
            return "IoT", "Thấp", " + ".join(why)
        return "PC", "Thấp", " + ".join(why)
    if hn:
        return "PC", "Thấp", f"tên máy {hostname}"
    return "Không rõ", "Thấp", " + ".join(why) or "không có MAC"


# ---------------------------------------------------------------- gắn cột hãng/loại cho một dòng kết quả
MAC_COLUMNS = ["Hãng (MAC)", "Loại (đoán)", "Tin cậy", "Căn cứ", "Nguồn MAC"]


def annotate(row, lookup=None):
    """Thêm Hãng (MAC), Loại (đoán), Tin cậy, Căn cứ vào một dòng (tab Quét hoặc Ping). Dùng:
    MAC, Trạng thái (OK = ONVIF đăng nhập được), Hãng/Model (ONVIF), _ports (cổng mở nếu có dò), Tên máy."""
    mac = row.get("MAC", "")
    info = mac_brand(mac, lookup) if mac else {"brand": "", "group": "", "kind": "invalid"}
    st = str(row.get("Trạng thái", ""))
    onvif = None
    if st.startswith("OK") or row.get("Hãng"):
        onvif = {"ok": st.startswith("OK"), "maker": row.get("Hãng", ""), "model": row.get("Model", "")}
    ports = row.get("_ports") or []
    kind, conf, why = guess_device(info, onvif, ports, row.get("Tên máy", ""))
    row["Hãng (MAC)"] = info.get("brand", "")
    row["_mac_org"], row["_mac_prefix"] = info.get("org", ""), info.get("prefix", "")
    row["Loại (đoán)"], row["Tin cậy"], row["Căn cứ"] = kind, conf, why
    if mac and not row.get("Nguồn MAC"):
        row["Nguồn MAC"] = "ARP máy"
    return row


def by_brand_rows(cam_rows, ping_rows, rmap=None):
    """Sheet Theo_hang: Dải × Hãng (MAC) -> số thiết bị, số online, số camera ONVIF OK."""
    rmap = rmap or {}
    cam = {r["IP"]: r for r in cam_rows}
    ping = {r["IP"]: r for r in ping_rows}
    agg = {}
    for ip in set(cam) | set(ping):
        c, p = cam.get(ip, {}), ping.get(ip, {})
        if p and p.get("Trạng thái") != "Online" and not c:
            continue                                   # IP không có thiết bị
        dai = c.get("Dải") or p.get("Dải") or rmap.get(ip, "")
        brand = c.get("Hãng (MAC)") or p.get("Hãng (MAC)") or "(không có MAC / không rõ)"
        a = agg.setdefault((dai, brand), {"Dải": dai, "Hãng (MAC)": brand, "Số thiết bị": 0, "Online (ping)": 0,
                                          "Camera ONVIF OK": 0})
        a["Số thiết bị"] += 1
        a["Online (ping)"] += 1 if p.get("Trạng thái") == "Online" else 0
        a["Camera ONVIF OK"] += 1 if str(c.get("Trạng thái", "")).startswith("OK") else 0
    return sorted(agg.values(), key=lambda r: (r["Dải"], -r["Số thiết bị"], r["Hãng (MAC)"]))
