# -*- coding: utf-8 -*-
"""Bắt và lọc gói tin để tìm thiết bị theo IP / MAC / tên (tab "Ping và Tìm kiếm").

Hai cách bắt:
  * Npcap (driver của Wireshark, https://npcap.com) có cài: bắt toàn bộ khung Ethernet qua wpcap.dll (ctypes) –
    thấy ARP, DHCP, LLDP, MAC của mọi thiết bị cùng mạng; lưu .pcap mở bằng Wireshark.
  * Không có Npcap: chế độ NGHE + DÒ – nghe các cổng quảng bá/multicast (SADP 37020, WS-Discovery 3702, SSDP 1900,
    mDNS 5353, Dahua 37810) và gửi gói dò để camera/đầu ghi tự khai IP, MAC, model (kể cả khác dải IP).
Mở được file .pcap / .pcapng của Wireshark để lọc lại.

Gói tin = dict: no, ts, src_mac, dst_mac, src_ip, dst_ip, proto, sport, dport, app, length, info,
dev_ip / dev_mac / dev_name (thiết bị mà gói mô tả – vd DHCP, SADP), raw (khung gốc), link (1 Ethernet, 101 IP thô, 0 không có)."""
import ctypes
import ipaddress
import os
import re
import socket
import struct
import threading
import time
import uuid

PORT_APPS = {20: "FTP", 21: "FTP", 22: "SSH", 23: "Telnet", 25: "SMTP", 53: "DNS", 67: "DHCP", 68: "DHCP", 80: "HTTP",
             123: "NTP", 137: "NetBIOS", 138: "NetBIOS", 161: "SNMP", 162: "SNMP", 443: "HTTPS", 445: "SMB",
             502: "Modbus", 514: "Syslog", 554: "RTSP", 1900: "SSDP", 3389: "RDP", 3702: "WS-Discovery",
             5050: "Dahua dò", 5060: "SIP", 5353: "mDNS", 8000: "Hik SDK", 8554: "RTSP", 37020: "SADP",
             37777: "Dahua SDK", 37810: "Dahua dò", 47808: "BACnet"}
PROTO_WORDS = {"arp", "ip", "ipv6", "tcp", "udp", "icmp", "dhcp", "dns", "sadp", "onvif", "ws-discovery", "ssdp", "mdns",
               "rtsp", "http", "https", "lldp", "netbios", "ntp", "dahua", "snmp", "ssh", "telnet", "smb", "rdp", "syslog",
               "sip", "modbus", "bacnet", "cdp", "stp"}
ARP_OPS = {1: "request", 2: "reply"}
DHCP_TYPES = {1: "Discover", 2: "Offer", 3: "Request", 4: "Decline", 5: "ACK", 6: "NAK", 7: "Release", 8: "Inform"}
NPCAP_DIRS = [os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "Npcap"),
              os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")]


# ================================================================ địa chỉ
def mac_str(b):
    return ":".join(f"{x:02X}" for x in b)


def mac_hex(s):
    return re.sub(r"[^0-9a-fA-F]", "", s or "").upper()


def ip_str(b):
    return socket.inet_ntoa(b)


def looks_ip(s):
    return bool(re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}(/\d{1,2})?", s or ""))


def looks_mac(s):
    """aa:bb:cc… / aa-bb-… / aabb.ccdd… (ít nhất 2 byte) – dùng để lọc theo tiền tố MAC."""
    return bool(re.fullmatch(r"[0-9a-fA-F]{2}([:\-][0-9a-fA-F]{2}){1,5}|[0-9a-fA-F]{4}(\.[0-9a-fA-F]{4}){1,2}", s or ""))


def vendor_of(mac):
    if not mac:
        return ""
    try:
        import qc_brands
        return qc_brands.mac_brand(mac).get("brand", "")
    except Exception:
        return ""


# ================================================================ giải mã
def _xml_tag(text, name):
    m = re.search(r"<(?:\w+:)?%s\b[^>]*>(.*?)</(?:\w+:)?%s>" % (name, name), text, re.S)
    return m.group(1).strip() if m else ""


def _dns_name(data, off):
    labels, jumps = [], 0
    while off < len(data) and jumps < 10:
        n = data[off]
        if n == 0:
            break
        if n & 0xC0 == 0xC0:
            off = ((n & 0x3F) << 8) | data[off + 1]
            jumps += 1
            continue
        labels.append(data[off + 1:off + 1 + n].decode("utf-8", "replace"))
        off += 1 + n
    return ".".join(labels)


