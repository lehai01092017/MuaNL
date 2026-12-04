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
