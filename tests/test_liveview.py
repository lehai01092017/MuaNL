"""L1: lưới 1/4/8/16/32/64, luồng tự động, bố cục, màn hình."""
import pytest

import qc_liveview as L


@pytest.mark.parametrize("n", L.GRIDS)
def test_grid_counts_and_coverage(n):
    w, h = 1601, 903
    cells = L.grid_cells(n, w, h)
    assert len(cells) == n
    assert sum(cw * ch for _, _, cw, ch in cells) == w * h          # phủ kín, không chồng
    for x, y, cw, ch in cells:
        assert x >= 0 and y >= 0 and x + cw <= w and y + ch <= h


def test_grid_8_big_plus_7():
    cells = L.grid_cells(8, 400, 400)
    assert cells[0] == (0, 0, 300, 300)
    assert all(c[2] == 100 and c[3] == 100 for c in cells[1:])


def test_grid_32_is_8x4():
    cells = L.grid_cells(32, 800, 400)
    assert len({c[0] for c in cells}) == 8 and len({c[1] for c in cells}) == 4


def test_cell_at_and_stream():
    cells = L.grid_cells(4, 200, 100)
    assert L.cell_at(cells, 150, 80) == 3 and L.cell_at(cells, 500, 500) is None
    assert L.auto_stream(8) == "main" and L.auto_stream(16) == "sub"
    assert L.fps_for(16) == 15 and L.fps_for(64) == 8


def test_layout_normalize_roundtrip():
    d = {"windows": [{"embedded": True, "grid": 16, "cells": [{"ip": "10.0.0.1", "stream": "sub"}, None, {"ip": ""}]},
                     {"monitor": "\\\\.\\DISPLAY2", "rect": [1920, 0, 960, 600], "fullscreen": True,
                      "grid": 64, "cells": [{"ip": "10.0.0.2", "fisheye_mode": "4R"}]}]}
    n = L.normalize_layout(d)
    assert n["windows"][0]["embedded"] and n["windows"][0]["grid"] == 16
    assert n["windows"][0]["cells"][0] == {"ip": "10.0.0.1", "stream": "sub"}
    assert n["windows"][0]["cells"][2] is None and len(n["windows"][0]["cells"]) == 64
    w = n["windows"][1]
    assert w["fullscreen"] and w["cells"][0] == {"ip": "10.0.0.2", "stream": "auto", "fisheye_mode": "4R"}
    assert L.normalize_layout({"windows": [{"grid": 7}]})["windows"][1]["grid"] == 4


def test_place_rect_missing_monitor():
    mons = [{"name": "\\\\.\\DISPLAY1", "rect": [0, 0, 1920, 1080], "work": [0, 0, 1920, 1040], "primary": True},
            {"name": "\\\\.\\DISPLAY2", "rect": [1920, 0, 1920, 1080], "work": [1920, 0, 1920, 1040], "primary": False}]
    assert L.place_rect([2000, 50, 800, 600], "\\\\.\\DISPLAY2", mons) == ([2000, 50, 800, 600], True)
    rect, same = L.place_rect([4000, 50, 800, 600], "\\\\.\\DISPLAY3", mons)
    assert not same and 0 <= rect[0] < 1920 and rect[2:] == [800, 600]
    assert L.monitor_of([2100, 100, 400, 300], mons) == "\\\\.\\DISPLAY2"


def test_monitors_real():
    mons = L.monitors()
    assert mons and any(m["primary"] for m in mons)


# ---------------------------------------------------------------- v2.1: zoom, F11, màn hình, tiêu đề
def test_zoom_at_keeps_point_under_cursor():
    st = L.new_zoom()
    cw, ch, mx, my = 640, 360, 412, 101
    before = L.source_point(st, mx, my, cw, ch)
    for _ in range(3):
        L.zoom_at(st, mx, my, L.ZOOM_STEP, cw, ch)
    assert abs(st["z"] - 1.25 ** 3) < 1e-9                       # ≈ ×1,95
    after = L.source_point(st, mx, my, cw, ch)
    assert abs((after[0] - before[0]) * cw) <= 2 and abs((after[1] - before[1]) * ch) <= 2


def test_zoom_letterbox_and_limits():
    st = L.new_zoom()
    for _ in range(40):
        L.zoom_at(st, 100, 100, 1.25, 800, 800, aspect=16 / 9)    # ô vuông, ảnh 16:9 có viền
    assert st["z"] == L.ZOOM_MAX
    L.zoom_at(st, 0, 0, 0.001, 800, 800)
    assert st["z"] == 1.0 and st["cx"] == 0.5 and st["cy"] == 0.5


