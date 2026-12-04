"""L1: dữ liệu hãng MAC (IEEE), khớp tiền tố dài nhất, loại MAC, tên gọn, đoán loại thiết bị, dán bảng ARP.
MAC trong test là MAC mẫu/giả (tiền tố lấy từ chính dữ liệu IEEE khi cần), không phải MAC thật của công ty."""
import random
import re
import time

import pytest

import qc_brands as B
import qc_oui as O


def test_longest_prefix_wins():
    db = O.OuiDB(entries=[("ABCDEF", 24, "Hãng 24 bit"), ("ABCDEF1", 28, "Hãng 28 bit"),
                          ("ABCDEF123", 36, "Hãng 36 bit")])
    assert db.lookup("AB:CD:EF:12:34:56") == {"org": "Hãng 36 bit", "prefix": "AB:CD:EF:12:3", "bits": 36}
    assert db.lookup("abcd.ef1f.0000")["bits"] == 28
    assert db.lookup("AB-CD-EF-00-00-00")["org"] == "Hãng 24 bit"
    assert db.lookup("00:00:00:00:00:01") is None and db.lookup("xx") is None


def test_mac_kind_and_norm():
    assert O.mac_kind("02:11:22:33:44:55") == "random"           # bit quản trị cục bộ
    assert O.mac_kind("DA:A1:19:00:00:01") == "random"
    assert O.mac_kind("01:00:5E:00:00:FB") == "multicast"
    assert O.mac_kind("00:00:00:00:00:00") == "invalid" and O.mac_kind("FF:FF:FF:FF:FF:FF") == "invalid"
    assert O.mac_kind("bad") == "invalid"
    assert O.mac_kind("00:1A:07:00:00:01") == "normal"
    for m in ("001a.0700.0001", "00-1A-07-00-00-01", "00:1a:07:00:00:01", "001A07000001"):
        assert O.pretty(m) == "00:1A:07:00:00:01"


def test_short_org():
    assert B.short_org("Hangzhou Hikvision Digital Technology Co.,Ltd.") == "Hikvision"
    assert B.short_org("Zhejiang Uniview Technologies Co., Ltd.") == "Uniview"
    assert B.short_org("Hirschmann Automation and Control GmbH") == "Hirschmann Automation and Control"
    assert B.short_org("Super Micro Computer, Inc.") == "Super Micro Computer"
    assert B.short_org("") == ""


def mi(brand, group, kind="normal"):
    return {"brand": brand, "group": group, "kind": kind}


@pytest.mark.parametrize("args,expect", [
    ((mi("Vivotek", B.G_CAMERA), {"ok": True, "maker": "VIVOTEK", "model": "FD9383-HV"}, [554, 80]), ("Camera", "Cao")),
    ((mi("Honeywell", B.G_CAMERA), {"ok": True, "maker": "Honeywell", "model": "HEN08103L"}, []), ("Đầu ghi", "Cao")),
    ((mi("Hikvision", B.G_CAMERA), None, [554, 80]), ("Camera/Đầu ghi", "Trung bình")),
    ((mi("Hikvision", B.G_CAMERA), None, []), ("Camera/Đầu ghi", "Thấp")),
    ((mi("Brother", B.G_PRINTER), None, [9100, 80]), ("Máy in", "Cao")),
    ((mi("Intel", B.G_PC), None, [3389, 445]), ("PC", "Trung bình")),
    ((mi("MAC ngẫu nhiên / quản trị cục bộ", "", "random"), None, []), ("Điện thoại/Laptop (MAC riêng tư)", "Thấp")),
    ((mi("Synology", B.G_SERVER), None, [5000]), ("NAS", "Cao")),
    ((mi("DrayTek", B.G_NET), None, [443]), ("Router", "Trung bình")),
    ((mi("Hirschmann", B.G_NET), None, [22]), ("Switch", "Trung bình")),
    ((mi("", ""), None, []), ("Không rõ", "Thấp")),
])
def test_guess_device(args, expect):
    kind, conf, why = B.guess_device(*args)
    assert (kind, conf) == expect, why


def test_guess_onvif_differs_from_mac_brand():
    kind, conf, why = B.guess_device(mi("Dahua", B.G_CAMERA), {"ok": True, "maker": "Honeywell", "model": "HED2PER3"},
                                     [554])
    assert kind == "Camera" and conf == "Cao" and why.startswith("MAC: Dahua · ONVIF: Honeywell")
    kind, conf, why = B.guess_device(mi("Vivotek", B.G_CAMERA), None, [554, 80])
    assert why == "MAC Vivotek + cổng 554"


