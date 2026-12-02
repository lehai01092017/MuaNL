"""L1: dựng SOAP Imaging/PTZ, đọc GetOptions, chèn tài khoản vào RTSP (không cần mạng)."""
import qc_onvif as O

SETTINGS = """<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" xmlns:tt="http://www.onvif.org/ver10/schema"
 xmlns:timg="http://www.onvif.org/ver20/imaging/wsdl"><s:Body><timg:GetImagingSettingsResponse><timg:ImagingSettings>
 <tt:BacklightCompensation><tt:Mode>OFF</tt:Mode><tt:Level>10</tt:Level></tt:BacklightCompensation>
 <tt:Brightness>55</tt:Brightness><tt:ColorSaturation>40.5</tt:ColorSaturation><tt:Contrast>50</tt:Contrast>
 <tt:Exposure><tt:Mode>AUTO</tt:Mode><tt:MinExposureTime>10</tt:MinExposureTime><tt:ExposureTime>2000</tt:ExposureTime></tt:Exposure>
 <tt:Focus><tt:AutoFocusMode>MANUAL</tt:AutoFocusMode><tt:DefaultSpeed>1</tt:DefaultSpeed></tt:Focus>
 <tt:IrCutFilter>AUTO</tt:IrCutFilter><tt:Sharpness>30</tt:Sharpness>
 <tt:WideDynamicRange><tt:Mode>ON</tt:Mode><tt:Level>60</tt:Level></tt:WideDynamicRange>
 <tt:WhiteBalance><tt:Mode>AUTO</tt:Mode><tt:CrGain>100</tt:CrGain><tt:CbGain>110</tt:CbGain></tt:WhiteBalance>
 </timg:ImagingSettings></timg:GetImagingSettingsResponse></s:Body></s:Envelope>"""

OPTIONS = """<s:Envelope xmlns:s="http://www.w3.org/2003/05/soap-envelope" xmlns:tt="http://www.onvif.org/ver10/schema"
 xmlns:timg="http://www.onvif.org/ver20/imaging/wsdl"><s:Body><timg:GetOptionsResponse><timg:ImagingOptions>
 <tt:Brightness><tt:Min>0</tt:Min><tt:Max>100</tt:Max></tt:Brightness>
 <tt:IrCutFilterModes>ON</tt:IrCutFilterModes><tt:IrCutFilterModes>OFF</tt:IrCutFilterModes>
 <tt:WideDynamicRange><tt:Mode>OFF</tt:Mode><tt:Mode>ON</tt:Mode><tt:Level><tt:Min>0</tt:Min><tt:Max>100</tt:Max></tt:Level></tt:WideDynamicRange>
 <tt:Exposure><tt:Mode>AUTO</tt:Mode><tt:Mode>MANUAL</tt:Mode><tt:ExposureTime><tt:Min>10</tt:Min><tt:Max>40000</tt:Max></tt:ExposureTime></tt:Exposure>
 <tt:Focus><tt:AutoFocusModes>AUTO</tt:AutoFocusModes><tt:AutoFocusModes>MANUAL</tt:AutoFocusModes></tt:Focus>
 <tt:WhiteBalance><tt:Mode>AUTO</tt:Mode><tt:YrGain><tt:Min>0</tt:Min><tt:Max>255</tt:Max></tt:YrGain></tt:WhiteBalance>
 </timg:ImagingOptions></timg:GetOptionsResponse></s:Body></s:Envelope>"""


def test_parse_settings():
    s = O.parse_imaging_settings(SETTINGS)
    assert s["Brightness"] == 55 and s["ColorSaturation"] == 40.5
    assert s["BLC.Mode"] == "OFF" and s["BLC.Level"] == 10
    assert s["Exposure.ExposureTime"] == 2000 and s["Focus.AutoFocusMode"] == "MANUAL"
    assert s["IrCutFilter"] == "AUTO" and s["WDR.Level"] == 60 and s["WB.CbGain"] == 110


def test_parse_options():
    o = O.parse_imaging_options(OPTIONS)
    assert o["Brightness"] == {"min": 0, "max": 100}
    assert o["IrCutFilter"]["modes"] == ["ON", "OFF"]
    assert o["WDR.Level"]["max"] == 100 and o["Exposure.Mode"]["modes"] == ["AUTO", "MANUAL"]
    assert o["Focus.AutoFocusMode"]["modes"] == ["AUTO", "MANUAL"] and o["WB.CrGain"]["max"] == 255


def test_build_only_changed_fields_in_schema_order():
    cur = O.parse_imaging_settings(SETTINGS)
    x = O.build_imaging_settings({"Sharpness": 70, "Brightness": 60, "WDR.Level": 80}, cur)
    assert "Contrast" not in x and "Exposure" not in x
    assert x.index("Brightness") < x.index("Sharpness") < x.index("WideDynamicRange")
    assert "<tt:WideDynamicRange><tt:Mode>ON</tt:Mode><tt:Level>80</tt:Level></tt:WideDynamicRange>" in x


def test_validate_ranges_and_modes():
    cur = O.parse_imaging_settings(SETTINGS)
    opt = O.parse_imaging_options(OPTIONS)
    ok, notes = O.validate_changes({"Brightness": 120, "IrCutFilter": "AUTO", "Contrast": 10}, opt, cur)
    assert ok == {"Contrast": 10}
    assert any("ngoài dải [0–100]" in n for n in notes) and any("IrCut" in n for n in notes)
    cur.pop("IrCutFilter")
    ok, notes = O.validate_changes({"IrCutFilter": "ON"}, opt, cur)
    assert not ok and notes == ["Không hỗ trợ IrCut"]


def test_soap_bodies_have_wsse():
    b = O.soap("<X/>", "admin", "p").decode()
    assert "PasswordDigest" in b and "<Username>admin</Username>" in b


def test_rtsp_with_auth():
    u = O.rtsp_with_auth("rtsp://192.168.1.5:554/Streaming/101", "admin", "a@b:c/d")
    assert u == "rtsp://admin:a%40b%3Ac%2Fd@192.168.1.5:554/Streaming/101"
    assert O.rtsp_with_auth(u, "x", "y") == u                      # đã có tài khoản thì giữ nguyên
    assert O.strip_auth(u) == "rtsp://192.168.1.5:554/Streaming/101"
    assert O.rtsp_with_auth("C:\\v\\a.mp4", "u", "p") == "C:\\v\\a.mp4"


def test_fix_xaddr_uses_our_ip():
    c = O.Camera("10.1.1.5", 80)
    assert c._fix("http://192.168.0.64:8080/onvif/Media") == "http://10.1.1.5:8080/onvif/Media"


def test_fault_text():
    x = ('<s:Fault><s:Code><s:Value>s:Sender</s:Value><s:Subcode><s:Value>ter:ActionNotSupported</s:Value>'
         '</s:Subcode></s:Code><s:Reason><s:Text xml:lang="en">not here</s:Text></s:Reason></s:Fault>')
    reason, sub = O.fault_text(x)
    assert reason == "not here" and "ActionNotSupported" in sub
