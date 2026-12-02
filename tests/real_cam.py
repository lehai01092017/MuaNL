# -*- coding: utf-8 -*-
"""L4 – thử trên camera thật trong LAN. Chạy tay: python tests\\real_cam.py
- Danh sách thiết bị: tests/devices.local.json (KHÔNG commit).
- Tài khoản: đọc từ thiết lập QuetCamera trên máy này (DPAPI). Không in / không ghi mật khẩu ra đâu cả.
- Quy tắc ghi: đọc cũ -> ghi -> đọc lại -> trả lại cũ -> đọc lại xác nhận. Không trả lại được -> dừng ngay, mã 3.
Kết quả: test-report/real_cam.md
"""
import json
import os
import socket
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ.pop("QUETCAMERA_HOME", None)            # dùng thiết lập thật của người dùng (chỉ đọc tài khoản)

import QuetCamera as Q   # noqa: E402
import qc_onvif as O     # noqa: E402

PORTS = [80, 8000, 8080, 8899, 2020]
REPORT = []
STOP = False


def log(s=""):
    print(s)
    REPORT.append(s)


def tcp_open(ip, port, t=1.5):
    try:
        with socket.create_connection((ip, port), timeout=t):
            return True
    except OSError:
        return False


def grab(url, timeout=12):
    import cv2
    os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp|timeout;5000000")
    t0 = time.time()
    cap = cv2.VideoCapture(url, cv2.CAP_FFMPEG)
    ok, frame = False, None
    while time.time() - t0 < timeout and cap.isOpened():
        ok, frame = cap.read()
        if ok:
            break
    cap.release()
    return (f"{frame.shape[1]}x{frame.shape[0]}", round(time.time() - t0, 1)) if ok else (None, round(time.time() - t0, 1))


def find_login(ip, creds):
    row = Q.scan_one(ip, PORTS, creds, 4.0)
    if not row:
        return None, "không trả lời"
    if not row.get("_cred"):
        return None, row.get("Trạng thái", "")
    return row, row["Trạng thái"]


def test_imaging_write(cam, vs, folder):
    """Ghi thử Độ sáng: cũ -> cũ±10 -> đọc lại -> trả lại cũ -> đọc lại."""
    global STOP
    cur = cam.imaging_settings(vs)
    opt = cam.imaging_options(vs)
    if "Brightness" not in cur:
        log("  - Ghi Imaging: camera không có Brightness → bỏ qua")
        return "không có Brightness"
    old = cur["Brightness"]
    rng = opt.get("Brightness", {"min": 0, "max": 100})
    step = (rng["max"] - rng["min"]) * 0.1
    new = old + step if old + step <= rng["max"] else old - step
    new = round(new, 2) if isinstance(old, float) else int(round(new))
    res = O.apply_imaging(cam, vs, {"Brightness": new}, folder)
    time.sleep(1)
    got = cam.imaging_settings(vs).get("Brightness")
    log(f"  - Ghi Độ sáng {O.fmt(old)} → {O.fmt(new)}: {res}; đọc lại = {O.fmt(got)}")
    cam.set_imaging(vs, {"Brightness": old}, cur)
    time.sleep(1)
    back = cam.imaging_settings(vs).get("Brightness")
    if back is None or abs(float(back) - float(old)) > 0.6:
        STOP = True
        log(f"  - **KHÔNG TRẢ LẠI ĐƯỢC** Độ sáng (đang {back}, cũ {old}) → DỪNG")
        return "KHÔNG TRẢ LẠI ĐƯỢC"
    log(f"  - Trả lại Độ sáng = {O.fmt(back)} ✓")
    ok_write = got is not None and abs(float(got) - float(new)) <= 0.6
    return "đạt" if ok_write else f"ghi không đổi (đọc lại {got})"


def test_autofocus(cam, vs, folder):
    global STOP
    before = {}
    try:
        before = cam.imaging_settings(vs) if vs else {}
    except Exception:
        pass
    ok, how = O.auto_focus(cam, vs, folder)
    log(f"  - Auto Focus: {'OK' if ok else 'KHÔNG'} – {how}")
    if "Focus.AutoFocusMode" in before:
        time.sleep(1)
        after = cam.imaging_settings(vs).get("Focus.AutoFocusMode")
        if after != before["Focus.AutoFocusMode"]:
            try:
                cam.set_imaging(vs, {"Focus.AutoFocusMode": before["Focus.AutoFocusMode"]}, before)
                after = cam.imaging_settings(vs).get("Focus.AutoFocusMode")
            except Exception:
                pass
            if after != before["Focus.AutoFocusMode"]:
                STOP = True
                log(f"  - **Focus mode không trả lại được** ({after} ≠ {before['Focus.AutoFocusMode']}) → DỪNG")
                return "KHÔNG TRẢ LẠI ĐƯỢC"
        log(f"  - Focus mode sau Auto Focus = {after} (như cũ) ✓")
    return ("đạt – " if ok else "không hỗ trợ – ") + how


