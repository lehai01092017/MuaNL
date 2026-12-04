# -*- coding: utf-8 -*-
"""Tải dữ liệu hãng MAC từ IEEE (MA-L, MA-M, MA-S; dự phòng Wireshark manuf) -> data/oui_db.txt.gz + data/oui_meta.json.
Chạy: python tools/build_oui.py   (dữ liệu công khai, commit vào repo để build không phụ thuộc mạng)."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import qc_oui  # noqa: E402


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    entries, source = qc_oui.download_entries()
    data = os.path.join(ROOT, "data")
    meta = qc_oui.write_db(os.path.join(data, qc_oui.DB_NAME), entries, source)
    qc_oui.save_meta(os.path.join(data, "oui_meta.json"), meta)
    print(f"Đã ghi {meta['rows']} dòng ({meta['by_bits']}), ngày {meta['date']}, nguồn {source}")


if __name__ == "__main__":
    main()
