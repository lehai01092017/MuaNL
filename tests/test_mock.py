"""L2: camera ONVIF giả – kiểm tra đúng lệnh được gửi tới camera."""
import glob
import os

import pytest

import qc_onvif as O
from mock_onvif import MockCamera


@pytest.fixture
def cams(tmp_path):
    made = []

    def make(kind="motor", ptz=False, host="127.0.0.1"):
        c = MockCamera(host=host, kind=kind, ptz=ptz, main_uri="rtsp://x/main", sub_uri="rtsp://x/sub").start()
        made.append(c)
        return c
    yield make
    for c in made:
        c.stop()


def cam_of(m):
    info = O.enrich(m.host, m.port, m.user, m.password, web_port=m.port, timeout=3)
    return O.Camera.from_info(info, timeout=3), info


def test_enrich(cams):
    m = cams("motor", ptz=True)
    _, info = cam_of(m)
    assert info["maker"] == "MockVision" and info["main_token"] == "main" and info["sub_token"] == "sub"
    assert info["main_res"] == "1280x720" and info["main_uri"] == "rtsp://x/main"
    assert info["imaging"] and info["focus"] and info["ptz"] and info["vs_token"] == "vs0"
    assert info["snapshot_uri"].endswith("/snapshot.jpg")


def test_wrong_password(cams):
    m = cams()
    with pytest.raises(O.AuthError):
        O.enrich(m.host, m.port, m.user, "sai", web_port=m.port, timeout=3)


def test_autofocus_onvif(cams, tmp_path):
    m = cams("motor")
    cam, info = cam_of(m)
    m.clear()
    ok, how = O.auto_focus(cam, info["vs_token"], str(tmp_path), wait=0.1)
    assert ok and "ONVIF" in how
    sets = [O.parse_imaging_settings(b) for b in m.bodies("SetImagingSettings")]
    assert sets == [{"Focus.AutoFocusMode": "AUTO"}, {"Focus.AutoFocusMode": "MANUAL"}]
    assert m.imaging["Focus.AutoFocusMode"] == "MANUAL"
    assert glob.glob(os.path.join(str(tmp_path), f"{m.host}_*.xml"))      # đã sao lưu trước khi ghi


def test_autofocus_cgi_dahua_vivotek(cams, tmp_path):
    for kind, path in (("dahua", "/cgi-bin/devVideoInput.cgi?action=autoFocus"),
                       ("vivotek", "/cgi-bin/admin/remotefocus.cgi?function=auto")):
        m = cams(kind)
        cam, info = cam_of(m)
        m.clear()
        ok, how = O.auto_focus(cam, info["vs_token"], str(tmp_path), wait=0.1)
        assert ok and "CGI" in how, how
        assert ("GET", path) in m.calls
        assert not m.bodies("SetImagingSettings")


def test_autofocus_not_supported(cams, tmp_path):
    m = cams("fixed")
    cam, info = cam_of(m)
    ok, how = O.auto_focus(cam, info["vs_token"], str(tmp_path), wait=0.1)
    assert not ok and how.startswith("Không hỗ trợ Auto Focus")


def test_apply_three_cameras_only_ticked_fields(cams, tmp_path):
    ms = [cams("motor"), cams("dahua"), cams("fixed")]
    changes = {"Brightness": 70, "IrCutFilter": "ON"}
    results = []
    for m in ms:
        cam, info = cam_of(m)
        m.clear()
        results.append(O.apply_imaging(cam, info["vs_token"], changes, str(tmp_path)))
        bodies = m.bodies("SetImagingSettings")
        assert len(bodies) == 1
        sent = O.parse_imaging_settings(bodies[0])
        assert set(sent) <= {"Brightness", "IrCutFilter"} and sent["Brightness"] == 70
    assert results[:2] == ["OK", "OK"] and results[2] == "OK (Không hỗ trợ IrCut)"


def test_out_of_range(cams, tmp_path):
    m = cams("motor")
    cam, info = cam_of(m)
    with pytest.raises(O.NotSupported) as e:
        O.apply_imaging(cam, info["vs_token"], {"Brightness": 150}, str(tmp_path))
    assert "ngoài dải [0–100]" in str(e.value)


def test_restore(cams, tmp_path):
    m = cams("motor")
    cam, info = cam_of(m)
    before = dict(m.imaging)
    O.apply_imaging(cam, info["vs_token"], {"Brightness": 90, "Sharpness": 10, "WDR.Mode": "ON"}, str(tmp_path))
    assert m.imaging["Brightness"] == 90
    msg = O.restore_imaging(cam, info["vs_token"], str(tmp_path))
    assert msg.startswith("Đã khôi phục")
    assert m.imaging == before


def test_focus_move_and_stop(cams):
    m = cams("motor")
    cam, info = cam_of(m)
    m.clear()
    cam.focus_move(info["vs_token"], "Continuous", -0.5)
    cam.focus_stop(info["vs_token"])
    assert m.actions() == ["Move", "Stop"]
    assert "<tt:Speed>-0.5</tt:Speed>" in m.bodies("Move")[0]


def test_ptz_press_release_presets(cams):
    m = cams("fixed", ptz=True)
    cam, info = cam_of(m)
    p = info["main_token"]
    m.clear()
    cam.ptz_continuous(p, pan=0.5)        # giữ nút
    cam.ptz_stop(p)                        # nhả nút
    assert m.actions() == ["ContinuousMove", "Stop"]
    assert 'x="0.5"' in m.bodies("ContinuousMove")[0]
    pres = cam.ptz_presets(p)
    assert [x["name"] for x in pres] == ["Cổng chính", "Bãi xe"]
    cam.ptz_goto_preset(p, "2")
    assert cam.ptz_status(p)["pan"] == -0.4
    tok = cam.ptz_set_preset(p, "Thử")
    assert tok == "3" and "3" in m.presets
    cam.ptz_remove_preset(p, tok)
    assert "3" not in m.presets
    cam.ptz_absolute(p, 0.0, 0.0, 0.0)
    assert cam.ptz_status(p) == {"pan": 0, "tilt": 0, "zoom": 0, "moving": "IDLE"}


def test_no_ptz_service(cams):
    m = cams("motor", ptz=False)
    cam, info = cam_of(m)
    assert not info["ptz"]
    with pytest.raises(O.NotSupported):
        cam.ptz_stop("main")


def test_focus_speed_scaled_and_af_from_auto(cams, tmp_path):
    m = cams("motor")
    cam, info = cam_of(m)
    m.clear()
    cam.focus_continuous(info["vs_token"], 0.5)          # mock: tốc độ -1..1 -> 0.5
    assert "<tt:Speed>0.5</tt:Speed>" in m.bodies("Move")[0]
    m.imaging["Focus.AutoFocusMode"] = "AUTO"
    m.clear()
    ok, how = O.auto_focus(cam, info["vs_token"], str(tmp_path), wait=0.1)
    sets = [O.parse_imaging_settings(b)["Focus.AutoFocusMode"] for b in m.bodies("SetImagingSettings")]
    assert ok and sets == ["MANUAL", "AUTO"] and m.imaging["Focus.AutoFocusMode"] == "AUTO"
