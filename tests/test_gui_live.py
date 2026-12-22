"""L2 giao diện Live view (v2.1) với camera giả + event_generate: tách cửa sổ giữ bố cục, F11/Esc,
zoom chuột (quang -> số đến ×20, trả ống kính), màn hình giả, lưu/khôi phục bố cục."""
import os
import time

import numpy as np
import pytest

tk = pytest.importorskip("tkinter")

# Lỗi dọn biến Tk sai luồng chỉ hiện thành cảnh báo "Exception ignored": coi là lỗi để không bị che.
pytestmark = pytest.mark.filterwarnings("error::pytest.PytestUnraisableExceptionWarning")

import qc_liveview as L  # noqa: E402
import qc_onvif as O  # noqa: E402
from mock_onvif import MockCamera, make_test_video  # noqa: E402


def pump(root, sec=0.0, cond=None, timeout=15.0):
    t0 = time.time()
    while True:
        root.update()
        if cond is not None:
            if cond():
                return True
            if time.time() - t0 > timeout:
                return False
        elif time.time() - t0 >= sec:
            return True
        time.sleep(0.01)


def static_video(path, w=320, h=180):
    import cv2
    vw = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"mp4v"), 10, (w, h))
    img = np.full((h, w, 3), 90, np.uint8)
    cv2.putText(img, "STATIC", (20, 100), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (255, 255, 255), 2)
    for _ in range(20):
        vw.write(img)
    vw.release()
    return path


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    d = tmp_path_factory.mktemp("gui")
    vid = make_test_video(str(d / "v.mp4"), 320, 180, seconds=2, label="CAM")
    still = static_video(str(d / "still.mp4"))
    specs = {
        "plain1": dict(kind="fixed"), "plain2": dict(kind="fixed"), "plain3": dict(kind="fixed"),
        "plain4": dict(kind="fixed"),
        "zoom": dict(kind="motor", zoom=True, zoom_pos=0.9),               # ống kính motor: PTZ chỉ có zoom
        "zoom_nopos": dict(kind="motor", zoom=True, no_position=True, no_relative=True),
    }
    mocks = {}
    for i, (name, kw) in enumerate(specs.items()):
        uri = still if name == "zoom_nopos" else vid
        mocks[name] = MockCamera(host=f"127.0.0.{41 + i}", main_uri=uri, sub_uri=uri, **kw).start()
    os.environ["QUETCAMERA_HOME"] = str(d / "home")
    from qc_store import CameraStore, save_settings
    st = CameraStore()
    for m in mocks.values():
        st.upsert(m.info(), notify=False)
    save_settings({"cameras": st.to_settings()})
    yield mocks
    for m in mocks.values():
        m.stop()


def reset_layouts():
    from qc_store import save_settings
    save_settings({"last_state": None, "layouts": {}, "last_layout": ""})


def build_app():
    from tkinter import ttk, filedialog
    import QuetCamera as Q
    import qc_tabs
    from qc_store import load_settings
    from qc_ui import make_sort_table
    root = tk.Tk()
    root.geometry("1200x760+40+40")
    nb = ttk.Notebook(root)
    nb.pack(fill="both", expand=True)
    app = qc_tabs.App(root, nb, load_settings(), make_sort_table(tk, ttk, filedialog), None, selftest=True)
    app.build_tabs()
    live = app.tabs["live"]
    nb.select(live.frame)
    pump(root, 0.6)
    return root, app, live


def close_app(root, app):
    import gc
    app.close()
    root.destroy()
    gc.collect()          # xoá biến Tk trên thread chính (tránh "main thread is not in main loop")


@pytest.fixture(scope="module")
def shared(env):
    reset_layouts()
    root, app, live = build_app()
    yield root, app, live
    try:
        close_app(root, app)
    except Exception:
        pass


