# -*- coding: utf-8 -*-
"""Thẻ "Bắt & lọc gói tin" trong tab "Ping và Tìm kiếm": bắt gói (Npcap) hoặc Nghe + Dò, lọc kiểu Wireshark,
danh sách thiết bị (MAC, IP, hãng, tên/model) để tìm thiết bị theo IP / MAC / tên."""
import collections
import datetime as dt
import os
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

import qc_capture as C
from qc_ui import write_xlsx_multi

DEV_COLS = [("MAC", 135), ("IP", 190), ("Hãng (MAC)", 110), ("Tên / Model", 220), ("Giao thức", 230), ("Số gói", 60),
            ("Lần cuối", 70)]
PKT_COLS = [("STT", 55), ("Thời gian", 95), ("MAC nguồn", 130), ("IP nguồn", 110), ("IP đích", 110), ("Giao thức", 95),
            ("Độ dài", 55), ("Thông tin", 600)]
MAX_PACKETS = 200000
MAX_SHOWN = 3000
QUICK = [("Camera tự khai", "sadp or onvif or dahua or dhcp or lldp"), ("ARP", "arp"), ("DHCP", "dhcp"),
         ("RTSP / HTTP", "rtsp or http")]


class CaptureTab:
    def __init__(self, parent_nb, app, arp=None):
        self.app, self.arp = app, arp or (lambda: {})
        self.frame = ttk.Frame(parent_nb, padding=6)
        parent_nb.add(self.frame, text=" Bắt & lọc gói tin ")
        self.packets = []
        self.inbox = collections.deque()
        self.book = C.DeviceBook()
        self.backend = None
        self.flt = lambda p: True
        self.shown = 0
        self.seq = 0
        self._dev_dirty = False

        # ---- hàng 1: cách bắt ----
        cf = ttk.LabelFrame(self.frame, text="Bắt gói tin", padding=6)
        cf.pack(fill="x")
        self.has_npcap = bool(C.npcap())
        mode = ("Npcap: bắt toàn bộ gói như Wireshark (ARP, DHCP, LLDP, MAC mọi thiết bị)" if self.has_npcap else
                "Chưa cài Npcap → chế độ NGHE + DÒ: camera / đầu ghi tự khai IP, MAC, model (kể cả khác dải IP). "
                "Cài Npcap (npcap.com) để bắt đầy đủ như Wireshark.")
        ttk.Label(cf, text=mode, foreground="#1F4E78" if self.has_npcap else "#8A5300").grid(row=0, column=0, columnspan=8,
                                                                                         sticky="w")
        ttk.Label(cf, text="Card mạng:").grid(row=1, column=0, sticky="w", pady=(4, 0))
        self.ifaces = self._ifaces()
        self.v_if = tk.StringVar(value=self.ifaces[0][0] if self.ifaces else "")
        ttk.Combobox(cf, textvariable=self.v_if, values=[x[0] for x in self.ifaces], state="readonly",
                     width=58).grid(row=1, column=1, sticky="w", padx=4, pady=(4, 0))
        self.v_bpf = tk.StringVar()
        if self.has_npcap:
            ttk.Label(cf, text="Lọc khi bắt (BPF, tuỳ chọn):").grid(row=1, column=2, sticky="w", padx=(10, 0))
            ttk.Entry(cf, textvariable=self.v_bpf, width=26).grid(row=1, column=3, sticky="w", padx=4)
        bf = ttk.Frame(cf)
        bf.grid(row=2, column=0, columnspan=8, sticky="w", pady=(6, 0))
        self.b_start = ttk.Button(bf, text="▶ Bắt đầu", command=self.start)
        self.b_stop = ttk.Button(bf, text="■ Dừng", command=self.stop, state="disabled")
        self.b_probe = ttk.Button(bf, text="📡 Gửi gói dò (camera tự khai)", command=self.probe)
        for b in (self.b_start, self.b_stop, self.b_probe):
            b.pack(side="left", padx=(0, 4))
        for txt, fn in (("📋 Thêm bảng ARP máy này", self.add_arp), ("📂 Mở file .pcap…", self.open_pcap),
                        ("💾 Lưu .pcap…", self.save_pcap), ("📊 Xuất Excel…", self.export), ("🗑 Xoá", self.clear)):
            ttk.Button(bf, text=txt, command=fn).pack(side="left", padx=(0, 4))

        # ---- hàng 2: lọc / tìm ----
        ff = ttk.Frame(self.frame, padding=(0, 6, 0, 2))
        ff.pack(fill="x")
        ttk.Label(ff, text="Lọc / tìm (IP, MAC, tên, giao thức…):").pack(side="left")
        self.v_flt = tk.StringVar()
        self.e_flt = tk.Entry(ff, textvariable=self.v_flt, width=56, font=("Consolas", 10))
        self.e_flt.pack(side="left", padx=4)
        self.e_flt.bind("<Return>", lambda e: self.apply_filter())
        ttk.Button(ff, text="Lọc", command=self.apply_filter).pack(side="left")
        for txt, f in QUICK:
            ttk.Button(ff, text=txt, command=lambda f=f: self.set_filter(f)).pack(side="left", padx=(6, 0))
        ttk.Button(ff, text="✕ Bỏ lọc", command=lambda: self.set_filter("")).pack(side="left", padx=(6, 0))
        self.v_ferr = tk.StringVar(value=C.FILTER_HELP)
        self.l_ferr = ttk.Label(self.frame, textvariable=self.v_ferr, foreground="#777")
        self.l_ferr.pack(anchor="w")

        # ---- thiết bị / gói / chi tiết ----
        pw = ttk.PanedWindow(self.frame, orient="vertical")
        pw.pack(fill="both", expand=True, pady=(4, 0))
        df = ttk.LabelFrame(pw, text="Thiết bị phát hiện (bấm 1 dòng = lọc theo thiết bị đó)", padding=2)
        pw.add(df, weight=2)
        self.tv_dev = self._tree(df, DEV_COLS, 7)
        self.tv_dev.bind("<<TreeviewSelect>>", self._dev_pick)
        pf = ttk.LabelFrame(pw, text="Gói tin", padding=2)
        pw.add(pf, weight=3)
        self.tv_pkt = self._tree(pf, PKT_COLS, 10)
        self.tv_pkt.bind("<<TreeviewSelect>>", self._pkt_pick)
        for tag, color in (("ARP", "#FAF0D7"), ("DHCP", "#E3F1FB"), ("SADP", "#E5F6E5"), ("WS-Discovery", "#E5F6E5"),
                           ("Dahua dò", "#E5F6E5"), ("ICMP", "#F3E8FA"), ("LLDP", "#EDEDED")):
            self.tv_pkt.tag_configure(tag, background=color)
        detf = ttk.Frame(pw)
        pw.add(detf, weight=1)
        self.txt = tk.Text(detf, height=7, font=("Consolas", 9), wrap="none")
        self.txt.pack(fill="both", expand=True)
        self.v_status = tk.StringVar(value="Bấm ▶ Bắt đầu, hoặc 📂 mở file .pcap của Wireshark.")
        ttk.Label(self.frame, textvariable=self.v_status).pack(anchor="w", pady=(2, 0))
        self.frame.after(300, self._pump)

    # ------------------------------------------------------------ dựng
    def _tree(self, parent, cols, height):
        f = ttk.Frame(parent)
        f.pack(fill="both", expand=True)
        tv = ttk.Treeview(f, columns=[c for c, _ in cols], show="headings", height=height, selectmode="browse")
        for c, w in cols:
            tv.heading(c, text=c)
            tv.column(c, width=w, anchor="e" if c in ("STT", "Số gói", "Độ dài") else "w",
                      stretch=c in ("Thông tin", "Giao thức", "Tên / Model"))
        sb = ttk.Scrollbar(f, orient="vertical", command=tv.yview)
        tv.configure(yscrollcommand=sb.set)
        tv.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        return tv

    def _ifaces(self):
        """[(nhãn, tên thiết bị Npcap hoặc IP để nghe)]."""
        if self.has_npcap:
            try:
                return [(f"{(d or n)[:60]}  {', '.join(ips)}".strip(), n) for n, d, ips in C.npcap_devices()]
            except OSError:
                return []
        return [(f"{ip}", ip) for ip in C.local_ipv4()] + [("Tất cả card mạng (0.0.0.0)", "0.0.0.0")]

    def _if_value(self):
        return dict(self.ifaces).get(self.v_if.get(), "0.0.0.0")

    # ------------------------------------------------------------ bắt / dừng
    def start(self):
        if self.backend:
            return
        try:
            if self.has_npcap:
                b = C.NpcapCapture(self._if_value(), self.v_bpf.get())
            else:
                b = C.ProbeListener(self._if_value(), arp=self.arp)
            b.start(self.inbox.append, on_error=lambda m: self.app.worker.call_soon(self._error, m))
        except (OSError, ValueError) as e:
            return self.v_status.set(f"Không bắt được: {e}")
        self.backend = b
        self.b_start.state(["disabled"])
        self.b_stop.state(["!disabled"])
        if isinstance(b, C.ProbeListener):
            note = f"Đang nghe cổng {', '.join(map(str, b.opened))}" + (
                f" (không mở được: {', '.join(str(p) for p, _ in b.failed)})" if b.failed else "")
            self.v_status.set(note + ". Đã gửi gói dò lần đầu.")
            self.probe()
        else:
            self.v_status.set("Đang bắt gói tin…")

    def stop(self):
        if self.backend:
            self.backend.stop()
            self.backend = None
        self.b_start.state(["!disabled"])
        self.b_stop.state(["disabled"])
        self.v_status.set(self._count_text() + " · đã dừng.")

    def _error(self, msg):
        self.stop()
        self.v_status.set(f"Lỗi bắt gói: {msg}")

    def probe(self):
        """Gửi gói dò SADP / ONVIF / SSDP / Dahua để thiết bị tự trả lời."""
        b = self.backend
        if isinstance(b, C.ProbeListener):
            sent = b.send_probes()
        else:
            tmp = C.ProbeListener(self._if_value() if not self.has_npcap else "0.0.0.0", listen={}, arp=self.arp)
            try:
                tmp.start(self.inbox.append)
                sent = tmp.send_probes()
                self.frame.after(4000, tmp.stop)
            except OSError as e:
                return self.v_status.set(f"Không gửi được gói dò: {e}")
        self.v_status.set(f"Đã gửi gói dò: {', '.join(sent)} – thiết bị trả lời sẽ hiện trong danh sách.")

    def close(self):
        if self.backend:
            self.backend.stop()

    # ------------------------------------------------------------ nhận gói (luồng giao diện)
    def _pump(self):
        try:
            n = 0
            new = []
            while self.inbox and n < 5000:
                new.append(self.inbox.popleft())
                n += 1
            if new:
                self.add_packets(new)
        finally:
            try:
                self.frame.after(300, self._pump)
            except tk.TclError:
                pass

    def add_packets(self, pkts):
        for p in pkts:
            self.seq += 1
            p["no"] = self.seq
            self.packets.append(p)
            self.book.add(p)
        if len(self.packets) > MAX_PACKETS:
            del self.packets[:len(self.packets) - MAX_PACKETS]
        for p in pkts:
            if self.flt(p):
                self._insert(p)
        self._trim()
        self.render_devices()
        self.v_status.set(self._count_text() + (" · đang bắt…" if self.backend else ""))

    def _insert(self, p):
        self.tv_pkt.insert("", "end", iid=str(p["no"]), tags=(p.get("app") or p.get("proto"),), values=(
            p["no"], time.strftime("%H:%M:%S", time.localtime(p["ts"])) + f".{int(p['ts'] % 1 * 1000):03d}",
            p.get("src_mac", ""), p.get("src_ip", ""), p.get("dst_ip", ""), p.get("app") or p.get("proto"),
            p.get("length", ""), p.get("info", "")))
        self.shown += 1

    def _trim(self):
        kids = self.tv_pkt.get_children()
        if len(kids) > MAX_SHOWN:
            self.tv_pkt.delete(*kids[:len(kids) - MAX_SHOWN])

    def _count_text(self):
        return (f"Đã nhận {len(self.packets)} gói · hiện {len(self.tv_pkt.get_children())} gói khớp lọc · "
                f"{len(self.book.dev)} thiết bị")

    # ------------------------------------------------------------ lọc
    def set_filter(self, text):
        self.v_flt.set(text)
        self.apply_filter()

    def apply_filter(self):
        try:
            f = C.compile_filter(self.v_flt.get())
        except ValueError as e:
            self.e_flt.configure(background="#FADBD8")
            self.v_ferr.set(f"⚠ {e}   ·   {C.FILTER_HELP}")
            self.l_ferr.configure(foreground="#B03A2E")
            return False
        self.e_flt.configure(background="#D5F5E3" if self.v_flt.get().strip() else "white")
        self.v_ferr.set(C.FILTER_HELP)
        self.l_ferr.configure(foreground="#777")
        self.flt = f
        self.tv_pkt.delete(*self.tv_pkt.get_children())
        match = [p for p in self.packets if f(p)]
        for p in match[-MAX_SHOWN:]:
            self._insert(p)
        self.render_devices()
        self.v_status.set(self._count_text())
        return True

    def render_devices(self):
        rows = self.book.rows()
        if self.v_flt.get().strip():                              # chỉ thiết bị có gói khớp lọc
            macs, ips = set(), set()
            for iid in self.tv_pkt.get_children():
                p = self.packets_by_no(int(iid))
                if p:
                    macs.update(x for x in (p.get("src_mac"), p.get("dev_mac")) if x)
                    ips.update(x for x in (p.get("src_ip"), p.get("dev_ip")) if x)
            rows = [r for r in rows if r["MAC"] in macs or set(r["_ips"]) & ips]
        rows.sort(key=lambda r: (-r["Số gói"], r["MAC"]))
        sel = self.tv_dev.selection()
        self.tv_dev.delete(*self.tv_dev.get_children())
        for i, r in enumerate(rows):
            self.tv_dev.insert("", "end", iid=r["MAC"] or f"ip{i}:{r['IP']}", values=[r[c] for c, _ in DEV_COLS])
        if sel and self.tv_dev.exists(sel[0]):
            self.tv_dev.selection_set(sel[0])
        self.dev_rows = rows

    def packets_by_no(self, no):
        if not self.packets:
            return None
        i = no - self.packets[0]["no"]
        return self.packets[i] if 0 <= i < len(self.packets) and self.packets[i]["no"] == no else None

    def _dev_pick(self, e=None):
        sel = self.tv_dev.selection()
        if not sel:
            return
        r = next((r for r in getattr(self, "dev_rows", []) if (r["MAC"] or "") == sel[0] or
                  sel[0].endswith(":" + r["IP"])), None)
        if not r:
            return
        f = f"mac=={r['MAC']}" if r["MAC"] else " or ".join(f"ip=={i}" for i in r["_ips"])
        if self.v_flt.get().strip() != f:
            self.v_flt.set(f)
            self.apply_filter()

    def _pkt_pick(self, e=None):
        sel = self.tv_pkt.selection()
        p = self.packets_by_no(int(sel[0])) if sel else None
        self.txt.delete("1.0", "end")
        if p:
            self.txt.insert("1.0", C.describe(p))

    # ------------------------------------------------------------ file / bảng ARP / xuất
    def add_arp(self):
        try:
            table = self.arp() or {}
        except Exception as e:      # noqa: BLE001
            return self.v_status.set(f"Không đọc được bảng ARP: {e}")
        now = time.time()
        for ip, mac in table.items():
            self.book.add({"ts": now, "proto": "ARP-table", "app": "Bảng ARP", "dev_ip": ip, "dev_mac": mac,
                           "dev_name": ""})
        self.render_devices()
        self.v_status.set(f"Đã thêm {len(table)} cặp IP–MAC từ bảng ARP của máy này. " + self._count_text())

    def load_pcap(self, path):
        frames = C.read_pcap(path)
        self.add_packets([C.parse_frame(d, ts, link) for ts, d, link in frames])
        return len(frames)

    def open_pcap(self, path=None):
        path = path or filedialog.askopenfilename(parent=self.frame, filetypes=[("Wireshark", "*.pcap *.pcapng *.cap"),
                                                                                ("Tất cả", "*.*")])
        if not path:
            return
        try:
            n = self.load_pcap(path)
        except (OSError, ValueError) as e:
            return self.v_status.set(f"Không mở được {os.path.basename(path)}: {e}")
        self.v_status.set(f"Đã mở {os.path.basename(path)}: {n} gói. " + self._count_text())

    def save_pcap(self, path=None):
        pk = [p for p in self.packets if p.get("raw")]
        if not pk:
            return self.v_status.set("Chưa có gói tin gốc để lưu (chế độ Nghe + Dò chỉ xuất được Excel).")
        path = path or filedialog.asksaveasfilename(parent=self.frame, defaultextension=".pcap",
                                                    filetypes=[("pcap", "*.pcap")],
                                                    initialfile=f"BatGoi_{dt.datetime.now():%Y%m%d_%H%M}.pcap")
        if not path:
            return
        n = C.write_pcap(path, pk)
        self.v_status.set(f"Đã lưu {n} gói vào {os.path.basename(path)} (mở bằng Wireshark được).")
        return path

    def export(self, path=None):
        path = path or filedialog.asksaveasfilename(parent=self.frame, defaultextension=".xlsx",
                                                    filetypes=[("Excel", "*.xlsx")],
                                                    initialfile=f"TimThietBi_{dt.datetime.now():%Y%m%d_%H%M}.xlsx")
        if not path:
            return
        dev_cols = [c for c, _ in DEV_COLS]
        pk_cols = [c for c, _ in PKT_COLS if c != "STT"] + ["MAC đích", "Thiết bị khai báo"]
        pk_rows = []
        for iid in self.tv_pkt.get_children():
            v = dict(zip([c for c, _ in PKT_COLS], self.tv_pkt.item(iid, "values")))
            p = self.packets_by_no(int(iid)) or {}
            v["MAC đích"] = p.get("dst_mac", "")
            v["Thiết bị khai báo"] = " ".join(x for x in (p.get("dev_ip"), p.get("dev_mac"), p.get("dev_name")) if x)
            pk_rows.append(v)
        write_xlsx_multi(path, [("Thiet_bi", dev_cols, getattr(self, "dev_rows", [])), ("Goi_tin", pk_cols, pk_rows)])
        self.v_status.set(f"Đã xuất {os.path.basename(path)}.")
        if not getattr(self.app, "selftest", False):
            try:
                os.startfile(path)
            except Exception:
                pass
        return path

    def clear(self):
        if self.packets and not getattr(self.app, "selftest", False) and \
                not messagebox.askyesno("Xoá", "Xoá toàn bộ gói tin và danh sách thiết bị đã bắt?", parent=self.frame):
            return
        self.packets.clear()
        self.book.clear()
        self.tv_pkt.delete(*self.tv_pkt.get_children())
        self.render_devices()
        self.txt.delete("1.0", "end")
        self.v_status.set(self._count_text())
