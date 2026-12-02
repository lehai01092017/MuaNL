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
