# -*- coding: utf-8 -*-
"""Dewarp ảnh camera mắt cá (mô hình equidistant: r = R·θ/θmax) bằng cv2.remap.

Toạ độ camera mắt cá: z = trục quang, x = phải, y = xuống.
Toạ độ thế giới: Z hướng lên trời; hướng nhìn = (phương vị a, độ cao e) -> (cos e·sin a, cos e·cos a, sin e).
Kiểu lắp: trần (trục quang chĩa xuống), bàn (chĩa lên), tường (chĩa ngang).
Chế độ: 1O gốc · 1P panorama · 2P hai nửa · 4R bốn vùng · 1O3R gốc + 3 vùng.
"""
import math
from collections import OrderedDict

import numpy as np

try:
    import cv2
except ImportError:          # cho phép import để chạy test logic không cần OpenCV
    cv2 = None

MODES = ["1O", "1P", "2P", "4R", "1O3R"]
MODE_LABEL = {"1O": "1O – ảnh gốc", "1P": "1P – panorama", "2P": "2P – hai nửa",
              "4R": "4R – 4 vùng", "1O3R": "1O3R – gốc + 3 vùng"}
MOUNTS = {"ceiling": "Trần", "wall": "Tường", "desk": "Bàn"}


def default_config(mount="ceiling", mode="1P"):
    e = {"ceiling": -35.0, "desk": 35.0, "wall": 0.0}[mount]
    if mount == "wall":
        views = [{"pan": a, "tilt": 0.0, "fov": 70.0} for a in (-60.0, -20.0, 20.0, 60.0)]
    else:
        views = [{"pan": a, "tilt": e, "fov": 80.0} for a in (0.0, 90.0, 180.0, 270.0)]
    # cx, cy, r: tỷ lệ so với chiều rộng/cao ảnh (None = tự dò)
    return {"enabled": True, "mount": mount, "mode": mode, "fov": 180.0,
            "cx": None, "cy": None, "r": None, "views": views}


