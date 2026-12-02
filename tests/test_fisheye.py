"""L1: dewarp mắt cá – bản đồ đúng kích thước, điểm tâm ↔ tâm, tự dò vòng tròn, kéo/zoom vùng ảo."""
import math

import numpy as np

import qc_fisheye as F


def test_center_maps_to_center():
    for mount, tilt in (("ceiling", -90.0), ("desk", 90.0), ("wall", 0.0)):
        cfg = F.default_config(mount, "4R")
        F.set_circle(cfg, 300, 280, 250, 640, 560)
        cfg["views"][0] = {"pan": 0.0, "tilt": tilt, "fov": 60.0}
        mx, my = F.build_map("R", 0, 101, 81, 640, 560, cfg)
        assert mx.shape == (81, 101) and my.shape == (81, 101)
        assert abs(mx[40, 50] - 300) < 1.0 and abs(my[40, 50] - 280) < 1.0, (mount, mx[40, 50], my[40, 50])


def test_horizon_on_circle_edge_for_ceiling():
    cfg = F.default_config("ceiling", "4R")
    F.set_circle(cfg, 360, 360, 330, 720, 720)
    cfg["views"][0] = {"pan": 90.0, "tilt": 0.0, "fov": 40.0}
    mx, my = F.build_map("R", 0, 41, 41, 720, 720, cfg)
    r = math.hypot(mx[20, 20] - 360, my[20, 20] - 360)
    assert abs(r - 330) < 2.0          # nhìn ngang = mép vòng tròn ảnh (FOV 180°)


def test_dewarp_sizes_all_modes():
    img = F.synthetic_fisheye(400)
    for mode in F.MODES:
        cfg = F.default_config("ceiling", mode)
        out = F.dewarp(img, cfg, 320, 200)
        assert out.shape == (200, 320, 3), mode
        assert out.mean() > 20, mode   # có hình, không đen trơn


def test_panorama_columns_follow_azimuth():
    """Ảnh tổng hợp: màu theo phương vị -> panorama 1P: màu (hue) tăng dần từ trái sang phải."""
    import cv2
    img = F.synthetic_fisheye(600)
    out = F.dewarp(img, F.default_config("ceiling", "1P"), 360, 60)
    hsv = cv2.cvtColor(out, cv2.COLOR_BGR2HSV)
    hues = [int(np.median(hsv[25:35, x, 0])) for x in (30, 120, 210, 300)]
    assert hues == sorted(hues), hues


def test_detect_circle():
    img = F.synthetic_fisheye(720)
    cx, cy, r = F.detect_circle(img)
    assert abs(cx - 360) < 6 and abs(cy - 360) < 6 and abs(r - 331) < 8


def test_regions_and_hit():
    regs = F.regions("1O3R", 400, 300)
    assert [r[0] for r in regs] == ["O", "R", "R", "R"]
    assert F.region_at("4R", 400, 300, 390, 290)[1] == 3
    assert F.region_at("1P", 400, 300, 10, 10)[0] == "P"


def test_drag_and_zoom_view():
    cfg = F.default_config("ceiling", "4R")
    v0 = dict(cfg["views"][1])
    F.drag_view(cfg, 1, 50, -20, 200, 150)
    assert cfg["views"][1]["pan"] != v0["pan"] and cfg["views"][1]["tilt"] < v0["tilt"]
    F.zoom_view(cfg, 1, 3)
    assert cfg["views"][1]["fov"] < v0["fov"]


def test_map_cache_reused():
    cfg = F.default_config("ceiling", "1P")
    a = F.build_map("P", 0, 200, 80, 640, 640, cfg)
    b = F.build_map("P", 0, 200, 80, 640, 640, cfg)
    assert a is b