def test_pan_and_crop_inside_frame():
    st = {"z": 4.0, "cx": 0.5, "cy": 0.5}
    L.pan(st, 10000, 10000, 640, 360)                             # kéo rất xa -> dừng ở mép
    x, y, w, h = L.crop_rect(st, 1920, 1080)
    assert (x, y) == (0, 0) and (w, h) == (480, 270)
    st = {"z": 50, "cx": 2, "cy": -1}
    x, y, w, h = L.crop_rect(st, 1920, 1080)
    assert w == 96 and h == 54 and 0 <= x <= 1920 - w and 0 <= y <= 1080 - h


def test_zoom_plan_optical_then_digital_and_back():
    assert L.zoom_plan({"z": 1, "optical": True, "maxed": False}, 3) == [("optical", 3)]
    assert L.zoom_plan({"z": 1, "optical": True, "maxed": True}, 2) == [("digital", 1.5625)]
    p = L.zoom_plan({"z": 5, "optical": True, "maxed": True}, -10)
    assert p[0][0] == "digital" and abs(5 * p[0][1] - 1) < 1e-9 and p[1][0] == "optical" and p[1][1] < 0
    assert L.zoom_plan({"z": 1, "optical": False}, 50) == [("digital", 20.0)]          # dừng đúng ×20
    assert L.zoom_plan({"z": 20, "optical": False}, 1) == []
    assert L.zoom_plan({"z": 1, "optical": True, "digital": False, "maxed": True}, 2) == []   # Ctrl: chỉ quang
    assert L.zoom_plan({"z": 3, "optical": False, "zmax": 4}, 5)[0][1] * 3 <= 4 + 1e-9


def test_optical_maxed():
    assert L.optical_maxed([0.5, 0.995])
    assert not L.optical_maxed([0.5, 0.6])
    assert L.optical_maxed([0.7, 0.7, 0.7])                      # 2 lần không đổi
    import numpy as np
    a = np.zeros((18, 32), np.uint8)
    assert L.optical_maxed([a, a.copy(), a.copy()]) and not L.optical_maxed([a, a + 50, a + 100])


def test_zoom_label():
    assert L.zoom_label(1.0) == ""
    assert L.zoom_label(6.25) == "🔍 Số ×6,2" or L.zoom_label(6.25) == "🔍 Số ×6,3"
    assert L.zoom_label(4.0, 1.0, True, False, True) == "🔍 Quang tối đa · Số ×4,0"
    assert L.zoom_label(1.0, 0.35, False, True, True) == "🔍 Quang 35%…"


class _W:
    def __init__(self, top, from_f11=False, full=False):
        self.top, self.from_f11, self.full = top, from_f11, full


def test_f11_and_esc_targets():
    main, t1, t2 = object(), object(), object()
    w1, w2 = _W(t1), _W(t2, from_f11=True, full=True)
    assert L.f11_target(main, main, [w1]) == ("open_f11", None)
    assert L.f11_target(main, main, [w1, w2]) == ("close", w2)        # không mở cái thứ hai
    assert L.f11_target(t1, main, [w1, w2]) == ("toggle", w1)         # cửa sổ tách: chỉ chính nó
    assert L.f11_target(t2, main, [w1, w2]) == ("close", w2)
    assert L.esc_target(t2, main, [w1, w2]) == ("close", w2)
    assert L.esc_target(t1, main, [w1]) == ("none", None)
    w1.full = True
    assert L.esc_target(t1, main, [w1]) == ("exit_full", w1)
    assert L.esc_target(main, main, [w1]) == ("none", None)


def test_fake_monitors_and_choose(monkeypatch):
    monkeypatch.setenv("QC_FAKE_MONITORS", "0,0,1920,1080;1920,0,1920,1080;-1280,0,1280,1024")
    mons = L.monitors()
    assert [m["name"] for m in L.ordered(mons)] == ["\\\\.\\DISPLAY1", "\\\\.\\DISPLAY3", "\\\\.\\DISPLAY2"]
    assert L.monitor_label(mons[0], mons) == "Màn hình 1 (chính) 1920×1080"
    assert L.choose_monitor(mons, {"\\\\.\\DISPLAY1"})["name"] == "\\\\.\\DISPLAY3"
    assert L.choose_monitor(mons, {"\\\\.\\DISPLAY1", "\\\\.\\DISPLAY3"})["name"] == "\\\\.\\DISPLAY2"
    assert L.choose_monitor(mons, {m["name"] for m in mons})["name"] == "\\\\.\\DISPLAY3"   # hết chỗ: màn phụ
    m2 = mons[1]
    assert L.monitor_of([2500, 100, 800, 600], mons) == m2["name"]
    assert m2["rect"] == [1920, 0, 1920, 1080]                    # vùng toàn màn hình 2


