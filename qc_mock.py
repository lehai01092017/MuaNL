# -*- coding: utf-8 -*-
"""Camera ONVIF giả (http.server, thư viện chuẩn) + video/ảnh thử tổng hợp.
Dùng cho pytest (tests/mock_onvif.py) và cho `QuetCamera.py --selftest`.

kind: "motor"   – Imaging có Focus (AutoFocusMode MANUAL) + Move liên tục
      "dahua"   – Imaging không có Focus, Auto Focus qua CGI devVideoInput.cgi
      "vivotek" – Imaging không có Focus, Auto Focus qua CGI remotefocus.cgi
      "fixed"   – ống kính cố định, không Auto Focus được
"""
import base64
import datetime as dt
import hashlib
import os
import re
import threading
import time
import xml.etree.ElementTree as ET
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import qc_onvif as O

FAULT = ('<?xml version="1.0" encoding="utf-8"?><s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
         'xmlns:ter="http://www.onvif.org/ver10/error"><s:Body><s:Fault><s:Code><s:Value>s:{code}</s:Value>'
         '<s:Subcode><s:Value>ter:{sub}</s:Value></s:Subcode></s:Code><s:Reason><s:Text xml:lang="en">{reason}'
         '</s:Text></s:Reason></s:Fault></s:Body></s:Envelope>')


def envelope(body):
    return ('<?xml version="1.0" encoding="utf-8"?><s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" '
            f'xmlns:tt="{O.NS_TT}" xmlns:tds="{O.NS_DEVICE}" xmlns:trt="{O.NS_MEDIA}" '
            f'xmlns:timg="{O.NS_IMAGING}" xmlns:tptz="{O.NS_PTZ}"><s:Body>{body}</s:Body></s:Envelope>')


class _FastServer(ThreadingHTTPServer):
    """Bỏ socket.getfqdn() khi bind (tra DNS ngược 127.0.0.x mất ~4,5 s trên Windows)."""

    def server_bind(self):
        import socketserver
        socketserver.TCPServer.server_bind(self)
        host, port = self.server_address[:2]
        self.server_name, self.server_port = host, port


