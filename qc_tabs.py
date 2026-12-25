# -*- coding: utf-8 -*-
"""Các tab mới của QuetCamera v2: "Hình ảnh & Focus", "Xem & điều khiển" (PTZ + mắt cá), "Live view"."""
import datetime as dt
import os
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from tkinter import ttk, messagebox, filedialog

import qc_onvif as O
from qc_store import CameraStore, backup_dir, save_settings
from qc_ui import Worker, add_camera_dialog, write_xlsx


def apply_scaling(root):
    """Tỷ lệ chữ/hàng bảng theo DPI thật của màn hình (app đã bật DPI awareness)."""
    try:
        import ctypes
        dpi = ctypes.windll.user32.GetDpiForWindow(root.winfo_id()) or 96
    except Exception:
        dpi = root.winfo_fpixels("1i") or 96
    f = max(1.0, dpi / 96.0)
    try:
        root.tk.call("tk", "scaling", 1.3 * f)
    except Exception:
        pass
    style = ttk.Style(root)
    style.configure("Treeview", rowheight=int(22 * f))
    root._qc_scale = f
    return f


def yes_no(v):
    return "có" if v else "không"


def geom(x, y, w, h):
    """Chuỗi geometry Tk. Toạ độ âm phải viết '+-57' ('-57' nghĩa là cách mép dưới/phải màn hình!)."""
    return f"{int(w)}x{int(h)}+{int(x)}+{int(y)}"


def start_rect(saved, mons):
    """Vị trí cửa sổ chính khi mở app: giữa màn hình dùng lần trước, luôn nằm trọn trong màn hình.
    Màn hình đó không còn (hoặc chưa lưu / lưu hỏng) -> màn hình gần nhất / màn hình chính."""
    import re
    import qc_liveview as L
    if not mons:
        return None
    m = re.fullmatch(r"(\d+)x(\d+)\+(-?\d+)\+(-?\d+)", saved or "")
    mon = L.primary(mons)
    if m:
        w, h, x, y = (int(v) for v in m.groups())
        mon = L.find_monitor(L.monitor_of([x, y, w, h], mons), mons) or mon
    return L.center_rect(mon, 1366, 800)


def init_sash(pw, frac):
    """Đặt vị trí thanh chia lần đầu khi PanedWindow đã có kích thước thật (tab vừa hiện)."""
    state = {"done": False}

    def on_conf(e):
        if not state["done"] and e.width > 300:
            state["done"] = True
            pw.after_idle(lambda: pw.sashpos(0, int(e.width * frac)))
    pw.bind("<Configure>", on_conf, add="+")


class App:
    """Ngữ cảnh dùng chung giữa các tab: danh sách camera, chạy nền, thiết lập."""

    def __init__(self, root, nb, cfg, SortTable, globe, selftest=False):
        self.root, self.nb, self.cfg, self.SortTable, self.globe = root, nb, cfg, SortTable, globe
        self.selftest = selftest
        self.store = CameraStore()
        self.store.load(cfg.get("cameras"))
        self.worker = Worker(root)
        self.enrich_pool = ThreadPoolExecutor(max_workers=8)
        self.enriching = set()
        self.tabs = {}
        self.fisheye = dict(cfg.get("fisheye") or {})     # {ip: cấu hình mắt cá}
        self.status_cb = []
        self.optical = {}                                  # {ip: OpticalController} – zoom quang
        self.v_keep_optical = tk.BooleanVar(value=False)   # "Giữ zoom quang khi thoát" (mặc định tắt)

    # --- zoom quang ---
    def keep_optical(self):
        return bool(self.v_keep_optical.get())

    def optical_ctl(self, ip, grid=None):
        """Bộ điều khiển zoom quang của camera (tạo khi cần). None nếu camera không có zoom quang."""
        info = self.store.get(ip)
        if not info or not info.get("optical_zoom"):
            return None
        ctl = self.optical.get(ip)
        if ctl is None:
            from qc_liveview import OpticalController
            sig = (lambda g=grid, ip=ip: next((g.signature(i) for i in range(64)
                                              if g.cells[i] and g.cells[i]["ip"] == ip), None)) if grid else None
            ctl = OpticalController(info, backup_dir(), sig_fn=sig)
            self.optical[ip] = ctl
        return ctl

    def restore_all_optical(self, timeout=12.0):
        """Đóng app: trả mọi ống kính đã zoom về vị trí ban đầu (chờ xong, tối đa `timeout` giây)."""
        import threading
        if self.keep_optical():
            return
        evs = []
        for ctl in self.optical.values():
            if ctl.moved:
                ev = threading.Event()
                ctl.restore(on_done=lambda how, ev=ev: ev.set())
                evs.append(ev)
        for ev in evs:
            ev.wait(timeout)

    # --- tab ---
    def build_tabs(self):
        from qc_tabs_more import StorageTab
        self.ptz_panels = {}
        self.tabs["imaging"] = ImagingTab(self)
        for name, cls in (("view", globals().get("ViewTab")), ("live", globals().get("LiveTab"))):
            if cls:
                self.tabs[name] = cls(self)
        self.tabs["storage"] = StorageTab(self)

    def open_ptz(self, ip):
        """Bảng PTZ nổi cho 1 camera (chuột phải ô Live view). Mở lại thì đưa lên trước."""
        from qc_tabs_more import PtzPanel
        p = self.ptz_panels.get(ip)
        if p:
            try:
                p.top.deiconify()
                p.top.lift()
                return p
            except tk.TclError:
                pass
        p = self.ptz_panels[ip] = PtzPanel(self, ip)
        return p

    def open_analysis(self, ips=None):
        from qc_tabs_more import AnalysisWindow
        import qc_sources
        return AnalysisWindow(self, ips if ips else [c["ip"] for c in qc_sources.cameras_only(self.store.all())])

    def add_source(self, parent=None):
        """Hộp 'Thêm nguồn video': Webcam / USB / OBS VirtualCam, OBS qua mediamtx (SRT / RTMP), URL."""
        from qc_tabs_more import add_source_dialog
        return add_source_dialog(self, parent)

    def visible(self, frame):
        try:
            return str(self.nb.select()) == str(frame) and self.root.state() != "iconic"
        except Exception:
            return False

    # --- camera ---
    def camera(self, ip, timeout=4):
        d = self.store.get(ip)
        if not d:
            raise O.OnvifError(f"Không có camera {ip} trong danh sách")
        return O.Camera.from_info(d, timeout=timeout)

    def import_scan(self, rows):
        """Đưa các camera quét được (Trạng thái OK) vào danh sách dùng chung (đọc profile, luồng, Imaging/PTZ)."""
        todo = [r for r in rows if str(r.get("Trạng thái", "")).startswith("OK") and r.get("_cred")
                and r["IP"] not in self.enriching]
        for r in todo:
            self.enriching.add(r["IP"])
            user, pw = r["_cred"]
            fut = self.enrich_pool.submit(O.enrich, r["IP"], r.get("Cổng ONVIF", 80), user, pw, r.get("_web_port"))
            fut.add_done_callback(lambda f, ip=r["IP"], row=r: self.worker.call_soon(self._enriched, ip, row, f))
        return len(todo)

    def _enriched(self, ip, row, fut):
        self.enriching.discard(ip)
        try:
            info = fut.result()
        except Exception:
            user, pw = row["_cred"]
            info = {"ip": ip, "port": row.get("Cổng ONVIF", 80), "user": user, "password": pw,
                    "maker": row.get("Hãng", ""), "model": row.get("Model", "")}
        info.setdefault("maker", row.get("Hãng", ""))
        info.setdefault("model", row.get("Model", ""))
        self.store.upsert(info)
        if not self.enriching:
            self.store.save()

    def add_manual(self, parent=None):
        def ok(ip, port, user, pw):
            self.set_status(f"Đang đọc camera {ip}…")
            self.worker.submit(O.enrich, ip, port, user, pw, done=lambda info: self._manual_done(info),
                               error=lambda e: self._manual_err(ip, port, user, pw, e))
        add_camera_dialog(tk, ttk, parent or self.root, ok)

    def _manual_done(self, info):
        info["manual"] = True
        self.store.upsert(info)
        self.store.save()
        self.set_status(f"Đã thêm camera {info['ip']} ({info.get('maker', '')} {info.get('model', '')})")

    def _manual_err(self, ip, port, user, pw, e):
        if isinstance(e, O.AuthError):
            messagebox.showerror("Thêm camera", f"{ip}: sai tài khoản.")
            return
        if messagebox.askyesno("Thêm camera", f"Không đọc được ONVIF của {ip}:{port} ({e}).\n\nVẫn thêm vào danh sách?"):
            self.store.upsert({"ip": ip, "port": port, "user": user, "password": pw, "manual": True})
            self.store.save()

    def remove_cameras(self, ips):
        for ip in ips:
            self.store.remove(ip)
        self.store.save()

    # --- tiện ích ---
    def confirm(self, title, msg):
        return True if self.selftest else messagebox.askyesno(title, msg)

    def set_status(self, msg):
        for cb in self.status_cb:
            try:
                cb(msg)
            except Exception:
                pass

    def save_fisheye(self):
        save_settings({"fisheye": self.fisheye})

    def close(self):
        try:
            import qc_audio
            qc_audio.AUDIO.stop()                     # tắt tiếng nguồn đang nghe
        except Exception:
            pass
        for p in list(getattr(self, "ptz_panels", {}).values()):
            p.close()
        self.restore_all_optical()
        for ctl in self.optical.values():
            ctl.close()                               # dừng thread lệnh zoom quang
            ctl.sig_fn = None
        self.optical.clear()
        for t in self.tabs.values():
            try:
                t.close()
            except Exception:
                pass
        self.store.save()
        self.save_fisheye()
        try:
            from qc_video import POOL
            POOL.close()
        except Exception:
            pass


# ================================================================ TAB "HÌNH ẢNH & FOCUS"
IMG_COLUMNS = ["STT", "IP", "Hãng", "Model", "Imaging", "Focus motor", "PTZ", "Kết quả"]


class ParamRow:
    """Một dòng thông số: ô tick 'Áp dụng' + nhãn + thanh trượt/ô số hoặc combobox chế độ."""

    def __init__(self, parent, row, key, label, kind):
        self.key, self.kind = key, kind
        self.apply = tk.BooleanVar(value=False)
        self.chk = ttk.Checkbutton(parent, variable=self.apply)
        self.chk.grid(row=row, column=0, sticky="w")
        ttk.Label(parent, text=label).grid(row=row, column=1, sticky="w", padx=(0, 6))
        self.sv = tk.StringVar(value="")
        self.range = {"min": 0, "max": 100}
        if kind == "num":
            self.dv = tk.DoubleVar(value=0)
            self.scale = ttk.Scale(parent, from_=0, to=100, variable=self.dv, length=110,
                                   command=lambda v: self._from_scale(v))
            self.scale.grid(row=row, column=2, sticky="ew")
            self.entry = ttk.Entry(parent, textvariable=self.sv, width=8)
            self.entry.grid(row=row, column=3, sticky="w", padx=4)
            self.entry.bind("<Return>", lambda e: self._from_entry())
            self.entry.bind("<FocusOut>", lambda e: self._from_entry())
            self.widgets = [self.scale, self.entry]
        else:
            self.combo = ttk.Combobox(parent, textvariable=self.sv, width=12, state="readonly")
            self.combo.grid(row=row, column=2, columnspan=2, sticky="w")
            self.combo.bind("<<ComboboxSelected>>", lambda e: self.apply.set(True))
            self.widgets = [self.combo]
        self.rng_lbl = ttk.Label(parent, text="", foreground="#777")
        self.rng_lbl.grid(row=row, column=4, sticky="w")

    def _step(self):
        return 0.01 if (self.range["max"] - self.range["min"]) <= 10 else 1

    def _round(self, v):
        s = self._step()
        return round(float(v), 2) if s < 1 else int(round(float(v)))

    def _from_scale(self, v):
        self.sv.set(O.fmt(self._round(v)))
        self.apply.set(True)

    def _from_entry(self):
        try:
            v = float(self.sv.get().replace(",", "."))
        except ValueError:
            return
        self.dv.set(v)
        self.apply.set(True)

    def set_options(self, opt):
        """opt: {"min","max"} | {"modes"} | None (camera không hỗ trợ)."""
        state = "normal" if opt else "disabled"
        if self.kind == "num":
            if opt and "min" in opt:
                self.range = opt
                self.scale.configure(from_=opt["min"], to=opt["max"])
                self.rng_lbl.configure(text=f"[{O.fmt(opt['min'])}–{O.fmt(opt['max'])}]")
            else:
                self.rng_lbl.configure(text="" if opt else "không hỗ trợ")
            for w in self.widgets:
                w.configure(state=state)
        else:
            self.combo.configure(values=opt.get("modes", []) if opt else [],
                                 state="readonly" if opt else "disabled")
            self.rng_lbl.configure(text="" if opt else "không hỗ trợ")
        self.chk.configure(state=state)
        if not opt:
            self.apply.set(False)

    def set_value(self, v):
        if v is None:
            self.sv.set("")
            return
        if self.kind == "num":
            self.dv.set(float(v))
            self.sv.set(O.fmt(v))
        else:
            self.sv.set(str(v))

    def get_value(self):
        t = self.sv.get().strip()
        if self.kind == "num":
            return O.num(t.replace(",", "."))
        return t or None