@pytest.fixture
def ui(env, shared):
    """Một app dùng chung cho cả module (tạo/huỷ Tk nhiều lần trong một tiến trình dễ lỗi); dọn trạng thái mỗi test."""
    root, app, live = shared
    for w in list(live.windows):
        w.close()
    live.grid.leave_zoom()
    for i in range(64):
        live.grid.cells[i] = None
    live.set_grid(4)
    app.v_keep_optical.set(False)
    reset_layouts()
    live.layout_name, live.dirty = "", False
    root.focus_force()
    pump(root, 0.2)
    yield root, app, live, env


def fill(live, mocks, names, grid=16):
    live.set_grid(grid)
    for i, n in enumerate(names):
        live.grid.assign(i, mocks[n].host)


def key(root, top, seq):
    """Phím thật luôn đến cửa sổ đang có focus: đưa focus vào cửa sổ đó trước (Tk chuyển phím giả về focus)."""
    top.focus_force()
    pump(root, 0.15)
    top.event_generate(seq)


def dbl(root, g, x, y):
    """Nhấp đúp thật: 2 lần bấm/nhả liền nhau (Tk không cho event_generate <Double-1>).
    Chờ 0,6 s trước để không dính với lần nhấp trước (Tk sẽ tính thành nhấp ba/bốn lần)."""
    pump(root, 0.6)
    t = int(time.monotonic() * 1000) & 0x7FFFFFFF      # sự kiện giả mặc định time=0: Tk sẽ đếm dồn số lần nhấp
    for k in range(2):
        g.label.event_generate("<ButtonPress-1>", x=x, y=y, button=1, time=t + 60 * k)
        g.label.event_generate("<ButtonRelease-1>", x=x, y=y, button=1, time=t + 60 * k + 20)
    pump(root, 0.05)


def cell_center(g, idx, fx=0.5, fy=0.5):
    x, y, w, h = g.rect_of(idx)
    return int(x + w * fx), int(y + h * fy)


def wheel(root, g, x, y, n=1, state=0):
    for _ in range(abs(n)):
        g.label.event_generate("<MouseWheel>", delta=120 if n > 0 else -120, x=x, y=y, state=state)
    pump(root, 0.15)


# ---------------------------------------------------------------- tách cửa sổ, F11, Esc
def test_detach_keeps_layout_and_title(ui):
    root, app, live, m = ui
    names = ["plain1", "plain2", "plain3", "plain4", "zoom"]
    fill(live, m, names)
    live.save_layout_as("A")
    w = live.detach_current()
    pump(root, 0.5)
    assert w.grid.grid == 16
    assert [c["ip"] if c else None for c in w.grid.cells[:6]] == [m[n].host for n in names] + [None]
    assert "A" in w.top.title() and "16 ô" in w.top.title()


def test_close_detached_drops_tk_vars(ui):
    """Đóng cửa sổ tách phải bỏ biến Tk ngay trên luồng chính, không để bộ gom rác dọn trên luồng zoom quang."""
    root, app, live, m = ui
    fill(live, m, ["plain1"], 4)
    w = live.detach_current()
    pump(root, 0.3)
    w.close()
    pump(root, 0.1)
    assert w.v_grid is None and w.v_mon is None


def test_f11_in_detached_toggles_only_itself(ui):
    root, app, live, m = ui
    fill(live, m, ["plain1", "plain2"], 4)
    w = live.detach_current()
    pump(root, 0.4)
    before = (len(live.windows), w.grid.to_dict())
    key(root, w.top, "<F11>")
    pump(root, 0.5)
    assert len(live.windows) == before[0] and w.full and w.grid.to_dict() == before[1]
    mon = w.monitor()
    assert L.window_rect(w.top) == mon["rect"]                     # đúng vùng màn hình đang đứng
    key(root, w.top, "<Escape>")
    pump(root, 0.4)
    assert not w.full and w in live.windows                         # Esc: chỉ thoát toàn màn hình