def decode_udp(sport, dport, p):
    """Nhận dạng nội dung UDP. Trả (app, info, extra{dev_ip, dev_mac, dev_name})."""
    ports = (sport, dport)
    app = PORT_APPS.get(dport) or PORT_APPS.get(sport) or ""
    ex = {}
    try:
        text = p[:4000].decode("utf-8", "ignore")
    except Exception:
        text = ""
    # Hikvision SADP (XML)
    if "<Types>" in text or ("<Probe" in text and "<Uuid>" in text and 37020 in ports) or \
            ("<ProbeMatch>" in text and "<DeviceType>" in text):
        typ = _xml_tag(text, "Types")
        ip, mac = _xml_tag(text, "IPv4Address"), _xml_tag(text, "MAC")
        desc = _xml_tag(text, "DeviceDescription") or _xml_tag(text, "DeviceType")
        if ip or mac:
            ex = {"dev_ip": ip, "dev_mac": mac_str(bytes.fromhex(mac_hex(mac))) if len(mac_hex(mac)) == 12 else "",
                  "dev_name": " ".join(x for x in (desc, _xml_tag(text, "DeviceSN")) if x)}
            act = _xml_tag(text, "IPv4DHCPEnabled")
            info = f"SADP trả lời: {desc} IP {ip} MAC {ex['dev_mac']}" + (
                f" FW {_xml_tag(text, 'SoftwareVersion')}" if _xml_tag(text, "SoftwareVersion") else "") + (
                " (DHCP)" if act == "true" else "")
        else:
            info = f"SADP {typ or 'dò'}"
        return "SADP", info, ex
    # ONVIF WS-Discovery (SOAP)
    if "schemas.xmlsoap.org/ws/2005/04/discovery" in text or "ProbeMatch" in text or ":Hello" in text:
        xa = _xml_tag(text, "XAddrs")
        scopes = _xml_tag(text, "Scopes")
        name = " ".join(re.findall(r"onvif://www\.onvif\.org/(?:name|hardware)/([^\s]+)", scopes))
        m = re.search(r"//(\d+\.\d+\.\d+\.\d+)", xa)
        if m:
            ex = {"dev_ip": m.group(1), "dev_name": re.sub(r"%20", " ", name)}
        kind = "trả lời" if "ProbeMatch" in text else ("Hello" if "Hello" in text else ("Bye" if "Bye" in text else "dò"))
        return "WS-Discovery", f"ONVIF {kind}" + (f": {ex.get('dev_name', '')} {xa.split()[0]}" if xa else ""), ex
    # Dahua dò (DHIP + JSON)
    if b"DHIP" in p[:16] or "DHDiscover" in text or ('"deviceInfo"' in text and "IPv4Address" in text):
        m_ip = re.search(r'"IPAddress"\s*:\s*"([\d.]+)"', text)
        m_mac = re.search(r'"mac"\s*:\s*"([0-9a-fA-F:\-]{12,17})"', text)
        m_t = re.search(r'"(?:DeviceType|deviceType)"\s*:\s*"([^"]+)"', text)
        if m_ip or m_mac:
            ex = {"dev_ip": m_ip.group(1) if m_ip else "",
                  "dev_mac": mac_str(bytes.fromhex(mac_hex(m_mac.group(1)))) if m_mac and len(mac_hex(m_mac.group(1))) == 12 else "",
                  "dev_name": m_t.group(1) if m_t else ""}
            return "Dahua dò", f"Dahua trả lời: {ex['dev_name']} IP {ex['dev_ip']} MAC {ex['dev_mac']}", ex
        return "Dahua dò", "Dahua dò", ex
    # SSDP
    if text.startswith(("M-SEARCH", "NOTIFY", "HTTP/1.1 200")) and 1900 in ports or "ssdp:" in text[:300]:
        first = text.split("\r\n", 1)[0]
        server = re.search(r"(?im)^server:\s*(.+)$", text)
        loc = re.search(r"(?im)^location:\s*(.+)$", text)
        if server:
            ex["dev_name"] = server.group(1).strip()[:60]
        return "SSDP", first[:60] + (f" – {server.group(1).strip()[:60]}" if server else "") + (
            f" {loc.group(1).strip()}" if loc else ""), ex
    # DHCP
    if (67 in ports or 68 in ports) and len(p) >= 240 and p[236:240] == b"\x63\x82\x53\x63":
        chaddr = mac_str(p[28:34])
        opts, i = {}, 240
        while i < len(p) and p[i] != 255:
            if p[i] == 0:
                i += 1
                continue
            if i + 1 >= len(p):
                break
            k, n = p[i], p[i + 1]
            opts[k] = p[i + 2:i + 2 + n]
            i += 2 + n
        typ = DHCP_TYPES.get(opts.get(53, b"\0")[0], "?")
        host = opts.get(12, b"").decode("utf-8", "replace")
        vend = opts.get(60, b"").decode("utf-8", "replace")
        yi = ip_str(p[16:20])
        req = ip_str(opts[50]) if len(opts.get(50, b"")) == 4 else ""
        ex = {"dev_mac": chaddr, "dev_name": host or vend,
              "dev_ip": yi if yi != "0.0.0.0" else req}
        return "DHCP", f"DHCP {typ} MAC {chaddr}" + (f" tên {host}" if host else "") + (f" ({vend})" if vend else "") + (
            f" IP {ex['dev_ip']}" if ex["dev_ip"] else ""), ex
    # DNS / mDNS
    if (53 in ports or 5353 in ports) and len(p) > 12:
        qd, an = struct.unpack("!HH", p[4:8])
        name = _dns_name(p, 12) if qd or an else ""
        resp = bool(p[2] & 0x80)
        if 5353 in ports and name and resp:
            ex["dev_name"] = name
        return ("mDNS" if 5353 in ports else "DNS"), f"{'trả lời' if resp else 'hỏi'} {name}", ex
    # NetBIOS tên
    if 137 in ports and len(p) >= 46:
        enc = p[13:45]
        try:
            nm = "".join(chr(((enc[i] - 65) << 4) | (enc[i + 1] - 65)) for i in range(0, 32, 2)).strip()
            nm = re.sub(r"[^\x20-\x7e]", "", nm).strip()
        except Exception:
            nm = ""
        if nm:
            ex["dev_name"] = nm
        return "NetBIOS", f"NetBIOS {nm}", ex
    return app or "UDP", (app + " " if app else "") + f"{sport} → {dport} ({len(p)} byte)", ex


