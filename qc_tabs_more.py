# -*- coding: utf-8 -*-
"""Phần giao diện thêm ở v2.3: tab "Đường truyền & Lưu trữ", bảng "Cài đặt video" (tab Xem & điều khiển),
bảng PTZ nổi (chuột phải Live view), cửa sổ "Phân tích hệ thống" (tab Quét), chọn bản sao lưu hình ảnh."""
import datetime as dt
import os
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor
from tkinter import ttk, messagebox, filedialog

import qc_analyze as A
import qc_fix as F
import qc_onvif as O
import qc_storage as S
from qc_store import backup_dir, load_settings, save_settings
from qc_ui import write_xlsx, write_xlsx_multi

PTZ_PAD = [((-1, 1), "↖"), ((0, 1), "↑"), ((1, 1), "↗"),
           ((-1, 0), "←"), ((0, 0), "⌂"), ((1, 0), "→"),
           ((-1, -1), "↙"), ((0, -1), "↓"), ((1, -1), "↘")]


# ================================================================ TAB "ĐƯỜNG TRUYỀN & LƯU TRỮ"
DEFAULT_GROUP = {"name": "Camera 2MP", "count": 16, "resolution": "2MP 1080p (1920x1080)", "codec": "H.265",
                 "fps": 15, "quality": "Trung bình", "bitrate": 0, "hours": 24, "activity": 100}
G_COLS = [("name", "Nhóm", 120), ("count", "Số cam", 55), ("resolution", "Độ phân giải", 150),
          ("codec", "Chuẩn nén", 95), ("fps", "FPS", 40), ("quality", "Chất lượng", 75),
          ("bitrate", "Mbps/cam", 70), ("hours", "Giờ/ngày", 60), ("activity", "% ghi", 50),
          ("mbps", "Mbps nhóm", 75), ("gb_day", "GB/ngày", 70)]


