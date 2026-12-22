# -*- coding: utf-8 -*-
"""Live view: lưới 1/4/8/16/32/64 ô, ghép một ảnh numpy cho cả lưới rồi cập nhật MỘT PhotoImage,
zoom bằng chuột (zoom quang trước, hết quang thì zoom số đến ×20), cửa sổ tách nhiều màn hình, lưu/nạp bố cục.
Phần hình học, zoom, F11, màn hình, bố cục là hàm thuần để test."""
import copy
import os
import platform
import queue
import threading
import time

# Bố cục lưới phổ biến (như đầu ghi): n -> (số cột, số hàng, [ô lớn (c0, r0, c1, r1)]).
# Ô lớn đánh số trước, phần còn lại là ô 1×1 theo thứ tự hàng (trái -> phải, trên -> dưới).
GRID_SPECS = {
    1: (1, 1, []), 2: (2, 1, []), 3: (3, 2, [(0, 0, 2, 2)]), 4: (2, 2, []), 6: (3, 3, [(0, 0, 2, 2)]),
    8: (4, 4, [(0, 0, 3, 3)]), 9: (3, 3, []), 10: (4, 4, [(0, 0, 2, 2), (2, 0, 4, 2)]), 12: (4, 3, []),
    13: (4, 4, [(1, 1, 3, 3)]), 16: (4, 4, []), 20: (5, 4, []), 25: (5, 5, []), 32: (8, 4, []), 36: (6, 6, []),
    64: (8, 8, []),
}
GRID_LABEL = {1: "1 ô", 2: "2 ô (1×2)", 3: "3 ô (1 lớn + 2)", 4: "4 ô (2×2)", 6: "6 ô (1 lớn + 5)",
              8: "8 ô (1 lớn + 7)", 9: "9 ô (3×3)", 10: "10 ô (2 lớn + 8)", 12: "12 ô (4×3)",
              13: "13 ô (1 lớn giữa + 12)", 16: "16 ô (4×4)", 20: "20 ô (5×4)", 25: "25 ô (5×5)", 32: "32 ô (8×4)",
              36: "36 ô (6×6)", 64: "64 ô (8×8)"}
GRIDS = sorted(GRID_SPECS)
IS_WIN = platform.system() == "Windows"
ZOOM_MAX = 20.0
ZOOM_MAX_SUB = 4.0          # luồng phụ không cho quá ×4 (vỡ hình)
ZOOM_STEP = 1.25            # mỗi nấc cuộn
MAIN_ABOVE = 2.0            # zoom số > ×2 tự chuyển luồng chính


# ---------------------------------------------------------------- hình học lưới
def grid_shape(n):
    cols, rows, _ = GRID_SPECS[n]
    return cols, rows


def grid_cells(n, w, h):
    """Danh sách ô (x, y, w, h) theo thứ tự: ô lớn trước, rồi ô nhỏ theo hàng. Phủ kín khung, không chồng."""
    cols, rows, bigs = GRID_SPECS[n]
    xs = [round(i * w / cols) for i in range(cols + 1)]
    ys = [round(j * h / rows) for j in range(rows + 1)]

    def rect(c0, r0, c1, r1):
        return (xs[c0], ys[r0], xs[c1] - xs[c0], ys[r1] - ys[r0])
    used = {(c, r) for c0, r0, c1, r1 in bigs for c in range(c0, c1) for r in range(r0, r1)}
    return [rect(*b) for b in bigs] + [rect(c, r, c + 1, r + 1) for r in range(rows) for c in range(cols)
                                       if (c, r) not in used]


# ---------------------------------------------------------------- VIDEO WALL (ô đặt tự do, chồng lên nhau = PIP)
# Mỗi ô: {"x", "y", "w", "h"} theo tỉ lệ khung (0..1), "z" = thứ tự chồng (lớn = nằm trên). Ô thứ i hiện camera cells[i].
WALL_MAX = 64
WALL_SNAP = 1 / 48           # bắt dính lưới 48 phần
WALL_MIN = 0.06              # cạnh nhỏ nhất của một ô
WALL_EDGE = 8                # px: vùng bắt cạnh / góc để đổi kích thước


def _grid_tiles(cols, rows):
    return [{"x": c / cols, "y": r / rows, "w": 1 / cols, "h": 1 / rows} for r in range(rows) for c in range(cols)]


def _pip(main, corner="br", size=0.28, margin=0.02):
    x = 1 - size - margin if corner[1] == "r" else margin
    y = 1 - size - margin if corner[0] == "b" else margin
    return [main, {"x": x, "y": y, "w": size, "h": size}]


WALL_PRESETS = {
    "1 ô + PIP góc phải dưới": _pip({"x": 0, "y": 0, "w": 1, "h": 1}),
    "1 ô + 2 PIP (2 góc dưới)": [{"x": 0, "y": 0, "w": 1, "h": 1}, {"x": 0.02, "y": 0.70, "w": 0.28, "h": 0.28},
                                 {"x": 0.70, "y": 0.70, "w": 0.28, "h": 0.28}],
    "2 ô cạnh nhau + PIP giữa": [{"x": 0, "y": 0, "w": 0.5, "h": 1}, {"x": 0.5, "y": 0, "w": 0.5, "h": 1},
                                 {"x": 0.375, "y": 0.70, "w": 0.25, "h": 0.28}],
    "1 lớn + 5 nhỏ": [{"x": 0, "y": 0, "w": 2 / 3, "h": 2 / 3}, {"x": 2 / 3, "y": 0, "w": 1 / 3, "h": 1 / 3},
                      {"x": 2 / 3, "y": 1 / 3, "w": 1 / 3, "h": 1 / 3}, {"x": 0, "y": 2 / 3, "w": 1 / 3, "h": 1 / 3},
                      {"x": 1 / 3, "y": 2 / 3, "w": 1 / 3, "h": 1 / 3}, {"x": 2 / 3, "y": 2 / 3, "w": 1 / 3, "h": 1 / 3}],
    "1 lớn giữa + 4 góc": [{"x": 0.25, "y": 0.25, "w": 0.5, "h": 0.5}] + [
        {"x": x, "y": y, "w": 0.25, "h": 0.25} for x, y in ((0, 0), (0.75, 0), (0, 0.75), (0.75, 0.75))],
    "1 ô + 4 PIP (4 góc)": [{"x": 0, "y": 0, "w": 1, "h": 1}] + [
        {"x": x, "y": y, "w": 0.24, "h": 0.24} for x, y in ((0.02, 0.02), (0.74, 0.02), (0.02, 0.74), (0.74, 0.74))],
    "1 ô + 3 PIP cột phải": [{"x": 0, "y": 0, "w": 1, "h": 1}] + [
        {"x": 0.74, "y": 0.02 + k * 0.33, "w": 0.24, "h": 0.30} for k in range(3)],
    "3 cột": _grid_tiles(3, 1),
}


def _spec_tiles(cols, rows, bigs=()):
    """Ô Wall từ lưới cols×rows: ô lớn (c0, r0, c1, r1) trước, phần còn lại ô 1×1 theo hàng."""
    used = {(c, r) for c0, r0, c1, r1 in bigs for c in range(c0, c1) for r in range(r0, r1)}
    out = [{"x": c0 / cols, "y": r0 / rows, "w": (c1 - c0) / cols, "h": (r1 - r0) / rows} for c0, r0, c1, r1 in bigs]
    return out + [{"x": c / cols, "y": r / rows, "w": 1 / cols, "h": 1 / rows}
                  for r in range(rows) for c in range(cols) if (c, r) not in used]


# Mẫu Wall lớn (màn hình ghép nhiều camera) + mọi bố cục lưới của tab Live view
WALL_PRESETS.update({
    "1 lớn + 16 nhỏ (5×5)": _spec_tiles(5, 5, [(0, 0, 3, 3)]),
    "1 lớn giữa + 32 (6×6)": _spec_tiles(6, 6, [(2, 2, 4, 4)]),
    "1 lớn giữa + 20 (6×6, lớn 4×4)": _spec_tiles(6, 6, [(1, 1, 5, 5)]),
    "2 lớn + 16 nhỏ (6×4)": _spec_tiles(6, 4, [(0, 0, 3, 2), (3, 0, 6, 2)]),
    "4 lớn + 20 nhỏ (6×6)": _spec_tiles(6, 6, [(0, 0, 2, 2), (2, 0, 4, 2), (0, 2, 2, 4), (2, 2, 4, 4)]),
    "3 lớn hàng trên + 18 nhỏ (6×5)": _spec_tiles(6, 5, [(0, 0, 2, 2), (2, 0, 4, 2), (4, 0, 6, 2)]),
})
for _n in sorted(GRID_SPECS):
    if _n > 1:
        _c, _r, _b = GRID_SPECS[_n]
        WALL_PRESETS["Lưới " + GRID_LABEL[_n]] = _spec_tiles(_c, _r, _b)
WALL_CUSTOM_MAX = 8                           # lưới tuỳ chọn tối đa 8 cột × 8 hàng = 64 ô


def wall_stream(tiles, idx):
    """Luồng tự động cho ô Wall: ô ≥ 20% khung hoặc to gấp đôi ô nhỏ nhất (≥ 4%) -> luồng chính;
    Wall các ô bằng nhau -> như lưới thường (≤ 8 ô luồng chính, nhiều hơn luồng phụ)."""
    areas = [t["w"] * t["h"] for t in tiles]
    a = areas[idx]
    if max(areas) - min(areas) < 1e-6:
        return auto_stream(len(tiles))
    return "main" if a >= 0.2 or (a >= 2 * min(areas) - 1e-9 and a >= 0.04) else "sub"


def wall_grid(cols, rows):
    """Lưới Video Wall tuỳ chọn cols × rows (1–8 mỗi chiều)."""
    cols = max(1, min(WALL_CUSTOM_MAX, int(cols)))
    rows = max(1, min(WALL_CUSTOM_MAX, int(rows)))
    return clean_wall([dict(t, z=i) for i, t in enumerate(_spec_tiles(cols, rows))])