def test_rel_rect_roundtrip_and_resolution_change():
    m = {"name": "D2", "rect": [1920, 0, 1920, 1080], "work": [1920, 0, 1920, 1040], "primary": False}
    rel = L.rel_rect([2112, 108, 960, 540], m)
    assert L.abs_rect(rel, m) == [2112, 108, 960, 540]
    m4k = {"name": "D2", "rect": [1920, 0, 3840, 2160], "work": [1920, 0, 3840, 2120], "primary": False}
    assert L.abs_rect(rel, m4k) == [2304, 216, 1920, 1080]        # đổi độ phân giải vẫn đúng chỗ
    rect, same = L.place_rect([2112, 108, 960, 540], "D2", [m4k], rel=rel)
    assert same and rect == [2304, 216, 1920, 1080]


def test_window_title():
    assert L.window_title("A", False, 2, 16) == "Live view – A – Màn hình 2 – 16 ô"
    assert L.window_title("", True, 1, 4) == "Live view – (chưa lưu)* – Màn hình 1 – 4 ô"


def test_layout_keeps_zoom_and_rel():
    d = {"name": "A", "windows": [{"embedded": True, "grid": 4, "cells": [{"ip": "1.1.1.1", "zoom": {"z": 3, "cx": .4, "cy": .5}}]},
                                  {"monitor": "D2", "rect": [1, 2, 3, 4], "rel": [.1, .1, .5, .5], "grid": 16, "cells": []}]}
    n = L.normalize_layout(d)
    assert n["name"] == "A" and n["windows"][0]["cells"][0]["zoom"]["z"] == 3 and n["windows"][1]["rel"] == [.1, .1, .5, .5]
    assert L.clean_cells([{"ip": "x", "zoom": {"z": 1}}], 1)[0] == {"ip": "x", "stream": "auto"}


def test_geom_negative_coordinates():
    import qc_tabs
    assert qc_tabs.geom(1920, -57, 1920, 1080) == "1920x1080+1920+-57"     # không phải "-57" (= cách mép dưới)
    assert qc_tabs.geom(-1280, 0, 800, 600) == "800x600+-1280+0"


# ---------------------------------------------------------------- Video Wall
def test_wall_presets_valid():
    for name in L.WALL_PRESETS:
        t = L.wall_preset(name)
        assert t and all(0 <= x["x"] <= 1 - x["w"] + 1e-9 and 0 <= x["y"] <= 1 - x["h"] + 1e-9 for x in t), name