def test_f11_in_main_opens_one_and_closes(ui):
    root, app, live, m = ui
    fill(live, m, ["plain1", "plain2", "plain3"], 4)
    live.save_layout_as("A")
    n0 = len(live.windows)
    key(root, root, "<F11>")
    pump(root, 0.5)
    assert len(live.windows) == n0 + 1
    f = live.windows[-1]
    assert f.from_f11 and f.full and "A" in f.top.title()
    assert [c["ip"] if c else None for c in f.grid.cells[:3]] == [m[n].host for n in ("plain1", "plain2", "plain3")]
    key(root, root, "<F11>")                                     # F11 lần 2 ở tab: đóng, không mở thêm
    pump(root, 0.4)
    assert len(live.windows) == n0
    key(root, root, "<F11>")
    pump(root, 0.4)
    f = live.windows[-1]
    key(root, f.top, "<Escape>")                                 # Esc ở cửa sổ F11: đóng hẳn
    pump(root, 0.4)
    assert len(live.windows) == n0


# ---------------------------------------------------------------- zoom số
def test_wheel_digital_zoom_point_fixed_pan_reset(ui):
    root, app, live, m = ui
    fill(live, m, ["plain1"], 4)
    g = live.grid
    assert pump(root, cond=lambda: g.frames_ok() >= 1)
    x0, y0, cw, ch = g.rect_of(0)
    x, y = x0 + int(cw * 0.7), y0 + int(ch * 0.3)
    m["plain1"].clear()
    wheel(root, g, x, y, 3)
    st = g.cells[0]["zoom"]
    assert abs(st["z"] - 1.953125) < 1e-6
    before = L.source_point(L.new_zoom(), x - x0, y - y0, cw, ch, g.aspect(0))
    after = L.source_point(st, x - x0, y - y0, cw, ch, g.aspect(0))
    assert abs((after[0] - before[0]) * cw) <= 2 and abs((after[1] - before[1]) * ch) <= 2
    cx0 = st["cx"]
    g.label.event_generate("<ButtonPress-1>", x=x, y=y)
    g.label.event_generate("<B1-Motion>", x=x - 60, y=y)
    pump(root, 0.1)
    assert st["cx"] > cx0                                            # kéo trái -> xem sang phải
    g.label.focus_force()
    g.hover = 0
    g.label.event_generate("<Key-0>")
    pump(root, 0.1)
    assert "zoom" not in g.cells[0]
    assert not [a for a in m["plain1"].actions() if a not in ("GetImagingSettings",)]   # không gửi lệnh camera


def test_double_click_then_wheel_and_back(ui):
    root, app, live, m = ui
    fill(live, m, ["plain1", "plain2"], 4)
    g = live.grid
    x, y = cell_center(g, 1)
    dbl(root, g, x, y)
    pump(root, 0.2)
    assert g.zoom == 1 and len(g.layout()) == 1
    x, y = cell_center(g, 1)
    wheel(root, g, x, y, 2)
    assert g.cells[1]["zoom"]["z"] > 1.5
    dbl(root, g, x, y)
    pump(root, 0.2)
    assert g.zoom is None and len(g.layout()) == 4 and "zoom" not in g.cells[1]


def test_no_optical_camera_digital_to_20_no_commands(ui):
    root, app, live, m = ui
    fill(live, m, ["plain1"], 1)
    g = live.grid
    m["plain1"].clear()
    x, y = cell_center(g, 0)
    wheel(root, g, x, y, 40)
    assert g.cells[0]["zoom"]["z"] == 20.0
    assert g.stream_of(0) == "main"                                  # > ×2 tự luồng chính
    assert not [a for a in m["plain1"].actions() if a not in ("GetImagingSettings",)]


# ---------------------------------------------------------------- zoom quang -> số
def ctl_of(app, mock):
    return app.optical.get(mock.host)