# ---------------------------------------------------------------- dò vòng tròn ảnh
def detect_circle(img):
    """Tìm tâm và bán kính vòng tròn ảnh mắt cá (ngưỡng + minEnclosingCircle). Trả về (cx, cy, r) theo pixel."""
    h, w = img.shape[:2]
    fallback = (w / 2.0, h / 2.0, min(w, h) / 2.0)
    if cv2 is None:
        return fallback
    gray = img if img.ndim == 2 else cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    gray = cv2.GaussianBlur(gray, (5, 5), 0)
    _, th = cv2.threshold(gray, 18, 255, cv2.THRESH_BINARY)
    th = cv2.morphologyEx(th, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    cnts, _ = cv2.findContours(th, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cnts:
        return fallback
    c = max(cnts, key=cv2.contourArea)
    if cv2.contourArea(c) < 0.15 * w * h:
        return fallback
    (cx, cy), r = cv2.minEnclosingCircle(c)
    if r < 0.2 * min(w, h):
        return fallback
    return float(cx), float(cy), float(r)


def circle_px(cfg, w, h):
    if cfg.get("cx") is None or cfg.get("cy") is None or cfg.get("r") is None:
        return w / 2.0, h / 2.0, min(w, h) / 2.0
    return cfg["cx"] * w, cfg["cy"] * h, cfg["r"] * min(w, h)


def set_circle(cfg, cx, cy, r, w, h):
    cfg["cx"], cfg["cy"], cfg["r"] = cx / w, cy / h, r / min(w, h)
    return cfg


# ---------------------------------------------------------------- hình học
def world_dir(a_deg, e_deg):
    a, e = np.radians(a_deg), np.radians(e_deg)
    return np.stack([np.cos(e) * np.sin(a), np.cos(e) * np.cos(a), np.sin(e)], axis=-1)


def world_to_cam(v, mount):
    """v[..., 3] thế giới -> toạ độ camera mắt cá."""
    x, y, z = v[..., 0], v[..., 1], v[..., 2]
    if mount == "ceiling":
        return np.stack([x, -y, -z], axis=-1)
    if mount == "desk":
        return np.stack([x, y, z], axis=-1)
    return np.stack([x, -z, y], axis=-1)          # tường: trục quang = Y thế giới


def cam_to_world(c, mount):
    x, y, z = c[..., 0], c[..., 1], c[..., 2]
    if mount == "ceiling":
        return np.stack([x, -y, -z], axis=-1)
    if mount == "desk":
        return np.stack([x, y, z], axis=-1)
    return np.stack([x, z, -y], axis=-1)


def project(cam_vec, cx, cy, R, fov_deg=180.0):
    """Vector camera -> toạ độ pixel ảnh mắt cá. Ngoài vòng tròn ảnh trả về -1."""
    n = np.linalg.norm(cam_vec, axis=-1)
    n[n == 0] = 1
    z = np.clip(cam_vec[..., 2] / n, -1, 1)
    theta = np.arccos(z)
    tmax = math.radians(fov_deg) / 2
    rho = R * theta / tmax
    phi = np.arctan2(cam_vec[..., 1], cam_vec[..., 0])
    mx = (cx + rho * np.cos(phi)).astype(np.float32)
    my = (cy + rho * np.sin(phi)).astype(np.float32)
    out = theta > tmax + 1e-6
    mx[out] = -1
    my[out] = -1
    return mx, my


def panorama_rays(w, h, mount, a0, a1):
    """Panorama: cột = phương vị từ a0 tới a1, hàng = độ cao (trên xuống)."""
    if mount == "ceiling":
        e_top, e_bot = 0.0, -75.0
    elif mount == "desk":
        e_top, e_bot = 75.0, 0.0
    else:
        e_top, e_bot = 60.0, -60.0
    a = a0 + (np.arange(w) + 0.5) / w * (a1 - a0)
    e = e_top + (np.arange(h) + 0.5) / h * (e_bot - e_top)
    A, E = np.meshgrid(a, e)
    return world_dir(A, E)


def perspective_rays(w, h, pan, tilt, fov):
    """Khung nhìn phẳng ảo hướng (pan, tilt), góc nhìn ngang `fov` độ."""
    fwd = world_dir(pan, tilt)
    a = math.radians(pan)
    right = np.array([math.cos(a), -math.sin(a), 0.0])
    up = np.cross(right, fwd)
    f = (w / 2.0) / math.tan(math.radians(max(5.0, min(150.0, fov))) / 2)
    xs = (np.arange(w) + 0.5) - w / 2.0
    ys = (np.arange(h) + 0.5) - h / 2.0
    X, Y = np.meshgrid(xs, ys)
    return fwd * f + X[..., None] * right - Y[..., None] * up


def regions(mode, w, h):
    """Các ô trong khung ra: [(loại, chỉ số vùng hoặc nửa, x, y, w, h)]."""
    hw, hh = w // 2, h // 2
    if mode == "1O":
        return [("O", 0, 0, 0, w, h)]
    if mode == "1P":
        return [("P", 0, 0, 0, w, h)]
    if mode == "2P":
        return [("P", 0, 0, 0, w, hh), ("P", 1, 0, hh, w, h - hh)]
    if mode == "4R":
        return [("R", 0, 0, 0, hw, hh), ("R", 1, hw, 0, w - hw, hh),
                ("R", 2, 0, hh, hw, h - hh), ("R", 3, hw, hh, w - hw, h - hh)]
    if mode == "1O3R":
        return [("O", 0, 0, 0, hw, hh), ("R", 0, hw, 0, w - hw, hh),
                ("R", 1, 0, hh, hw, h - hh), ("R", 2, hw, hh, w - hw, h - hh)]
    raise ValueError(mode)


def region_at(mode, w, h, x, y):
    for r in regions(mode, w, h):
        if r[2] <= x < r[2] + r[4] and r[3] <= y < r[3] + r[5]:
            return r
    return None


def _pano_span(mount, half):
    if mount == "wall":
        return (-90.0, 90.0) if half is None else ((-90.0, 0.0) if half == 0 else (0.0, 90.0))
    return (0.0, 360.0) if half is None else ((0.0, 180.0) if half == 0 else (180.0, 360.0))


# ---------------------------------------------------------------- bản đồ remap (có cache)
_cache = OrderedDict()
_CACHE_MAX = 48


def build_map(kind, idx, rw, rh, src_w, src_h, cfg):
    cx, cy, R = circle_px(cfg, src_w, src_h)
    mount, fov = cfg.get("mount", "ceiling"), cfg.get("fov", 180.0)
    views = cfg.get("views") or default_config(mount)["views"]
    if kind == "P":
        half = None if cfg.get("mode") == "1P" else idx
        a0, a1 = _pano_span(mount, half)
        rays = panorama_rays(rw, rh, mount, a0, a1)
        v = None
    else:
        v = views[idx % len(views)]
        rays = perspective_rays(rw, rh, v["pan"], v["tilt"], v["fov"])
    key = (kind, idx, rw, rh, src_w, src_h, round(cx, 1), round(cy, 1), round(R, 1), mount, fov,
           cfg.get("mode"), None if v is None else (round(v["pan"], 2), round(v["tilt"], 2), round(v["fov"], 2)))
    if key in _cache:
        _cache.move_to_end(key)
        return _cache[key]
    m = project(world_to_cam(rays, mount), cx, cy, R, fov)
    _cache[key] = m
    if len(_cache) > _CACHE_MAX:
        _cache.popitem(last=False)
    return m


def dewarp(frame, cfg, out_w=None, out_h=None):
    """Trả về ảnh đã dewarp theo cfg["mode"], kích thước out_w x out_h (mặc định = ảnh vào)."""
    src_h, src_w = frame.shape[:2]
    out_w, out_h = int(out_w or src_w), int(out_h or src_h)
    mode = cfg.get("mode", "1O")
    out = np.zeros((out_h, out_w) + frame.shape[2:], dtype=frame.dtype)
    for kind, idx, x, y, rw, rh in regions(mode, out_w, out_h):
        if rw <= 0 or rh <= 0:
            continue
        if kind == "O":
            out[y:y + rh, x:x + rw] = _fit(frame, rw, rh)
            continue
        mx, my = build_map(kind, idx, rw, rh, src_w, src_h, cfg)
        out[y:y + rh, x:x + rw] = cv2.remap(frame, mx, my, cv2.INTER_LINEAR,
                                            borderMode=cv2.BORDER_CONSTANT, borderValue=0)
    if mode in ("2P", "4R", "1O3R"):
        for kind, idx, x, y, rw, rh in regions(mode, out_w, out_h):
            cv2.rectangle(out, (x, y), (x + rw - 1, y + rh - 1), (60, 60, 60), 1)
    return out


def _fit(img, w, h):
    """Co ảnh vào khung giữ tỷ lệ, viền đen."""
    ih, iw = img.shape[:2]
    s = min(w / iw, h / ih)
    nw, nh = max(1, int(iw * s)), max(1, int(ih * s))
    small = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
    out = np.zeros((h, w) + img.shape[2:], dtype=img.dtype)
    ox, oy = (w - nw) // 2, (h - nh) // 2
    out[oy:oy + nh, ox:ox + nw] = small
    return out


def drag_view(cfg, idx, dx, dy, region_w, region_h):
    """Kéo chuột trên vùng R: đổi pan/tilt ảo của vùng `idx`."""
    v = cfg["views"][idx]
    v["pan"] = (v["pan"] - dx * v["fov"] / max(1, region_w)) % 360.0
    v["tilt"] = max(-90.0, min(90.0, v["tilt"] + dy * v["fov"] / max(1, region_w)))
    return v


def zoom_view(cfg, idx, steps):
    v = cfg["views"][idx]
    v["fov"] = max(15.0, min(140.0, v["fov"] * (0.9 ** steps)))
    return v


# ---------------------------------------------------------------- ảnh mắt cá tổng hợp (cho test / selftest)
def synthetic_world_color(dirs):
    """Màu của 'thế giới' thử: dải màu theo phương vị + vạch theo độ cao + lưới."""
    x, y, z = dirs[..., 0], dirs[..., 1], dirs[..., 2]
    az = (np.degrees(np.arctan2(x, y)) + 360) % 360
    el = np.degrees(np.arcsin(np.clip(z, -1, 1)))
    hue = (az / 2).astype(np.uint8)                       # OpenCV hue 0..180
    sat = np.full_like(hue, 200)
    val = (150 + 80 * ((np.floor(el / 15) % 2) == 0)).astype(np.uint8)
    grid = (np.abs((az % 30) - 15) > 14) | (np.abs((el % 15) - 7.5) > 7.0)
    val[grid] = 30
    hsv = np.stack([hue, sat, val], axis=-1)
    return cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)


def synthetic_fisheye(size=720, mount="ceiling", fov=180.0, rotate_deg=0.0):
    """Ảnh mắt cá vuông, vòng tròn ảnh bán kính 0.46·size, tâm giữa ảnh."""
    cx = cy = size / 2.0
    R = size * 0.46
    yy, xx = np.mgrid[0:size, 0:size].astype(np.float64) + 0.5
    dx, dy = xx - cx, yy - cy
    rho = np.hypot(dx, dy)
    theta = rho / R * math.radians(fov) / 2
    phi = np.arctan2(dy, dx) + math.radians(rotate_deg)
    cam = np.stack([np.sin(theta) * np.cos(phi), np.sin(theta) * np.sin(phi), np.cos(theta)], axis=-1)
    img = synthetic_world_color(cam_to_world(cam, mount))
    img[rho > R] = 0
    return img
