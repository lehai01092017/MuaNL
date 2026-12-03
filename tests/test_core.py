"""L1: các hàm cũ (dải IP, tài khoản, sắp xếp, Excel) + thiết lập + CameraStore."""
import zipfile

import QuetCamera as Q
import qc_store as S


def test_parse_ranges():
    assert Q.parse_ranges("192.168.1.1-3") == ["192.168.1.1", "192.168.1.2", "192.168.1.3"]
    assert Q.parse_ranges("10.0.0.0/30") == ["10.0.0.1", "10.0.0.2"]
    assert Q.parse_ranges("1.1.1.1, 1.1.1.1") == ["1.1.1.1"]


def test_creds():
    assert Q.split_cred("admin:a:b") == ("admin", "a:b")
    assert Q.split_cred("admin Abc 1") == ("admin", "Abc 1")
    assert Q.split_cred("root/pass") == ("root", "pass")
    creds = Q.parse_creds("admin:1\nadmin:2\n# bỏ\nroot x")
    assert Q.cred_label(creds, 1) == "admin (mật khẩu #2)"
    assert Q.cred_label(creds, 2) == "root"


def test_sort_rows():
    rows = [{"IP": "10.0.0.10", "Hãng": "B"}, {"IP": "10.0.0.2", "Hãng": "A"}, {"IP": "10.0.0.3"}]
    assert [r["IP"] for r in Q.sort_rows(rows, [])] == ["10.0.0.2", "10.0.0.3", "10.0.0.10"]
    assert [r["IP"] for r in Q.sort_rows(rows, [("Hãng", True)])] == ["10.0.0.10", "10.0.0.2", "10.0.0.3"]


def test_write_xlsx(tmp_path):
    p = tmp_path / "a.xlsx"
    Q.write_xlsx(str(p), [{"IP": "1.1.1.1", "MAC": "x", "_cred": ("u", "p")}], Q.CAM_COLUMNS)
    with zipfile.ZipFile(p) as z:
        sheet = z.read("xl/worksheets/sheet1.xml").decode()
    assert "1.1.1.1" in sheet and "_cred" not in sheet


def test_settings_merge_and_protect():
    S.save_settings({"a": 1})
    S.save_settings({"b": 2})
    assert S.load_settings()["a"] == 1 and S.load_settings()["b"] == 2
    assert S.unprotect(S.protect("admin:Abc@1")) == "admin:Abc@1"


def test_camera_store_roundtrip():
    st = S.CameraStore()
    seen = []
    st.subscribe(lambda: seen.append(1))
    st.upsert({"ip": "10.0.0.5", "port": 80, "user": "admin", "password": "secret", "ptz": True})
    st.upsert({"ip": "10.0.0.2", "port": 8000, "user": "u", "password": "p"})
    assert st.ips() == ["10.0.0.2", "10.0.0.5"] and seen
    saved = st.to_settings()
    assert all("password" not in d and d["password_enc"] for d in saved)
    st2 = S.CameraStore()
    st2.load(saved)
    assert st2.get("10.0.0.5")["password"] == "secret" and st2.get("10.0.0.5")["ptz"] is True


def test_selection_select_all_visible_only():
    from qc_ui import Selection
    s = Selection()
    s.toggle("10.0.0.1")
    assert s.ips == {"10.0.0.1"}
    assert s.toggle_all(["10.0.0.1", "10.0.0.2"]) is True and s.all_on(["10.0.0.1", "10.0.0.2"])
    s.ips.add("10.0.0.9")                       # dòng đang bị ẩn (lọc) – không bị bỏ chọn
    assert s.toggle_all(["10.0.0.1", "10.0.0.2"]) is False and s.ips == {"10.0.0.9"}
    s.keep_only(["10.0.0.1"])
    assert s.ips == set()


def test_restart_env_drops_pyinstaller_vars(monkeypatch):
    monkeypatch.setenv("_PYI_APPLICATION_HOME_DIR", r"C:\Temp\_MEI123")
    monkeypatch.setenv("_MEIPASS2", r"C:\Temp\_MEI123")
    monkeypatch.setenv("QUETCAMERA_HOME", "x")
    env = Q.clean_env()
    assert not any(k.upper().startswith(("_PYI_", "_MEI")) for k in env)
    assert env["PYINSTALLER_RESET_ENVIRONMENT"] == "1" and env["QUETCAMERA_HOME"] == "x"