def _tcp_info(sport, dport, flags, payload):
    fl = "".join(n for b, n in ((2, "SYN"), (16, "ACK"), (1, "FIN"), (4, "RST"), (8, "PSH")) if flags & b)
    app = PORT_APPS.get(dport) or PORT_APPS.get(sport) or ""
    first = ""
    if payload[:4] in (b"GET ", b"POST", b"HTTP", b"OPTI", b"DESC", b"SETU", b"PLAY", b"RTSP", b"TEAR", b"PUT "):
        first = payload.split(b"\r\n", 1)[0].decode("latin-1", "replace")[:80]
    return app or "TCP", f"{sport} → {dport} [{fl}]" + (f" {first}" if first else "") + (
        f" ({len(payload)} byte)" if payload and not first else "")


def parse_ip(data, pkt):
    if len(data) < 20:
        return pkt
    ver_ihl = data[0]
    if ver_ihl >> 4 != 4:
        pkt.update(proto="IPv6" if ver_ihl >> 4 == 6 else "?")
        if ver_ihl >> 4 == 6 and len(data) >= 40:
            pkt.update(src_ip=socket.inet_ntop(socket.AF_INET6, data[8:24]),
                       dst_ip=socket.inet_ntop(socket.AF_INET6, data[24:40]), info="IPv6")
        return pkt
    ihl = (ver_ihl & 15) * 4
    proto = data[9]
    pkt.update(src_ip=ip_str(data[12:16]), dst_ip=ip_str(data[16:20]))
    body = data[ihl:]
    if proto == 1 and len(body) >= 2:
        t = {0: "Echo reply (ping trả lời)", 8: "Echo request (ping)", 3: "Không tới được đích", 11: "Hết TTL"}.get(body[0], f"loại {body[0]}")
        pkt.update(proto="ICMP", app="ICMP", info=f"ICMP {t}")
    elif proto == 6 and len(body) >= 20:
        sport, dport = struct.unpack("!HH", body[:4])
        off = (body[12] >> 4) * 4
        app, info = _tcp_info(sport, dport, body[13], body[off:])
        pkt.update(proto="TCP", sport=sport, dport=dport, app=app, info=info)
    elif proto == 17 and len(body) >= 8:
        sport, dport = struct.unpack("!HH", body[:4])
        app, info, ex = decode_udp(sport, dport, body[8:])
        pkt.update(proto="UDP", sport=sport, dport=dport, app=app, info=info, **ex)
    else:
        pkt.update(proto={2: "IGMP", 47: "GRE", 50: "ESP", 89: "OSPF"}.get(proto, f"IP/{proto}"), info=f"giao thức IP {proto}")
    return pkt


def _lldp(data, pkt):
    i, f = 0, {}
    while i + 2 <= len(data):
        h = struct.unpack("!H", data[i:i + 2])[0]
        t, n = h >> 9, h & 0x1FF
        v = data[i + 2:i + 2 + n]
        if t == 0:
            break
        if t == 5:
            f["name"] = v.decode("utf-8", "replace")
        elif t == 4:
            f["port"] = v[1:].decode("utf-8", "replace")
        elif t == 6:
            f["desc"] = v.decode("utf-8", "replace")[:60]
        elif t == 8 and len(v) >= 6 and v[1] == 1:
            f["ip"] = ip_str(v[2:6])
        i += 2 + n
    pkt.update(proto="LLDP", app="LLDP", dev_name=f.get("name", ""), dev_ip=f.get("ip", ""), dev_mac=pkt["src_mac"],
               info=f"LLDP {f.get('name', '')} cổng {f.get('port', '')} {f.get('desc', '')}".strip())
    return pkt


def parse_frame(data, ts=0.0, link=1):
    """Khung Ethernet (link 1) hoặc gói IP thô (link 101 / 228) -> dict gói tin."""
    pkt = {"ts": ts, "src_mac": "", "dst_mac": "", "src_ip": "", "dst_ip": "", "proto": "?", "sport": None,
           "dport": None, "app": "", "length": len(data), "info": "", "dev_ip": "", "dev_mac": "", "dev_name": "",
           "raw": bytes(data), "link": link}
    try:
        if link in (101, 228, 12, 14):
            return parse_ip(data, pkt)
        if len(data) < 14:
            return pkt
        pkt.update(dst_mac=mac_str(data[0:6]), src_mac=mac_str(data[6:12]))
        et, off = struct.unpack("!H", data[12:14])[0], 14
        while et in (0x8100, 0x88A8) and len(data) >= off + 4:
            et, off = struct.unpack("!H", data[off + 2:off + 4])[0], off + 4
        body = data[off:]
        if et == 0x0806 and len(body) >= 28:
            op = struct.unpack("!H", body[6:8])[0]
            sha, spa, tpa = mac_str(body[8:14]), ip_str(body[14:18]), ip_str(body[24:28])
            pkt.update(proto="ARP", app="ARP", src_ip=spa, dst_ip=tpa, dev_mac=sha, dev_ip=spa if spa != "0.0.0.0" else "")
            if op == 1:
                pkt["info"] = (f"ARP thăm dò {tpa} (thiết bị mới lên mạng?)" if spa == "0.0.0.0" else
                               f"ARP: Ai có {tpa}? Báo {spa}" if spa != tpa else f"ARP thông báo (gratuitous) {spa} là {sha}")
            else:
                pkt["info"] = f"ARP: {spa} là {sha}"
        elif et == 0x0800:
            parse_ip(body, pkt)
        elif et == 0x86DD:
            parse_ip(body, pkt)
        elif et == 0x88CC:
            _lldp(body, pkt)
        elif et < 0x0600:                                   # 802.3 + LLC: STP / CDP
            if body[:3] == b"\x42\x42\x03":
                pkt.update(proto="STP", app="STP", info="Spanning Tree BPDU")
            elif body[3:8] == b"\x00\x00\x0c\x20\x00":
                pkt.update(proto="CDP", app="CDP", info="Cisco CDP")
            else:
                pkt.update(proto="LLC", info="802.3 LLC")
        else:
            pkt.update(proto=f"0x{et:04X}", info=f"EtherType 0x{et:04X}")
    except Exception as e:      # noqa: BLE001 – gói hỏng không làm dừng việc bắt
        pkt["info"] = f"(gói hỏng: {e})"
    return pkt