def test_wall_rects_order_and_hit_topmost():
    t = L.wall_preset("1 ô + PIP góc phải dưới")
    rects = L.wall_rects(t, 1000, 500)
    assert [i for i, _ in rects] == [0, 1]                 # PIP vẽ sau = nằm trên
    x, y, w, h = rects[1][1]
    assert L.wall_hit(t, 1000, 500, x + w // 2, y + h // 2) == (1, "move")      # bấm giữa PIP -> PIP, không phải ô nền
    assert L.wall_hit(t, 1000, 500, 100, 100) == (0, "move")
    assert L.wall_hit(t, 1000, 500, x + 1, y + 1)[1] == "nw"
    assert L.wall_hit(t, 1000, 500, x + w - 2, y + h // 2)[1] == "e"
    L.wall_restack(t, 1, front=False)                      # PIP xuống dưới -> ô nền che mất
    assert L.wall_hit(t, 1000, 500, x + w // 2, y + h // 2)[0] == 0


def test_wall_drag_move_resize_clamp_snap():
    tile = {"x": 0.1, "y": 0.1, "w": 0.3, "h": 0.3, "z": 0}
    m = L.wall_drag(tile, "move", 0.2, 0.05)
    assert abs(m["x"] - 0.3) < 0.011 and abs(m["y"] - 0.15) < 0.011 and m["w"] == 0.3
    far = L.wall_drag(tile, "move", 5, 5)
    assert abs(far["x"] - 0.7) < 1e-9 and abs(far["y"] - 0.7) < 1e-9          # không ra ngoài khung
    se = L.wall_drag(tile, "se", 0.2, 0.1, snap=0)
    assert abs(se["w"] - 0.5) < 1e-9 and abs(se["h"] - 0.4) < 1e-9 and se["x"] == 0.1
    nw = L.wall_drag(tile, "nw", 0.5, 0.5, snap=0)                           # kéo quá -> giữ cỡ nhỏ nhất
    assert abs(nw["w"] - L.WALL_MIN) < 1e-9 and abs(nw["x"] + nw["w"] - 0.4) < 1e-9
    snapped = L.wall_drag(tile, "move", 0.013, 0)
    assert abs((snapped["x"] / L.WALL_SNAP) - round(snapped["x"] / L.WALL_SNAP)) < 1e-9


def test_wall_clean_and_layout_roundtrip():
    assert L.clean_wall(None) is None
    t = L.clean_wall([{"x": -1, "y": 2, "w": 5, "h": 0.01}, "rác", {"x": 0.5, "y": 0.5, "w": 0.2, "h": 0.2, "z": 7}])
    assert t[0] == {"x": 0.0, "y": 1.0 - L.WALL_MIN, "w": 1.0, "h": L.WALL_MIN, "z": 0} and len(t) == 2
    lay = L.normalize_layout({"windows": [{"embedded": True, "grid": 4, "cells": [{"ip": "1.1.1.1"}],
                                            "wall": L.wall_preset("Lưới 4 ô (2×2)")}]})
    assert len(lay["windows"][0]["wall"]) == 4
    assert len(L.copy_grid(lay["windows"][0])["wall"]) == 4
    g = L.grid_to_wall(8)
    assert len(g) == 8 and abs(g[0]["w"] - 0.75) < 1e-3                       # ô lớn 3/4
    assert L.window_title("A", False, 1, "Video Wall 3 ô") == "Live view – A – Màn hình 1 – Video Wall 3 ô"


def test_wall_stick_edges():
    a = {"x": 0.0, "y": 0.0, "w": 0.5, "h": 0.5, "z": 0}
    b = {"x": 0.6, "y": 0.2, "w": 0.3, "h": 0.3, "z": 1}
    m = L.wall_drag(b, "move", -0.09, 0.0, snap=0, others=[a])          # cạnh trái 0.51 -> hít vào 0.5 (cạnh phải ô a)
    assert abs(m["x"] - 0.5) < 1e-9
    m = L.wall_drag(b, "move", -0.05, 0.0, snap=0, others=[a])          # 0.55: còn xa -> không hít
    assert abs(m["x"] - 0.55) < 1e-9
    m = L.wall_drag(b, "move", 0.0, -0.21, snap=0, others=[a])          # cạnh trên -0.01 -> hít mép khung 0
    assert abs(m["y"]) < 1e-9
    r = L.wall_drag(b, "s", 0, -0.005, snap=0, others=[a])              # cạnh dưới 0.495 -> hít 0.5 (đáy ô a)
    assert abs(r["y"] + r["h"] - 0.5) < 1e-9
    r = L.wall_drag(b, "e", 0.095, 0, snap=0, others=[a])               # cạnh phải 0.995 -> hít mép khung 1
    assert abs(r["x"] + r["w"] - 1.0) < 1e-9
    m = L.wall_drag(b, "move", -0.09, 0.0, snap=0, others=[a], stick=0)  # tắt dính cạnh
    assert abs(m["x"] - 0.51) < 1e-9
    gx, gy = L.wall_guides(L.wall_drag(b, "move", -0.09, 0.3, snap=0, others=[a]), [a])
    assert 0.5 in gx and 0.5 in gy


def test_holds_clean_and_layout():
    assert L.clean_holds({"1": "127.0.0.9", 2: None, "x": "a", "99": "b"}) == {1: "127.0.0.9", 2: ""}
    assert L.hold_ip("chờ 192.168.1.70 cổng") == "192.168.1.70" and L.hold_ip("ghi chú") == ""
    lay = L.normalize_layout({"windows": [{"embedded": True, "grid": 4, "cells": [], "holds": {"2": "10.0.0.5"}}]})
    assert lay["windows"][0]["holds"] == {2: "10.0.0.5"}
    assert L.copy_grid({"grid": 4, "cells": [], "holds": {"3": ""}})["holds"] == {3: ""}


def test_hide_covered_texts():
    texts = [(5, 5, "ô1"), (50, 50, "ô1 giữa"), (60, 60, "ô2")]
    owners = [(0, (0, 0, 100, 100)), (2, (40, 40, 40, 40))]
    assert L.hide_covered_texts(texts, owners) == [(5, 5, "ô1"), (60, 60, "ô2")]


def test_common_layouts_big_cells():
    assert L.GRIDS == [1, 2, 3, 4, 6, 8, 9, 10, 12, 13, 16, 20, 25, 32, 36, 64]
    c13 = L.grid_cells(13, 400, 400)
    assert c13[0] == (100, 100, 200, 200) and len(c13) == 13                  # 1 lớn giữa + 12 xung quanh
    c10 = L.grid_cells(10, 400, 400)
    assert c10[0] == (0, 0, 200, 200) and c10[1] == (200, 0, 200, 200)        # 2 lớn trên + 8 nhỏ
    c6 = L.grid_cells(6, 300, 300)
    assert c6[0] == (0, 0, 200, 200) and all(c[2] == 100 for c in c6[1:])
    c3 = L.grid_cells(3, 300, 200)
    assert c3[0] == (0, 0, 200, 200) and c3[1] == (200, 0, 100, 100)
    assert set(L.GRID_LABEL) == set(L.GRIDS)


def test_wall_large_presets_and_custom_grid():
    names = list(L.WALL_PRESETS)
    for n in L.GRIDS[1:]:
        assert "Lưới " + L.GRID_LABEL[n] in names
    for name in names:                                         # mọi mẫu: ô nằm trong khung, không chồng (trừ mẫu PIP)
        t = L.wall_preset(name)
        assert 1 <= len(t) <= L.WALL_MAX, name
        if "PIP" not in name and "giữa + 4 góc" not in name:
            area = sum(x["w"] * x["h"] for x in t)
            assert abs(area - 1.0) < 1e-6, (name, area)
    assert len(L.wall_preset("Lưới 64 ô (8×8)")) == 64
    assert len(L.wall_preset("1 lớn giữa + 32 (6×6)")) == 33
    assert len(L.wall_preset("4 lớn + 20 nhỏ (6×6)")) == 24
    g = L.wall_grid(7, 5)
    assert len(g) == 35 and abs(g[0]["w"] - 1 / 7) < 1e-9 and abs(g[0]["h"] - 0.2) < 1e-9
    assert len(L.wall_grid(20, 20)) == 64 and len(L.wall_grid(0, 3)) == 3        # giới hạn 1–8


def test_wall_stream_choice():
    big = L.wall_preset("1 lớn giữa + 32 (6×6)")
    assert L.wall_stream(big, 0) == "main" and L.wall_stream(big, 1) == "sub"
    pip = L.wall_preset("1 ô + PIP góc phải dưới")
    assert L.wall_stream(pip, 0) == "main" and L.wall_stream(pip, 1) == "sub"       # PIP nhỏ: luồng phụ
    assert L.wall_stream(L.wall_grid(2, 2), 0) == "main" and L.wall_stream(L.wall_grid(4, 4), 0) == "sub"


def test_tile_title():
    assert L.tile_title(0, {"kind": "source", "model": "USB2.0 PC CAMERA"}, "webcam:USB2.0 PC CAMERA") ==         "Nguồn 1: USB2.0 PC CAMERA"
    # camera: IP như cũ (kèm luồng), không đổi thành "Nguồn N"
    assert L.tile_title(4, {"ip": "192.168.1.64", "model": "DS-2CD"}, "192.168.1.64", "main") == "192.168.1.64  main"
    assert L.tile_title(1, {"name": "Cổng chính"}, "10.0.0.5") == "10.0.0.5"
    assert L.tile_title(2, None, "1.2.3.4") == "1.2.3.4"


def test_fit_text():
    m = len                                              # 1 ký tự = 1 pixel
    assert L.fit_text("ngắn", 10, m) == "ngắn"
    assert L.fit_text("Nguồn 8: THĂNG TIẾN 20 NĂM", 12, m) == "Nguồn 8: TH…"
    assert len(L.fit_text("x" * 100, 20, m)) == 20
    assert L.fit_text("abc", 0, m) == ""
    assert L.fit_text("abc", None, m) == "abc"