def test_optical_then_digital_then_restore(ui):
    root, app, live, m = ui
    z = m["zoom"]
    z.ptz_pos["zoom"] = 0.9
    fill(live, m, ["plain1", "zoom"], 4)
    g = live.grid
    x, y = cell_center(g, 1)
    dbl(root, g, x, y)
    pump(root, 0.2)
    z.clear()
    x, y = cell_center(g, 1)
    wheel(root, g, x, y, 3)
    ctl = ctl_of(app, z)
    assert ctl is not None
    assert pump(root, cond=lambda: ctl.maxed and "zoom" in g.cells[1], timeout=40), ("không chuyển sang zoom số", ctl.log, ctl.warn)
    rel = [b for b in z.bodies("RelativeMove")]
    assert len(rel) == 2 and 'x="0.05"' in rel[0]                    # 0.9 -> 0.95 -> 1.0
    assert abs(g.cells[1]["zoom"]["z"] - 1.25) < 1e-6                # nấc thứ 3 thành zoom số
    assert pump(root, cond=lambda: ("stop",) in ctl.log, timeout=5)
    assert pump(root, cond=lambda: any(e[0] == "af" for e in ctl.log), timeout=10)   # Auto Focus sau zoom
    assert z.bodies("SetImagingSettings")                            # camera motor (MANUAL) -> AF qua ONVIF
    wheel(root, g, x, y, 40)
    assert g.cells[1]["zoom"]["z"] == 20.0                           # dừng đúng ×20
    # zoom ra: số về ×1 trước rồi mới quang ra
    z.clear()
    wheel(root, g, x, y, -20)
    assert "zoom" not in g.cells[1] or g.cells[1]["zoom"]["z"] <= 1.001
    assert pump(root, cond=lambda: any('x="-0.05"' in b for b in z.bodies("RelativeMove")), timeout=10)
    # thoát 1×1 -> trả ống kính về vị trí ban đầu (0.9) + Auto Focus
    z.clear()
    dbl(root, g, x, y)
    assert pump(root, cond=lambda: any(e[0] == "restore" for e in ctl.log), timeout=15)
    assert any('x="0.9"' in b for b in z.bodies("AbsoluteMove"))
    assert pump(root, cond=lambda: abs(z.ptz_pos["zoom"] - 0.9) < 0.01, timeout=5)


def test_keep_optical_on_exit(ui):
    root, app, live, m = ui
    z = m["zoom"]
    z.ptz_pos["zoom"] = 0.5
    app.v_keep_optical.set(True)
    fill(live, m, ["zoom"], 1)
    g = live.grid
    x, y = cell_center(g, 0)
    dbl(root, g, x, y)        # lưới 1 ô: nhấp đúp vẫn là 1×1
    pump(root, 0.2)
    wheel(root, g, x, y, 1)
    ctl = ctl_of(app, z)
    assert pump(root, cond=lambda: ctl.moved and not ctl.busy, timeout=10), (ctl.moved, ctl.busy, ctl.maxed, ctl.at_wide, ctl.log[-6:], g.zoom, g.cells[0], app.optical_ctl(z.host) is ctl)
    z.clear()
    g.reset_zoom(0)
    pump(root, 1.0)
    assert not z.bodies("AbsoluteMove")
    app.v_keep_optical.set(False)


def test_no_position_two_unchanged_goes_digital(ui):
    root, app, live, m = ui
    zn = m["zoom_nopos"]
    fill(live, m, ["zoom_nopos"], 4)
    g = live.grid
    assert pump(root, cond=lambda: g.frames_ok() >= 1)
    x, y = cell_center(g, 0)
    dbl(root, g, x, y)
    pump(root, 0.3)
    x, y = cell_center(g, 0)
    wheel(root, g, x, y, 4)                                         # ảnh tĩnh: 3 lần không đổi -> hết quang
    ctl = ctl_of(app, zn)
    assert pump(root, cond=lambda: ctl.maxed and "zoom" in g.cells[0], timeout=20)
    assert zn.bodies("ContinuousMove") and zn.bodies("Stop")        # không có RelativeMove: xung ContinuousMove


def test_shift_digital_only_and_grid_ctrl_optical(ui):
    root, app, live, m = ui
    z = m["zoom"]
    z.ptz_pos["zoom"] = 0.2
    fill(live, m, ["zoom", "plain1"], 4)
    g = live.grid
    x, y = cell_center(g, 0)
    z.clear()
    wheel(root, g, x, y, 2)                                         # ô lưới: chỉ zoom số
    pump(root, 0.8)
    assert g.cells[0]["zoom"]["z"] > 1.5 and not z.bodies("RelativeMove")
    dbl(root, g, x, y)
    pump(root, 0.2)
    x, y = cell_center(g, 0)
    wheel(root, g, x, y, 2, state=0x1)                              # Shift: chỉ số, kể cả 1×1
    pump(root, 0.8)
    assert not z.bodies("RelativeMove")
    dbl(root, g, x, y)
    pump(root, 0.2)
    x, y = cell_center(g, 0)
    wheel(root, g, x, y, 1, state=0x4)                              # Ctrl trên ô lưới: zoom quang
    assert pump(root, cond=lambda: bool(z.bodies("RelativeMove")), timeout=8)