def describe(pkt):
    """Văn bản chi tiết + hex cho khung dưới bảng."""
    lines = [f"Thời gian: {time.strftime('%H:%M:%S', time.localtime(pkt['ts']))}.{int(pkt['ts'] % 1 * 1e6):06d}",
             f"Độ dài: {pkt['length']} byte · Giao thức: {pkt['proto']} {pkt['app']}"]
    if pkt["src_mac"]:
        lines.append(f"MAC: {pkt['src_mac']} ({vendor_of(pkt['src_mac']) or '?'}) → {pkt['dst_mac']}")
    if pkt["src_ip"]:
        lines.append(f"IP: {pkt['src_ip']}" + (f":{pkt['sport']}" if pkt["sport"] else "") +
                     f" → {pkt['dst_ip']}" + (f":{pkt['dport']}" if pkt["dport"] else ""))
    if pkt["dev_ip"] or pkt["dev_mac"] or pkt["dev_name"]:
        lines.append(f"Thiết bị khai báo: IP {pkt['dev_ip'] or '?'} · MAC {pkt['dev_mac'] or '?'} · {pkt['dev_name']}")
    lines.append(pkt["info"])
    raw = pkt.get("raw") or pkt.get("payload") or b""
    for i in range(0, min(len(raw), 512), 16):
        ch = raw[i:i + 16]
        lines.append(f"{i:04x}  {' '.join(f'{b:02x}' for b in ch):<48}  {''.join(chr(b) if 32 <= b < 127 else '.' for b in ch)}")
    if len(raw) > 512:
        lines.append(f"… còn {len(raw) - 512} byte")
    return "\n".join(lines)


# ================================================================ bộ lọc hiển thị (giống Wireshark, rút gọn)
FILTER_HELP = ("vd: 192.168.1.64 · bc:ad:28 · ip==10.0.0.0/24 · ip.src==192.168.1.10 · mac==AA:BB:CC:DD:EE:FF · "
               "arp · dhcp · sadp or onvif · udp.port==37020 · tcp.port==554 · not arp · hikvision")
_FIELDS_IP = {"ip": ("src_ip", "dst_ip", "dev_ip"), "ip.addr": ("src_ip", "dst_ip", "dev_ip"), "ip.src": ("src_ip",),
              "ip.dst": ("dst_ip",), "host": ("src_ip", "dst_ip", "dev_ip")}
_FIELDS_MAC = {"mac": ("src_mac", "dst_mac", "dev_mac"), "eth.addr": ("src_mac", "dst_mac", "dev_mac"),
               "eth.src": ("src_mac",), "eth.dst": ("dst_mac",)}
_FIELDS_PORT = {"port": ("sport", "dport"), "tcp.port": ("sport", "dport"), "udp.port": ("sport", "dport"),
                "tcp.srcport": ("sport",), "udp.srcport": ("sport",), "tcp.dstport": ("dport",), "udp.dstport": ("dport",)}


def _ip_match(val):
    if "/" in val:
        net = ipaddress.ip_network(val, strict=False)
        return lambda v: bool(v) and ":" not in v and ipaddress.ip_address(v) in net
    if val.endswith("."):
        return lambda v: bool(v) and v.startswith(val)
    ipaddress.ip_address(val)
    return lambda v: v == val


def _term(tok):
    low = tok.lower()
    m = re.fullmatch(r"([a-z_.]+)(==|!=|>=|<=|>|<)(.+)", low)
    if m:
        field, op = m.group(1), m.group(2)
        val = tok[len(field) + len(op):].strip().strip('"')
        neg = op == "!="
        if field in _FIELDS_IP:
            f = _ip_match(val)
            keys = _FIELDS_IP[field]
            fn = lambda p: any(f(p.get(k) or "") for k in keys)      # noqa: E731
        elif field in _FIELDS_MAC:
            h = mac_hex(val)
            if len(h) < 2:
                raise ValueError(f"MAC '{val}' không hợp lệ")
            keys = _FIELDS_MAC[field]
            fn = lambda p: any(mac_hex(p.get(k)).startswith(h) for k in keys if p.get(k))      # noqa: E731
        elif field in _FIELDS_PORT or field in ("frame.len", "len"):
            n = int(val)
            keys = _FIELDS_PORT.get(field, ("length",))
            proto = "TCP" if field.startswith("tcp") else ("UDP" if field.startswith("udp") else None)
            cmp = {"==": lambda a: a == n, "!=": lambda a: a == n, ">": lambda a: a > n, "<": lambda a: a < n,
                   ">=": lambda a: a >= n, "<=": lambda a: a <= n}[op]
            fn = lambda p: (proto is None or p.get("proto") == proto) and any(      # noqa: E731
                p.get(k) is not None and cmp(p.get(k)) for k in keys)
        elif field in ("proto", "protocol", "app"):
            fn = lambda p: val.lower() in (p.get("proto", "").lower(), p.get("app", "").lower())      # noqa: E731
        elif field in ("name", "info", "vendor", "hang"):
            fn = lambda p: val.lower() in _text(p, field)      # noqa: E731
        else:
            raise ValueError(f"Không biết trường '{field}'")
        return (lambda p: not fn(p)) if neg else fn
    if low in PROTO_WORDS:
        if low == "ip":
            return lambda p: p.get("proto") in ("TCP", "UDP", "ICMP", "IGMP") or p.get("proto", "").startswith("IP/")
        if low == "onvif":
            low = "ws-discovery"
        if low == "dahua":
            return lambda p: p.get("app", "").lower().startswith("dahua")
        return lambda p: low in (p.get("proto", "").lower(), p.get("app", "").lower())
    if looks_ip(tok) or re.fullmatch(r"\d{1,3}(\.\d{1,3}){1,2}\.", tok):
        return _term("ip==" + tok)
    if looks_mac(tok):
        return _term("mac==" + tok)
    return lambda p: low in _text(p)