class MockCamera:
    def __init__(self, host="127.0.0.1", port=0, kind="motor", ptz=False, maker=None, model=None,
                 user="admin", password="test123", main_uri="", sub_uri="", snapshot=b"", mac="00:11:22:33:44:55",
                 zoom=False, zoom_pos=0.0, no_position=False, no_relative=False, media2=True, nvr=None,
                 clock_offset=0.0):
        """ptz=True: xoay + zoom. zoom=True: chỉ zoom (ống kính motor khai báo PTZ không có PanTilt).
        no_position: GetStatus không trả vị trí zoom. no_relative: không có RelativeMove zoom."""
        self.host, self.port, self.kind, self.has_ptz = host, port, kind, ptz
        self.zoom_only = zoom and not ptz
        self.no_position, self.no_relative = no_position, no_relative
        self._zv, self._zt = 0.0, 0.0           # vận tốc zoom liên tục và thời điểm bắt đầu
        self.maker = maker or {"dahua": "Honeywell", "vivotek": "VIVOTEK"}.get(kind, "MockVision")
        self.model = model or {"dahua": "HED2PER3", "vivotek": "FD9383-HV", "fixed": "FIX-1"}.get(kind, "MOTOR-1")
        self.user, self.password = user, password
        self.main_uri, self.sub_uri, self.snapshot, self.mac = main_uri, sub_uri, snapshot, mac
        self.calls = []                  # [(action, body)] để test kiểm tra
        self.lock = threading.Lock()
        self.imaging = {"Brightness": 50, "Contrast": 50, "ColorSaturation": 50, "Sharpness": 50,
                        "IrCutFilter": "AUTO", "BLC.Mode": "OFF", "BLC.Level": 0, "Exposure.Mode": "AUTO",
                        "Exposure.ExposureTime": 10000, "Exposure.Gain": 0, "WDR.Mode": "OFF", "WDR.Level": 50,
                        "WB.Mode": "AUTO", "WB.CrGain": 128, "WB.CbGain": 128}
        if kind == "motor":
            self.imaging["Focus.AutoFocusMode"] = "MANUAL"
        if kind == "fixed":                       # camera rẻ: không có IrCut, không WDR
            for k in ("IrCutFilter", "WDR.Mode", "WDR.Level"):
                self.imaging.pop(k)
        self.ptz_pos = {"pan": 0.0, "tilt": 0.0, "zoom": float(zoom_pos)}
        self.presets = {"1": ("Cổng chính", 0.1, 0.0, 0.0), "2": ("Bãi xe", -0.4, 0.1, 0.2)}
        # encoder (cài đặt video): media2=True có thêm Media2 (H.265, CBR/VBR)
        self.media2 = media2
        self.encoders = {
            "ve_main": dict(name="MainStream", encoding="H264", w=1280, h=720, quality=4, fps=25, bitrate=4096,
                            cbr=True, gov=50),
            "ve_sub": dict(name="SubStream", encoding="H264", w=640, h=360, quality=3, fps=25, bitrate=1024,
                           cbr=True, gov=50),
        }
        self.enc_opts = {"ve_main": dict(res=[(1920, 1080), (1280, 720), (640, 360)], br=(128, 8192)),
                         "ve_sub": dict(res=[(640, 360), (352, 288)], br=(64, 2048))}
        # đầu ghi giả: "hik" (ISAPI) | "dahua" (CGI)
        self.nvr = nvr
        self.nvr_hdd = [dict(id=1, cap_mb=3815447, free_mb=120000, status="ok"),
                        dict(id=2, cap_mb=3815447, free_mb=0, status="error")]
        self.nvr_ch = [dict(ch=1, online=True, record=True, ip="192.168.1.64", bitrate=4096),
                       dict(ch=2, online=False, record=False, ip="192.168.1.65", bitrate=0),
                       dict(ch=3, online=True, record=False, ip="192.168.1.66", bitrate=2048)]
        # đồng hồ giả: lệch clock_offset giây so với máy tính
        self.clock_offset = float(clock_offset)
        self.dt_type, self.tz, self.dst, self.ntp = "Manual", O.posix_tz(), False, []
        self.server = None

    def now(self):
        return dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=self.clock_offset)

    # --- vòng đời ---
    def start(self):
        cam = self

        class H(Handler):
            mock = cam
        self.server = _FastServer((self.host, self.port), H)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()

    @property
    def base(self):
        return f"http://{self.host}:{self.port}"

    def actions(self):
        with self.lock:
            return [a for a, _ in self.calls if a != "GetSystemDateAndTime"]

    def bodies(self, action):
        with self.lock:
            return [b for a, b in self.calls if a == action]

    def clear(self):
        with self.lock:
            self.calls.clear()

    def info(self):
        """Dict thông tin cho CameraStore (như enrich trả về)."""
        return O.enrich(self.host, self.port, self.user, self.password, web_port=self.port, timeout=3)

    def _settle(self):
        """Cộng dồn zoom liên tục (vận tốc × thời gian, 1.0/giây ở vận tốc 1) – gọi khi đang giữ lock."""
        if self._zv:
            now = time.time()
            self.ptz_pos["zoom"] = min(1.0, max(0.0, self.ptz_pos["zoom"] + self._zv * (now - self._zt)))
            self._zt = now

    # --- kiểm tra WS-Security ---
    def check_auth(self, xml):
        user = O.tag(xml, "Username")
        if not user:
            return False
        pw_digest, nonce, created = O.tag(xml, "Password"), O.tag(xml, "Nonce"), O.tag(xml, "Created")
        try:
            exp = base64.b64encode(hashlib.sha1(base64.b64decode(nonce) + created.encode() +
                                                self.password.encode()).digest()).decode()
        except Exception:
            return False
        return user == self.user and exp == pw_digest

    # --- trả lời lệnh ---
    def handle(self, action, xml, root):
        tt = O.NS_TT
        if action == "GetSystemDateAndTime":
            n = self.now()
            return (f"<tds:GetSystemDateAndTimeResponse><tds:SystemDateAndTime><tt:DateTimeType>{self.dt_type}"
                    f"</tt:DateTimeType><tt:DaylightSavings>{str(self.dst).lower()}</tt:DaylightSavings>"
                    f"<tt:TimeZone><tt:TZ>{self.tz}</tt:TZ></tt:TimeZone>"
                    f"<tt:UTCDateTime><tt:Time><tt:Hour>{n.hour}"
                    f"</tt:Hour><tt:Minute>{n.minute}</tt:Minute><tt:Second>{n.second}</tt:Second></tt:Time><tt:Date>"
                    f"<tt:Year>{n.year}</tt:Year><tt:Month>{n.month}</tt:Month><tt:Day>{n.day}</tt:Day></tt:Date>"
                    f"</tt:UTCDateTime></tds:SystemDateAndTime></tds:GetSystemDateAndTimeResponse>")
        if action == "SetSystemDateAndTime":
            mode = O.tag(xml, "DateTimeType") or "Manual"
            with self.lock:
                self.dt_type = mode
                self.tz = O.tag(xml, "TZ") or self.tz
                self.dst = O.tag(xml, "DaylightSavings") == "true"
                if mode == "Manual":
                    u = O.tag(xml, "UTCDateTime")
                    try:
                        t = dt.datetime(int(O.tag(u, "Year")), int(O.tag(u, "Month")), int(O.tag(u, "Day")),
                                        int(O.tag(u, "Hour")), int(O.tag(u, "Minute")), int(O.tag(u, "Second")),
                                        tzinfo=dt.timezone.utc)
                    except ValueError:
                        return None, ("Sender", "InvalidArgVal", "Invalid date/time")
                    self.clock_offset = (t - dt.datetime.now(dt.timezone.utc)).total_seconds()
                else:
                    self.clock_offset = 0.0           # NTP: coi như đồng bộ ngay
            return "<tds:SetSystemDateAndTimeResponse/>"
        if action == "SetNTP":
            with self.lock:
                self.ntp = [O.tag(xml, "IPv4Address") or O.tag(xml, "DNSname")]
            return "<tds:SetNTPResponse/>"
        if action == "GetNTP":
            hosts = "".join(f"<tt:NTPManual><tt:Type>IPv4</tt:Type><tt:IPv4Address>{h}</tt:IPv4Address></tt:NTPManual>"
                            for h in self.ntp)
            return (f"<tds:GetNTPResponse><tds:NTPInformation><tt:FromDHCP>false</tt:FromDHCP>{hosts}"
                    f"</tds:NTPInformation></tds:GetNTPResponse>")
        if action == "GetDeviceInformation":
            return (f"<tds:GetDeviceInformationResponse><tds:Manufacturer>{self.maker}</tds:Manufacturer>"
                    f"<tds:Model>{self.model}</tds:Model><tds:FirmwareVersion>V1.0.0</tds:FirmwareVersion>"
                    f"<tds:SerialNumber>MOCK{self.port}</tds:SerialNumber><tds:HardwareId>1.0</tds:HardwareId>"
                    f"</tds:GetDeviceInformationResponse>")
        if action == "GetNetworkInterfaces":
            return (f"<tds:GetNetworkInterfacesResponse><tds:NetworkInterfaces token=\"eth0\"><tt:Info>"
                    f"<tt:HwAddress>{self.mac}</tt:HwAddress></tt:Info></tds:NetworkInterfaces>"
                    f"</tds:GetNetworkInterfacesResponse>")
        if action == "GetServices":
            svc = [(O.NS_DEVICE, "device_service"), (O.NS_MEDIA, "media"), (O.NS_IMAGING, "imaging")]
            if self.media2:
                svc.append((O.NS_MEDIA2, "media2"))
            if self.has_ptz or self.zoom_only:
                svc.append((O.NS_PTZ, "ptz"))
            items = "".join(f"<tds:Service><tds:Namespace>{ns}</tds:Namespace><tds:XAddr>{self.base}/onvif/{p}"
                            f"</tds:XAddr><tds:Version><tt:Major>2</tt:Major><tt:Minor>0</tt:Minor></tds:Version>"
                            f"</tds:Service>" for ns, p in svc)
            return f"<tds:GetServicesResponse>{items}</tds:GetServicesResponse>"
        if action == "GetProfiles":
            ptz = ('<tt:PTZConfiguration token="ptz0"><tt:Name>PTZ</tt:Name></tt:PTZConfiguration>'
                   if self.has_ptz or self.zoom_only else "")
            def prof(tok):
                e = self.encoders[f"ve_{tok}"]
                return (f'<trt:Profiles token="{tok}" fixed="true"><tt:Name>{tok}</tt:Name>'
                        f'<tt:VideoSourceConfiguration token="vsc0"><tt:SourceToken>vs0</tt:SourceToken>'
                        f'</tt:VideoSourceConfiguration><tt:VideoEncoderConfiguration token="ve_{tok}">'
                        f"<tt:Encoding>{e['encoding']}</tt:Encoding><tt:Resolution><tt:Width>{e['w']}</tt:Width>"
                        f"<tt:Height>{e['h']}</tt:Height></tt:Resolution></tt:VideoEncoderConfiguration>{ptz}"
                        f"</trt:Profiles>")
            with self.lock:
                return f"<trt:GetProfilesResponse>{prof('main')}{prof('sub')}</trt:GetProfilesResponse>"
        if action in ("GetVideoEncoderConfigurations", "GetVideoEncoderConfigurationOptions",
                      "SetVideoEncoderConfiguration"):
            return self.handle_encoder(action, xml, root)
        if action == "GetVideoSources":
            return '<trt:GetVideoSourcesResponse><trt:VideoSources token="vs0"/></trt:GetVideoSourcesResponse>'
        if action == "GetStreamUri":
            tok = O.tag(xml, "ProfileToken")
            uri = self.main_uri if tok == "main" else self.sub_uri
            return (f"<trt:GetStreamUriResponse><trt:MediaUri><tt:Uri>{O.escape(uri)}</tt:Uri></trt:MediaUri>"
                    f"</trt:GetStreamUriResponse>")
        if action == "GetSnapshotUri":
            return (f"<trt:GetSnapshotUriResponse><trt:MediaUri><tt:Uri>{self.base}/snapshot.jpg</tt:Uri>"
                    f"</trt:MediaUri></trt:GetSnapshotUriResponse>")
        if action == "GetImagingSettings":
            with self.lock:
                body = O.build_imaging_settings(self.imaging, self.imaging)
            return f'<timg:GetImagingSettingsResponse><timg:ImagingSettings>{body}</timg:ImagingSettings></timg:GetImagingSettingsResponse>'
        if action == "GetOptions":
            rng = lambda a, b: f"<tt:Min>{a}</tt:Min><tt:Max>{b}</tt:Max>"
            parts = [f"<tt:BacklightCompensation><tt:Mode>OFF</tt:Mode><tt:Mode>ON</tt:Mode><tt:Level>{rng(0, 100)}</tt:Level></tt:BacklightCompensation>",
                     f"<tt:Brightness>{rng(0, 100)}</tt:Brightness>", f"<tt:ColorSaturation>{rng(0, 100)}</tt:ColorSaturation>",
                     f"<tt:Contrast>{rng(0, 100)}</tt:Contrast>",
                     f"<tt:Exposure><tt:Mode>AUTO</tt:Mode><tt:Mode>MANUAL</tt:Mode><tt:ExposureTime>{rng(10, 40000)}</tt:ExposureTime><tt:Gain>{rng(0, 100)}</tt:Gain></tt:Exposure>"]
            if self.kind == "motor":
                parts.append("<tt:Focus><tt:AutoFocusModes>AUTO</tt:AutoFocusModes><tt:AutoFocusModes>MANUAL</tt:AutoFocusModes></tt:Focus>")
            if "IrCutFilter" in self.imaging:
                parts.append("<tt:IrCutFilterModes>ON</tt:IrCutFilterModes><tt:IrCutFilterModes>OFF</tt:IrCutFilterModes><tt:IrCutFilterModes>AUTO</tt:IrCutFilterModes>")
            parts.append(f"<tt:Sharpness>{rng(0, 100)}</tt:Sharpness>")
            if "WDR.Mode" in self.imaging:
                parts.append(f"<tt:WideDynamicRange><tt:Mode>OFF</tt:Mode><tt:Mode>ON</tt:Mode><tt:Level>{rng(0, 100)}</tt:Level></tt:WideDynamicRange>")
            parts.append(f"<tt:WhiteBalance><tt:Mode>AUTO</tt:Mode><tt:Mode>MANUAL</tt:Mode><tt:YrGain>{rng(0, 255)}</tt:YrGain><tt:YbGain>{rng(0, 255)}</tt:YbGain></tt:WhiteBalance>")
            return f"<timg:GetOptionsResponse><timg:ImagingOptions>{''.join(parts)}</timg:ImagingOptions></timg:GetOptionsResponse>"
        if action == "SetImagingSettings":
            new = O.parse_imaging_settings(xml)
            with self.lock:
                for k, v in new.items():
                    if k not in self.imaging and not (self.kind == "motor" and k.startswith("Focus")):
                        return None, ("Receiver", "SettingsInvalid", f"{k} not supported")
                self.imaging.update(new)
            return "<timg:SetImagingSettingsResponse/>"
        if action == "GetMoveOptions":
            if self.kind != "motor":
                return "<timg:GetMoveOptionsResponse><timg:MoveOptions/></timg:GetMoveOptionsResponse>"
            return ("<timg:GetMoveOptionsResponse><timg:MoveOptions><tt:Continuous><tt:Speed><tt:Min>-1</tt:Min>"
                    "<tt:Max>1</tt:Max></tt:Speed></tt:Continuous></timg:MoveOptions></timg:GetMoveOptionsResponse>")
        if action == "Move" and root is not None and O.find(root, "VideoSourceToken") is not None:
            if self.kind != "motor":
                return None, ("Receiver", "ActionNotSupported", "Focus move not supported")
            return "<timg:MoveResponse/>"
        if action == "Stop" and O.find(root, "VideoSourceToken") is not None:
            return "<timg:StopResponse/>"
        # ---- PTZ ----
        if not (self.has_ptz or self.zoom_only):
            return None, ("Sender", "ActionNotSupported", f"{action} not supported")
        if action == "GetNodes":
            sp = ""
            if self.has_ptz:
                sp += ("<tt:AbsolutePanTiltPositionSpace/><tt:RelativePanTiltTranslationSpace/>"
                       "<tt:ContinuousPanTiltVelocitySpace/>")
            sp += "<tt:AbsoluteZoomPositionSpace/><tt:ContinuousZoomVelocitySpace/>"
            if not self.no_relative:
                sp += "<tt:RelativeZoomTranslationSpace/>"
            return (f'<tptz:GetNodesResponse><tptz:PTZNode token="n0"><tt:Name>N</tt:Name>'
                    f"<tt:SupportedPTZSpaces>{sp}</tt:SupportedPTZSpaces></tptz:PTZNode></tptz:GetNodesResponse>")
        if action == "ContinuousMove":
            pt, z = O.find(root, "PanTilt"), O.find(root, "Zoom")
            if pt is not None and self.zoom_only:
                return None, ("Sender", "InvalidArgVal", "no pan/tilt")
            with self.lock:
                self._settle()
                self._zv = float(z.get("x", 0)) if z is not None else 0.0
                self._zt = time.time()
            return "<tptz:ContinuousMoveResponse/>"
        if action == "Stop":
            with self.lock:
                self._settle()
                self._zv = 0.0
            return "<tptz:StopResponse/>"
        if action in ("RelativeMove", "AbsoluteMove"):
            pt, z = O.find(root, "PanTilt"), O.find(root, "Zoom")
            if pt is not None and self.zoom_only:
                return None, ("Sender", "InvalidArgVal", "no pan/tilt")
            if action == "RelativeMove" and z is not None and self.no_relative:
                return None, ("Sender", "InvalidArgVal", "no relative zoom")
            with self.lock:
                self._settle()
                if pt is not None:
                    px, py = float(pt.get("x", 0)), float(pt.get("y", 0))
                    if action == "RelativeMove":
                        px, py = self.ptz_pos["pan"] + px, self.ptz_pos["tilt"] + py
                    self.ptz_pos["pan"], self.ptz_pos["tilt"] = px, py
                if z is not None:
                    zx = float(z.get("x", 0))
                    zz = self.ptz_pos["zoom"] + zx if action == "RelativeMove" else zx
                    self.ptz_pos["zoom"] = min(1.0, max(0.0, zz))
            return f"<tptz:{action}Response/>"
        if action == "GetStatus":
            with self.lock:
                self._settle()
                p = dict(self.ptz_pos)
            if self.no_position:
                return ("<tptz:GetStatusResponse><tptz:PTZStatus><tt:MoveStatus><tt:Zoom>IDLE</tt:Zoom></tt:MoveStatus>"
                        "</tptz:PTZStatus></tptz:GetStatusResponse>")
            ptxt = "" if self.zoom_only else f'<tt:PanTilt x="{p["pan"]}" y="{p["tilt"]}"/>'
            return (f'<tptz:GetStatusResponse><tptz:PTZStatus><tt:Position>{ptxt}'
                    f'<tt:Zoom x="{round(p["zoom"], 4)}"/></tt:Position><tt:MoveStatus><tt:PanTilt>IDLE</tt:PanTilt></tt:MoveStatus>'
                    f"</tptz:PTZStatus></tptz:GetStatusResponse>")
        if action == "GetPresets":
            with self.lock:
                items = "".join(f'<tptz:Preset token="{t}"><tt:Name>{O.escape(n)}</tt:Name></tptz:Preset>'
                                for t, (n, *_) in self.presets.items())
            return f"<tptz:GetPresetsResponse>{items}</tptz:GetPresetsResponse>"
        if action == "GotoPreset":
            t = O.tag(xml, "PresetToken")
            with self.lock:
                if t not in self.presets:
                    return None, ("Sender", "NoToken", "no such preset")
                _, a, b, c = self.presets[t]
                self.ptz_pos.update(pan=a, tilt=b, zoom=c)
            return "<tptz:GotoPresetResponse/>"
        if action == "SetPreset":
            name, t = O.tag(xml, "PresetName"), O.tag(xml, "PresetToken")
            with self.lock:
                if not t:
                    t = str(max([int(k) for k in self.presets if k.isdigit()] + [0]) + 1)
                p = self.ptz_pos
                self.presets[t] = (name, p["pan"], p["tilt"], p["zoom"])
            return f"<tptz:SetPresetResponse><tptz:PresetToken>{t}</tptz:PresetToken></tptz:SetPresetResponse>"
        if action == "RemovePreset":
            with self.lock:
                self.presets.pop(O.tag(xml, "PresetToken"), None)
            return "<tptz:RemovePresetResponse/>"
        if action == "GotoHomePosition":
            with self.lock:
                self.ptz_pos.update(pan=0.0, tilt=0.0, zoom=0.0)
            return "<tptz:GotoHomePositionResponse/>"
        return None, ("Sender", "ActionNotSupported", f"{action} not supported")

    # --- cài đặt video (Media1 / Media2) ---
    def _enc_xml(self, tok, e, m2):
        res = f"<tt:Resolution><tt:Width>{e['w']}</tt:Width><tt:Height>{e['h']}</tt:Height></tt:Resolution>"
        if m2:
            return (f'<tr2:Configurations token="{tok}" GovLength="{e["gov"]}" Profile="Main"><tt:Name>{e["name"]}</tt:Name>'
                    f"<tt:UseCount>1</tt:UseCount><tt:Encoding>{e['encoding']}</tt:Encoding>{res}"
                    f'<tt:RateControl ConstantBitRate="{str(e["cbr"]).lower()}"><tt:FrameRateLimit>{e["fps"]}'
                    f"</tt:FrameRateLimit><tt:BitrateLimit>{e['bitrate']}</tt:BitrateLimit></tt:RateControl>"
                    f"<tt:Quality>{e['quality']}</tt:Quality></tr2:Configurations>")
        h264 = (f"<tt:H264><tt:GovLength>{e['gov']}</tt:GovLength><tt:H264Profile>Main</tt:H264Profile></tt:H264>"
                if e["encoding"] == "H264" else "")
        return (f'<trt:Configurations token="{tok}"><tt:Name>{e["name"]}</tt:Name><tt:UseCount>1</tt:UseCount>'
                f"<tt:Encoding>{e['encoding']}</tt:Encoding>{res}<tt:Quality>{e['quality']}</tt:Quality>"
                f"<tt:RateControl><tt:FrameRateLimit>{e['fps']}</tt:FrameRateLimit><tt:EncodingInterval>1"
                f"</tt:EncodingInterval><tt:BitrateLimit>{e['bitrate']}</tt:BitrateLimit></tt:RateControl>{h264}"
                f"<tt:Multicast><tt:Address><tt:Type>IPv4</tt:Type><tt:IPv4Address>0.0.0.0</tt:IPv4Address>"
                f"</tt:Address><tt:Port>0</tt:Port><tt:TTL>0</tt:TTL><tt:AutoStart>false</tt:AutoStart></tt:Multicast>"
                f"<tt:SessionTimeout>PT60S</tt:SessionTimeout></trt:Configurations>")

    def handle_encoder(self, action, xml, root):
        m2 = O.NS_MEDIA2 in xml.split("Body", 1)[-1]
        pre = "tr2" if m2 else "trt"
        wrap = (lambda b: f'<{pre}:{action}Response xmlns:tr2="{O.NS_MEDIA2}">{b}</{pre}:{action}Response>')
        if m2 and not self.media2:
            return None, ("Sender", "ActionNotSupported", "no media2")
        if action == "GetVideoEncoderConfigurations":
            with self.lock:
                return wrap("".join(self._enc_xml(t, e, m2) for t, e in self.encoders.items()))
        tok = O.tag(xml, "ConfigurationToken")
        if action == "GetVideoEncoderConfigurationOptions":
            o = self.enc_opts.get(tok)
            if not o:
                return None, ("Sender", "NoConfig", "no such configuration")
            res = "".join(f"<tt:ResolutionsAvailable><tt:Width>{w}</tt:Width><tt:Height>{h}</tt:Height>"
                          f"</tt:ResolutionsAvailable>" for w, h in o["res"])
            q = "<tt:QualityRange><tt:Min>1</tt:Min><tt:Max>5</tt:Max></tt:QualityRange>"
            br = f"<tt:BitrateRange><tt:Min>{o['br'][0]}</tt:Min><tt:Max>{o['br'][1]}</tt:Max></tt:BitrateRange>"
            if m2:
                body = "".join(f'<tr2:Options GovLengthRange="1 400" FrameRatesSupported="1 5 10 12 15 20 25" '
                               f'ProfilesSupported="Main" ConstantBitRateSupported="true"><tt:Encoding>{enc}'
                               f"</tt:Encoding>{q}{res}{br}</tr2:Options>" for enc in ("H264", "H265"))
            else:
                body = (f"<trt:Options>{q}<tt:H264>{res}<tt:GovLengthRange><tt:Min>1</tt:Min><tt:Max>400</tt:Max>"
                        f"</tt:GovLengthRange><tt:FrameRateRange><tt:Min>1</tt:Min><tt:Max>25</tt:Max></tt:FrameRateRange>"
                        f"<tt:EncodingIntervalRange><tt:Min>1</tt:Min><tt:Max>1</tt:Max></tt:EncodingIntervalRange>"
                        f"<tt:H264ProfilesSupported>Main</tt:H264ProfilesSupported></tt:H264>"
                        f"<tt:Extension><tt:H264>{br}</tt:H264></tt:Extension></trt:Options>")
            return wrap(body)
        # SetVideoEncoderConfiguration
        conf = O.find(root, "Configuration")
        if conf is None:
            return None, ("Sender", "InvalidArgVal", "no configuration")
        c = O.parse_encoder(conf, "media2" if m2 else "media")
        tok, o = c["token"], self.enc_opts.get(c["token"])
        if not o:
            return None, ("Sender", "NoConfig", "no such configuration")
        if (c["width"], c["height"]) not in o["res"]:
            return None, ("Sender", "ConfigModify", "resolution not supported")
        if c["encoding"] not in (("H264", "H265") if m2 else ("H264",)):
            return None, ("Sender", "ConfigModify", "encoding not supported")
        if not (o["br"][0] <= (c["bitrate"] or 0) <= o["br"][1]):
            return None, ("Sender", "ConfigModify", "bitrate out of range")
        with self.lock:
            e = self.encoders[tok]
            e.update(encoding=c["encoding"], w=c["width"], h=c["height"], quality=c["quality"], fps=c["fps"],
                     bitrate=c["bitrate"])
            if m2:
                e["cbr"] = bool(c["cbr"])
            if c["gov"]:
                e["gov"] = c["gov"]
        return f"<{pre}:SetVideoEncoderConfigurationResponse xmlns:tr2=\"{O.NS_MEDIA2}\"/>"

    # --- đầu ghi giả (HTTP API riêng hãng) ---
    def nvr_get(self, path):
        if self.nvr == "hik" and path.startswith("/ISAPI/System/workingstatus"):
            ch = "".join(f"<ChanStatus><chanNo>{c['ch']}</chanNo><enable>1</enable><online>{int(c['online'])}</online>"
                         f"<record>{int(c['record'])}</record><recordStatus>0</recordStatus><signal>0</signal>"
                         f"<linkNum>1</linkNum><bitRate>{c['bitrate']}</bitRate></ChanStatus>" for c in self.nvr_ch)
            hd = "".join(f"<HDStatus><hdNo>{d['id']}</hdNo><status>{0 if d['status'] == 'ok' else 2}</status>"
                         f"<volume>{d['cap_mb']}</volume><freeSpace>{d['free_mb']}</freeSpace></HDStatus>"
                         for d in self.nvr_hdd)
            return ('<?xml version="1.0" encoding="UTF-8"?><WorkingStatus version="2.0" '
                    f'xmlns="http://www.hikvision.com/ver20/XMLSchema"><devStatus>0</devStatus>{ch}{hd}</WorkingStatus>')
        if self.nvr == "hik" and path.startswith("/ISAPI/ContentMgmt/InputProxy/channels/status"):
            items = "".join(f"<InputProxyChannelStatus><id>{c['ch']}</id><sourceInputPortDescriptor><ipAddress>"
                            f"{c['ip']}</ipAddress></sourceInputPortDescriptor><online>{str(c['online']).lower()}"
                            f"</online></InputProxyChannelStatus>" for c in self.nvr_ch)
            return f'<InputProxyChannelStatusList xmlns="http://www.hikvision.com/ver20/XMLSchema">{items}</InputProxyChannelStatusList>'
        if self.nvr == "dahua" and path.startswith("/cgi-bin/storageDevice.cgi"):
            lines = []
            for i, d in enumerate(self.nvr_hdd):
                tot = d["cap_mb"] * 1024 * 1024
                used = tot - d["free_mb"] * 1024 * 1024
                lines += [f"list.info[{i}].Detail[0].IsError={'false' if d['status'] == 'ok' else 'true'}",
                          f"list.info[{i}].Detail[0].TotalBytes={tot}.000000",
                          f"list.info[{i}].Detail[0].UsedBytes={used}.000000",
                          f"list.info[{i}].Name=/dev/sd{chr(97 + i)}",
                          f"list.info[{i}].State={'Success' if d['status'] == 'ok' else 'Error'}"]
            return "\r\n".join(lines) + "\r\n"
        if self.nvr == "dahua" and path.startswith("/cgi-bin/LogicDeviceManager.cgi"):
            return "\r\n".join(f"states[{i}].channel={c['ch'] - 1}\r\nstates[{i}].connectionState="
                               f"{'Connected' if c['online'] else 'Unconnect'}" for i, c in enumerate(self.nvr_ch)) + "\r\n"
        if self.nvr == "dahua" and path.startswith("/cgi-bin/configManager.cgi") and "RecordMode" in path:
            return "\r\n".join(f"table.RecordMode[{c['ch'] - 1}].Mode={0 if c['record'] else 2}"
                               for c in self.nvr_ch) + "\r\n"
        return None


