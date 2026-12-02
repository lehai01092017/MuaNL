# -*- coding: utf-8 -*-
"""Phần giao diện dùng chung: sắp xếp nhiều cột, xuất Excel, bảng SortTable (có cột ☑ chọn),
Worker chạy nền an toàn với tkinter, hộp thoại thêm camera tay."""
import datetime as dt
import ipaddress
import os
import queue
import threading
import webbrowser
import zipfile
from concurrent.futures import ThreadPoolExecutor
from xml.sax.saxutils import escape

NUMERIC_COLS = {"STT", "Cổng ONVIF", "Phản hồi (ms)", "TB (ms)", "Mất (%)", "TTL"}
CHECK_COL = "☑"


def ip_key(ip):
    try:
        return int(ipaddress.ip_address(ip))
    except ValueError:
        return 0


# ---------------------------------------------------------------- sắp xếp nhiều cột
def sort_rows(rows, keys, numeric=NUMERIC_COLS):
    """keys: [(cột, giảm_dần), ...] – phần tử đầu là ưu tiên cao nhất. Ô trống luôn nằm cuối."""
    out = sorted(rows, key=lambda r: ip_key(r.get("IP", "")))   # mặc định / phân định cuối: theo IP
    for col, rev in reversed(keys):
        def k(r, c=col):
            v = r.get(c, "")
            if c == "IP":
                return ip_key(v)
            if c in numeric:
                try:
                    return float(v)
                except (TypeError, ValueError):
                    return float("-inf")
            return str(v).lower()
        filled = [r for r in out if r.get(col, "") not in ("", None)]
        blank = [r for r in out if r.get(col, "") in ("", None)]
        out = sorted(filled, key=k, reverse=rev) + blank
    return out


# ---------------------------------------------------------------- xuất Excel (.xlsx, không cần thư viện)
def write_xlsx(path, rows, columns, title="Danh sách"):
    def cell(ref, v, s=0):
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return f'<c r="{ref}" s="{s}"><v>{v}</v></c>'
        return f'<c r="{ref}" s="{s}" t="inlineStr"><is><t xml:space="preserve">{escape(str(v))}</t></is></c>'

    def col(i):
        s, i = "", i + 1
        while i:
            i, r = divmod(i - 1, 26)
            s = chr(65 + r) + s
        return s

    data = [columns] + [[i + 1] + [r.get(c, "") for c in columns[1:]] for i, r in enumerate(rows)]
    widths = [max(6, min(40, max(len(str(row[ci])) for row in data) + 2)) for ci in range(len(columns))]
    last = f"{col(len(columns) - 1)}{len(data)}"
    sheet = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
             '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
             '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><cols>']
    sheet += [f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>' for i, w in enumerate(widths)]
    sheet.append("</cols><sheetData>")
    for ri, row in enumerate(data):
        sheet.append(f'<row r="{ri + 1}">' + "".join(cell(f"{col(ci)}{ri + 1}", v, 1 if ri == 0 else 0)
                                                    for ci, v in enumerate(row)) + "</row>")
    sheet.append(f'</sheetData><autoFilter ref="A1:{last}"/></worksheet>')
    styles = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
              '<fonts count="2"><font><sz val="10"/><name val="Arial"/></font><font><b/><sz val="10"/><color rgb="FFFFFFFF"/><name val="Arial"/></font></fonts>'
              '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
              '<fill><patternFill patternType="solid"><fgColor rgb="FF1F4E78"/><bgColor indexed="64"/></patternFill></fill></fills>'
              '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
              '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
              '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
              '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/></cellXfs>'
              '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')
    t = escape(title[:31])
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                   '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/></Types>')
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr("xl/workbook.xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
                   f'<sheet name="{t}" sheetId="1" r:id="rId1"/></sheets>'
                   f'<definedNames><definedName name="_xlnm._FilterDatabase" localSheetId="0" hidden="1">\'{t}\'!$A$1:${col(len(columns) - 1)}${len(data)}</definedName></definedNames></workbook>')
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
                   '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>')
        z.writestr("xl/styles.xml", styles)
        z.writestr("xl/worksheets/sheet1.xml", "".join(sheet))