def _text(p, field=None):
    if field in ("name",):
        return (p.get("dev_name") or "").lower()
    if field == "info":
        return (p.get("info") or "").lower()
    if field in ("vendor", "hang"):
        return (p.get("vendor") or vendor_of(p.get("src_mac") or p.get("dev_mac"))).lower()
    if "_text" not in p:
        p["_text"] = " ".join(str(p.get(k) or "") for k in ("info", "dev_name", "app", "proto", "src_ip", "dst_ip",
                                                             "dev_ip", "src_mac", "dst_mac", "dev_mac", "vendor")).lower()
    return p["_text"]


def compile_filter(text):
    """Chuỗi lọc -> hàm(gói) -> bool. Rỗng = mọi gói. Sai cú pháp -> ValueError (câu tiếng Việt)."""
    text = (text or "").strip()
    if not text:
        return lambda p: True
    text = re.sub(r"\s*(==|!=|>=|<=|>|<)\s*", r"\1", text)
    toks = re.findall(r"\(|\)|&&|\|\||[^\s()]+", text)
    pos = [0]

    def peek():
        return toks[pos[0]].lower() if pos[0] < len(toks) else None

    def take():
        pos[0] += 1
        return toks[pos[0] - 1]

    def expr():
        left = and_expr()
        while peek() in ("or", "||"):
            take()
            r, l2 = and_expr(), left
            left = (lambda a, b: lambda p: a(p) or b(p))(l2, r)
        return left

    def and_expr():
        left = unary()
        while peek() is not None and peek() not in ("or", "||", ")"):
            if peek() in ("and", "&&"):
                take()
            r, l2 = unary(), left
            left = (lambda a, b: lambda p: a(p) and b(p))(l2, r)
        return left

    def unary():
        t = peek()
        if t is None:
            raise ValueError("Bộ lọc thiếu điều kiện ở cuối")
        if t in ("not", "!"):
            take()
            f = unary()
            return lambda p: not f(p)
        if t == "(":
            take()
            f = expr()
            if peek() != ")":
                raise ValueError("Thiếu dấu ')'")
            take()
            return f
        if t in ("and", "or", "&&", "||", ")"):
            raise ValueError(f"'{take()}' đặt sai chỗ")
        tok = take()
        if tok.startswith("!") and len(tok) > 1 and tok[1] != "=":
            f = _term(tok[1:])
            return lambda p: not f(p)
        return _term(tok)
    try:
        f = expr()
    except ValueError:
        raise
    except Exception as e:      # noqa: BLE001
        raise ValueError(f"Bộ lọc không hợp lệ: {e}")
    if pos[0] != len(toks):
        raise ValueError(f"Thừa '{toks[pos[0]]}'")
    return f


# ================================================================ danh sách thiết bị từ gói tin
class DeviceBook:
    """Gộp gói tin thành thiết bị: khoá theo MAC (hoặc IP khi không biết MAC)."""

    def __init__(self):
        self.dev = {}
        self.ip_key = {}
        self.lock = threading.Lock()

    def _get(self, mac, ip):
        key = mac or (self.ip_key.get(ip) if ip else None) or (f"ip:{ip}" if ip else None)
        if not key:
            return None
        d = self.dev.get(key)
        if d is None:
            if mac and ip and self.ip_key.get(ip, "").startswith("ip:"):          # trước chỉ biết IP -> gộp vào MAC
                d = self.dev.pop(self.ip_key[ip])
                d["mac"], d["vendor"] = mac, vendor_of(mac)
            else:
                d = {"mac": mac, "ips": [], "vendor": vendor_of(mac), "name": "", "protos": set(), "count": 0,
                     "first": 0, "last": 0}
            self.dev[key] = d
        if ip and ip not in d["ips"] and ip != "0.0.0.0":
            d["ips"].append(ip)
            self.ip_key[ip] = key
        return d

    def add(self, p):
        pairs = []
        if p.get("dev_mac") or p.get("dev_ip"):
            pairs.append((p.get("dev_mac", ""), p.get("dev_ip", ""), p.get("dev_name", "")))
        if p.get("proto") != "ARP" and (p.get("src_mac") or p.get("src_ip")):
            ip = p.get("src_ip", "")
            if ":" in ip or ip.startswith(("224.", "239.", "255.")):
                ip = ""
            if not p.get("dev_mac") or p.get("dev_mac") != p.get("src_mac"):
                pairs.append((p.get("src_mac", ""), ip, ""))
        with self.lock:
            for mac, ip, name in pairs:
                if mac and (int(mac_hex(mac)[:2], 16) & 1):           # MAC multicast/broadcast
                    continue
                d = self._get(mac, ip)
                if d is None:
                    continue
                d["count"] += 1
                d["first"] = d["first"] or p.get("ts", 0)
                d["last"] = max(d["last"], p.get("ts", 0))
                if name and (not d["name"] or len(name) > len(d["name"])):
                    d["name"] = name
                d["protos"].add(p.get("app") or p.get("proto") or "")

    def rows(self):
        out = []
        with self.lock:
            for d in self.dev.values():
                many = len(d["ips"]) > 4
                out.append({"MAC": d["mac"], "IP": ", ".join(d["ips"][:3]) + (f" (+{len(d['ips']) - 3})" if len(d["ips"]) > 3 else ""),
                            "Hãng (MAC)": d["vendor"], "Tên / Model": d["name"] or ("(nhiều IP – router / gateway?)" if many else ""),
                            "Giao thức": ", ".join(sorted(x for x in d["protos"] if x))[:80], "Số gói": d["count"],
                            "Lần cuối": time.strftime("%H:%M:%S", time.localtime(d["last"])) if d["last"] else "",
                            "_ips": list(d["ips"])})
        return out

    def clear(self):
        with self.lock:
            self.dev.clear()
            self.ip_key.clear()


