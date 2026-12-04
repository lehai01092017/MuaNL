# -*- coding: utf-8 -*-
"""Dịch vụ ONVIF dùng cho QuetCamera: Device, Media, Imaging, PTZ và CGI dự phòng theo hãng.
Chỉ dùng thư viện chuẩn. Mọi lệnh ghi Imaging đều sao lưu cấu hình cũ trước khi ghi."""
import base64
import datetime as dt
import glob
import hashlib
import os
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from xml.sax.saxutils import escape

NS_DEVICE = "http://www.onvif.org/ver10/device/wsdl"
NS_MEDIA = "http://www.onvif.org/ver10/media/wsdl"
NS_IMAGING = "http://www.onvif.org/ver20/imaging/wsdl"
NS_PTZ = "http://www.onvif.org/ver20/ptz/wsdl"
NS_TT = "http://www.onvif.org/ver10/schema"
NS_WSSE = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-secext-1.0.xsd"
NS_WSU = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-wssecurity-utility-1.0.xsd"
PW_DIGEST = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-username-token-profile-1.0#PasswordDigest"
B64 = "http://docs.oasis-open.org/wss/2004/01/oasis-200401-wss-soap-message-security-1.0#Base64Binary"

NS_MEDIA2 = "http://www.onvif.org/ver20/media/wsdl"

SERVICE_NS = {NS_DEVICE: "device", NS_MEDIA: "media", NS_IMAGING: "imaging", NS_PTZ: "ptz", NS_MEDIA2: "media2"}


class OnvifError(Exception):
    """Lỗi có thông báo tiếng Việt để hiện thẳng lên giao diện."""


class AuthError(OnvifError):
    pass


class NotSupported(OnvifError):
    pass


# ---------------------------------------------------------------- SOAP
def soap(body, user=None, password=None, time_offset=dt.timedelta(0)):
    header = ""
    if user:
        nonce = os.urandom(16)
        created = (dt.datetime.now(dt.timezone.utc) + time_offset).strftime("%Y-%m-%dT%H:%M:%S.000Z")
        digest = base64.b64encode(hashlib.sha1(nonce + created.encode() + (password or "").encode("utf-8")).digest()).decode()
        header = (
            f'<s:Header><Security s:mustUnderstand="1" xmlns="{NS_WSSE}"><UsernameToken>'
            f"<Username>{escape(user)}</Username>"
            f'<Password Type="{PW_DIGEST}">{digest}</Password>'
            f'<Nonce EncodingType="{B64}">{base64.b64encode(nonce).decode()}</Nonce>'
            f'<Created xmlns="{NS_WSU}">{created}</Created>'
            f"</UsernameToken></Security></s:Header>"
        )
    return ('<?xml version="1.0" encoding="utf-8"?>'
            '<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope">'
            f"{header}<s:Body>{body}</s:Body></s:Envelope>").encode("utf-8")


def tag(xml, name):
    m = re.search(r"<(?:\w+:)?%s\b[^>]*>(.*?)</(?:\w+:)?%s>" % (name, name), xml, re.S)
    return m.group(1).strip() if m else ""


# Camera trong LAN hay chuyển HTTP -> HTTPS với chứng chỉ tự ký: không kiểm tra chứng chỉ
_SSL = ssl._create_unverified_context()


def _opener(url, user, password):
    mgr = urllib.request.HTTPPasswordMgrWithDefaultRealm()
    p = urllib.parse.urlsplit(url)
    for scheme in ("http", "https"):                 # tài khoản dùng được cả khi bị chuyển sang https
        mgr.add_password(None, f"{scheme}://{p.hostname}", user or "", password or "")
    mgr.add_password(None, url, user or "", password or "")
    return urllib.request.build_opener(urllib.request.HTTPSHandler(context=_SSL),
                                       urllib.request.HTTPDigestAuthHandler(mgr),
                                       urllib.request.HTTPBasicAuthHandler(mgr))


def fault_text(xml):
    reason = tag(tag(xml, "Reason"), "Text") or tag(xml, "faultstring")
    sub = " ".join(re.findall(r"<(?:\w+:)?Value>\s*(?:\w+:)?([\w.]+)\s*</", xml))
    return (reason or sub or "").strip(), sub


def post(url, body, user=None, password=None, timeout=4, time_offset=dt.timedelta(0)):
    """Gửi một lệnh SOAP tới `url`. WS-Security digest, thêm HTTP Digest/Basic nếu camera đòi."""
    req = urllib.request.Request(url, data=soap(body, user, password, time_offset), method="POST",
                                 headers={"Content-Type": "application/soap+xml; charset=utf-8"})
    try:
        with _opener(url, user, password).open(req, timeout=timeout) as r:
            return r.read().decode("utf-8", errors="ignore")
    except urllib.error.HTTPError as e:
        txt = e.read().decode("utf-8", errors="ignore") if e.fp else ""
        if e.code in (401, 403) or re.search(r"NotAuthorized|Unauthorized|FailedAuthentication", txt, re.I):
            raise AuthError("Sai tài khoản hoặc tài khoản không đủ quyền")
        if "Fault" in txt:
            reason, sub = fault_text(txt)
            if re.search(r"ActionNotSupported|NoImagingForSource|NoPTZProfile|NotSupported|InvalidArgVal|"
                         r"SettingsInvalid|NoSuchService", sub + " " + reason, re.I):
                raise NotSupported(reason or sub)
            raise OnvifError(reason or f"Lỗi HTTP {e.code}")
        raise


# ---------------------------------------------------------------- đọc XML theo local-name
def _ln(t):
    return t.rsplit("}", 1)[-1]


def parse_xml(xml):
    try:
        return ET.fromstring(xml.encode("utf-8") if isinstance(xml, str) else xml)
    except ET.ParseError as e:
        raise OnvifError(f"Camera trả về dữ liệu không đọc được ({e})")


def find(el, name):
    """Phần tử con cháu đầu tiên có local-name `name`."""
    if el is None:
        return None
    for e in el.iter():
        if e is not el and _ln(e.tag) == name:
            return e
    return None


def findall(el, name):
    return [] if el is None else [e for e in el.iter() if e is not el and _ln(e.tag) == name]


def child(el, *names):
    """Đi theo đường dẫn con trực tiếp theo local-name."""
    for n in names:
        if el is None:
            return None
        el = next((c for c in el if _ln(c.tag) == n), None)
    return el


def children(el, name):
    return [] if el is None else [c for c in el if _ln(c.tag) == name]


def text(el, *names, default=""):
    e = child(el, *names) if names else el
    return (e.text or "").strip() if e is not None and e.text else default


def num(s):
    try:
        f = float(s)
        return int(f) if f.is_integer() else f
    except (TypeError, ValueError):
        return None