def near(a, b, tol=0.03):
    return a is not None and b is not None and abs(float(a) - float(b)) <= tol


def test_ptz(cam, info):
    """Di chuyển nhỏ, zoom, gọi preset có sẵn, lưu preset thử vào số trống rồi xoá, trả về vị trí ban đầu."""
    global STOP
    p = info["main_token"]
    st0 = cam.ptz_status(p)
    log(f"  - Vị trí ban đầu: pan={st0['pan']} tilt={st0['tilt']} zoom={st0['zoom']}")
    if st0["pan"] is None:
        log("  - Camera không báo vị trí (GetStatus) → không di chuyển để chắc chắn trả lại được; chỉ đọc preset")
        pres = cam.ptz_presets(p)
        log(f"  - Preset có sẵn: {len(pres)}")
        return "chỉ đọc (không có vị trí)"
    out = []
    cam.ptz_continuous(p, pan=0.3)
    time.sleep(0.6)
    cam.ptz_stop(p)
    time.sleep(1.5)
    st1 = cam.ptz_status(p)
    out.append("pan " + ("có đổi" if not near(st1["pan"], st0["pan"], 0.002) else "KHÔNG đổi"))
    if st0["zoom"] is not None:
        cam.ptz_continuous(p, zoom=0.3)
        time.sleep(0.6)
        cam.ptz_stop(p)
        time.sleep(1.5)
        st2 = cam.ptz_status(p)
        out.append("zoom " + ("có đổi" if not near(st2["zoom"], st0["zoom"], 0.002) else "KHÔNG đổi"))
    pres = cam.ptz_presets(p)
    log(f"  - Preset có sẵn: {len(pres)} ({', '.join(x['name'] or x['token'] for x in pres[:6])}{'…' if len(pres) > 6 else ''})")
    if pres:
        cam.ptz_goto_preset(p, pres[0]["token"])
        time.sleep(4)
        out.append(f"gọi preset '{pres[0]['name'] or pres[0]['token']}' OK")
    used = {x["token"] for x in pres}
    nums = [int(t) for t in used if t.isdigit()]
    free = str(max(nums) + 1) if nums else None
    if free and free in used:
        free = None
    tok = None
    try:
        tok = cam.ptz_set_preset(p, "QC_THU", free) if free else cam.ptz_set_preset(p, "QC_THU")
    except O.OnvifError:
        tok = cam.ptz_set_preset(p, "QC_THU")
    if tok in used:
        STOP = True
        log(f"  - **Camera ghi đè preset có sẵn {tok}** → DỪNG")
        return "GHI ĐÈ PRESET"
    cam.ptz_remove_preset(p, tok)
    after = {x["token"] for x in cam.ptz_presets(p)}
    out.append(f"lưu preset thử số {tok} rồi xoá: " + ("OK" if after == used else f"danh sách khác ({len(after)} vs {len(used)})"))
    cam.ptz_absolute(p, st0["pan"], st0["tilt"], st0["zoom"])
    time.sleep(5)
    st9 = cam.ptz_status(p)
    if not (near(st9["pan"], st0["pan"]) and near(st9["tilt"], st0["tilt"]) and
            (st0["zoom"] is None or near(st9["zoom"], st0["zoom"]))):
        STOP = True
        log(f"  - **KHÔNG TRẢ ĐƯỢC VỊ TRÍ BAN ĐẦU** (đang pan={st9['pan']} tilt={st9['tilt']} zoom={st9['zoom']}) → DỪNG")
        return "KHÔNG TRẢ LẠI ĐƯỢC"
    out.append("đã trả về vị trí ban đầu ✓")
    return "; ".join(out)