# ================================================================ file pcap / pcapng
def write_pcap(path, packets):
    """Lưu gói có khung gốc ra .pcap (mở bằng Wireshark). Trả số gói đã ghi."""
    pk = [p for p in packets if p.get("raw") and p.get("link")]
    link = pk[0]["link"] if pk else 1
    n = 0
    with open(path, "wb") as f:
        f.write(struct.pack("<IHHiIII", 0xA1B2C3D4, 2, 4, 0, 0, 262144, link))
        for p in pk:
            if p["link"] != link:
                continue
            ts = p.get("ts", 0.0)
            raw = p["raw"]
            f.write(struct.pack("<IIII", int(ts), int(ts % 1 * 1e6), len(raw), len(raw)) + raw)
            n += 1
    return n


def read_pcap(path):
    """Đọc .pcap hoặc .pcapng -> [(ts, data, link)]."""
    with open(path, "rb") as f:
        data = f.read()
    if len(data) < 24:
        raise ValueError("File quá ngắn, không phải pcap")
    magic = data[:4]
    out = []
    if magic == b"\x0a\x0d\x0d\x0a":                      # pcapng
        off, links, end, tsres = 0, [], "<", []
        while off + 12 <= len(data):
            btype = struct.unpack(end + "I", data[off:off + 4])[0]
            if btype == 0x0A0D0D0A:
                bom = data[off + 8:off + 12]
                end = "<" if bom == b"\x4d\x3c\x2b\x1a" else ">"
                links, tsres = [], []
            blen = struct.unpack(end + "I", data[off + 4:off + 8])[0]
            if blen < 12 or off + blen > len(data):
                break
            body = data[off + 8:off + blen - 4]
            if btype == 1:                                  # Interface Description
                links.append(struct.unpack(end + "H", body[:2])[0])
                res = 1e-6
                o = 8
                while o + 4 <= len(body):
                    code, ln = struct.unpack(end + "HH", body[o:o + 4])
                    if code == 0:
                        break
                    if code == 9 and ln >= 1:
                        v = body[o + 4]
                        res = 2 ** -(v & 0x7F) if v & 0x80 else 10 ** -v
                    o += 4 + ((ln + 3) & ~3)
                tsres.append(res)
            elif btype == 6:                                # Enhanced Packet
                iid, hi, lo, cap = struct.unpack(end + "IIII", body[:16])
                res = tsres[iid] if iid < len(tsres) else 1e-6
                out.append((((hi << 32) | lo) * res, body[20:20 + cap], links[iid] if iid < len(links) else 1))
            elif btype == 3:                                # Simple Packet
                ln = struct.unpack(end + "I", body[:4])[0]
                out.append((0.0, body[4:4 + ln], links[0] if links else 1))
            off += blen
        return out
    if magic in (b"\xd4\xc3\xb2\xa1", b"\x4d\x3c\xb2\xa1"):
        end = "<"
    elif magic in (b"\xa1\xb2\xc3\xd4", b"\xa1\xb2\x3c\x4d"):
        end = ">"
    else:
        raise ValueError("Không phải file .pcap / .pcapng")
    nano = magic in (b"\x4d\x3c\xb2\xa1", b"\xa1\xb2\x3c\x4d")
    link = struct.unpack(end + "I", data[20:24])[0]
    off = 24
    while off + 16 <= len(data):
        s, us, cap, _ = struct.unpack(end + "IIII", data[off:off + 16])
        out.append((s + us / (1e9 if nano else 1e6), data[off + 16:off + 16 + cap], link))
        off += 16 + cap
    return out


# ================================================================ bắt bằng Npcap (wpcap.dll)
class _Hdr(ctypes.Structure):
    _fields_ = [("tv_sec", ctypes.c_long), ("tv_usec", ctypes.c_long), ("caplen", ctypes.c_uint32), ("len", ctypes.c_uint32)]


class _SockAddr(ctypes.Structure):
    _fields_ = [("family", ctypes.c_ushort), ("data", ctypes.c_ubyte * 14)]


