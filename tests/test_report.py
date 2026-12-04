"""L1/L2: nhập nhiều dải IP (tên dải, ghi chú, trùng, lỗi theo dòng) + Excel tổng hợp 5 sheet (Ping + ONVIF)."""
import os
import subprocess
import sys
import zipfile

import pytest

import qc_report as R
from qc_ui import write_xlsx_multi, write_xlsx

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_parse_range_lines_names_comments_dupes():
    text = """# danh sách thử
10.20.1.11-14  # CCTV
10.20.1.13-15, 10.0.0.0/30
   # ghi chú thụt vào
10.20.3.5 10.20.3.6   # AV
10.20.1.20  # CCTV
"""
    g = R.parse_range_lines(text)
    assert [n for n, _ in g] == ["CCTV", "10.20.1.13-15", "10.0.0.0/30", "AV"]
    d = dict(g)
    assert d["CCTV"] == ["10.20.1.11", "10.20.1.12", "10.20.1.13", "10.20.1.14", "10.20.1.20"]
    assert d["10.20.1.13-15"] == ["10.20.1.15"]          # IP trùng: lấy dải đầu tiên
    assert d["10.0.0.0/30"] == ["10.0.0.1", "10.0.0.2"] and d["AV"] == ["10.20.3.5", "10.20.3.6"]
    assert len(R.all_ips(g)) == len(set(R.all_ips(g))) == 10


def test_parse_range_lines_errors_name_the_line():
    with pytest.raises(R.RangeError) as e:
        R.parse_range_lines("192.168.1.1-3\n\n192.168.1.300  # sai\n10.0.0.0-10.2.0.0")
    msg = str(e.value)
    assert "Dòng 3: '192.168.1.300' không hợp lệ" in msg and "Dòng 4" in msg and "quá lớn" in msg
    assert R.range_summary("192.168.1.1-254\n10.0.0.1") == ("2 dải, 255 địa chỉ", False)
    assert R.range_summary("abc")[1] is True


def test_migrate_history_and_saved_line():
    cfg = {"cam_history": ["192.168.1.1-254", "10.0.0.1-5"], "ping_history": ["10.0.0.1-5", "172.16.0.0/24"]}
    assert [i["text"] for i in R.migrate_history(cfg)] == ["192.168.1.1-254", "10.0.0.1-5", "172.16.0.0/24"]
    assert R.migrate_history({"saved_ranges": []}) == []
    assert R.saved_line({"text": "10.0.0.1-5", "name": "AV"}) == "10.0.0.1-5  # AV"