def clean_wall(tiles):
    """Chuẩn hoá danh sách ô Video Wall (None nếu không phải wall)."""
    if not isinstance(tiles, list):
        return None
    out = []
    for i, t in enumerate(tiles[:WALL_MAX]):
        try:
            w = min(max(float(t.get("w", 0.5)), WALL_MIN), 1.0)
            h = min(max(float(t.get("h", 0.5)), WALL_MIN), 1.0)
            x = min(max(float(t.get("x", 0)), 0.0), 1.0 - w)
            y = min(max(float(t.get("y", 0)), 0.0), 1.0 - h)
            z = int(t.get("z", i))
        except (TypeError, ValueError, AttributeError):
            continue
        out.append({"x": x, "y": y, "w": w, "h": h, "z": z})
    return out


def wall_preset(name):
    return clean_wall([dict(t, z=i) for i, t in enumerate(WALL_PRESETS[name])])


def wall_rects(tiles, w, h):
    """[(chỉ số, (x, y, w, h) px)] xếp từ dưới lên trên (z tăng) – vẽ theo thứ tự này thì ô sau đè ô trước (PIP)."""
    order = sorted(range(len(tiles)), key=lambda i: (tiles[i].get("z", i), i))
    out = []
    for i in order:
        t = tiles[i]
        x0, y0 = round(t["x"] * w), round(t["y"] * h)
        x1, y1 = round((t["x"] + t["w"]) * w), round((t["y"] + t["h"]) * h)
        out.append((i, (x0, y0, max(1, x1 - x0), max(1, y1 - y0))))
    return out


def wall_hit(tiles, w, h, x, y, edge=WALL_EDGE):
    """Ô trên cùng dưới (x, y) và vùng bấm: 'move' hoặc cạnh/góc 'n','s','e','w','ne','nw','se','sw'. None nếu trống."""
    for i, (rx, ry, rw, rh) in reversed(wall_rects(tiles, w, h)):
        if rx <= x < rx + rw and ry <= y < ry + rh:
            e = min(edge, rw // 4, rh // 4)
            zone = ("n" if y < ry + e else "s" if y >= ry + rh - e else "") +                    ("w" if x < rx + e else "e" if x >= rx + rw - e else "")
            return i, zone or "move"
    return None


def _snap(v, snap):
    return round(v / snap) * snap if snap else v


WALL_STICK = 0.015           # khoảng cách (tỉ lệ khung) để cạnh "hít" vào cạnh ô khác / mép khung


def wall_edges(others):
    """Các đường cạnh có thể hít: mép khung + 4 cạnh mọi ô khác. Trả (xs, ys)."""
    xs, ys = {0.0, 1.0}, {0.0, 1.0}
    for t in others or []:
        xs.update((t["x"], t["x"] + t["w"]))
        ys.update((t["y"], t["y"] + t["h"]))
    return sorted(xs), sorted(ys)


def _stick(vals, lines, stick):
    """Độ dời nhỏ nhất để một trong `vals` trùng một đường trong `lines` (None nếu không đường nào đủ gần)."""
    best = None
    for v in vals:
        for ln in lines:
            d = ln - v
            if abs(d) <= stick and (best is None or abs(d) < abs(best)):
                best = d
    return best


def wall_drag(tile, zone, dx, dy, snap=WALL_SNAP, min_size=WALL_MIN, others=None, stick=WALL_STICK):
    """Ô mới sau khi kéo (dx, dy theo tỉ lệ khung) – 'move' di chuyển, cạnh/góc đổi kích thước; luôn nằm trong khung.
    Cạnh đến gần cạnh ô khác / mép khung (≤ stick) thì hít vào; không thì bắt dính lưới `snap`."""
    xs, ys = wall_edges(others) if stick else ([], [])
    x0, y0, x1, y1 = tile["x"], tile["y"], tile["x"] + tile["w"], tile["y"] + tile["h"]
    if zone == "move":
        w, h = x1 - x0, y1 - y0
        nx, ny = x0 + dx, y0 + dy
        sx = _stick((nx, nx + w), xs, stick) if stick else None
        sy = _stick((ny, ny + h), ys, stick) if stick else None
        nx = nx + sx if sx is not None else _snap(nx, snap)
        ny = ny + sy if sy is not None else _snap(ny, snap)
        return dict(tile, x=min(max(nx, 0.0), 1.0 - w), y=min(max(ny, 0.0), 1.0 - h))

    def edge(v, lines):
        s_ = _stick((v,), lines, stick) if stick else None
        return v + s_ if s_ is not None else _snap(v, snap)
    if "w" in zone:
        x0 = min(max(edge(x0 + dx, xs), 0.0), x1 - min_size)
    if "e" in zone:
        x1 = max(min(edge(x1 + dx, xs), 1.0), x0 + min_size)
    if "n" in zone:
        y0 = min(max(edge(y0 + dy, ys), 0.0), y1 - min_size)
    if "s" in zone:
        y1 = max(min(edge(y1 + dy, ys), 1.0), y0 + min_size)
    return dict(tile, x=x0, y=y0, w=x1 - x0, h=y1 - y0)


def wall_guides(tile, others, eps=1e-6):
    """Đường dóng đang trùng (để vẽ khi kéo): ([x...], [y...]) theo tỉ lệ khung."""
    xs, ys = wall_edges(others)
    tx = (tile["x"], tile["x"] + tile["w"])
    ty = (tile["y"], tile["y"] + tile["h"])
    return ([x for x in xs if 0 < x < 1 and any(abs(x - v) < eps for v in tx)],
            [y for y in ys if 0 < y < 1 and any(abs(y - v) < eps for v in ty)])


def wall_restack(tiles, i, front=True):
    """Đưa ô i lên trên cùng (front) hoặc xuống dưới cùng; đánh lại z 0..n-1."""
    order = [j for j, _ in wall_rects(tiles, 1000, 1000) if j != i]
    order = order + [i] if front else [i] + order
    for z, j in enumerate(order):
        tiles[j]["z"] = z
    return tiles


def grid_to_wall(n):
    """Lưới n ô -> ô Video Wall cùng vị trí (giữ nguyên camera khi chuyển sang Wall)."""
    return [{"x": x / 4800, "y": y / 2700, "w": w / 4800, "h": h / 2700, "z": i}
            for i, (x, y, w, h) in enumerate(grid_cells(n, 4800, 2700))]


def wall_new_tile(tiles):
    """Ô PIP mới (30%) đặt lệch dần để không đè đúng chỗ ô trước, nằm trên cùng."""
    k = len(tiles) % 5
    return {"x": 0.05 + 0.08 * k, "y": 0.05 + 0.08 * k, "w": 0.3, "h": 0.3,
            "z": max([t.get("z", 0) for t in tiles] or [-1]) + 1}


def tile_title(idx, info, ip, stream=""):
    """Nhãn góc trái trên của ô. Nguồn (OBS / webcam / video / màn hình): 'Nguồn N: <tên>';
    camera: IP như cũ (kèm luồng main/sub nếu có)."""
    info = info or {}
    if info.get("kind") == "source":
        return f"Nguồn {idx + 1}: {info.get('model') or ip}"
    return ip + (f"  {stream}" if stream else "")


def fit_text(s, maxw, measure):
    """Cắt chữ cho vừa maxw pixel (thêm '…'); measure(chuỗi) -> độ rộng pixel."""
    if maxw is None or measure(s) <= maxw:
        return s
    if maxw <= measure("…"):
        return ""
    lo, hi = 0, len(s)
    while lo < hi:                           # chuỗi dài nhất s[:k] + '…' còn vừa
        mid = (lo + hi + 1) // 2
        if measure(s[:mid].rstrip() + "…") <= maxw:
            lo = mid
        else:
            hi = mid - 1
    return s[:lo].rstrip() + "…"


def level_db(level):
    import math
    return 20 * math.log10(level) if level > 1e-5 else -100.0


def hide_covered_texts(texts, owners):
    """texts: [(x, y, …)]; owners: [(chỉ số chữ đầu tiên của ô, (x, y, w, h))] theo thứ tự vẽ (dưới -> trên).
    Bỏ chữ của ô nằm dưới nếu điểm đặt chữ bị một ô vẽ sau che."""
    keep = []
    for k, (start, _) in enumerate(owners):
        end = owners[k + 1][0] if k + 1 < len(owners) else len(texts)
        above = [r for _, r in owners[k + 1:]]
        for t in texts[start:end]:
            if not any(rx <= t[0] < rx + rw and ry <= t[1] < ry + rh for rx, ry, rw, rh in above):
                keep.append(t)
    return keep


def cell_at(cells, x, y):
    for i, (cx, cy, cw, ch) in enumerate(cells):
        if cx <= x < cx + cw and cy <= y < cy + ch:
            return i
    return None


def auto_stream(n):
    """Từ 9 ô trở lên dùng luồng phụ; 1–8 ô dùng luồng chính."""
    return "sub" if n > 8 else "main"


def fps_for(n):
    return 15 if n <= 16 else 8


# ---------------------------------------------------------------- zoom số (hàm thuần)
def new_zoom():
    return {"z": 1.0, "cx": 0.5, "cy": 0.5}


def _fit(cw, ch, aspect):
    """Vùng ảnh (giữ tỷ lệ `aspect` = w/h) trong ô cw x ch: (ox, oy, dw, dh)."""
    if cw / max(ch, 1) > aspect:
        dh = ch
        dw = ch * aspect
    else:
        dw = cw
        dh = cw / aspect
    return (cw - dw) / 2, (ch - dh) / 2, dw, dh


def _clamp_center(st):
    z = st["z"]
    half = 0.5 / z
    st["cx"] = min(max(st["cx"], half), 1 - half)
    st["cy"] = min(max(st["cy"], half), 1 - half)
    return st


def zoom_at(state, mx, my, factor, cw, ch, aspect=16 / 9, zmax=ZOOM_MAX):
    """Zoom số quanh điểm con trỏ (mx, my trong ô cw x ch). Điểm dưới con trỏ đứng yên (trừ khi chạm mép khung)."""
    st = state
    ox, oy, dw, dh = _fit(cw, ch, aspect)
    px = min(max((mx - ox) / dw, 0.0), 1.0)
    py = min(max((my - oy) / dh, 0.0), 1.0)
    z0 = st["z"]
    u = st["cx"] + (px - 0.5) / z0          # toạ độ chuẩn hoá trong khung gốc dưới con trỏ
    v = st["cy"] + (py - 0.5) / z0
    z1 = min(max(z0 * factor, 1.0), zmax)
    st["z"] = z1
    st["cx"] = u - (px - 0.5) / z1
    st["cy"] = v - (py - 0.5) / z1
    return _clamp_center(st)


def pan(state, dx, dy, cw, ch, aspect=16 / 9):
    """Kéo chuột dx, dy pixel: di chuyển vùng xem theo hình (kéo phải -> thấy phần bên trái)."""
    ox, oy, dw, dh = _fit(cw, ch, aspect)
    state["cx"] -= dx / (dw * state["z"])
    state["cy"] -= dy / (dh * state["z"])
    return _clamp_center(state)


def crop_rect(state, fw, fh):
    """Vùng cắt (x, y, w, h) trong khung fw x fh: luôn trong khung, giữ tỷ lệ, z giới hạn ×1–×20."""
    z = min(max(state.get("z", 1.0), 1.0), ZOOM_MAX)
    w = max(1, int(round(fw / z)))
    h = max(1, int(round(fh / z)))
    cx = state.get("cx", 0.5) * fw
    cy = state.get("cy", 0.5) * fh
    x = int(round(min(max(cx - w / 2, 0), fw - w)))
    y = int(round(min(max(cy - h / 2, 0), fh - h)))
    return x, y, w, h


def source_point(state, mx, my, cw, ch, aspect=16 / 9):
    """Điểm chuẩn hoá (0..1) trong khung gốc nằm dưới con trỏ – dùng để kiểm tra 'điểm đứng yên'."""
    ox, oy, dw, dh = _fit(cw, ch, aspect)
    px, py = (mx - ox) / dw, (my - oy) / dh
    return state["cx"] + (px - 0.5) / state["z"], state["cy"] + (py - 0.5) / state["z"]


def zoom_plan(state, steps):
    """Chuỗi zoom cho `steps` nấc cuộn (+ = vào). state: z, zmax, optical (được dùng zoom quang),
    maxed (quang đã hết tele), at_wide (quang đã hết wide), digital (được dùng zoom số).
    Vào: quang trước, hết quang thì số. Ra: số về ×1 trước, rồi mới quang ra.
    Trả về [("optical", ±n) | ("digital", hệ_số)] đã gộp các nấc liền nhau."""
    z = state.get("z", 1.0)
    zmax = state.get("zmax", ZOOM_MAX)
    opt = state.get("optical", False)
    dig = state.get("digital", True)
    maxed = state.get("maxed", False)
    at_wide = state.get("at_wide", False)
    out = []

    def add(kind, val):
        if out and out[-1][0] == kind:
            out[-1] = (kind, out[-1][1] + val if kind == "optical" else out[-1][1] * val)
        else:
            out.append((kind, val))
    for _ in range(abs(int(steps))):
        if steps > 0:
            if opt and not maxed:
                add("optical", 1)
            elif dig and z < zmax - 1e-9:
                f = min(ZOOM_STEP, zmax / z)
                z *= f
                add("digital", f)
        else:
            if dig and z > 1 + 1e-9:
                f = max(1 / ZOOM_STEP, 1 / z)
                z *= f
                add("digital", f)
            elif opt and not at_wide:
                add("optical", -1)
    return out


def _same(a, b):
    if a is None or b is None:
        return False
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return abs(a - b) < 0.005
    try:
        import numpy as np
        return float(np.mean(np.abs(a.astype("float32") - b.astype("float32")))) < 2.0
    except Exception:
        return False


def optical_maxed(history):
    """history: vị trí zoom (0..1) hoặc ảnh thu nhỏ sau mỗi lần zoom vào.
    Hết tele khi vị trí ≥ 0,99, hoặc 2 lần zoom liên tiếp mà vị trí/ảnh không đổi."""
    if not history:
        return False
    last = history[-1]
    if isinstance(last, (int, float)) and last >= 0.99:
        return True
    return len(history) >= 3 and _same(history[-1], history[-2]) and _same(history[-2], history[-3])


def zoom_label(z, pos=None, maxed=False, busy=False, optical=False):
    """Chữ góc trên phải ô: 'Quang 35%', 'Quang tối đa · Số ×4,0', 'Số ×6,3' (… khi đang gửi lệnh quang)."""
    parts = []
    if optical and (maxed or pos is not None):
        parts.append("Quang tối đa" if maxed else f"Quang {int(round(pos * 100))}%")
    if z > 1.001:
        parts.append("Số ×" + f"{z:.1f}".replace(".", ","))
    if not parts and not busy:
        return ""
    return "🔍 " + " · ".join(parts or ["Quang"]) + ("…" if busy else "")


# ---------------------------------------------------------------- F11 / Esc (hàm thuần)
def f11_target(focus_toplevel, main_toplevel, windows):
    """Ai xử lý F11: ("open_f11", None) | ("close", w) | ("toggle", w) | ("none", None)."""
    if focus_toplevel is main_toplevel:
        w = next((w for w in windows if getattr(w, "from_f11", False)), None)
        return ("close", w) if w else ("open_f11", None)
    w = next((w for w in windows if w.top is focus_toplevel), None)
    if w is None:
        return ("none", None)
    return ("close", w) if w.from_f11 else ("toggle", w)


def esc_target(focus_toplevel, main_toplevel, windows):
    """Esc: cửa sổ F11 -> đóng; cửa sổ tách đang toàn màn hình -> thoát toàn màn hình; còn lại -> không làm gì."""
    w = next((w for w in windows if w.top is focus_toplevel), None)
    if w is None:
        return ("none", None)
    if w.from_f11:
        return ("close", w)
    return ("exit_full", w) if w.full else ("none", None)


# ---------------------------------------------------------------- màn hình
def _fake_monitors(spec):
    out = []
    for i, part in enumerate(p for p in spec.split(";") if p.strip()):
        x, y, w, h = (int(float(v)) for v in part.split(","))
        out.append({"name": f"\\\\.\\DISPLAY{i + 1}", "rect": [x, y, w, h], "work": [x, y, w, h - 40],
                    "primary": i == 0})
    return out


def monitors():
    """[{name, rect: [x,y,w,h], work: [...], primary}] – pixel thật (app đã bật DPI awareness).
    QC_FAKE_MONITORS="0,0,1920,1080;1920,0,1920,1080" để giả lập (test)."""
    fake = os.environ.get("QC_FAKE_MONITORS")
    if fake:
        return _fake_monitors(fake)
    if not IS_WIN:
        return []
    import ctypes
    from ctypes import wintypes

    class MONITORINFOEXW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32)]

    out = []
    Proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT),
                              wintypes.LPARAM)

    def cb(hmon, hdc, lprect, data):
        mi = MONITORINFOEXW()
        mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if ctypes.windll.user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            r, wk = mi.rcMonitor, mi.rcWork
            out.append({"name": mi.szDevice, "rect": [r.left, r.top, r.right - r.left, r.bottom - r.top],
                        "work": [wk.left, wk.top, wk.right - wk.left, wk.bottom - wk.top],
                        "primary": bool(mi.dwFlags & 1)})
        return True
    try:
        ctypes.windll.user32.EnumDisplayMonitors(None, None, Proc(cb), 0)
    except Exception:
        return []
    return out