class StorageTab:
    def __init__(self, app):
        self.app = app
        cfg = app.cfg.get("storage") or {}
        self.groups = [dict(DEFAULT_GROUP, **g) for g in (cfg.get("groups") or [dict(DEFAULT_GROUP)])]
        self.frame = ttk.Frame(app.nb, padding=8)
        app.nb.add(self.frame, text="  Đường truyền & Lưu trữ  ")
        pw = ttk.PanedWindow(self.frame, orient="horizontal")
        pw.pack(fill="both", expand=True)

        # ---- trái: nhóm camera ----
        left = ttk.Frame(pw)
        pw.add(left, weight=3)
        ttk.Label(left, text="Nhóm camera (cùng độ phân giải / chuẩn nén / chế độ ghi). BẤM vào một ô để sửa / chọn giá trị "
                             "trực tiếp (Enter = lưu, Esc = huỷ) hoặc sửa ở khung bên dưới. 'Mbps/cam' = 0: app ước tính theo độ "
                             "phân giải, chuẩn nén, FPS, chất lượng.", foreground="#555",
                  wraplength=640, justify="left").pack(fill="x")
        tf = ttk.Frame(left)
        tf.pack(fill="both", expand=True, pady=4)
        self.tv = ttk.Treeview(tf, columns=[c for c, _, _ in G_COLS], show="headings", height=8, selectmode="browse")
        for c, t, w in G_COLS:
            self.tv.heading(c, text=t)
            self.tv.column(c, width=w, anchor="w" if c in ("name", "resolution", "codec") else "e")
        sb = ttk.Scrollbar(tf, orient="vertical", command=self.tv.yview)
        self.tv.configure(yscrollcommand=sb.set)
        self.tv.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.tv.bind("<<TreeviewSelect>>", lambda e: self._load_editor())
        self.tv.bind("<Button-1>", self._on_click)           # bấm 1 lần vào ô = sửa / chọn giá trị luôn
        self.cell_editor = None

        ed = ttk.LabelFrame(left, text="Sửa nhóm đang chọn / thêm nhóm mới", padding=6)
        ed.pack(side="bottom", fill="x", before=tf)          # luôn hiện, kể cả khi cửa sổ thấp
        self.ev = {}
        fields = [("name", "Tên nhóm", "entry", None, 16), ("count", "Số camera", "spin", (1, 2000), 6),
                  ("resolution", "Độ phân giải", "combo", list(S.RESOLUTIONS), 22),
                  ("codec", "Chuẩn nén", "combo", list(S.CODECS), 14), ("fps", "FPS", "combo",
                                                                         [1, 5, 8, 10, 12, 15, 20, 25, 30], 5),
                  ("quality", "Chất lượng", "combo", list(S.QUALITY), 10), ("bitrate", "Mbps/cam (0 = ước tính)",
                                                                          "entry", None, 7),
                  ("hours", "Giờ ghi/ngày", "spin", (1, 24), 4), ("activity", "% thời gian ghi (chuyển động)",
                                                                  "spin", (1, 100), 5)]
        for i, (k, lbl, kind, vals, w) in enumerate(fields):
            r, c = divmod(i, 3)
            ttk.Label(ed, text=lbl).grid(row=r * 2, column=c, sticky="w", padx=4)
            v = tk.StringVar()
            if kind == "combo":
                wdg = ttk.Combobox(ed, textvariable=v, values=vals, width=w, state="readonly" if k != "fps" else "normal")
            elif kind == "spin":
                wdg = ttk.Spinbox(ed, textvariable=v, from_=vals[0], to=vals[1], width=w)
            else:
                wdg = ttk.Entry(ed, textvariable=v, width=w)
            wdg.grid(row=r * 2 + 1, column=c, sticky="w", padx=4, pady=(0, 4))
            self.ev[k] = v
        bf = ttk.Frame(ed)
        bf.grid(row=6, column=0, columnspan=3, sticky="w", pady=(4, 0))
        for txt, fn in (("＋ Thêm nhóm", self.add_group), ("✔ Cập nhật nhóm", self.update_group),
                        ("✕ Xoá nhóm", self.delete_group), ("⤓ Lấy từ camera đã quét", self.from_cameras)):
            ttk.Button(bf, text=txt, command=fn).pack(side="left", padx=(0, 4))

        # ---- phải: thông số lưu trữ + kết quả ----
        right = ttk.Frame(pw, padding=(10, 0, 0, 0))
        pw.add(right, weight=2)
        sf = ttk.LabelFrame(right, text="Lưu trữ", padding=6)
        sf.pack(fill="x")
        self.v_days = tk.StringVar(value=str(cfg.get("days", 30)))
        self.v_raid = tk.StringVar(value=cfg.get("raid", "Không RAID"))
        self.v_hdd = tk.StringVar(value=str(cfg.get("hdd", 8)))
        self.v_reserve = tk.StringVar(value=str(cfg.get("reserve", 10)))
        self.v_bays = tk.StringVar(value=str(cfg.get("bays", 0)))
        self.v_viewers = tk.StringVar(value=str(cfg.get("viewers", 0)))
        rows = [("Số ngày lưu", ttk.Spinbox(sf, textvariable=self.v_days, from_=1, to=3650, width=7)),
                ("RAID", ttk.Combobox(sf, textvariable=self.v_raid, values=list(S.RAID), state="readonly", width=12)),
                ("Dung lượng 1 ổ HDD (TB)", ttk.Combobox(sf, textvariable=self.v_hdd, values=S.HDD_SIZES_TB, width=7)),
                ("Dự phòng (%)", ttk.Spinbox(sf, textvariable=self.v_reserve, from_=0, to=100, width=7)),
                ("Số khe ổ của đầu ghi (0 = không giới hạn)", ttk.Spinbox(sf, textvariable=self.v_bays, from_=0, to=64, width=7)),
                ("Số luồng xem trực tiếp qua mạng", ttk.Spinbox(sf, textvariable=self.v_viewers, from_=0, to=500, width=7))]
        for i, (lbl, w) in enumerate(rows):
            ttk.Label(sf, text=lbl).grid(row=i, column=0, sticky="w", pady=1)
            w.grid(row=i, column=1, sticky="w", padx=4)
        qd = ttk.Frame(sf)
        qd.grid(row=0, column=2, sticky="w")
        for d in (7, 15, 30, 60, 90):
            ttk.Button(qd, text=str(d), width=3, command=lambda d=d: self.v_days.set(str(d))).pack(side="left")
        for v in (self.v_days, self.v_raid, self.v_hdd, self.v_reserve, self.v_bays, self.v_viewers):
            v.trace_add("write", lambda *a: self.recalc())

        rf = ttk.LabelFrame(right, text="Kết quả", padding=6)
        rf.pack(fill="x", pady=(6, 0))
        self.v_result = tk.StringVar()
        res_lbl = ttk.Label(rf, textvariable=self.v_result, justify="left", font=("Segoe UI", 10), wraplength=440)
        res_lbl.pack(anchor="w", fill="x")
        rf.bind("<Configure>", lambda e: res_lbl.configure(wraplength=max(300, e.width - 16)))
        cf = ttk.LabelFrame(right, text="So sánh có RAID / không RAID (cùng số ngày lưu)", padding=6)
        cf.pack(fill="x", pady=(6, 0))
        self.cmp = ttk.Treeview(cf, columns=("raid", "disks", "usable", "loss", "days", "fault"), show="headings",
                                height=5)
        for c, t, w in (("raid", "Kiểu", 85), ("disks", "Số ổ", 45), ("usable", "Dùng được", 80),
                        ("loss", "Mất cho RAID", 85), ("days", "Lưu được", 70), ("fault", "Chịu hỏng", 150)):
            self.cmp.heading(c, text=t)
            self.cmp.column(c, width=w, anchor="w" if c in ("raid", "fault") else "e")
        self.cmp.pack(fill="x")
        b = ttk.Frame(right)
        b.pack(fill="x", pady=6)
        ttk.Button(b, text="💾 Xuất Excel", command=self.export).pack(side="left")
        self.v_status = tk.StringVar()
        ttk.Label(right, textvariable=self.v_status, foreground="#1F4E78", wraplength=420, justify="left").pack(fill="x")
        ttk.Label(right, text="Cách tính: GB/ngày = Mbps × 3600 × giờ ghi × % ghi ÷ 8 ÷ 1000. Dung lượng ổ tính theo "
                              "TB ghi trên nhãn; trừ ~7% hao hụt định dạng (đầu ghi hiện TiB) và phần dự phòng.",
                  foreground="#777", wraplength=420, justify="left").pack(fill="x", pady=(6, 0))
        self.result = None
        self.render_groups()
        if self.groups:
            self.tv.selection_set("0")

    # --- sửa trực tiếp trong bảng ---
    EDITABLE = {"name": None, "count": None, "resolution": "RESOLUTIONS", "codec": "CODECS",
                "fps": [1, 5, 8, 10, 12, 15, 20, 25, 30], "quality": "QUALITY", "bitrate": None, "hours": None,
                "activity": None}

    def _on_click(self, e):
        if self.tv.identify_region(e.x, e.y) != "cell":
            return
        iid, col = self.tv.identify_row(e.y), self.tv.identify_column(e.x)
        if iid and col:
            key = self.tv["columns"][int(col[1:]) - 1]
            if key in self.EDITABLE:
                self.tv.after_idle(lambda: self.edit_cell(iid, key))   # sau khi Treeview chọn dòng xong

    def edit_cell(self, iid, key):
        """Mở ô sửa đè lên ô (iid, key). Trả widget (None nếu cột không sửa được)."""
        self._close_cell(commit=True)
        if key not in self.EDITABLE:
            self.v_status.set("Cột này được tính tự động – sửa các cột khác.")
            return None
        self.tv.selection_set(iid)
        self.tv.see(iid)
        self.tv.update_idletasks()
        box = self.tv.bbox(iid, key)
        if not box:
            return None
        x, y, w, h = box
        g = self.groups[int(iid)]
        val = g.get(key, "")
        v = tk.StringVar(value=S.fmt_num(val, 2).rstrip("0").rstrip(",") if isinstance(val, float) else str(val))
        vals = self.EDITABLE[key]
        if vals is not None:
            vals = list(getattr(S, vals)) if isinstance(vals, str) else vals
            wdg = ttk.Combobox(self.tv, textvariable=v, values=vals, state="normal" if key == "fps" else "readonly")
            wdg.bind("<<ComboboxSelected>>", lambda e: self._close_cell(commit=True))
        else:
            wdg = ttk.Entry(self.tv, textvariable=v)
            wdg.select_range(0, "end")
        wdg.place(x=x, y=y, width=w, height=h)               # đúng khung ô, không tràn sang ô bên
        wdg.focus_set()
        if vals is not None:                                  # mở sẵn danh sách giá trị, không cần bấm nút sổ
            wdg.after(30, lambda: self._post(wdg))
        wdg.bind("<Return>", lambda e: self._close_cell(commit=True))
        wdg.bind("<KP_Enter>", lambda e: self._close_cell(commit=True))
        wdg.bind("<Escape>", lambda e: self._close_cell(commit=False))
        wdg.bind("<FocusOut>", lambda e: self.tv.after(50, lambda: self._focus_out(wdg)))
        self.cell_editor = (wdg, v, iid, key)
        return wdg

    def _post(self, wdg):
        try:
            if self.cell_editor and self.cell_editor[0] is wdg:
                wdg.tk.call("ttk::combobox::Post", wdg)
        except tk.TclError:
            pass

    def _focus_out(self, wdg):
        if self.cell_editor and self.cell_editor[0] is wdg:
            try:
                f = str(self.tv.focus_get() or "")
            except (tk.TclError, KeyError):
                f = ""
            if f and not f.startswith(str(wdg)):     # danh sách thả xuống vẫn tính là đang sửa; chuyển app khác: giữ
                self._close_cell(commit=True)

    def _close_cell(self, commit=True):
        if not self.cell_editor:
            return
        wdg, v, iid, key = self.cell_editor
        self.cell_editor = None
        txt = v.get().strip()
        try:
            wdg.destroy()
        except tk.TclError:
            pass
        if not commit:
            return
        g = dict(self.groups[int(iid)])
        if key in ("name", "resolution", "codec", "quality"):
            if not txt:
                return
            g[key] = txt
        else:
            try:
                num = float(txt.replace(",", "."))
            except ValueError:
                return self.v_status.set(f"'{txt}' không phải số")
            if num < 0 or (key in ("count", "fps", "hours", "activity") and num <= 0):
                return self.v_status.set(f"Giá trị {txt} không hợp lệ")
            if key == "hours":
                num = min(num, 24)
            if key == "activity":
                num = min(num, 100)
            g[key] = int(num) if key == "count" else num
        self.groups[int(iid)] = g
        self.render_groups()
        self.tv.selection_set(iid)
        self._load_editor()
        self.v_status.set(f"Đã sửa {dict((c, t) for c, t, _ in G_COLS)[key]} của nhóm \"{g['name']}\".")

    # --- nhóm ---
    def _editor_group(self):
        g = {}
        for k, v in self.ev.items():
            s = v.get().strip()
            if k in ("name", "resolution", "codec", "quality"):
                g[k] = s
            else:
                try:
                    g[k] = float(s.replace(",", ".")) if s else 0
                except ValueError:
                    raise ValueError(f"'{s}' không phải số")
        g["count"] = int(g.get("count") or 0)
        return dict(DEFAULT_GROUP, **g)

    def _load_editor(self):
        sel = self.tv.selection()
        if not sel:
            return
        g = self.groups[int(sel[0])]
        for k, v in self.ev.items():
            val = g.get(k, "")
            v.set(S.fmt_num(val, 2).rstrip("0").rstrip(",") if isinstance(val, float) else str(val))

    def add_group(self):
        try:
            self.groups.append(self._editor_group())
        except ValueError as e:
            return self.v_status.set(str(e))
        self.render_groups()
        self.tv.selection_set(str(len(self.groups) - 1))

    def update_group(self):
        sel = self.tv.selection()
        if not sel:
            return self.add_group()
        try:
            self.groups[int(sel[0])] = self._editor_group()
        except ValueError as e:
            return self.v_status.set(str(e))
        self.render_groups()
        self.tv.selection_set(sel[0])

    def delete_group(self):
        sel = self.tv.selection()
        if sel:
            del self.groups[int(sel[0])]
            self.render_groups()

    def set_groups(self, groups):
        self.groups = [dict(DEFAULT_GROUP, **g) for g in groups]
        self.render_groups()

    def render_groups(self):
        self.recalc()

    # --- tính ---
    def params(self):
        def f(v, d):
            try:
                return float(str(v.get()).replace(",", "."))
            except ValueError:
                return d
        return dict(days=f(self.v_days, 30), raid=self.v_raid.get() if self.v_raid.get() in S.RAID else "Không RAID",
                    hdd_tb=f(self.v_hdd, 8) or 8, reserve=f(self.v_reserve, 10), max_bays=int(f(self.v_bays, 0)) or None,
                    viewers=int(f(self.v_viewers, 0)))

    def recalc(self):
        p = self.params()
        try:
            r = S.calc(self.groups, **p)
        except ValueError as e:
            self.v_status.set(str(e))
            return
        self.result = r
        sel = self.tv.selection()
        self.tv.delete(*self.tv.get_children())
        by = {id(g): row for g, row in zip([g for g in self.groups if int(g.get("count") or 0) > 0], r["rows"])}
        for i, g in enumerate(self.groups):
            row = by.get(id(g), {})
            b = row.get("bitrate", 0)
            self.tv.insert("", "end", iid=str(i), values=(
                g["name"], g["count"], g["resolution"], g["codec"], g["fps"], g["quality"],
                (S.fmt_num(b, 2) + (" (ước)" if row.get("estimated") else "")) if row else "",
                S.fmt_num(float(g["hours"]), 0), S.fmt_num(float(g["activity"]), 0),
                S.fmt_num(row.get("mbps"), 1) if row else "", S.fmt_num(row.get("gb_day"), 1) if row else ""))
        if sel and self.tv.exists(sel[0]):
            self.tv.selection_set(sel[0])
        days = int(p["days"])
        if r["disks"]:
            hdd = (f"{r['disks']} ổ × {S.fmt_num(p['hdd_tb'], 0)} TB ({p['raid']}) = {S.fmt_num(r['raw_tb'], 0)} TB thô, "
                   f"dùng được {S.fmt_num(r['usable_tb'], 0)} TB"
                   + (f", mất {S.fmt_num(r['raid_loss_tb'], 0)} TB cho RAID" if r["raid_loss_tb"] else ""))
            fit = f"Với số ổ này lưu được khoảng {S.fmt_num(r['days_fit'], 0)} ngày. Chịu hỏng: {r['fault']}."
        else:
            hdd = f"Vượt số khe ổ ({p['max_bays']}): cần ổ lớn hơn, thêm đầu ghi hoặc giảm số ngày / bitrate."
            fit = ""
        self.v_result.set(
            f"Tổng {r['cameras']} camera\n"
            f"Băng thông ghi (camera → đầu ghi): {S.fmt_num(r['mbps'], 1)} Mbps\n"
            f"Xem trực tiếp qua mạng: {S.fmt_num(r['view_mbps'], 1)} Mbps · Tổng uplink: "
            f"{S.fmt_num(r['uplink_mbps'], 1)} Mbps → {r['switch']}\n\n"
            f"Dung lượng 1 ngày: {S.fmt_size(r['gb_day'])}\n"
            f"Dung lượng 1 tháng (30 ngày): {S.fmt_size(r['tb_month'] * 1000)}\n"
            f"Cần lưu {days} ngày: {S.fmt_size(r['store_tb'] * 1000)} dữ liệu → cần "
            f"{S.fmt_num(r['need_tb'], 1)} TB ổ dùng được (đã cộng dự phòng + hao hụt)\n\n"
            f"HDD: {hdd}\n{fit}")
        self.cmp.delete(*self.cmp.get_children())
        for lvl in S.RAID:
            q = S.calc(self.groups, **dict(p, raid=lvl))
            self.cmp.insert("", "end", values=(
                lvl, q["disks"] or "—", f"{S.fmt_num(q['usable_tb'], 0)} TB" if q["usable_tb"] else "—",
                f"{S.fmt_num(q['raid_loss_tb'], 0)} TB" if q["raid_loss_tb"] is not None else "—",
                f"{S.fmt_num(q['days_fit'], 0)} ngày" if q["days_fit"] else "—", q["fault"]))
        save_settings({"storage": {"groups": self.groups, "days": p["days"], "raid": p["raid"], "hdd": p["hdd_tb"],
                                   "reserve": p["reserve"], "bays": p["max_bays"] or 0, "viewers": p["viewers"]}})

    # --- lấy từ camera ---
    def from_cameras(self):
        import qc_sources
        cams = qc_sources.cameras_only(self.app.store.all())
        if not cams:
            self.v_status.set("Chưa có camera: quét ở tab Quét camera (ONVIF) hoặc thêm tay.")
            return
        self.v_status.set(f"Đang đọc cài đặt video của {len(cams)} camera…")

        def one(info):
            try:
                c = O.Camera.from_info(info, timeout=4).video_encoders()[0]
                return (c["width"], c["height"], c["encoding"], c.get("fps") or 25, (c.get("bitrate") or 0) / 1000)
            except Exception:
                return None

        def work():
            with ThreadPoolExecutor(max_workers=8) as ex:
                return list(ex.map(one, cams))

        def done(res):
            groups, bad = {}, 0
            for r in res:
                if not r:
                    bad += 1
                    continue
                groups.setdefault(r, 0)
                groups[r] += 1
            out = []
            for (w, h, enc, fps, mbps), n in sorted(groups.items(), key=lambda kv: -kv[1]):
                px = w * h
                res_lbl = min(S.RESOLUTIONS, key=lambda k: abs(_px(k) - px))
                codec = {"H265": "H.265", "H264": "H.264", "JPEG": "MJPEG"}.get(enc, "H.264")
                out.append(dict(DEFAULT_GROUP, name=f"{w}x{h} {codec}", count=n, resolution=res_lbl, codec=codec,
                                fps=fps, bitrate=round(mbps, 3)))
            if out:
                self.set_groups(out)
            self.v_status.set(f"Đã lấy bitrate thật của {len(res) - bad} camera ({len(out)} nhóm)"
                              + (f", {bad} camera không đọc được" if bad else "") + ".")
        self.app.worker.submit(work, done=done, error=lambda e: self.v_status.set(f"Lỗi: {e}"))

    def export(self, path=None):
        r = self.result
        if not r:
            return
        if path is None:
            path = filedialog.asksaveasfilename(defaultextension=".xlsx", filetypes=[("Excel", "*.xlsx")],
                                                initialfile="TinhLuuTru_" + dt.datetime.now().strftime("%Y%m%d_%H%M") + ".xlsx")
            if not path:
                return
        p = self.params()
        g_rows = [{"Nhóm": x["name"], "Số camera": x["count"], "Mbps/camera": round(x["bitrate"], 3),
                   "Ước tính": "có" if x["estimated"] else "", "Mbps nhóm": round(x["mbps"], 2),
                   "GB/ngày": round(x["gb_day"], 1), "TB/tháng": round(x["tb_month"], 3),
                   f"TB/{int(p['days'])} ngày": round(x["tb_total"], 3)} for x in r["rows"]]
        g_cols = ["STT", "Nhóm", "Số camera", "Mbps/camera", "Ước tính", "Mbps nhóm", "GB/ngày", "TB/tháng",
                  f"TB/{int(p['days'])} ngày"]
        s_rows = [{"Mục": k, "Giá trị": v} for k, v in (
            ("Tổng camera", r["cameras"]), ("Băng thông ghi (Mbps)", round(r["mbps"], 2)),
            ("Xem trực tiếp (Mbps)", round(r["view_mbps"], 2)), ("Uplink", r["switch"]),
            ("GB/ngày", round(r["gb_day"], 1)), ("TB/tháng", round(r["tb_month"], 3)),
            ("Số ngày lưu", int(p["days"])), ("Dữ liệu cần lưu (TB)", round(r["store_tb"], 3)),
            ("Dự phòng (%)", p["reserve"]), ("Cần dùng được (TB nhãn)", round(r["need_tb"], 2)),
            ("RAID", p["raid"]), ("Ổ HDD (TB)", p["hdd_tb"]), ("Số ổ", r["disks"] or "vượt số khe"),
            ("Dung lượng thô (TB)", r["raw_tb"] or ""), ("Dùng được (TB)", r["usable_tb"] or ""),
            ("Lưu được (ngày)", round(r["days_fit"], 1) if r["days_fit"] else ""))]
        c_rows = []
        for lvl in S.RAID:
            q = S.calc(self.groups, **dict(p, raid=lvl))
            c_rows.append({"Kiểu": lvl, "Số ổ": q["disks"] or "", "Dùng được (TB)": q["usable_tb"] or "",
                           "Mất cho RAID (TB)": q["raid_loss_tb"] if q["raid_loss_tb"] is not None else "",
                           "Lưu được (ngày)": round(q["days_fit"], 1) if q["days_fit"] else "", "Chịu hỏng": q["fault"]})
        write_xlsx_multi(path, [("Tong_hop", ["STT", "Mục", "Giá trị"], s_rows), ("Nhom_camera", g_cols, g_rows),
                                ("So_sanh_RAID", ["STT", "Kiểu", "Số ổ", "Dùng được (TB)", "Mất cho RAID (TB)",
                                                  "Lưu được (ngày)", "Chịu hỏng"], c_rows)])
        self.v_status.set("Đã lưu: " + path)
        if not self.app.selftest:
            try:
                os.startfile(path)
            except Exception:
                pass
        return path

    def close(self):
        pass


