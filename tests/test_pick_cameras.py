"""L1 giao diện: hộp tick camera 'Áp dụng cho camera khác' – lọc cùng loại, tick từng cái / tất cả."""
import tkinter as tk

import pytest

import qc_tabs_more as T


class FakeStore:
    def __init__(self, cams):
        self.cams = cams

    def all(self):
        return list(self.cams)


class FakeApp:
    def __init__(self, root, cams):
        self.root, self.store = root, FakeStore(cams)


@pytest.fixture
def root():
    try:
        r = tk.Tk()
    except tk.TclError:
        pytest.skip("không có màn hình")
    r.withdraw()
    yield r
    r.destroy()


CAMS = [{"ip": "10.0.0.1", "maker": "Hik", "model": "A"}, {"ip": "10.0.0.2", "maker": "Hik", "model": "A"},
        {"ip": "10.0.0.3", "maker": "Hik", "model": "A"}, {"ip": "10.0.0.4", "maker": "Dahua", "model": "B"},
        {"ip": "10.0.0.5", "maker": "Dahua", "model": "B"}]


def test_same_type_default_and_toggle(root):
    got = []
    w = T.pick_cameras(FakeApp(root, CAMS), "x", got.extend, exclude="10.0.0.1", current_type="Hik A")
    assert w.cur_type() == "Hik A"
    assert set(w.tv.get_children()) == {"10.0.0.2", "10.0.0.3"}          # chỉ cùng loại, bỏ camera đang xem
    assert w.checked == {"10.0.0.2", "10.0.0.3"}                          # tick sẵn cả loại
    w.toggle("10.0.0.3")
    assert w.checked == {"10.0.0.2"} and w.tv.set("10.0.0.3", "chk") == "☐"
    w.set_type("Dahua B")
    assert set(w.tv.get_children()) == {"10.0.0.4", "10.0.0.5"}
    w.set_all(True)
    w.set_type(None)
    assert len(w.tv.get_children()) == 4
    w.ok()
    assert got == ["10.0.0.2", "10.0.0.4", "10.0.0.5"]


def test_select_all_and_clear(root):
    got = []
    w = T.pick_cameras(FakeApp(root, CAMS), "x", got.extend, exclude="10.0.0.4", current_type="Dahua B")
    assert w.checked == {"10.0.0.5"}
    w.set_type(None)
    w.set_all(True)
    assert len(w.checked) == 4
    w.set_all(False)
    assert not w.checked
    w.ok()
    assert got == []


def test_no_other_same_type_shows_all(root):
    w = T.pick_cameras(FakeApp(root, CAMS[:4]), "x", lambda ips: None, exclude="10.0.0.4", current_type="Dahua B")
    assert w.cur_type() is None and len(w.tv.get_children()) == 3 and not w.checked
    w.destroy()