def ordered(mons):
    """Màn hình chính trước, rồi theo vị trí (trái -> phải, trên -> dưới). Số thứ tự = vị trí + 1."""
    return sorted(mons, key=lambda m: (not m["primary"], m["rect"][0], m["rect"][1]))


def monitor_no(name, mons):
    for i, m in enumerate(ordered(mons)):
        if m["name"] == name:
            return i + 1
    return 0


def monitor_label(m, mons):
    n = monitor_no(m["name"], mons)
    return f"Màn hình {n}{' (chính)' if m['primary'] else ''} {m['rect'][2]}×{m['rect'][3]}"


def monitor_of(rect, mons):
    """Tên màn hình chứa tâm cửa sổ (không thấy thì màn hình gần nhất)."""
    if not mons:
        return ""
    x, y, w, h = rect
    cx, cy = x + w / 2, y + h / 2
    best, dist = None, None
    for m in mons:
        mx, my, mw, mh = m["rect"]
        if mx <= cx < mx + mw and my <= cy < my + mh:
            return m["name"]
        d = (max(mx - cx, 0, cx - mx - mw)) ** 2 + (max(my - cy, 0, cy - my - mh)) ** 2
        if dist is None or d < dist:
            best, dist = m["name"], d
    return best


def find_monitor(name, mons):
    return next((m for m in mons if m["name"] == name), None)


def primary(mons):
    return next((m for m in mons if m["primary"]), mons[0]) if mons else None


def choose_monitor(mons, used, blocked=()):
    """Màn hình cho cửa sổ tách mới: ưu tiên màn hình phụ chưa có cửa sổ Live view, rồi màn hình chưa dùng,
    rồi màn hình phụ, cuối cùng màn hình chính. Màn hình đang làm nguồn phát (`blocked`) không bao giờ chọn."""
    om = [m for m in ordered(mons) if m["name"] not in set(blocked or ())]
    if not om:
        return None
    free = [m for m in om if m["name"] not in used]
    for group in ([m for m in free if not m["primary"]], free, [m for m in om if not m["primary"]], om):
        if group:
            return group[0]
    return om[0]


def guard_rect(rect, mons, blocked, last_ok=None):
    """Cửa sổ Live View nằm trên màn hình đang làm nguồn phát -> vị trí mới (vị trí hợp lệ trước đó, hoặc giữa
    màn hình được phép đầu tiên); hợp lệ -> None. Không còn màn hình nào được phép -> None (không làm gì)."""
    if not blocked or not mons or monitor_of(rect, mons) not in blocked:
        return None
    if last_ok and monitor_of(last_ok, mons) not in blocked:
        return list(last_ok)
    ok = [m for m in ordered(mons) if m["name"] not in blocked]
    return center_rect(ok[0], rect[2], rect[3]) if ok else None


