"""L1/L2: giải mã gói tin, bộ lọc kiểu Wireshark, danh sách thiết bị, file pcap/pcapng, chế độ Nghe + Dò."""
import socket
import struct
import threading
import time

import pytest

import qc_capture as C

CAM_MAC = "BC:AD:28:11:22:33"          # Hikvision
PC_MAC = "00:11:22:33:44:55"
BCAST = "FF:FF:FF:FF:FF:FF"


def mb(mac):
    return bytes.fromhex(C.mac_hex(mac))


def eth(dst, src, et, body):
    return mb(dst) + mb(src) + struct.pack("!H", et) + body


def arp(op, sha, spa, tha, tpa):
    return struct.pack("!HHBBH", 1, 0x0800, 6, 4, op) + mb(sha) + socket.inet_aton(spa) + mb(tha) + socket.inet_aton(tpa)


def ipv4(src, dst, proto, payload):
    total = 20 + len(payload)
    return struct.pack("!BBHHHBBH4s4s", 0x45, 0, total, 1, 0, 64, proto, 0, socket.inet_aton(src),
                       socket.inet_aton(dst)) + payload


def udp(sport, dport, payload):
    return struct.pack("!HHHH", sport, dport, 8 + len(payload), 0) + payload


def tcp(sport, dport, flags, payload=b""):
    return struct.pack("!HHIIBBHHH", sport, dport, 1, 0, 5 << 4, flags, 65535, 0, 0) + payload


def dhcp(mac, host, typ=1):
    p = bytearray(240)
    p[0], p[1], p[2] = 1, 1, 6
    p[28:34] = mb(mac)
    p[236:240] = b"\x63\x82\x53\x63"
    opts = bytes([53, 1, typ, 12, len(host)]) + host.encode() + bytes([60, 8]) + b"HIKVISION"[:8] + b"\xff"
    return bytes(p) + opts


SADP_REPLY = ("<?xml version=\"1.0\" encoding=\"UTF-8\"?><ProbeMatch><Uuid>1</Uuid><Types>inquiry</Types>"
              "<DeviceType>139</DeviceType><DeviceDescription>DS-2CD2143G2-I</DeviceDescription>"
              "<DeviceSN>DS-2CD2143G2-I20230101AAWR123</DeviceSN><MAC>bc-ad-28-11-22-33</MAC>"
              "<IPv4Address>192.168.1.64</IPv4Address><SoftwareVersion>V5.7.3</SoftwareVersion>"
              "<IPv4DHCPEnabled>false</IPv4DHCPEnabled></ProbeMatch>").encode()


def frames():
    t = 1_700_000_000.0
    return [
        (t, eth(BCAST, CAM_MAC, 0x0806, arp(1, CAM_MAC, "192.168.1.64", "00:00:00:00:00:00", "192.168.1.1"))),
        (t + 1, eth(BCAST, CAM_MAC, 0x0800, ipv4("0.0.0.0", "255.255.255.255", 17, udp(68, 67, dhcp(CAM_MAC, "IPCAM-01"))))),
        (t + 2, eth("01:00:5E:7F:FF:FA", CAM_MAC, 0x0800, ipv4("192.168.1.64", "239.255.255.250", 17,
                                                                udp(37020, 37020, SADP_REPLY)))),
        (t + 3, eth(CAM_MAC, PC_MAC, 0x0800, ipv4("192.168.1.10", "192.168.1.64", 6,
                                                  tcp(50000, 554, 0x18, b"OPTIONS rtsp://192.168.1.64/ RTSP/1.0\r\n")))),
        (t + 4, eth(PC_MAC, CAM_MAC, 0x0800, ipv4("192.168.1.64", "192.168.1.10", 1, b"\x00\x00" + b"\0" * 6))),
    ]


def parsed():
    return [C.parse_frame(d, t) for t, d in frames()]


def test_parse_arp_dhcp_sadp_tcp_icmp():
    a, d, s, t, i = parsed()
    assert a["proto"] == "ARP" and a["src_ip"] == "192.168.1.64" and a["dev_mac"] == CAM_MAC and "192.168.1.1" in a["info"]
    assert d["app"] == "DHCP" and d["dev_mac"] == CAM_MAC and d["dev_name"] == "IPCAM-01" and "Discover" in d["info"]
    assert s["app"] == "SADP" and s["dev_ip"] == "192.168.1.64" and s["dev_mac"] == CAM_MAC
    assert "DS-2CD2143G2-I" in s["dev_name"] and "V5.7.3" in s["info"]
    assert t["proto"] == "TCP" and t["app"] == "RTSP" and t["dport"] == 554 and "OPTIONS" in t["info"]
    assert i["proto"] == "ICMP" and "trả lời" in i["info"]


def test_parse_garbage_does_not_raise():
    p = C.parse_frame(b"\x01\x02\x03", 0)
    assert p["proto"] == "?"
    p = C.parse_frame(eth(BCAST, CAM_MAC, 0x0800, b"\x45\x00"), 0)
    assert p["src_mac"] == CAM_MAC


@pytest.mark.parametrize("flt,expect", [
    ("", 5), ("arp", 1), ("dhcp", 1), ("sadp or onvif", 1), ("not arp", 4), ("!arp", 4),
    ("192.168.1.10", 2), ("ip==192.168.1.0/24", 4), ("ip.src==192.168.1.10", 1),
    ("bc:ad:28", 5), ("mac==00:11:22:33:44:55", 2), ("eth.src==bc-ad-28-11-22-33", 4),
    ("tcp.port==554", 1), ("udp.port==37020", 1), ("tcp && ip.dst==192.168.1.64", 1),
    ("(arp or dhcp) and bc:ad:28", 2), ("IPCAM", 1), ("DS-2CD2143", 1), ("frame.len>100", 2), ("port!=554", 4),
])
def test_filter(flt, expect):
    f = C.compile_filter(flt)
    assert sum(1 for p in parsed() if f(p)) == expect, flt