# ---------------------------------------------------------------- chọn / bỏ chọn (logic thuần, test được)
class Selection:
    """Tập IP đã tick. toggle_all chỉ áp dụng cho các dòng đang hiển thị."""

    def __init__(self):
        self.ips = set()

    def toggle(self, ip):
        if ip in self.ips:
            self.ips.discard(ip)
        else:
            self.ips.add(ip)

    def set_all(self, visible_ips, on):
        if on:
            self.ips.update(visible_ips)
        else:
            self.ips.difference_update(visible_ips)

    def all_on(self, visible_ips):
        return bool(visible_ips) and all(ip in self.ips for ip in visible_ips)

    def toggle_all(self, visible_ips):
        on = not self.all_on(visible_ips)
        self.set_all(visible_ips, on)
        return on

    def keep_only(self, existing):
        self.ips &= set(existing)


# ---------------------------------------------------------------- bảng
def make_sort_table(tk, ttk, filedialog):
    """Tạo lớp SortTable gắn với tkinter đã import (tránh import tkinter khi chạy dòng lệnh)."""

    class SortTable:
        """Bảng kết quả. Cột IP có quả cầu: di chuột hiện bàn tay, bấm để mở web.
        Bấm tiêu đề để sắp xếp (bấm nhiều cột = sắp theo nhiều cột); nhấp đúp dòng cũng mở web.
        check=True: cột ☑ đầu bảng, bấm ô để chọn từng dòng, bấm tiêu đề ☑ để chọn/bỏ tất cả."""

        def __init__(self, parent, columns, widths, row_tag=None, globe=None, check=False,
                     on_select=None, on_double=None, on_check=None, numeric=NUMERIC_COLS, height=None):
            self.columns = columns                                   # dùng khi xuất Excel
            self.check, self.globe, self.numeric = check, globe, numeric
            self.selection = Selection()
            self.on_select, self.on_double_cb, self.on_check = on_select, on_double, on_check
            if check:
                self.view = [CHECK_COL] + [c for c in columns if c != "STT"]
            else:
                self.view = [c for c in columns if c not in ("STT", "IP")]
            self.rows, self.keys, self.shown, self.filter, self.row_tag = [], [], [], None, row_tag
            frame = ttk.Frame(parent)
            frame.pack(fill="both", expand=True)
            kw = {"height": height} if height else {}
            self.tv = ttk.Treeview(frame, columns=self.view, show="headings" if check else "tree headings", **kw)
            if not check:
                self.tv.heading("#0", text="IP", command=lambda: self.click_header("IP"))
                self.tv.column("#0", width=widths.get("IP", 150), stretch=False, anchor="w")
            for c in self.view:
                self.tv.heading(c, text=c, command=lambda c=c: self.click_header(c))
                self.tv.column(c, width=widths.get(c, 36 if c == CHECK_COL else 110),
                               anchor="center" if c == CHECK_COL else "w", stretch=c != CHECK_COL)
            self.tv.tag_configure("on", foreground="#1B7F2A")
            self.tv.tag_configure("off", foreground="#C62828", background="#FDECEA")
            self.tv.tag_configure("checked", background="#E8F1FB")
            sb = ttk.Scrollbar(frame, orient="vertical", command=self.tv.yview)
            self.tv.configure(yscrollcommand=sb.set)
            sb.pack(side="right", fill="y")
            self.tv.pack(side="left", fill="both", expand=True)
            self.tv.bind("<Motion>", self.on_motion)
            self.tv.bind("<Leave>", lambda e: self.tv.configure(cursor=""))
            self.tv.bind("<ButtonRelease-1>", self.on_click)
            self.tv.bind("<Double-1>", self.on_double)
            self.tv.bind("<<TreeviewSelect>>", self._selected)

        # --- mở web / chọn ---
        def _ip_cell(self, e):
            return (not self.check and self.tv.identify_row(e.y) and self.tv.identify_column(e.x) == "#0"
                    and self.tv.identify_region(e.x, e.y) in ("tree", "cell"))

        def _check_cell(self, e):
            return (self.check and self.tv.identify_row(e.y) and self.tv.identify_column(e.x) == "#1"
                    and self.tv.identify_region(e.x, e.y) == "cell")

        def on_motion(self, e):
            self.tv.configure(cursor="hand2" if self._ip_cell(e) or self._check_cell(e) else "")

        def row_of(self, item):
            try:
                return self.shown[int(item)]
            except (ValueError, IndexError):
                return None

        def open_row(self, item):
            r = self.row_of(item)
            if r:
                webbrowser.open(r.get("_web") or f"http://{r['IP']}")

        def on_click(self, e):
            if self._ip_cell(e):
                self.open_row(self.tv.identify_row(e.y))
            elif self._check_cell(e):
                r = self.row_of(self.tv.identify_row(e.y))
                if r:
                    self.selection.toggle(r["IP"])
                    self.render()
                    if self.on_check:
                        self.on_check()

        def on_double(self, e):
            item = self.tv.identify_row(e.y)
            if not item or self._ip_cell(e) or self._check_cell(e) or self.tv.identify_region(e.x, e.y) != "cell":
                return
            if self.on_double_cb:
                self.on_double_cb(self.row_of(item))
            else:
                self.open_row(item)

        def _selected(self, e=None):
            if self.on_select:
                sel = self.tv.selection()
                self.on_select(self.row_of(sel[0]) if sel else None)

        def current(self):
            sel = self.tv.selection()
            return self.row_of(sel[0]) if sel else None

        def select_ip(self, ip):
            for i, r in enumerate(self.shown):
                if r.get("IP") == ip:
                    self.tv.selection_set(str(i))
                    self.tv.see(str(i))
                    return True
            return False

        # --- chọn nhiều ---
        def visible_ips(self):
            return [r["IP"] for r in self.visible()]

        def set_all(self, on):
            self.selection.set_all(self.visible_ips(), on)
            self.render()
            if self.on_check:
                self.on_check()

        def checked(self):
            return [r for r in self.rows if r.get("IP") in self.selection.ips]

        # --- sắp xếp ---
        def click_header(self, col):
            if col == CHECK_COL:
                self.selection.toggle_all(self.visible_ips())
                self.render()
                if self.on_check:
                    self.on_check()
                return
            if self.keys and self.keys[0][0] == col:
                self.keys[0] = (col, not self.keys[0][1])             # bấm lại cột chính: đảo chiều
            else:
                self.keys = ([(col, False)] + [k for k in self.keys if k[0] != col])[:4]
            self.render()

        def reset_sort(self):
            self.keys = []
            self.render()

        def set_rows(self, rows):
            self.rows = list(rows)
            if self.check:
                self.selection.keep_only(r["IP"] for r in self.rows)
            self.render()

        def add_row(self, row):
            self.rows.append(row)

        def update_row(self, ip, **fields):
            for r in self.rows:
                if r.get("IP") == ip:
                    r.update(fields)
            for i, r in enumerate(self.shown):
                if r.get("IP") == ip and self.tv.exists(str(i)):
                    self.tv.item(str(i), values=self._values(r))

        def visible(self):
            return sort_rows([r for r in self.rows if self.filter is None or self.filter(r)], self.keys, self.numeric)

        def _values(self, r):
            out = []
            for c in self.view:
                if c == CHECK_COL:
                    out.append("☑" if r.get("IP") in self.selection.ips else "☐")
                else:
                    out.append(r.get(c, ""))
            return out

        def render(self):
            def mark(c):
                for i, (k, rev) in enumerate(self.keys):
                    if k == c:
                        return f"  {'▼' if rev else '▲'}{i + 1 if len(self.keys) > 1 else ''}"
                return ""
            if not self.check:
                self.tv.heading("#0", text="IP" + mark("IP"))
            for c in self.view:
                if c == CHECK_COL:
                    self.tv.heading(c, text="☑" if self.selection.all_on(self.visible_ips()) else "☐")
                else:
                    self.tv.heading(c, text=c + mark(c))
            top = self.tv.yview()[0]
            cur = self.current()
            cur_ip = cur.get("IP") if cur else None
            self.tv.delete(*self.tv.get_children())
            self.shown = self.visible()
            for i, r in enumerate(self.shown):
                tags = []
                if self.row_tag and self.row_tag(r):
                    tags.append(self.row_tag(r))
                if self.check and r.get("IP") in self.selection.ips:
                    tags.append("checked")
                kw = {"text": " " + r.get("IP", "")}
                if not self.check and self.globe is not None:
                    kw["image"] = self.globe
                self.tv.insert("", "end", iid=str(i), values=self._values(r), tags=tuple(tags), **kw)
            self.tv.yview_moveto(top)
            if cur_ip:
                for i, r in enumerate(self.shown):
                    if r.get("IP") == cur_ip:
                        self.tv.selection_set(str(i))
                        break

        def export(self, title, prefix, path=None):
            if not self.rows:
                return None
            if path is None:
                name = prefix + dt.datetime.now().strftime("%Y%m%d_%H%M") + ".xlsx"
                path = filedialog.asksaveasfilename(defaultextension=".xlsx", initialfile=name,
                                                    filetypes=[("Excel", "*.xlsx")])
            if path:
                write_xlsx(path, self.visible(), self.columns, title)
                try:
                    os.startfile(path)
                except Exception:
                    pass
                return path
            return None

    return SortTable