class _Addr(ctypes.Structure):
    pass


_Addr._fields_ = [("next", ctypes.POINTER(_Addr)), ("addr", ctypes.POINTER(_SockAddr)),
                  ("netmask", ctypes.POINTER(_SockAddr)), ("broadaddr", ctypes.POINTER(_SockAddr)),
                  ("dstaddr", ctypes.POINTER(_SockAddr))]


class _If(ctypes.Structure):
    pass


_If._fields_ = [("next", ctypes.POINTER(_If)), ("name", ctypes.c_char_p), ("description", ctypes.c_char_p),
                ("addresses", ctypes.POINTER(_Addr)), ("flags", ctypes.c_uint)]


class _Bpf(ctypes.Structure):
    _fields_ = [("bf_len", ctypes.c_uint), ("bf_insns", ctypes.c_void_p)]


_wpcap = None


def npcap():
    """wpcap.dll của Npcap (None nếu chưa cài)."""
    global _wpcap
    if _wpcap is None:
        _wpcap = False
        for d in NPCAP_DIRS:
            p = os.path.join(d, "wpcap.dll")
            if os.path.exists(p):
                try:
                    if hasattr(os, "add_dll_directory"):
                        os.add_dll_directory(d)
                    lib = ctypes.CDLL(p)
                    lib.pcap_open_live.restype = ctypes.c_void_p
                    lib.pcap_geterr.restype = ctypes.c_char_p
                    lib.pcap_geterr.argtypes = [ctypes.c_void_p]
                    for fn in ("pcap_close", "pcap_breakloop"):
                        getattr(lib, fn).argtypes = [ctypes.c_void_p]
                    lib.pcap_datalink.argtypes = [ctypes.c_void_p]
                    lib.pcap_next_ex.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.POINTER(_Hdr)),
                                                 ctypes.POINTER(ctypes.POINTER(ctypes.c_ubyte))]
                    lib.pcap_compile.argtypes = [ctypes.c_void_p, ctypes.POINTER(_Bpf), ctypes.c_char_p, ctypes.c_int,
                                                 ctypes.c_uint32]
                    lib.pcap_setfilter.argtypes = [ctypes.c_void_p, ctypes.POINTER(_Bpf)]
                    _wpcap = lib
                    break
                except OSError:
                    continue
    return _wpcap or None


def npcap_devices():
    """[(tên thiết bị, mô tả, [IPv4])] từ Npcap."""
    lib = npcap()
    if not lib:
        return []
    alldevs = ctypes.POINTER(_If)()
    err = ctypes.create_string_buffer(256)
    if lib.pcap_findalldevs(ctypes.byref(alldevs), err) != 0:
        raise OSError(err.value.decode(errors="replace"))
    out = []
    d = alldevs
    while d:
        ips = []
        a = d.contents.addresses
        while a:
            sa = a.contents.addr
            if sa and sa.contents.family == socket.AF_INET:
                ips.append(".".join(str(x) for x in sa.contents.data[2:6]))
            a = a.contents.next
        out.append((d.contents.name.decode(errors="replace"), (d.contents.description or b"").decode(errors="replace"), ips))
        d = d.contents.next
    lib.pcap_freealldevs(alldevs)
    return out


class NpcapCapture:
    def __init__(self, device, bpf=""):
        self.device, self.bpf = device, bpf
        self.stop_ev = threading.Event()
        self.handle = None
        self.link = 1

    def start(self, on_packet, on_error=None):
        lib = npcap()
        if not lib:
            raise OSError("Chưa cài Npcap")
        err = ctypes.create_string_buffer(256)
        h = lib.pcap_open_live(self.device.encode(), 65535, 1, 200, err)
        if not h:
            raise OSError(err.value.decode(errors="replace") or "Không mở được card mạng")
        if self.bpf.strip():
            prog = _Bpf()
            if lib.pcap_compile(h, ctypes.byref(prog), self.bpf.encode(), 1, 0xFFFFFFFF) != 0 or \
                    lib.pcap_setfilter(h, ctypes.byref(prog)) != 0:
                msg = lib.pcap_geterr(h).decode(errors="replace")
                lib.pcap_close(h)
                raise ValueError(f"Bộ lọc bắt (BPF) sai: {msg}")
            lib.pcap_freecode(ctypes.byref(prog))
        self.handle, self.link = h, lib.pcap_datalink(h)

        def loop():
            hdr, buf = ctypes.POINTER(_Hdr)(), ctypes.POINTER(ctypes.c_ubyte)()
            try:
                while not self.stop_ev.is_set():
                    r = lib.pcap_next_ex(h, ctypes.byref(hdr), ctypes.byref(buf))
                    if r == 1:
                        c = hdr.contents
                        data = ctypes.string_at(buf, c.caplen)
                        on_packet(parse_frame(data, c.tv_sec + c.tv_usec / 1e6, self.link))
                    elif r < 0:
                        if not self.stop_ev.is_set() and on_error:
                            on_error(lib.pcap_geterr(h).decode(errors="replace"))
                        break
            finally:
                lib.pcap_close(h)
        threading.Thread(target=loop, daemon=True).start()

    def stop(self):
        self.stop_ev.set()


# ================================================================ chế độ NGHE + DÒ (không cần Npcap)
LISTEN = {37020: "239.255.255.250", 3702: "239.255.255.250", 1900: "239.255.255.250", 5353: "224.0.0.251",
          37810: "239.255.255.251"}