@pytest.mark.parametrize("bad", ["ip==300.1.1.1", "(arp", "arp and", "foo.bar==1", "or arp", "mac==x"])
def test_filter_errors(bad):
    with pytest.raises(ValueError):
        C.compile_filter(bad)


def test_device_book():
    b = C.DeviceBook()
    for p in parsed():
        b.add(p)
    rows = {r["MAC"]: r for r in b.rows()}
    cam = rows[CAM_MAC]
    assert "192.168.1.64" in cam["_ips"] and "DS-2CD2143G2-I" in cam["Tên / Model"]
    assert cam["Số gói"] >= 4 and "SADP" in cam["Giao thức"] and "DHCP" in cam["Giao thức"]
    assert rows[PC_MAC]["_ips"] == ["192.168.1.10"]
    assert not any(C.mac_hex(m).startswith("01") or m == BCAST for m in rows)      # không có MAC multicast/broadcast


def test_device_book_merges_ip_then_mac():
    b = C.DeviceBook()
    b.add({"src_ip": "10.0.0.5", "proto": "UDP", "app": "SSDP", "ts": 1, "dev_name": "", "dev_ip": "", "dev_mac": ""})
    b.add({"src_ip": "10.0.0.5", "src_mac": "AA:BB:CC:00:00:01", "proto": "UDP", "app": "mDNS", "ts": 2})
    rows = b.rows()
    assert len(rows) == 1 and rows[0]["MAC"] == "AA:BB:CC:00:00:01" and rows[0]["Số gói"] == 2


def test_pcap_roundtrip(tmp_path):
    pk = parsed()
    path = tmp_path / "a.pcap"
    assert C.write_pcap(str(path), pk) == 5
    back = C.read_pcap(str(path))
    assert [d for _, d, _ in back] == [d for _, d in frames()]
    assert abs(back[0][0] - frames()[0][0]) < 1e-3 and back[0][2] == 1


def test_pcapng_read(tmp_path):
    def block(t, body):
        body += b"\0" * ((4 - len(body) % 4) % 4)
        n = 12 + len(body)
        return struct.pack("<II", t, n) + body + struct.pack("<I", n)
    shb = block(0x0A0D0D0A, struct.pack("<IHHq", 0x1A2B3C4D, 1, 0, -1))
    idb = block(1, struct.pack("<HHI", 1, 0, 65535))
    data = frames()[0][1]
    ts = int(1_700_000_000.5 * 1e6)
    epb = block(6, struct.pack("<IIIII", 0, ts >> 32, ts & 0xFFFFFFFF, len(data), len(data)) + data)
    p = tmp_path / "b.pcapng"
    p.write_bytes(shb + idb + epb)
    out = C.read_pcap(str(p))
    assert len(out) == 1 and out[0][1] == data and abs(out[0][0] - 1_700_000_000.5) < 1e-3
    with pytest.raises(ValueError):
        (tmp_path / "c.pcap").write_bytes(b"x" * 30)
        C.read_pcap(str(tmp_path / "c.pcap"))


def test_probe_listener_with_fake_sadp_device():
    """Thiết bị SADP giả trên 127.0.0.1: nhận gói dò -> trả ProbeMatch về đúng cổng gửi."""
    dev = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    dev.bind(("127.0.0.1", 0))
    dev.settimeout(3)
    port = dev.getsockname()[1]
    got = []

    def serve():
        try:
            data, addr = dev.recvfrom(4096)
            if b"<Types>inquiry</Types>" in data:
                dev.sendto(SADP_REPLY, addr)
        except OSError:
            pass
    threading.Thread(target=serve, daemon=True).start()
    lis = C.ProbeListener(bind_ip="127.0.0.1", listen={}, probes=[("127.0.0.1", port, C.sadp_probe, "SADP")],
                          arp=lambda: {})
    lis.start(got.append)
    try:
        assert lis.send_probes() == ["SADP"]
        for _ in range(30):
            if got:
                break
            time.sleep(0.1)
        assert got, "không nhận được trả lời SADP"
        p = got[0]
        assert p["app"] == "SADP" and p["dev_ip"] == "192.168.1.64" and p["dev_mac"] == CAM_MAC and p["src_ip"] == "127.0.0.1"
        b = C.DeviceBook()
        b.add(p)
        assert b.rows()[0]["MAC"] == CAM_MAC
    finally:
        lis.stop()
        dev.close()


def test_probe_payloads_and_wsd_decode():
    assert b"<Types>inquiry</Types>" in C.sadp_probe()
    assert b"NetworkVideoTransmitter" in C.wsd_probe() and C.ssdp_probe().startswith(b"M-SEARCH")
    assert C.dahua_probe()[4:8] == b"DHIP"
    reply = ('<s:Envelope xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery"><s:Body><d:ProbeMatches><d:ProbeMatch>'
             '<d:Scopes>onvif://www.onvif.org/name/IPC onvif://www.onvif.org/hardware/HED2PER3</d:Scopes>'
             '<d:XAddrs>http://10.1.2.3/onvif/device_service</d:XAddrs></d:ProbeMatch></d:ProbeMatches></s:Body></s:Envelope>')
    app, info, ex = C.decode_udp(3702, 50000, reply.encode())
    assert app == "WS-Discovery" and ex["dev_ip"] == "10.1.2.3" and "HED2PER3" in ex["dev_name"]


def test_npcap_absent_is_handled():
    if C.npcap():
        pytest.skip("máy có Npcap")
    assert C.npcap_devices() == []
    with pytest.raises(OSError):
        C.NpcapCapture("x").start(lambda p: None)