def test_write_xlsx_multi_openpyxl(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    p = str(tmp_path / "m.xlsx")
    write_xlsx_multi(p, [("A", ["STT", "IP", "X"], [{"IP": "1.1.1.1", "X": 5}]),
                         ("B/c:d", ["STT", "Tên"], [{"Tên": "Thử tiếng Việt"}]), ("A", ["STT", "Y"], [])])
    wb = openpyxl.load_workbook(p)
    assert wb.sheetnames == ["A", "B_c_d", "A_2"]
    ws = wb["A"]
    assert [c.value for c in ws[1]] == ["STT", "IP", "X"] and ws["B2"].value == "1.1.1.1" and ws["C2"].value == 5
    assert ws.freeze_panes == "A2" and ws.auto_filter.ref == "A1:C2"
    assert wb["B_c_d"]["B2"].value == "Thử tiếng Việt"
    write_xlsx(p, [{"IP": "2.2.2.2"}], ["STT", "IP"], "Một sheet")
    assert openpyxl.load_workbook(p).sheetnames == ["Một sheet"]


def test_summary_sheets_merge_count_no_password():
    groups = [("CCTV", ["10.0.0.1", "10.0.0.2", "10.0.0.3"]), ("AV", ["10.0.1.1", "10.0.1.2"])]
    cam = [{"IP": "10.0.0.1", "Dải": "CCTV", "Hãng": "H", "Trạng thái": "OK", "Tài khoản": "admin",
            "_cred": ("admin", "MatKhauBiMat!")},
           {"IP": "10.0.0.2", "Dải": "CCTV", "Trạng thái": "Sai cả 2 tài khoản (hoặc lệch giờ camera)"},
           {"IP": "10.0.1.1", "Dải": "AV", "Trạng thái": "Có thiết bị, không thấy ONVIF"}]
    ping = [{"IP": "10.0.0.1", "Dải": "CCTV", "Trạng thái": "Online", "Phản hồi (ms)": 1},
            {"IP": "10.0.0.3", "Dải": "CCTV", "Trạng thái": "Offline"},
            {"IP": "10.0.1.2", "Dải": "AV", "Trạng thái": "Online"}]
    sheets = R.summary_sheets(cam, ping, groups, ["STT", "IP", "Dải", "Hãng", "Trạng thái", "Tài khoản"],
                              ["STT", "IP", "Dải", "Trạng thái"], "1.11")
    names = [s[0] for s in sheets]
    assert names == ["Tong_hop", "Camera_ONVIF", "Ping_IP", "Theo_dai", "Theo_hang", "Thong_tin"]
    tong = sheets[0][2]
    assert [r["IP"] for r in tong] == ["10.0.0.1", "10.0.0.2", "10.0.0.3", "10.0.1.1", "10.0.1.2"]
    r1 = tong[0]
    assert r1["Hãng"] == "H" and r1["Trạng thái ping"] == "Online" and r1["Tài khoản"] == "admin" and r1["Dải"] == "CCTV"
    by = {r["Dải"]: r for r in sheets[3][2]}
    assert by["CCTV"] == {"Dải": "CCTV", "Số địa chỉ": 3, "Online (ping)": 1, "Camera ONVIF OK": 1,
                          "Sai tài khoản": 1, "Không có ONVIF": 0}
    assert by["AV"]["Không có ONVIF"] == 1 and by["AV"]["Online (ping)"] == 1
    hang = {(r["Dải"], r["Hãng (MAC)"]): r for r in sheets[4][2]}
    assert hang[("CCTV", "(không có MAC / không rõ)")]["Số thiết bị"] == 2       # .1 (OK) + .2; .3 offline bỏ qua
    assert hang[("CCTV", "(không có MAC / không rõ)")]["Camera ONVIF OK"] == 1
    assert any(r["Mục"] == "Ngày dữ liệu hãng MAC (IEEE)" and r["Giá trị"] for r in sheets[5][2])
    assert all("_cred" not in r for _, _, rows in sheets for r in rows)
    empty = R.summary_sheets([], [], [], ["STT", "IP"], ["STT", "IP"])
    assert empty[1][2] == [{"IP": R.NO_DATA}] and empty[2][2] == [{"IP": R.NO_DATA}]
    assert empty[4][2] == [{"Dải": R.NO_DATA}]


def test_cli_two_named_ranges_ping_and_onvif(tmp_path):
    """Dòng lệnh: --range-file 2 dải đặt tên + --ping -> Excel tổng hợp 5 sheet, cột Dải đúng, không có mật khẩu."""
    openpyxl = pytest.importorskip("openpyxl")
    from mock_onvif import MockCamera
    a = MockCamera(host="127.0.0.61", kind="motor", password="Bi_Mat_123").start()
    b = MockCamera(host="127.0.0.71", kind="vivotek", password="Bi_Mat_123").start()
    try:
        rf = tmp_path / "ranges.txt"
        rf.write_text("# thử\n127.0.0.61-62  # CCTV\n127.0.0.71  # AV\n", encoding="utf-8")
        out = str(tmp_path / "tonghop.xlsx")
        env = dict(os.environ, PYTHONIOENCODING="utf-8")
        r = subprocess.run([sys.executable, os.path.join(ROOT, "QuetCamera.py"), "--range-file", str(rf), "--ping",
                            "--cred", "admin:Bi_Mat_123", "--ports", f"{a.port},{b.port}", "--timeout", "2",
                            "--out", out], capture_output=True, text=True, encoding="utf-8", env=env, timeout=180)
        assert r.returncode == 0, r.stdout + r.stderr
        wb = openpyxl.load_workbook(out)
        assert wb.sheetnames == ["Tong_hop", "Camera_ONVIF", "Ping_IP", "Theo_dai", "Theo_hang", "Thong_tin"]
        head = [c.value for c in wb["Tong_hop"][1]]
        col = {h: i for i, h in enumerate(head)}
        tong = {row[col["IP"]]: row for row in wb["Tong_hop"].iter_rows(min_row=2, values_only=True)}
        assert tong["127.0.0.61"][col["Dải"]] == "CCTV" and tong["127.0.0.71"][col["Dải"]] == "AV"
        assert tong["127.0.0.61"][col["Trạng thái ONVIF"]] == "OK" and tong["127.0.0.71"][col["Trạng thái ONVIF"]] == "OK"
        assert tong["127.0.0.61"][col["Loại (đoán)"]] == "Camera" and tong["127.0.0.61"][col["Tin cậy"]] == "Cao"
        hang = list(wb["Theo_hang"].iter_rows(min_row=2, values_only=True))
        assert sum(r[3] for r in hang) == 3 and sum(r[5] for r in hang) == 2      # 127.0.0.62 cũng trả lời ping (loopback)
        by = {row[1]: row for row in wb["Theo_dai"].iter_rows(min_row=2, values_only=True)}
        assert by["CCTV"][2] == 2 and by["CCTV"][4] == 1 and by["AV"][4] == 1
        with zipfile.ZipFile(out) as z:
            blob = b"".join(z.read(n) for n in z.namelist())
        assert b"Bi_Mat_123" not in blob                          # không có mật khẩu trong file
    finally:
        a.stop()
        b.stop()
