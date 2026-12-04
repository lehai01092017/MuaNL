# -*- coding: utf-8 -*-
"""`QuetCamera.py --selftest <thư_mục>`: mở app với camera giả, chạy lần lượt các bước giao diện,
chụp cửa sổ sau mỗi bước (NN_ten_buoc.png), ghi selftest.json rồi tự thoát (mã 0 = đạt).
Thiết lập dùng thư mục tạm (QUETCAMERA_HOME) nên không đụng vào thiết lập thật."""
import json
import os
import shutil
import tempfile
import time
import traceback

MOCKS = []


def main(out_dir, run_gui):
    out_dir = os.path.abspath(out_dir)
    os.makedirs(out_dir, exist_ok=True)
    home = tempfile.mkdtemp(prefix="qc_selftest_")
    os.environ["QUETCAMERA_HOME"] = home
    from qc_mock import start_mock_set
    from qc_store import CameraStore, save_settings
    try:
        cams = start_mock_set(os.path.join(home, "media"))
    except Exception as e:
        _write(out_dir, [{"buoc": "khởi tạo camera giả", "dat": False, "loi": repr(e)}])
        return 2
    MOCKS[:] = cams
    store = CameraStore()
    for c in cams:
        store.upsert(c.info(), notify=False)
    save_settings({"cameras": store.to_settings(), "geometry": "1366x820+10+10", "cam_range": "127.0.0.21-25",
                   "cam_creds": "", "tab": 0})
    try:
        code = run_gui(out_dir)
    finally:
        for c in cams:
            try:
                c.stop()
            except Exception:
                pass
        shutil.rmtree(home, ignore_errors=True)
    return code


def _write(out_dir, results):
    ok = all(r["dat"] for r in results) and bool(results)
    with open(os.path.join(out_dir, "selftest.json"), "w", encoding="utf-8") as f:
        json.dump({"dat": ok, "buoc": results}, f, ensure_ascii=False, indent=1)
    return ok


def run(app, out_dir):
    Runner(app, out_dir, MOCKS).start()


class Check(Exception):
    pass


def expect(cond, msg):
    if not cond:
        raise Check(msg)


