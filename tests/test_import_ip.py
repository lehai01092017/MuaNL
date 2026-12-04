"""L1: nạp danh sách IP từ Excel/CSV (đọc .xlsx không cần thư viện, cột IP/Dải, dải liên tiếp, file app xuất)."""
import zipfile

import pytest

import qc_report as R
from qc_ui import write_xlsx, write_xlsx_multi


def _sheet(rows):
    out = ['<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>']
    for ri, row in enumerate(rows, 1):
        out.append(f'<row r="{ri}">')
        for ci, v in enumerate(row):
            if v is None:
                continue
            ref = f"{chr(65 + ci)}{ri}"
            out.append(f'<c r="{ref}" t="s"><v>{v}</v></c>')       # v = chỉ số trong sharedStrings
        out.append("</row>")
    out.append("</sheetData></worksheet>")
    return "".join(out)


def excel_like(path, shared, rows):
    """File giống Excel thật lưu: sharedStrings, đường dẫn tuyệt đối trong rels, ô bỏ trống."""
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("xl/workbook.xml",
                   '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
                   '<sheets><sheet name="Danh sách" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="x" Target="/xl/worksheets/sheet1.xml"/></Relationships>')
        z.writestr("xl/sharedStrings.xml",
                   '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                   + "".join(f"<si><t>{s}</t></si>" for s in shared) + "</sst>")
        z.writestr("xl/worksheets/sheet1.xml", _sheet(rows))
    return path


def test_compress_consecutive():
    ips = ["192.168.1.3", "192.168.1.1", "192.168.1.2", "192.168.1.9", "10.0.0.255", "10.0.1.0"]
    assert R._compress(ips) == ["10.0.0.255-10.0.1.0", "192.168.1.1-3", "192.168.1.9"]


def test_excel_with_ip_and_name_columns(tmp_path):
    shared = ["Vị trí", "IP", "Khu vực", "Cổng chính", "192.168.1.10", "Nhà A",
              "192.168.1.11", "192.168.1.30", "Nhà B", "chưa có", "Kho"]
    rows = [[0, 1, 2],                         # tiêu đề: Vị trí | IP | Khu vực
            [3, 4, 5],
            [None, 6, 5],                      # ô A trống
            [3, 7, 8],
            [3, 9, 10]]                        # "chưa có" trong cột IP -> bỏ qua
    p = excel_like(str(tmp_path / "ds.xlsx"), shared, rows)
    text, n, skipped = R.ip_lines_from_tables(R.read_table_file(p), "ds")
    assert text.splitlines() == ["192.168.1.10-11  # Nhà A", "192.168.1.30  # Nhà B"]
    assert (n, skipped) == (3, 1)
    groups = R.parse_range_lines(text)             # ô nhập đọc lại được
    assert [(g, len(ips)) for g, ips in groups] == [("Nhà A", 2), ("Nhà B", 1)]


def test_no_header_takes_ip_like_cells_and_ranges(tmp_path):
    p = str(tmp_path / "x.csv")
    with open(p, "w", encoding="utf-8") as fh:
        fh.write("cam 1;192.168.5.1\ncam 2;192.168.5.2\nghi chú;10.1.1.0/30\nsai;192.168.5.300\n;192.168.6.1-3\n")
    text, n, _ = R.ip_lines_from_tables(R.read_table_file(p), "x")
    assert text.splitlines() == ["10.1.1.1-2  # x", "192.168.5.1-2  # x", "192.168.6.1-3  # x"]
    assert n == 7


def test_app_export_skips_summary_sheets(tmp_path):
    """File app xuất: sheet chi tiết có cột IP + Dải; sheet 'Theo dải' ghi cả dải -> không được nạp cả dải."""
    p = str(tmp_path / "xuat.xlsx")
    cols = ["STT", "IP", "Dải", "MAC"]
    write_xlsx_multi(p, [
        ("Ping", cols, [{"IP": "192.168.1.5", "Dải": "Tầng 1"}, {"IP": "192.168.1.6", "Dải": "Tầng 1"},
                        {"IP": "192.168.2.7", "Dải": "192.168.2.1-254"}]),
        ("Theo dải", ["STT", "Dải", "Số địa chỉ"], [{"Dải": "192.168.2.1-254", "Số địa chỉ": 254}]),
    ])
    text, n, _ = R.ip_lines_from_tables(R.read_table_file(p), "xuat")
    assert n == 3
    assert text.splitlines() == ["192.168.1.5-6  # Tầng 1", "192.168.2.7  # 192.168.2.1-254"]


def test_single_export_roundtrip_and_dupes(tmp_path):
    p = str(tmp_path / "a.xlsx")
    write_xlsx(p, [{"IP": "10.0.0.2"}, {"IP": "10.0.0.1"}, {"IP": "10.0.0.2"}], ["STT", "IP"])
    text, n, _ = R.ip_lines_from_tables(R.read_table_file(p), "a")
    assert text == "10.0.0.1-2  # a" and n == 2


def test_xls_old_format_clear_error(tmp_path):
    p = tmp_path / "cu.xls"
    p.write_bytes(b"\xd0\xcf\x11\xe0")
    with pytest.raises(ValueError, match="xlsx"):
        R.read_table_file(str(p))