def main():
    folder = os.path.join(ROOT, "test-report")
    os.makedirs(folder, exist_ok=True)
    bk = os.path.join(folder, "backup_real")
    with open(os.path.join(ROOT, "tests", "devices.local.json"), encoding="utf-8") as f:
        devs = json.load(f)["devices"]
    creds = Q.parse_creds(Q.unprotect(Q.load_settings().get("cam_creds", "")))
    log("# L4 – camera thật")
    log(f"Ngày: {time.strftime('%d/%m/%Y %H:%M')} · số tài khoản trong thiết lập QuetCamera: {len(creds)} (không ghi ra đây)")
    log("")
    if not creds:
        log("**Chưa có tài khoản** trong thiết lập QuetCamera → chỉ kiểm tra kết nối.")
    summary = []
    for d in devs:
        if STOP:
            break
        ip = d["ip"]
        log(f"## {ip} – {d['name']}")
        alive = Q.ping(ip, 1000) or any(tcp_open(ip, p) for p in (80, 554, 8000))
        if not alive:
            log("- Không thấy thiết bị từ máy này (ping và TCP 80/554/8000 đều không trả lời)")
            summary.append((ip, d["name"], "không kết nối được", "", ""))
            log("")
            continue
        row, st = find_login(ip, creds) if creds else (None, "chưa có tài khoản")
        if not row:
            log(f"- Đăng nhập ONVIF: {st}")
            summary.append((ip, d["name"], st, "", ""))
            log("")
            continue
        user, pw = row["_cred"]
        try:
            info = O.enrich(ip, row["Cổng ONVIF"], user, pw, row.get("_web_port"))
        except Exception as e:
            log(f"- Đọc ONVIF lỗi: {e}")
            summary.append((ip, d["name"], f"lỗi {e}", "", ""))
            continue
        log(f"- {info.get('maker')} {info.get('model')} · FW {info.get('firmware')} · cổng ONVIF {info['port']}")
        log(f"- Dịch vụ: {', '.join(sorted(k for k in info['xaddr'] if info['xaddr'][k]))}")
        log(f"- Luồng chính {info.get('main_res')} · phụ {info.get('sub_res')} · Imaging: {info['imaging']} · "
            f"Focus motor: {info['focus']} · PTZ: {info['ptz']}")
        cam = O.Camera.from_info(info)
        vs = info.get("vs_token")
        read = "-"
        if info["imaging"]:
            try:
                s = cam.imaging_settings(vs)
                o = cam.imaging_options(vs)
                read = f"{len(s)} thông số, {len(o)} dải"
                log(f"- Đọc Imaging: {read}: " + ", ".join(f"{k}={O.fmt(v)}" for k, v in list(s.items())[:8]))
            except Exception as e:
                read = f"lỗi {e}"
                log(f"- Đọc Imaging lỗi: {e}")
        stream = "-"
        if d.get("streams") or d.get("test") or ip.endswith(".11"):
            for which in ("main", "sub"):
                uri = info.get(f"{which}_uri")
                if uri:
                    res, t = grab(O.rtsp_with_auth(uri, user, pw))
                    log(f"- Luồng {which}: {'có hình ' + res if res else 'KHÔNG mở được'} ({t} s)")
                    stream = (stream if stream != "-" else "") + f"{which}={'OK ' + res if res else 'lỗi'} "
        result = []
        if d.get("test") and not d.get("read_only"):
            try:
                if d.get("write_imaging") and info["imaging"]:
                    result.append("Ghi ảnh: " + test_imaging_write(cam, vs, bk))
                if d.get("autofocus") and not STOP:
                    result.append("AF: " + test_autofocus(cam, vs, bk))
                if d.get("ptz") and info["ptz"] and not STOP:
                    result.append("PTZ: " + test_ptz(cam, info))
            except Exception as e:
                result.append(f"lỗi: {e}")
                log(f"- Lỗi khi thử ghi: {e}")
        summary.append((ip, d["name"], f"OK ({info.get('maker')} {info.get('model')})", read + " · " + stream.strip(),
                        "; ".join(result)))
        log("")
    log("## Tóm tắt")
    log("| IP | Thiết bị | ONVIF | Đọc (Imaging · luồng) | Ghi thử |")
    log("|---|---|---|---|---|")
    for r in summary:
        log("| " + " | ".join(str(x) for x in r) + " |")
    if STOP:
        log("\n**ĐÃ DỪNG: không trả lại được thông số/vị trí cũ – cần anh kiểm tra.**")
    with open(os.path.join(folder, "real_cam.md"), "w", encoding="utf-8") as f:
        f.write("\n".join(REPORT) + "\n")
    return 3 if STOP else 0


if __name__ == "__main__":
    for s in (sys.stdout, sys.stderr):
        try:
            s.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass
    sys.exit(main())