def center_rect(mon, w, h):
    wx, wy, ww, wh = mon["work"]
    w, h = min(int(w), ww), min(int(h), wh)
    return [wx + (ww - w) // 2, wy + (wh - h) // 2, w, h]


def rel_rect(rect, mon):
    """Vị trí tương đối trong màn hình (đổi độ phân giải vẫn đúng)."""
    mx, my, mw, mh = mon["rect"]
    x, y, w, h = rect
    return [round((x - mx) / mw, 5), round((y - my) / mh, 5), round(w / mw, 5), round(h / mh, 5)]


def abs_rect(rel, mon):
    mx, my, mw, mh = mon["rect"]
    return [int(round(mx + rel[0] * mw)), int(round(my + rel[1] * mh)), int(round(rel[2] * mw)), int(round(rel[3] * mh))]


def place_rect(rect, monitor, mons, rel=None):
    """Vị trí khi nạp bố cục: màn hình còn -> đúng màn hình đó (theo vị trí tương đối nếu có);
    không còn -> giữa màn hình chính, giữ kích thước. Trả về (rect, còn_màn_hình)."""
    if not mons:
        return list(rect or [100, 100, 960, 600]), False
    m = find_monitor(monitor, mons)
    if m is not None:
        return (abs_rect(rel, m) if rel else list(rect)), True
    p = primary(mons)
    w, h = (rect or [0, 0, 960, 600])[2:]
    if rel and not rect:
        w, h = rel[2] * p["rect"][2], rel[3] * p["rect"][3]
    return center_rect(p, w, h), False


def window_title(layout_name, dirty, mon_no, grid, f11=False):
    """grid: số ô (int) hoặc nhãn sẵn (vd 'Video Wall 3 ô')."""
    name = (layout_name or "(chưa lưu)") + ("*" if dirty else "")
    lab = f"{grid} ô" if isinstance(grid, int) else str(grid)
    return f"Live view – {name} – Màn hình {mon_no} – {lab}" + (" – F11" if f11 else "")


# ---------------------------------------------------------------- bố cục (dữ liệu)
def clean_zoom(z):
    if not z:
        return None
    try:
        st = {"z": min(max(float(z.get("z", 1)), 1.0), ZOOM_MAX), "cx": float(z.get("cx", 0.5)),
              "cy": float(z.get("cy", 0.5))}
    except (TypeError, ValueError):
        return None
    return _clamp_center(st) if st["z"] > 1.001 else None


def clean_cells(cells, n):
    out = []
    for c in (cells or [])[:n]:
        if c and c.get("ip"):
            d = {"ip": c["ip"], "stream": c.get("stream") or "auto"}
            if c.get("fisheye_mode"):
                d["fisheye_mode"] = c["fisheye_mode"]
            z = clean_zoom(c.get("zoom"))
            if z:
                d["zoom"] = z
            out.append(d)
        else:
            out.append(None)
    return out + [None] * (n - len(out))


def normalize_layout(d):
    """Kiểm tra / chuẩn hoá bố cục đọc từ settings."""
    wins = []
    for w in (d or {}).get("windows", []):
        g = w.get("grid", 4)
        if g not in GRIDS:
            g = 4
        item = {"grid": g, "cells": clean_cells(w.get("cells"), 64)}
        wall = clean_wall(w.get("wall"))
        if wall:
            item["wall"] = wall
        holds = clean_holds(w.get("holds"))
        if holds:
            item["holds"] = holds
        if w.get("embedded"):
            item["embedded"] = True
            if (w.get("win") or {}).get("rect"):            # chỗ đặt khi bố cục này mở thành cửa sổ riêng
                item["win"] = clean_win(w["win"])
        else:
            item.update(monitor=w.get("monitor", ""), rect=list(w.get("rect") or [100, 100, 960, 600]),
                        fullscreen=bool(w.get("fullscreen")))
            if w.get("rel"):
                item["rel"] = [float(v) for v in w["rel"]][:4]
        wins.append(item)
    if not any(w.get("embedded") for w in wins):
        wins.insert(0, {"embedded": True, "grid": 4, "cells": [None] * 64})
    out = {"windows": wins}
    if (d or {}).get("name"):
        out["name"] = d["name"]
    return out


def clean_win(w):
    """Vị trí cửa sổ của lưới chính khi bố cục mở thêm (không nằm trong tab)."""
    out = {"monitor": w.get("monitor", ""), "rect": list(w["rect"]), "fullscreen": bool(w.get("fullscreen"))}
    if w.get("rel"):
        out["rel"] = [float(v) for v in w["rel"]][:4]
    return out


def clean_holds(h):
    """Ô giữ chỗ (để chờ): {chỉ số: ghi chú / IP chờ}. Chấp nhận khoá chuỗi (từ JSON)."""
    out = {}
    for k, v in (h or {}).items():
        try:
            i = int(k)
        except (TypeError, ValueError):
            continue
        if 0 <= i < 64:
            out[i] = str(v or "")[:60]
    return out


def hold_ip(note):
    """IP trong ghi chú giữ chỗ (camera đang chờ lên mạng), '' nếu không có."""
    import re
    m = re.search(r"\b(\d{1,3}(?:\.\d{1,3}){3})\b", note or "")
    return m.group(1) if m else ""


def copy_grid(d):
    out = {"grid": d.get("grid", 4), "cells": clean_cells(d.get("cells"), 64)}
    holds = clean_holds(d.get("holds"))
    if holds:
        out["holds"] = holds
    wall = clean_wall(d.get("wall"))
    if wall:
        out["wall"] = wall
    return copy.deepcopy(out)


# ---------------------------------------------------------------- Win32: cửa sổ ↔ màn hình
def hwnd_of(top):
    try:
        return int(top.wm_frame(), 16)
    except Exception:
        return top.winfo_id()


def monitor_of_window(top, mons=None):
    """Màn hình chứa cửa sổ: MonitorFromWindow(MONITOR_DEFAULTTONEAREST) + GetMonitorInfoW."""
    mons = mons if mons is not None else monitors()
    if os.environ.get("QC_FAKE_MONITORS") or not IS_WIN:
        top.update_idletasks()
        return find_monitor(monitor_of([top.winfo_rootx(), top.winfo_rooty(), top.winfo_width(),
                                        top.winfo_height()], mons), mons)
    import ctypes
    from ctypes import wintypes

    class MONITORINFOEXW(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT), ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD), ("szDevice", wintypes.WCHAR * 32)]
    user32 = ctypes.windll.user32
    user32.MonitorFromWindow.restype = wintypes.HMONITOR
    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    hmon = user32.MonitorFromWindow(hwnd_of(top), 2)
    mi = MONITORINFOEXW()
    mi.cbSize = ctypes.sizeof(MONITORINFOEXW)
    if hmon and user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
        return find_monitor(mi.szDevice, mons) or {
            "name": mi.szDevice, "primary": bool(mi.dwFlags & 1),
            "rect": [mi.rcMonitor.left, mi.rcMonitor.top, mi.rcMonitor.right - mi.rcMonitor.left,
                     mi.rcMonitor.bottom - mi.rcMonitor.top],
            "work": [mi.rcWork.left, mi.rcWork.top, mi.rcWork.right - mi.rcWork.left, mi.rcWork.bottom - mi.rcWork.top]}
    return primary(mons)


def window_rect(top):
    """GetWindowRect thật (pixel) – dùng để kiểm tra toàn màn hình đúng rcMonitor."""
    if IS_WIN and not os.environ.get("QC_FAKE_MONITORS"):
        import ctypes
        from ctypes import wintypes
        r = wintypes.RECT()
        if ctypes.windll.user32.GetWindowRect(hwnd_of(top), ctypes.byref(r)):
            return [r.left, r.top, r.right - r.left, r.bottom - r.top]
    top.update_idletasks()
    return [top.winfo_rootx(), top.winfo_rooty(), top.winfo_width(), top.winfo_height()]