ARP_CISCO = """Protocol  Address          Age (min)  Hardware Addr   Type   Interface
Internet  10.20.1.11              5   001a.0700.0001  ARPA   Vlan10
Internet  10.20.1.1               -   aabb.cc00.0100  ARPA   Vlan10
Internet  10.20.1.99              0   Incomplete      ARPA
"""
ARP_MTS = """IP Address        MAC Address         VLAN  Port   Type
10.20.3.16        00:1A:07:00:00:02   30    Gi0/4  dynamic
rác không có số
"""
ARP_DRAYTEK = "Index IP Address      MAC Address       HOST ID\n 1   10.20.5.26     00-1A-07-00-00-03  PC-HAI\n"
ARP_WIN = """Interface: 10.20.1.100 --- 0x5
  Internet Address      Physical Address      Type
  10.20.1.12            00-1a-07-00-00-04     dynamic
  10.20.1.255           ff-ff-ff-ff-ff-ff     static
  224.0.0.22            01-00-5e-00-00-16     static
"""
ARP_CSV = "IP,MAC,Tên\n10.20.1.13,001A07000005,C3\n10.20.1.14,khong-co-mac,C4\n"


def test_parse_arp_text_formats():
    pairs, skipped = O.parse_arp_text(ARP_CISCO + ARP_MTS + ARP_DRAYTEK + ARP_WIN + ARP_CSV)
    assert pairs["10.20.1.11"] == "00:1A:07:00:00:01" and pairs["10.20.1.1"] == "AA:BB:CC:00:01:00"
    assert pairs["10.20.3.16"] == "00:1A:07:00:00:02" and pairs["10.20.5.26"] == "00:1A:07:00:00:03"
    assert pairs["10.20.1.12"] == "00:1A:07:00:00:04" and pairs["10.20.1.13"] == "00:1A:07:00:00:05"
    assert "10.20.1.99" not in pairs and "10.20.1.255" not in pairs and "224.0.0.22" not in pairs
    assert "10.20.1.14" not in pairs and "10.20.1.100" not in pairs
    assert skipped == 5        # Incomplete, dòng Interface, broadcast, multicast, CSV không MAC (dòng chữ không số: không tính)


# ---------------------------------------------------------------- dữ liệu thật (IEEE) đi kèm repo
def test_real_db_size_and_bits():
    db = O.OuiDB(O.bundled_path())
    assert len(db) > 30000 and all(len(db.tables[b]) > 1000 for b in (24, 28, 36))
    assert re.match(r"\d{4}-\d{2}-\d{2}$", db.date)


def test_every_brand_regex_matches_ieee():
    db = O.OuiDB(O.bundled_path())
    orgs = {n for t in db.tables.values() for n in t.values()}
    bad = [name for name, _, rx in B.BRANDS if not any(re.search(rx, o, re.I) for o in orgs)]
    assert not bad, f"regex không khớp tổ chức nào trong IEEE: {bad}"


def test_real_db_lookup_and_speed():
    db = O.OuiDB(O.bundled_path())
    pre, org = next(iter(db.tables[24].items()))
    mac = pre + "123456"
    assert db.lookup(mac)["prefix"] == ":".join(pre[i:i + 2] for i in range(0, 6, 2))
    pre36, org36 = next(iter(db.tables[36].items()))
    assert db.lookup(pre36 + "ABC")["bits"] == 36
    macs = ["".join(random.choice("0123456789ABCDEF") for _ in range(12)) for _ in range(10000)]
    t = time.time()
    for m in macs:
        db.lookup(m)
    assert time.time() - t < 0.5


def test_mac_brand_uses_short_name():
    db = O.OuiDB(entries=[("001A07", 24, "Hangzhou Hikvision Digital Technology Co.,Ltd."),
                          ("001A08", 24, "Some Unknown Widgets Co., Ltd.")])
    assert B.mac_brand("00:1A:07:00:00:01", db.lookup)["brand"] == "Hikvision"
    r = B.mac_brand("00:1A:08:00:00:01", db.lookup)
    assert r["brand"] == "Some Unknown Widgets" and r["group"] == ""
    assert B.mac_brand("02:00:00:00:00:01", db.lookup)["brand"] == "MAC ngẫu nhiên / quản trị cục bộ"


def test_onvif_without_maker_is_not_called_camera():
    kind, conf, why = B.guess_device(mi("", ""), {"ok": True, "maker": "", "model": ""}, [80])
    assert kind == "Thiết bị ONVIF (không rõ)" and conf == "Trung bình"
    kind, conf, _ = B.guess_device(mi("Vivotek", B.G_CAMERA), {"ok": True, "maker": "", "model": ""}, [80])
    assert kind == "Camera" and conf == "Cao"                       # MAC hãng camera + ONVIF: vẫn là camera
