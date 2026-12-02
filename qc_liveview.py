# -*- coding: utf-8 -*-
"""Live view: lưới 1/4/8/16/32/64 ô, ghép một ảnh numpy cho cả lưới rồi cập nhật MỘT PhotoImage,
cửa sổ tách nhiều màn hình, lưu/nạp bố cục. Phần hình học & bố cục là hàm thuần để test."""
import platform
import time

GRIDS = [1, 4, 8, 16, 32, 64]
IS_WIN = platform.system() == "Windows"


# ---------------------------------------------------------------- hình học lưới
def grid_shape(n):
    return {1: (1, 1), 4: (2, 2), 8: (4, 4), 16: (4, 4), 32: (8, 4), 64: (8, 8)}[n]


def grid_cells(n, w, h):
    """Danh sách ô (x, y, w, h) theo thứ tự. 8 = 1 ô lớn (3x3) + 7 ô nhỏ trên lưới 4x4."""
    cols, rows = grid_shape(n)
    xs = [round(i * w / cols) for i in range(cols + 1)]
    ys = [round(j * h / rows) for j in range(rows + 1)]

    def rect(c0, r0, c1, r1):
        return (xs[c0], ys[r0], xs[c1] - xs[c0], ys[r1] - ys[r0])
    if n == 8:
        out = [rect(0, 0, 3, 3)]
        out += [rect(3, r, 4, r + 1) for r in range(3)]
        out += [rect(c, 3, c + 1, 4) for c in range(4)]
        return out
    return [rect(c, r, c + 1, r + 1) for r in range(rows) for c in range(cols)]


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


# ---------------------------------------------------------------- màn hình
def monitors():
    """[{name, rect: [x,y,w,h], work: [...], primary}] – toạ độ pixel thật (app đã bật DPI awareness)."""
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


def monitor_of(rect, mons):
    """Tên màn hình chứa tâm cửa sổ."""
    if not mons:
        return ""
    x, y, w, h = rect
    cx, cy = x + w / 2, y + h / 2
    for m in mons:
        mx, my, mw, mh = m["rect"]
        if mx <= cx < mx + mw and my <= cy < my + mh:
            return m["name"]
    return next((m["name"] for m in mons if m["primary"]), mons[0]["name"])