def fmt(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        f = float(v)
        return str(int(f)) if f.is_integer() else ("%.6f" % f).rstrip("0").rstrip(".")
    return escape(str(v))


def rtsp_with_auth(uri, user, password):
    """Chèn tài khoản vào RTSP: rtsp://user:pass@host/... (mã hoá ký tự đặc biệt)."""
    if not uri or not user or not uri.lower().startswith("rtsp://"):
        return uri
    p = urllib.parse.urlsplit(uri)
    if "@" in p.netloc:
        return uri
    auth = urllib.parse.quote(user, safe="") + ":" + urllib.parse.quote(password or "", safe="")
    return urllib.parse.urlunsplit((p.scheme, auth + "@" + p.netloc, p.path, p.query, p.fragment))


def strip_auth(uri):
    if not uri:
        return uri
    p = urllib.parse.urlsplit(uri)
    if "@" not in p.netloc:
        return uri
    return urllib.parse.urlunsplit((p.scheme, p.netloc.rsplit("@", 1)[1], p.path, p.query, p.fragment))


# ---------------------------------------------------------------- thông số Imaging
# (khoá, nhãn, kiểu): kiểu "num" = số trong dải GetOptions, "mode" = chọn trong danh sách
PARAMS = [
    ("Brightness", "Độ sáng", "num"),
    ("Contrast", "Độ tương phản", "num"),
    ("ColorSaturation", "Độ bão hoà màu", "num"),
    ("Sharpness", "Độ nét (Sharpness)", "num"),
    ("IrCutFilter", "Lọc hồng ngoại (IrCut)", "mode"),
    ("WDR.Mode", "WDR – chế độ", "mode"),
    ("WDR.Level", "WDR – mức", "num"),
    ("BLC.Mode", "Bù sáng ngược (BLC) – chế độ", "mode"),
    ("BLC.Level", "Bù sáng ngược (BLC) – mức", "num"),
    ("Exposure.Mode", "Phơi sáng – chế độ", "mode"),
    ("Exposure.ExposureTime", "Thời gian phơi sáng (µs)", "num"),
    ("Exposure.Gain", "Gain", "num"),
    ("Exposure.Iris", "Iris", "num"),
    ("WB.Mode", "Cân bằng trắng – chế độ", "mode"),
    ("WB.CrGain", "Cân bằng trắng – Cr gain", "num"),
    ("WB.CbGain", "Cân bằng trắng – Cb gain", "num"),
    ("Focus.AutoFocusMode", "Focus – chế độ", "mode"),
]
PARAM_LABEL = {k: lbl for k, lbl, _ in PARAMS}
SHORT_NAME = {"IrCutFilter": "IrCut", "WDR.Mode": "WDR", "WDR.Level": "WDR", "BLC.Mode": "BLC",
              "BLC.Level": "BLC", "Exposure.Mode": "Exposure", "Exposure.ExposureTime": "ExposureTime",
              "Exposure.Gain": "Gain", "Exposure.Iris": "Iris", "WB.Mode": "WhiteBalance",
              "WB.CrGain": "WhiteBalance", "WB.CbGain": "WhiteBalance", "Focus.AutoFocusMode": "Focus"}
# nhóm: (tiền tố, phần tử XML, các trường theo đúng thứ tự schema, trường bắt buộc)
GROUPS = {"BLC": ("BacklightCompensation", ["Mode", "Level"], "Mode"),
          "Exposure": ("Exposure", ["Mode", "ExposureTime", "Gain", "Iris"], "Mode"),
          "Focus": ("Focus", ["AutoFocusMode"], "AutoFocusMode"),
          "WDR": ("WideDynamicRange", ["Mode", "Level"], "Mode"),
          "WB": ("WhiteBalance", ["Mode", "CrGain", "CbGain"], "Mode")}
# thứ tự phần tử trong tt:ImagingSettings20
ORDER = ["BLC", "Brightness", "ColorSaturation", "Contrast", "Exposure", "Focus", "IrCutFilter",
         "Sharpness", "WDR", "WB"]
SIMPLE = {"Brightness", "ColorSaturation", "Contrast", "Sharpness"}


def parse_imaging_settings(xml):
    root = parse_xml(xml)
    s = find(root, "ImagingSettings")
    out = {}
    if s is None:
        return out
    for k in SIMPLE:
        v = num(text(s, k))
        if v is not None:
            out[k] = v
    ir = text(s, "IrCutFilter")
    if ir:
        out["IrCutFilter"] = ir
    for pre, (el, fields, _) in GROUPS.items():
        g = child(s, el)
        if g is None:
            continue
        for f in fields:
            t = text(g, f)
            if t:
                out[f"{pre}.{f}"] = num(t) if num(t) is not None and f not in ("Mode", "AutoFocusMode") else t
    return out


def _range(el):
    if el is None:
        return None
    a, b = num(text(el, "Min")), num(text(el, "Max"))
    return {"min": a, "max": b} if a is not None and b is not None else None


def parse_imaging_options(xml):
    """Dải min/max từng thông số và danh sách chế độ: {khoá: {"min","max"} | {"modes": [...]}}."""
    root = parse_xml(xml)
    o = find(root, "ImagingOptions")
    out = {}
    if o is None:
        return out
    for k in SIMPLE:
        r = _range(child(o, k))
        if r:
            out[k] = r
    ir = [(e.text or "").strip() for e in children(o, "IrCutFilterModes")]
    if ir:
        out["IrCutFilter"] = {"modes": ir}
    for pre, el, rng in (("WDR", "WideDynamicRange", "Level"), ("BLC", "BacklightCompensation", "Level")):
        g = child(o, el)
        if g is not None:
            modes = [(e.text or "").strip() for e in children(g, "Mode")]
            if modes:
                out[f"{pre}.Mode"] = {"modes": modes}
            r = _range(child(g, rng))
            if r:
                out[f"{pre}.Level"] = r
    g = child(o, "Exposure")
    if g is not None:
        modes = [(e.text or "").strip() for e in children(g, "Mode")]
        if modes:
            out["Exposure.Mode"] = {"modes": modes}
        for f in ("ExposureTime", "Gain", "Iris"):
            r = _range(child(g, f))
            if r:
                out[f"Exposure.{f}"] = r
    g = child(o, "Focus")
    if g is not None:
        modes = [(e.text or "").strip() for e in children(g, "AutoFocusModes")]
        if modes:
            out["Focus.AutoFocusMode"] = {"modes": modes}
    g = child(o, "WhiteBalance")
    if g is not None:
        modes = [(e.text or "").strip() for e in children(g, "Mode")]
        if modes:
            out["WB.Mode"] = {"modes": modes}
        for f, key in (("YrGain", "WB.CrGain"), ("YbGain", "WB.CbGain")):
            r = _range(child(g, f))
            if r:
                out[key] = r
    return out


def build_imaging_settings(changes, current=None):
    """Dựng phần tử ImagingSettings chỉ với các trường thay đổi. Nhóm nào có thay đổi thì thêm trường
    bắt buộc (Mode) lấy từ cấu hình hiện tại, theo đúng thứ tự schema."""
    current = current or {}
    parts = []
    for item in ORDER:
        if item in GROUPS:
            el, fields, req = GROUPS[item]
            keys = [f"{item}.{f}" for f in fields]
            if not any(k in changes for k in keys):
                continue
            inner = ""
            for f, k in zip(fields, keys):
                v = changes.get(k, current.get(k) if f == req else None)
                if v is None and f == req:
                    raise NotSupported(f"Thiếu {PARAM_LABEL.get(k, k)} hiện tại")
                if v is not None:
                    inner += f"<tt:{f}>{fmt(v)}</tt:{f}>"
            parts.append(f"<tt:{el}>{inner}</tt:{el}>")
        elif item in changes:
            parts.append(f"<tt:{item}>{fmt(changes[item])}</tt:{item}>")
    return "".join(parts)


def validate_changes(changes, options, current):
    """Tách các thay đổi hợp lệ cho camera này. Trả về (hợp lệ, [ghi chú không hỗ trợ])."""
    ok, notes = {}, []
    for k, v in changes.items():
        lbl = PARAM_LABEL.get(k, k)
        grp = k.split(".")[0] if "." in k else None
        if grp and not any(c.startswith(grp + ".") for c in current):
            notes.append(f"Không hỗ trợ {SHORT_NAME.get(k, lbl)}")
            continue
        if not grp and k not in current:
            notes.append(f"Không hỗ trợ {SHORT_NAME.get(k, lbl)}")
            continue
        opt = options.get(k)
        if opt and "modes" in opt and str(v) not in opt["modes"]:
            notes.append(f"Không hỗ trợ {SHORT_NAME.get(k, lbl)}={v}")
            continue
        if opt and "min" in opt:
            try:
                fv = float(v)
            except (TypeError, ValueError):
                notes.append(f"{lbl}: giá trị không hợp lệ")
                continue
            if not (opt["min"] - 1e-9 <= fv <= opt["max"] + 1e-9):
                notes.append(f"Thông số {lbl} ngoài dải [{fmt(opt['min'])}–{fmt(opt['max'])}]")
                continue
        ok[k] = v
    # dedupe ghi chú, giữ thứ tự
    return ok, list(dict.fromkeys(notes))


def parse_move_options(xml):
    root = parse_xml(xml)
    m = find(root, "MoveOptions")
    out = {}
    if m is None:
        return out
    for mode in ("Absolute", "Relative", "Continuous"):
        g = child(m, mode)
        if g is not None:
            out[mode] = {c: _range(child(g, c)) for c in ("Position", "Distance", "Speed") if _range(child(g, c))}
    return out


# ---------------------------------------------------------------- cài đặt video (encoder)
STREAM_NAMES = ["Luồng chính", "Luồng phụ", "Luồng 3", "Luồng 4"]
ENC_LABEL = {"H264": "H.264", "H265": "H.265", "JPEG": "MJPEG", "MPEG4": "MPEG4"}
FPS_STEPS = [1, 2, 3, 5, 6, 8, 10, 12, 15, 20, 25, 30, 50, 60]


def _norm_enc(s):
    s = (s or "").upper().replace(".", "").replace("-", "")
    return {"HEVC": "H265", "AVC": "H264", "MJPEG": "JPEG"}.get(s, s)


def parse_encoder(el, api):
    """Một phần tử Configurations (Media1 hoặc Media2) -> dict chuẩn hoá + XML gốc để ghi lại."""
    res, rc = child(el, "Resolution"), child(el, "RateControl")
    c = {"api": api, "token": el.get("token", ""), "name": text(el, "Name"),
         "encoding": _norm_enc(text(el, "Encoding")),
         "width": num(text(res, "Width")) or 0, "height": num(text(res, "Height")) or 0,
         "quality": num(text(el, "Quality")), "fps": num(text(rc, "FrameRateLimit")),
         "bitrate": num(text(rc, "BitrateLimit")), "cbr": None, "gov": None,
         "_xml": ET.tostring(el, encoding="unicode")}
    if api == "media2":
        cbr = (rc.get("ConstantBitRate") if rc is not None else None) or ""
        c["cbr"] = cbr.lower() == "true" if cbr else False
        c["gov"] = num(el.get("GovLength"))
    else:
        c["gov"] = num(text(child(el, "H264"), "GovLength"))
    return c


def _fps_list(lo, hi):
    lo, hi = lo or 1, hi or 30
    vals = [v for v in FPS_STEPS if lo <= v <= hi]
    return sorted(set(vals + [hi]))


def parse_encoder_options(root, api):
    """{encoding: {res: [(w,h)], quality: (min,max), fps: [..], bitrate: (min,max)|None, gov, cbr: bool}}."""
    out = {}

    def rng(el):
        r = _range(el)
        return (r["min"], r["max"]) if r else None

    def resl(el):
        return [(num(text(r, "Width")) or 0, num(text(r, "Height")) or 0) for r in children(el, "ResolutionsAvailable")]

    if api == "media2":
        for o in findall(root, "Options"):
            enc = _norm_enc(text(o, "Encoding"))
            if not enc:
                continue
            fr = [num(x) for x in (o.get("FrameRatesSupported") or "").split() if num(x)]
            gl = [num(x) for x in (o.get("GovLengthRange") or "").split() if num(x) is not None]
            out[enc] = {"res": resl(o), "quality": rng(child(o, "QualityRange")),
                        "fps": sorted(set(fr)) or _fps_list(1, 30), "bitrate": rng(child(o, "BitrateRange")),
                        "gov": (gl[0], gl[-1]) if len(gl) >= 2 else None,
                        "cbr": (o.get("ConstantBitRateSupported") or "").lower() == "true"}
        return out
    o = find(root, "Options")
    if o is None:
        return out
    q = rng(child(o, "QualityRange"))
    ext = child(o, "Extension")
    for enc in ("H264", "JPEG", "MPEG4"):
        e = child(o, enc)
        if e is None:
            continue
        fr = rng(child(e, "FrameRateRange")) or (1, 30)
        br = rng(child(child(ext, enc), "BitrateRange")) if ext is not None else None
        out[enc] = {"res": resl(e), "quality": q, "fps": _fps_list(*fr), "bitrate": br,
                    "gov": rng(child(e, "GovLengthRange")), "cbr": False}
    return out


def _set_child(el, name, value, before=None):
    c = child(el, name)
    if c is None:
        ns = el.tag.split("}")[0] + "}" if "}" in el.tag else ""
        nsc = next((x.tag.split("}")[0] + "}" for x in el if "}" in x.tag), ns)
        c = ET.Element(nsc + name)
        idx = len(el)
        if before:
            for i, x in enumerate(el):
                if _ln(x.tag) in before:
                    idx = i
                    break
        el.insert(idx, c)
    c.text = fmt(value) if not isinstance(value, str) else value
    return c


def build_encoder_xml(cfg, ch):
    """Sửa thẳng trên XML gốc của cấu hình (giữ các trường camera tự có, đúng thứ tự schema)."""
    ns = NS_MEDIA2 if cfg["api"] == "media2" else NS_MEDIA
    el = ET.fromstring(cfg["_xml"])
    el.tag = f"{{{ns}}}Configuration"
    if "encoding" in ch:
        _set_child(el, "Encoding", ch["encoding"])
        if cfg["api"] == "media2" and el.get("Profile") and _norm_enc(ch["encoding"]) != cfg["encoding"]:
            el.set("Profile", "Main")
    res = child(el, "Resolution")
    if res is not None:
        if "width" in ch:
            _set_child(res, "Width", int(ch["width"]))
        if "height" in ch:
            _set_child(res, "Height", int(ch["height"]))
    if "quality" in ch and child(el, "Quality") is not None:
        _set_child(el, "Quality", ch["quality"])
    rc = child(el, "RateControl")
    if rc is not None:
        if "fps" in ch:
            _set_child(rc, "FrameRateLimit", ch["fps"])
        if "bitrate" in ch:
            _set_child(rc, "BitrateLimit", int(ch["bitrate"]))
        if "cbr" in ch and cfg["api"] == "media2":
            rc.set("ConstantBitRate", "true" if ch["cbr"] else "false")
    if "gov" in ch and ch["gov"]:
        if cfg["api"] == "media2":
            el.set("GovLength", str(int(ch["gov"])))
        else:
            h = child(el, "H264")
            if h is not None:
                _set_child(h, "GovLength", int(ch["gov"]))
    if cfg["api"] == "media" and ch.get("encoding") == "H264" and child(el, "H264") is None:
        h = ET.Element(f"{{{NS_TT}}}H264")
        ET.SubElement(h, f"{{{NS_TT}}}GovLength").text = str(int(ch.get("gov") or 50))
        ET.SubElement(h, f"{{{NS_TT}}}H264Profile").text = "Main"
        idx = next((i for i, x in enumerate(el) if _ln(x.tag) in ("Multicast", "SessionTimeout")), len(el))
        el.insert(idx, h)
    return ET.tostring(el, encoding="unicode")


def _nearest(values, target):
    return min(values, key=lambda v: abs(v - target)) if values else target


def recommend_encoder(cfg, opts, main=True):
    """Thông số khuyến nghị (theo bảng hướng dẫn: chất lượng cao nhất, VBR, 10–15 fps, 1–2 Mbps luồng chính).
    Trả dict changes chỉ gồm trường camera hỗ trợ."""
    encs = list(opts) or [cfg["encoding"]]
    enc = "H265" if "H265" in encs else ("H264" if "H264" in encs else cfg["encoding"])
    o = opts.get(enc) or {}
    ch = {"encoding": enc}
    res = o.get("res") or []
    if res:
        if main:
            w, h = max(res, key=lambda r: r[0] * r[1])
        else:
            near = [r for r in res if r[0] >= 640] or res
            w, h = min(near, key=lambda r: r[0] * r[1])
        ch["width"], ch["height"] = w, h
    else:
        w, h = cfg["width"], cfg["height"]
    q = o.get("quality")
    if q:
        ch["quality"] = q[1] if main else round((q[0] + q[1]) / 2, 1)
    fps = o.get("fps") or []
    target = 15 if main else 10
    ch["fps"] = max([v for v in fps if v <= target] or [_nearest(fps, target)]) if fps else target
    mp = (w * h) / 1e6
    kb = (1024 if mp <= 1.0 else 2048 if mp <= 2.2 else 3072 if mp <= 4.2 else 4096) if main else 512
    if enc == "H265":
        kb = max(256, int(kb * 0.75))
    br = o.get("bitrate")
    if br:
        kb = int(min(max(kb, br[0]), br[1]))
    ch["bitrate"] = kb
    if cfg["api"] == "media2" and o.get("cbr") is not None:
        ch["cbr"] = False                                    # VBR: ảnh tĩnh tiết kiệm, cảnh động vẫn nét
    if o.get("gov"):
        g = int(ch["fps"]) * 2
        ch["gov"] = int(min(max(g, o["gov"][0]), o["gov"][1]))
    return ch


def check_encoder(cfg, main=True):
    """So cấu hình đang chạy với khuyến nghị: [(mức, nội dung, khuyến nghị)] – mức 'warn' | 'ok'."""
    out = []
    fps, kb = cfg.get("fps") or 0, cfg.get("bitrate") or 0
    mp = cfg["width"] * cfg["height"] / 1e6
    if main and fps > 20:
        out.append(("warn", f"{fps:g} fps", "Giảm về 12–15 fps: đủ mượt cho giám sát, giảm băng thông/HDD"))
    if main and fps and fps < 8:
        out.append(("warn", f"{fps:g} fps", "Dưới 8 fps dễ giật, nên 10–15 fps"))
    hi = (1536 if mp <= 1.0 else 3072 if mp <= 2.2 else 5120 if mp <= 4.2 else 8192) if main else 1024
    if kb and kb > hi * (0.75 if cfg["encoding"] == "H265" else 1):
        out.append(("warn", f"{kb} kbps", f"Bitrate cao so với {cfg['width']}x{cfg['height']}: nên ≤ {hi} kbps"))
    if main and kb and kb < 512 and mp >= 1.0:
        out.append(("warn", f"{kb} kbps", "Bitrate thấp, hình dễ vỡ khi xem 1 ô lớn: nên 1–2 Mbps"))
    if main and cfg["encoding"] == "JPEG":
        out.append(("warn", "MJPEG", "Luồng chính MJPEG tốn băng thông, nên H.264/H.265"))
    if not main and cfg["width"] > 1280:
        out.append(("warn", f"{cfg['width']}x{cfg['height']}", "Luồng phụ nên ≤ 704x576 / 640x360 để xem nhiều ô"))
    return out


def backup_video(cam, cfgs, folder):
    """Sao lưu cấu hình encoder vào backup/<ip>_video_<thời gian>.json. Trả về đường dẫn."""
    import json
    os.makedirs(folder, exist_ok=True)
    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(folder, f"{cam.ip}_video_{ts}.json")
    n = 1
    while os.path.exists(path):
        n += 1
        path = os.path.join(folder, f"{cam.ip}_video_{ts}_{n}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump([{k: c[k] for k in ("api", "token", "stream", "_xml") if k in c} for c in cfgs], f,
                  ensure_ascii=False, indent=1)
    return path


def video_backups(ip, folder):
    return sorted(glob.glob(os.path.join(folder, f"{glob.escape(ip)}_video_*.json")), key=os.path.getmtime)


def apply_video(cam, cfg, changes, folder):
    """Sao lưu tất cả encoder -> kiểm theo Options -> ghi encoder `cfg`."""
    allc = cam.video_encoders()
    backup_video(cam, allc, folder)
    cur = next((c for c in allc if c["token"] == cfg["token"]), cfg)
    try:
        opts = cam.video_encoder_options(cur)
    except OnvifError:
        opts = {}
    notes, ok = [], dict(changes)
    enc = _norm_enc(ok.get("encoding", cur["encoding"]))
    o = opts.get(enc)
    if opts and o is None:
        raise NotSupported(f"Camera không hỗ trợ {ENC_LABEL.get(enc, enc)} cho {cur.get('stream', '')}")
    if o:
        if ("width" in ok or "encoding" in ok) and o.get("res"):
            wh = (int(ok.get("width", cur["width"])), int(ok.get("height", cur["height"])))
            if wh not in [(int(a), int(b)) for a, b in o["res"]]:
                raise NotSupported(f"Độ phân giải {wh[0]}x{wh[1]} không có trong danh sách camera hỗ trợ")
        for k in ("quality", "bitrate"):
            r = o.get(k)
            if k in ok and r and not (r[0] - 1e-9 <= float(ok[k]) <= r[1] + 1e-9):
                notes.append(f"{k} {ok[k]} ngoài dải [{fmt(r[0])}–{fmt(r[1])}], bỏ qua")
                ok.pop(k)
        if "cbr" in ok and not o.get("cbr"):
            ok.pop("cbr")
    cam.set_video_encoder(cur, ok)
    return "OK" + (f" ({'; '.join(notes)})" if notes else "")


def restore_video(cam, folder, path=None):
    """Ghi lại cấu hình encoder từ bản sao lưu (mặc định bản gần nhất)."""
    import json
    path = path or (video_backups(cam.ip, folder) or [None])[-1]
    if not path:
        raise OnvifError("Chưa có bản sao lưu cài đặt video của camera này")
    with open(path, encoding="utf-8") as f:
        saved = json.load(f)
    failed = []
    for c in saved:
        ns = NS_MEDIA2 if c["api"] == "media2" else NS_MEDIA
        el = ET.fromstring(c["_xml"])
        el.tag = f"{{{ns}}}Configuration"
        try:
            cam.set_video_encoder(c, xml=ET.tostring(el, encoding="unicode"))
        except OnvifError as e:
            failed.append(f"{c.get('stream') or c['token']}: {e}")
    return f"Đã khôi phục video ({os.path.basename(path)})" + (f", lỗi: {'; '.join(failed)}" if failed else "")


def posix_tz(offset_s=None):
    """Múi giờ máy tính dạng POSIX cho ONVIF (dấu ngược: UTC+7 -> 'GMT-07:00')."""
    if offset_s is None:
        offset_s = time.localtime().tm_gmtoff or 0
    s = "-" if offset_s >= 0 else "+"
    a = abs(int(offset_s)) // 60
    return f"GMT{s}{a // 60:02d}:{a % 60:02d}"


# ---------------------------------------------------------------- camera
class Camera:
    """Một camera ONVIF. `services` = {device, media, imaging, ptz: XAddr}."""

    def __init__(self, ip, port=80, user="", password="", timeout=4, web_port=None, xaddr=None,
                 maker="", model=""):
        self.ip, self.port, self.user, self.password = ip, int(port or 80), user or "", password or ""
        self.timeout = timeout
        self.web_port = int(web_port or 80)
        self.services = dict(xaddr or {})
        self.services.setdefault("device", f"http://{ip}:{self.port}/onvif/device_service")
        self.maker, self.model = maker or "", model or ""
        self._offset = None

    @classmethod
    def from_info(cls, d, timeout=4):
        return cls(d["ip"], d.get("port", 80), d.get("user", ""), d.get("password", ""), timeout,
                   d.get("web_port"), d.get("xaddr"), d.get("maker", ""), d.get("model", ""))

    # --- gửi lệnh ---
    def offset(self):
        if self._offset is None:
            self._offset = dt.timedelta(0)
            try:
                x = post(self.services["device"],
                         f'<GetSystemDateAndTime xmlns="{NS_DEVICE}"/>', None, None, self.timeout)
                u = find(parse_xml(x), "UTCDateTime")
                if u is not None:
                    d, t = child(u, "Date"), child(u, "Time")
                    cam = dt.datetime(int(text(d, "Year")), int(text(d, "Month")), int(text(d, "Day")),
                                      int(text(t, "Hour")), int(text(t, "Minute")), int(text(t, "Second")),
                                      tzinfo=dt.timezone.utc)
                    self._offset = cam - dt.datetime.now(dt.timezone.utc)
            except Exception:
                pass
        return self._offset

    # --- giờ thiết bị ---
    def get_time(self):
        """Đọc giờ: {utc (datetime UTC hoặc None), type ('Manual'|'NTP'), tz (POSIX TZ), dst (bool)}."""
        x = post(self.services["device"], f'<GetSystemDateAndTime xmlns="{NS_DEVICE}"/>', None, None, self.timeout)
        r = parse_xml(x)
        u, utc = find(r, "UTCDateTime"), None
        if u is not None:
            d, t = child(u, "Date"), child(u, "Time")
            utc = dt.datetime(int(text(d, "Year")), int(text(d, "Month")), int(text(d, "Day")),
                              int(text(t, "Hour")), int(text(t, "Minute")), int(text(t, "Second")),
                              tzinfo=dt.timezone.utc)
        return {"utc": utc, "type": text(find(r, "DateTimeType")) or "Manual",
                "tz": text(find(r, "TZ")), "dst": text(find(r, "DaylightSavings")).lower() == "true"}

    def get_ntp(self):
        """Danh sách máy chủ NTP đang đặt (thủ công hoặc DHCP)."""
        r = parse_xml(self.call("device", f'<GetNTP xmlns="{NS_DEVICE}"/>'))
        out = []
        for h in findall(r, "NTPManual") + findall(r, "NTPFromDHCP"):
            v = text(h, "IPv4Address") or text(h, "DNSname") or text(h, "IPv6Address")
            if v:
                out.append(v)
        return out

    def set_time(self, utc, tz=None, dst=None, mode="Manual"):
        """Đặt giờ thiết bị. mode='Manual': ghi `utc`; mode='NTP': chuyển sang tự lấy giờ NTP.
        tz/dst None = giữ nguyên múi giờ thiết bị đang đặt."""
        if tz is None or dst is None:
            try:
                cur = self.get_time()
            except Exception:
                cur = {"tz": "", "dst": False}
            tz = cur["tz"] if tz is None else tz
            dst = cur["dst"] if dst is None else dst
        tz = tz or posix_tz()
        body = (f'<SetSystemDateAndTime xmlns="{NS_DEVICE}"><DateTimeType>{mode}</DateTimeType>'
                f'<DaylightSavings>{"true" if dst else "false"}</DaylightSavings>'
                f'<TimeZone><TZ xmlns="{NS_TT}">{escape(tz)}</TZ></TimeZone>')
        if mode == "Manual":
            u = utc.astimezone(dt.timezone.utc)
            body += (f'<UTCDateTime><Date xmlns="{NS_TT}"><Year>{u.year}</Year><Month>{u.month}</Month><Day>{u.day}</Day>'
                     f'</Date><Time xmlns="{NS_TT}"><Hour>{u.hour}</Hour><Minute>{u.minute}</Minute>'
                     f'<Second>{u.second}</Second></Time></UTCDateTime>')
        self.call("device", body + "</SetSystemDateAndTime>")
        self._offset = None                      # giờ đổi -> tính lại độ lệch cho WS-Security

    def set_ntp(self, server):
        kind = "IPv4" if re.fullmatch(r"\d+\.\d+\.\d+\.\d+", server.strip()) else "DNS"
        el = "IPv4Address" if kind == "IPv4" else "DNSname"
        self.call("device", f'<SetNTP xmlns="{NS_DEVICE}"><FromDHCP>false</FromDHCP><NTPManual>'
                            f'<Type xmlns="{NS_TT}">{kind}</Type><{el} xmlns="{NS_TT}">{escape(server.strip())}</{el}>'
                            f'</NTPManual></SetNTP>')

    def call(self, service, body):
        url = self.services.get(service)
        if not url:
            raise NotSupported({"imaging": "Camera không có dịch vụ Imaging",
                                "ptz": "Camera không có PTZ",
                                "media": "Camera không có dịch vụ Media"}.get(service, f"Không có dịch vụ {service}"))
        return post(url, body, self.user, self.password, self.timeout, self.offset())

    def _fix(self, xaddr):
        """Giữ đường dẫn + cổng camera báo, nhưng dùng IP mình đang nói chuyện (camera sau NAT hay báo sai IP)."""
        try:
            p = urllib.parse.urlsplit(xaddr.strip().split()[0])
            port = p.port or 80
            return urllib.parse.urlunsplit((p.scheme or "http", f"{self.ip}:{port}", p.path, p.query, ""))
        except Exception:
            return xaddr

    def discover(self):
        found = {}
        try:
            x = self.call("device", f'<GetServices xmlns="{NS_DEVICE}"><IncludeCapability>false</IncludeCapability></GetServices>')
            for s in findall(parse_xml(x), "Service"):
                key = SERVICE_NS.get(text(s, "Namespace"))
                xa = text(s, "XAddr")
                if key and xa:
                    found[key] = self._fix(xa)
        except AuthError:
            raise
        except Exception:
            pass
        if len(found) <= 1:
            try:
                x = self.call("device", f'<GetCapabilities xmlns="{NS_DEVICE}"><Category>All</Category></GetCapabilities>')
                caps = find(parse_xml(x), "Capabilities")
                for el, key in (("Device", "device"), ("Media", "media"), ("Imaging", "imaging"), ("PTZ", "ptz")):
                    xa = text(child(caps, el), "XAddr")
                    if xa and key not in found:
                        found[key] = self._fix(xa)
            except AuthError:
                raise
            except Exception:
                pass
        if "device" in found:
            found["device"] = self.services["device"]   # giữ đúng URL đã đăng nhập được
        self.services.update(found)
        return self.services

    def device_info(self):
        r = parse_xml(self.call("device", f'<GetDeviceInformation xmlns="{NS_DEVICE}"/>'))
        info = {"maker": text(find(r, "Manufacturer")), "model": text(find(r, "Model")),
                "firmware": text(find(r, "FirmwareVersion")), "serial": text(find(r, "SerialNumber"))}
        self.maker, self.model = info["maker"] or self.maker, info["model"] or self.model
        return info

    # --- Media ---
    def profiles(self):
        r = parse_xml(self.call("media", f'<GetProfiles xmlns="{NS_MEDIA}"/>'))
        out = []
        for p in findall(r, "Profiles"):
            ve = child(p, "VideoEncoderConfiguration")
            res = child(ve, "Resolution")
            w, h = num(text(res, "Width")) or 0, num(text(res, "Height")) or 0
            out.append({"token": p.get("token", ""), "name": text(p, "Name"), "w": w, "h": h,
                        "encoding": text(ve, "Encoding"),
                        "vs_token": text(child(p, "VideoSourceConfiguration"), "SourceToken"),
                        "ptz": child(p, "PTZConfiguration") is not None})
        return out

    def stream_uri(self, token):
        body = (f'<GetStreamUri xmlns="{NS_MEDIA}"><StreamSetup><Stream xmlns="{NS_TT}">RTP-Unicast</Stream>'
                f'<Transport xmlns="{NS_TT}"><Protocol>RTSP</Protocol></Transport></StreamSetup>'
                f"<ProfileToken>{escape(token)}</ProfileToken></GetStreamUri>")
        return text(find(parse_xml(self.call("media", body)), "Uri"))

    def snapshot_uri(self, token):
        body = f'<GetSnapshotUri xmlns="{NS_MEDIA}"><ProfileToken>{escape(token)}</ProfileToken></GetSnapshotUri>'
        return text(find(parse_xml(self.call("media", body)), "Uri"))

    def video_sources(self):
        r = parse_xml(self.call("media", f'<GetVideoSources xmlns="{NS_MEDIA}"/>'))
        return [e.get("token", "") for e in findall(r, "VideoSources")]

    # --- Imaging ---
    def imaging_raw(self, vs):
        return self.call("imaging", f'<GetImagingSettings xmlns="{NS_IMAGING}"><VideoSourceToken>{escape(vs)}'
                                    f"</VideoSourceToken></GetImagingSettings>")

    def imaging_settings(self, vs):
        return parse_imaging_settings(self.imaging_raw(vs))

    def imaging_options(self, vs):
        return parse_imaging_options(self.call("imaging", f'<GetOptions xmlns="{NS_IMAGING}"><VideoSourceToken>'
                                                          f"{escape(vs)}</VideoSourceToken></GetOptions>"))

    def set_imaging(self, vs, changes, current=None, persist=True):
        inner = build_imaging_settings(changes, current)
        if not inner:
            return
        self.call("imaging", f'<SetImagingSettings xmlns="{NS_IMAGING}" xmlns:tt="{NS_TT}">'
                             f"<VideoSourceToken>{escape(vs)}</VideoSourceToken>"
                             f"<ImagingSettings>{inner}</ImagingSettings>"
                             f"<ForcePersistence>{'true' if persist else 'false'}</ForcePersistence>"
                             f"</SetImagingSettings>")

    def move_options(self, vs):
        return parse_move_options(self.call("imaging", f'<GetMoveOptions xmlns="{NS_IMAGING}"><VideoSourceToken>'
                                                       f"{escape(vs)}</VideoSourceToken></GetMoveOptions>"))

    def focus_move(self, vs, mode="Continuous", value=0.5, speed=None):
        """mode: Continuous (value = tốc độ, âm = gần), Relative (value = khoảng), Absolute (value = vị trí)."""
        field = {"Continuous": "Speed", "Relative": "Distance", "Absolute": "Position"}[mode]
        inner = f"<tt:{field}>{fmt(value)}</tt:{field}>"
        if speed is not None and mode != "Continuous":
            inner += f"<tt:Speed>{fmt(speed)}</tt:Speed>"
        self.call("imaging", f'<Move xmlns="{NS_IMAGING}" xmlns:tt="{NS_TT}"><VideoSourceToken>{escape(vs)}'
                             f"</VideoSourceToken><Focus><tt:{mode}>{inner}</tt:{mode}></Focus></Move>")

    def focus_continuous(self, vs, frac):
        """Focus liên tục, tốc độ = frac (−1..1) × tốc độ tối đa camera báo (có camera dùng −100..100)."""
        if getattr(self, "_focus_max", None) is None:
            try:
                rng = (self.move_options(vs).get("Continuous") or {}).get("Speed") or {}
                self._focus_max = float(rng.get("max") or 1.0)
            except OnvifError:
                self._focus_max = 1.0
        self.focus_move(vs, "Continuous", round(frac * self._focus_max, 3))

    def focus_stop(self, vs):
        self.call("imaging", f'<Stop xmlns="{NS_IMAGING}"><VideoSourceToken>{escape(vs)}</VideoSourceToken></Stop>')

    # --- PTZ ---
    def ptz_continuous(self, profile, pan=0.0, tilt=0.0, zoom=0.0):
        vel = ""
        if pan or tilt:
            vel += f'<tt:PanTilt x="{fmt(pan)}" y="{fmt(tilt)}"/>'
        if zoom:
            vel += f'<tt:Zoom x="{fmt(zoom)}"/>'
        self.call("ptz", f'<ContinuousMove xmlns="{NS_PTZ}" xmlns:tt="{NS_TT}"><ProfileToken>{escape(profile)}'
                         f"</ProfileToken><Velocity>{vel}</Velocity></ContinuousMove>")

    def ptz_stop(self, profile, pantilt=True, zoom=True):
        self.call("ptz", f'<Stop xmlns="{NS_PTZ}"><ProfileToken>{escape(profile)}</ProfileToken>'
                         f"<PanTilt>{fmt(pantilt)}</PanTilt><Zoom>{fmt(zoom)}</Zoom></Stop>")

    def ptz_relative(self, profile, pan=None, tilt=None, zoom=None):
        """Chỉ gửi trục được cho (camera chỉ có zoom sẽ từ chối PanTilt)."""
        tr = ""
        if pan is not None or tilt is not None:
            tr += f'<tt:PanTilt x="{fmt(pan or 0)}" y="{fmt(tilt or 0)}"/>'
        if zoom is not None:
            tr += f'<tt:Zoom x="{fmt(zoom)}"/>'
        self.call("ptz", f'<RelativeMove xmlns="{NS_PTZ}" xmlns:tt="{NS_TT}"><ProfileToken>{escape(profile)}'
                         f"</ProfileToken><Translation>{tr}</Translation></RelativeMove>")

    def ptz_absolute(self, profile, pan=None, tilt=None, zoom=None):
        pos = ""
        if pan is not None and tilt is not None:
            pos += f'<tt:PanTilt x="{fmt(pan)}" y="{fmt(tilt)}"/>'
        if zoom is not None:
            pos += f'<tt:Zoom x="{fmt(zoom)}"/>'
        self.call("ptz", f'<AbsoluteMove xmlns="{NS_PTZ}" xmlns:tt="{NS_TT}"><ProfileToken>{escape(profile)}'
                         f"</ProfileToken><Position>{pos}</Position></AbsoluteMove>")

    def ptz_spaces(self):
        """Không gian PTZ camera khai báo (GetNodes): {"pantilt": bool, "zoom_abs", "zoom_rel", "zoom_cont"}."""
        r = parse_xml(self.call("ptz", f'<GetNodes xmlns="{NS_PTZ}"/>'))
        names = {_ln(e.tag) for sp in findall(r, "SupportedPTZSpaces") for e in sp}
        return {"pantilt": any("PanTilt" in n for n in names),
                "zoom_abs": "AbsoluteZoomPositionSpace" in names,
                "zoom_rel": "RelativeZoomTranslationSpace" in names,
                "zoom_cont": "ContinuousZoomVelocitySpace" in names}

    def ptz_status(self, profile):
        r = parse_xml(self.call("ptz", f'<GetStatus xmlns="{NS_PTZ}"><ProfileToken>{escape(profile)}</ProfileToken></GetStatus>'))
        pos = find(r, "Position")
        pt, z = child(pos, "PanTilt"), child(pos, "Zoom")
        return {"pan": num(pt.get("x")) if pt is not None else None,
                "tilt": num(pt.get("y")) if pt is not None else None,
                "zoom": num(z.get("x")) if z is not None else None,
                "moving": text(find(r, "MoveStatus"), "PanTilt") or text(find(r, "MoveStatus"))}

    def ptz_home(self, profile):
        self.call("ptz", f'<GotoHomePosition xmlns="{NS_PTZ}"><ProfileToken>{escape(profile)}</ProfileToken></GotoHomePosition>')

    def ptz_presets(self, profile):
        r = parse_xml(self.call("ptz", f'<GetPresets xmlns="{NS_PTZ}"><ProfileToken>{escape(profile)}</ProfileToken></GetPresets>'))
        return [{"token": p.get("token", ""), "name": text(p, "Name")} for p in findall(r, "Preset")]

    def ptz_goto_preset(self, profile, token):
        self.call("ptz", f'<GotoPreset xmlns="{NS_PTZ}"><ProfileToken>{escape(profile)}</ProfileToken>'
                         f"<PresetToken>{escape(token)}</PresetToken></GotoPreset>")

    def ptz_set_preset(self, profile, name, token=None):
        t = f"<PresetToken>{escape(token)}</PresetToken>" if token else ""
        r = self.call("ptz", f'<SetPreset xmlns="{NS_PTZ}"><ProfileToken>{escape(profile)}</ProfileToken>'
                             f"<PresetName>{escape(name)}</PresetName>{t}</SetPreset>")
        return text(find(parse_xml(r), "PresetToken")) or token

    def ptz_remove_preset(self, profile, token):
        self.call("ptz", f'<RemovePreset xmlns="{NS_PTZ}"><ProfileToken>{escape(profile)}</ProfileToken>'
                         f"<PresetToken>{escape(token)}</PresetToken></RemovePreset>")

    # --- Cài đặt video (encoder) ---
    def _media_api(self):
        """'media2' nếu camera có Media2 (H.265, CBR/VBR), không thì 'media'. Camera lưu từ bản cũ chưa có
        địa chỉ media2 thì dò dịch vụ một lần."""
        if "media2" not in self.services and not getattr(self, "_rediscovered", False):
            self._rediscovered = True
            try:
                self.discover()
            except AuthError:
                raise
            except Exception:
                pass
        return "media2" if self.services.get("media2") else "media"

    def video_encoders(self):
        """Danh sách cấu hình encoder, sắp từ độ phân giải lớn -> nhỏ (luồng chính, luồng phụ, luồng 3…)."""
        api = self._media_api()
        ns = NS_MEDIA2 if api == "media2" else NS_MEDIA
        r = parse_xml(self.call(api, f'<GetVideoEncoderConfigurations xmlns="{ns}"/>'))
        out = [parse_encoder(c, api) for c in findall(r, "Configurations")]
        out.sort(key=lambda c: -(c["width"] * c["height"]))
        for i, c in enumerate(out):
            c["stream"] = STREAM_NAMES[i] if i < len(STREAM_NAMES) else f"Luồng {i + 1}"
        return out

    def video_encoder_options(self, cfg):
        api = cfg["api"]
        ns = NS_MEDIA2 if api == "media2" else NS_MEDIA
        r = parse_xml(self.call(api, f'<GetVideoEncoderConfigurationOptions xmlns="{ns}"><ConfigurationToken>'
                                     f'{escape(cfg["token"])}</ConfigurationToken></GetVideoEncoderConfigurationOptions>'))
        return parse_encoder_options(r, api)

    def set_video_encoder(self, cfg, changes=None, xml=None):
        """Ghi cấu hình encoder. changes: {encoding, width, height, quality, fps, bitrate, cbr, gov}.
        xml: ghi nguyên văn một cấu hình đã sao lưu (khôi phục)."""
        api = cfg["api"]
        ns = NS_MEDIA2 if api == "media2" else NS_MEDIA
        body = xml if xml is not None else build_encoder_xml(cfg, changes or {})
        tail = "" if api == "media2" else "<ForcePersistence>true</ForcePersistence>"
        self.call(api, f'<SetVideoEncoderConfiguration xmlns="{ns}">{body}{tail}</SetVideoEncoderConfiguration>')

    # --- HTTP/CGI ---
    def http_get(self, path_or_url, timeout=None):
        url = path_or_url if "://" in path_or_url else f"http://{self.ip}:{self.web_port}{path_or_url}"
        req = urllib.request.Request(url, headers={"User-Agent": "QuetCamera"})
        with _opener(url, self.user, self.password).open(req, timeout=timeout or self.timeout) as r:
            return r.status, r.read()


# ---------------------------------------------------------------- tác vụ cấp cao
def backup_imaging(cam, vs, folder):
    """Lưu XML GetImagingSettings hiện tại vào backup/<ip>_<yyyymmdd_HHMMSS>.xml. Trả về đường dẫn."""
    xml = cam.imaging_raw(vs)
    os.makedirs(folder, exist_ok=True)
    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(folder, f"{cam.ip}_{ts}.xml")
    n = 1
    while os.path.exists(path):
        n += 1
        path = os.path.join(folder, f"{cam.ip}_{ts}_{n}.xml")
    with open(path, "w", encoding="utf-8") as f:
        f.write(xml)
    return path, parse_imaging_settings(xml)


def latest_backup(ip, folder):
    files = sorted(glob.glob(os.path.join(folder, f"{glob.escape(ip)}_*.xml")), key=os.path.getmtime)
    return files[-1] if files else None


def apply_imaging(cam, vs, changes, backup_folder):
    """Sao lưu → kiểm dải theo GetOptions của chính camera → ghi các trường được chọn.
    Trả về chuỗi kết quả: 'OK', 'OK (Không hỗ trợ IrCut)', hoặc ném OnvifError."""
    if not vs:
        raise NotSupported("Camera không có dịch vụ Imaging")
    _, current = backup_imaging(cam, vs, backup_folder)
    try:
        options = cam.imaging_options(vs)
    except OnvifError:
        options = {}
    ok, notes = validate_changes(changes, options, current)
    if not ok:
        raise NotSupported("; ".join(notes) or "Không có thông số nào để ghi")
    cam.set_imaging(vs, ok, current)
    return "OK" + (f" ({'; '.join(notes)})" if notes else "")


def imaging_backups(ip, folder):
    """Các bản sao lưu hình ảnh của camera, cũ -> mới: [(đường dẫn, thời điểm)]."""
    files = sorted(glob.glob(os.path.join(folder, f"{glob.escape(ip)}_*.xml")), key=os.path.getmtime)
    return [(p, dt.datetime.fromtimestamp(os.path.getmtime(p))) for p in files]


def original_backup(ip, folder):
    """Bản sao lưu đầu tiên = cấu hình trước lần chỉnh đầu tiên bằng app."""
    b = imaging_backups(ip, folder)
    return b[0][0] if b else None


def restore_imaging(cam, vs, backup_folder, path=None):
    """Ghi lại cấu hình hình ảnh từ bản sao lưu `path` (mặc định: bản gần nhất)."""
    path = path or latest_backup(cam.ip, backup_folder)
    if not path:
        raise OnvifError("Chưa có bản sao lưu của camera này")
    with open(path, encoding="utf-8") as f:
        old = parse_imaging_settings(f.read())
    if not old:
        raise OnvifError("Bản sao lưu không đọc được")
    try:
        cam.set_imaging(vs, old, old)
        return f"Đã khôi phục ({os.path.basename(path)})"
    except OnvifError:
        pass
    # ghi cả gói bị từ chối -> ghi từng nhóm, báo nhóm nào không ghi được
    failed = []
    for item in ORDER:
        part = {k: v for k, v in old.items() if k == item or k.startswith(item + ".")}
        if not part:
            continue
        try:
            cam.set_imaging(vs, part, old)
        except OnvifError:
            failed.append(SHORT_NAME.get(next(iter(part)), item))
    return f"Đã khôi phục ({os.path.basename(path)})" + (f", không ghi được: {', '.join(failed)}" if failed else "")


def _maker_key(cam):
    m = f"{cam.maker} {cam.model}".lower()
    if any(k in m for k in ("dahua", "honeywell")) or re.search(r"\bhed", m) or m.strip().startswith("hed"):
        return "dahua"
    if "vivotek" in m:
        return "vivotek"
    return ""


DEFAULT_RTSP = {
    "vivotek": ("/live1s1.sdp", "/live1s2.sdp"),
    "dahua": ("/cam/realmonitor?channel=1&subtype=0", "/cam/realmonitor?channel=1&subtype=1"),
}

CGI_AUTOFOCUS = {
    "dahua": "/cgi-bin/devVideoInput.cgi?action=autoFocus",
    "vivotek": "/cgi-bin/admin/remotefocus.cgi?function=auto",
}


def cgi_ok(status, body):
    t = body.decode("utf-8", errors="ignore").strip().lower()
    return status == 200 and not re.search(r"error|invalid|not support|unsupport|bad request|forbidden", t)


def auto_focus(cam, vs, backup_folder, wait=3.0):
    """Auto Focus 1 lần. Thử lần lượt và dừng ở cách đầu tiên chạy được.
    Trả về (True, cách đã dùng) hoặc (False, lý do)."""
    tried = []
    if vs and cam.services.get("imaging"):
        try:
            cur = cam.imaging_settings(vs)
            if "Focus.AutoFocusMode" in cur:
                backup_imaging(cam, vs, backup_folder)
                orig = cur["Focus.AutoFocusMode"]
                if orig.upper() == "AUTO":
                    # đang AUTO: gửi lại AUTO không làm gì -> MANUAL rồi AUTO để camera lấy nét lại
                    cam.set_imaging(vs, {"Focus.AutoFocusMode": "MANUAL"}, cur, persist=False)
                    time.sleep(0.3)
                    cam.set_imaging(vs, {"Focus.AutoFocusMode": "AUTO"}, cur, persist=False)
                    time.sleep(wait)
                    return True, "ONVIF: MANUAL → AUTO (camera vốn để AUTO)"
                cam.set_imaging(vs, {"Focus.AutoFocusMode": "AUTO"}, cur, persist=False)
                time.sleep(wait)
                cam.set_imaging(vs, {"Focus.AutoFocusMode": orig}, cur, persist=False)
                return True, f"ONVIF: AUTO {wait:g} s rồi trả về {orig}"
            tried.append("ONVIF: camera không có Focus")
        except AuthError:
            raise
        except (OnvifError, OSError) as e:
            tried.append(f"ONVIF: {e}")
    else:
        tried.append("ONVIF: không có dịch vụ Imaging")
    key = _maker_key(cam)
    if key:
        try:
            status, body = cam.http_get(CGI_AUTOFOCUS[key])
            if cgi_ok(status, body):
                return True, f"CGI {key.capitalize()}"
            tried.append(f"CGI {key}: camera trả lời không hỗ trợ")
        except urllib.error.HTTPError as e:
            tried.append(f"CGI {key}: " + ("sai tài khoản" if e.code in (401, 403) else
                                           f"không hỗ trợ (HTTP {e.code})"))
        except OSError as e:
            tried.append(f"CGI {key}: {e}")
    return False, "Không hỗ trợ Auto Focus (" + "; ".join(tried) + ")"


def enrich(ip, port, user, password, web_port=None, timeout=4):
    """Đọc đủ thông tin cho CameraStore: dịch vụ, profile chính/phụ, URI luồng, có Imaging/Focus/PTZ."""
    cam = Camera(ip, port, user, password, timeout, web_port)
    cam.discover()
    info = {"ip": ip, "port": int(port), "web_port": cam.web_port, "user": user, "password": password}
    try:
        info.update(cam.device_info())
    except AuthError:
        raise
    except OnvifError:
        pass
    profs = []
    try:
        profs = [p for p in cam.profiles() if p["token"]]
    except AuthError:
        raise
    except Exception:
        pass
    vs = ""
    if profs:
        main = max(profs, key=lambda p: p["w"] * p["h"])
        sub = min(profs, key=lambda p: p["w"] * p["h"]) if len(profs) > 1 else main
        info.update(main_token=main["token"], sub_token=sub["token"],
                    main_res=f"{main['w']}x{main['h']}", sub_res=f"{sub['w']}x{sub['h']}")
        for key, p in (("main_uri", main), ("sub_uri", sub)):
            try:
                info[key] = strip_auth(cam.stream_uri(p["token"]))
            except Exception:
                pass
        try:
            info["snapshot_uri"] = cam.snapshot_uri(sub["token"]) or cam.snapshot_uri(main["token"])
        except Exception:
            pass
        vs = main["vs_token"]
        has_ptz_cfg = bool(cam.services.get("ptz")) and any(p["ptz"] for p in profs)
        info["ptz"] = has_ptz_cfg
        if has_ptz_cfg:
            try:
                sp = cam.ptz_spaces()
                info["ptz"] = sp["pantilt"]           # chỉ hiện bàn phím PTZ khi camera xoay được
                if sp["zoom_abs"] or sp["zoom_rel"] or sp["zoom_cont"]:
                    info.update(optical_zoom=True, zoom_via="onvif_ptz",
                                zoom_caps={"abs": sp["zoom_abs"], "rel": sp["zoom_rel"], "cont": sp["zoom_cont"]})
            except AuthError:
                raise
            except Exception:
                pass
    if not info.get("main_uri"):
        key = _maker_key(cam)
        if key in DEFAULT_RTSP:
            main, sub = DEFAULT_RTSP[key]
            info.update(main_uri=f"rtsp://{ip}:554{main}", sub_uri=f"rtsp://{ip}:554{sub}",
                        stream_note="RTSP mặc định của hãng (camera không trả profile ONVIF)")
    if not vs:
        try:
            vs = (cam.video_sources() or [""])[0]
        except Exception:
            vs = ""
    info["vs_token"] = vs
    info["imaging"] = bool(cam.services.get("imaging") and vs)
    focus = False
    if info["imaging"]:
        try:
            focus = bool(cam.move_options(vs))
        except Exception:
            pass
        if not focus:
            try:
                focus = "Focus.AutoFocusMode" in cam.imaging_settings(vs)
            except Exception:
                pass
    info["focus"] = focus
    info.setdefault("ptz", False)
    if not info.get("optical_zoom"):
        via = detect_cgi_zoom(cam)
        info.update(optical_zoom=bool(via), zoom_via=via or "", zoom_caps={})
    info["xaddr"] = dict(cam.services)
    return info


# ---------------------------------------------------------------- zoom quang (ống kính motor / PTZ)
CGI_ZOOM = {
    # kiểm chứng trên thiết bị thật trước khi tin (xem CHANGELOG): lệnh sai thì camera ghi "không zoom quang qua CGI"
    "dahua": {"caps": "/cgi-bin/devVideoInput.cgi?action=getCaps",
              "status": "/cgi-bin/devVideoInput.cgi?action=getFocusStatus",
              "move": "/cgi-bin/devVideoInput.cgi?action=adjustFocusContinuously&focus=0&zoom={v}",
              "goto": "/cgi-bin/devVideoInput.cgi?action=adjustFocus&focus={f}&zoom={z}"},
    "vivotek": {"caps": "/cgi-bin/admin/getparam.cgi?capability_image_c0_remotefocus",
                "move": "/cgi-bin/admin/remotefocus.cgi?function=zoom&direction={d}&position=5"},
}


def detect_cgi_zoom(cam):
    """Ống kính motor không khai báo PTZ: thử CGI của hãng. Trả về "dahua_cgi" | "vivotek_cgi" | ""."""
    key = _maker_key(cam)
    spec = CGI_ZOOM.get(key)
    if not spec:
        return ""
    try:
        status, body = cam.http_get(spec["caps"], timeout=3)
    except Exception:
        return ""
    t = body.decode("utf-8", errors="ignore")
    if status != 200:
        return ""
    if key == "dahua" and re.search(r"Zoom\w*\s*=\s*(true|1)", t, re.I):
        return "dahua_cgi"
    if key == "vivotek" and re.search(r"remotefocus\s*=\s*'?[1-9]", t, re.I):
        return "vivotek_cgi"
    return ""


def parse_kv(text_):
    """Dòng 'a.b.c=giá trị' của CGI Dahua -> dict."""
    out = {}
    for line in text_.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


class OpticalZoom:
    """Điều khiển zoom quang một camera. step(n): n nấc (+ = tele, - = wide). position(): 0..1 hoặc None."""

    STEP = 0.05          # RelativeMove mỗi nấc
    PULSE = 0.2          # ContinuousMove mỗi nấc (giây)
    SPEED = 0.5

    def __init__(self, cam, info):
        self.cam, self.info = cam, info
        self.via = info.get("zoom_via") or ""
        self.caps = info.get("zoom_caps") or {}
        self.profile = info.get("main_token") or ""
        self.zoom_time = 0.0       # tổng thời gian zoom liên tục (dùng để trả lại khi không có lệnh tuyệt đối)

    @property
    def available(self):
        return bool(self.info.get("optical_zoom") and self.via)

    def position(self):
        try:
            if self.via == "onvif_ptz":
                return self.cam.ptz_status(self.profile).get("zoom")
            if self.via == "dahua_cgi":
                st, body = self.cam.http_get(CGI_ZOOM["dahua"]["status"], timeout=3)
                kv = parse_kv(body.decode("utf-8", errors="ignore"))
                z = next((v for k, v in kv.items() if k.lower().endswith("zoom")), None)
                return float(z) if z is not None else None
        except Exception:
            return None
        return None

    def focus_value(self):
        if self.via == "dahua_cgi":
            try:
                st, body = self.cam.http_get(CGI_ZOOM["dahua"]["status"], timeout=3)
                kv = parse_kv(body.decode("utf-8", errors="ignore"))
                f = next((v for k, v in kv.items() if k.lower().endswith("focus")), None)
                return float(f) if f is not None else None
            except Exception:
                return None
        return None

    def can_goto(self):
        return (self.via == "onvif_ptz" and self.caps.get("abs")) or self.via == "dahua_cgi"

    def _pulse(self, direction, seconds):
        v = self.SPEED * (1 if direction > 0 else -1)
        if self.via == "onvif_ptz":
            self.cam.ptz_continuous(self.profile, zoom=v)
            time.sleep(seconds)
            self.cam.ptz_stop(self.profile, pantilt=False, zoom=True)
        elif self.via == "dahua_cgi":
            self.cam.http_get(CGI_ZOOM["dahua"]["move"].format(v=fmt(v)))
            time.sleep(seconds)
            self.cam.http_get(CGI_ZOOM["dahua"]["move"].format(v=0))
        elif self.via == "vivotek_cgi":
            d = "tele" if direction > 0 else "wide"
            for _ in range(max(1, round(seconds / self.PULSE))):
                self.cam.http_get(CGI_ZOOM["vivotek"]["move"].format(d=d))
        self.zoom_time += seconds * (1 if direction > 0 else -1)

    def step(self, n):
        if not n:
            return
        if self.via == "onvif_ptz" and self.caps.get("rel"):
            self.cam.ptz_relative(self.profile, zoom=self.STEP * n)
        else:
            self._pulse(n, self.PULSE * abs(n))

    def stop(self):
        if self.via == "onvif_ptz":
            self.cam.ptz_stop(self.profile, pantilt=False, zoom=True)
        elif self.via == "dahua_cgi":
            self.cam.http_get(CGI_ZOOM["dahua"]["move"].format(v=0))

    def goto(self, zoom, focus=None):
        if self.via == "onvif_ptz" and self.caps.get("abs"):
            self.cam.ptz_absolute(self.profile, zoom=zoom)
            return True
        if self.via == "dahua_cgi":
            f = focus if focus is not None else (self.focus_value() or 0)
            self.cam.http_get(CGI_ZOOM["dahua"]["goto"].format(f=fmt(f), z=fmt(zoom)))
            return True
        return False

    def undo_by_time(self):
        """Không có lệnh tuyệt đối: zoom ngược đúng tổng thời gian đã zoom."""
        t = self.zoom_time
        if abs(t) > 0.01:
            self._pulse(-1 if t > 0 else 1, abs(t))
        self.zoom_time = 0.0