# ---------------------------------------------------------------- màn hình giả, lưu/khôi phục
# Mở / đóng / mở lại app = tạo Tk nhiều lần: chạy mỗi lần trong một tiến trình con riêng (Tk tạo lại nhiều lần
# trong cùng tiến trình hay lỗi "Can't find a usable init.tcl" trên máy CI).
CHILD = r"""
import json, os, sys, time
sys.path.insert(0, sys.argv[1]); sys.path.insert(0, os.path.join(sys.argv[1], "tests"))
import test_gui_live as T, qc_liveview as L
phase, ips = sys.argv[2], json.loads(sys.argv[3])
if phase == "save":
    T.reset_layouts()
root, app, live = T.build_app()
out = {}
try:
    if phase == "save":
        live.set_grid(4)
        for i, ip in enumerate(ips[:2]):
            live.grid.assign(i, ip)
        mon2 = L.ordered(L.monitors())[1]
        w = live.detach_current(mon2, full=True)
        T.pump(root, 0.6)
        out["full_rect"], out["mon2"] = w.rect(), mon2
        w.set_full(False)
        T.pump(root, 0.3)
        w.grid.assign(3, ips[2])
        live.save_layout_as("Hai màn")
        out["saved"] = live.layouts()["Hai màn"]
    else:
        T.pump(root, 0.8)
        out["name"], out["n"] = live.layout_name, len(live.windows)
        w = live.windows[0]
        out["mon"], out["title"] = w.monitor()["name"], w.top.title()
        out["cell3"], out["main1"] = w.grid.cells[3]["ip"], live.grid.cells[1]["ip"]
finally:
    T.close_app(root, app)
print("RESULT=" + json.dumps(out, ensure_ascii=False))
"""


def run_child(phase, ips):
    import json
    import subprocess
    import sys
    root_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = dict(os.environ, QC_FAKE_MONITORS="0,0,960,1080;960,0,960,1080", PYTHONIOENCODING="utf-8")
    r = subprocess.run([sys.executable, "-c", CHILD, root_dir, phase, json.dumps(ips)], capture_output=True,
                       text=True, encoding="utf-8", env=env, timeout=120)
    line = next((ln for ln in r.stdout.splitlines() if ln.startswith("RESULT=")), None)
    assert line, r.stdout[-2000:] + r.stderr[-2000:]
    return json.loads(line[7:])


def test_fake_monitor_2_and_layout_restore(env):
    ips = [env["plain1"].host, env["plain2"].host, env["plain3"].host]
    a = run_child("save", ips)
    mon2 = a["mon2"]
    assert a["full_rect"] == mon2["rect"]                             # toàn màn hình = đúng vùng màn hình 2
    w = a["saved"]["windows"][1]
    assert w["monitor"] == mon2["name"] and w["rel"] and w["grid"] == 4
    b = run_child("open", ips)                                        # mở lại app: tự khôi phục bố cục
    assert b["name"] == "Hai màn" and b["n"] == 1 and b["mon"] == mon2["name"]
    assert b["cell3"] == ips[2] and b["main1"] == ips[1]
    assert "Hai màn" in b["title"] and "Màn hình 2" in b["title"]


# ---------------------------------------------------------------- mở nhiều bố cục cùng lúc
def two_layouts(live, mocks):
    """TV2 rồi TV1 (đều chỉ nằm trong tab); kết thúc: TV1 đang mở trong tab."""
    fill(live, mocks, ["plain2"], grid=9)
    live.save_layout_as("TV2")
    live.set_grid(4)
    live.grid.cells[0] = None
    live.grid.assign(0, mocks["plain1"].host)
    live.save_layout_as("TV1")