class ImagingTab:
    def __init__(self, app):
        self.app = app
        self.results = {}           # ip -> kết quả gần nhất
        self.snap_busy = False
        self.loaded_ip = None
        self.frame = ttk.Frame(app.nb, padding=8)
        app.nb.add(self.frame, text="  Hình ảnh & Focus  ")
        pw = ttk.PanedWindow(self.frame, orient="horizontal")
        pw.pack(fill="both", expand=True)

        # ---- trái: danh sách camera ----
        left = ttk.Frame(pw)
        pw.add(left, weight=3)
        bar = ttk.Frame(left)
        bar.pack(fill="x", pady=(0, 4))
        self.v_all = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text="Chọn tất cả", variable=self.v_all,
                        command=lambda: self.table.set_all(self.v_all.get())).pack(side="left")
        ttk.Button(bar, text="＋ Thêm camera tay", command=lambda: app.add_manual()).pack(side="left", padx=6)
        ttk.Button(bar, text="✕ Xoá khỏi danh sách", command=self.remove_checked).pack(side="left")
        self.v_count = tk.StringVar()
        ttk.Label(bar, textvariable=self.v_count, foreground="#555").pack(side="right")
        ttk.Label(left, text="Camera lấy từ tab Quét (dòng OK) hoặc thêm tay. Bấm ô ☐ để chọn, bấm tiêu đề ☑ để "
                             "chọn/bỏ tất cả. Bấm một dòng để đọc thông số camera đó.", foreground="#555",
                  wraplength=560, justify="left").pack(fill="x", pady=(0, 4))
        self.table = app.SortTable(left, IMG_COLUMNS, {"IP": 110, "Hãng": 90, "Model": 100, "Imaging": 60,
                                                       "Focus motor": 80, "PTZ": 45, "Kết quả": 240},
                                   check=True, on_select=self.on_point, on_check=self.on_check,
                                   on_double=lambda r: self.read_camera())

        # ---- phải: ảnh, focus, thông số ----
        right_outer = ttk.Frame(pw)
        pw.add(right_outer, weight=2)
        canvas = tk.Canvas(right_outer, highlightthickness=0)
        sb = ttk.Scrollbar(right_outer, orient="vertical", command=canvas.yview)
        right = ttk.Frame(canvas)
        right.bind("<Configure>", lambda e: canvas.configure(scrollregion=canvas.bbox("all")))
        win_id = canvas.create_window((0, 0), window=right, anchor="nw")
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win_id, width=e.width))
        canvas.configure(yscrollcommand=sb.set)
        canvas.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        canvas.bind_all("<MouseWheel>", lambda e: canvas.yview_scroll(-int(e.delta / 120), "units")
                        if self.app.visible(self.frame) and str(e.widget).startswith(str(right_outer)) else None)

        self.v_point = tk.StringVar(value="Chưa chọn camera")
        ttk.Label(right, textvariable=self.v_point, font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.snap = tk.Label(right, bg="#111", width=48, height=12, text="(ảnh chụp camera đang chọn)",
                             fg="#888")
        self.snap.pack(anchor="w", pady=(2, 6))
        self.snap_img = None

        ff = ttk.LabelFrame(right, text="Focus / Zoom (camera đang chọn)", padding=6)
        ff.pack(fill="x")
        ttk.Button(ff, text="◎ Auto Focus", command=self.autofocus_pointed).grid(row=0, column=0, padx=2, pady=2)
        self._hold_button(ff, "Focus −", lambda: self.focus(-1)).grid(row=0, column=1, padx=2)
        self._hold_button(ff, "Focus +", lambda: self.focus(1)).grid(row=0, column=2, padx=2)
        self._hold_button(ff, "Zoom −", lambda: self.zoom(-1), zoom=True).grid(row=0, column=3, padx=2)
        self._hold_button(ff, "Zoom +", lambda: self.zoom(1), zoom=True).grid(row=0, column=4, padx=2)
        ttk.Label(ff, text="Giữ nút = chạy liên tục, nhả = dừng.", foreground="#777").grid(
            row=1, column=0, columnspan=5, sticky="w")

        pf = ttk.LabelFrame(right, text="Thông số hình ảnh – chỉ thông số được tick 'Áp dụng' mới ghi", padding=6)
        pf.pack(fill="x", pady=(6, 0))
        ttk.Label(pf, text="Áp dụng", foreground="#555").grid(row=0, column=0, sticky="w")
        self.params = {}
        for i, (k, lbl, kind) in enumerate(O.PARAMS):
            self.params[k] = ParamRow(pf, i + 1, k, lbl, kind)
        pf.columnconfigure(2, weight=1)

        bf = ttk.Frame(right)
        bf.pack(fill="x", pady=6)
        self.b_read = ttk.Button(bf, text="⟳ Đọc từ camera", command=self.read_camera)
        self.b_apply = ttk.Button(bf, text="✔ Áp dụng cho 0 camera đã chọn", command=self.apply_checked)
        self.b_af = ttk.Button(bf, text="◎ Auto Focus 0 camera đã chọn", command=self.autofocus_checked)
        self.b_restore = ttk.Button(bf, text="↶ Khôi phục (trước lần chỉnh gần nhất)", command=self.restore)
        self.b_original = ttk.Button(bf, text="⏮ Phục hồi bản gốc (trước lần chỉnh đầu)", command=self.restore_original)
        self.b_pick = ttk.Button(bf, text="🗂 Chọn bản sao lưu…", command=self.pick_backup)
        self.b_xls = ttk.Button(bf, text="💾 Xuất Excel", command=self.export)
        for i, b in enumerate([self.b_read, self.b_apply, self.b_af, self.b_restore, self.b_original, self.b_pick,
                               self.b_xls]):
            b.grid(row=i // 2, column=i % 2, sticky="ew", padx=2, pady=2)
        bf.columnconfigure(0, weight=1)
        bf.columnconfigure(1, weight=1)
        self.v_status = tk.StringVar(value="")
        ttk.Label(right, textvariable=self.v_status, foreground="#1F4E78", wraplength=520,
                  justify="left").pack(fill="x")
        app.status_cb.append(self.v_status.set)

        app.store.subscribe(self.refresh)
        self.refresh()
        self.pw = pw
        init_sash(pw, 0.55)
        self.app.root.after(1000, self._snap_tick)

    # --- danh sách ---
    def refresh(self):
        rows = []
        import qc_sources
        for c in qc_sources.cameras_only(self.app.store.all()):            # nguồn OBS / webcam không có ONVIF
            rows.append({"IP": c["ip"], "Hãng": c.get("maker", ""), "Model": c.get("model", ""),
                         "Imaging": yes_no(c.get("imaging")), "Focus motor": yes_no(c.get("focus")),
                         "PTZ": yes_no(c.get("ptz")), "Kết quả": self.results.get(c["ip"], ""),
                         "_web": f"http://{c['ip']}" + ("" if int(c.get("web_port") or 80) == 80 else f":{c['web_port']}")})
        self.table.set_rows(rows)
        self.on_check()

    def on_check(self):
        n = len(self.table.checked())
        self.b_apply.configure(text=f"✔ Áp dụng cho {n} camera đã chọn")
        self.b_af.configure(text=f"◎ Auto Focus {n} camera đã chọn")
        self.v_all.set(self.table.selection.all_on(self.table.visible_ips()))
        self.v_count.set(f"{len(self.table.rows)} camera, đã chọn {n}")

    def checked_ips(self):
        return [r["IP"] for r in self.table.checked()]

    def pointed_ip(self):
        r = self.table.current()
        if r:
            return r["IP"]
        ch = self.checked_ips()
        return ch[0] if ch else None

    def on_point(self, row):
        if not row:
            return
        c = self.app.store.get(row["IP"]) or {}
        self.v_point.set(f"{row['IP']}  ·  {c.get('maker', '')} {c.get('model', '')}")
        if row["IP"] != self.loaded_ip:
            self.read_camera()

    def remove_checked(self):
        ips = self.checked_ips()
        if ips and self.app.confirm("Xoá camera", f"Xoá {len(ips)} camera khỏi danh sách dùng chung?\n"
                                                  "(Chỉ xoá khỏi danh sách của app, không đụng tới camera.)"):
            self.app.remove_cameras(ips)

    def set_result(self, ip, msg):
        self.results[ip] = msg
        self.table.update_row(ip, **{"Kết quả": msg})

    # --- đọc thông số ---
    def read_camera(self):
        ip = self.pointed_ip()
        if not ip:
            self.v_status.set("Chọn một camera trong danh sách trước.")
            return
        self.v_status.set(f"Đang đọc thông số {ip}…")

        def work():
            cam = self.app.camera(ip)
            vs = (self.app.store.get(ip) or {}).get("vs_token")
            if not vs:
                raise O.NotSupported("Camera không có dịch vụ Imaging")
            return cam.imaging_options(vs), cam.imaging_settings(vs)

        self.app.worker.submit(work, done=lambda r: self._loaded(ip, *r), error=lambda e: self._read_err(ip, e))

    def _loaded(self, ip, options, settings):
        self.loaded_ip = ip
        for k, row in self.params.items():
            opt = options.get(k)
            if opt is None and k in settings:
                opt = {"modes": [str(settings[k])]} if row.kind == "mode" else {"min": 0, "max": 100}
            row.set_options(opt if (k in settings or opt) else None)
            row.set_value(settings.get(k))
            row.apply.set(False)
        self.v_status.set(f"Đã đọc thông số {ip} ({len(settings)} thông số).")

    def _read_err(self, ip, e):
        self.loaded_ip = ip
        for row in self.params.values():
            row.set_options(None)
            row.set_value(None)
        self.v_status.set(f"{ip}: {e}")

    def changes(self):
        out = {}
        for k, row in self.params.items():
            if row.apply.get():
                v = row.get_value()
                if v is not None:
                    out[k] = v
        return out

    # --- ghi hàng loạt ---
    def _batch(self, ips, fn, title):
        """Chạy fn(cam, info) song song tối đa 8 camera, cột Kết quả cập nhật từng camera."""
        if not ips:
            messagebox.showinfo(title, "Chưa chọn camera nào (bấm ô ☐ hoặc 'Chọn tất cả').")
            return
        pool = ThreadPoolExecutor(max_workers=8)
        self.pending = len(ips)
        for ip in ips:
            self.set_result(ip, "Đang chạy…")

            def job(ip=ip):
                info = self.app.store.get(ip) or {}
                return fn(O.Camera.from_info(info), info)
            fut = pool.submit(job)
            fut.add_done_callback(lambda f, ip=ip: self.app.worker.call_soon(self._batch_done, ip, f, title))
        pool.shutdown(wait=False)

    def _batch_done(self, ip, fut, title):
        try:
            msg = fut.result()
        except O.AuthError:
            msg = "Lỗi: sai tài khoản"
        except O.NotSupported as e:
            msg = f"Không hỗ trợ: {e}" if not str(e).startswith("Không") else str(e)
        except Exception as e:
            msg = f"Lỗi: {e}"
        self.set_result(ip, msg)
        self.pending -= 1
        if self.pending == 0:
            ok = sum(1 for i in self.results.values() if str(i).startswith(("OK", "Đã")))
            self.v_status.set(f"{title}: xong. Xem cột Kết quả.")
            if self.loaded_ip:
                self.read_camera()

    def apply_checked(self):
        ch = self.changes()
        ips = self.checked_ips()
        if not ch:
            messagebox.showinfo("Áp dụng", "Chưa tick 'Áp dụng' cho thông số nào.")
            return
        if not ips:
            messagebox.showinfo("Áp dụng", "Chưa chọn camera nào (bấm ô ☐ hoặc 'Chọn tất cả').")
            return
        names = ", ".join(O.PARAM_LABEL[k] for k in ch)
        if not self.app.confirm("Áp dụng thông số", f"Ghi {len(ch)} thông số ({names}) cho {len(ips)} camera?\n\n"
                                                    "Cấu hình cũ của từng camera được sao lưu trước, có nút Khôi phục."):
            return
        folder = backup_dir()
        self._batch(ips, lambda cam, info: O.apply_imaging(cam, info.get("vs_token"), ch, folder), "Áp dụng")

    def autofocus_checked(self):
        ips = self.checked_ips()
        if ips and not self.app.confirm("Auto Focus", f"Chạy Auto Focus cho {len(ips)} camera?\n\n"
                                                      "Camera ống kính cố định sẽ báo 'Không hỗ trợ'."):
            return
        self._autofocus(ips)

    def autofocus_pointed(self):
        ip = self.pointed_ip()
        self._autofocus([ip] if ip else [])

    def _autofocus(self, ips):
        folder = backup_dir()

        def fn(cam, info):
            ok, how = O.auto_focus(cam, info.get("vs_token"), folder, wait=0.5 if self.app.selftest else 3.0)
            return f"OK – Auto Focus ({how})" if ok else how
        self._batch(ips, fn, "Auto Focus")

    def restore(self):
        ips = self.checked_ips() or ([self.pointed_ip()] if self.pointed_ip() else [])
        if ips and not self.app.confirm("Khôi phục", f"Ghi lại cấu hình hình ảnh đã sao lưu gần nhất cho {len(ips)} camera?"):
            return
        folder = backup_dir()
        self._batch(ips, lambda cam, info: O.restore_imaging(cam, info.get("vs_token"), folder), "Khôi phục")

    def restore_original(self):
        """Ghi lại bản sao lưu ĐẦU TIÊN của từng camera = cấu hình trước lần chỉnh đầu tiên bằng app."""
        ips = self.checked_ips() or ([self.pointed_ip()] if self.pointed_ip() else [])
        folder = backup_dir()
        if not ips:
            return self.v_status.set("Chọn camera trước.")
        if not self.app.confirm("Phục hồi bản gốc", f"Ghi lại cấu hình hình ảnh GỐC (trước lần chỉnh đầu tiên bằng app) "
                                                    f"cho {len(ips)} camera?"):
            return

        def fn(cam, info):
            p = O.original_backup(cam.ip, folder)
            if not p:
                raise O.OnvifError("Chưa có bản sao lưu nào (chưa chỉnh bằng app)")
            return O.restore_imaging(cam, info.get("vs_token"), folder, p).replace("Đã khôi phục", "Đã phục hồi bản gốc")
        self._batch(ips, fn, "Phục hồi bản gốc")

    def pick_backup(self):
        from qc_tabs_more import backup_picker
        ip = self.pointed_ip()
        if not ip:
            return self.v_status.set("Chọn một camera trong danh sách trước.")
        folder = backup_dir()

        def picked(path):
            self._batch([ip], lambda cam, info: O.restore_imaging(cam, info.get("vs_token"), folder, path),
                        "Ghi lại bản sao lưu")
        return backup_picker(self.app, ip, picked)

    def export(self, path=None):
        ips = self.checked_ips() or [r["IP"] for r in self.table.visible()]
        if not ips:
            return
        if path is None:
            path = filedialog.asksaveasfilename(defaultextension=".xlsx", filetypes=[("Excel", "*.xlsx")],
                                                initialfile="ThongSoHinhAnh_" + dt.datetime.now().strftime("%Y%m%d_%H%M") + ".xlsx")
            if not path:
                return
        self.v_status.set(f"Đang đọc thông số {len(ips)} camera để xuất Excel…")

        def work():
            rows = []
            with ThreadPoolExecutor(max_workers=8) as ex:
                def one(ip):
                    info = self.app.store.get(ip) or {}
                    r = {"IP": ip, "Hãng": info.get("maker", ""), "Model": info.get("model", "")}
                    try:
                        s = O.Camera.from_info(info).imaging_settings(info.get("vs_token") or "")
                        r.update({O.PARAM_LABEL[k]: v for k, v in s.items() if k in O.PARAM_LABEL})
                        r["Ghi chú"] = ""
                    except Exception as e:
                        r["Ghi chú"] = str(e)
                    return r
                rows = list(ex.map(one, ips))
            cols = ["STT", "IP", "Hãng", "Model"] + [lbl for _, lbl, _ in O.PARAMS] + ["Ghi chú"]
            write_xlsx(path, rows, cols, "Thông số hình ảnh")
            return path

        def done(p):
            self.v_status.set("Đã lưu: " + p)
            if not self.app.selftest:
                try:
                    os.startfile(p)
                except Exception:
                    pass
        self.app.worker.submit(work, done=done, error=lambda e: self.v_status.set(f"Lỗi xuất Excel: {e}"))

    # --- focus / zoom giữ nút ---
    def _hold_button(self, parent, text, start, zoom=False):
        b = ttk.Button(parent, text=text, width=8)
        b.bind("<ButtonPress-1>", lambda e: start())
        b.bind("<ButtonRelease-1>", lambda e: self.stop_motion(zoom))
        return b

    def _cam_vs(self):
        ip = self.pointed_ip()
        if not ip:
            self.v_status.set("Chọn một camera trước.")
            return None, None, None
        info = self.app.store.get(ip) or {}
        return O.Camera.from_info(info), info, ip

    def focus(self, direction):
        cam, info, ip = self._cam_vs()
        if cam:
            self._motion = ("focus", cam, info)
            self.app.worker.submit(cam.focus_continuous, info.get("vs_token") or "", 0.5 * direction,
                                   serial=True, error=lambda e: self.v_status.set(f"{ip}: Focus – {e}"))

    def zoom(self, direction):
        cam, info, ip = self._cam_vs()
        if not cam:
            return
        if not info.get("ptz"):
            self.v_status.set(f"{ip}: camera không có Zoom qua ONVIF PTZ")
            self._motion = None
            return
        self._motion = ("zoom", cam, info)
        self.app.worker.submit(cam.ptz_continuous, info.get("main_token"), 0, 0, 0.5 * direction,
                               serial=True, error=lambda e: self.v_status.set(f"{ip}: Zoom – {e}"))

    def stop_motion(self, zoom):
        m = getattr(self, "_motion", None)
        self._motion = None
        if not m:
            return
        kind, cam, info = m
        if kind == "focus":
            self.app.worker.submit(cam.focus_stop, info.get("vs_token") or "", serial=True,
                                   error=lambda e: None)
        else:
            self.app.worker.submit(cam.ptz_stop, info.get("main_token"), False, True, serial=True,
                                   error=lambda e: None)

    # --- ảnh chụp camera đang chọn (1 s) ---
    def _snap_tick(self):
        try:
            ip = self.pointed_ip()
            if ip and not self.snap_busy and self.app.visible(self.frame):
                self.snap_busy = True
                self.app.worker.submit(grab_snapshot, self.app.store.get(ip) or {}, 360, 203,
                                       done=self._snap_done, error=lambda e: self._snap_done(None))
        finally:
            self.app.root.after(1000, self._snap_tick)

    def _snap_done(self, img):
        self.snap_busy = False
        if img is None:
            return
        from PIL import Image, ImageTk
        self.snap_img = ImageTk.PhotoImage(Image.fromarray(img))
        self.snap.configure(image=self.snap_img, text="", width=img.shape[1], height=img.shape[0])

    def close(self):
        pass


def grab_snapshot(info, w, h):
    """Ảnh nhỏ của camera: ưu tiên Snapshot URI (HTTP), không có thì lấy khung từ luồng phụ. Trả về mảng RGB."""
    import cv2
    import numpy as np
    from qc_video import fit_into
    frame = None
    if info.get("snapshot_uri"):
        try:
            cam = O.Camera.from_info(info, timeout=3)
            status, data = cam.http_get(info["snapshot_uri"], timeout=3)
            if status == 200 and data:
                frame = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        except Exception:
            frame = None
    if frame is None and (info.get("sub_uri") or info.get("main_uri")):
        from qc_video import POOL
        url = stream_url(info, "sub")
        r = POOL.acquire(url, info.get("ip", ""))
        try:
            import time
            t0 = time.time()
            while time.time() - t0 < 4 and r.frame is None:
                time.sleep(0.1)
            frame = r.latest()[0]
        finally:
            POOL.release(url)
    if frame is None:
        return None
    return cv2.cvtColor(fit_into(frame, w, h), cv2.COLOR_BGR2RGB)


def stream_url(info, which="sub"):
    uri = info.get("sub_uri" if which == "sub" else "main_uri") or info.get("main_uri") or info.get("sub_uri") or ""
    return O.rtsp_with_auth(uri, info.get("user", ""), info.get("password", ""))


# ================================================================ TAB "XEM & ĐIỀU KHIỂN" (PTZ + MẮT CÁ)
import qc_fisheye as F  # noqa: E402

PTZ_PAD = [((-1, 1), "↖"), ((0, 1), "↑"), ((1, 1), "↗"),
           ((-1, 0), "←"), ((0, 0), "⌂"), ((1, 0), "→"),
           ((-1, -1), "↙"), ((0, -1), "↓"), ((1, -1), "↘")]
KEY_DIR = {"Left": (-1, 0), "Right": (1, 0), "Up": (0, 1), "Down": (0, -1)}


from qc_liveview import GRID_LABEL as _GL  # noqa: E402
GRID_LABELS = {**_GL, 0: "🧱 Video Wall"}


def grid_picker(parent, v_grid, on_pick, width=20):
    """Ô thả xuống chọn lưới (thay các nút 1 · 4 · 8 · 16 · 32 · 64). v_grid: IntVar, 0 = Video Wall.
    on_pick(n) khi người dùng chọn; đổi v_grid từ code thì ô tự hiện đúng nhãn."""
    v_lbl = tk.StringVar(value=GRID_LABELS.get(v_grid.get(), ""))
    cb = ttk.Combobox(parent, textvariable=v_lbl, values=list(GRID_LABELS.values()), state="readonly", width=width)
    by_label = {v: k for k, v in GRID_LABELS.items()}

    def picked(e=None):
        n = by_label.get(v_lbl.get())
        if n is not None:
            on_pick(n)
    cb.bind("<<ComboboxSelected>>", picked)

    def sync(*a):
        try:
            v_lbl.set(GRID_LABELS.get(v_grid.get(), v_lbl.get()))
        except (tk.TclError, TypeError):
            pass
    v_grid.trace_add("write", sync)
    cb.v_lbl = v_lbl
    return cb


def camera_list(parent, app, on_select, height=None, multi=False):
    """Danh sách camera gọn (IP, Model, PTZ) dùng cho tab Xem và Live view. multi: Ctrl/Shift chọn nhiều."""
    tv = ttk.Treeview(parent, columns=("model", "ptz"), show="tree headings", selectmode="extended" if multi else "browse",
                      **({"height": height} if height else {}))
    tv.heading("#0", text="IP")
    tv.heading("model", text="Model")
    tv.heading("ptz", text="PTZ")
    tv.column("#0", width=115, stretch=False)
    tv.column("model", width=110)
    tv.column("ptz", width=40, stretch=False, anchor="center")
    sb = ttk.Scrollbar(parent, orient="vertical", command=tv.yview)
    tv.configure(yscrollcommand=sb.set)
    sb.pack(side="right", fill="y")
    tv.pack(side="left", fill="both", expand=True)

    def refresh():
        sel = tv.selection()
        tv.delete(*tv.get_children())
        for c in app.store.all():
            fe = (app.fisheye.get(c["ip"]) or {}).get("enabled")
            if c.get("kind") == "source":                          # nguồn OBS / webcam / URL: hiện tên, không hiện mã dài
                tv.insert("", "end", iid=c["ip"], text="🎥 " + (c.get("model") or c["ip"]),
                          values=(c.get("maker", "") + " – nguồn video", ""))
                continue
            tv.insert("", "end", iid=c["ip"], text=c["ip"],
                      values=(c.get("model", "") + ("  (mắt cá)" if fe else ""), "có" if c.get("ptz") else ""))
        for s in sel:
            if tv.exists(s):
                tv.selection_set(s)
    tv.bind("<<TreeviewSelect>>", lambda e: on_select(tv.selection()[0]) if tv.selection() else None)
    app.store.subscribe(refresh)
    refresh()
    tv.refresh = refresh
    return tv


class ViewTab:
    def __init__(self, app):
        from qc_liveview import make_live_grid
        self.app = app
        self.ip = None
        self.moving = None
        self._key_stop = None
        self.frame = ttk.Frame(app.nb, padding=8)
        app.nb.add(self.frame, text="  Xem & điều khiển  ")
        pw = ttk.PanedWindow(self.frame, orient="horizontal")
        pw.pack(fill="both", expand=True)
        left = ttk.Frame(pw)
        pw.add(left, weight=0)
        ttk.Label(left, text="Chọn camera:").pack(anchor="w")
        lf = ttk.Frame(left)
        lf.pack(fill="both", expand=True)
        self.list = camera_list(lf, app, self.show)
        ttk.Button(left, text="＋ Thêm camera tay", command=lambda: app.add_manual()).pack(fill="x", pady=(4, 0))
        ttk.Button(left, text="🎥 Thêm nguồn video (OBS / Webcam)…", command=lambda: app.add_source()).pack(fill="x",
                                                                                                         pady=(4, 0))

        mid = ttk.Frame(pw)
        pw.add(mid, weight=1)
        self.v_title = tk.StringVar(value="Chọn camera ở danh sách bên trái")
        ttk.Label(mid, textvariable=self.v_title, font=("Segoe UI", 10, "bold")).pack(anchor="w")
        self.grid = make_live_grid(tk)(mid, app, grid=1, single=True)
        self.v_hint = tk.StringVar(value="Bấm vào hình rồi dùng phím mũi tên để quay PTZ.")
        ttk.Label(mid, textvariable=self.v_hint, foreground="#555").pack(anchor="w")
        for k in KEY_DIR:
            self.grid.label.bind(f"<KeyPress-{k}>", lambda e, k=k: self._key_press(k))
            self.grid.label.bind(f"<KeyRelease-{k}>", lambda e, k=k: self._key_release(k))

        right_outer = ttk.Frame(pw, padding=(8, 0, 0, 0))
        pw.add(right_outer, weight=0)
        from qc_tabs_more import VideoPanel
        self.rnb = ttk.Notebook(right_outer)
        self.rnb.pack(fill="both", expand=True)
        right = ttk.Frame(self.rnb, padding=4)
        self.rnb.add(right, text=" Điều khiển ")
        self.video = VideoPanel(self.rnb, app)
        self.rnb.add(self.video.frame, text=" Cài đặt video ")
        # --- PTZ ---
        self.ptz_box = ttk.LabelFrame(right, text="PTZ – giữ nút = di chuyển, nhả = dừng", padding=6)
        self.ptz_box.pack(fill="x")
        pad = ttk.Frame(self.ptz_box)
        pad.pack()
        for i, ((dx, dy), sym) in enumerate(PTZ_PAD):
            b = ttk.Button(pad, text=sym, width=4)
            b.grid(row=i // 3, column=i % 3, padx=1, pady=1, ipady=4)
            if (dx, dy) == (0, 0):
                b.configure(command=self.home)
            else:
                b.bind("<ButtonPress-1>", lambda e, d=(dx, dy): self.ptz_press(*d))
                b.bind("<ButtonRelease-1>", lambda e: self.ptz_release())
        zf = ttk.Frame(self.ptz_box)
        zf.pack(pady=(6, 0))
        for col, (txt, fn) in enumerate((("Zoom −", lambda: self.ptz_press(0, 0, -1)), ("Zoom +", lambda: self.ptz_press(0, 0, 1)))):
            b = ttk.Button(zf, text=txt, width=8)
            b.grid(row=0, column=col, padx=2)
            b.bind("<ButtonPress-1>", lambda e, f=fn: f())
            b.bind("<ButtonRelease-1>", lambda e: self.ptz_release())
        sf = ttk.Frame(self.ptz_box)
        sf.pack(fill="x", pady=(6, 0))
        ttk.Label(sf, text="Tốc độ").pack(side="left")
        self.v_speed = tk.DoubleVar(value=0.5)
        ttk.Scale(sf, from_=0.1, to=1.0, variable=self.v_speed).pack(side="left", fill="x", expand=True, padx=4)
        pf = ttk.Frame(self.ptz_box)
        pf.pack(fill="x", pady=(6, 0))
        ttk.Label(pf, text="Preset:").grid(row=0, column=0, sticky="w")
        self.presets = tk.Listbox(pf, height=5, exportselection=False)
        self.presets.grid(row=1, column=0, columnspan=3, sticky="ew")
        self.presets.bind("<Double-1>", lambda e: self.goto_preset())
        ttk.Button(pf, text="Gọi", command=self.goto_preset, width=6).grid(row=2, column=0, sticky="w", pady=2)
        ttk.Button(pf, text="⟳", command=self.load_presets, width=3).grid(row=2, column=2, sticky="e")
        self.v_preset_name = tk.StringVar()
        ttk.Entry(pf, textvariable=self.v_preset_name, width=14).grid(row=3, column=0, columnspan=2, sticky="ew")
        ttk.Button(pf, text="Lưu", command=self.save_preset, width=6).grid(row=3, column=2, sticky="e")
        pf.columnconfigure(0, weight=1)
        self.preset_list = []
        self.no_ptz = ttk.Label(right, text="Camera này không có PTZ.", foreground="#777")
        # --- focus ---
        ff = ttk.LabelFrame(right, text="Focus", padding=6)
        ff.pack(fill="x", pady=(6, 0))
        self.focus_box = ff
        ttk.Button(ff, text="◎ Auto Focus", command=self.autofocus).grid(row=0, column=0, padx=2)
        for col, (txt, d) in enumerate((("Focus −", -1), ("Focus +", 1)), start=1):
            b = ttk.Button(ff, text=txt, width=8)
            b.grid(row=0, column=col, padx=2)
            b.bind("<ButtonPress-1>", lambda e, d=d: self.focus_press(d))
            b.bind("<ButtonRelease-1>", lambda e: self.ptz_release())
        # --- mắt cá ---
        fe = ttk.LabelFrame(right, text="Mắt cá (dewarp)", padding=6)
        fe.pack(fill="x", pady=(6, 0))
        self.v_fe = tk.BooleanVar(value=False)
        ttk.Checkbutton(fe, text="Camera mắt cá", variable=self.v_fe, command=self.fe_changed).grid(
            row=0, column=0, columnspan=4, sticky="w")
        ttk.Label(fe, text="Kiểu lắp").grid(row=1, column=0, sticky="w")
        self.v_mount = tk.StringVar(value=F.MOUNTS["ceiling"])
        cb = ttk.Combobox(fe, textvariable=self.v_mount, values=list(F.MOUNTS.values()), width=8, state="readonly")
        cb.grid(row=1, column=1, columnspan=3, sticky="w", pady=2)
        cb.bind("<<ComboboxSelected>>", lambda e: self.fe_changed(mount_changed=True))
        ttk.Label(fe, text="Chế độ").grid(row=2, column=0, sticky="w")
        self.v_mode = tk.StringVar(value=F.MODE_LABEL["1P"])
        cb = ttk.Combobox(fe, textvariable=self.v_mode, values=[F.MODE_LABEL[m] for m in F.MODES], width=18,
                          state="readonly")
        cb.grid(row=2, column=1, columnspan=3, sticky="w", pady=2)
        cb.bind("<<ComboboxSelected>>", lambda e: self.fe_changed())
        ttk.Label(fe, text="Tâm X / Y / Bán kính (px)").grid(row=3, column=0, columnspan=4, sticky="w", pady=(4, 0))
        self.v_cx, self.v_cy, self.v_r = tk.StringVar(), tk.StringVar(), tk.StringVar()
        for col, v in enumerate((self.v_cx, self.v_cy, self.v_r)):
            e = ttk.Entry(fe, textvariable=v, width=6)
            e.grid(row=4, column=col, padx=1, sticky="w")
            e.bind("<Return>", lambda ev: self.circle_manual())
        ttk.Button(fe, text="Tự dò", command=self.detect, width=6).grid(row=4, column=3, padx=2)
        ttk.Label(fe, text="Kéo chuột trên vùng R = đổi hướng nhìn,\ncuộn chuột = zoom ảo.", foreground="#777",
                  justify="left").grid(row=5, column=0, columnspan=4, sticky="w", pady=(4, 0))
        self.v_status = tk.StringVar()
        ttk.Label(right, textvariable=self.v_status, foreground="#1F4E78", wraplength=250, justify="left").pack(
            fill="x", pady=(6, 0))
        init_sash(pw, 0.19)

    # --- chọn camera ---
    def show(self, ip):
        self.ip = ip
        info = self.app.store.get(ip) or {}
        self.v_title.set(f"{ip}  ·  {info.get('maker', '')} {info.get('model', '')}  ·  luồng chính {info.get('main_res', '')}")
        self.grid.assign(0, ip, "main")
        if info.get("ptz"):
            self.no_ptz.pack_forget()
            self.ptz_box.pack(fill="x", before=self.focus_box)
            self.load_presets()
        else:
            self.ptz_box.pack_forget()
            self.no_ptz.pack(anchor="w", before=self.focus_box)
        cfg = self.app.fisheye.get(ip)
        self.v_fe.set(bool(cfg and cfg.get("enabled")))
        if cfg:
            self.v_mount.set(F.MOUNTS.get(cfg.get("mount"), F.MOUNTS["ceiling"]))
            self.v_mode.set(F.MODE_LABEL.get(cfg.get("mode"), F.MODE_LABEL["1P"]))
        self.update_circle_fields()
        self.video.set_camera(ip)

    def _cam(self):
        if not self.ip:
            return None, {}
        info = self.app.store.get(self.ip) or {}
        return O.Camera.from_info(info), info

    def _err(self, what):
        return lambda e: self.v_status.set(f"{what}: {e}")

    # --- PTZ ---
    def ptz_press(self, dx, dy, dz=0):
        cam, info = self._cam()
        if not cam or not info.get("ptz"):
            return
        s = float(self.v_speed.get())
        self.moving = ("ptz", cam, info)
        self.app.worker.submit(cam.ptz_continuous, info.get("main_token"), dx * s, dy * s, dz * s, serial=True,
                               error=self._err("PTZ"))

    def focus_press(self, d):
        cam, info = self._cam()
        if not cam:
            return
        self.moving = ("focus", cam, info)
        self.app.worker.submit(cam.focus_continuous, info.get("vs_token") or "", 0.5 * d, serial=True,
                               error=self._err("Focus"))

    def ptz_release(self):
        m, self.moving = self.moving, None
        if not m:
            return
        kind, cam, info = m
        if kind == "ptz":
            self.app.worker.submit(cam.ptz_stop, info.get("main_token"), serial=True, error=self._err("PTZ Stop"))
        else:
            self.app.worker.submit(cam.focus_stop, info.get("vs_token") or "", serial=True, error=lambda e: None)

    def home(self):
        cam, info = self._cam()
        if cam and info.get("ptz"):
            self.app.worker.submit(cam.ptz_home, info.get("main_token"), serial=True, error=self._err("Home"))

    def _key_press(self, k):
        if self._key_stop:
            self.grid.label.after_cancel(self._key_stop)    # phím giữ lặp lại: không gửi lệnh mới
            self._key_stop = None
            return
        if self.moving is None:
            self.ptz_press(*KEY_DIR[k])

    def _key_release(self, k):
        self._key_stop = self.grid.label.after(80, self._key_done)

    def _key_done(self):
        self._key_stop = None
        self.ptz_release()

    def load_presets(self):
        cam, info = self._cam()
        if not cam or not info.get("ptz"):
            return
        ip = self.ip

        def done(lst):
            if ip != self.ip:
                return
            self.preset_list = lst
            self.presets.delete(0, "end")
            for p in lst:
                self.presets.insert("end", f"{p['token']}: {p['name']}")
        self.app.worker.submit(cam.ptz_presets, info.get("main_token"), done=done, error=self._err("Preset"))

    def goto_preset(self):
        cam, info = self._cam()
        sel = self.presets.curselection()
        if cam and sel:
            p = self.preset_list[sel[0]]
            self.app.worker.submit(cam.ptz_goto_preset, info.get("main_token"), p["token"], serial=True,
                                   done=lambda r: self.v_status.set(f"Đã gọi preset {p['name']}"),
                                   error=self._err("Gọi preset"))

    def save_preset(self):
        cam, info = self._cam()
        name = self.v_preset_name.get().strip()
        if not cam or not name:
            self.v_status.set("Nhập tên preset trước khi Lưu.")
            return
        # luôn tạo preset MỚI (không ghi đè preset có sẵn)
        self.app.worker.submit(cam.ptz_set_preset, info.get("main_token"), name, serial=True,
                               done=lambda t: (self.v_status.set(f"Đã lưu preset '{name}' (số {t})"), self.load_presets()),
                               error=self._err("Lưu preset"))

    def autofocus(self):
        cam, info = self._cam()
        if not cam:
            return
        self.v_status.set("Đang Auto Focus…")
        self.app.worker.submit(O.auto_focus, cam, info.get("vs_token"), backup_dir(),
                               done=lambda r: self.v_status.set(("Auto Focus OK: " if r[0] else "") + r[1]),
                               error=self._err("Auto Focus"))

    # --- mắt cá ---
    def _mount_key(self):
        return next((k for k, v in F.MOUNTS.items() if v == self.v_mount.get()), "ceiling")

    def _mode_key(self):
        return next((k for k, v in F.MODE_LABEL.items() if v == self.v_mode.get()), "1P")

    def fe_changed(self, mount_changed=False):
        if not self.ip:
            return
        cfg = self.app.fisheye.get(self.ip)
        if cfg is None or mount_changed:
            old = cfg or {}
            cfg = F.default_config(self._mount_key(), self._mode_key())
            for k in ("cx", "cy", "r"):
                cfg[k] = old.get(k)
            self.app.fisheye[self.ip] = cfg
        cfg["enabled"] = self.v_fe.get()
        cfg["mode"] = self._mode_key()
        self.app.save_fisheye()
        self.list.refresh()
        self.update_circle_fields()

    def _src_size(self):
        r = next(iter(self.grid.readers.values()), None)
        f = r.latest()[0] if r else None
        return (f.shape[1], f.shape[0], f) if f is not None else (None, None, None)

    def update_circle_fields(self):
        cfg = self.app.fisheye.get(self.ip) if self.ip else None
        w, h, _ = self._src_size()
        if cfg and w and cfg.get("cx") is not None:
            cx, cy, r = F.circle_px(cfg, w, h)
            self.v_cx.set(str(int(cx)))
            self.v_cy.set(str(int(cy)))
            self.v_r.set(str(int(r)))
        else:
            for v in (self.v_cx, self.v_cy, self.v_r):
                v.set("")

    def detect(self):
        cfg = self.app.fisheye.get(self.ip) if self.ip else None
        w, h, frame = self._src_size()
        if not cfg or frame is None:
            self.v_status.set("Bật 'Camera mắt cá' và chờ có hình rồi bấm Tự dò.")
            return
        F.set_circle(cfg, *F.detect_circle(frame), w, h)
        self.app.save_fisheye()
        self.update_circle_fields()

    def circle_manual(self):
        cfg = self.app.fisheye.get(self.ip) if self.ip else None
        w, h, _ = self._src_size()
        try:
            F.set_circle(cfg, float(self.v_cx.get()), float(self.v_cy.get()), float(self.v_r.get()), w, h)
            self.app.save_fisheye()
        except (TypeError, ValueError):
            self.v_status.set("Tâm/bán kính không hợp lệ.")

    def close(self):
        self.grid.close()


# ================================================================ TAB "LIVE VIEW"
class DetachedWindow:
    """Cửa sổ Live view tách riêng. Giữ đúng lưới/camera/zoom được giao, đặt trên màn hình chỉ định,
    F11 = toàn màn hình CHÍNH cửa sổ này trên màn hình nó đang đứng (đúng vùng rcMonitor), Esc = thoát toàn màn hình.
    Cửa sổ mở bằng F11 từ tab (from_f11): F11/Esc là đóng hẳn."""

    def __init__(self, live, grid_dict, monitor=None, rect=None, fullscreen=False, from_f11=False, layout=None,
                 main_grid=False):
        """layout: None = thuộc bố cục trong tab; tên = cửa sổ của bố cục mở thêm (main_grid: lưới chính của nó)."""
        import qc_liveview as L
        self.L = L
        self.live, self.app = live, live.app
        self.from_f11 = from_f11
        self.layout, self.main_grid = layout, main_grid
        self.full = False
        self.normal_rect = None
        self._bar_job = None
        self.top = tk.Toplevel(self.app.root)
        self.top.configure(bg="black")
        mons = L.monitors()
        if rect is None:
            mon = monitor or L.primary(mons)
            rect = L.center_rect(mon, mon["rect"][2] * 0.7, mon["rect"][3] * 0.7) if mon else [80, 80, 960, 600]
        self._set_geom(rect)
        self.normal_rect = list(rect)
        # thanh công cụ
        self.bar = ttk.Frame(self.top, padding=(4, 2))
        self.bar.pack(fill="x")
        self.v_grid = tk.IntVar(value=0 if grid_dict.get("wall") else grid_dict.get("grid", 4))
        ttk.Label(self.bar, text="Lưới:").pack(side="left")
        self.cb_grid = grid_picker(self.bar, self.v_grid, self._pick_grid, width=18)
        self.cb_grid.pack(side="left", padx=2)
        ttk.Label(self.bar, text="  Màn hình:").pack(side="left")
        self.v_mon = tk.StringVar()
        self.cb_mon = ttk.Combobox(self.bar, textvariable=self.v_mon, width=26, state="readonly",
                                   postcommand=self._fill_monitors)
        self.cb_mon.pack(side="left", padx=2)
        self.cb_mon.bind("<<ComboboxSelected>>", lambda e: self._monitor_chosen())
        ttk.Button(self.bar, text="⛶ Toàn màn hình (F11)", command=lambda: self.set_full(not self.full)).pack(
            side="left", padx=6)
        if layout:
            ttk.Button(self.bar, text="💾 Cập nhật", command=lambda: self.live.save_extra(self.layout)).pack(
                side="left", padx=(0, 6))
        ttk.Button(self.bar, text="✕ Đóng", command=self.user_close).pack(side="left")
        ttk.Label(self.bar, text="Kéo camera từ tab Live view vào ô · cuộn chuột = zoom · Esc = thoát toàn màn hình",
                  foreground="#555").pack(side="left", padx=8)
        self.grid = L.make_live_grid(tk)(self.top, self.app, grid=self.v_grid.get(), on_change=self._changed)
        self.grid.from_dict(grid_dict)
        self.top.bind("<F11>", lambda e: self.live.on_f11(self.top))
        self.top.bind("<Escape>", lambda e: self.live.on_esc(self.top))
        self.grid.label.bind("<Motion>", self._edge_motion, add="+")
        self.top.bind("<Configure>", lambda e: self._on_configure() if e.widget is self.top else None)
        self._ok_rect, self._guard_job = None, None
        self.top.protocol("WM_DELETE_WINDOW", self.user_close)
        if fullscreen:
            self.top.after(250, lambda: self.set_full(True))
        self.top.after(50, self.live.update_titles)

    # --- màn hình đang làm nguồn phát: không cho cửa sổ Live View vào ---
    def _on_configure(self):
        self.live.schedule_titles()
        if self._guard_job is None and not getattr(self, "_closed", False):
            self._guard_job = self.top.after(150, self.guard)

    def guard(self):
        """Đang ở màn hình làm nguồn phát -> đưa về chỗ hợp lệ trước đó (hoặc màn hình được phép). Trả True nếu đã dời."""
        self._guard_job = None
        if getattr(self, "_closed", False):
            return False
        blocked = self.live.blocked()
        try:
            rect = self.rect()
        except Exception:
            return False
        mons = self.L.monitors()
        new = self.L.guard_rect(rect, mons, blocked, self._ok_rect)
        if new is None:
            if not blocked or self.L.monitor_of(rect, mons) not in blocked:
                self._ok_rect = rect
            return False
        if self.full:
            self.full = False
            self.top.overrideredirect(False)
            self.bar.place_forget()
            self.bar.pack(fill="x", before=self.grid.box)
        self._set_geom(new)
        self.normal_rect = list(new)
        self._ok_rect = list(new)
        self.live.flash("⛔ Màn hình đó đang làm nguồn phát – không đặt cửa sổ Live View vào được.")
        return True

    # --- vị trí / màn hình ---
    def _set_geom(self, r):
        x, y, w, h = (int(v) for v in r)
        self.top.geometry(geom(x, y, max(w, 200), max(h, 150)))

    def rect(self):
        """Vùng cửa sổ hiện tại (pixel thật): toạ độ góc + kích thước phần trong."""
        import re
        self.top.update_idletasks()
        m = re.match(r"(\d+)x(\d+)([+-]-?\d+)([+-]-?\d+)", self.top.geometry())   # "WxH+X+Y", X/Y có thể âm
        if not m:
            return [self.top.winfo_x(), self.top.winfo_y(), self.top.winfo_width(), self.top.winfo_height()]
        w, h = int(m.group(1)), int(m.group(2))
        x = int(m.group(3).replace("+-", "-").replace("+", ""))
        y = int(m.group(4).replace("+-", "-").replace("+", ""))
        return [x, y, w, h]

    def monitor(self):
        return self.L.monitor_of_window(self.top)

    def _fill_monitors(self):
        mons = self.L.monitors()
        blocked = self.live.blocked()
        self._mons = [m for m in self.L.ordered(mons) if m["name"] not in blocked]   # bỏ màn hình đang làm nguồn
        self.cb_mon.configure(values=[self.L.monitor_label(m, mons) for m in self._mons])

    def _monitor_chosen(self):
        self._fill_monitors()
        labels = list(self.cb_mon["values"])
        if self.v_mon.get() in labels:
            self.move_to(self._mons[labels.index(self.v_mon.get())])

    def move_to(self, mon):
        """Chuyển sang màn hình `mon` (giữ toàn màn hình nếu đang bật). Màn hình đang làm nguồn phát: từ chối."""
        if mon and mon["name"] in self.live.blocked():
            self.live.flash("⛔ Màn hình đó đang làm nguồn phát – không đặt cửa sổ Live View vào được.")
            return False
        if self.full:
            self._apply_full_rect(mon)
        else:
            w, h = self.rect()[2:]
            r = self.L.center_rect(mon, w, h)
            self._set_geom(r)
            self.normal_rect = r
        self.live.update_titles()

    # --- toàn màn hình (đúng rcMonitor của màn hình đang đứng) ---
    def _apply_full_rect(self, mon):
        x, y, w, h = mon["rect"]
        self.top.update_idletasks()                 # overrideredirect vừa đổi: Windows tạo lại khung cửa sổ
        self.top.geometry(geom(x, y, w, h))
        self.top.update_idletasks()
        self.full_monitor = mon["name"]
        self.top.lift()
        self.top.focus_force()
        self.grid.label.focus_set()
        # đôi khi Windows bỏ qua geometry ngay sau overrideredirect: kiểm GetWindowRect và đặt lại (tối đa 5 lần)
        self._fix_full(list(mon["rect"]), 5)

    def _fix_full(self, target, tries):
        if not self.full or tries <= 0:
            return
        try:
            if self.L.window_rect(self.top) != target:
                x, y, w, h = target
                self.top.geometry(geom(x, y, w, h))
                self.top.after(80, lambda: self._fix_full(target, tries - 1))
        except Exception:
            pass

    def set_full(self, on):
        if on == self.full:
            return
        if on:
            mon = self.monitor()
            self.normal_rect = self.rect()
            self.bar.pack_forget()
            self.top.overrideredirect(True)
            self.full = True
            self._apply_full_rect(mon)
        else:
            self.full = False
            self.top.overrideredirect(False)
            self.bar.place_forget()
            self.bar.pack(fill="x", before=self.grid.box)
            if self.normal_rect:
                self._set_geom(self.normal_rect)
            self.top.focus_force()
        self.live.update_titles()

    def _edge_motion(self, e):
        """Toàn màn hình: đưa chuột lên mép trên 1 giây thì hiện thanh công cụ, rời xa thì ẩn."""
        if not self.full:
            return
        if e.y <= 3:
            if not self._bar_job:
                self._bar_job = self.top.after(1000, self._show_bar)
        else:
            if self._bar_job:
                self.top.after_cancel(self._bar_job)
                self._bar_job = None
            if e.y > 60 and self.bar.winfo_ismapped():
                self.bar.place_forget()

    def _show_bar(self):
        self._bar_job = None
        if self.full:
            self.bar.place(x=0, y=0, relwidth=1)
            self.bar.lift()

    # --- dữ liệu ---
    def _changed(self):
        if getattr(self, "_closed", False):
            return
        self.v_grid.set(0 if self.grid.wall is not None else self.grid.grid)
        self.live.mark_dirty(self.layout)

    def _pick_grid(self, n):
        if n == 0:
            if self.grid.wall is None:
                self.grid.set_wall(self.L.grid_to_wall(self.grid.grid))
        else:
            self.grid.set_grid(n)

    def to_dict(self):
        mon = self.monitor()
        rect = self.normal_rect if self.full and self.normal_rect else self.rect()
        d = self.grid.to_dict()
        d.update(monitor=mon["name"] if mon else "", rect=list(rect), fullscreen=self.full)
        if mon:
            d["rel"] = self.L.rel_rect(rect, mon)
        return d

    def user_close(self):
        """Người dùng bấm đóng: cửa sổ cuối của bố cục mở thêm mà có thay đổi chưa lưu thì hỏi trước."""
        if self.layout and len(self.live.extra_windows(self.layout)) == 1:
            return self.live.close_extra(self.layout, ask=True)
        self.close()

    def close(self):
        if getattr(self, "_closed", False):
            return
        self._closed = True
        self.grid.close()                    # trả ống kính đã zoom quang (trừ khi tick "Giữ zoom quang")
        if self in self.live.windows:
            self.live.windows.remove(self)
        if self.layout and not self.live.extra_windows(self.layout):
            self.live.extra_dirty.discard(self.layout)
        try:
            self.top.destroy()
        except Exception:
            pass
        # Bỏ biến Tk ngay trên luồng chính: nếu để bộ gom rác dọn sau, nó có thể chạy trên luồng zoom quang
        # và Tk báo "main thread is not in main loop".
        self.v_grid = self.v_mon = None
        self.live.update_titles()


class LiveTab:
    def __init__(self, app):
        import qc_liveview as L
        self.L = L
        self.app = app
        self.windows = []
        self.layout_name = app.cfg.get("last_layout", "") or ""
        self.dirty = False
        self.extra_dirty = set()             # bố cục mở thêm (cửa sổ riêng) có thay đổi chưa lưu
        self._suspend = 0
        self._title_job = None
        self.frame = ttk.Frame(app.nb, padding=8)
        app.nb.add(self.frame, text="  Live view  ")
        bar = ttk.Frame(self.frame)
        bar.pack(fill="x", pady=(0, 4))
        ttk.Label(bar, text="Lưới:").pack(side="left")
        self.v_grid = tk.IntVar(value=4)
        self.cb_grid = grid_picker(bar, self.v_grid, lambda n: self.enter_wall() if n == 0 else self.set_grid(n))
        self.cb_grid.pack(side="left", padx=4)
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=8)
        ttk.Label(bar, text="Bố cục:").pack(side="left")
        self.v_layout = tk.StringVar(value=self.layout_name)
        self.cb_layout = ttk.Combobox(bar, textvariable=self.v_layout, width=16, state="readonly")
        self.cb_layout.pack(side="left", padx=4)
        self.cb_layout.bind("<<ComboboxSelected>>", lambda e: self.pick_layout(self.v_layout.get()))
        self.v_dirty = tk.StringVar()
        ttk.Label(bar, textvariable=self.v_dirty, foreground="#C62828", width=2).pack(side="left")
        self.b_save = ttk.Button(bar, text="Lưu", command=self.save_layout)
        self.b_save.pack(side="left")
        ttk.Button(bar, text="Lưu thành…", command=self.save_layout_as).pack(side="left", padx=2)
        ttk.Button(bar, text="Xoá", command=self.delete_layout, width=5).pack(side="left")
        # nhiều bố cục cùng lúc: 1 bố cục trong tab, các bố cục khác ở cửa sổ riêng
        self.v_multi = tk.BooleanVar(value=bool(app.cfg.get("multi_layout", True)))
        self.b_open = ttk.Menubutton(bar, text="Đang mở")
        self.b_open.pack(side="left", padx=(4, 0))
        self.open_menu = tk.Menu(self.b_open, tearoff=0, postcommand=self._fill_open_menu)
        self.b_open["menu"] = self.open_menu
        ttk.Separator(bar, orient="vertical").pack(side="left", fill="y", padx=8)
        ttk.Button(bar, text="⧉ Tách cửa sổ", command=lambda: self.detach_current()).pack(side="left")
        mb = ttk.Menubutton(bar, text="▾", width=2)
        mb.pack(side="left")
        self.menu = tk.Menu(mb, tearoff=0, postcommand=self._fill_menu)
        mb["menu"] = self.menu
        ttk.Button(bar, text="⛶ Toàn màn hình (F11)", command=self.open_f11).pack(side="left", padx=4)
        ttk.Checkbutton(bar, text="Giữ zoom quang khi thoát", variable=app.v_keep_optical).pack(side="left", padx=4)
        self.v_cam_info = tk.BooleanVar(value=bool(app.cfg.get("live_info", False)))
        ttk.Checkbutton(bar, text="ℹ Thông tin camera", variable=self.v_cam_info,
                        command=self._toggle_info).pack(side="left", padx=(8, 0))
        self.v_health = tk.BooleanVar(value=bool(app.cfg.get("live_health", True)))
        ttk.Checkbutton(bar, text="📊 Sức khoẻ máy", variable=self.v_health,
                        command=self._toggle_health).pack(side="left", padx=4)
        app.live_show_info = self.v_cam_info.get()
        # thanh sức khoẻ: CPU, RAM, app, ổ đĩa, tổng luồng / tốc độ / cảnh báo
        import qc_health
        self.health = qc_health.Monitor()
        self.health_bar = tk.Frame(self.frame, bg="#F3F5F7", padx=6, pady=3)
        self.health_lbls = []
        self.v_info = tk.StringVar()
        ttk.Label(bar, textvariable=self.v_info, foreground="#555").pack(side="right")
        self.v_saved = tk.StringVar()

        # thanh Video Wall (chỉ hiện khi đang ở chế độ Wall)
        self.wall_bar = ttk.Frame(self.frame)
        wb = ttk.Frame(self.wall_bar)                     # hàng 1: mẫu + lưới tuỳ chọn
        wb.pack(fill="x")
        ttk.Label(wb, text="🧱 Video Wall – mẫu:").pack(side="left")
        self.v_wall_preset = tk.StringVar(value="")
        cbp = ttk.Combobox(wb, textvariable=self.v_wall_preset, values=list(L.WALL_PRESETS), state="readonly", width=30,
                           height=30)
        cbp.pack(side="left", padx=4)
        cbp.bind("<<ComboboxSelected>>", lambda e: self.wall_preset(self.v_wall_preset.get()))
        self.cb_wall_preset = cbp
        ttk.Label(wb, text="hoặc lưới").pack(side="left", padx=(4, 2))
        self.v_wall_cols, self.v_wall_rows = tk.StringVar(value="6"), tk.StringVar(value="6")
        ttk.Spinbox(wb, from_=1, to=L.WALL_CUSTOM_MAX, textvariable=self.v_wall_cols, width=3).pack(side="left")
        ttk.Label(wb, text="×").pack(side="left")
        ttk.Spinbox(wb, from_=1, to=L.WALL_CUSTOM_MAX, textvariable=self.v_wall_rows, width=3).pack(side="left")
        ttk.Button(wb, text="Tạo", width=5, command=self.wall_custom).pack(side="left", padx=(2, 4))
        wb = ttk.Frame(self.wall_bar)                     # hàng 2: sửa bố cục + thao tác ô
        wb.pack(fill="x", pady=(2, 0))
        self.v_wall_edit = tk.BooleanVar(value=True)
        ttk.Checkbutton(wb, text="✏ Sửa bố cục (kéo giữa ô = di chuyển, kéo cạnh / góc = đổi cỡ)",
                        variable=self.v_wall_edit, command=self._wall_opts).pack(side="left", padx=(8, 0))
        self.v_wall_snap = tk.BooleanVar(value=True)
        self.v_wall_stick = tk.BooleanVar(value=True)
        ttk.Checkbutton(wb, text="Dính cạnh", variable=self.v_wall_stick, command=self._wall_opts).pack(side="left", padx=(8, 0))
        ttk.Checkbutton(wb, text="Bắt dính lưới", variable=self.v_wall_snap, command=self._wall_opts).pack(side="left", padx=8)
        ttk.Button(wb, text="＋ Thêm ô PIP", command=self.wall_add).pack(side="left")
        ttk.Button(wb, text="⬆ Ô chọn lên trên", command=lambda: self._wall_sel_do("front")).pack(side="left", padx=(4, 0))
        ttk.Button(wb, text="✕ Xoá ô chọn", command=lambda: self._wall_sel_do("remove")).pack(side="left", padx=4)
        ttk.Label(wb, text="Chuột phải ô: lên trên / xuống dưới / phóng hết khung / nhân đôi / xoá",
                  foreground="#555").pack(side="left", padx=8)

        pw = ttk.PanedWindow(self.frame, orient="horizontal")
        pw.pack(fill="both", expand=True)
        self.pw = pw
        left = ttk.Frame(pw)
        pw.add(left, weight=0)
        ttk.Label(left, textvariable=self.v_saved, foreground="#1E7B34", wraplength=250, justify="left",
                  font=("Segoe UI", 9, "bold")).pack(anchor="w", side="bottom", pady=(2, 0))
        ttk.Label(left, text="Ctrl / Shift + bấm = chọn nhiều camera.\nChuột phải ô trống = 📌 giữ chỗ (để chờ).",
                  foreground="#555", justify="left").pack(anchor="w", side="bottom", pady=(2, 0))
        ttk.Button(left, text="➕ Đưa camera đã chọn vào ô trống", command=self.add_selected).pack(fill="x", side="bottom",
                                                                                                pady=(4, 0))
        ttk.Label(left, text="Kéo camera thả vào ô\n(nhấp đúp = đưa vào ô trống):", justify="left").pack(anchor="w")
        lf = ttk.Frame(left)
        lf.pack(fill="both", expand=True)
        self.list = camera_list(lf, app, lambda ip: None, multi=True)
        self.list.bind("<ButtonPress-1>", self._drag_start, add="+")
        self.list.bind("<B1-Motion>", self._drag_move, add="+")
        self.list.bind("<ButtonRelease-1>", self._drag_end, add="+")
        self.list.bind("<Double-1>", self._list_double, add="+")
        ttk.Button(left, text="＋ Thêm camera tay", command=lambda: app.add_manual()).pack(fill="x", pady=(4, 0))
        ttk.Button(left, text="🎥 Thêm nguồn video (OBS / Webcam)…", command=lambda: app.add_source()).pack(fill="x",
                                                                                                         pady=(4, 0))
        self.list.bind("<Button-3>", self._list_menu, add="+")
        right = ttk.Frame(pw)
        pw.add(right, weight=1)
        self.grid = L.make_live_grid(tk)(right, app, grid=4, on_change=self._grid_changed)
        # F11/Esc: chỉ của cửa sổ chính (KHÔNG bind_all – cửa sổ tách tự bắt phím của nó)
        app.root.bind("<F11>", lambda e: self.on_f11(app.root) if app.visible(self.frame) else None)
        app.root.bind("<Escape>", lambda e: self.on_esc(app.root) if app.visible(self.frame) else None)
        init_sash(pw, 0.2)
        if self.v_health.get():
            self._pack_health()
        self._drag = None
        self.refresh_layouts()
        state = app.cfg.get("last_state")
        if state:
            app.root.after(400, lambda: self._restore_state(state))
        else:
            self.update_titles()
        self._info_tick()

    # --- tên bố cục, dấu *, tiêu đề cửa sổ ---
    def mark_dirty(self, layout=None):
        """layout: tên bố cục mở thêm có thay đổi; None = bố cục trong tab."""
        if self._suspend:
            return
        if layout:
            self.extra_dirty.add(layout)
        elif not self.dirty:
            self.dirty = True
        self.update_titles()

    def schedule_titles(self):
        if self._title_job is None:
            self._title_job = self.app.root.after(300, self.update_titles)

    def update_titles(self):
        self._title_job = None
        L = self.L
        self.v_dirty.set("*" if self.dirty else "")
        self.v_layout.set(self.layout_name)
        self.b_save.configure(text="💾 Cập nhật" if self.layout_name in self.layouts() else "Lưu")
        n = len(self.open_extras())
        self.b_open.configure(text=f"Đang mở ({n + 1})" if n else "Đang mở")
        mons = L.monitors()
        for w in list(self.windows):
            try:
                mon = w.monitor()
                name, dirty = (w.layout, w.layout in self.extra_dirty) if w.layout else (self.layout_name, self.dirty)
                w.top.title(L.window_title(name, dirty, L.monitor_no(mon["name"], mons) if mon else 1,
                                           w.grid.grid_label(), w.from_f11))
                if mon:
                    w.v_mon.set(L.monitor_label(mon, mons))
            except Exception:
                pass

    # --- F11 / Esc ---
    def on_f11(self, top):
        action, w = self.L.f11_target(top, self.app.root, self.windows)
        if action == "open_f11":
            self.open_f11()
        elif action == "close":
            w.close()
        elif action == "toggle":
            w.set_full(not w.full)
        return "break"

    def on_esc(self, top):
        action, w = self.L.esc_target(top, self.app.root, self.windows)
        if action == "close":
            w.close()
        elif action == "exit_full":
            w.set_full(False)
        return "break"

    def open_f11(self):
        """F11 ở tab: cửa sổ toàn màn hình mang đúng lưới + camera + tên bố cục, trên màn hình đang chứa cửa sổ chính.
        Đã có cửa sổ F11 thì không mở thêm."""
        cur = next((w for w in self.windows if w.from_f11), None)
        if cur:
            return cur
        mon = self.L.monitor_of_window(self.app.root)
        blocked = self.blocked()
        if mon and mon["name"] in blocked:                 # cửa sổ chính đang ở màn hình làm nguồn: F11 sang màn khác
            mon = self.L.choose_monitor(self.L.monitors(), set(), blocked)
            if mon is None:
                self.flash("⛔ Mọi màn hình đều đang làm nguồn phát – không mở toàn màn hình được.")
                return None
        w = DetachedWindow(self, self.L.copy_grid(self.grid.to_dict()), monitor=mon, fullscreen=True, from_f11=True)
        self.windows.append(w)
        self.update_titles()
        return w

    # --- kéo thả ---
    def _drag_start(self, e):
        item = self.list.identify_row(e.y)
        self._drag = item or None

    def _drag_move(self, e):
        if self._drag:
            self.list.configure(cursor="hand2")

    def grid_at(self, x_root, y_root):
        """Lưới dưới con trỏ (toạ độ toàn desktop, mọi cửa sổ, mọi màn hình)."""
        w = self.app.root.winfo_containing(x_root, y_root)
        while w is not None:
            g = getattr(w, "_live_grid", None)
            if g is not None:
                return g
            w = getattr(w, "master", None)
        return None

    def _drag_end(self, e):
        self.list.configure(cursor="")
        ip, self._drag = self._drag, None
        if not ip:
            return
        g = self.grid_at(e.x_root, e.y_root)
        if g is None or g.single:
            return
        idx = g.index_at(e.x_root - g.label.winfo_rootx(), e.y_root - g.label.winfo_rooty())
        if idx is not None:
            g.assign(idx, ip)

    def _list_double(self, e):
        item = self.list.identify_row(e.y)
        if item:
            sel = list(self.list.selection())
            self.add_cameras(sel if item in sel and len(sel) > 1 else [item])
            return "break"

    def _list_menu(self, e):
        item = self.list.identify_row(e.y)
        if not item:
            return
        m = tk.Menu(self.list, tearoff=0)
        m.add_command(label="➕ Đưa vào ô trống", command=lambda: self.add_cameras([item]))
        m.add_separator()
        m.add_command(label=f"✕ Xoá {item} khỏi danh sách", command=lambda: self.app.confirm(
            "Xoá", f"Xoá {item} khỏi danh sách camera dùng chung?") and self.app.remove_cameras([item]))
        m.tk_popup(e.x_root, e.y_root)

    def add_selected(self):
        sel = list(self.list.selection())
        if not sel:
            return self.flash("Chọn camera ở danh sách trước (Ctrl / Shift để chọn nhiều).")
        return self.add_cameras(sel)

    def add_cameras(self, ips):
        """Đưa lần lượt các camera vào ô trống (bỏ qua ô giữ chỗ); hết ô thì tăng lưới / thêm ô Wall. Trả [(ip, ô)]."""
        out = []
        for ip in ips:
            idx = self.grid.first_empty()
            if idx is None and self.grid.wall is not None:
                idx = self.grid.wall_add()
            if idx is None:
                n = next((g for g in (4, 9, 16, 25, 36, 64) if g > self.grid.grid), None)
                if n is None:
                    self.flash(f"Hết ô trống (64 ô) – còn {len(ips) - len(out)} camera chưa đưa vào.")
                    break
                self.set_grid(n)
                idx = self.grid.first_empty()
                if idx is None:
                    continue
            self.grid.assign(idx, ip)
            out.append((ip, idx))
        if len(ips) > 1 and out:
            self.flash(f"Đã đưa {len(out)} camera vào ô trống" + (f" (bỏ qua {len(self.grid.holds)} ô giữ chỗ)"
                                                                  if self.grid.holds else "") + ".")
        return out

    def flash(self, msg, ms=5000):
        self.v_saved.set(msg)
        job = getattr(self, "_flash_job", None)
        if job:
            self.app.root.after_cancel(job)
        self._flash_job = self.app.root.after(ms, lambda: self.v_saved.set(""))

    # --- lưới ---
    def set_grid(self, n):
        self.v_grid.set(n)
        self.grid.set_grid(n)

    def _grid_changed(self):
        wall = self.grid.wall is not None
        self.v_grid.set(0 if wall else self.grid.grid)
        if wall and not self.wall_bar.winfo_ismapped():
            self.wall_bar.pack(fill="x", pady=(0, 4), before=self.pw)
            self._wall_opts()
        elif not wall and self.wall_bar.winfo_ismapped():
            self.wall_bar.pack_forget()
        self.mark_dirty()

    # --- Video Wall ---
    def enter_wall(self):
        """Chuyển sang Video Wall: ô đặt đúng như lưới đang xem, camera giữ nguyên."""
        if self.grid.wall is None:
            self.grid.set_wall(self.L.grid_to_wall(self.grid.grid))
        self.v_grid.set(0)

    def wall_preset(self, name):
        self.grid.set_wall(self.L.wall_preset(name))

    def wall_custom(self, cols=None, rows=None):
        """Lưới Video Wall tuỳ chọn cột × hàng (giữ camera đang có theo thứ tự ô)."""
        try:
            c = int(cols if cols is not None else self.v_wall_cols.get())
            r = int(rows if rows is not None else self.v_wall_rows.get())
        except ValueError:
            return self.flash("Số cột / hàng phải là số 1–8.")
        self.grid.set_wall(self.L.wall_grid(c, r))
        self.flash(f"Video Wall lưới {min(max(c, 1), 8)}×{min(max(r, 1), 8)} = {len(self.grid.wall)} ô.")

    def wall_add(self):
        if self.grid.wall is None:
            self.enter_wall()
        return self.grid.wall_add()

    def _wall_opts(self):
        self.grid.wall_edit = self.v_wall_edit.get()
        self.grid.wall_snap = self.v_wall_snap.get()
        self.grid.wall_stick = self.v_wall_stick.get()
        if not self.grid.wall_edit:
            self.grid.wall_sel = None
            self.grid.label.configure(cursor="")

    def _wall_sel_do(self, what):
        i = self.grid.wall_sel
        if self.grid.wall is None or i is None:
            return
        if what == "front":
            self.grid.wall_stack(i, True)
        elif what == "remove":
            self.grid.wall_remove(i)

    def _toggle_info(self):
        from qc_store import save_settings
        self.app.live_show_info = self.v_cam_info.get()
        save_settings({"live_info": self.app.live_show_info})

    def _toggle_health(self):
        from qc_store import save_settings
        if self.v_health.get():
            self._pack_health()
            self.update_health()
        else:
            self.health_bar.pack_forget()
        save_settings({"live_health": self.v_health.get()})

    def _flow_health(self, n):
        """Thanh tình trạng máy chỉ 1 dòng: mục nào không đủ chỗ thì cắt '…', các mục sau đó ẩn."""
        import tkinter.font as tkfont
        import qc_liveview as L
        width = max(self.health_bar.winfo_width(), self.frame.winfo_width()) - 16
        f = tkfont.Font(font=("Segoe UI", 9, "bold"))
        x = 0
        for lb in self.health_lbls:
            lb.pack_forget()
        for lb in self.health_lbls[:n]:
            txt = lb.cget("text")
            room = width - x - 14
            if width > 50 and f.measure(txt) > room:
                txt = L.fit_text(txt, room, f.measure)
                if not txt:
                    break
                lb.configure(text=txt)
            lb.pack(side="left", padx=(0, 14))
            x += f.measure(txt) + 14
            if width > 50 and x >= width:
                break

    def _pack_health(self):
        """Thanh tình trạng máy nằm dưới cùng tab (xếp trước mọi phần khác để không bị che khi cửa sổ nhỏ)."""
        others = [w for w in self.frame.pack_slaves() if w is not self.health_bar]
        kw = {"before": others[0]} if others else {}
        self.health_bar.pack(side="bottom", fill="x", pady=(4, 0), **kw)

    def stream_totals(self):
        """(số luồng, tổng kbps, số luồng có cảnh báo, [(tên, cảnh báo)])."""
        import qc_health as H
        from qc_video import POOL
        n, kb, bad = 0, 0.0, []
        for url in list(POOL.active()):                  # active(): {url: số ô đang dùng}
            r = POOL.get(url)
            if r is None:
                continue
            name = getattr(r, "label", "") or ""
            st = r.stats()
            n += 1
            kb += st.get("kbps") or 0
            w = H.stream_warnings(st)
            if w:
                info = self.app.store.get(name) or {}
                bad.append(((info.get("model") if info.get("kind") == "source" else None) or name or url[-24:], w[0]))
        return n, kb, len(bad), bad

    def update_health(self):
        """Cập nhật thanh sức khoẻ (gọi mỗi giây khi đang hiện)."""
        import qc_health as H
        parts = H.summary_parts(self.health.sample())
        n, kb, nbad, bad = self.stream_totals()
        parts.append((f"{n} luồng · tổng {H.fmt_rate(kb)}", "ok"))
        if nbad:
            parts.append((f"⚠ {nbad} luồng có cảnh báo: " + "; ".join(f"{a} – {b}" for a, b in bad[:3])
                          + (" …" if nbad > 3 else ""), "crit"))
        color = {"ok": "#1E7B34", "warn": "#B9770E", "crit": "#C0392B", "?": "#555"}
        while len(self.health_lbls) < len(parts):
            lb = tk.Label(self.health_bar, bg="#F3F5F7", font=("Segoe UI", 9, "bold"))
            self.health_lbls.append(lb)
        for i, lb in enumerate(self.health_lbls):
            if i < len(parts):
                lb.configure(text=parts[i][0], fg=color.get(parts[i][1], "#333"))
            else:
                lb.configure(text="")
        self._flow_health(len(parts))
        self.health_parts = parts
        return parts

    def _info_tick(self):
        try:
            if self.blocked():
                for w in list(self.windows):
                    w.guard()
        except Exception:
            pass
        try:
            if self.v_health.get() and self.app.visible(self.frame):
                self.update_health()
        except Exception:
            pass
        try:
            from qc_video import POOL
            POOL.sweep()                         # dừng hẳn các luồng không ô nào dùng nữa
            n = len(POOL.active())
            warn = next((c.warn for c in self.app.optical.values() if c.warn), "")
            self.v_info.set(f"{n} luồng đang giải mã" + (f", {len(self.windows)} cửa sổ tách" if self.windows else "")
                            + (f" · ⚠ {warn}" if warn else ""))
        finally:
            self.app.root.after(1000, self._info_tick)

    # --- cửa sổ tách / nhiều màn hình ---
    def blocked(self):
        """Màn hình đang làm nguồn phát (nguồn 'Màn hình máy tính') – cửa sổ Live View không được vào."""
        import qc_sources
        return qc_sources.blocked_monitors(self.app.store.all())

    def used_monitors(self):
        used = set()
        m = self.L.monitor_of_window(self.app.root)
        if m:
            used.add(m["name"])
        for w in self.windows:
            mw = w.monitor()
            if mw:
                used.add(mw["name"])
        return used

    def _new_window(self, grid_dict, mon=None, full=False, rect=None):
        blocked = self.blocked()
        if mon is not None and mon["name"] in blocked:
            self.flash("⛔ Màn hình đó đang làm nguồn phát – chọn màn hình khác cho Live View.")
            return None
        if mon is None and rect is None:
            mon = self.L.choose_monitor(self.L.monitors(), self.used_monitors(), blocked)
            if mon is None and blocked:
                self.flash("⛔ Mọi màn hình còn lại đều đang làm nguồn phát – không mở được cửa sổ Live View.")
                return None
        w = DetachedWindow(self, grid_dict, monitor=mon, rect=rect, fullscreen=full)
        self.windows.append(w)
        self.mark_dirty()
        return w

    def detach_current(self, mon=None, full=False):
        """Tách lưới hiện tại: cửa sổ mới GIỐNG HỆT lưới đang chọn (số ô, camera, luồng, mắt cá, zoom)."""
        return self._new_window(self.L.copy_grid(self.grid.to_dict()), mon, full)

    def detach_empty(self, n):
        return self._new_window({"grid": n, "cells": []})

    def spread_all(self):
        """Mỗi màn hình phụ một cửa sổ toàn màn hình (lưới đã lưu cho màn hình đó, không có thì chép lưới chính)."""
        mons = self.L.monitors()
        saved = {}
        lay = self.layouts().get(self.layout_name) if self.layout_name else None
        for w in self.L.normalize_layout(lay or self.current_layout())["windows"]:
            if not w.get("embedded") and w.get("monitor"):
                saved.setdefault(w["monitor"], w)
        out = []
        blocked = self.blocked()
        for m in self.L.ordered(mons):
            if m["primary"] or m["name"] in blocked:      # màn hình đang làm nguồn phát: bỏ qua
                continue
            existing = next((w for w in self.windows if (w.monitor() or {}).get("name") == m["name"]), None)
            if existing:
                existing.move_to(m)
                existing.set_full(True)
                out.append(existing)
                continue
            src = saved.get(m["name"]) or self.grid.to_dict()
            nw = self._new_window(self.L.copy_grid(src), m, full=True)
            if nw:
                out.append(nw)
        if not out:
            self.app.set_status("Chỉ có 1 màn hình – không có màn hình phụ để trải ra.")
        return out

    def _fill_menu(self):
        L = self.L
        m = self.menu
        m.delete(0, "end")
        m.add_command(label="Tách lưới hiện tại", command=lambda: self.detach_current())
        em = tk.Menu(m, tearoff=0)
        for n in L.GRIDS:
            em.add_command(label=L.GRID_LABEL[n], command=lambda n=n: self.detach_empty(n))
        m.add_cascade(label="Cửa sổ trống", menu=em)
        mons = L.monitors()
        sm = tk.Menu(m, tearoff=0)
        for mon in L.ordered(mons):
            if mon["name"] in self.blocked():
                sm.add_command(label=L.monitor_label(mon, mons) + "  – đang làm nguồn phát", state="disabled")
            else:
                sm.add_command(label=L.monitor_label(mon, mons), command=lambda mon=mon: self.detach_current(mon, True))
        m.add_cascade(label="Sang màn hình (toàn màn hình)", menu=sm)
        m.add_command(label="Trải ra tất cả màn hình", command=self.spread_all)

    # --- bố cục ---
    def layouts(self):
        from qc_store import load_settings
        return load_settings().get("layouts") or {}

    def refresh_layouts(self):
        self.cb_layout.configure(values=sorted(self.layouts()))

    def current_layout(self):
        main = dict(self.grid.to_dict(), embedded=True)
        old = self._stored_main(self.layout_name)
        if old.get("win"):                                  # giữ chỗ đặt cửa sổ đã nhớ khi bố cục này mở riêng
            main["win"] = old["win"]
        wins = [main] + [w.to_dict() for w in list(self.windows) if not w.from_f11 and not w.layout]
        return {"name": self.layout_name, "windows": wins}

    def _stored_main(self, name):
        """Lưới chính (phần nằm trong tab) của bố cục đã lưu; {} nếu chưa lưu."""
        d = self.layouts().get(name) if name else None
        return next((w for w in (d or {}).get("windows", []) if w.get("embedded")), {})

    # --- mở nhiều bố cục cùng lúc ---
    def extra_windows(self, name):
        return [w for w in self.windows if w.layout == name]

    def open_extras(self):
        """Tên các bố cục đang mở thêm ở cửa sổ riêng (theo thứ tự mở)."""
        return list(dict.fromkeys(w.layout for w in self.windows if w.layout))

    def tab_empty(self):
        return not self.layout_name and not any(self.grid.cells) and not any(not w.layout for w in self.windows)

    def pick_layout(self, name):
        """Chọn ở ô Bố cục. "Mở nhiều" (mặc định): bố cục đang mở giữ nguyên, bố cục mới mở cửa sổ riêng;
        tắt: thay bố cục trong tab như trước."""
        if self.v_multi.get() and not self.tab_empty() and name != self.layout_name:
            self.open_extra(name)
            self.v_layout.set(self.layout_name)             # ô Bố cục luôn là tên bố cục trong tab
        else:
            self.load_layout(name)

    def _place(self, w):
        """Vị trí mở lại một cửa sổ đã lưu -> (rect, đúng màn hình đã lưu?)."""
        mons = self.L.monitors()
        rect, same = self.L.place_rect(w.get("rect"), w.get("monitor", ""), mons, w.get("rel"))
        moved = self.L.guard_rect(rect, mons, self.blocked())
        return (moved, False) if moved else (rect, same)    # màn hình đã lưu đang làm nguồn phát -> màn hình khác

    def open_extra(self, name, d=None, dirty=False):
        """Mở bố cục `name` ở cửa sổ riêng, không đụng tới các bố cục đang mở. Đang mở rồi thì đưa lên trên."""
        if name == self.layout_name:
            self.flash(f"Bố cục '{name}' đang mở trong tab này.")
            return []
        cur = self.extra_windows(name)
        if cur:
            for w in cur:
                w.top.deiconify()
                w.top.lift()
            cur[0].top.focus_force()
            return cur
        d = d or self.layouts().get(name)
        if not d:
            return []
        L, out = self.L, []
        self._suspend += 1
        try:
            for w in L.normalize_layout(d)["windows"]:
                main = bool(w.get("embedded"))
                if main and not (any(w["cells"]) or w.get("wall") or w.get("holds")) and len(d["windows"]) > 1:
                    continue                                # lưới chính trống, bố cục chỉ dùng cửa sổ tách
                pos = w.get("win") if main else w
                if pos:
                    rect = self._place(pos)[0]
                else:
                    mons, blocked = L.monitors(), self.blocked()
                    mon = L.choose_monitor(mons, self.used_monitors(), blocked)
                    if mon is None:
                        self.flash("⛔ Mọi màn hình đều đang làm nguồn phát – không mở được cửa sổ Live View.")
                        break
                    rect = L.center_rect(mon, mon["rect"][2] * 0.7, mon["rect"][3] * 0.7)
                    k = 36 * (sum(1 for x in self.windows if x.layout) % 5)      # so le để không che khít nhau
                    rect = [rect[0] + k, rect[1] + k, rect[2], rect[3]]
                win = DetachedWindow(self, w, rect=rect, fullscreen=bool(pos and pos.get("fullscreen")), layout=name,
                                     main_grid=main)
                self.windows.append(win)
                out.append(win)
        finally:
            self._suspend -= 1
        if out and dirty:
            self.extra_dirty.add(name)
        self.update_titles()
        return out

    def extra_layout(self, name):
        """Dữ liệu hiện tại của bố cục mở thêm (lưới chính lưu lại dạng nằm trong tab + chỗ đặt cửa sổ)."""
        main, wins = None, []
        for w in self.extra_windows(name):
            d = w.to_dict()
            if w.main_grid:
                main = {k: v for k, v in d.items() if k not in ("monitor", "rect", "rel", "fullscreen")}
                main.update(embedded=True, win=self.L.clean_win(d))
            else:
                wins.append(d)
        if main is None:                                    # đã đóng cửa sổ lưới chính: giữ bản đã lưu, không làm mất
            main = self._stored_main(name)
        return {"name": name, "windows": ([main] if main else []) + wins}

    def save_extra(self, name):
        from qc_store import save_settings
        lay = self.layouts()
        lay[name] = self.extra_layout(name)
        save_settings({"layouts": lay})
        self.extra_dirty.discard(name)
        self.refresh_layouts()
        self.update_titles()
        self.flash(f"✔ Đã cập nhật bố cục '{name}'.")

    def close_extra(self, name, ask=False):
        """Đóng mọi cửa sổ của bố cục mở thêm. Trả False nếu người dùng không đồng ý bỏ thay đổi."""
        if ask and name in self.extra_dirty and not self.app.confirm(
                "Đóng bố cục", f"Bố cục '{name}' có thay đổi chưa lưu. Đóng và bỏ thay đổi?"):
            return False
        for w in self.extra_windows(name):
            w.close()
        self.extra_dirty.discard(name)
        self.update_titles()
        return True

    def close_all_extras(self):
        for name in self.open_extras():
            self.close_extra(name, ask=True)

    def _toggle_multi(self):
        from qc_store import save_settings
        save_settings({"multi_layout": bool(self.v_multi.get())})

    def _fill_open_menu(self):
        m = self.open_menu
        m.delete(0, "end")
        opened = self.open_extras()
        self._open_vars = []                                # giữ biến Tk sống cùng menu
        names = sorted(set(self.layouts()) | set(opened))
        for name in names:
            tab = name == self.layout_name
            v = tk.BooleanVar(value=tab or name in opened)
            self._open_vars.append(v)
            label = name + ("*" if name in self.extra_dirty else "") + ("  – trong tab" if tab else "")
            m.add_checkbutton(label=label, variable=v, state="disabled" if tab else "normal", command=lambda n=name: (
                self.close_extra(n, ask=True) if n in self.open_extras() else self.open_extra(n)))
        if not names:
            m.add_command(label="(chưa lưu bố cục nào)", state="disabled")
        m.add_separator()
        tm = tk.Menu(m, tearoff=0)
        for name in names:
            if name != self.layout_name:
                tm.add_command(label=name, command=lambda n=name: self.load_layout(n))
        m.add_cascade(label="Đưa vào tab này (thay bố cục trong tab)", menu=tm,
                      state="normal" if tm.index("end") is not None else "disabled")
        m.add_command(label="Đóng mọi bố cục mở thêm", command=self.close_all_extras,
                      state="normal" if opened else "disabled")
        m.add_separator()
        m.add_checkbutton(label="Chọn ở ô Bố cục = mở thêm cửa sổ (không đóng cái đang mở)", variable=self.v_multi,
                          command=self._toggle_multi)

    def _restore_state(self, state):
        """Mở app: khôi phục bố cục trong tab + các bố cục mở thêm của lần trước."""
        self.apply_layout(state, state.get("name", self.layout_name))
        for d in state.get("extras") or []:
            if d.get("name"):
                self.open_extra(d["name"], d, dirty=bool(d.get("dirty")))

    def apply_layout(self, d, name=None):
        """Đóng các cửa sổ tách của bố cục trong tab (không đụng bố cục mở thêm), mở lại đúng bộ cửa sổ của bố cục
        mới, đúng màn hình (toàn màn hình = đúng rcMonitor)."""
        L = self.L
        d = L.normalize_layout(d)
        self._suspend += 1
        try:
            for w in [w for w in self.windows if not w.layout]:
                w.close()
            moved = 0
            for w in d["windows"]:
                if w.get("embedded"):
                    self.grid.from_dict(w)
                    self.v_grid.set(0 if self.grid.wall is not None else self.grid.grid)
                else:
                    rect, same = self._place(w)
                    moved += 0 if same else 1
                    win = DetachedWindow(self, w, rect=rect, fullscreen=w.get("fullscreen", False))
                    self.windows.append(win)
        finally:
            self._suspend -= 1
        if name is not None:
            self.layout_name = name
        self.dirty = False
        self.update_titles()
        if moved:
            self.app.set_status(f"{moved} cửa sổ được đưa về màn hình chính (màn hình đã lưu không còn).")
        return d

    def _store_layout(self, name):
        from qc_store import save_settings
        if self.extra_windows(name):                        # ghi đè bố cục đang mở riêng: đóng bản cũ
            self.close_extra(name)
        self.layout_name = name
        lay = self.layouts()
        lay[name] = self.current_layout()
        save_settings({"layouts": lay, "last_layout": name})
        self.dirty = False
        self.refresh_layouts()
        self.update_titles()

    def save_layout(self, name=None):
        """Chưa có tên -> hỏi tên (Lưu thành…); đang mở bố cục đã lưu -> CẬP NHẬT bố cục đó."""
        name = name or self.layout_name
        if not name:
            return self.save_layout_as()
        existed = name in self.layouts()
        self._store_layout(name)
        self.flash(f"✔ Đã cập nhật bố cục '{name}'." if existed else f"✔ Đã lưu bố cục '{name}'.")

    def save_layout_as(self, name=None, confirm=True):
        if name is None:
            from tkinter import simpledialog
            name = simpledialog.askstring("Lưu bố cục", "Tên bố cục (trùng tên = ghi đè bố cục đó):",
                                          initialvalue=self.layout_name, parent=self.app.root)
        if not (name and name.strip()):
            return
        name = name.strip()
        if confirm and name in self.layouts() and name != self.layout_name and not self.app.confirm(
                "Lưu bố cục", f"Đã có bố cục '{name}'. Ghi đè bằng màn hình hiện tại?"):
            return
        existed = name in self.layouts()
        self._store_layout(name)
        self.flash(f"✔ Đã cập nhật bố cục '{name}'." if existed else f"✔ Đã lưu bố cục '{name}'.")

    def load_layout(self, name):
        from qc_store import save_settings
        d = self.layouts().get(name)
        if self.extra_windows(name) and name != self.layout_name:      # đang mở riêng -> chuyển vào tab, giữ thay đổi
            d, dirty = self.extra_layout(name), name in self.extra_dirty
            self.close_extra(name)
            self.apply_layout(d, name)
            self.dirty = dirty
            self.update_titles()
            save_settings({"last_layout": name})
        elif d:
            self.apply_layout(d, name)
            save_settings({"last_layout": name})

    def delete_layout(self):
        from qc_store import save_settings
        name = self.layout_name
        lay = self.layouts()
        if name in lay and self.app.confirm("Xoá bố cục", f"Xoá bố cục '{name}'?"):
            lay.pop(name)
            save_settings({"layouts": lay, "last_layout": ""})
            self.layout_name = ""
            self.dirty = True
            self.refresh_layouts()
            self.update_titles()

    def close(self):
        from qc_store import save_settings
        extras = [dict(self.extra_layout(n), dirty=n in self.extra_dirty) for n in self.open_extras()]
        save_settings({"last_state": dict(self.current_layout(), extras=extras)})
        for w in list(self.windows):
            w.close()
        self.grid.close()
