"""Vị trí cửa sổ chính khi mở app: luôn nằm trọn trong một màn hình đang có."""
import pytest

import qc_liveview as L
import qc_tabs

TWO = L._fake_monitors("0,0,1920,1080;1920,0,1920,1080")
LEFT = L._fake_monitors("0,0,1920,1080;-1920,0,1920,1080")
SMALL = L._fake_monitors("0,0,1280,720")


@pytest.mark.parametrize("saved,mons,no", [
    (None, TWO, 0), ("", TWO, 0), ("hong", TWO, 0),
    ("1366x800+-600+60", TWO, 0),            # lệch ra ngoài bên trái
    ("1366x800+2100+100", TWO, 1),           # màn hình phụ bên phải
    ("1366x800+-1700+100", LEFT, 1),         # màn hình phụ bên trái (toạ độ âm)
    ("1366x800+2100+100", SMALL, 0),         # màn hình phụ đã rút
    ("1920x1040+0+0", SMALL, 0),
])
def test_start_rect(saved, mons, no):
    x, y, w, h = qc_tabs.start_rect(saved, mons)
    wx, wy, ww, wh = mons[no]["work"]
    assert wx <= x and wy <= y and x + w <= wx + ww and y + h <= wy + wh


def test_khong_doc_duoc_man_hinh():
    assert qc_tabs.start_rect("1366x800+0+0", []) is None