class Handler(BaseHTTPRequestHandler):
    mock = None
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/soap+xml; charset=utf-8"):
        data = body if isinstance(body, bytes) else body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        m = self.mock
        xml = self.rfile.read(int(self.headers.get("Content-Length") or 0)).decode("utf-8", errors="ignore")
        try:
            root = ET.fromstring(xml.encode("utf-8"))
            body = O.find(root, "Body")
            action = O._ln(next(iter(body)).tag)
        except Exception:
            return self._send(400, FAULT.format(code="Sender", sub="WellFormed", reason="bad xml"))
        with m.lock:
            m.calls.append((action, xml))
        if action != "GetSystemDateAndTime" and not m.check_auth(xml):
            return self._send(400, FAULT.format(code="Sender", sub="NotAuthorized", reason="Sender not authorized"))
        res = m.handle(action, xml, root)
        if isinstance(res, tuple):
            _, (code, sub, reason) = res
            return self._send(500, FAULT.format(code=code, sub=sub, reason=reason))
        self._send(200, envelope(res))

    def do_GET(self):
        m = self.mock
        with m.lock:
            m.calls.append(("GET", self.path))
        if self.path.startswith("/snapshot.jpg"):
            return self._send(200, m.snapshot or b"", "image/jpeg")
        if self.path.startswith("/cgi-bin/devVideoInput.cgi") and "autoFocus" in self.path and m.kind == "dahua":
            return self._send(200, "OK\r\n", "text/plain")
        if self.path.startswith("/cgi-bin/admin/remotefocus.cgi") and m.kind == "vivotek":
            return self._send(200, "function='auto'\r\n", "text/plain")
        body = m.nvr_get(self.path) if m.nvr else None
        if body is not None:
            return self._send(200, body, "application/xml" if body.startswith("<") else "text/plain")
        self._send(404, "Not Found", "text/plain")