def sadp_probe():
    return (f'<?xml version="1.0" encoding="utf-8"?><Probe><Uuid>{str(uuid.uuid4()).upper()}</Uuid>'
            f"<Types>inquiry</Types></Probe>").encode()


def wsd_probe():
    return (f'<?xml version="1.0" encoding="UTF-8"?><e:Envelope xmlns:e="http://www.w3.org/2003/05/soap-envelope" '
            f'xmlns:w="http://schemas.xmlsoap.org/ws/2004/08/addressing" '
            f'xmlns:d="http://schemas.xmlsoap.org/ws/2005/04/discovery" '
            f'xmlns:dn="http://www.onvif.org/ver10/network/wsdl"><e:Header>'
            f"<w:MessageID>uuid:{uuid.uuid4()}</w:MessageID><w:To>urn:schemas-xmlsoap-org:ws:2005:04:discovery</w:To>"
            f"<w:Action>http://schemas.xmlsoap.org/ws/2005/04/discovery/Probe</w:Action></e:Header><e:Body>"
            f"<d:Probe><d:Types>dn:NetworkVideoTransmitter</d:Types></d:Probe></e:Body></e:Envelope>").encode()


def ssdp_probe():
    return (b"M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\nMX: 2\r\n"
            b"ST: ssdp:all\r\n\r\n")


def dahua_probe():
    body = b'{"method":"DHDiscover.search","params":{"mac":"","uni":1}}\n'
    return (b"\x20\x00\x00\x00DHIP" + b"\x00" * 8 + struct.pack("<I", len(body)) + b"\x00" * 4 +
            struct.pack("<I", len(body)) + b"\x00" * 4 + body)


PROBES = [("239.255.255.250", 37020, sadp_probe, "Hikvision SADP"), ("239.255.255.250", 3702, wsd_probe, "ONVIF"),
          ("239.255.255.250", 1900, ssdp_probe, "SSDP"), ("239.255.255.251", 37810, dahua_probe, "Dahua"),
          ("255.255.255.255", 5050, dahua_probe, "Dahua")]


def local_ipv4():
    ips = set()
    try:
        for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(a[4][0])
    except OSError:
        pass
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            ips.add(s.getsockname()[0])
    except OSError:
        pass
    return sorted(i for i in ips if not i.startswith("127."))


class ProbeListener:
    """Nghe cổng quảng bá/multicast + gửi gói dò; mỗi gói nhận được -> parse như gói UDP (không có khung Ethernet,
    MAC lấy từ nội dung gói hoặc bảng ARP)."""

    def __init__(self, bind_ip="0.0.0.0", listen=None, probes=None, arp=None):
        self.bind_ip = bind_ip or "0.0.0.0"
        self.listen = LISTEN if listen is None else listen
        self.probes = PROBES if probes is None else probes
        self.arp = arp or (lambda: {})
        self.stop_ev = threading.Event()
        self.socks = []
        self.opened, self.failed = [], []
        self._arp_cache, self._arp_t = {}, 0
        self.sent = set()

    def _mac_for(self, ip):
        if time.time() - self._arp_t > 5:
            try:
                self._arp_cache = self.arp() or {}
            except Exception:
                self._arp_cache = {}
            self._arp_t = time.time()
        return self._arp_cache.get(ip, "")

    def _open(self, port, group):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("0.0.0.0" if group else self.bind_ip, port))
        if group:
            iface = self.bind_ip if self.bind_ip != "0.0.0.0" else "0.0.0.0"
            try:
                s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, socket.inet_aton(group) + socket.inet_aton(iface))
            except OSError:
                pass
        s.settimeout(0.3)
        return s

    def start(self, on_packet, on_error=None):
        self.on_packet = on_packet
        for port, group in self.listen.items():
            try:
                self.socks.append((self._open(port, group), port))
                self.opened.append(port)
            except OSError as e:
                self.failed.append((port, str(e)))
        self.tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        self.tx.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        if self.bind_ip != "0.0.0.0":
            try:
                self.tx.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(self.bind_ip))
            except OSError:
                pass
        try:
            self.tx.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 0)   # không nhận lại gói dò của chính mình
        except OSError:
            pass
        self.tx.bind((self.bind_ip, 0))
        self.tx.settimeout(0.3)
        self.socks.append((self.tx, self.tx.getsockname()[1]))
        for s, port in self.socks:
            threading.Thread(target=self._loop, args=(s, port), daemon=True).start()

    def _loop(self, s, port):
        while not self.stop_ev.is_set():
            try:
                data, addr = s.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                if self.stop_ev.is_set():
                    break
                continue
            if data in self.sent:                                   # gói dò của chính máy này
                continue
            app, info, ex = decode_udp(addr[1], port, data)
            mac = self._mac_for(addr[0])
            p = {"ts": time.time(), "src_mac": mac, "dst_mac": "", "src_ip": addr[0], "dst_ip": self.bind_ip,
                 "proto": "UDP", "sport": addr[1], "dport": port, "app": app, "length": len(data), "info": info,
                 "dev_ip": "", "dev_mac": "", "dev_name": "", "raw": None, "payload": data, "link": 0}
            p.update(ex)
            self.on_packet(p)

    def send_probes(self):
        sent = []
        for host, port, make, label in self.probes:
            try:
                data = make()
                if len(self.sent) > 200:
                    self.sent.clear()
                self.sent.add(data)
                self.tx.sendto(data, (host, port))
                sent.append(label)
            except OSError:
                pass
        return sent

    def stop(self):
        self.stop_ev.set()
        for s, _ in self.socks:
            try:
                s.close()
            except OSError:
                pass