# ---------------------------------------------------------------- chạy nền
class Worker:
    """Chạy hàm ở thread nền, gọi callback trên thread giao diện (qua root.after)."""

    def __init__(self, root, workers=16):
        self.root = root
        self.q = queue.Queue()
        self.pool = ThreadPoolExecutor(max_workers=workers)
        self.serial = ThreadPoolExecutor(max_workers=1)     # lệnh điều khiển phải đúng thứ tự (Move rồi Stop)
        self.root.after(80, self._poll)

    def submit(self, fn, *args, done=None, error=None, serial=False, **kw):
        def run():
            try:
                r = fn(*args, **kw)
                if done:
                    self.q.put((done, (r,)))
            except Exception as e:      # noqa: BLE001 – báo lỗi lên giao diện
                if error:
                    self.q.put((error, (e,)))
        return (self.serial if serial else self.pool).submit(run)

    def call_soon(self, fn, *args):
        """Gọi `fn(*args)` trên thread giao diện (dùng được từ thread nền)."""
        self.q.put((fn, args))

    def thread(self, fn, *args):
        t = threading.Thread(target=fn, args=args, daemon=True)
        t.start()
        return t

    def _poll(self):
        try:
            for _ in range(200):
                fn, args = self.q.get_nowait()
                try:
                    fn(*args)
                except Exception:
                    import traceback
                    traceback.print_exc()
        except queue.Empty:
            pass
        try:
            self.root.after(80, self._poll)
        except Exception:
            pass