# ---------------------------------------------------------------- video / ảnh thử
def make_test_video(path, w=640, h=360, seconds=4, fps=15, label="CAM"):
    """Video thử tổng hợp (không cần ffmpeg): vạch màu chạy + nhãn + số khung."""
    import cv2
    import numpy as np
    vw = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    if not vw.isOpened():
        raise RuntimeError("Không tạo được video thử: " + path)
    bars = np.zeros((h, w, 3), np.uint8)
    colors = [(255, 255, 255), (0, 255, 255), (255, 255, 0), (0, 255, 0), (255, 0, 255), (0, 0, 255), (255, 0, 0)]
    for i, c in enumerate(colors):
        bars[:, i * w // 7:(i + 1) * w // 7] = c
    for n in range(int(seconds * fps)):
        f = bars.copy()
        x = int(n * w / (seconds * fps))
        cv2.rectangle(f, (x, h // 3), (x + 40, 2 * h // 3), (20, 20, 20), -1)
        cv2.rectangle(f, (0, h - 50), (w, h), (30, 30, 30), -1)
        cv2.putText(f, f"{label}  #{n:03d}", (12, h - 16), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 2)
        vw.write(f)
    vw.release()
    return path


def make_fisheye_video(path, size=720, seconds=4, fps=10, mount="ceiling"):
    import cv2
    from qc_fisheye import synthetic_fisheye
    vw = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), fps, (size, size))
    for n in range(int(seconds * fps)):
        vw.write(synthetic_fisheye(size, mount, rotate_deg=n * 3.0))
    vw.release()
    return path


def jpeg(img):
    import cv2
    return cv2.imencode(".jpg", img)[1].tobytes()


def start_mock_set(folder, host_base="127.0.0.", first=21):
    """Bộ camera giả cho selftest/test: motor + dahua + vivotek + PTZ + mắt cá. Trả về [MockCamera]."""
    import cv2
    os.makedirs(folder, exist_ok=True)
    specs = [("motor", False, "CAM-A"), ("dahua", False, "CAM-B"), ("vivotek", False, "CAM-C"),
             ("fixed", True, "PTZ-D"), ("fixed", False, "FISHEYE")]
    cams = []
    for i, (kind, ptz, label) in enumerate(specs):
        if label == "FISHEYE":
            main = make_fisheye_video(os.path.join(folder, "fisheye.mp4"))
            sub = main
        else:
            main = make_test_video(os.path.join(folder, f"{label}_main.mp4"), 1280, 720, label=label + " main")
            sub = make_test_video(os.path.join(folder, f"{label}_sub.mp4"), 480, 270, label=label)
        cap = cv2.VideoCapture(sub)
        ok, frame = cap.read()
        cap.release()
        c = MockCamera(host=f"{host_base}{first + i}", kind=kind, ptz=ptz, main_uri=main, sub_uri=sub,
                       snapshot=jpeg(frame) if ok else b"", mac=f"00:11:22:33:44:{first + i:02X}",
                       model="FE-360" if label == "FISHEYE" else None)
        cams.append(c.start())
    return cams


# ---------------------------------------------------------------- gói tin mẫu cho thẻ "Bắt & lọc gói tin"
SAMPLE_CAM_MAC, SAMPLE_PC_MAC = "BC:AD:28:11:22:33", "00:11:22:33:44:55"
SAMPLE_SADP_REPLY = ("<?xml version=\"1.0\" encoding=\"UTF-8\"?><ProbeMatch><Uuid>1</Uuid><Types>inquiry</Types>"
                     "<DeviceType>139</DeviceType><DeviceDescription>DS-2CD2143G2-I</DeviceDescription>"
                     "<DeviceSN>DS-2CD2143G2-I20230101AAWR123</DeviceSN><MAC>bc-ad-28-11-22-33</MAC>"
                     "<IPv4Address>192.168.1.64</IPv4Address><SoftwareVersion>V5.7.3</SoftwareVersion>"
                     "<IPv4DHCPEnabled>false</IPv4DHCPEnabled></ProbeMatch>").encode()


def capture_samples(t=1_700_000_000.0):
    """[(ts, khung Ethernet)]: ARP, DHCP (tên IPCAM-01), SADP trả lời, RTSP, ping trả lời – camera Hikvision giả."""
    import socket as _s
    import struct as _st

    def mb(m):
        return bytes.fromhex(m.replace(":", ""))

    def eth(dst, src, et, body):
        return mb(dst) + mb(src) + _st.pack("!H", et) + body

    def ipv4(src, dst, proto, payload):
        return _st.pack("!BBHHHBBH4s4s", 0x45, 0, 20 + len(payload), 1, 0, 64, proto, 0, _s.inet_aton(src),
                        _s.inet_aton(dst)) + payload

    def udp(sp, dp, payload):
        return _st.pack("!HHHH", sp, dp, 8 + len(payload), 0) + payload

    cam, pc, bc = SAMPLE_CAM_MAC, SAMPLE_PC_MAC, "FF:FF:FF:FF:FF:FF"
    arp = _st.pack("!HHBBH", 1, 0x0800, 6, 4, 1) + mb(cam) + _s.inet_aton("192.168.1.64") + b"\0" * 6 + _s.inet_aton("192.168.1.1")
    dh = bytearray(240)
    dh[0:3] = b"\x01\x01\x06"
    dh[28:34] = mb(cam)
    dh[236:240] = b"\x63\x82\x53\x63"
    dh = bytes(dh) + bytes([53, 1, 1, 12, 8]) + b"IPCAM-01" + b"\xff"
    tcp = _st.pack("!HHIIBBHHH", 50000, 554, 1, 0, 5 << 4, 0x18, 65535, 0, 0) + b"OPTIONS rtsp://192.168.1.64/ RTSP/1.0\r\n"
    return [(t, eth(bc, cam, 0x0806, arp)),
            (t + 1, eth(bc, cam, 0x0800, ipv4("0.0.0.0", "255.255.255.255", 17, udp(68, 67, dh)))),
            (t + 2, eth("01:00:5E:7F:FF:FA", cam, 0x0800, ipv4("192.168.1.64", "239.255.255.250", 17,
                                                               udp(37020, 37020, SAMPLE_SADP_REPLY)))),
            (t + 3, eth(cam, pc, 0x0800, ipv4("192.168.1.10", "192.168.1.64", 6, tcp))),
            (t + 4, eth(pc, cam, 0x0800, ipv4("192.168.1.64", "192.168.1.10", 1, b"\0" * 8)))]


def rtmp_test_server(url, seconds=30, label="OBS"):
    """Máy chủ RTMP giả (như mediamtx / OBS) phát hình thử 320x240 – chạy nền, 1 người xem."""
    import av
    import cv2 as _cv2
    import numpy as _np

    def run():
        try:
            out = av.open(url, mode="w", format="flv", options={"listen": "1"}, timeout=30)
            st = out.add_stream("libx264", rate=15)
            st.width, st.height, st.pix_fmt = 640, 360, "yuv420p"
            st.options = {"tune": "zerolatency", "preset": "ultrafast", "g": "15"}
            for i in range(seconds * 15):
                img = _np.zeros((360, 640, 3), _np.uint8)
                img[:] = (60, 30 + (i * 2) % 120, 160)
                _cv2.putText(img, f"{label} #{i // 15:03d}", (30, 200), _cv2.FONT_HERSHEY_SIMPLEX, 2, (255, 255, 255), 4)
                for p in st.encode(av.VideoFrame.from_ndarray(img, format="bgr24")):
                    out.mux(p)
                time.sleep(1 / 15)
            out.close()
        except Exception:
            pass
    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t