# ---------------------------------------------------------------- zoom quang: một camera, một thread lệnh
class OpticalController:
    """Gửi lệnh zoom quang đúng thứ tự (một thread), nhớ vị trí ban đầu để trả lại, tự Stop sau 300 ms
    và Auto Focus sau 500 ms nếu camera không ở chế độ AF tự động. sig_fn() trả ảnh thu nhỏ (camera không báo vị trí)."""

    def __init__(self, info, backup_folder, on_status=None, sig_fn=None, settle=0.6):
        import qc_onvif as O
        self.O = O
        self.info = info
        self.cam = O.Camera.from_info(info, timeout=4)
        self.oz = O.OpticalZoom(self.cam, info)
        self.backup_folder = backup_folder
        self.on_status, self.sig_fn, self.settle = on_status, sig_fn, settle
        self.q = queue.Queue()
        self.initial = None            # vị trí zoom ban đầu (None = chưa đọc / camera không báo)
        self.initial_focus = None
        self.read_initial = False
        self.moved = False
        self.pos = None
        self.maxed = False
        self.at_wide = False
        self.busy = False
        self.history = []
        self.warn = ""
        self.log = []                  # để test: ("step", n), ("stop",), ("af", ok), ("restore", how)
        self._thread = threading.Thread(target=self._run, daemon=True, name=f"optical-{info.get('ip')}")
        self._thread.start()

    @property
    def available(self):
        return self.oz.available

    def zoom(self, n, on_leftover=None):
        """n nấc (+ vào). Nấc không zoom quang được nữa (đã hết tele) trả về qua on_leftover(n_còn_lại)."""
        self.busy = True
        self.q.put(("zoom", n, on_leftover))

    def restore(self, on_done=None):
        self.q.put(("restore", on_done))

    def autofocus(self):
        self.q.put(("af",))

    def close(self):
        self.q.put(("quit",))

    # --- thread ---
    def _status(self):
        if self.on_status:
            try:
                self.on_status(self)
            except Exception:
                pass

    def _remember(self):
        if not self.read_initial:
            self.read_initial = True
            self.initial = self.oz.position()
            self.initial_focus = self.oz.focus_value()
            self.pos = self.initial

    def _sample(self):
        time.sleep(self.settle)
        p = self.oz.position()
        self.pos = p
        if p is not None:
            self.history.append(p)
        elif self.sig_fn:
            self.history.append(self.sig_fn())
        self.maxed = optical_maxed(self.history)
        self.at_wide = p is not None and p <= 0.005

    def _do_zoom(self, n, on_leftover):
        self._remember()
        d = 1 if n > 0 else -1
        left = abs(n)
        while left:
            if d > 0 and self.maxed:
                break
            if d < 0 and self.at_wide:
                break
            try:
                self.oz.step(d)
            except Exception:           # mạng chập chờn / camera trả lời chậm: thử lại 1 lần
                time.sleep(0.5)
                try:
                    self.oz.step(d)
                except Exception as e:      # noqa: BLE001
                    self.warn = f"Zoom quang lỗi: {e}"
                    break
            self.log.append(("step", d))
            self.moved = True
            if d < 0:
                self.maxed = False
                self.history = []
            self._sample()
            left -= 1
            self._status()
        if left and on_leftover:
            on_leftover(d * left)

    def _af_if_needed(self):
        vs = self.info.get("vs_token")
        mode = None
        try:
            if vs and self.cam.services.get("imaging"):
                mode = self.cam.imaging_settings(vs).get("Focus.AutoFocusMode")
        except Exception:
            mode = None
        if str(mode).upper() == "AUTO":
            self.log.append(("af", "camera đang AF tự động"))
            return
        try:
            ok, how = self.O.auto_focus(self.cam, vs, self.backup_folder, wait=1.0)
        except Exception as e:      # noqa: BLE001
            ok, how = False, str(e)
        self.log.append(("af", how if ok else "không: " + how))

    def _do_restore(self):
        if not self.moved:
            return "không đổi"
        how = ""
        if self.initial is not None and self.oz.can_goto():
            self.oz.goto(self.initial, self.initial_focus)
            how = f"về vị trí {self.initial:.2f}"
            time.sleep(self.settle)
            p = self.oz.position()
            if p is not None and abs(p - self.initial) > 0.02:
                self.warn = f"Zoom quang chưa về đúng vị trí cũ ({p:.2f} ≠ {self.initial:.2f})"
        else:
            self.oz.undo_by_time()
            how = "zoom ngược đúng thời gian đã zoom"
            self.warn = "Camera không báo vị trí zoom: đã zoom ngược theo thời gian, có thể lệch chút ít"
        self.log.append(("restore", how))
        self._af_if_needed()
        self.moved = False
        self.read_initial = False
        self.history = []
        self.maxed = self.at_wide = False
        self.pos = self.initial
        return how

    def _run(self):
        pending_af = False
        while True:
            try:
                item = self.q.get(timeout=0.3 if self.busy else 1.0)
            except queue.Empty:
                if self.busy:                      # ngừng zoom 300 ms -> Stop, 500 ms sau Auto Focus
                    try:
                        self.oz.stop()
                    except Exception:
                        pass
                    self.log.append(("stop",))
                    self.busy = False
                    pending_af = True
                    self._status()
                    try:
                        item = self.q.get(timeout=0.5)
                    except queue.Empty:
                        item = None
                    if item is None:
                        if pending_af:
                            self._af_if_needed()
                            pending_af = False
                        continue
                else:
                    continue
            kind = item[0]
            try:
                if kind == "quit":
                    return
                if kind == "zoom":
                    pending_af = False
                    self._do_zoom(item[1], item[2])
                elif kind == "restore":
                    how = self._do_restore()
                    self.busy = False
                    if item[1]:
                        item[1](how)
                elif kind == "af":
                    self._af_if_needed()
            except Exception as e:      # noqa: BLE001
                self.warn = str(e)
            self._status()


