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

    # --- tab ---
    def build_tabs(self):
        self.tabs["imaging"] = ImagingTab(self)
        for name, cls in (("view", globals().get("ViewTab")), ("live", globals().get("LiveTab"))):
            if cls:
                self.tabs[name] = cls(self)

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
        self.b_restore = ttk.Button(bf, text="↶ Khôi phục", command=self.restore)
        self.b_xls = ttk.Button(bf, text="💾 Xuất Excel", command=self.export)
        for i, b in enumerate([self.b_read, self.b_apply, self.b_af, self.b_restore, self.b_xls]):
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
        for c in self.app.store.all():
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
            self.app.worker.submit(cam.focus_move, info.get("vs_token") or "", "Continuous", 0.5 * direction,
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