# ---------------------------------------------------------------- hộp thoại thêm camera tay
def add_camera_dialog(tk, ttk, root, on_ok):
    win = tk.Toplevel(root)
    win.title("Thêm camera tay")
    win.transient(root)
    win.resizable(False, False)
    f = ttk.Frame(win, padding=14)
    f.pack()
    vals = {k: tk.StringVar(value=v) for k, v in (("ip", ""), ("port", "80"), ("user", "admin"), ("pw", ""))}
    for i, (k, lbl) in enumerate((("ip", "IP:"), ("port", "Cổng ONVIF:"), ("user", "User:"), ("pw", "Mật khẩu:"))):
        ttk.Label(f, text=lbl).grid(row=i, column=0, sticky="w", pady=2)
        e = ttk.Entry(f, textvariable=vals[k], width=28, show="•" if k == "pw" else "")
        e.grid(row=i, column=1, sticky="w", pady=2)
        if i == 0:
            e.focus_set()
    msg = tk.StringVar()
    ttk.Label(f, textvariable=msg, foreground="#C62828").grid(row=4, column=0, columnspan=2, sticky="w")

    def ok():
        try:
            ipaddress.ip_address(vals["ip"].get().strip())
            port = int(vals["port"].get())
        except ValueError:
            msg.set("IP hoặc cổng không hợp lệ")
            return
        on_ok(vals["ip"].get().strip(), port, vals["user"].get().strip(), vals["pw"].get())
        win.destroy()

    b = ttk.Frame(f)
    b.grid(row=5, column=0, columnspan=2, sticky="e", pady=(10, 0))
    ttk.Button(b, text="Thêm", command=ok).pack(side="left", padx=4)
    ttk.Button(b, text="Huỷ", command=win.destroy).pack(side="left")
    win.bind("<Return>", lambda e: ok())
    win.grab_set()
    return win