def test_pick_layout_keeps_open_one(ui):
    root, app, live, mocks = ui
    two_layouts(live, mocks)
    live.pick_layout("TV2")
    pump(root, 0.4)
    assert live.layout_name == "TV1" and live.v_layout.get() == "TV1"          # tab giữ nguyên
    assert live.grid.cells[0]["ip"] == mocks["plain1"].host
    (w,) = live.extra_windows("TV2")
    assert w.grid.grid == 9 and w.grid.cells[0]["ip"] == mocks["plain2"].host
    assert "TV2" in w.top.title() and "TV1" not in w.top.title()
    assert not live.dirty and not live.extra_dirty
    assert live.pick_layout("TV2") is None and len(live.extra_windows("TV2")) == 1   # chọn lại: không mở trùng
    # sửa ở cửa sổ riêng: chỉ TV2 đổi, lưu xong giữ dạng nằm trong tab + chỗ đặt cửa sổ
    w.grid.assign(1, mocks["plain3"].host)
    assert live.extra_dirty == {"TV2"} and not live.dirty
    live.save_extra("TV2")
    lay = live.layouts()
    (m,) = lay["TV2"]["windows"]
    assert m["embedded"] and m["win"]["rect"] and m["cells"][1]["ip"] == mocks["plain3"].host
    assert len(lay["TV1"]["windows"]) == 1 and not live.extra_dirty            # TV1 không dính cửa sổ của TV2
    live._fill_open_menu()
    assert live.b_open["text"] == "Đang mở (2)"
    # đưa TV2 vào tab: thành bố cục trong tab, hết cửa sổ riêng, vẫn nhớ chỗ đặt
    live.load_layout("TV2")
    assert live.layout_name == "TV2" and not live.windows and live.grid.cells[1]["ip"] == mocks["plain3"].host
    live.save_layout()
    assert live.layouts()["TV2"]["windows"][0]["win"] == m["win"]


def test_tab_switch_keeps_extra_and_old_mode(ui):
    root, app, live, mocks = ui
    two_layouts(live, mocks)
    live.save_layout_as("TV3")
    live.open_extra("TV2")
    live.load_layout("TV1")                                                    # đổi bố cục trong tab: TV2 không bị đóng
    assert live.layout_name == "TV1" and live.open_extras() == ["TV2"]
    live.extra_windows("TV2")[0].user_close()
    assert not live.windows and not live.open_extras()
    live.v_multi.set(False)
    try:
        live.pick_layout("TV2")                                                # cách cũ: thay trong tab
        assert live.layout_name == "TV2" and not live.windows
    finally:
        live.v_multi.set(True)


def test_extra_keeps_main_grid_when_its_window_closed(ui):
    root, app, live, mocks = ui
    fill(live, mocks, ["plain1"], grid=4)
    live.detach_empty(4)
    live.save_layout_as("Hai cửa sổ")
    for w in list(live.windows):
        w.close()
    live.save_layout_as("Khác")
    wins = live.open_extra("Hai cửa sổ")
    assert len(wins) == 2
    next(w for w in wins if w.main_grid).user_close()
    live.save_extra("Hai cửa sổ")
    s = live.layouts()["Hai cửa sổ"]["windows"]
    assert len(s) == 2 and s[0]["embedded"] and s[0]["cells"][0]["ip"] == mocks["plain1"].host


def test_restore_state_reopens_extras(ui):
    root, app, live, mocks = ui
    two_layouts(live, mocks)
    live.open_extra("TV2")[0].grid.assign(2, mocks["plain3"].host)             # thay đổi chưa lưu
    extras = [dict(live.extra_layout(n), dirty=n in live.extra_dirty) for n in live.open_extras()]
    state = dict(live.current_layout(), extras=extras)
    live.close_extra("TV2")
    live._restore_state(state)
    assert live.layout_name == "TV1" and live.extra_dirty == {"TV2"}
    assert live.extra_windows("TV2")[0].grid.cells[2]["ip"] == mocks["plain3"].host