# ---------------------------------------------------------------- widget lưới
def make_live_grid(tk):
    import cv2
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont, ImageTk
    import qc_fisheye as F
    from qc_video import POOL, fit_into

    def font(size, emoji=False):
        names = ("seguiemj.ttf",) if emoji else ("segoeui.ttf", "arial.ttf", "DejaVuSans.ttf")
        for name in names:
            try:
                return ImageFont.truetype(name, size)
            except Exception:
                continue
        return ImageFont.load_default()

    FONTS = {}

    def get_font(size, emoji=False):
        if (size, emoji) not in FONTS:
            FONTS[(size, emoji)] = font(size, emoji)
        return FONTS[(size, emoji)]

    class LiveGrid:
        """Một lưới video trong `parent`. Mỗi ô: {"ip", "stream": auto|main|sub, "fisheye_mode", "zoom"}."""

        def __init__(self, parent, app, grid=4, single=False, on_change=None, bg="#000"):
            self.app, self.grid, self.single, self.on_change = app, grid, single, on_change
            self.cells = [None] * 64
            self.zoom = None                # ô đang phóng to 1×1
            self.readers = {}               # url -> StreamReader đang giữ
            self.photo = None
            self.last_frames = {}           # idx -> thời điểm có khung gần nhất (để test/selftest)
            self.frame_size = {}            # idx -> (w, h) khung gốc
            self.optical_used = set()       # ip đã zoom quang trong lưới này (trả lại khi thoát)
            self.hover = None
            self._wheel = None
            self.wall = None                # Video Wall: [{x,y,w,h,z}] – None = lưới thường
            self.wall_edit = False          # chế độ sửa: kéo để di chuyển / đổi cỡ ô
            self.wall_sel = None
            self.wall_snap = True
            self.wall_stick = True          # dính cạnh ô khác / mép khung khi kéo
            self.holds = {}                 # ô giữ chỗ (để chờ): {idx: ghi chú / IP chờ}
            # khung giữ kích thước: ảnh to không đẩy cửa sổ phình ra
            self.box = tk.Frame(parent, bg=bg, width=320, height=180)
            self.box.pack(fill="both", expand=True)
            self.box.pack_propagate(False)
            self.label = tk.Label(self.box, bg=bg, highlightthickness=0, bd=0, takefocus=1)
            self.label.pack(fill="both", expand=True)
            self.label._live_grid = self
            self.label.bind("<Double-1>", self._on_double)
            self.label.bind("<Button-3>", self._on_menu)
            self.label.bind("<ButtonPress-1>", self._on_press)
            self.label.bind("<B1-Motion>", self._on_drag)
            self.label.bind("<ButtonRelease-1>", self._on_release)
            self.label.bind("<MouseWheel>", self._on_wheel)
            self.label.bind("<Motion>", self._on_motion)
            self.label.bind("<Key-0>", lambda e: self.reset_zoom(self.target_idx()))
            self.label.bind("<Home>", lambda e: self.reset_zoom(self.target_idx()))
            self.running = True
            self._drag = None
            self.label.after(300, self._tick)

        # --- bố trí ---
        def size(self):
            return max(1, self.box.winfo_width()), max(1, self.box.winfo_height())

        def layout(self):
            w, h = self.size()
            if self.zoom is not None:
                return [(self.zoom, (0, 0, w, h))]
            if self.wall is not None:
                rects = wall_rects(self.wall, w, h)
                if self.wall_edit and self.wall_sel is not None:     # ô đang chọn (active) nổi lên trên khi sửa
                    rects = [r for r in rects if r[0] != self.wall_sel] + [r for r in rects if r[0] == self.wall_sel]
                return rects
            return list(enumerate(grid_cells(self.grid, w, h)))

        def count(self):
            """Số ô đang hiện (lưới hoặc Video Wall)."""
            return len(self.wall) if self.wall is not None else self.grid

        def grid_label(self):
            return f"Video Wall {len(self.wall)} ô" if self.wall is not None else self.grid

        def set_grid(self, n):
            self.leave_zoom()
            self.grid = n
            self.wall = None
            self.wall_sel = None
            self._changed()

        # --- Video Wall ---
        def set_wall(self, tiles):
            """Bật Video Wall với danh sách ô (camera ô i giữ nguyên ở ô i)."""
            self.leave_zoom()
            self.wall = clean_wall(tiles) or [{"x": 0, "y": 0, "w": 1, "h": 1, "z": 0}]
            self.wall_sel = None
            self._drag = None
            self._changed()

        def wall_add(self):
            if self.wall is None or len(self.wall) >= WALL_MAX:
                return None
            self.wall.append(wall_new_tile(self.wall))
            i = len(self.wall) - 1
            self.cells[i] = None
            self.wall_sel = i
            self._changed()
            return i

        def wall_remove(self, i):
            if self.wall is None or len(self.wall) <= 1 or not (0 <= i < len(self.wall)):
                return
            del self.wall[i]
            del self.cells[i]
            self.cells.append(None)
            self.holds = {(k - 1 if k > i else k): v for k, v in self.holds.items() if k != i}
            self.wall_sel = None
            self._changed()

        def wall_duplicate(self, i):
            if self.wall is None or len(self.wall) >= WALL_MAX:
                return
            t = dict(self.wall[i])
            t.update(x=min(t["x"] + 0.04, 1 - t["w"]), y=min(t["y"] + 0.04, 1 - t["h"]),
                     z=max(x["z"] for x in self.wall) + 1)
            self.wall.append(t)
            self.cells[len(self.wall) - 1] = copy.deepcopy(self.cells[i])
            self._changed()

        def wall_stack(self, i, front=True):
            wall_restack(self.wall, i, front)
            self._changed()

        def wall_fill(self, i):
            self.wall[i].update(x=0.0, y=0.0, w=1.0, h=1.0)
            self._changed()

        def assign(self, idx, ip, stream=None, fisheye_mode=None, zoom=None):
            if idx is None or idx >= 64:
                return
            self.cells[idx] = {"ip": ip, "stream": stream or "auto"} if ip else None
            if ip:
                self.holds.pop(idx, None)
            if ip and fisheye_mode:
                self.cells[idx]["fisheye_mode"] = fisheye_mode
            if ip and zoom:
                self.cells[idx]["zoom"] = clean_zoom(zoom)
            self._changed()

        def first_empty(self):
            """Ô trống đầu tiên – bỏ qua ô đang giữ chỗ (để chờ)."""
            for i in range(self.count()):
                if not self.cells[i] and i not in self.holds:
                    return i
            return None

        def hold(self, idx, note=""):
            """Giữ ô trống để chờ (nhấp đúp / thêm nhiều camera không điền vào). Ô đang có camera thì bỏ camera ra."""
            if idx is None or idx >= self.count():
                return
            self.cells[idx] = None
            self.holds[idx] = (note or "").strip()[:60]
            self._changed()

        def unhold(self, idx):
            if self.holds.pop(idx, None) is not None:
                self._changed()

        def fill_holds(self):
            """Camera đang chờ (IP trong ghi chú giữ chỗ) đã có trong danh sách -> tự vào đúng ô."""
            for idx, note in list(self.holds.items()):
                ip = hold_ip(note)
                if ip and idx < self.count() and self.app.store.get(ip):
                    self.assign(idx, ip)

        def index_at(self, x, y):
            items = self.layout()
            if self.wall is not None and self.zoom is None:
                items = reversed(items)                # ô nằm trên (PIP) được chọn trước
            for idx, (cx, cy, cw, ch) in items:
                if cx <= x < cx + cw and cy <= y < cy + ch:
                    return idx
            return None

        def rect_of(self, idx):
            for i, r in self.layout():
                if i == idx:
                    return r
            return None

        def target_idx(self):
            if self.zoom is not None:
                return self.zoom
            if self.single:
                return 0
            return self.hover

        def zoom_state(self, idx, create=False):
            c = self.cells[idx] if idx is not None else None
            if not c:
                return None
            if not c.get("zoom") and create:
                c["zoom"] = new_zoom()
            return c.get("zoom")

        def digital(self, idx):
            st = self.zoom_state(idx)
            return st["z"] if st else 1.0

        def stream_of(self, idx):
            c = self.cells[idx]
            if not c:
                return None
            if c.get("stream") in ("main", "sub"):
                return c["stream"]
            if self.digital(idx) > MAIN_ABOVE:
                return "main"                       # zoom số > ×2 tự sang luồng chính
            if self.zoom is not None or self.single:
                return "main"
            if self.wall is not None and idx < len(self.wall):        # ô Wall to dùng luồng chính, PIP nhỏ dùng luồng phụ
                return wall_stream(self.wall, idx)
            if idx < len(GRID_SPECS.get(self.grid, (0, 0, []))[2]) and self.grid <= 16:
                return "main"                                         # ô lớn của bố cục 6/8/10/13: luồng chính
            return auto_stream(self.grid)

        def zmax(self, idx):
            return ZOOM_MAX_SUB if self.stream_of(idx) == "sub" and (self.cells[idx] or {}).get("stream") == "sub" \
                else ZOOM_MAX

        def aspect(self, idx):
            fw, fh = self.frame_size.get(idx, (16, 9))
            return fw / max(fh, 1)

        def _changed(self):
            if self.on_change:
                self.on_change()

        def to_dict(self):
            d = {"grid": self.grid, "cells": clean_cells(self.cells, 64)}
            if self.holds:
                d["holds"] = {str(k): v for k, v in self.holds.items()}
            if self.wall is not None:
                d["wall"] = copy.deepcopy(self.wall)
            return d

        def from_dict(self, d):
            self.leave_zoom()
            self.grid = d.get("grid", 4) if d.get("grid") in GRIDS else 4
            self.cells = clean_cells(d.get("cells"), 64)
            self.wall = clean_wall(d.get("wall")) or None
            self.holds = clean_holds(d.get("holds"))
            self.wall_sel = None
            self._changed()

        # --- zoom ---
        def optical(self, idx):
            c = self.cells[idx] if idx is not None else None
            if not c:
                return None
            return self.app.optical_ctl(c["ip"], self)

        def _on_wheel(self, e):
            idx = self.index_at(e.x, e.y)
            if idx is None or not self.cells[idx]:
                return "break"
            hit = self._fe_hit(e.x, e.y)
            if hit:
                fidx, r = hit
                F.zoom_view(self.app.fisheye[self.cells[fidx]["ip"]], r[1], 1 if e.delta > 0 else -1)
                return "break"
            if self.fisheye_cfg(idx):
                return "break"
            steps = 1 if e.delta > 0 else -1
            if abs(e.delta) >= 240:
                steps *= abs(e.delta) // 120
            shift, ctrl = bool(e.state & 0x1), bool(e.state & 0x4)
            x0, y0, cw, ch = self.rect_of(idx)
            self.wheel(idx, steps, e.x - x0, e.y - y0, shift=shift, ctrl=ctrl)
            return "break"

        def wheel(self, idx, steps, mx, my, shift=False, ctrl=False):
            """Gộp các nấc cuộn dồn dập (60 ms) rồi lập kế hoạch zoom quang/số."""
            if self._wheel and self._wheel[0] == idx and self._wheel[4:] == (shift, ctrl):
                self._wheel[1] += steps
                self._wheel[2], self._wheel[3] = mx, my
                return
            self._flush_wheel()
            self._wheel = [idx, steps, mx, my, shift, ctrl]
            self.label.after(60, self._flush_wheel)

        def _flush_wheel(self):
            if not self._wheel:
                return
            idx, steps, mx, my, shift, ctrl = self._wheel
            self._wheel = None
            if idx is None or idx >= 64 or not self.cells[idx]:
                return
            zoomed = self.single or self.zoom is not None
            ctl = self.optical(idx)
            has_opt = bool(ctl and ctl.available)
            allow_opt = has_opt and (ctrl or (zoomed and not shift))
            allow_dig = not ctrl
            st = self.zoom_state(idx) or new_zoom()
            plan = zoom_plan({"z": st["z"], "zmax": self.zmax(idx), "optical": allow_opt,
                              "maxed": ctl.maxed if has_opt else True, "at_wide": ctl.at_wide if has_opt else True,
                              "digital": allow_dig}, steps)
            for kind, val in plan:
                if kind == "digital":
                    self._digital(idx, val, mx, my)
                else:
                    self.optical_used.add(self.cells[idx]["ip"])
                    ip = self.cells[idx]["ip"]

                    def leftover(n, idx=idx, ip=ip, mx=mx, my=my, allow=allow_dig):
                        # hết tele giữa chừng: các nấc còn lại chuyển sang zoom số
                        if allow:
                            self.app.worker.call_soon(self._leftover, idx, ip, n, mx, my)
                    ctl.zoom(val, leftover)
            self._changed_zoom()

        def _leftover(self, idx, ip, n, mx, my):
            if self.cells[idx] and self.cells[idx]["ip"] == ip and n > 0:
                st = self.zoom_state(idx, create=True)
                plan = zoom_plan({"z": st["z"], "zmax": self.zmax(idx), "optical": False, "digital": True}, n)
                for kind, val in plan:
                    self._digital(idx, val, mx, my)
                self._changed_zoom()

        def _digital(self, idx, factor, mx, my):
            st = self.zoom_state(idx, create=True)
            r = self.rect_of(idx) or (0, 0) + self.size()
            zoom_at(st, mx, my, factor, r[2], r[3], self.aspect(idx), self.zmax(idx))
            if st["z"] <= 1.001:
                self.cells[idx].pop("zoom", None)

        def _changed_zoom(self):
            self._changed()

        def reset_zoom(self, idx, optical=True):
            """Bỏ zoom: số về ×1, rồi trả ống kính (nếu không tick 'Giữ zoom quang')."""
            if idx is None or not self.cells[idx]:
                return
            self.cells[idx].pop("zoom", None)
            if optical:
                self.restore_optical(self.cells[idx]["ip"])
            self._changed()

        def restore_optical(self, ip=None):
            ips = [ip] if ip else list(self.optical_used)
            for i in ips:
                if self.app.keep_optical():
                    continue
                ctl = self.app.optical.get(i)
                if ctl and ctl.moved:
                    ctl.restore(on_done=lambda how, i=i: self.app.worker.call_soon(self._restored, i, how))
                self.optical_used.discard(i)

        def _restored(self, ip, how):
            ctl = self.app.optical.get(ip)
            msg = f"{ip}: trả ống kính {how}"
            if ctl and ctl.warn:
                msg += " – ⚠ " + ctl.warn
            self.app.set_status(msg)

        def leave_zoom(self):
            """Thoát 1×1: zoom số về ×1 + trả ống kính của ô đó."""
            if self.zoom is not None:
                idx, self.zoom = self.zoom, None
                if self.cells[idx]:
                    self.cells[idx].pop("zoom", None)
                    self.restore_optical(self.cells[idx]["ip"])

        # --- chuột ---
        def _on_double(self, e):
            if self.single:
                return
            idx = self.index_at(e.x, e.y)
            if self.zoom is not None:
                self.leave_zoom()
            elif idx is not None and self.cells[idx]:
                self.zoom = idx
            self._changed()

        def fisheye_cfg(self, idx):
            c = self.cells[idx] if idx is not None else None
            if not c:
                return None
            cfg = self.app.fisheye.get(c["ip"])
            if not cfg or not cfg.get("enabled"):
                return None
            if c.get("fisheye_mode"):
                cfg = dict(cfg, mode=c["fisheye_mode"])
            return cfg

        def _fe_hit(self, x, y):
            idx = self.index_at(x, y)
            cfg = self.fisheye_cfg(idx)
            if not cfg:
                return None
            cx, cy, cw, ch = self.rect_of(idx)
            r = F.region_at(cfg["mode"], cw, ch, x - cx, y - cy)
            if r and r[0] == "R":
                return idx, r
            return None

        def _on_motion(self, e):
            self.hover = self.index_at(e.x, e.y)
            if self.wall is not None and self.wall_edit and self.zoom is None:
                w, h = self.size()
                hit = wall_hit(self.wall, w, h, e.x, e.y)
                cur = {"move": "fleur", "n": "sb_v_double_arrow", "s": "sb_v_double_arrow", "e": "sb_h_double_arrow",
                       "w": "sb_h_double_arrow", "nw": "size_nw_se", "se": "size_nw_se", "ne": "size_ne_sw",
                       "sw": "size_ne_sw"}.get(hit[1] if hit else "", "")
                if str(self.label.cget("cursor")) != cur:
                    self.label.configure(cursor=cur)

        def wall_press(self, x, y):
            """Bắt đầu kéo ô Wall tại (x, y) px. Trả (ô, vùng) hoặc None."""
            w, h = self.size()
            hit = None
            sel = self.wall_sel
            if sel is not None and sel < len(self.wall):            # ô active đang nổi trên: bắt cạnh / góc của nó trước
                one = wall_hit([dict(self.wall[sel], z=0)], w, h, x, y)
                if one:
                    hit = (sel, one[1])
            under = wall_hit(self.wall, w, h, x, y)                 # ô trên cùng theo thứ tự chồng thật
            if hit is None:
                hit = under
            if not hit:
                self.wall_sel = None
                return None
            i, zone = hit
            alt = under[0] if under and under[0] != i and zone == "move" else None
            self.wall_sel = i
            self._drag = ("wall", i, zone, x, y, dict(self.wall[i]), alt)
            return hit

        def wall_move(self, x, y):
            _, i, zone, x0, y0, orig = self._drag[:6]
            w, h = self.size()
            others = [t for k, t in enumerate(self.wall) if k != i]
            self.wall[i] = wall_drag(orig, zone, (x - x0) / w, (y - y0) / h, WALL_SNAP if self.wall_snap else 0,
                                     others=others, stick=WALL_STICK if self.wall_stick else 0)

        def _on_release(self, e):
            if self._drag and self._drag[0] == "wall":
                moved = self.wall[self._drag[1]] != self._drag[5]
                alt = self._drag[6] if len(self._drag) > 6 else None
                self._drag = None
                if moved:
                    self._changed()
                elif alt is not None:              # bấm nhả (không kéo) lên chỗ ô PIP bị ô active che -> chọn PIP
                    self.wall_sel = alt

        def _on_press(self, e):
            self.label.focus_set()
            if self.wall is not None and self.wall_edit and self.zoom is None:
                self.wall_press(e.x, e.y)
                return
            hit = self._fe_hit(e.x, e.y)
            if hit:
                self._drag = ("fe", hit, e.x, e.y)
                return
            idx = self.index_at(e.x, e.y)
            self._drag = ("pan", idx, e.x, e.y) if idx is not None and self.digital(idx) > 1.001 else None

        def _on_drag(self, e):
            if not self._drag:
                return
            if self._drag[0] == "wall":
                self.wall_move(e.x, e.y)
                return
            if self._drag[0] == "fe":
                _, (idx, r), x0, y0 = self._drag
                ip = self.cells[idx]["ip"]
                F.drag_view(self.app.fisheye[ip], r[1], e.x - x0, e.y - y0, r[4], r[5])
                self._drag = ("fe", (idx, r), e.x, e.y)
            else:
                _, idx, x0, y0 = self._drag
                st = self.zoom_state(idx)
                if st:
                    r = self.rect_of(idx)
                    pan(st, e.x - x0, e.y - y0, r[2], r[3], self.aspect(idx))
                self._drag = ("pan", idx, e.x, e.y)

        def _on_menu(self, e):
            idx = self.index_at(e.x, e.y)
            if idx is None:
                return
            m = tk.Menu(self.label, tearoff=0)
            if self.wall is not None and self.zoom is None:
                wm = tk.Menu(m, tearoff=0)
                wm.add_command(label="⬆ Đưa lên trên cùng (PIP)", command=lambda: self.wall_stack(idx, True))
                wm.add_command(label="⬇ Đưa xuống dưới cùng", command=lambda: self.wall_stack(idx, False))
                wm.add_command(label="⛶ Phóng hết khung", command=lambda: self.wall_fill(idx))
                wm.add_command(label="⧉ Nhân đôi ô", command=lambda: self.wall_duplicate(idx))
                wm.add_command(label="＋ Thêm ô PIP mới", command=self.wall_add)
                wm.add_separator()
                wm.add_command(label="✕ Xoá ô này", command=lambda: self.wall_remove(idx))
                m.add_cascade(label="🧱 Video Wall", menu=wm)
                m.add_separator()
            if idx in self.holds and not self.cells[idx]:
                m.add_command(label="📌 Bỏ giữ chỗ (ô trống bình thường)", command=lambda: self.unhold(idx))
                m.add_command(label="✎ Sửa ghi chú / IP chờ…", command=lambda: self._ask_hold(idx))
            else:
                m.add_command(label="📌 Giữ ô trống để chờ camera…" if not self.cells[idx] else
                              "📌 Bỏ camera, giữ ô trống để chờ…", command=lambda: self._ask_hold(idx))
            m.add_separator()
            cams = tk.Menu(m, tearoff=0)
            for c in self.app.store.all():
                cams.add_command(label=f"{c['ip']}   {c.get('model', '')}",
                                 command=lambda ip=c["ip"]: self.assign(idx, ip))
            m.add_cascade(label="Đổi camera", menu=cams)
            cell = self.cells[idx]
            if cell:
                m.add_separator()
                for val, lbl in (("auto", "Luồng tự động"), ("main", "Luồng chính"), ("sub", "Luồng phụ")):
                    m.add_command(label=("● " if cell.get("stream", "auto") == val else "   ") + lbl,
                                  command=lambda v=val: self._set_stream(idx, v))
                fe = self.app.fisheye.get(cell["ip"])
                if fe and fe.get("enabled"):
                    fm = tk.Menu(m, tearoff=0)
                    for mode in F.MODES:
                        fm.add_command(label=F.MODE_LABEL[mode], command=lambda md=mode: self._set_fe(idx, md))
                    m.add_cascade(label="Mắt cá", menu=fm)
                m.add_separator()
                import qc_audio as AU
                sinfo = self.app.store.get(cell["ip"]) or {}
                if sinfo.get("kind") == "source" and AU.audio_input(sinfo.get("audio"), sinfo.get("main_uri", "")):
                    on = AU.AUDIO.playing(cell["ip"])
                    m.add_command(label="🔇 Tắt âm thanh" if on else "🔊 Nghe âm thanh nguồn này",
                                  command=lambda: self.toggle_audio(idx))
                if hasattr(self.app, "open_ptz"):
                    m.add_command(label="🎮 Điều khiển PTZ…", command=lambda ip=cell["ip"]: self.app.open_ptz(ip))
                m.add_command(label="Bỏ zoom (về ×1, trả ống kính)", command=lambda: self.reset_zoom(idx))
                ctl = self.optical(idx)
                if ctl and ctl.available:
                    zm = tk.Menu(m, tearoff=0)
                    zm.add_command(label="Tele (+)", command=lambda: self._opt_click(idx, 2))
                    zm.add_command(label="Wide (−)", command=lambda: self._opt_click(idx, -2))
                    zm.add_command(label="Auto Focus", command=ctl.autofocus)
                    m.add_cascade(label="Zoom quang", menu=zm)
                m.add_separator()
                if not self.single:
                    m.add_command(label="Trả lưới" if self.zoom is not None else "Phóng to 1×1",
                                  command=lambda: self._on_double(e))
                m.add_command(label="Xoá khỏi ô", command=lambda: self.assign(idx, None))
            m.tk_popup(e.x_root, e.y_root)

        def _ask_hold(self, idx):
            from tkinter import simpledialog
            cur = self.holds.get(idx, (self.cells[idx] or {}).get("ip", ""))
            note = simpledialog.askstring("Giữ ô trống", "Ghi chú hoặc IP camera đang chờ (bỏ trống được).\n"
                                          "Có IP: khi camera đó có trong danh sách sẽ tự vào ô này.",
                                          initialvalue=cur, parent=self.label)
            if note is not None:
                self.hold(idx, note)

        def _opt_click(self, idx, n):
            ctl = self.optical(idx)
            if ctl:
                self.optical_used.add(self.cells[idx]["ip"])
                ctl.zoom(n)

        def _set_stream(self, idx, v):
            self.cells[idx]["stream"] = v
            self._changed()

        def _set_fe(self, idx, mode):
            self.cells[idx]["fisheye_mode"] = mode
            self._changed()

        # --- vẽ ---
        def is_shown(self):
            try:
                return bool(self.label.winfo_viewable()) and self.label.winfo_toplevel().state() != "iconic"
            except Exception:
                return False

        def _release_all(self):
            for url in list(self.readers):
                POOL.release(url)
            self.readers.clear()

        def _tick(self):
            if not self.running:
                return
            try:
                if not self.is_shown():
                    self._release_all()          # cửa sổ ẩn / tab khác: ngừng giải mã
                    self.label.after(400, self._tick)
                    return
                if self.holds:
                    self.fill_holds()
                self.render()
            except Exception:
                import traceback
                traceback.print_exc()
            n = 1 if (self.single or self.zoom is not None) else self.count()
            self.label.after(int(1000 / fps_for(n)), self._tick)

        def signature(self, idx):
            """Ảnh xám 32x18 của ô (nhận biết zoom quang hết khi camera không báo vị trí)."""
            c = self.cells[idx] if idx is not None else None
            if not c:
                return None
            from qc_tabs import stream_url
            r = self.readers.get(stream_url(self.app.store.get(c["ip"]) or {}, self.stream_of(idx)))
            f = r.latest()[0] if r else None
            if f is None:
                return None
            return cv2.resize(cv2.cvtColor(f, cv2.COLOR_BGR2GRAY), (32, 18), interpolation=cv2.INTER_AREA)

        def render(self):
            from qc_tabs import stream_url
            w, h = self.size()
            if w < 8 or h < 8:
                return
            canvas = np.zeros((h, w, 3), np.uint8)
            texts = []
            needed = {}
            small = self.count() >= 32 and self.zoom is None and not self.single
            owners = []                     # (vị trí đầu trong texts, khung ô) – giấu chữ của ô bị ô khác đè (Wall/PIP)
            for idx, (x, y, cw, ch) in self.layout():
                if cw < 4 or ch < 4:
                    continue
                owners.append((len(texts), (x, y, cw, ch)))
                cell = self.cells[idx]
                if not cell and idx in self.holds:
                    canvas[y:y + ch, x:x + cw] = (40, 32, 20)
                    note = self.holds[idx]
                    texts.append((x + cw // 2, y + ch // 2, "GIỮ CHỖ" + (f" – chờ {note}" if note else " (để chờ)"),
                                  (120, 200, 255), 10 if small else 13, "mm"))
                elif not cell:
                    canvas[y:y + ch, x:x + cw] = (24, 24, 24)
                    if not small and not self.single:
                        texts.append((x + cw // 2, y + ch // 2, "Kéo camera vào đây", (110, 110, 110), 12, "mm"))
                else:
                    info = self.app.store.get(cell["ip"]) or {"ip": cell["ip"]}
                    url = stream_url(info, self.stream_of(idx))
                    frame = None
                    r = None
                    if url:
                        needed[url] = info["ip"]
                        r = self.readers.get(url)
                        if r is None:
                            r = POOL.acquire(url, info["ip"])
                            self.readers[url] = r
                        frame, t = r.latest()
                        if frame is not None and time.time() - t > 6:
                            frame = None
                    if frame is not None:
                        fh, fw = frame.shape[:2]
                        self.frame_size[idx] = (fw, fh)
                        cfg = self.fisheye_cfg(idx)
                        if cfg:
                            if cfg.get("cx") is None:
                                F.set_circle(self.app.fisheye[cell["ip"]], *F.detect_circle(frame), fw, fh)
                                cfg = self.fisheye_cfg(idx)
                            img = F.dewarp(frame, cfg, cw, ch)
                        else:
                            st = cell.get("zoom")
                            if st and st["z"] > 1.001:
                                zx, zy, zw, zh = crop_rect(st, fw, fh)
                                frame = frame[zy:zy + zh, zx:zx + zw]
                            img = fit_into(frame, cw, ch)
                        canvas[y:y + ch, x:x + cw] = img
                        self.last_frames[idx] = time.time()
                        if not self.single:
                            texts.append((x + 6, y + 4, tile_title(idx, info, cell["ip"],
                                                                   "" if small else self.stream_of(idx)),
                                          (255, 255, 255), 10 if small else 12, "la", cw - 14))
                    else:
                        canvas[y:y + ch, x:x + cw] = (30, 18, 18)
                        shown = info.get("model") if info.get("kind") == "source" else cell["ip"]
                        texts.append((x + cw // 2, y + ch // 2, f"Mất kết nối – {shown}" if url else
                                      f"Không có luồng video – {cell['ip']}", (240, 120, 120), 10 if small else 13, "mm",
                                      cw - 14))
                    ctl = self.app.optical.get(cell["ip"])
                    lab = zoom_label(self.digital(idx), ctl.pos if ctl else None, ctl.maxed if ctl else False,
                                     ctl.busy if ctl else False, bool(ctl and ctl.moved))
                    if lab:
                        texts.append((x + cw - 6, y + 4, lab, (255, 230, 120), 10 if small else 13, "ra"))
                    if getattr(self.app, "live_show_info", False) and r is not None:
                        self._info_overlay(texts, canvas, r, x, y, cw, ch, small)
                    self._audio_meter(canvas, texts, cell["ip"], x, y, cw, ch, small)
                    if r is not None and not self.single:
                        self._status_badge(texts, r, x, y, cw, ch, small)
                if not self.single and self.zoom is None:
                    cv2.rectangle(canvas, (x, y), (x + cw - 1, y + ch - 1),
                                  (150, 150, 150) if self.wall is not None else (70, 70, 70), 1)
                    if self.wall is not None and self.wall_edit:
                        sel = idx == self.wall_sel
                        col = (0, 200, 255) if sel else (90, 90, 90)
                        cv2.rectangle(canvas, (x, y), (x + cw - 1, y + ch - 1), col, 2 if sel else 1)
                        for hx, hy in ((x, y), (x + cw - 1, y), (x, y + ch - 1), (x + cw - 1, y + ch - 1)):
                            cv2.rectangle(canvas, (hx - 4, hy - 4), (hx + 4, hy + 4), col, -1)
                        if not cell:                    # ô trống khi sửa Wall: vẫn hiện số nguồn ở góc trái trên
                            texts.append((x + 6, y + 4, f"Nguồn {idx + 1}: (trống)",
                                          (0, 200, 255) if sel else (200, 200, 200), 11, "la", cw - 14))
            if self.wall is not None and self.wall_edit and self._drag and self._drag[0] == "wall" and self.zoom is None:
                i = self._drag[1]
                gx, gy = wall_guides(self.wall[i], [t for k, t in enumerate(self.wall) if k != i])
                for gxv in gx:
                    X = min(int(round(gxv * w)), w - 1)
                    cv2.line(canvas, (X, 0), (X, h - 1), (255, 255, 0), 2)
                for gyv in gy:
                    Y = min(int(round(gyv * h)), h - 1)
                    cv2.line(canvas, (0, Y), (w - 1, Y), (255, 255, 0), 2)
            for url in list(self.readers):
                if url not in needed:
                    POOL.release(url)
                    del self.readers[url]
            if self.wall is not None and self.zoom is None and len(owners) > 1:
                texts = hide_covered_texts(texts, owners)
            img = Image.fromarray(cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB))
            if texts:
                d = ImageDraw.Draw(img)
                for t in texts:
                    tx, ty, s, col, size, anchor = t[:6]
                    f = get_font(size)
                    if len(t) > 6:                       # độ rộng tối đa: tên dài thì cắt '…' cho vừa ô
                        s = fit_text(s, t[6], f.getlength)
                        if not s:
                            continue
                    if anchor in ("la", "ra", "ld", "rd"):
                        if s.startswith("🔍 "):
                            self._draw_zoom_label(d, img, tx, ty, s, col, size)
                            continue
                        bb = d.textbbox((tx, ty), s, font=f, anchor=anchor)
                        d.rectangle((bb[0] - 3, bb[1] - 2, bb[2] + 3, bb[3] + 2), fill=(0, 0, 0))
                    d.text((tx, ty), s, fill=col, font=f, anchor=anchor)
            if self.photo is not None and (self.photo.width(), self.photo.height()) == img.size:
                self.photo.paste(img)
            else:
                self.photo = ImageTk.PhotoImage(img)
                self.label.configure(image=self.photo)

        def _status_badge(self, texts, r, x, y, cw, ch, small):
            """Góc phải dưới: tốc độ luồng phát + tình trạng kết nối (xanh / vàng / đỏ) – luôn hiện."""
            import qc_health as H
            txt, lv = H.status_badge(r.stats(), small)
            if txt:
                col = {"ok": (120, 235, 120), "warn": (255, 210, 90), "crit": (255, 110, 90)}.get(lv, (220, 220, 220))
                texts.append((x + cw - 6, y + ch - 6, txt, col, 9 if small else 11, "rd", cw - 14))

        def _audio_meter(self, canvas, texts, ip, x, y, cw, ch, small):
            """Ô đang phát tiếng: vạch mức âm dọc ở mép phải (xanh / vàng / đỏ) + chữ 'TIẾNG'."""
            import qc_audio as AU
            lv = AU.AUDIO.level(ip)
            if lv is None:
                return
            bw = 8 if small else 12
            x1, y0, y1 = x + cw - bw - 4, y + 40, y + ch - 30        # chừa góc trên (zoom) và góc dưới (tình trạng)
            if y1 - y0 < 20:
                return
            cv2.rectangle(canvas, (x1, y0), (x1 + bw, y1), (40, 40, 40), -1)
            frac = max(0.0, min(1.0, (level_db(lv) + 60) / 60))            # -60 dB .. 0 dB
            top = int(y1 - frac * (y1 - y0))
            col = (60, 200, 60) if frac < 0.7 else (40, 200, 230) if frac < 0.9 else (50, 50, 230)
            if frac > 0:
                cv2.rectangle(canvas, (x1, top), (x1 + bw, y1), col, -1)
            texts.append((x1 + bw, y0 - 16, "TIẾNG", (120, 230, 120), 9 if small else 10, "ra"))

        def toggle_audio(self, idx):
            import qc_audio as AU
            cell = self.cells[idx] if idx is not None else None
            if not cell:
                return None
            info = self.app.store.get(cell["ip"]) or {}
            inp = AU.audio_input(info.get("audio"), info.get("main_uri", ""))
            if not inp:
                return None
            return AU.AUDIO.toggle(cell["ip"], inp[0], inp[1])

        def _info_overlay(self, texts, canvas, r, x, y, cw, ch, small):
            """Lớp 'Thông tin camera': dòng chuẩn nén · độ phân giải · fps · tốc độ truyền + cảnh báo (đỏ), viền đỏ."""
            import qc_health as H
            st = r.stats()
            warns = H.stream_warnings(st)
            size = 10 if small else 12
            yb = y + ch - 6
            line = H.stream_line(st)
            if small:
                line = H.fmt_rate(st.get("kbps")) if st.get("kbps") is not None else ""
                warns = warns[:1]
            if line:
                texts.append((x + 6, yb, line, (170, 255, 170), size, "ld"))
                yb -= size + 8
            for w_ in reversed(warns[:3]):
                texts.append((x + 6, yb, "! " + w_, (255, 120, 90), size, "ld"))
                yb -= size + 8
            if warns:
                cv2.rectangle(canvas, (x + 1, y + 1), (x + cw - 2, y + ch - 2), (40, 40, 230), 2)

        def _draw_zoom_label(self, d, img, tx, ty, s, col, size):
            """Kính lúp (font emoji) + chữ, canh phải tại (tx, ty)."""
            body = s[2:]
            f = get_font(size)
            fe = get_font(size, emoji=True)
            bb = d.textbbox((0, 0), body, font=f, anchor="la")
            tw = bb[2] - bb[0]
            iw = size + 4
            x0 = tx - tw - iw
            d.rectangle((x0 - 4, ty - 2, tx + 3, ty + size + 6), fill=(0, 0, 0))
            try:
                d.text((x0, ty), "🔍", font=fe, embedded_color=True, anchor="la")
            except Exception:
                d.text((x0, ty), "Z", font=f, fill=col, anchor="la")
            d.text((tx, ty), body, fill=col, font=f, anchor="ra")

        def frames_ok(self, max_age=3.0):
            """Số ô đang có hình (dùng cho selftest)."""
            now = time.time()
            return sum(1 for idx, _ in self.layout() if self.cells[idx] and now - self.last_frames.get(idx, 0) < max_age)

        def close(self):
            self.running = False
            self.restore_optical()
            self._release_all()

    return LiveGrid