class Runner:
    def __init__(self, app, out_dir, mocks):
        self.app, self.out, self.mocks = app, out_dir, mocks
        self.root = app.root
        self.results = []
        self.n = 0
        self.steps = [(name[8:], getattr(self, name)) for name in sorted(dir(self)) if name.startswith("step_")]
        only = [x.strip() for x in os.environ.get("QC_SELFTEST_ONLY", "").split(",") if x.strip()]
        if only:      # chỉ chạy bước có tên chứa một trong các chữ này (+ bước 01 nạp camera)
            self.steps = [(n, f) for n, f in self.steps if f.__name__.startswith("step_01") or any(o in n for o in only)]
        self.extra_windows = []

    # --- lịch chạy: mỗi bước là generator, yield số giây cần chờ ---
    def start(self):
        self.root.lift()
        self.root.attributes("-topmost", True)
        self._next()

    def _next(self):
        if not self.steps:
            return self._finish()
        name, fn = self.steps.pop(0)
        self.n += 1
        self.cur = {"buoc": name, "dat": False, "loi": ""}
        self.t0 = time.time()
        try:
            self.gen = fn()
        except Exception as e:
            return self._fail(e)
        self._resume()

    def _resume(self):
        try:
            wait = next(self.gen)
        except StopIteration:
            self.cur["dat"] = True
            self.cur["giay"] = round(time.time() - self.t0, 1)
            return self._shot()
        except Exception as e:
            return self._fail(e)
        self.root.after(int(float(wait or 0) * 1000), self._resume)

    def _fail(self, e):
        self.cur["dat"] = False
        self.cur["loi"] = str(e) if isinstance(e, Check) else "".join(traceback.format_exception_only(type(e), e)).strip()
        if not isinstance(e, Check):
            self.cur["chi_tiet"] = traceback.format_exc()[-1500:]
        self._shot()

    def _shot(self):
        self.root.update_idletasks()
        self.root.update()
        win = getattr(self, "shot_window", None) or self.root
        self.shot_window = None
        fname = f"{self.n:02d}_{self.cur['buoc']}.png"
        try:
            from PIL import ImageGrab
            x, y = win.winfo_rootx(), win.winfo_rooty()
            w, h = win.winfo_width(), win.winfo_height()
            img = ImageGrab.grab(bbox=(x, y, x + w, y + h), all_screens=True)
            img.save(os.path.join(self.out, fname))
            ext = img.getextrema()
            self.cur["anh"] = fname
            self.cur["anh_trong"] = all(lo == hi for lo, hi in ext) if isinstance(ext[0], tuple) else ext[0] == ext[1]
        except Exception as e:
            self.cur["anh_loi"] = repr(e)
        self.results.append(self.cur)
        self.root.after(200, self._next)

    def _finish(self):
        ok = _write(self.out, self.results)
        self.app.selftest_code = 0 if ok else 1
        for w in self.extra_windows:
            try:
                w.destroy()
            except Exception:
                pass
        try:
            self.app.close()
        except Exception:
            pass
        for m in getattr(self, "extra_mocks", []):
            try:
                m.stop()
            except Exception:
                pass
        self.root.destroy()

    # --- tiện ích chờ ---
    def wait_until(self, cond, timeout=15.0, step=0.2, msg="hết thời gian chờ"):
        t0 = time.time()
        while not cond():
            if time.time() - t0 > timeout:
                raise Check(msg)
            yield step

    def mock(self, kind=None, ptz=None, fisheye=False):
        for m in self.mocks:
            if fisheye and m.model == "FE-360":
                return m
            if not fisheye and m.model != "FE-360" and (kind is None or m.kind == kind) and (ptz is None or m.has_ptz == ptz):
                return m
        raise Check(f"không có camera giả {kind}")

    def select_tab(self, frame):
        self.app.nb.select(frame)
        self.root.update()

    # ================================================================ CÁC BƯỚC
    def step_01_tab_quet(self):
        self.app.nb.select(0)
        yield 0.5
        expect(len(self.app.store) == len(self.mocks), f"danh sách camera có {len(self.app.store)}/{len(self.mocks)}")

    def step_02_hinh_anh_chon_tat_ca(self):
        t = self.app.tabs["imaging"]
        self.select_tab(t.frame)
        yield 0.3
        expect(len(t.table.rows) == len(self.mocks), "bảng Hình ảnh thiếu camera")
        t.table.set_all(True)
        expect(len(t.checked_ips()) == len(self.mocks), "Chọn tất cả không chọn hết")
        t.table.set_all(False)
        expect(not t.checked_ips(), "Bỏ chọn tất cả không bỏ hết")
        t.table.click_header("☑")                 # bấm tiêu đề cột ☑
        expect(len(t.checked_ips()) == len(self.mocks), "bấm tiêu đề ☑ không chọn hết")
        m = self.mock("motor")
        t.table.select_ip(m.host)
        yield from self.wait_until(lambda: t.loaded_ip == m.host and t.params["Brightness"].get_value() == 50,
                                   msg="không đọc được thông số camera")
        yield 1.2                                  # chờ ảnh chụp

    def step_03_ap_dung_3_thong_so(self):
        t = self.app.tabs["imaging"]
        for m in self.mocks:
            m.clear()
        t.params["Brightness"].set_value(65)
        t.params["Brightness"].apply.set(True)
        t.params["Sharpness"].set_value(40)
        t.params["Sharpness"].apply.set(True)
        t.params["IrCutFilter"].set_value("ON")
        t.params["IrCutFilter"].apply.set(True)
        t.apply_checked()
        yield from self.wait_until(lambda: getattr(t, "pending", 1) == 0, msg="Áp dụng chưa xong")
        from qc_onvif import parse_imaging_settings
        for m in self.mocks:
            sets = [parse_imaging_settings(b) for b in m.bodies("SetImagingSettings")]
            expect(len(sets) == 1, f"{m.host}: gửi {len(sets)} lệnh Set")
            expect(set(sets[0]) <= {"Brightness", "Sharpness", "IrCutFilter"}, f"{m.host}: gửi thừa trường {sets[0]}")
            expect(m.imaging["Brightness"] == 65, f"{m.host}: độ sáng chưa đổi")
            res = t.results.get(m.host, "")
            expect(res.startswith("OK"), f"{m.host}: kết quả '{res}'")
        expect("IrCut" in t.results[self.mock("fixed", ptz=True).host], "camera không IrCut phải báo Không hỗ trợ IrCut")
        yield 0.3

    def step_04_khoi_phuc_va_excel(self):
        t = self.app.tabs["imaging"]
        t.restore()
        yield from self.wait_until(lambda: getattr(t, "pending", 1) == 0, msg="Khôi phục chưa xong")
        for m in self.mocks:
            expect(m.imaging["Brightness"] == 50, f"{m.host}: Khôi phục không trả độ sáng về 50")
        path = os.path.join(self.out, "thong_so_hinh_anh.xlsx")
        if os.path.exists(path):
            os.remove(path)
        t.export(path)
        yield from self.wait_until(lambda: os.path.exists(path), msg="không xuất được Excel")
        yield 0.3

    def step_05_auto_focus(self):
        t = self.app.tabs["imaging"]
        t.table.set_all(True)
        t.autofocus_checked()
        yield from self.wait_until(lambda: getattr(t, "pending", 1) == 0, msg="Auto Focus chưa xong")
        r = t.results
        expect("ONVIF" in r[self.mock("motor").host], "motor: " + r[self.mock("motor").host])
        expect("CGI" in r[self.mock("dahua").host], "dahua: " + r[self.mock("dahua").host])
        expect("CGI" in r[self.mock("vivotek").host], "vivotek: " + r[self.mock("vivotek").host])
        expect(r[self.mock("fixed", ptz=True).host].startswith("Không hỗ trợ"), "fixed phải báo không hỗ trợ")
        yield 0.3

    def step_06_xem_ptz(self):
        t = self.app.tabs["view"]
        self.select_tab(t.frame)
        m = self.mock("fixed", ptz=True)
        t.list.selection_set(m.host)
        yield from self.wait_until(lambda: t.ip == m.host and t.preset_list, msg="không tải được preset PTZ")
        m.clear()
        t.ptz_press(1, 0)                 # giữ nút →
        yield 0.4
        t.ptz_release()                   # nhả nút
        yield from self.wait_until(lambda: "Stop" in m.actions(), msg="nhả nút PTZ không gửi Stop")
        acts = m.actions()
        expect(acts.index("ContinuousMove") < acts.index("Stop"), f"thứ tự lệnh PTZ sai: {acts}")
        t.presets.selection_set(1)
        t.goto_preset()
        yield from self.wait_until(lambda: "GotoPreset" in m.actions(), msg="không gọi được preset")
        yield from self.wait_until(lambda: t.grid.frames_ok() == 1, msg="không có hình luồng chính")
        expect(t.ptz_box.winfo_ismapped(), "khung PTZ phải hiện với camera PTZ")

    def step_07_mat_ca_1P(self):
        t = self.app.tabs["view"]
        m = self.mock(fisheye=True)
        t.list.selection_set(m.host)
        yield from self.wait_until(lambda: t.ip == m.host, msg="không chọn được camera mắt cá")
        expect(not t.ptz_box.winfo_ismapped(), "camera không PTZ phải ẩn khung PTZ")
        t.v_fe.set(True)
        t.v_mode.set(t.v_mode.get())
        t.fe_changed()
        import qc_fisheye as F
        t.v_mode.set(F.MODE_LABEL["1P"])
        t.fe_changed()
        yield from self.wait_until(lambda: t.grid.frames_ok() == 1, msg="mắt cá không có hình")
        yield 1.0
        cfg = self.app.fisheye[m.host]
        expect(cfg["enabled"] and cfg["mode"] == "1P", "cấu hình mắt cá chưa lưu")
        expect(cfg.get("cx") is not None and abs(cfg["cx"] - 0.5) < 0.03 and abs(cfg["r"] - 0.46) < 0.03,
               f"tự dò vòng tròn sai: {cfg.get('cx')}, {cfg.get('cy')}, {cfg.get('r')}")

    def step_08_mat_ca_4R(self):
        t = self.app.tabs["view"]
        import qc_fisheye as F
        t.v_mode.set(F.MODE_LABEL["4R"])
        t.fe_changed()
        yield 1.2
        expect(self.app.fisheye[self.mock(fisheye=True).host]["mode"] == "4R", "không đổi được chế độ 4R")
        expect(t.grid.frames_ok() == 1, "4R không có hình")

    def _live(self, n):
        t = self.app.tabs["live"]
        self.select_tab(t.frame)
        t.set_grid(n)
        ips = [m.host for m in self.mocks]
        for i in range(n):
            t.grid.assign(i, ips[i % len(ips)])
        yield from self.wait_until(lambda: t.grid.frames_ok() >= n, timeout=25,
                                   msg=f"lưới {n}: chỉ {t.grid.frames_ok()}/{n} ô có hình")
        cells = len(t.grid.layout())
        expect(cells == n, f"lưới {n} có {cells} ô")
        yield 0.6

    def step_09_live_1(self):
        yield from self._live(1)

    def step_10_live_4(self):
        yield from self._live(4)

    def step_11_live_16(self):
        t = self.app.tabs["live"]
        yield from self._live(16)
        expect(t.grid.stream_of(0) == "sub", "16 ô phải dùng luồng phụ")

    def step_12_live_64(self):
        yield from self._live(64)

    def _top(self, w):
        self.extra_windows.append(w.top)
        w.top.attributes("-topmost", True)

    def step_13_tach_giu_bo_cuc(self):
        t = self.app.tabs["live"]
        t.set_grid(16)
        for i, m in enumerate(self.mocks):
            t.grid.assign(i, m.host)
        t.save_layout_as("Bố cục A")
        w = t.detach_current()
        self._top(w)
        yield from self.wait_until(lambda: w.grid.frames_ok() >= len(self.mocks), timeout=20,
                                   msg="cửa sổ tách không có hình")
        expect(w.grid.grid == 16, f"cửa sổ tách {w.grid.grid} ô, phải 16")
        expect([c["ip"] if c else None for c in w.grid.cells[:len(self.mocks)]] == [m.host for m in self.mocks],
               "cửa sổ tách không giữ camera của bố cục")
        expect("Bố cục A" in w.top.title(), "tiêu đề cửa sổ tách thiếu tên bố cục: " + w.top.title())
        self.shot_window = w.top
        yield 0.5

    def step_14_f11_cua_so_tach(self):
        t = self.app.tabs["live"]
        w = t.windows[-1]
        n = len(t.windows)
        w.top.focus_force()
        yield 0.2
        w.top.event_generate("<F11>")
        yield 0.8
        expect(len(t.windows) == n, "F11 ở cửa sổ tách không được mở thêm cửa sổ")
        expect(w.full, "F11 không bật toàn màn hình cửa sổ tách")
        from qc_liveview import window_rect
        mon = w.monitor()
        expect(window_rect(w.top) == mon["rect"], f"toàn màn hình sai vùng: {window_rect(w.top)} ≠ {mon['rect']}")
        self.shot_window = w.top
        yield 0.3

    def step_15_f11_tab_chinh(self):
        t = self.app.tabs["live"]
        w = t.windows[-1]
        w.top.focus_force()
        yield 0.2
        w.top.event_generate("<Escape>")
        yield 0.4
        expect(not w.full and w in t.windows, "Esc ở cửa sổ tách chỉ được thoát toàn màn hình")
        w.close()
        self.select_tab(t.frame)
        self.root.focus_force()
        yield 0.3
        self.root.event_generate("<F11>")
        yield 0.8
        f = next((x for x in t.windows if x.from_f11), None)
        expect(f is not None and f.full, "F11 ở tab không mở cửa sổ toàn màn hình")
        expect("Bố cục A" in f.top.title(), "cửa sổ F11 không mang tên bố cục")
        expect(f.grid.to_dict()["cells"][:5] == t.grid.to_dict()["cells"][:5], "cửa sổ F11 sai lưới/camera")
        self._top(f)
        yield from self.wait_until(lambda: f.grid.frames_ok() >= len(self.mocks), timeout=20, msg="F11 không có hình")
        self.shot_window = f.top
        yield 0.3

    def step_16_zoom_so(self):
        t = self.app.tabs["live"]
        f = next((x for x in t.windows if x.from_f11), None)
        if f:
            f.top.focus_force()
            f.top.event_generate("<Escape>")             # Esc ở cửa sổ F11: đóng hẳn
            yield 0.5
            expect(f not in t.windows, "Esc không đóng cửa sổ F11")
        t.set_grid(4)
        g = t.grid
        x0, y0, cw, ch = g.rect_of(0)
        for _ in range(3):
            g.wheel(0, 1, int(cw * 0.6), int(ch * 0.4))
            yield 0.1
        yield 0.3
        z = (g.cells[0].get("zoom") or {}).get("z", 1)
        expect(abs(z - 1.953125) < 1e-6, f"zoom số {z}")
        yield from self.wait_until(lambda: g.frames_ok() >= 4, timeout=15, msg="lưới zoom không có hình")
        yield 0.5

    def step_17_luu_nap_bo_cuc(self):
        t = self.app.tabs["live"]
        g = t.grid
        g.reset_zoom(0)
        t.set_grid(8)
        for i, m in enumerate(self.mocks):
            t.grid.assign(i, m.host, stream="main" if i == 0 else None)
        w = t.detach_current()
        w.grid.set_grid(4)
        self._top(w)
        t.save_layout_as("Selftest")
        saved = t.layouts()["Selftest"]
        expect(len(saved["windows"]) == 2 and saved["windows"][1]["grid"] == 4 and saved["windows"][1].get("rel"),
               "bố cục thiếu cửa sổ tách / vị trí tương đối")
        t.set_grid(1)
        t.grid.assign(0, None)
        for x in list(t.windows):
            x.close()
        yield 0.3
        t.load_layout("Selftest")
        yield from self.wait_until(lambda: t.grid.frames_ok() >= len(self.mocks), timeout=20,
                                   msg="nạp bố cục không có hình")
        expect(t.grid.grid == 8 and t.grid.cells[0]["stream"] == "main", "nạp bố cục sai lưới/luồng")
        expect(len(t.windows) == 1 and t.windows[0].grid.grid == 4, "nạp bố cục không mở lại cửa sổ tách")
        expect(t.windows[0].monitor()["name"] == saved["windows"][1]["monitor"], "cửa sổ tách mở sai màn hình")
        expect("Selftest" in t.windows[0].top.title() and not t.dirty, "tiêu đề sau khi nạp: " + t.windows[0].top.title())
        for x in t.windows:
            self._top(x)
        yield 0.5

    def step_18_nhieu_dai_tong_hop(self):
        import zipfile
        su, pu = self.app.scan_ui, self.app.ping_ui
        self.app.nb.select(0)
        sr = self.app.saved_ranges
        for text, name in (("127.0.0.21-22", "CCTV"), ("127.0.0.23", "AV"), ("127.0.0.24-25", "Khác")):
            sr.add(text, name)
        names = [it["name"] for it in sr.items]
        tick = [names.index("CCTV"), names.index("AV")]
        su["rin"].set_text("")
        su["rin"].tick(tick)                                   # tick 2 trong 3 dải đã lưu
        su["ports"].set(",".join(str(m.port) for m in self.mocks))
        su["creds"].delete("1.0", "end")
        su["creds"].insert("1.0", "admin:test123")
        expect(su["rin"].v_count.get() == "2 dải, 3 địa chỉ", "dòng đếm: " + su["rin"].v_count.get())
        su["start"]()
        cam = su["table"]
        yield from self.wait_until(lambda: len(cam.rows) == 3 and all(r.get("Dải") for r in cam.rows)
                                   and str(self.app.root.nametowidget(".").focus_get()) is not None, timeout=60,
                                   msg=f"quét 2 dải: {len(cam.rows)} dòng")
        yield 1.0
        ips = sorted(r["IP"] for r in cam.rows)
        expect(ips == ["127.0.0.21", "127.0.0.22", "127.0.0.23"], f"chỉ quét IP của 2 dải đã tick: {ips}")
        dai = {r["IP"]: r["Dải"] for r in cam.rows}
        expect(dai["127.0.0.21"] == "CCTV" and dai["127.0.0.23"] == "AV", f"cột Dải sai: {dai}")
        expect(all(str(r.get("Trạng thái", "")).startswith("OK") for r in cam.rows), "camera giả phải OK")
        self.app.nb.select(1)
        pu["rin"].set_text("")
        pu["rin"].tick(tick)
        pu["only_seen"].set(False)
        pu["start"]()
        yield from self.wait_until(lambda: len(pu["table"].rows) == 3, timeout=30, msg="ping 2 dải chưa xong")
        yield 1.0
        path = os.path.join(self.out, "tong_hop.xlsx")
        if os.path.exists(path):
            os.remove(path)
        self.app.export_summary(path)
        expect(os.path.exists(path), "không xuất được Excel tổng hợp")
        with zipfile.ZipFile(path) as z:
            sheets = [n for n in z.namelist() if n.startswith("xl/worksheets/sheet")]
            blob = b"".join(z.read(n) for n in z.namelist())
        expect(len(sheets) == 6, f"Excel tổng hợp có {len(sheets)} sheet")
        expect(b"test123" not in blob, "Excel tổng hợp có mật khẩu!")
        self.app.nb.select(0)
        yield 0.5

    def _sample_macs(self):
        """MAC mẫu dựng từ tiền tố có thật trong dữ liệu IEEE (không gõ tay tiền tố)."""
        import qc_oui
        import qc_brands
        db = qc_oui.db()
        want = {"Hikvision": None, "Vivotek": None, "Brother": None, "DrayTek": None}
        for pre, org in db.tables[24].items():
            b = qc_brands.brand_of(org)[0]
            if b in want and want[b] is None:
                want[b] = pre
        expect(all(want.values()), f"thiếu tiền tố mẫu: {want}")
        return {b: ":".join((p + "A1B2C3")[i:i + 2] for i in range(0, 12, 2)) for b, p in want.items()}

    def step_19_hang_mac_bang_arp(self):
        pu = self.app.ping_ui
        for w in list(self.app.tabs["live"].windows):      # đóng cửa sổ Live view còn mở (để ảnh không bị che)
            w.close()
        self.app.nb.select(1)
        macs = self._sample_macs()
        self.macs = macs
        hosts = [m.host for m in self.mocks]
        text = ("Protocol  Address  Age  Hardware Addr  Type  Interface\n" +
                "".join(f"Internet  {h}  5  {mac}  ARPA  Vlan10\n" for h, mac in zip(hosts, macs.values())) +
                "dòng rác 123\n")
        win = self.app.arp_dialog(pu["table"], text)
        self.extra_windows.append(win)
        win.attributes("-topmost", True)
        yield 0.4
        self.shot_window = win
        win.do_apply()
        n_pairs, skipped, n = win.result
        expect(n_pairs == 4 and skipped == 1, f"đọc bảng ARP: {win.result}")
        yield 0.3

    def step_20_cot_hang_loc_hang(self):
        pu = self.app.ping_ui
        t = pu["table"]
        for w in list(self.extra_windows):
            try:
                if w.title().startswith("Dán bảng ARP"):
                    w.destroy()
            except Exception:
                pass
        rows = {r["IP"]: r for r in t.rows}
        h = [m.host for m in self.mocks]
        expect(rows[h[0]].get("Hãng (MAC)") == "Hikvision" and rows[h[0]].get("Nguồn MAC") == "Bảng switch",
               f"dòng {h[0]}: {rows[h[0]].get('Hãng (MAC)')} / {rows[h[0]].get('Nguồn MAC')}")
        expect(rows[h[1]].get("Hãng (MAC)") == "Vivotek" and rows[h[1]].get("Loại (đoán)") == "Camera/Đầu ghi",
               f"Vivotek: {rows[h[1]].get('Loại (đoán)')}")
        expect(rows[h[2]].get("Loại (đoán)") == "Máy in", f"Brother: {rows[h[2]].get('Loại (đoán)')}")
        t.filter_vars["Hãng (MAC)"].set("Hikvision")
        t.tv.event_generate("<<Refilter>>")
        vs = t.filter_vars
        sel = {c: v.get() for c, v in vs.items()}
        base = t.base_filter
        t.filter = lambda r: all(val in ("Tất cả", "Tất cả dải") or r.get(c) == val for c, val in sel.items()) and base(r)
        t.render()
        expect([r["IP"] for r in t.shown] == [h[0]], f"lọc Hikvision: {[r['IP'] for r in t.shown]}")
        yield 0.5
        vs["Hãng (MAC)"].set("Tất cả")
        t.filter = base
        t.render()

    def step_21_tra_hang_mac(self):
        txt = self.app.mac_info_text(self.macs["Vivotek"])
        expect("Vivotek" in txt and "Tiền tố" in txt and "Ngày dữ liệu" in txt, txt)
        txt2 = self.app.mac_info_text("02:11:22:33:44:55")
        expect("ngẫu nhiên" in txt2, txt2)
        import tkinter as tk
        win = tk.Toplevel(self.root)
        win.title("Tra hãng MAC")
        tk.Label(win, text=txt, justify="left", font=("Segoe UI", 10), padx=16, pady=12).pack()
        win.attributes("-topmost", True)
        self.extra_windows.append(win)
        yield 0.4
        self.shot_window = win

    def step_22_nap_ip_excel(self):
        """Nạp IP từ chính file Excel tổng hợp bước 18 vào ô dải IP tab Ping: đúng 3 IP, giữ tên dải,
        không nạp nhầm cả dải từ sheet thống kê."""
        for w in self.extra_windows:                       # cửa sổ "Tra hãng MAC" bước trước đang nằm trên cùng
            try:
                w.withdraw()
            except Exception:
                pass
        pu = self.app.ping_ui
        self.app.nb.select(1)
        pu["rin"].set_text("")
        pu["rin"].tick([])
        n, skipped, err = pu["rin"].import_file(os.path.join(self.out, "tong_hop.xlsx"))
        expect(not err and n == 3, f"nạp Excel: {n} IP, lỗi {err!r}")
        text = pu["rin"].typed()
        expect("# CCTV" in text and "# AV" in text and "127.0.0.24" not in text, "ô dải sau khi nạp: " + text)
        expect(pu["rin"].v_count.get() == "2 dải, 3 địa chỉ", "dòng đếm: " + pu["rin"].v_count.get())
        expect(pu["rin"].b_excel.winfo_ismapped(), "không thấy nút Nạp IP từ Excel")
        yield 0.5

    def step_23_phan_tich_he_thong(self):
        """Phân tích: camera giả + 1 đầu ghi Hikvision giả (HDD lỗi, kênh mất kết nối, kênh không ghi)."""
        from qc_mock import MockCamera
        import qc_onvif as O
        import qc_analyze as A
        nvr = MockCamera(host="127.0.0.30", kind="fixed", nvr="hik", maker="Hikvision", model="DS-7608NI-K2").start()
        self.extra_mocks = [nvr]
        self.app.store.upsert(O.enrich(nvr.host, nvr.port, "admin", "test123", web_port=nvr.port, timeout=3))
        self.app.nb.select(0)
        w = self.app.open_analysis(self.app.store.ips())
        self.aw = w
        self.extra_windows.append(w.top)
        w.top.geometry("1250x620+20+40")
        w.top.attributes("-topmost", True)
        yield from self.wait_until(lambda: getattr(w, "left", 1) == 0, timeout=40, msg="phân tích chưa xong")
        yield 0.5
        rows = w.rows
        expect(len({r["IP"] for r in rows}) >= len(self.mocks) + 1, "thiếu thiết bị trong kết quả phân tích")
        expect(any(r["Hạng mục"] == "Luồng chính" for r in rows), "không có dòng Luồng chính")
        hdd = [r for r in rows if r["IP"] == nvr.host and r["Hạng mục"] == "HDD"]
        expect([r["Kết quả"] for r in hdd] == [A.OK, A.ERR], f"HDD đầu ghi: {[r['Kết quả'] for r in hdd]}")
        expect(any(r["IP"] == nvr.host and r["Hạng mục"] == "Ghi hình" for r in rows), "thiếu cảnh báo kênh không ghi")
        path = os.path.join(self.out, "phan_tich.xlsx")
        w.export(path)
        expect(os.path.exists(path), "không xuất được Excel phân tích")
        self.shot_window = w.top

    def step_24_luu_tru_raid(self):
        for x in self.extra_windows:
            try:
                x.withdraw()
            except Exception:
                pass
        t = self.app.tabs["storage"]
        self.select_tab(t.frame)
        t.set_groups([{"name": "Ngoài trời 4MP", "count": 24, "resolution": "4MP (2560x1440)", "codec": "H.265",
                       "fps": 15, "quality": "Cao", "bitrate": 0, "hours": 24, "activity": 100},
                      {"name": "Trong nhà 2MP", "count": 40, "resolution": "2MP 1080p (1920x1080)",
                       "codec": "H.265+ (smart)", "fps": 12, "quality": "Trung bình", "bitrate": 0, "hours": 24,
                       "activity": 60}])
        t.v_days.set("30")
        t.v_hdd.set("8")
        t.v_raid.set("RAID 5")
        yield 0.3
        r = t.result
        expect(r and r["cameras"] == 64 and r["disks"] and r["usable_tb"] >= r["need_tb"], f"kết quả tính: {r and r['disks']}")
        expect("RAID 5" in t.v_result.get() and "TB" in t.v_result.get(), "khung kết quả trống")
        expect(len(t.cmp.get_children()) == 5, "bảng so sánh RAID thiếu dòng")
        path = os.path.join(self.out, "luu_tru.xlsx")
        t.export(path)
        expect(os.path.exists(path), "không xuất được Excel lưu trữ")
        yield 0.3

    def step_25_cai_dat_video(self):
        t = self.app.tabs["view"]
        self.select_tab(t.frame)
        m = self.mock("motor")
        t.list.selection_set(m.host)
        t.rnb.select(t.video.frame)
        v = t.video
        yield from self.wait_until(lambda: t.ip == m.host and v.cur is not None and v.ip == m.host, timeout=20,
                                   msg="không đọc được cài đặt video")
        expect(v.v["res"].get() == "1280x720" and v.v["fps"].get() == "25", f"đọc sai: {v.v['res'].get()} {v.v['fps'].get()}")
        v.recommend()
        expect(v.v["encoding"].get() == "H.265" and v.v["fps"].get() == "15", "khuyến nghị chưa điền")
        v.apply()
        yield from self.wait_until(lambda: m.encoders["ve_main"]["fps"] == 15, timeout=15, msg="áp dụng chưa ghi xuống camera")
        e = m.encoders["ve_main"]
        expect((e["encoding"], e["w"], e["cbr"]) == ("H265", 1920, False), f"camera giả sau khi ghi: {e}")
        yield from self.wait_until(lambda: v.cur and v.cur["fps"] == 15, timeout=10, msg="không đọc lại sau khi ghi")
        yield 0.5

    def step_26_khoi_phuc_video_ban_goc_hinh(self):
        t = self.app.tabs["view"]
        m = self.mock("motor")
        t.video.restore()
        yield from self.wait_until(lambda: m.encoders["ve_main"]["fps"] == 25, timeout=15, msg="Khôi phục video chưa xong")
        expect(m.encoders["ve_main"]["encoding"] == "H264", "khôi phục video không trả chuẩn nén")
        ti = self.app.tabs["imaging"]
        self.select_tab(ti.frame)
        ti.table.set_all(False)
        ti.table.select_ip(m.host)
        for val in (70, 80):                                   # chỉnh 2 lần -> bản gốc là 50
            ti.params["Brightness"].set_value(val)
            ti.params["Brightness"].apply.set(True)
            ti.table.selection.ips = {m.host}
            ti.apply_checked()
            yield from self.wait_until(lambda: getattr(ti, "pending", 1) == 0, msg="Áp dụng chưa xong")
            yield 1.1                                          # tên file sao lưu theo giây
        expect(m.imaging["Brightness"] == 80, "chưa áp dụng độ sáng 80")
        ti.restore_original()
        yield from self.wait_until(lambda: getattr(ti, "pending", 1) == 0, msg="Phục hồi bản gốc chưa xong")
        expect(m.imaging["Brightness"] == 50, f"phục hồi bản gốc: độ sáng {m.imaging['Brightness']}")
        expect("bản gốc" in ti.results.get(m.host, ""), "kết quả: " + ti.results.get(m.host, ""))
        w = ti.pick_backup()
        self.extra_windows.append(w)
        yield 0.4
        expect(len(w.tv.get_children()) >= 3, "danh sách bản sao lưu thiếu")
        expect("bản gốc" in str(w.tv.item("0", "values")), "dòng đầu phải là bản gốc")
        self.shot_window = w

    def step_28_ap_dung_camera_khac(self):
        p = getattr(self.app, "ptz_panels", {}) or {}
        for x in list(p.values()):
            try:
                x.top.withdraw()
            except Exception:
                pass
        t = self.app.tabs["view"]
        self.select_tab(t.frame)
        m, f = self.mock("motor"), self.mock("fixed", ptz=True)
        t.list.selection_set(m.host)
        t.rnb.select(t.video.frame)
        v = t.video
        yield from self.wait_until(lambda: v.cur is not None and v.ip == m.host, timeout=20, msg="không đọc cài đặt video")
        v.recommend()
        w = v.apply_many()
        self.extra_windows.append(w)
        yield 0.3
        ips = set(w.tv.get_children())
        expect(m.host not in ips, "danh sách không được có camera đang xem")
        same = [c for c in self.app.store.all() if c["ip"] != m.host and c.get("model") == m.model]
        expect(w.cur_type() is None if not same else ips == {c["ip"] for c in same},
               f"mặc định phải lọc đúng loại camera đang xem ({w.cur_type()}, {ips})")
        expect(w.checked == {c["ip"] for c in same}, "mặc định phải tick sẵn camera cùng loại")
        w.set_type(None)                                     # tất cả loại
        yield 0.2
        expect(len(w.tv.get_children()) == len(self.app.store.all()) - 1, "Tất cả loại phải hiện đủ camera")
        w.set_all(True)
        expect(len(w.checked) == len(self.app.store.all()) - 1, "Chọn tất cả chưa tick hết")
        w.set_all(False)
        expect(not w.checked, "Bỏ chọn tất cả chưa bỏ hết")
        w.set_type(f"{f.maker} {f.model}")                   # cùng loại camera cố định
        w.set_all(True)
        w.toggle(self.mock("vivotek").host)                  # tick thêm 1 camera loại khác
        yield 0.3
        expect(w.checked == {f.host, self.mock("vivotek").host}, f"tick sai: {w.checked}")
        self.pick_win = w
        self.shot_window = w

    def step_29_ap_dung_da_tick(self):
        w, f = self.pick_win, self.mock("fixed", ptz=True)
        w.ok()
        yield from self.wait_until(lambda: f.encoders["ve_main"]["fps"] == 15, timeout=20,
                                   msg="chưa ghi cấu hình xuống camera đã tick")
        yield from self.wait_until(lambda: self.mock("vivotek").encoders["ve_main"]["fps"] == 15, timeout=20,
                                   msg="chưa ghi camera tick thêm")
        expect(self.mock("dahua").encoders["ve_main"]["fps"] == 25, "camera KHÔNG tick bị ghi nhầm")
        yield from self.wait_until(lambda: "2/2" in self.app.tabs["view"].video.v_status.get(), timeout=10,
                                   msg="trạng thái: " + self.app.tabs["view"].video.v_status.get())

    def step_30_sua_canh_bao(self):
        """Sửa cảnh báo: 1 camera lệch giờ 500 s + luồng chính 25 fps -> sửa theo giờ máy tính + thông số khuyến nghị."""
        import qc_tabs_more as TM
        w = self.aw
        w.top.deiconify()
        m = self.mock("fixed", ptz=True)
        m.clock_offset = 500
        m.encoders["ve_main"].update(encoding="H264", w=1280, h=720, fps=25, bitrate=4096, cbr=True)
        w.run()
        yield from self.wait_until(lambda: getattr(w, "left", 1) == 0, timeout=40, msg="phân tích lại chưa xong")
        expect(any(r["IP"] == m.host and r["Hạng mục"] == "Đồng hồ" and r.get("fix") for r in w.rows),
               "phân tích không báo lệch giờ")
        d = w.open_fix()
        expect(isinstance(d, TM.FixDialog), "không mở được hộp Sửa cảnh báo")
        d.top.geometry("1000x640+40+60")
        d.top.attributes("-topmost", True)
        yield from self.wait_until(lambda: d.ready, timeout=40, msg="chưa lập xong danh sách sửa")
        mine = {it["item"]: iid for iid, it in d.items.items() if it["ip"] == m.host}
        expect("Đồng hồ" in mine and "Luồng chính" in mine, f"thiếu mục sửa cho {m.host}: {list(mine)}")
        d.src_f.v_kind.set("pc")
        d.ct.set_all(False)                       # chỉ sửa 2 mục của camera này
        for iid in mine.values():
            d.ct.toggle(iid)
        d.go(confirm=False)
        yield from self.wait_until(lambda: not d.busy, timeout=40, msg="sửa chưa xong")
        expect(abs(m.clock_offset) < 5, f"giờ chưa đúng: lệch {m.clock_offset:.0f} s")
        expect(m.encoders["ve_main"]["fps"] == 15, f"luồng chính chưa sửa: {m.encoders['ve_main']}")
        expect("2/2" in d.v_status.get(), "trạng thái: " + d.v_status.get())
        expect(self.mock("dahua").clock_offset == 0, "thiết bị không tick bị sửa nhầm")
        self.fix_dialog = d
        self.shot_window = d.top

    def step_31_dong_bo_gio(self):
        """Đồng bộ giờ cả hệ thống theo đầu ghi (nhanh 40 s so với máy tính)."""
        try:
            self.fix_dialog.top.withdraw()
        except Exception:
            pass
        w = self.aw
        nvr = self.extra_mocks[0]
        nvr.clock_offset = 40
        for m in self.mocks:
            m.clock_offset = -300
        d = w.open_sync()
        d.top.geometry("820x560+60+80")
        d.top.attributes("-topmost", True)
        yield 0.3
        expect(nvr.host in d.src_f.v_dev.get(), f"thiết bị nguồn mặc định phải là đầu ghi: {d.src_f.v_dev.get()}")
        d.src_f.v_kind.set("device")
        d.ct.set_all(True)
        expect(len(d.ct.checked) == len(self.mocks) + 1, "Chọn tất cả chưa tick hết")
        d.go(confirm=False)
        yield from self.wait_until(lambda: not d.busy, timeout=40, msg="đồng bộ giờ chưa xong")
        bad = [(m.host, round(m.clock_offset)) for m in self.mocks if not 35 < m.clock_offset < 45]
        expect(not bad, f"camera chưa theo giờ đầu ghi: {bad}")
        expect(nvr.clock_offset == 40, "đầu ghi (nguồn) không được đổi giờ")
        expect(d.ct.tv.set(nvr.host, "Kết quả").startswith("Nguồn"), "dòng đầu ghi phải ghi 'Nguồn giờ'")
        self.shot_window = d.top

    def step_32_luu_tru_sua_truc_tiep(self):
        """Tab Lưu trữ: nhấp đúp ô để sửa thông số nhóm; cửa sổ thấp vẫn thấy khung sửa."""
        for x in self.extra_windows:
            try:
                x.withdraw()
            except Exception:
                pass
        t = self.app.tabs["storage"]
        self.select_tab(t.frame)
        t.set_groups([{"name": "Camera 2MP", "count": 16, "resolution": "2MP 1080p (1920x1080)", "codec": "H.265",
                       "fps": 15, "quality": "Trung bình", "bitrate": 0, "hours": 24, "activity": 100}])
        old_geo = self.root.geometry()
        self.root.geometry("1100x480")
        yield 0.5
        from tkinter import ttk
        editor = [w for w in t.tv.master.master.winfo_children() if isinstance(w, ttk.LabelFrame)]
        expect(editor and editor[0].winfo_ismapped() and editor[0].winfo_height() > 60,
               "cửa sổ thấp: khung 'Sửa nhóm' bị che")
        gb0 = t.result["gb_day"]
        w = t.edit_cell("0", "count")
        expect(w is not None, "không mở được ô sửa Số cam")
        t.cell_editor[1].set("40")
        t._close_cell(commit=True)
        expect(t.groups[0]["count"] == 40, f"Số cam sau sửa: {t.groups[0]['count']}")
        expect(abs(t.result["gb_day"] - gb0 * 40 / 16) < 0.5, "kết quả chưa tính lại theo số camera mới")
        expect(t.ev["count"].get() == "40", "khung sửa chưa cập nhật theo ô vừa sửa")
        t.edit_cell("0", "fps")
        t.cell_editor[1].set("abc")
        t._close_cell(commit=True)
        expect(t.groups[0]["fps"] == 15 and "không phải số" in t.v_status.get(), "nhập chữ vào FPS phải báo lỗi")
        t.edit_cell("0", "name")
        t.cell_editor[1].set("Không lưu")
        t._close_cell(commit=False)                      # Esc
        expect(t.groups[0]["name"] == "Camera 2MP", "Esc phải huỷ")
        expect(t.edit_cell("0", "gb_day") is None, "cột tính tự động không được sửa")
        t.edit_cell("0", "codec")
        t.cell_editor[1].set("H.264")
        t._close_cell(commit=True)
        expect(t.groups[0]["codec"] == "H.264", "chưa đổi chuẩn nén")
        # bấm 1 lần vào ô Độ phân giải -> ô sửa đúng khung ô + danh sách giá trị tự mở
        x, y, w, h = t.tv.bbox("0", "resolution")
        t.tv.event_generate("<Button-1>", x=x + 10, y=y + h // 2)
        yield 0.4
        expect(t.cell_editor and t.cell_editor[3] == "resolution", "bấm 1 lần chưa mở ô sửa")
        wdg = t.cell_editor[0]
        expect(abs(wdg.winfo_width() - w) <= 2, f"ô sửa rộng {wdg.winfo_width()} khác ô {w}")
        pop = wdg.tk.eval(f"ttk::combobox::PopdownWindow {wdg}")
        expect(wdg.tk.eval(f"winfo ismapped {pop}") == "1", "danh sách giá trị chưa tự mở")
        self.shot_window = self.root
        yield 0.3
        self._restore_geo = old_geo

    def step_33_luu_tru_chon_gia_tri(self):
        t = self.app.tabs["storage"]
        wdg = t.cell_editor[0]
        pop = wdg.tk.eval(f"ttk::combobox::PopdownWindow {wdg}")
        wdg.tk.call("ttk::combobox::Unpost", wdg)
        t.cell_editor[1].set("4MP (2560x1440)")
        wdg.event_generate("<<ComboboxSelected>>")
        yield 0.3
        expect(t.groups[0]["resolution"] == "4MP (2560x1440)", "chọn giá trị chưa lưu")
        expect(t.cell_editor is None, "ô sửa chưa đóng sau khi chọn")
        self.root.geometry(getattr(self, "_restore_geo", "1366x768"))

    def step_34_bat_loc_goi_tin(self):
        """Tab 'Ping và Tìm kiếm' -> thẻ Bắt & lọc gói tin: mở pcap mẫu, lọc theo MAC/giao thức, lọc sai báo đỏ."""
        import socket
        import qc_capture as C
        import qc_mock
        self.root.geometry(getattr(self, "_restore_geo", None) or self.root.geometry())
        expect(self.app.nb.tab(1, "text").strip() == "Ping và Tìm kiếm", "tên tab 2 chưa đổi")
        self.app.nb.select(1)
        cap = self.app.capture
        self.app.ping_nb.select(cap.frame)
        cap.clear()
        path = os.path.join(self.out, "mau.pcap")
        C.write_pcap(path, [C.parse_frame(d, t) for t, d in qc_mock.capture_samples()])
        cap.open_pcap(path)
        yield 0.3
        expect(len(cap.packets) == 5, f"mở pcap: {len(cap.packets)} gói")
        devs = {r["MAC"]: r for r in cap.dev_rows}
        cam = devs.get(qc_mock.SAMPLE_CAM_MAC)
        expect(cam and "192.168.1.64" in cam["_ips"] and "DS-2CD2143G2-I" in cam["Tên / Model"],
               f"thiết bị camera: {cam}")
        cap.set_filter("sadp")
        expect(len(cap.tv_pkt.get_children()) == 1, "lọc sadp phải còn 1 gói")
        cap.tv_pkt.selection_set(cap.tv_pkt.get_children()[0])
        cap._pkt_pick()
        expect("DS-2CD2143G2-I" in cap.txt.get("1.0", "end"), "chi tiết gói chưa có model")
        cap.v_flt.set("(arp")
        expect(cap.apply_filter() is False, "lọc sai phải báo lỗi")
        expect("⚠" in cap.v_ferr.get(), "chưa hiện câu báo lỗi lọc")
        cap.set_filter("")
        expect(len(cap.tv_dev.get_children()) == 2, f"bỏ lọc: {len(cap.tv_dev.get_children())} thiết bị")
        cap.tv_dev.selection_set(qc_mock.SAMPLE_PC_MAC)
        cap._dev_pick()
        expect(cap.v_flt.get() == f"mac=={qc_mock.SAMPLE_PC_MAC}" and len(cap.tv_pkt.get_children()) == 2,
               f"bấm thiết bị PC: lọc '{cap.v_flt.get()}', {len(cap.tv_pkt.get_children())} gói")
        out = cap.save_pcap(os.path.join(self.out, "luu_lai.pcap"))
        expect(out and len(C.read_pcap(out)) == 5, "lưu .pcap")
        x = cap.export(os.path.join(self.out, "tim_thiet_bi.xlsx"))
        expect(x and os.path.exists(x), "xuất Excel")
        # chế độ Nghe + Dò (không Npcap): thiết bị SADP giả trên 127.0.0.1 trả lời gói dò
        if not cap.has_npcap:
            dev = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            dev.bind(("127.0.0.1", 0))
            dev.settimeout(0.2)
            self.extra_socks = [dev]
            cap.set_filter("")
            cap.v_if.set("Tất cả card mạng (0.0.0.0)")
            cap.start()
            expect(cap.backend is not None, "không bật được chế độ Nghe + Dò: " + cap.v_status.get())
            cap.backend.probes = [("127.0.0.1", dev.getsockname()[1], C.sadp_probe, "SADP")]
            cap.probe()
            got = False
            for _ in range(20):
                try:
                    data, addr = dev.recvfrom(4096)
                    if b"inquiry" in data:
                        dev.sendto(qc_mock.SAMPLE_SADP_REPLY.replace(b"192.168.1.64", b"10.9.8.7"), addr)
                        got = True
                        break
                except OSError:
                    yield 0.1
            expect(got, "gói dò không tới thiết bị giả")
            yield from self.wait_until(lambda: any("10.9.8.7" in r["_ips"] for r in cap.dev_rows), timeout=5,
                                       msg="trả lời SADP chưa vào danh sách thiết bị")
            cap.stop()
            dev.close()
        cap.set_filter("sadp or onvif or dahua or dhcp or lldp")          # nút "Camera tự khai"
        yield 0.3
        self.shot_window = self.root

    def step_35_video_wall(self):
        """Live view -> Video Wall: chuyển từ lưới giữ camera, mẫu PIP, kéo di chuyển / đổi cỡ, PIP nằm trên,
        luồng chính/phụ theo cỡ ô, thêm/xoá ô, lưu + nạp bố cục."""
        import qc_liveview as L
        for x in self.extra_windows:
            try:
                x.withdraw()
            except Exception:
                pass
        t = self.app.tabs["live"]
        for x in list(t.windows):
            x.close()
        self.select_tab(t.frame)
        t.set_grid(4)
        for i, m in enumerate(self.mocks[:4]):
            t.grid.assign(i, m.host)
        t.enter_wall()
        yield 0.3
        g = t.grid
        expect(g.wall is not None and len(g.wall) == 4 and t.v_grid.get() == 0, "chưa sang Video Wall")
        expect([c["ip"] for c in g.cells[:4]] == [m.host for m in self.mocks[:4]], "chuyển sang Wall mất camera")
        expect(t.wall_bar.winfo_ismapped(), "thanh Video Wall chưa hiện")
        t.wall_preset("1 ô + PIP góc phải dưới")
        yield 0.3
        expect(len(g.wall) == 2, "mẫu PIP phải có 2 ô")
        w, h = g.size()
        (_, big), (_, pip) = g.layout()
        cx, cy = pip[0] + pip[2] // 2, pip[1] + pip[3] // 2
        expect(g.index_at(cx, cy) == 1, "bấm vào PIP phải chọn ô PIP (nằm trên)")
        expect(g.stream_of(0) == "main" and g.stream_of(1) == "sub", f"luồng: {g.stream_of(0)} / {g.stream_of(1)}")
        # kéo PIP lên góc trái trên
        g.wall_press(cx, cy)
        g.wall_move(cx - pip[0] + 10, cy - pip[1] + 10)
        g._on_release(None)
        expect(g.wall[1]["x"] < 0.05 and g.wall[1]["y"] < 0.05, f"kéo PIP: {g.wall[1]}")
        # kéo góc phải dưới của PIP để to ra
        (_, _), (_, pip) = g.layout()
        old_w = g.wall[1]["w"]
        g.wall_press(pip[0] + pip[2] - 2, pip[1] + pip[3] - 2)
        expect(g._drag and g._drag[2] == "se", f"phải bắt góc se: {g._drag}")
        g.wall_move(pip[0] + pip[2] - 2 + w // 10, pip[1] + pip[3] - 2 + h // 10)
        g._on_release(None)
        expect(g.wall[1]["w"] > old_w + 0.05, f"đổi cỡ PIP: {g.wall[1]}")
        i = t.wall_add()
        g.assign(i, self.mocks[2].host)
        expect(len(g.wall) == 3 and g.cells[2]["ip"] == self.mocks[2].host, "thêm ô PIP")
        g.wall_stack(0, True)                       # ô nền lên trên cùng -> che PIP
        expect(g.index_at(*[v + 5 for v in g.layout()[0][1][:2]]) is not None, "")
        g.wall_stack(0, False)
        t.save_layout_as("Wall thử")
        saved = t.layouts()["Wall thử"]
        expect(len(saved["windows"][0].get("wall") or []) == 3, "lưu bố cục thiếu Video Wall")
        t.set_grid(4)
        expect(g.wall is None and not t.wall_bar.winfo_ismapped(), "về lưới 4 phải tắt Wall")
        t.load_layout("Wall thử")
        yield 0.3
        expect(g.wall is not None and len(g.wall) == 3 and t.v_grid.get() == 0, "nạp lại bố cục Wall")
        yield from self.wait_until(lambda: g.frames_ok() >= 3, timeout=20, msg="Video Wall không có hình")
        # dính cạnh: kéo ô 3 sát cạnh phải ô PIP 2 -> hít đúng cạnh, có đường dóng
        lay = dict(g.layout())
        p2, p3 = g.wall[1], lay[2]
        target_x = (p2["x"] + p2["w"] + 0.008) * w
        g.wall_press(p3[0] + p3[2] // 2, p3[1] + p3[3] // 2)
        g.wall_move(p3[0] + p3[2] // 2 + (target_x - p3[0]), p3[1] + p3[3] // 2)
        expect(abs(g.wall[2]["x"] - (p2["x"] + p2["w"])) < 1e-6, f"dính cạnh: {g.wall[2]['x']} vs {p2['x'] + p2['w']}")
        gx, _ = L.wall_guides(g.wall[2], [t for k, t in enumerate(g.wall) if k != 2])
        expect(gx, "không có đường dóng khi dính cạnh")
        yield 0.5                                    # chụp lúc đang kéo: thấy đường dóng
        self.shot_window = self.root

    def step_36_giu_cho_va_cap_nhat_bo_cuc(self):
        """Ô giữ chỗ (để chờ): nhấp đúp / thêm nhiều camera bỏ qua ô đó; IP chờ có trong danh sách thì tự vào ô.
        Bố cục đã lưu: nút Cập nhật ghi đè đúng bố cục đang mở."""
        t = self.app.tabs["live"]
        self.select_tab(t.frame)
        t.grid.leave_zoom()
        t.set_grid(4)
        for i in range(64):
            t.grid.cells[i] = None
        t.grid.holds = {}
        g = t.grid
        g.hold(1)
        g.hold(2, "chờ 127.0.0.99")
        ips = [m.host for m in self.mocks[:3]]
        t.list.selection_set(ips)
        out = t.add_selected()
        yield 0.3
        expect([i for _, i in out] == [0, 3, 4], f"thêm nhiều camera phải bỏ qua ô giữ chỗ: {out}")
        expect(g.grid == 9 and not g.cells[1] and not g.cells[2] and 1 in g.holds and 2 in g.holds,
               f"ô giữ chỗ bị điền: lưới {g.grid}, holds {g.holds}")
        expect("bỏ qua 2 ô giữ chỗ" in t.v_saved.get(), "thông báo: " + t.v_saved.get())
        # camera đang chờ lên mạng -> tự vào đúng ô 2
        info = dict(self.app.store.get(self.mocks[3].host), ip="127.0.0.99")
        self.app.store.upsert(info)
        yield from self.wait_until(lambda: (g.cells[2] or {}).get("ip") == "127.0.0.99", timeout=5,
                                   msg="IP chờ đã có nhưng chưa tự vào ô")
        expect(2 not in g.holds and 1 in g.holds, "giữ chỗ sau khi tự điền")
        self.app.store.remove("127.0.0.99")
        # lưu rồi cập nhật bố cục
        t.save_layout_as("Chờ camera")
        expect(t.b_save.cget("text") == "💾 Cập nhật", "nút Lưu chưa đổi thành Cập nhật")
        g.assign(5, self.mocks[4].host)
        expect(t.dirty, "sửa xong phải có dấu *")
        t.save_layout()
        saved = t.layouts()["Chờ camera"]["windows"][0]
        expect((saved["cells"][5] or {}).get("ip") == self.mocks[4].host and "1" in {str(k) for k in saved.get("holds", {})},
               f"cập nhật bố cục chưa ghi: {saved.get('holds')}")
        expect("Đã cập nhật bố cục 'Chờ camera'" in t.v_saved.get() and not t.dirty, "thông báo cập nhật: " + t.v_saved.get())
        t.load_layout("Chờ camera")
        yield 0.3
        expect(1 in t.grid.holds and (t.grid.cells[5] or {}).get("ip") == self.mocks[4].host, "nạp lại mất giữ chỗ")
        yield 0.5
        self.shot_window = self.root

    def step_37_chon_luoi_va_o_active(self):
        """Ô thả xuống chọn lưới (thay nút 1·4·8…); Video Wall: ô active nổi lên trên, bấm nhả lên PIP bị che = chọn PIP."""
        t = self.app.tabs["live"]
        self.select_tab(t.frame)
        t.grid.leave_zoom()
        t.grid.holds = {}
        cb = t.cb_grid
        expect("🧱 Video Wall" in cb.cget("values") and "16 ô (4×4)" in cb.cget("values"), "ô chọn lưới thiếu mục")
        cb.v_lbl.set("16 ô (4×4)")
        cb.event_generate("<<ComboboxSelected>>")
        yield 0.2
        expect(t.grid.grid == 16 and t.grid.wall is None, f"chọn 16 ô: lưới {t.grid.grid}")
        t.set_grid(4)
        expect(cb.v_lbl.get() == "4 ô (2×2)", "ô chọn lưới không theo lưới hiện tại: " + cb.v_lbl.get())
        cb.v_lbl.set("🧱 Video Wall")
        cb.event_generate("<<ComboboxSelected>>")
        yield 0.2
        g = t.grid
        expect(g.wall is not None and t.wall_bar.winfo_ismapped(), "chọn Video Wall từ ô thả xuống")
        g.set_wall([{"x": 0, "y": 0, "w": 1, "h": 1, "z": 0}, {"x": 0.08, "y": 0.1, "w": 0.4, "h": 0.45, "z": 1},
                    {"x": 0.3, "y": 0.35, "w": 0.4, "h": 0.45, "z": 2}])
        for i, m in enumerate(self.mocks[:3]):
            g.assign(i, m.host)
        t.v_wall_edit.set(True)
        t._wall_opts()
        w, h = g.size()
        ox, oy = int(0.35 * w), int(0.4 * h)                 # chỗ ô 2 và ô 3 chồng nhau
        expect(g.index_at(ox, oy) == 2, "chưa chọn gì: ô 3 (z cao) phải nằm trên")
        g.wall_press(int(0.12 * w), int(0.15 * h))           # bấm phần lộ ra của ô 2
        g._on_release(None)
        expect(g.wall_sel == 1 and g.layout()[-1][0] == 1, f"ô active phải nổi trên cùng: {g.layout()[-1][0]}")
        expect([t_["z"] for t_ in g.wall] == [0, 1, 2], "nổi active không được đổi thứ tự chồng đã lưu")
        expect(g.index_at(ox, oy) == 1, "thả camera vào chỗ chồng phải trúng ô đang nhìn thấy (ô active)")
        g.wall_press(int(0.65 * w), int(0.75 * h))           # bấm ô 3
        g._on_release(None)
        expect(g.wall_sel == 2 and g.layout()[-1][0] == 2, "bấm ô 3 -> ô 3 nổi lên")
        g.wall_press(int(0.12 * w), int(0.15 * h))           # quay lại ô 2
        g._on_release(None)
        yield from self.wait_until(lambda: g.frames_ok() >= 3, timeout=20, msg="Video Wall không có hình")
        yield 0.4
        self.shot_window = self.root

    def step_38_them_nguon_video(self):
        """Hộp 'Thêm nguồn video': cấu hình OBS qua mediamtx, thử + thêm luồng RTMP (máy chủ giả như mediamtx)."""
        import qc_mock
        import qc_sources as SRC
        t = self.app.tabs["live"]
        self.select_tab(t.frame)
        self.rtmp_url = "rtmp://127.0.0.1:19371/live/obs"
        qc_mock.rtmp_test_server(self.rtmp_url, seconds=60, label="OBS RTMP")
        w = self.app.add_source()
        self.extra_windows.append(w)
        w.attributes("-topmost", True)
        w.v["kind"].set("mediamtx")
        w.v["host"].set("192.168.1.20")
        w.v["push"].set("srt")
        w.v["read"].set("rtsp")
        yield 0.3
        txt = w.obs_txt.get("1.0", "end")
        expect("srt://192.168.1.20:8890?streamid=publish:obs" in txt and "rtsp://192.168.1.20:8554/obs" in txt,
               "cấu hình OBS / mediamtx sai: " + txt)
        w.v["kind"].set("url")
        w.v["url"].set(self.rtmp_url)
        w.v["name"].set("OBS sân khấu")
        yield 1.0
        w.test()
        yield from self.wait_until(lambda: w.v["status"].get().startswith(("✔", "✖")), timeout=20,
                                   msg="thử kết nối chưa xong")
        expect(w.v["status"].get().startswith("✔"), "thử RTMP: " + w.v["status"].get())
        w.v["kind"].set("mediamtx")                         # để ảnh chụp thấy cấu hình OBS
        yield 0.4
        self.shot_window = w
        self.src_dialog = w

    def step_39_nguon_video_live(self):
        """Nguồn RTMP (+ webcam thật nếu máy có) vào danh sách, lên hình ở Live view; không lẫn vào tab ONVIF."""
        import qc_mock
        import qc_sources as SRC
        w = self.src_dialog
        w.v["kind"].set("url")
        qc_mock.rtmp_test_server(self.rtmp_url, seconds=60, label="OBS RTMP")       # máy chủ giả chỉ phục vụ 1 lần
        w.ok()
        yield 0.3
        src = self.app.store.get("url:" + self.rtmp_url)
        expect(src and SRC.is_source(src) and src["model"] == "OBS sân khấu", f"chưa thêm nguồn: {src}")
        # webcam thật chỉ thử khi bật QC_SELFTEST_WEBCAM=1 (không tự bật camera của máy khi tự kiểm tra)
        names = SRC.list_webcams() if os.environ.get("QC_SELFTEST_WEBCAM") == "1" else []
        if names:
            self.app.store.upsert(SRC.make_source("webcam", SRC.webcam_url(names[0])))
        t = self.app.tabs["live"]
        t.grid.leave_zoom()
        t.grid.holds = {}
        t.set_grid(4)
        for i in range(64):
            t.grid.cells[i] = None
        t.grid.assign(0, src["ip"])
        t.grid.assign(1, self.mocks[0].host)
        if names:
            t.grid.assign(2, "webcam:" + names[0])
        need = 3 if names else 2
        yield from self.wait_until(lambda: t.grid.frames_ok() >= need, timeout=30,
                                   msg=f"nguồn video chưa lên hình ({t.grid.frames_ok()}/{need})")
        ti = self.app.tabs["imaging"]
        expect(src["ip"] not in [r["IP"] for r in ti.table.rows], "nguồn video không được hiện ở tab Hình ảnh (ONVIF)")
        tv = self.app.tabs["view"]
        tv.video.set_camera(src["ip"])
        expect("không có cài đặt ONVIF" in tv.video.v_status.get(), "Cài đặt video với nguồn OBS: " + tv.video.v_status.get())
        yield 0.5
        self.shot_window = self.root

    def step_40_bo_cuc_luoi_pho_bien(self):
        """Ô thả xuống có đủ bố cục phổ biến; 10 ô (2 lớn + 8) và 13 ô (1 lớn giữa + 12) đúng hình, ô lớn có hình."""
        import qc_liveview as L
        t = self.app.tabs["live"]
        self.select_tab(t.frame)
        t.grid.leave_zoom()
        t.grid.holds = {}
        vals = t.cb_grid.cget("values")
        expect(all(L.GRID_LABEL[n] in vals for n in L.GRIDS), "ô chọn lưới thiếu bố cục")
        for label, n in (("10 ô (2 lớn + 8)", 10), ("13 ô (1 lớn giữa + 12)", 13)):
            t.cb_grid.v_lbl.set(label)
            t.cb_grid.event_generate("<<ComboboxSelected>>")
            yield 0.2
            expect(t.grid.grid == n and t.grid.wall is None and len(t.grid.layout()) == n, f"chọn {label}: {t.grid.grid}")
        for i in range(64):
            t.grid.cells[i] = None
        for i, m in enumerate(self.mocks):
            t.grid.assign(i, m.host)
        w, h = t.grid.size()
        x, y, cw, ch = t.grid.rect_of(0)
        expect(abs(x - w / 4) <= 2 and abs(cw - w / 2) <= 2, f"ô lớn 13 ô phải ở giữa: {(x, y, cw, ch)}")
        expect(t.grid.stream_of(0) == "main" and t.grid.stream_of(1) == "sub", "13 ô: ô lớn luồng chính, ô nhỏ luồng phụ")
        yield from self.wait_until(lambda: t.grid.frames_ok() >= len(self.mocks), timeout=20, msg="bố cục 13 ô không có hình")
        yield 0.4
        self.shot_window = self.root

    def step_41_thong_tin_va_suc_khoe(self):
        """Live view: bật 'Thông tin camera' (tốc độ truyền, fps, cảnh báo) + thanh sức khoẻ máy (CPU, RAM, ổ đĩa)."""
        import qc_sources as SRC
        t = self.app.tabs["live"]
        self.select_tab(t.frame)
        t.grid.leave_zoom()
        t.grid.holds = {}
        t.set_grid(4)
        for i in range(64):
            t.grid.cells[i] = None
        bad = SRC.make_source("url", "rtmp://127.0.0.1:1/khong-co", "Nguồn hỏng")
        self.app.store.upsert(bad)
        for i, m in enumerate(self.mocks[:3]):
            t.grid.assign(i, m.host)
        t.grid.assign(3, bad["ip"])
        t.v_cam_info.set(True)
        t._toggle_info()
        t.v_health.set(True)
        t._toggle_health()
        expect(self.app.live_show_info and t.health_bar.winfo_ismapped(), "chưa bật thông tin / thanh sức khoẻ")
        yield from self.wait_until(lambda: t.grid.frames_ok() >= 3, timeout=20, msg="chưa có hình")
        yield 2.5                                     # chờ đủ 1 cửa sổ đo tốc độ
        from qc_video import POOL
        import qc_health as H
        from qc_tabs import stream_url
        st = POOL.get(stream_url(self.app.store.get(self.mocks[0].host), t.grid.stream_of(0))).stats()
        expect(st["kbps"] and st["fps"] > 0 and st["w"] > 0, f"thống kê luồng: {st}")
        yield from self.wait_until(lambda: any(r_ and r_.status == "Mất kết nối" for r_ in [
            POOL.get("rtmp://127.0.0.1:1/khong-co")]), timeout=20, msg="nguồn hỏng chưa báo mất kết nối")
        parts = t.update_health()
        txt = " | ".join(p[0] for p in parts)
        expect(txt.startswith("CPU ") and "RAM " in txt and ":" in txt and "luồng" in txt, "thanh sức khoẻ: " + txt)
        expect(any("cảnh báo" in p[0] and p[1] == "crit" for p in parts), "thanh sức khoẻ phải báo luồng lỗi: " + txt)
        expect("Mạng" in txt, "thanh sức khoẻ thiếu thông tin mạng: " + txt)
        t.frame.update_idletasks()
        hb = t.health_bar
        expect(hb.winfo_y() + hb.winfo_height() >= t.frame.winfo_height() - 8 and hb.winfo_y() > t.pw.winfo_y(),
               f"thanh sức khoẻ phải nằm dưới cùng (y={hb.winfo_y()}, khung cao {t.frame.winfo_height()})")
        expect(H.stream_line(st).count("·") >= 2, "dòng thông tin: " + H.stream_line(st))
        expect(H.status_badge(st)[0].startswith("● Đang phát ·") and "fps" in H.status_badge(st)[0],
               "nhãn tình trạng: " + H.status_badge(st)[0])
        bad_st = POOL.get("rtmp://127.0.0.1:1/khong-co").stats()
        expect(H.status_badge(bad_st)[1] == "crit" and "Mất kết nối" in H.status_badge(bad_st)[0],
               "nhãn nguồn hỏng: " + H.status_badge(bad_st)[0])
        yield 1.0
        self.shot_window = self.root

    def step_42_tat_thong_tin(self):
        t = self.app.tabs["live"]
        t.v_cam_info.set(False)
        t._toggle_info()
        t.v_health.set(False)
        t._toggle_health()
        yield 0.3
        expect(not self.app.live_show_info and not t.health_bar.winfo_ismapped(), "tắt thông tin / sức khoẻ")
        self.app.store.remove("url:rtmp://127.0.0.1:1/khong-co")

    def step_43_video_wall_mau_lon(self):
        """Video Wall: mẫu lớn (1 lớn giữa + 32), lưới tuỳ chọn 8×6, ô thả xuống có mọi bố cục lưới."""
        import qc_liveview as L
        t = self.app.tabs["live"]
        self.select_tab(t.frame)
        t.grid.leave_zoom()
        t.grid.holds = {}
        t.enter_wall()
        vals = t.cb_wall_preset.cget("values")
        expect(len(vals) >= 25 and "Lưới 64 ô (8×8)" in vals and "1 lớn giữa + 32 (6×6)" in vals,
               f"mẫu Video Wall: {len(vals)}")
        t.wall_custom(8, 6)
        yield 0.2
        expect(len(t.grid.wall) == 48 and "8×6 = 48 ô" in t.v_saved.get(), "lưới tuỳ chọn 8×6: " + t.v_saved.get())
        t.v_wall_preset.set("1 lớn giữa + 32 (6×6)")
        t.cb_wall_preset.event_generate("<<ComboboxSelected>>")
        yield 0.2
        g = t.grid
        expect(len(g.wall) == 33, f"mẫu 1 lớn giữa + 32: {len(g.wall)} ô")
        for i in range(64):
            g.cells[i] = None
        for i, m in enumerate(self.mocks):
            g.assign(i, m.host)
        t.v_wall_edit.set(False)
        t._wall_opts()
        expect(g.stream_of(0) == "main" and g.stream_of(1) == "sub", "ô lớn luồng chính, ô nhỏ luồng phụ")
        yield from self.wait_until(lambda: g.frames_ok() >= len(self.mocks), timeout=25, msg="Wall lớn không có hình")
        yield 0.4
        self.shot_window = self.root

    def step_44_nguon_man_hinh_video_am_thanh(self):
        """Nguồn Video (file, có tiếng) + Màn hình máy tính; màn hình làm nguồn phát (giả lập 2 màn hình) thì
        cửa sổ Live View không vào được; nghe tiếng 1 nguồn (âm lượng 0 khi tự kiểm tra) có vạch mức âm."""
        import numpy as np
        import av
        import qc_audio as AU
        import qc_sources as SRC
        AU.AUDIO.volume = 0.0
        path = os.path.join(self.out, "video_co_tieng.mp4")
        c = av.open(path, "w")
        v = c.add_stream("libx264", rate=15)
        v.width, v.height, v.pix_fmt = 640, 360, "yuv420p"
        a = c.add_stream("aac", rate=48000)
        a.layout = "stereo"
        for i in range(150):
            img = np.zeros((360, 640, 3), np.uint8)
            img[:, :] = (90, 40 + i % 100, 20)
            for pk in v.encode(av.VideoFrame.from_ndarray(img, format="bgr24")):
                c.mux(pk)
        tt = np.arange(48000 * 10) / 48000
        snd = (0.4 * np.sin(2 * np.pi * 440 * tt) * 32767).astype(np.int16)
        af = av.AudioFrame.from_ndarray(np.stack([snd, snd]).reshape(1, -1, order="F"), format="s16", layout="stereo")
        af.sample_rate = 48000
        for pk in a.encode(af):
            c.mux(pk)
        for st in (a, v):
            for pk in st.encode(None):
                c.mux(pk)
        c.close()
        old_env = os.environ.get("QC_FAKE_MONITORS")
        os.environ["QC_FAKE_MONITORS"] = "0,0,1920,1080;1920,0,1920,1080"      # giả lập 2 màn hình
        try:
            w = self.app.add_source()
            self.extra_windows.append(w)
            w.v["kind"].set("file")
            w.v["file"].set(path)
            w.v["name"].set("Video giới thiệu")
            w.ok()
            w = self.app.add_source()
            w.v["kind"].set("screen")
            w.v["mon"].set(w.mon_labels[1])
            w.v["block"].set(True)
            w.v["name"].set("Màn hình 2 (trình chiếu)")
            w.ok()
            t = self.app.tabs["live"]
            blocked = t.blocked()
            import qc_liveview as L
            m2 = L.ordered(L.monitors())[1]
            expect(blocked == {m2["name"]}, f"màn hình bị chặn: {blocked}")
            expect(t.detach_current(m2) is None and "nguồn phát" in t.v_saved.get(), "phải từ chối tách sang màn hình 2")
            expect(t.spread_all() == [], "Trải ra tất cả màn hình không được dùng màn hình 2")
            dw = t.detach_current(L.monitors()[0])
            expect(dw is not None, "tách sang màn hình 1 phải được")
            dw.top.geometry("+2200+100")                   # kéo cửa sổ vào màn hình 2
            dw.top.update_idletasks()
            expect(dw.guard() is True and L.monitor_of(dw.rect(), L.monitors()) != m2["name"],
                   f"cửa sổ phải bật về màn hình 1: {dw.rect()}")
            dw.close()
            t.windows = [x for x in t.windows if x is not dw]
        finally:
            if old_env is None:
                os.environ.pop("QC_FAKE_MONITORS", None)
            else:
                os.environ["QC_FAKE_MONITORS"] = old_env
        self.app.store.remove("screen:" + m2["name"])
        # hiển thị: video (có tiếng) + màn hình thật (không chặn) + camera
        mons = L.monitors()
        real = SRC.make_screen_source(L.primary(mons), "Màn hình chính", {}, block=False)
        self.app.store.upsert(real)
        self.select_tab(t.frame)
        t.grid.leave_zoom()
        t.grid.holds = {}
        t.set_grid(4)
        for i in range(64):
            t.grid.cells[i] = None
        fid = "file:" + path
        t.grid.assign(0, fid)
        t.grid.assign(1, real["ip"])
        t.grid.assign(2, self.mocks[0].host)
        yield from self.wait_until(lambda: t.grid.frames_ok() >= 3, timeout=25, msg="video / màn hình chưa lên hình")
        expect(t.grid.toggle_audio(0) is True and AU.AUDIO.playing(fid), "bật nghe tiếng video")
        yield from self.wait_until(lambda: (AU.AUDIO.level(fid) or 0) > 0.1, timeout=10, msg="chưa có mức âm thanh")
        expect(t.grid.toggle_audio(1) is None, "màn hình không chọn âm thanh thì không có nút nghe")
        yield 0.6
        self.shot_window = self.root
        self.av_file_id = fid

    def step_45_tat_tieng(self):
        import qc_audio as AU
        t = self.app.tabs["live"]
        expect(t.grid.toggle_audio(0) is False and not AU.AUDIO.playing(self.av_file_id), "tắt tiếng")
        AU.AUDIO.volume = 1.0
        yield 0.1

    def step_27_ptz_chuot_phai_live(self):
        for x in self.extra_windows:
            try:
                x.withdraw()
            except Exception:
                pass
        t = self.app.tabs["live"]
        self.select_tab(t.frame)
        m = self.mock("fixed", ptz=True)
        t.set_grid(4)
        t.grid.assign(0, m.host)
        p = self.app.open_ptz(m.host)
        p.top.geometry("+700+200")
        yield 0.5
        yield from self.wait_until(lambda: p.preset_list, msg="bảng PTZ không tải preset")
        m.clear()
        p.press(1, 0)
        yield 0.3
        p.release()
        yield from self.wait_until(lambda: "Stop" in m.actions(), msg="bảng PTZ: nhả nút không gửi Stop")
        acts = m.actions()
        expect(acts.index("ContinuousMove") < acts.index("Stop"), f"thứ tự lệnh: {acts}")
        expect(self.app.open_ptz(m.host) is p, "mở lại phải dùng bảng đang mở")
        self.shot_window = p.top