def _px(label):
    import re
    m = re.search(r"(\d+)x(\d+)", label)
    return int(m.group(1)) * int(m.group(2)) if m else 0


# ================================================================ "CÀI ĐẶT VIDEO" (tab Xem & điều khiển)
class VideoPanel:
    """Đọc / chỉnh / áp dụng cài đặt encoder như trang Video Settings của camera."""

    def __init__(self, parent, app):
        self.app = app
        self.ip = None
        self.encs, self.opts, self.cur = [], {}, None
        f = self.frame = ttk.Frame(parent, padding=6)
        top = ttk.Frame(f)
        top.pack(fill="x")
        ttk.Label(top, text="Luồng").pack(side="left")
        self.v_stream = tk.StringVar()
        self.cb_stream = ttk.Combobox(top, textvariable=self.v_stream, state="readonly", width=14)
        self.cb_stream.pack(side="left", padx=4)
        self.cb_stream.bind("<<ComboboxSelected>>", lambda e: self._pick_stream())
        ttk.Button(top, text="⟳ Đọc", width=7, command=self.read).pack(side="left")
        g = ttk.Frame(f)
        g.pack(fill="x", pady=(6, 0))
        self.v = {k: tk.StringVar() for k in ("encoding", "res", "cbr", "quality", "fps", "bitrate", "gov")}
        self.w = {}
        hints = {"res": "cao để xem 1 ô màn hình lớn không vỡ", "quality": "chọn cao để hình đẹp hơn",
                 "fps": "10–15 fps đủ cho mạng thông thường", "bitrate": "luồng chính 1–2 Mbps",
                 "cbr": "VBR: tiết kiệm khi cảnh tĩnh"}
        for i, (k, lbl) in enumerate((("encoding", "Chuẩn nén"), ("res", "Độ phân giải"), ("cbr", "Kiểu bitrate"),
                                      ("quality", "Chất lượng"), ("fps", "Khung hình/giây"),
                                      ("bitrate", "Bitrate tối đa (kbps)"), ("gov", "GOP (I-frame)"))):
            ttk.Label(g, text=lbl).grid(row=i * 2, column=0, sticky="w")
            if k in ("bitrate", "gov"):
                w = ttk.Entry(g, textvariable=self.v[k], width=10)
            else:
                w = ttk.Combobox(g, textvariable=self.v[k], width=14, state="readonly")
            w.grid(row=i * 2, column=1, sticky="w", padx=4, pady=1)
            self.w[k] = w
            if k in hints:
                ttk.Label(g, text=hints[k], foreground="#888", font=("Segoe UI", 8)).grid(
                    row=i * 2 + 1, column=0, columnspan=2, sticky="w", pady=(0, 2))
        self.w["encoding"].bind("<<ComboboxSelected>>", lambda e: self._fill_options())
        self.v_range = tk.StringVar()
        ttk.Label(f, textvariable=self.v_range, foreground="#777", wraplength=250, justify="left").pack(anchor="w")
        bf = ttk.Frame(f)
        bf.pack(fill="x", pady=(6, 0))
        self.b = {}
        for i, (key, txt, fn) in enumerate((("rec", "★ Khuyến nghị", self.recommend), ("apply", "✔ Áp dụng", self.apply),
                                            ("many", "✔ Áp dụng cho camera khác…", self.apply_many),
                                            ("restore", "↶ Khôi phục", self.restore))):
            b = ttk.Button(bf, text=txt, command=fn)
            b.grid(row=i // 2, column=i % 2, sticky="ew", padx=1, pady=1)
            self.b[key] = b
        bf.columnconfigure(0, weight=1)
        bf.columnconfigure(1, weight=1)
        self.v_status = tk.StringVar(value="Chọn camera rồi bấm Đọc.")
        ttk.Label(f, textvariable=self.v_status, foreground="#1F4E78", wraplength=250, justify="left").pack(
            fill="x", pady=(6, 0))

    # --- đọc ---
    def set_camera(self, ip):
        import qc_sources
        self.ip = ip
        self.encs, self.opts, self.cur = [], {}, None
        self.cb_stream.configure(values=[])
        self.v_stream.set("")
        for v in self.v.values():
            v.set("")
        if qc_sources.is_source(self.app.store.get(ip)):
            self.ip = None
            return self.v_status.set("Nguồn video (OBS / Webcam / URL): chỉnh trong OBS hoặc thiết bị nguồn, "
                                     "không có cài đặt ONVIF.")
        self.read()

    def read(self, note=None):
        ip = self.ip
        if not ip:
            return
        self.v_status.set(f"Đang đọc cài đặt video {ip}…")

        def work():
            cam = self.app.camera(ip)
            encs = cam.video_encoders()
            opts = {}
            for c in encs:
                try:
                    opts[c["token"]] = cam.video_encoder_options(c)
                except O.OnvifError:
                    opts[c["token"]] = {}
            return encs, opts

        def done(r):
            if ip != self.ip:
                return
            self.encs, self.opts = r
            names = [c["stream"] for c in self.encs]
            self.cb_stream.configure(values=names)
            keep = self.v_stream.get() if self.v_stream.get() in names else (names[0] if names else "")
            self.v_stream.set(keep)
            self._pick_stream()
            self.v_status.set(note or f"Đã đọc {len(self.encs)} luồng ({'Media2' if self.encs and self.encs[0]['api'] == 'media2' else 'Media1'}).")
        self.app.worker.submit(work, done=done, error=lambda e: self.v_status.set(f"Cài đặt video: {e}"))

    def _pick_stream(self):
        self.cur = next((c for c in self.encs if c["stream"] == self.v_stream.get()), None)
        if not self.cur:
            return
        c = self.cur
        self.v["encoding"].set(O.ENC_LABEL.get(c["encoding"], c["encoding"]))
        self._fill_options()
        self.v["res"].set(f"{c['width']}x{c['height']}")
        self.v["cbr"].set("" if c["cbr"] is None else ("CBR (cố định)" if c["cbr"] else "VBR (thay đổi)"))
        self.v["quality"].set(O.fmt(c["quality"]) if c["quality"] is not None else "")
        self.v["fps"].set(O.fmt(c["fps"]) if c["fps"] is not None else "")
        self.v["bitrate"].set(str(c["bitrate"] or ""))
        self.v["gov"].set(str(c["gov"] or ""))

    def _enc_key(self):
        lbl = self.v["encoding"].get()
        return next((k for k, v in O.ENC_LABEL.items() if v == lbl), lbl)

    def _fill_options(self):
        opts = self.opts.get(self.cur["token"], {}) if self.cur else {}
        self.w["encoding"].configure(values=[O.ENC_LABEL.get(k, k) for k in opts] or [self.v["encoding"].get()])
        o = opts.get(self._enc_key(), {})
        self.w["res"].configure(values=[f"{w}x{h}" for w, h in o.get("res", [])])
        q = o.get("quality")
        self.w["quality"].configure(values=[O.fmt(x) for x in range(int(q[0]), int(q[1]) + 1)] if q else [])
        self.w["fps"].configure(values=[O.fmt(x) for x in o.get("fps", [])])
        cbr_ok = self.cur and self.cur["api"] == "media2" and o.get("cbr")
        self.w["cbr"].configure(values=["VBR (thay đổi)", "CBR (cố định)"] if cbr_ok else [],
                                state="readonly" if cbr_ok else "disabled")
        br = o.get("bitrate")
        self.v_range.set((f"Bitrate camera cho phép: {O.fmt(br[0])}–{O.fmt(br[1])} kbps. " if br else "")
                         + (f"Chất lượng: {O.fmt(q[0])} (thấp) – {O.fmt(q[1])} (cao nhất)." if q else ""))

    def changes(self):
        """Các trường khác cấu hình hiện tại."""
        c, ch = self.cur, {}
        if not c:
            return ch
        enc = self._enc_key()
        if enc and enc != c["encoding"]:
            ch["encoding"] = enc
        res = self.v["res"].get()
        if "x" in res:
            w, h = (int(x) for x in res.split("x"))
            if (w, h) != (c["width"], c["height"]):
                ch["width"], ch["height"] = w, h
        for k in ("quality", "fps", "bitrate", "gov"):
            s = self.v[k].get().strip().replace(",", ".")
            if not s:
                continue
            try:
                val = O.num(s)
            except ValueError:
                val = None
            if val is None:
                raise ValueError(f"{k}: '{s}' không phải số")
            if val != c.get(k):
                ch[k] = val
        cb = self.v["cbr"].get()
        if cb and c["cbr"] is not None:
            on = cb.startswith("CBR")
            if on != c["cbr"]:
                ch["cbr"] = on
        return ch

    # --- nút ---
    def recommend(self):
        if not self.cur:
            return
        idx = self.encs.index(self.cur)
        r = O.recommend_encoder(self.cur, self.opts.get(self.cur["token"], {}), main=idx == 0)
        self.v["encoding"].set(O.ENC_LABEL.get(r["encoding"], r["encoding"]))
        self._fill_options()
        if "width" in r:
            self.v["res"].set(f"{r['width']}x{r['height']}")
        for k in ("quality", "fps", "bitrate", "gov"):
            if k in r:
                self.v[k].set(O.fmt(r[k]))
        if "cbr" in r and str(self.w["cbr"].cget("state")) != "disabled":
            self.v["cbr"].set("CBR (cố định)" if r["cbr"] else "VBR (thay đổi)")
        self.v_status.set("Đã điền thông số khuyến nghị – kiểm tra rồi bấm Áp dụng.")

    def apply(self):
        try:
            ch = self.changes()
        except ValueError as e:
            return self.v_status.set(str(e))
        if not ch:
            return self.v_status.set("Không có thay đổi nào so với cấu hình đang chạy.")
        if not self.app.confirm("Cài đặt video", f"Ghi {len(ch)} thông số cho {self.cur['stream']} của {self.ip}?\n\n"
                                                 "Cấu hình cũ được sao lưu trước, có nút Khôi phục."):
            return
        cam, cur, ip = self.app.camera(self.ip), self.cur, self.ip
        self.v_status.set("Đang ghi…")
        self.app.worker.submit(O.apply_video, cam, cur, ch, backup_dir(),
                               done=lambda m: (self.v_status.set(f"{ip}: {m}"), self.read()),
                               error=lambda e: self.v_status.set(f"Lỗi ghi: {e}"))

    def apply_many(self):
        try:
            ch = self.changes()
        except ValueError as e:
            return self.v_status.set(str(e))
        if not self.cur or not ch:
            return self.v_status.set("Chỉnh thông số trước (hoặc bấm Khuyến nghị) rồi mới áp dụng cho camera khác.")
        idx = self.encs.index(self.cur)
        info0 = self.app.store.get(self.ip) or {}
        return pick_cameras(self.app, f"Áp dụng {len(ch)} thông số {self.cur['stream']} của {self.ip} cho camera khác",
                            exclude=self.ip, current_type=cam_type(info0),
                            on_ok=lambda ips: self._apply_ips(ips, idx, ch))

    def _apply_ips(self, ips, idx, ch):
        if not ips:
            return
        folder = backup_dir()
        self.v_status.set(f"Đang ghi cho {len(ips)} camera…")

        def one(ip):
            try:
                cam = self.app.camera(ip)
                encs = cam.video_encoders()
                if idx >= len(encs):
                    return ip, f"không có {O.STREAM_NAMES[idx]}"
                return ip, O.apply_video(cam, encs[idx], ch, folder)
            except Exception as e:      # noqa: BLE001
                return ip, f"Lỗi: {e}"

        def work():
            with ThreadPoolExecutor(max_workers=8) as ex:
                return list(ex.map(one, ips))

        def done(res):
            ok = sum(1 for _, m in res if m.startswith("OK"))
            msg = f"Áp dụng cho camera khác: {ok}/{len(res)} camera OK."
            self.v_status.set(msg)
            bad = [f"{ip}: {m}" for ip, m in res if not m.startswith("OK")]
            if bad and not self.app.selftest:
                messagebox.showwarning("Cài đặt video", "Một số camera không ghi được:\n" + "\n".join(bad[:20]))
            self.read(note=msg)
        self.app.worker.submit(work, done=done)

    def restore(self):
        if not self.ip:
            return
        if not O.video_backups(self.ip, backup_dir()):
            return self.v_status.set("Camera này chưa có bản sao lưu cài đặt video.")
        if not self.app.confirm("Khôi phục", f"Ghi lại cài đặt video đã sao lưu gần nhất cho {self.ip}?"):
            return
        ip = self.ip
        self.app.worker.submit(O.restore_video, self.app.camera(ip), backup_dir(),
                               done=lambda m: (self.v_status.set(f"{ip}: {m}"), self.read()),
                               error=lambda e: self.v_status.set(f"Lỗi khôi phục: {e}"))


def cam_type(c):
    """'Loại' camera để chọn hàng loạt: hãng + model."""
    return f"{c.get('maker', '')} {c.get('model', '')}".strip() or "(không rõ model)"


ALL_TYPES = "— Tất cả loại —"


def pick_cameras(app, title, on_ok, default=None, exclude=None, current_type=None):
    """Hộp tick nhiều camera trong danh sách dùng chung.
    Lọc theo loại (hãng + model) – mặc định đúng loại camera đang xem, tick sẵn cả loại đó;
    bấm dòng = tick/bỏ từng camera; ô "Chọn tất cả (đang hiện)" = cả loại / cả danh sách."""
    win = tk.Toplevel(app.root)
    win.title(title)
    win.transient(app.root)
    import qc_sources
    cams = [c for c in qc_sources.cameras_only(app.store.all()) if c["ip"] != exclude]
    types = {}
    for c in cams:
        types[cam_type(c)] = types.get(cam_type(c), 0) + 1
    checked = {c["ip"] for c in cams if (default(c) if default else current_type and cam_type(c) == current_type)}
    ttk.Label(win, text=title, padding=(8, 6), font=("Segoe UI", 10, "bold")).pack(anchor="w")
    top = ttk.Frame(win, padding=(8, 0))
    top.pack(fill="x")
    ttk.Label(top, text="Loại camera:").pack(side="left")
    labels = [ALL_TYPES] + [f"{t}  ({n})" for t, n in sorted(types.items())]
    v_type = tk.StringVar(value=next((x for x in labels if current_type and x.startswith(current_type + "  (")), ALL_TYPES))
    cb = ttk.Combobox(top, textvariable=v_type, values=labels, state="readonly", width=34)
    cb.pack(side="left", padx=4)
    if current_type and current_type not in types:
        ttk.Label(win, text=f"Không có camera khác cùng loại {current_type} – đang hiện tất cả loại.",
                  foreground="#8A5300", padding=(8, 2)).pack(anchor="w")
    v_all = tk.BooleanVar(value=False)
    ttk.Checkbutton(top, text="Chọn tất cả (đang hiện)", variable=v_all,
                    command=lambda: set_all(v_all.get())).pack(side="left", padx=10)
    tv = ttk.Treeview(win, columns=("chk", "ip", "maker", "model", "name"), show="headings", height=14, selectmode="none")
    for c_, t_, w_ in (("chk", "☑", 34), ("ip", "IP", 120), ("maker", "Hãng", 110), ("model", "Model", 150),
                       ("name", "Tên / Dải", 160)):
        tv.heading(c_, text=t_)
        tv.column(c_, width=w_, anchor="center" if c_ == "chk" else "w", stretch=c_ == "name")
    tv.heading("chk", command=lambda: set_all(not v_all.get()))
    tv.pack(fill="both", expand=True, padx=8, pady=6)
    v_count = tk.StringVar()

    def cur_type():
        t = v_type.get()
        return None if t == ALL_TYPES else t.rsplit("  (", 1)[0]

    def shown():
        t = cur_type()
        return [c for c in cams if t is None or cam_type(c) == t]

    def render():
        tv.delete(*tv.get_children())
        sh = shown()
        for c in sh:
            tv.insert("", "end", iid=c["ip"], values=("☑" if c["ip"] in checked else "☐", c["ip"], c.get("maker", ""),
                                                       c.get("model", ""), c.get("name", "") or c.get("range", "")))
        v_all.set(bool(sh) and all(c["ip"] in checked for c in sh))
        extra = len(checked - {c["ip"] for c in sh})
        v_count.set(f"Đã chọn {len(checked)} camera" + (f" (có {extra} camera loại khác)" if extra else ""))
        b_ok.configure(text=f"✔ Áp dụng cho {len(checked)} camera")

    def set_all(on):
        for c in shown():
            (checked.add if on else checked.discard)(c["ip"])
        render()

    def toggle(ip):
        if ip in checked:
            checked.discard(ip)
        else:
            checked.add(ip)
        render()

    def set_type(t):
        v_type.set(next((x for x in labels if x.startswith(t + "  (")), ALL_TYPES) if t else ALL_TYPES)
        render()

    tv.bind("<Button-1>", lambda e: (toggle(tv.identify_row(e.y)) if tv.identify_row(e.y) else None, "break")[1])
    tv.bind("<space>", lambda e: toggle(tv.focus()) if tv.focus() else None)
    cb.bind("<<ComboboxSelected>>", lambda e: render())
    bf = ttk.Frame(win, padding=8)
    bf.pack(fill="x")
    ttk.Label(bf, textvariable=v_count, foreground="#555").pack(side="left")
    ttk.Button(bf, text="Bỏ chọn hết", command=lambda: (checked.clear(), render())).pack(side="left", padx=8)

    def ok():
        ips = [c["ip"] for c in cams if c["ip"] in checked]
        win.destroy()
        on_ok(ips)
    b_ok = ttk.Button(bf, text="✔ Áp dụng", command=ok)
    b_ok.pack(side="right")
    ttk.Button(bf, text="Huỷ", command=win.destroy).pack(side="right", padx=4)
    render()
    win.ok, win.tv, win.checked, win.toggle, win.set_all, win.set_type = ok, tv, checked, toggle, set_all, set_type
    win.cur_type = cur_type
    return win


# ================================================================ BẢNG PTZ NỔI (chuột phải ô Live view)
class PtzPanel:
    def __init__(self, app, ip):
        self.app, self.ip = app, ip
        self.moving = None
        info = app.store.get(ip) or {}
        self.info = info
        self.top = tk.Toplevel(app.root)
        self.top.title(f"PTZ – {ip}  {info.get('model', '')}")
        self.top.resizable(False, False)
        self.top.attributes("-topmost", True)
        f = ttk.Frame(self.top, padding=8)
        f.pack()
        can_pt = bool(info.get("ptz"))
        can_zoom = can_pt or info.get("zoom_via") == "onvif_ptz"
        can_focus = bool(info.get("focus"))
        pad = ttk.Frame(f)
        pad.grid(row=0, column=0, rowspan=3, padx=(0, 8))
        for i, ((dx, dy), sym) in enumerate(PTZ_PAD):
            b = ttk.Button(pad, text=sym, width=4)
            b.grid(row=i // 3, column=i % 3, padx=1, pady=1, ipady=4)
            if not can_pt:
                b.state(["disabled"])
            elif (dx, dy) == (0, 0):
                b.configure(command=self.home)
            else:
                b.bind("<ButtonPress-1>", lambda e, d=(dx, dy): self.press(*d))
                b.bind("<ButtonRelease-1>", lambda e: self.release())
        zf = ttk.Frame(f)
        zf.grid(row=0, column=1, sticky="w")
        self.buttons = {}
        for col, (key, txt, fn, ok) in enumerate((("z-", "Zoom −", lambda: self.press(0, 0, -1), can_zoom),
                                                  ("z+", "Zoom +", lambda: self.press(0, 0, 1), can_zoom))):
            b = ttk.Button(zf, text=txt, width=8)
            b.grid(row=0, column=col, padx=1)
            self.buttons[key] = b
            if ok:
                b.bind("<ButtonPress-1>", lambda e, f_=fn: f_())
                b.bind("<ButtonRelease-1>", lambda e: self.release())
            else:
                b.state(["disabled"])
        ff = ttk.Frame(f)
        ff.grid(row=1, column=1, sticky="w", pady=2)
        for col, (txt, d) in enumerate((("Focus −", -1), ("Focus +", 1))):
            b = ttk.Button(ff, text=txt, width=8)
            b.grid(row=0, column=col, padx=1)
            if can_focus:
                b.bind("<ButtonPress-1>", lambda e, d=d: self.focus(d))
                b.bind("<ButtonRelease-1>", lambda e: self.release())
            else:
                b.state(["disabled"])
        b = ttk.Button(ff, text="◎ AF", width=5, command=self.autofocus)
        b.grid(row=0, column=2, padx=1)
        sf = ttk.Frame(f)
        sf.grid(row=2, column=1, sticky="ew")
        ttk.Label(sf, text="Tốc độ").pack(side="left")
        self.v_speed = tk.DoubleVar(value=0.5)
        ttk.Scale(sf, from_=0.1, to=1.0, variable=self.v_speed, length=120).pack(side="left", padx=4)
        pf = ttk.LabelFrame(f, text="Preset", padding=4)
        pf.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        self.presets = tk.Listbox(pf, height=4, exportselection=False)
        self.presets.pack(side="left", fill="x", expand=True)
        self.presets.bind("<Double-1>", lambda e: self.goto())
        pb = ttk.Frame(pf)
        pb.pack(side="left", padx=4)
        ttk.Button(pb, text="Gọi", width=6, command=self.goto).pack()
        ttk.Button(pb, text="⟳", width=6, command=self.load_presets).pack(pady=2)
        if not can_pt:
            for w in (self.presets,):
                w.configure(state="disabled")
        self.v_status = tk.StringVar(value="Giữ nút = di chuyển, nhả = dừng. Phím mũi tên cũng điều khiển được."
                                     if can_pt else "Camera này không xoay được (không có PTZ).")
        ttk.Label(f, textvariable=self.v_status, foreground="#1F4E78", wraplength=320, justify="left").grid(
            row=4, column=0, columnspan=2, sticky="w", pady=(6, 0))
        self.preset_list = []
        self._key_stop = None
        for k, d in (("Left", (-1, 0)), ("Right", (1, 0)), ("Up", (0, 1)), ("Down", (0, -1))):
            self.top.bind(f"<KeyPress-{k}>", lambda e, d=d: self._key(d))
            self.top.bind(f"<KeyRelease-{k}>", lambda e: self._key_up())
        self.top.protocol("WM_DELETE_WINDOW", self.close)
        self.can_pt = can_pt
        if can_pt:
            self.load_presets()

    def _cam(self):
        return O.Camera.from_info(self.app.store.get(self.ip) or self.info)

    def _err(self, what):
        return lambda e: self.v_status.set(f"{what}: {e}")

    def press(self, dx, dy, dz=0):
        s = float(self.v_speed.get())
        cam = self._cam()
        self.moving = ("ptz", cam)
        self.app.worker.submit(cam.ptz_continuous, self.info.get("main_token"), dx * s, dy * s, dz * s, serial=True,
                               error=self._err("PTZ"))

    def focus(self, d):
        cam = self._cam()
        self.moving = ("focus", cam)
        self.app.worker.submit(cam.focus_continuous, self.info.get("vs_token") or "", 0.5 * d, serial=True,
                               error=self._err("Focus"))

    def release(self):
        m, self.moving = self.moving, None
        if not m:
            return
        kind, cam = m
        if kind == "ptz":
            self.app.worker.submit(cam.ptz_stop, self.info.get("main_token"), serial=True, error=self._err("Dừng"))
        else:
            self.app.worker.submit(cam.focus_stop, self.info.get("vs_token") or "", serial=True, error=lambda e: None)

    def _key(self, d):
        if not self.can_pt:
            return
        if self._key_stop:
            self.top.after_cancel(self._key_stop)
            self._key_stop = None
            return
        if self.moving is None:
            self.press(*d)

    def _key_up(self):
        self._key_stop = self.top.after(80, self._key_done)

    def _key_done(self):
        self._key_stop = None
        self.release()

    def home(self):
        self.app.worker.submit(self._cam().ptz_home, self.info.get("main_token"), serial=True, error=self._err("Home"))

    def autofocus(self):
        self.v_status.set("Đang Auto Focus…")
        self.app.worker.submit(O.auto_focus, self._cam(), self.info.get("vs_token"), backup_dir(),
                               done=lambda r: self.v_status.set(("Auto Focus OK: " if r[0] else "") + r[1]),
                               error=self._err("Auto Focus"))

    def load_presets(self):
        def done(lst):
            self.preset_list = lst
            self.presets.delete(0, "end")
            for p in lst:
                self.presets.insert("end", f"{p['token']}: {p['name']}")
        self.app.worker.submit(self._cam().ptz_presets, self.info.get("main_token"), done=done, error=self._err("Preset"))

    def goto(self):
        sel = self.presets.curselection()
        if sel:
            p = self.preset_list[sel[0]]
            self.app.worker.submit(self._cam().ptz_goto_preset, self.info.get("main_token"), p["token"], serial=True,
                                   done=lambda r: self.v_status.set(f"Đã gọi preset {p['name']}"),
                                   error=self._err("Gọi preset"))

    def close(self):
        if self.moving:
            self.release()
        self.app.ptz_panels.pop(self.ip, None)
        try:
            self.top.destroy()
        except Exception:
            pass


# ================================================================ CỬA SỔ "PHÂN TÍCH HỆ THỐNG"
class AnalysisWindow:
    def __init__(self, app, ips):
        self.app, self.ips = app, list(ips)
        self.rows, self.sums = [], {}
        self.top = tk.Toplevel(app.root)
        self.top.title("Phân tích, kiểm tra hệ thống camera / đầu ghi")
        self.top.geometry("1200x600")
        self.top.transient(app.root)                 # luôn nằm trên cửa sổ chính
        bar = ttk.Frame(self.top, padding=(8, 6))
        bar.pack(fill="x")
        self.v_sum = tk.StringVar(value=f"Đang kiểm {len(self.ips)} thiết bị…")
        ttk.Label(bar, textvariable=self.v_sum, font=("Segoe UI", 10, "bold")).pack(side="left")
        ttk.Button(bar, text="💾 Xuất Excel", command=self.export).pack(side="right")
        ttk.Button(bar, text="⟳ Kiểm lại", command=self.run).pack(side="right", padx=4)
        ttk.Button(bar, text="🕒 Đồng bộ giờ…", command=self.open_sync).pack(side="right", padx=4)
        self.b_fix = ttk.Button(bar, text="🛠 Sửa cảnh báo…", command=self.open_fix)
        self.b_fix.pack(side="right", padx=4)
        self.v_only = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text="Chỉ hiện cảnh báo / lỗi", variable=self.v_only,
                        command=lambda: self.table.render()).pack(side="right", padx=8)
        ttk.Label(self.top, text="Kiểm tra chỉ đọc. Chỉ khi bấm \"Sửa cảnh báo\" / \"Đồng bộ giờ\" (và xác nhận) mới ghi xuống thiết bị – "
                                 "cài đặt video và giờ cũ được sao lưu trước. Đầu ghi Hikvision/Dahua: đọc thêm HDD và trạng thái "
                                 "ghi từng kênh qua API HTTP của hãng.", foreground="#555",
                  padding=(8, 0)).pack(anchor="w")
        self.prog = ttk.Progressbar(self.top, mode="determinate")
        self.prog.pack(fill="x", padx=8, pady=4)
        tf = ttk.Frame(self.top, padding=(8, 0, 8, 8))
        tf.pack(fill="both", expand=True)
        self.table = app.SortTable(tf, A.COLUMNS, {"IP": 130, "Thiết bị": 70, "Hãng / Model": 150, "Hạng mục": 100,
                                                   "Kết quả": 70, "Chi tiết": 420, "Khuyến nghị": 360},
                                   globe=app.globe, row_tag=self._tag, numeric=set())
        self.table.filter = lambda r: not self.v_only.get() or r["Kết quả"] in (A.WARN, A.ERR)
        self.table.tv.tag_configure("warn", background="#FFF4E0", foreground="#8A5300")
        self.table.tv.tag_configure("info", foreground="#555")
        self.run()

    @staticmethod
    def _tag(r):
        return {A.ERR: "off", A.WARN: "warn", A.OK: "on", A.INFO: "info"}.get(r.get("Kết quả"))

    def run(self):
        self.rows, self.sums = [], {}
        self.table.set_rows([])
        infos = [self.app.store.get(ip) for ip in self.ips]
        infos = [i for i in infos if i]
        self.prog.configure(maximum=max(1, len(infos)), value=0)
        if not infos:
            self.v_sum.set("Chưa có thiết bị nào: bấm Quét trước (thiết bị trạng thái OK được đưa vào danh sách).")
            return
        self.v_sum.set(f"Đang kiểm {len(infos)} thiết bị…")
        pool = ThreadPoolExecutor(max_workers=8)
        self.left = len(infos)
        for info in infos:
            fut = pool.submit(A.analyze_device, info, 4, True)
            fut.add_done_callback(lambda f, ip=info["ip"]: self.app.worker.call_soon(self._one, ip, f))
        pool.shutdown(wait=False)

    def _one(self, ip, fut):
        try:
            rows, s = fut.result()
        except Exception as e:      # noqa: BLE001
            info = self.app.store.get(ip) or {"ip": ip}
            rows, s = [A._row(info, "?", "Kiểm tra", A.ERR, str(e))], {}
        self.rows += rows
        self.sums[ip] = s
        self.left -= 1
        self.prog.configure(value=self.prog["maximum"] - self.left)
        if self.left == 0:
            self.rows += A.cross_checks(self.sums)
            self.v_sum.set("Xong – " + A.summarize(self.rows))
        else:
            self.v_sum.set(f"Đang kiểm… còn {self.left} thiết bị")
        try:
            self.table.set_rows(self.rows)
        except tk.TclError:
            pass

    def infos(self):
        return [i for i in (self.app.store.get(ip) for ip in self.ips) if i]

    def kind_of(self, ip):
        return (self.sums.get(ip) or {}).get("kind", "")

    def open_sync(self):
        return SyncTimeDialog(self)

    def open_fix(self):
        return FixDialog(self)

    def export(self, path=None):
        if not self.rows:
            return
        if path is None:
            path = filedialog.asksaveasfilename(parent=self.top, defaultextension=".xlsx", filetypes=[("Excel", "*.xlsx")],
                                                initialfile="PhanTichHeThong_" + dt.datetime.now().strftime("%Y%m%d_%H%M") + ".xlsx")
            if not path:
                return
        write_xlsx(path, self.table.visible(), A.COLUMNS, "Phân tích hệ thống")
        self.v_sum.set(self.v_sum.get().split("  ·  ")[0] + "  ·  Đã lưu " + os.path.basename(path))
        if not self.app.selftest:
            try:
                os.startfile(path)
            except Exception:
                pass
        return path


class CheckTree:
    """Treeview có cột ☑ đầu dòng: bấm dòng = tick/bỏ, bấm tiêu đề ☑ = tất cả."""

    def __init__(self, parent, cols, widths, height=10):
        self.checked = set()
        self.tv = ttk.Treeview(parent, columns=("chk",) + tuple(cols), show="headings", height=height, selectmode="none")
        self.tv.heading("chk", text="☑", command=lambda: self.set_all(len(self.checked) < len(self.tv.get_children())))
        self.tv.column("chk", width=30, anchor="center", stretch=False)
        for c in cols:
            self.tv.heading(c, text=c)
            self.tv.column(c, width=widths.get(c, 100), stretch=c == cols[-1])
        self.tv.bind("<Button-1>", self._click)
        self.on_change = None

    def _click(self, e):
        iid = self.tv.identify_row(e.y)
        if iid and self.tv.identify_region(e.x, e.y) == "cell":
            self.toggle(iid)
        return "break"

    def add(self, iid, values, checked=True, tags=()):
        self.tv.insert("", "end", iid=iid, values=("☑" if checked else "☐",) + tuple(values), tags=tags)
        if checked:
            self.checked.add(iid)

    def _show(self, iid):
        self.tv.set(iid, "chk", "☑" if iid in self.checked else "☐")

    def toggle(self, iid):
        (self.checked.discard if iid in self.checked else self.checked.add)(iid)
        self._show(iid)
        if self.on_change:
            self.on_change()

    def set_all(self, on):
        self.checked = set(self.tv.get_children()) if on else set()
        for iid in self.tv.get_children():
            self._show(iid)
        if self.on_change:
            self.on_change()

    def set(self, iid, col, val):
        try:
            self.tv.set(iid, col, val)
        except tk.TclError:
            pass


class TimeSourceFrame:
    """Chọn nguồn giờ: máy tính / thiết bị (đầu ghi, server) / máy chủ NTP."""

    def __init__(self, parent, app, infos, kind_of):
        self.app = app
        self.f = ttk.LabelFrame(parent, text="Nguồn giờ", padding=6)
        self.devs = infos
        nvrs = [i for i in infos if kind_of(i["ip"]) == "Đầu ghi"]
        self.labels = [f"{i['ip']}  {i.get('model', '')}" + ("  (đầu ghi)" if kind_of(i["ip"]) == "Đầu ghi" else "")
                       for i in infos]
        try:
            st = load_settings().get("time_sync") or {}
        except Exception:
            st = {}
        self.v_kind = tk.StringVar(value=st.get("kind") or ("device" if nvrs else "pc"))
        self.v_dev = tk.StringVar(value=self.labels[infos.index(nvrs[0])] if nvrs else (self.labels[0] if self.labels else ""))
        self.v_ntp = tk.StringVar(value=st.get("ntp", ""))
        self.v_tz = tk.BooleanVar(value=True)
        self.v_test = tk.StringVar()
        now = dt.datetime.now().strftime("%H:%M:%S %d/%m/%Y")
        ttk.Radiobutton(self.f, text=f"Máy tính này (giờ hiện tại {now})", value="pc",
                        variable=self.v_kind).grid(row=0, column=0, columnspan=3, sticky="w")
        ttk.Radiobutton(self.f, text="Thiết bị (đầu ghi / server ONVIF):", value="device",
                        variable=self.v_kind).grid(row=1, column=0, sticky="w")
        cb = ttk.Combobox(self.f, textvariable=self.v_dev, values=self.labels, state="readonly", width=38)
        cb.grid(row=1, column=1, sticky="w", padx=4)
        cb.bind("<<ComboboxSelected>>", lambda e: self.v_kind.set("device"))
        ttk.Radiobutton(self.f, text="Máy chủ NTP (IP / tên miền):", value="ntp",
                        variable=self.v_kind).grid(row=2, column=0, sticky="w")
        e = ttk.Entry(self.f, textvariable=self.v_ntp, width=24)
        e.grid(row=2, column=1, sticky="w", padx=4)
        e.bind("<FocusIn>", lambda ev: self.v_kind.set("ntp"))
        ttk.Button(self.f, text="Kiểm tra nguồn", command=self.test).grid(row=1, column=2, rowspan=2, padx=4)
        ttk.Checkbutton(self.f, text=f"Sửa luôn múi giờ thiết bị nếu khác máy tính ({F.tz_label(F.pc_tz_offset_s())})",
                        variable=self.v_tz).grid(row=3, column=0, columnspan=3, sticky="w", pady=(4, 0))
        ttk.Label(self.f, textvariable=self.v_test, foreground="#555").grid(row=4, column=0, columnspan=3, sticky="w")
        ttk.Label(self.f, text="NTP: thiết bị được đặt giờ ngay rồi chuyển sang tự lấy giờ từ máy chủ đó (máy chủ phải "
                               "truy cập được từ mạng camera).", foreground="#777").grid(row=5, column=0, columnspan=3, sticky="w")

    def source(self):
        k = self.v_kind.get()
        dev = self.devs[self.labels.index(self.v_dev.get())] if k == "device" and self.v_dev.get() in self.labels else None
        try:
            save_settings({"time_sync": {"kind": k, "ntp": self.v_ntp.get().strip()}})
        except Exception:
            pass
        return F.TimeSource(k, device=dev, server=self.v_ntp.get(), set_tz=self.v_tz.get())

    def test(self):
        src = self.source()
        self.v_test.set(f"Đang hỏi giờ {src.label()}…")

        def done(s):
            t = (dt.datetime.now() + s.delta).strftime("%H:%M:%S")
            self.v_test.set(f"{s.label()}: {t}, lệch {s.delta.total_seconds():+.0f} giây so với máy tính"
                            + (f" – {s.note}" if s.note else ""))
        self.app.worker.submit(src.prepare, done=done, error=lambda e: self.v_test.set(f"Lỗi: {e}"))


def _run_jobs(app, jobs, on_one, on_done, workers=8):
    """jobs: [(iid, fn)] chạy song song; on_one(iid, msg) và on_done() trên luồng giao diện."""
    def one(iid, fn):
        try:
            m = fn()
        except Exception as e:      # noqa: BLE001
            m = f"Lỗi: {e}"
        app.worker.call_soon(on_one, iid, m)

    def work():
        with ThreadPoolExecutor(max_workers=workers) as ex:
            list(ex.map(lambda j: one(*j), jobs))
    app.worker.submit(work, done=lambda _: on_done())


class SyncTimeDialog:
    """Đồng bộ giờ toàn bộ thiết bị trong cửa sổ Phân tích theo một nguồn giờ."""

    def __init__(self, aw):
        self.aw, self.app = aw, aw.app
        self.top = tk.Toplevel(aw.top)
        self.top.title("Đồng bộ giờ thiết bị")
        self.top.transient(aw.top)
        self.top.geometry("820x560")
        infos = aw.infos()
        self.infos = {i["ip"]: i for i in infos}
        self.src_f = TimeSourceFrame(self.top, self.app, infos, aw.kind_of)
        self.src_f.f.pack(fill="x", padx=8, pady=6)
        bar = ttk.Frame(self.top, padding=(8, 0))
        bar.pack(fill="x")
        ttk.Label(bar, text="Thiết bị cần đặt giờ (bấm dòng để tick / bỏ):").pack(side="left")
        ttk.Button(bar, text="Chỉ thiết bị lệch giờ", command=self.only_wrong).pack(side="right")
        ttk.Button(bar, text="Chọn tất cả", command=lambda: self.ct.set_all(True)).pack(side="right", padx=4)
        tf = ttk.Frame(self.top, padding=(8, 4))
        tf.pack(fill="both", expand=True)
        self.ct = CheckTree(tf, ("IP", "Thiết bị", "Model", "Lần kiểm trước", "Kết quả"),
                            {"IP": 110, "Thiết bị": 70, "Model": 140, "Lần kiểm trước": 200, "Kết quả": 240}, height=12)
        self.ct.tv.pack(fill="both", expand=True)
        clock = {r["IP"]: r for r in aw.rows if r["Hạng mục"] in ("Đồng hồ", "Múi giờ")}
        self.wrong = {r["IP"] for r in aw.rows if r["Hạng mục"] in ("Đồng hồ", "Múi giờ") and r["Kết quả"] == A.WARN}
        for i in infos:
            c = clock.get(i["ip"])
            self.ct.add(i["ip"], (i["ip"], aw.kind_of(i["ip"]), i.get("model", ""), c["Chi tiết"] if c else "", ""))
        self.ct.on_change = self._count
        bf = ttk.Frame(self.top, padding=8)
        bf.pack(fill="x")
        self.v_status = tk.StringVar()
        ttk.Label(bf, textvariable=self.v_status).pack(side="left")
        self.b_go = ttk.Button(bf, text="🕒 Đồng bộ giờ", command=self.go)
        self.b_go.pack(side="right")
        ttk.Button(bf, text="Đóng", command=self.top.destroy).pack(side="right", padx=4)
        self.busy = False
        self._count()

    def only_wrong(self):
        self.ct.checked = set(self.wrong)
        for iid in self.ct.tv.get_children():
            self.ct._show(iid)
        self._count()

    def _count(self):
        self.b_go.configure(text=f"🕒 Đồng bộ giờ {len(self.ct.checked)} thiết bị")

    def go(self, confirm=True):
        ips = [ip for ip in self.ct.tv.get_children() if ip in self.ct.checked]
        if not ips or self.busy:
            return
        src = self.src_f.source()
        if confirm and not self.app.confirm("Đồng bộ giờ", f"Đặt giờ {len(ips)} thiết bị theo {src.label()}?\n"
                                                           "Giờ / NTP cũ được ghi vào thư mục backup."):
            return
        self.busy = True
        self.left = len(ips)
        self.v_status.set(f"Đang đọc giờ {src.label()}…")
        folder = backup_dir()

        def prepared(s):
            self.v_status.set(f"Đang đặt giờ {len(ips)} thiết bị theo {s.label()}…" + (f" ({s.note})" if s.note else ""))
            _run_jobs(self.app, [(ip, lambda ip=ip: F.sync_time(self.infos[ip], s, folder)) for ip in ips],
                      self._one, self._done)

        def failed(e):
            self.busy = False
            self.v_status.set(f"Không đọc được nguồn giờ: {e}")
        self.app.worker.submit(src.prepare, done=prepared, error=failed)

    def _one(self, ip, msg):
        self.ct.set(ip, "Kết quả", msg)
        self.left -= 1

    def _done(self):
        self.busy = False
        res = [self.ct.tv.set(i, "Kết quả") for i in self.ct.tv.get_children() if i in self.ct.checked]
        ok = sum(1 for m in res if m.startswith(("OK", "Nguồn")))
        self.v_status.set(f"Xong: {ok}/{len(res)} thiết bị OK. Đang kiểm lại…")
        self.aw.run()


class FixDialog:
    """Danh sách việc tự sửa được (giờ, luồng video) -> tick -> ghi. Cảnh báo phải sửa tay được liệt kê riêng."""

    def __init__(self, aw):
        self.aw, self.app = aw, aw.app
        self.top = tk.Toplevel(aw.top)
        self.top.title("Sửa cảnh báo")
        self.top.transient(aw.top)
        self.top.geometry("1000x640")
        self.fixable = A.fixable(aw.rows)
        infos = aw.infos()
        self.infos = {i["ip"]: i for i in infos}
        self.v_status = tk.StringVar(value=f"Đang đọc cấu hình {len(self.fixable)} thiết bị…")
        ttk.Label(self.top, textvariable=self.v_status, font=("Segoe UI", 10, "bold"), padding=(8, 6)).pack(anchor="w")
        tf = ttk.Frame(self.top, padding=(8, 0))
        tf.pack(fill="both", expand=True)
        self.ct = CheckTree(tf, ("IP", "Hạng mục", "Hiện tại", "Sẽ đổi thành", "Kết quả"),
                            {"IP": 110, "Hạng mục": 90, "Hiện tại": 260, "Sẽ đổi thành": 260, "Kết quả": 200}, height=10)
        self.ct.tv.pack(fill="both", expand=True)
        self.ct.on_change = self._count
        self.src_f = None
        if any("clock" in k for k in self.fixable.values()):
            self.src_f = TimeSourceFrame(self.top, self.app, infos, aw.kind_of)
            self.src_f.f.pack(fill="x", padx=8, pady=4)
        manual = [r for r in aw.rows if r["Kết quả"] in (A.WARN, A.ERR) and not r.get("fix")]
        if manual:
            mf = ttk.LabelFrame(self.top, text=f"{len(manual)} cảnh báo / lỗi phải xử lý tay", padding=4)
            mf.pack(fill="x", padx=8, pady=4)
            lb = tk.Listbox(mf, height=min(5, len(manual)))
            for r in manual:
                lb.insert("end", f"{r['IP']}  {r['Hạng mục']}: {r['Chi tiết']}  →  {r['Khuyến nghị']}")
            lb.pack(fill="x")
        bf = ttk.Frame(self.top, padding=8)
        bf.pack(fill="x")
        ttk.Label(bf, text="Cài đặt video cũ được sao lưu – khôi phục ở tab Xem & điều khiển → Cài đặt video → Khôi phục.",
                  foreground="#555").pack(side="left")
        self.b_go = ttk.Button(bf, text="🛠 Sửa", command=self.go)
        self.b_go.pack(side="right")
        self.b_go.state(["disabled"])
        ttk.Button(bf, text="Đóng", command=self.top.destroy).pack(side="right", padx=4)
        self.items, self.busy, self.ready = {}, False, False
        self.app.worker.submit(self._plan, done=self._planned)

    def _plan(self):
        out, errs = [], []

        def one(ip):
            try:
                return F.plan_fixes(self.infos[ip], self.fixable[ip]), None
            except Exception as e:      # noqa: BLE001
                return [], f"{ip}: {e}"
        ips = [ip for ip in self.fixable if ip in self.infos]
        with ThreadPoolExecutor(max_workers=8) as ex:
            for items, err in ex.map(one, ips):
                out += items
                if err:
                    errs.append(err)
        return out, errs

    def _planned(self, r):
        items, errs = r
        items.sort(key=lambda it: (tuple(int(x) if x.isdigit() else 0 for x in it["ip"].split(".")), it["kind"] != "clock"))
        clock = {}
        for row in self.aw.rows:
            if row["Hạng mục"] in ("Đồng hồ", "Múi giờ") and row["Kết quả"] == A.WARN:
                clock.setdefault(row["IP"], []).append(row["Chi tiết"])
        for it in items:
            if it["kind"] == "clock" and it["ip"] in clock:
                it["before"] = "; ".join(clock[it["ip"]])
        try:
            for n, it in enumerate(items):
                iid = str(n)
                self.items[iid] = it
                self.ct.add(iid, (it["ip"], it["item"], it["before"], it["after"], ""))
        except tk.TclError:
            return
        self.ready = True
        self.v_status.set(f"{len(items)} mục sửa được – bỏ tick mục không muốn sửa." +
                          (f" Không đọc được: {'; '.join(errs)}" if errs else "") if items else
                          "Không có cảnh báo nào tự sửa được." + (f" Lỗi: {'; '.join(errs)}" if errs else ""))
        self._count()

    def _count(self):
        n = len(self.ct.checked)
        self.b_go.configure(text=f"🛠 Sửa {n} mục đã chọn")
        self.b_go.state(["!disabled"] if n and self.ready and not self.busy else ["disabled"])

    def go(self, confirm=True):
        iids = [i for i in self.ct.tv.get_children() if i in self.ct.checked]
        if not iids or self.busy:
            return
        clock = any(self.items[i]["kind"] == "clock" for i in iids)
        src = self.src_f.source() if (clock and self.src_f) else F.TimeSource()
        if confirm and not self.app.confirm("Sửa cảnh báo", f"Ghi {len(iids)} thay đổi xuống thiết bị"
                                            + (f" (giờ theo {src.label()})" if clock else "") + "?"):
            return
        self.busy = True
        self._count()
        folder = backup_dir()
        self.v_status.set("Đang sửa…")

        def start(s):
            _run_jobs(self.app, [(i, lambda i=i: F.apply_fix(self.infos[self.items[i]["ip"]], self.items[i], s, folder))
                                 for i in iids], lambda i, m: self.ct.set(i, "Kết quả", m), lambda: self._done(iids))

        def failed(e):
            self.busy = False
            self._count()
            self.v_status.set(f"Không đọc được nguồn giờ: {e}")
        if clock:
            self.app.worker.submit(src.prepare, done=start, error=failed)
        else:
            start(src)

    def _done(self, iids):
        self.busy = False
        res = [self.ct.tv.set(i, "Kết quả") for i in iids]
        ok = sum(1 for m in res if m.startswith(("OK", "Nguồn")))
        self.v_status.set(f"Xong: {ok}/{len(res)} mục OK. Cửa sổ Phân tích đang kiểm lại…")
        self._count()
        self.aw.run()


# ================================================================ CHỌN BẢN SAO LƯU HÌNH ẢNH
def backup_picker(app, ip, on_pick):
    """Danh sách bản sao lưu hình ảnh của 1 camera (cũ -> mới) để chọn bản muốn ghi lại."""
    items = O.imaging_backups(ip, backup_dir())
    win = tk.Toplevel(app.root)
    win.title(f"Bản sao lưu hình ảnh – {ip}")
    win.transient(app.root)
    if not items:
        ttk.Label(win, text="Camera này chưa có bản sao lưu (bản sao lưu được tạo tự động mỗi lần Áp dụng / Auto Focus).",
                  padding=12).pack()
        ttk.Button(win, text="Đóng", command=win.destroy).pack(pady=(0, 8))
        return win
    tv = ttk.Treeview(win, columns=("time", "note", "values"), show="headings", height=min(12, len(items)) + 1)
    for c, t, w in (("time", "Thời điểm", 130), ("note", "", 190), ("values", "Thông số chính", 460)):
        tv.heading(c, text=t)
        tv.column(c, width=w)
    for i, (p, t) in enumerate(items):
        try:
            with open(p, encoding="utf-8") as f:
                s = O.parse_imaging_settings(f.read())
            keys = [k for k in ("Brightness", "Contrast", "ColorSaturation", "Sharpness", "IrCutFilter", "WDR.Mode",
                                "BLC.Mode", "Exposure.Mode", "WB.Mode") if k in s]
            vals = ", ".join(f"{O.PARAM_LABEL.get(k, k).split(' (')[0]} {s[k]}" for k in keys)
        except Exception:
            vals = "(không đọc được)"
        note = "bản gốc (trước lần chỉnh đầu)" if i == 0 else ("gần nhất" if i == len(items) - 1 else "")
        tv.insert("", "end", iid=str(i), values=(t.strftime("%d/%m/%Y %H:%M:%S"), note, vals))
    tv.pack(fill="both", expand=True, padx=8, pady=8)
    tv.selection_set("0")

    def ok():
        sel = tv.selection()
        if sel:
            win.destroy()
            on_pick(items[int(sel[0])][0])
    bf = ttk.Frame(win, padding=(8, 0, 8, 8))
    bf.pack(fill="x")
    ttk.Button(bf, text="↶ Ghi lại bản đã chọn", command=ok).pack(side="right")
    ttk.Button(bf, text="Huỷ", command=win.destroy).pack(side="right", padx=4)
    tv.bind("<Double-1>", lambda e: ok())
    win.ok, win.tv = ok, tv
    return win


# ================================================================ THÊM NGUỒN VIDEO (OBS / WEBCAM / URL)
def add_source_dialog(app, parent=None):
    """Webcam / USB / OBS Virtual Camera · OBS qua mediamtx (SRT / RTMP) · URL trực tiếp -> danh sách camera dùng chung."""
    import qc_sources as SRC
    win = tk.Toplevel(parent or app.root)
    win.title("Thêm nguồn video (OBS / Webcam / URL)")
    win.transient(parent or app.root)
    win.resizable(False, False)
    f = ttk.Frame(win, padding=10)
    f.pack(fill="both", expand=True)
    v_kind = tk.StringVar(value="webcam")
    v_dev, v_host, v_path = tk.StringVar(), tk.StringVar(value="127.0.0.1"), tk.StringVar(value="obs")
    v_push, v_read, v_url, v_name = tk.StringVar(value="srt"), tk.StringVar(value="rtsp"), tk.StringVar(), tk.StringVar()
    v_status = tk.StringVar()
    r = 0

    def head(text, value):
        nonlocal r
        ttk.Radiobutton(f, text=text, value=value, variable=v_kind, command=lambda: update()).grid(row=r, column=0, columnspan=4,
                                                                                         sticky="w", pady=(8, 2))
        r += 1

    head("① Webcam / USB / OBS Virtual Camera", "webcam")
    cb = ttk.Combobox(f, textvariable=v_dev, state="readonly", width=44)
    cb.grid(row=r, column=1, columnspan=2, sticky="w", padx=(20, 4))

    def find_devices():
        v_status.set("Đang tìm webcam / OBS Virtual Camera…")

        def done(names):
            if not win.winfo_exists():
                return
            cb.configure(values=names)
            if names and v_dev.get() not in names:
                v_dev.set(next((n for n in names if SRC.is_obs_virtualcam(n)), names[0]))
            v_status.set(f"Tìm thấy {len(names)} thiết bị video." if names else
                         "Không thấy webcam. OBS: bấm 'Start Virtual Camera' rồi bấm Tìm lại.")
        app.worker.submit(SRC.list_webcams, done=done, error=lambda e: v_status.set(f"Lỗi tìm webcam: {e}"))
    ttk.Button(f, text="⟳ Tìm lại", command=find_devices).grid(row=r, column=3, sticky="w")
    r += 1
    ttk.Label(f, text="OBS: menu Tools / nút 'Start Virtual Camera' -> chọn 'OBS Virtual Camera'.", foreground="#777"
              ).grid(row=r, column=1, columnspan=3, sticky="w", padx=(20, 0))
    r += 1

    head("② OBS qua mediamtx (OBS đẩy SRT hoặc RTMP lên mediamtx, app đọc lại)", "mediamtx")
    mf = ttk.Frame(f)
    mf.grid(row=r, column=1, columnspan=3, sticky="w", padx=(20, 0))
    ttk.Label(mf, text="IP máy chạy mediamtx:").grid(row=0, column=0, sticky="w")
    ttk.Entry(mf, textvariable=v_host, width=18).grid(row=0, column=1, sticky="w", padx=4)
    ttk.Label(mf, text="Đường dẫn:").grid(row=0, column=2, sticky="w", padx=(8, 0))
    ttk.Entry(mf, textvariable=v_path, width=12).grid(row=0, column=3, sticky="w", padx=4)
    ttk.Label(mf, text="OBS đẩy bằng:").grid(row=1, column=0, sticky="w", pady=(4, 0))
    pf = ttk.Frame(mf)
    pf.grid(row=1, column=1, columnspan=3, sticky="w", pady=(4, 0))
    for val, lbl in (("srt", "SRT (cổng 8890)"), ("rtmp", "RTMP (cổng 1935)")):
        ttk.Radiobutton(pf, text=lbl, value=val, variable=v_push, command=lambda: update()).pack(side="left", padx=(0, 8))
    ttk.Label(pf, text="· App đọc bằng:").pack(side="left")
    for val, lbl in (("rtsp", "RTSP 8554"), ("rtmp", "RTMP 1935")):
        ttk.Radiobutton(pf, text=lbl, value=val, variable=v_read, command=lambda: update()).pack(side="left", padx=(4, 0))
    obs_txt = tk.Text(mf, height=4, width=70, font=("Consolas", 9), background="#F4F6F8")
    obs_txt.grid(row=2, column=0, columnspan=4, sticky="w", pady=(4, 0))
    ttk.Button(mf, text="📋 Chép cấu hình OBS", command=lambda: (win.clipboard_clear(),
                                                                win.clipboard_append(obs_txt.get("1.0", "end").strip()))
               ).grid(row=3, column=0, sticky="w", pady=(2, 0))
    r += 1

    head("③ URL luồng trực tiếp (rtsp:// rtmp:// http:// udp://)", "url")
    ttk.Entry(f, textvariable=v_url, width=60).grid(row=r, column=1, columnspan=3, sticky="w", padx=(20, 0))
    r += 1

    head("④ Video (file .mp4 / .mkv / .avi / .mov…) – phát lặp lại", "file")
    v_file, v_file_audio = tk.StringVar(), tk.BooleanVar(value=True)
    ff = ttk.Frame(f)
    ff.grid(row=r, column=1, columnspan=3, sticky="w", padx=(20, 0))
    ttk.Entry(ff, textvariable=v_file, width=50).pack(side="left")

    def browse():
        from tkinter import filedialog
        p = filedialog.askopenfilename(parent=win, filetypes=[("Video", "*.mp4 *.mkv *.avi *.mov *.ts *.flv *.wmv"),
                                                               ("Tất cả", "*.*")])
        if p:
            v_file.set(p)
            v_kind.set("file")
    ttk.Button(ff, text="Chọn file…", command=browse).pack(side="left", padx=4)
    ttk.Checkbutton(ff, text="Có âm thanh của file", variable=v_file_audio).pack(side="left", padx=4)
    r += 1

    head("⑤ Màn hình máy tính (quay 1 màn hình làm nguồn phát)", "screen")
    sf = ttk.Frame(f)
    sf.grid(row=r, column=1, columnspan=3, sticky="w", padx=(20, 0))
    import qc_liveview as LV
    mons = LV.ordered(LV.monitors())
    mon_labels = [LV.monitor_label(m, mons) for m in mons]
    v_mon = tk.StringVar(value=mon_labels[-1] if mon_labels else "")
    ttk.Label(sf, text="Màn hình:").grid(row=0, column=0, sticky="w")
    ttk.Combobox(sf, textvariable=v_mon, values=mon_labels, state="readonly", width=34).grid(row=0, column=1, sticky="w",
                                                                                           padx=4)
    v_block = tk.BooleanVar(value=True)
    ttk.Checkbutton(sf, text="Không cho cửa sổ Live View vào màn hình này", variable=v_block).grid(
        row=0, column=2, sticky="w", padx=(8, 0))
    ttk.Label(sf, text="Âm thanh:").grid(row=1, column=0, sticky="w", pady=(4, 0))
    NO_AUDIO = "Không có âm thanh"
    v_audio = tk.StringVar(value=NO_AUDIO)
    cb_audio = ttk.Combobox(sf, textvariable=v_audio, values=[NO_AUDIO], state="readonly", width=46)
    cb_audio.grid(row=1, column=1, columnspan=2, sticky="w", padx=4, pady=(4, 0))
    audio_names = {}
    v_audio_hint = tk.StringVar()
    ttk.Label(sf, textvariable=v_audio_hint, foreground="#777", wraplength=520, justify="left").grid(
        row=2, column=0, columnspan=3, sticky="w")

    def find_audio():
        def done(devs):
            if not win.winfo_exists():                 # hộp đã đóng trước khi tìm xong
                return
            audio_names.clear()
            labels = [NO_AUDIO]
            for d in devs:
                lab = (f"Âm thanh Windows – {d}" if SRC.is_windows_mix(d) else f"Sound card – {d}")
                audio_names[lab] = d
                labels.append(lab)
            cb_audio.configure(values=labels)
            mix = [x for x in labels if x.startswith("Âm thanh Windows")]
            v_audio_hint.set("" if mix else "Muốn lấy âm thanh Windows (tiếng đang phát trên máy): bật 'Stereo Mix' ở "
                                             "Sound -> Recording rồi mở lại hộp này. Sound card: chọn Line-in / Mic.")
        app.worker.submit(SRC.list_audio_inputs, done=done, error=lambda e: v_audio_hint.set(f"Lỗi tìm âm thanh: {e}"))
    r += 1
    ttk.Separator(f).grid(row=r, column=0, columnspan=4, sticky="ew", pady=8)
    r += 1
    ttk.Label(f, text="Tên hiển thị:").grid(row=r, column=0, sticky="w")
    ttk.Entry(f, textvariable=v_name, width=30).grid(row=r, column=1, columnspan=2, sticky="w", padx=(20, 0))
    r += 1
    ttk.Label(f, textvariable=v_status, foreground="#1F4E78", wraplength=560, justify="left").grid(
        row=r, column=0, columnspan=4, sticky="w", pady=(6, 0))
    r += 1

    def build():
        k = v_kind.get()
        if k == "webcam":
            if not v_dev.get():
                raise ValueError("Chưa chọn webcam (bấm Tìm lại)")
            return SRC.make_source("webcam", SRC.webcam_url(v_dev.get()), v_name.get())
        if k == "mediamtx":
            obs, url = SRC.mediamtx_urls(v_host.get(), v_path.get(), v_push.get(), v_read.get())
            note = " · ".join(f"{a}: {b}" for a, b in obs.items())
            return SRC.make_source("mediamtx", url, v_name.get() or f"OBS {v_path.get().strip() or 'obs'}", note)
        if k == "file":
            src = SRC.make_source("file", v_file.get(), v_name.get())
            if not v_file_audio.get():
                src["audio"] = {}
            return src
        if k == "screen":
            if v_mon.get() not in mon_labels:
                raise ValueError("Chưa chọn màn hình")
            mon = mons[mon_labels.index(v_mon.get())]
            dev = audio_names.get(v_audio.get())
            audio = {"kind": "dshow", "device": dev} if dev else {}
            return SRC.make_screen_source(mon, v_name.get() or v_mon.get().split(" ")[0] + " " +
                                          v_mon.get().split(" ")[1], audio, v_block.get())
        return SRC.make_source("url", v_url.get(), v_name.get())

    def update(*a):
        try:
            obs, url = SRC.mediamtx_urls(v_host.get() or "?", v_path.get(), v_push.get(), v_read.get())
            txt = (f"OBS -> Settings -> Stream -> Service: Custom…\n  Server:     {obs['Server']}\n"
                   f"  Stream Key: {obs['Stream Key']}\nApp đọc từ mediamtx: {url}")
        except ValueError as e:
            txt = str(e)
        obs_txt.configure(state="normal")
        obs_txt.delete("1.0", "end")
        obs_txt.insert("1.0", txt)
        obs_txt.configure(state="disabled")
    for v in (v_host, v_path):
        v.trace_add("write", update)

    def test():
        try:
            src = build()
        except ValueError as e:
            return v_status.set(f"⚠ {e}")
        v_status.set(f"Đang thử {src['main_uri']} …")
        app.worker.submit(SRC.probe, src["main_uri"], done=lambda res: v_status.set(("✔ " if res[0] else "✖ ") + res[1]),
                          error=lambda e: v_status.set(f"✖ {e}"))

    def ok():
        try:
            src = build()
        except ValueError as e:
            return v_status.set(f"⚠ {e}")
        app.store.upsert(src)
        app.store.save()
        win.result = src
        if hasattr(app, "set_status"):
            app.set_status(f"Đã thêm nguồn video {src['model']} ({src['ip']})")
        win.destroy()

    bf = ttk.Frame(f)
    bf.grid(row=r, column=0, columnspan=4, sticky="e", pady=(8, 0))
    ttk.Button(bf, text="🔍 Thử kết nối", command=test).pack(side="left", padx=4)
    ttk.Button(bf, text="✔ Thêm vào danh sách", command=ok).pack(side="left", padx=4)
    ttk.Button(bf, text="Huỷ", command=win.destroy).pack(side="left")
    update()
    find_devices()
    win.result = None
    find_audio()
    win.v = {"kind": v_kind, "dev": v_dev, "host": v_host, "path": v_path, "push": v_push, "read": v_read,
             "url": v_url, "name": v_name, "status": v_status, "file": v_file, "file_audio": v_file_audio,
             "mon": v_mon, "block": v_block, "audio": v_audio}
    win.mon_labels, win.audio_names = mon_labels, audio_names
    win.ok, win.test, win.build, win.obs_txt, win.find_devices = ok, test, build, obs_txt, find_devices
    return win
