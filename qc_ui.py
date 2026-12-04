# -*- coding: utf-8 -*-
"""Phần giao diện dùng chung: sắp xếp nhiều cột, xuất Excel, bảng SortTable (có cột ☑ chọn),
Worker chạy nền an toàn với tkinter, hộp thoại thêm camera tay."""
import datetime as dt
import ipaddress
import os
import queue
import re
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
def _col(i):
    s, i = "", i + 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def _sheet_xml(rows, columns):
    def cell(ref, v, st=0):
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return f'<c r="{ref}" s="{st}"><v>{v}</v></c>'
        return f'<c r="{ref}" s="{st}" t="inlineStr"><is><t xml:space="preserve">{escape(str(v))}</t></is></c>'

    data = [columns] + [[i + 1] + [r.get(c, "") for c in columns[1:]] for i, r in enumerate(rows)]
    widths = [max(6, min(40, max(len(str(row[ci])) for row in data) + 2)) for ci in range(len(columns))]
    last = f"{_col(len(columns) - 1)}{len(data)}"
    out = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
           '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><cols>']
    out += [f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>' for i, w in enumerate(widths)]
    out.append("</cols><sheetData>")
    for ri, row in enumerate(data):
        out.append(f'<row r="{ri + 1}">' + "".join(cell(f"{_col(ci)}{ri + 1}", v, 1 if ri == 0 else 0)
                                                 for ci, v in enumerate(row)) + "</row>")
    out.append(f'</sheetData><autoFilter ref="A1:{last}"/></worksheet>')
    return "".join(out), len(data)


def write_xlsx_multi(path, sheets):
    """Một file nhiều sheet: sheets = [(tên, cột, dòng)]. Mỗi sheet: hàng tiêu đề đóng băng + autofilter.
    Cột đầu luôn là STT (đánh số tự động)."""
    styles = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
              '<fonts count="2"><font><sz val="10"/><name val="Arial"/></font><font><b/><sz val="10"/><color rgb="FFFFFFFF"/><name val="Arial"/></font></fonts>'
              '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
              '<fill><patternFill patternType="solid"><fgColor rgb="FF1F4E78"/><bgColor indexed="64"/></patternFill></fill></fills>'
              '<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>'
              '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
              '<cellXfs count="2"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
              '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/></cellXfs>'
              '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')
    names, used = [], set()
    for name, _, _ in sheets:
        n = re.sub(r"[\\/?*\[\]:]", "_", str(name))[:31] or "Sheet"
        base, k = n, 2
        while n.lower() in used:
            n = f"{base[:28]}_{k}"
            k += 1
        used.add(n.lower())
        names.append(n)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                   + "".join(f'<Override PartName="/xl/worksheets/sheet{i + 1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                             for i in range(len(sheets))) + "</Types>")
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        defined = []
        rels = []
        for i, (name, columns, rows) in enumerate(sheets):
            xml, nrows = _sheet_xml(rows, columns)
            z.writestr(f"xl/worksheets/sheet{i + 1}.xml", xml)
            t = escape(names[i])
            defined.append(f'<definedName name="_xlnm._FilterDatabase" localSheetId="{i}" hidden="1">'
                           f"'{t}'!$A$1:${_col(len(columns) - 1)}${nrows}</definedName>")
            rels.append(f'<Relationship Id="rId{i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i + 1}.xml"/>')
        rels.append(f'<Relationship Id="rId{len(sheets) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>')
        z.writestr("xl/workbook.xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
                   + "".join(f'<sheet name="{escape(n)}" sheetId="{i + 1}" r:id="rId{i + 1}"/>' for i, n in enumerate(names))
                   + "</sheets><definedNames>" + "".join(defined) + "</definedNames></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   + "".join(rels) + "</Relationships>")
        z.writestr("xl/styles.xml", styles)


def write_xlsx(path, rows, columns, title="Danh sách"):
    write_xlsx_multi(path, [(title, columns, rows)])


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
                     on_select=None, on_double=None, on_check=None, numeric=NUMERIC_COLS, height=None, on_menu=None):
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
            self.on_menu = on_menu
            self.tv.bind("<Button-3>", self._menu)

        def _menu(self, e):
            """Chuột phải dòng: chọn dòng đó rồi gọi on_menu(dòng, sự_kiện)."""
            item = self.tv.identify_row(e.y)
            if not item or not self.on_menu:
                return
            self.tv.selection_set(item)
            r = self.row_of(item)
            if r:
                self.on_menu(r, e)

        def set_hidden(self, cols):
            """Ẩn/hiện cột (vd 'Căn cứ', 'Nguồn MAC')."""
            self.tv.configure(displaycolumns=[c for c in self.view if c not in set(cols)])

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


# ---------------------------------------------------------------- nhập nhiều dải IP + dải đã lưu (dùng chung 2 tab)
class SavedRanges:
    """Danh sách dải đã lưu [{text, name}] dùng chung cho tab Quét và tab Ping (lưu trong settings)."""

    def __init__(self, items, save_fn=None):
        self.items = [dict(text=i.get("text", ""), name=i.get("name", "")) for i in (items or []) if i.get("text")]
        self.save_fn = save_fn
        self._listeners = []

    def subscribe(self, fn):
        self._listeners.append(fn)

    def _changed(self):
        if self.save_fn:
            self.save_fn(self.items)
        for fn in list(self._listeners):
            try:
                fn()
            except Exception:
                pass

    def add(self, text, name=""):
        text = text.strip()
        if not text:
            return
        for it in self.items:
            if it["text"] == text:
                it["name"] = name or it["name"]
                break
        else:
            self.items.append({"text": text, "name": name})
        self._changed()

    def remove(self, idxs):
        self.items = [it for i, it in enumerate(self.items) if i not in set(idxs)]
        self._changed()


def make_range_input(tk, ttk):
    from qc_report import range_summary, saved_line

    class RangeInput:
        """Ô nhiều dòng (mỗi dòng một dải, '# tên' cuối dòng) + dòng đếm sống + danh sách dải đã lưu có ô tick."""

        def __init__(self, parent, saved, text="", height=5):
            self.saved = saved
            self.checked = set()
            self.frame = ttk.Frame(parent)
            left = ttk.Frame(self.frame)
            left.grid(row=0, column=0, sticky="nw")
            box = ttk.Frame(left)
            box.pack(anchor="w")
            self.text = tk.Text(box, width=40, height=height, font=("Consolas", 10), undo=True)
            sb = ttk.Scrollbar(box, orient="vertical", command=self.text.yview)
            self.text.configure(yscrollcommand=sb.set)
            self.text.pack(side="left")
            sb.pack(side="left", fill="y")
            self.text.insert("1.0", text)
            self.v_count = tk.StringVar()
            self.lbl = tk.Label(left, textvariable=self.v_count, anchor="w", justify="left", wraplength=360,
                                fg="#555")
            self.lbl.pack(anchor="w", fill="x")
            self.b_excel = ttk.Button(left, text="📂 Nạp IP từ Excel…", command=self.import_dialog)
            self.b_excel.pack(anchor="w", pady=(2, 0))
            self.text.bind("<KeyRelease>", lambda e: self.update_count())
            self.text.bind("<<Paste>>", lambda e: self.text.after(10, self.update_count))
            right = ttk.Frame(self.frame)
            right.grid(row=0, column=1, sticky="nw", padx=(8, 0))
            ttk.Label(right, text="Dải đã lưu (tick để quét cùng):").pack(anchor="w")
            tf = ttk.Frame(right)
            tf.pack(anchor="w")
            self.tv = ttk.Treeview(tf, columns=("chk", "name", "text"), show="headings", height=height - 1,
                                   selectmode="extended")
            for c, t, w in (("chk", "☑", 30), ("name", "Tên", 80), ("text", "Dải", 170)):
                self.tv.heading(c, text=t)
                self.tv.column(c, width=w, anchor="center" if c == "chk" else "w", stretch=c == "text")
            sb2 = ttk.Scrollbar(tf, orient="vertical", command=self.tv.yview)
            self.tv.configure(yscrollcommand=sb2.set)
            self.tv.pack(side="left")
            sb2.pack(side="left", fill="y")
            self.tv.bind("<ButtonRelease-1>", self._click)
            self.tv.heading("chk", command=lambda: self.set_all(len(self.checked) < len(self.saved.items)))
            bf = ttk.Frame(right)
            bf.pack(anchor="w", pady=(2, 0))
            for txt, fn in (("Chọn tất cả", lambda: self.set_all(True)), ("Bỏ chọn", lambda: self.set_all(False)),
                            ("Lưu dải này", self.save_current), ("Xoá", self.delete_selected)):
                ttk.Button(bf, text=txt, command=fn).pack(side="left", padx=(0, 2))
            saved.subscribe(self.refresh)
            self.refresh()

        # --- dữ liệu ---
        def typed(self):
            return self.text.get("1.0", "end").strip()

        def get_text(self):
            """Nội dung ô nhập + các dải đã lưu đang tick."""
            lines = [self.typed()] + [saved_line(it) for i, it in enumerate(self.saved.items) if i in self.checked]
            return "\n".join(l for l in lines if l)

        def set_text(self, t):
            self.text.delete("1.0", "end")
            self.text.insert("1.0", t)
            self.update_count()

        def update_count(self):
            msg, err = range_summary(self.get_text())
            self.v_count.set(msg if msg != "0 dải, 0 địa chỉ" else "Chưa nhập dải IP")
            self.lbl.configure(fg="#C62828" if err else "#555")
            return not err

        # --- danh sách đã lưu ---
        def refresh(self):
            self.checked = {i for i in self.checked if i < len(self.saved.items)}
            self.tv.delete(*self.tv.get_children())
            for i, it in enumerate(self.saved.items):
                self.tv.insert("", "end", iid=str(i), values=("☑" if i in self.checked else "☐", it["name"], it["text"]))
            self.update_count()

        def _click(self, e):
            item = self.tv.identify_row(e.y)
            if item and self.tv.identify_column(e.x) == "#1":
                i = int(item)
                self.checked.symmetric_difference_update({i})
                self.refresh()

        def set_all(self, on):
            self.checked = set(range(len(self.saved.items))) if on else set()
            self.refresh()

        def tick(self, idxs):
            self.checked = set(idxs)
            self.refresh()

        def save_current(self):
            for raw in self.typed().splitlines():
                line = raw.strip()
                if not line or line.startswith("#"):
                    continue
                body, _, name = line.partition("#")
                self.saved.add(body.strip(), name.strip())

        def delete_selected(self):
            sel = [int(i) for i in self.tv.selection()]
            if sel:
                self.saved.remove(sel)

        # --- nạp từ Excel ---
        def import_file(self, path):
            """Thêm IP đọc từ file vào cuối ô nhập (không xoá dải đang có). Trả (số_IP, số_ô_bỏ_qua, lỗi)."""
            from qc_report import ip_lines_from_tables, read_table_file
            try:
                text, n, skipped = ip_lines_from_tables(read_table_file(path),
                                                        os.path.splitext(os.path.basename(path))[0])
            except Exception as e:      # noqa: BLE001 – file hỏng / không phải Excel
                return 0, 0, str(e) or e.__class__.__name__
            if n:
                cur = self.typed()
                self.set_text(cur + "\n" + text if cur else text)
            return n, skipped, ""

        def import_dialog(self):
            from tkinter import filedialog, messagebox
            top = self.frame.winfo_toplevel()
            fp = filedialog.askopenfilename(parent=top, title="Chọn file Excel có danh sách IP",
                                            filetypes=[("Excel / CSV", "*.xlsx *.xlsm *.csv *.txt"),
                                                       ("Tất cả", "*.*")])
            if not fp:
                return
            n, skipped, err = self.import_file(fp)
            name = os.path.basename(fp)
            if err:
                messagebox.showerror("Nạp IP từ Excel", f"Không đọc được {name}:\n{err}", parent=top)
            elif not n:
                messagebox.showwarning("Nạp IP từ Excel", f"Không tìm thấy địa chỉ IP nào trong {name}.\n"
                                       "Cần một cột tiêu đề 'IP' (hoặc các ô ghi IP dạng 192.168.1.10).", parent=top)
            else:
                extra = f"\nBỏ qua {skipped} ô trong cột IP không phải địa chỉ IP." if skipped else ""
                messagebox.showinfo("Nạp IP từ Excel", f"Đã thêm {n} địa chỉ IP từ {name} vào ô dải IP.{extra}",
                                    parent=top)

    return RangeInput