def place_rect(rect, monitor, mons):
    """Vị trí khi nạp bố cục: màn hình còn -> giữ nguyên; không còn -> đưa về màn hình chính, giữ kích thước."""
    if not mons:
        return list(rect), False
    names = {m["name"]: m for m in mons}
    x, y, w, h = rect
    if monitor in names:
        return [x, y, w, h], True
    prim = next((m for m in mons if m["primary"]), mons[0])
    wx, wy, ww, wh = prim["work"]
    w, h = min(w, ww), min(h, wh)
    return [wx + (ww - w) // 2, wy + (wh - h) // 2, w, h], False


# ---------------------------------------------------------------- bố cục (dữ liệu)
def clean_cells(cells, n):
    out = []
    for c in (cells or [])[:n]:
        if c and c.get("ip"):
            d = {"ip": c["ip"], "stream": c.get("stream") or "auto"}
            if c.get("fisheye_mode"):
                d["fisheye_mode"] = c["fisheye_mode"]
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
        if w.get("embedded"):
            item["embedded"] = True
        else:
            item.update(monitor=w.get("monitor", ""), rect=list(w.get("rect") or [100, 100, 960, 600]),
                        fullscreen=bool(w.get("fullscreen")))
        wins.append(item)
    if not any(w.get("embedded") for w in wins):
        wins.insert(0, {"embedded": True, "grid": 4, "cells": [None] * 64})
    return {"windows": wins}


# ---------------------------------------------------------------- widget lưới
def make_live_grid(tk):
    import cv2
    import numpy as np
    from PIL import Image, ImageDraw, ImageFont, ImageTk
    import qc_fisheye as F
    from qc_video import POOL, fit_into

    def font(size):
        for name in ("segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"):
            try:
                return ImageFont.truetype(name, size)
            except Exception:
                continue
        return ImageFont.load_default()

    FONTS = {}

    def get_font(size):
        if size not in FONTS:
            FONTS[size] = font(size)
        return FONTS[size]

    class LiveGrid:
        """Một lưới video trong `parent`. Mỗi ô: {"ip", "stream": auto|main|sub, "fisheye_mode"}."""

        def __init__(self, parent, app, grid=4, single=False, on_change=None, bg="#000"):
            self.app, self.grid, self.single, self.on_change = app, grid, single, on_change
            self.cells = [None] * 64
            self.zoom = None
            self.readers = {}               # url -> StreamReader đang giữ
            self.photo = None
            self.last_frames = {}           # idx -> thời điểm có khung gần nhất (để test/selftest)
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
            self.label.bind("<MouseWheel>", self._on_wheel)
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
            return list(enumerate(grid_cells(self.grid, w, h)))

        def set_grid(self, n):
            self.grid, self.zoom = n, None
            self._changed()

        def assign(self, idx, ip, stream=None, fisheye_mode=None):
            if idx is None or idx >= 64:
                return
            self.cells[idx] = {"ip": ip, "stream": stream or "auto"} if ip else None
            if ip and fisheye_mode:
                self.cells[idx]["fisheye_mode"] = fisheye_mode
            self._changed()

        def first_empty(self):
            for i in range(self.grid):
                if not self.cells[i]:
                    return i
            return None

        def index_at(self, x, y):
            for idx, (cx, cy, cw, ch) in self.layout():
                if cx <= x < cx + cw and cy <= y < cy + ch:
                    return idx
            return None

        def rect_of(self, idx):
            for i, r in self.layout():
                if i == idx:
                    return r
            return None

        def stream_of(self, idx):
            c = self.cells[idx]
            if not c:
                return None
            if c.get("stream") in ("main", "sub"):
                return c["stream"]
            return "main" if (self.zoom is not None or self.single) else auto_stream(self.grid)

        def _changed(self):
            if self.on_change:
                self.on_change()

        def to_dict(self):
            return {"grid": self.grid, "cells": clean_cells(self.cells, 64)}

        def from_dict(self, d):
            self.grid = d.get("grid", 4) if d.get("grid") in GRIDS else 4
            self.cells = clean_cells(d.get("cells"), 64)
            self.zoom = None
            self._changed()

        # --- chuột ---
        def _on_double(self, e):
            if self.single:
                return
            idx = self.index_at(e.x, e.y)
            if self.zoom is not None:
                self.zoom = None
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

        def _on_press(self, e):
            self.label.focus_set()
            hit = self._fe_hit(e.x, e.y)
            self._drag = (hit, e.x, e.y) if hit else None

        def _on_drag(self, e):
            if not self._drag:
                return
            (idx, r), x0, y0 = self._drag
            ip = self.cells[idx]["ip"]
            F.drag_view(self.app.fisheye[ip], r[1], e.x - x0, e.y - y0, r[4], r[5])
            self._drag = ((idx, r), e.x, e.y)

        def _on_wheel(self, e):
            hit = self._fe_hit(e.x, e.y)
            if hit:
                idx, r = hit
                F.zoom_view(self.app.fisheye[self.cells[idx]["ip"]], r[1], 1 if e.delta > 0 else -1)

        def _on_menu(self, e):
            idx = self.index_at(e.x, e.y)
            if idx is None:
                return
            m = tk.Menu(self.label, tearoff=0)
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
                if not self.single:
                    m.add_command(label="Trả lưới" if self.zoom is not None else "Phóng to 1×1",
                                  command=lambda: self._on_double(e))
                m.add_command(label="Xoá khỏi ô", command=lambda: self.assign(idx, None))
            m.tk_popup(e.x_root, e.y_root)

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
                self.render()
            except Exception:
                import traceback
                traceback.print_exc()
            n = 1 if (self.single or self.zoom is not None) else self.grid
            self.label.after(int(1000 / fps_for(n)), self._tick)

        def render(self):
            from qc_tabs import stream_url
            w, h = self.size()
            if w < 8 or h < 8:
                return
            canvas = np.zeros((h, w, 3), np.uint8)
            texts = []
            needed = {}
            small = self.grid >= 32 and self.zoom is None
            for idx, (x, y, cw, ch) in self.layout():
                if cw < 4 or ch < 4:
                    continue
                cell = self.cells[idx]
                if not cell:
                    canvas[y:y + ch, x:x + cw] = (24, 24, 24)
                    if not small and not self.single:
                        texts.append((x + cw // 2, y + ch // 2, "Kéo camera vào đây", (110, 110, 110), 12, "mm"))
                else:
                    info = self.app.store.get(cell["ip"]) or {"ip": cell["ip"]}
                    url = stream_url(info, self.stream_of(idx))
                    frame = None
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
                        cfg = self.fisheye_cfg(idx)
                        if cfg:
                            if cfg.get("cx") is None:
                                fh, fw = frame.shape[:2]
                                F.set_circle(self.app.fisheye[cell["ip"]], *F.detect_circle(frame), fw, fh)
                                cfg = self.fisheye_cfg(idx)
                            img = F.dewarp(frame, cfg, cw, ch)
                        else:
                            img = fit_into(frame, cw, ch)
                        canvas[y:y + ch, x:x + cw] = img
                        self.last_frames[idx] = time.time()
                        if not self.single:
                            texts.append((x + 6, y + 4, cell["ip"] + ("" if small else f"  {self.stream_of(idx)}"),
                                          (255, 255, 255), 10 if small else 12, "la"))
                    else:
                        canvas[y:y + ch, x:x + cw] = (30, 18, 18)
                        texts.append((x + cw // 2, y + ch // 2, f"Mất kết nối – {cell['ip']}" if url else
                                      f"Không có luồng video – {cell['ip']}", (240, 120, 120), 10 if small else 13, "mm"))
                if not self.single and self.zoom is None:
                    cv2.rectangle(canvas, (x, y), (x + cw - 1, y + ch - 1), (70, 70, 70), 1)
            for url in list(self.readers):
                if url not in needed:
                    POOL.release(url)
                    del self.readers[url]
            img = Image.fromarray(cv2.cvtColor(canvas, cv2.COLOR_BGR2RGB))
            if texts:
                d = ImageDraw.Draw(img)
                for tx, ty, s, col, size, anchor in texts:
                    f = get_font(size)
                    if anchor == "la":
                        bb = d.textbbox((tx, ty), s, font=f, anchor=anchor)
                        d.rectangle((bb[0] - 3, bb[1] - 2, bb[2] + 3, bb[3] + 2), fill=(0, 0, 0))
                    d.text((tx, ty), s, fill=col, font=f, anchor=anchor)
            if self.photo is not None and (self.photo.width(), self.photo.height()) == img.size:
                self.photo.paste(img)
            else:
                self.photo = ImageTk.PhotoImage(img)
                self.label.configure(image=self.photo)

        def frames_ok(self, max_age=3.0):
            """Số ô đang có hình (dùng cho selftest)."""
            now = time.time()
            return sum(1 for idx, _ in self.layout() if self.cells[idx] and now - self.last_frames.get(idx, 0) < max_age)

        def close(self):
            self.running = False
            self._release_all()

    return LiveGrid
