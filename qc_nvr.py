# -*- coding: utf-8 -*-
"""Đọc tình trạng đầu ghi qua API riêng hãng (ONVIF chuẩn ít đầu ghi hỗ trợ):
- Hikvision ISAPI: /ISAPI/System/workingstatus (HDD + trạng thái ghi từng kênh), dự phòng
  /ISAPI/ContentMgmt/Storage + /ISAPI/ContentMgmt/InputProxy/channels/status.
- Dahua CGI: storageDevice.cgi (HDD), LogicDeviceManager.cgi (kênh online), configManager RecordMode.
Chỉ ĐỌC, không ghi gì xuống đầu ghi. Chưa kiểm trên đầu ghi thật – định dạng theo tài liệu API của hãng."""
import re
import xml.etree.ElementTree as ET

import qc_onvif as O

HIK_HDD_STATUS = {"0": "Bình thường", "1": "Chưa format", "2": "Lỗi", "3": "SMART lỗi", "4": "Không khớp",
                  "5": "Đang ngủ", "6": "Ngoại tuyến"}
NVR_WORDS = re.compile(r"\b(nvr|dvr|xvr|hvr|nvs)\b|^ds-[789]\d|^(dhi-)?(nvr|xvr|hcvr)|^ivms|^iDS-[79]", re.I)


def looks_like_nvr(info, video_sources=0):
    """Đầu ghi: model có chữ NVR/DVR/XVR…, hoặc ONVIF có nhiều nguồn video."""
    m = f"{info.get('model', '')}".strip()
    return bool(NVR_WORDS.search(m)) or video_sources > 1


def maker_of(info):
    m = f"{info.get('maker', '')} {info.get('model', '')}".lower()
    if "hik" in m or m.strip().startswith("ds-") or "hiwatch" in m:
        return "hik"
    if "dahua" in m or "dh-" in m or "imou" in m:
        return "dahua"
    return ""


def _x(el, name):
    e = O.find(el, name)
    return (e.text or "").strip() if e is not None and e.text else ""


def _get(cam, path):
    status, body = cam.http_get(path, timeout=5)
    if status != 200:
        raise O.OnvifError(f"HTTP {status}")
    return body.decode("utf-8", errors="ignore")


def hik_status(cam):
    out = {"source": "Hikvision ISAPI", "hdd": [], "channels": []}
    try:
        root = ET.fromstring(_get(cam, "/ISAPI/System/workingstatus").encode("utf-8"))
        for d in O.findall(root, "HDStatus"):
            st = _x(d, "status")
            cap, free = O.num(_x(d, "volume")) or 0, O.num(_x(d, "freeSpace")) or 0
            out["hdd"].append({"name": f"HDD {_x(d, 'hdNo')}", "status": HIK_HDD_STATUS.get(st, f"mã {st}"),
                               "ok": st == "0", "total_gb": cap / 1024, "free_gb": free / 1024})
        for c in O.findall(root, "ChanStatus"):
            out["channels"].append({"ch": int(O.num(_x(c, "chanNo")) or 0), "online": _x(c, "online") == "1",
                                    "record": _x(c, "record") == "1", "bitrate": O.num(_x(c, "bitRate")),
                                    "ip": ""})
    except Exception:
        # bản firmware không có workingstatus: dùng Storage + InputProxy
        root = ET.fromstring(_get(cam, "/ISAPI/ContentMgmt/Storage").encode("utf-8"))
        for d in O.findall(root, "hdd"):
            st = _x(d, "status").lower()
            out["hdd"].append({"name": _x(d, "hddName") or f"HDD {_x(d, 'id')}", "status": st or "?",
                               "ok": st == "ok", "total_gb": (O.num(_x(d, "capacity")) or 0) / 1024,
                               "free_gb": (O.num(_x(d, "freeSpace")) or 0) / 1024})
    try:
        root = ET.fromstring(_get(cam, "/ISAPI/ContentMgmt/InputProxy/channels/status").encode("utf-8"))
        ips = {int(O.num(_x(c, "id")) or 0): (_x(c, "ipAddress"), _x(c, "online").lower() == "true")
               for c in O.findall(root, "InputProxyChannelStatus")}
        known = {c["ch"] for c in out["channels"]}
        for c in out["channels"]:
            c["ip"] = ips.get(c["ch"], ("", None))[0]
        for ch, (ip, online) in ips.items():
            if ch not in known:
                out["channels"].append({"ch": ch, "online": online, "record": None, "bitrate": None, "ip": ip})
    except Exception:
        pass
    return out


def dahua_status(cam):
    out = {"source": "Dahua CGI", "hdd": [], "channels": []}
    kv = O.parse_kv(_get(cam, "/cgi-bin/storageDevice.cgi?action=getDeviceAllInfo"))
    idx = sorted({int(m.group(1)) for k in kv for m in [re.match(r"list\.info\[(\d+)\]", k)] if m})
    for i in idx:
        p = f"list.info[{i}]"
        tot = O.num(kv.get(f"{p}.Detail[0].TotalBytes")) or 0
        used = O.num(kv.get(f"{p}.Detail[0].UsedBytes")) or 0
        err = kv.get(f"{p}.Detail[0].IsError", "false").lower() == "true"
        state = kv.get(f"{p}.State", "")
        out["hdd"].append({"name": kv.get(f"{p}.Name", f"HDD {i + 1}"), "status": "Lỗi" if err else (state or "OK"),
                           "ok": not err and state.lower() in ("success", "ok", ""),
                           "total_gb": tot / 1024 ** 3, "free_gb": (tot - used) / 1024 ** 3})
    chans = {}
    try:
        kv = O.parse_kv(_get(cam, "/cgi-bin/LogicDeviceManager.cgi?action=getCameraState&uniqueChannels[0]=-1"))
        for k, v in kv.items():
            m = re.match(r"states\[(\d+)\]\.channel", k)
            if m:
                ch = int(O.num(v) or 0) + 1
                st = kv.get(f"states[{m.group(1)}].connectionState", "")
                chans[ch] = {"ch": ch, "online": st.lower() == "connected", "record": None, "bitrate": None, "ip": ""}
    except Exception:
        pass
    try:
        kv = O.parse_kv(_get(cam, "/cgi-bin/configManager.cgi?action=getConfig&name=RecordMode"))
        for k, v in kv.items():
            m = re.match(r"table\.RecordMode\[(\d+)\]\.Mode", k)
            if m:
                ch = int(m.group(1)) + 1
                chans.setdefault(ch, {"ch": ch, "online": None, "record": None, "bitrate": None, "ip": ""})
                chans[ch]["record"] = v.strip() != "2"            # 0 tự động/lịch, 1 ghi tay, 2 tắt ghi
    except Exception:
        pass
    out["channels"] = [chans[k] for k in sorted(chans)]
    return out


def nvr_status(cam, info):
    """Thử API theo hãng (không rõ hãng: thử Hikvision rồi Dahua). Trả dict hoặc ném lỗi."""
    order = {"hik": [hik_status], "dahua": [dahua_status]}.get(maker_of(info), [hik_status, dahua_status])
    last = None
    for fn in order:
        try:
            r = fn(cam)
            if r["hdd"] or r["channels"]:
                return r
        except Exception as e:      # noqa: BLE001
            last = e
    if last and "401" in str(last):
        raise O.AuthError("Sai tài khoản HTTP của đầu ghi")
    raise O.NotSupported("Đầu ghi không trả lời API Hikvision/Dahua" + (f" ({last})" if last else ""))
