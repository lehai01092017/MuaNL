# -*- coding: utf-8 -*-
"""
QUÉT CAMERA – lấy IP, MAC, hãng, model, firmware, serial của camera IP qua chuẩn ONVIF
            + tab Ping dải IP + tự cập nhật phiên bản.
Tác giả: Hailm – hai.le@tnnsi.vn

Chạy:   nhấp đúp QuetCamera.exe   (hoặc: python QuetCamera.py)
Dòng lệnh (không giao diện):
   python QuetCamera.py --range 192.168.1.1-254 --cred admin:123456 --cred admin:Abc@123 --out ketqua.xlsx
   python QuetCamera.py --ping 192.168.1.1-254 --out ping.xlsx
Dải IP: 192.168.1.1-254 | 192.168.1.10-192.168.2.50 | 192.168.1.0/24 | 192.168.1.25 (cách nhau dấu phẩy)
Chỉ dùng thư viện có sẵn của Python 3.
"""
import argparse
import base64
import datetime as dt
import hashlib
import ipaddress
import json
import os
import platform
import queue
import re
import socket
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request
import webbrowser
import zipfile
from concurrent.futures import ThreadPoolExecutor, as_completed
from xml.sax.saxutils import escape

APP_NAME = "Quét camera"
APP_VERSION = "dev"   # bản build trên GitHub tự thay bằng số phiên bản, vd "1.12"
APP_AUTHOR = "Hailm"
APP_EMAIL = "hai.le@tnnsi.vn"
UPDATE_URL = os.environ.get(
    "QUETCAMERA_UPDATE_URL",
    "https://raw.githubusercontent.com/lehai01092017/QuetCamera-update/main/version.json")

DEFAULT_PORTS = "80,8000,8080,8899,2020"
CAM_COLUMNS = ["STT", "IP", "Dải", "MAC", "Hãng (MAC)", "Loại (đoán)", "Tin cậy", "Hãng", "Model", "Firmware", "Serial",
               "Hardware ID", "Cổng ONVIF", "Tài khoản", "Trạng thái", "Căn cứ", "Nguồn MAC"]
PING_COLUMNS = ["STT", "IP", "Dải", "Trạng thái", "Phản hồi (ms)", "TB (ms)", "Mất (%)", "Gửi/Nhận", "TTL", "MAC",
                "Hãng (MAC)", "Loại (đoán)", "Tin cậy", "Tên máy", "Đổi trạng thái", "Căn cứ", "Nguồn MAC"]
HIDDEN_COLUMNS = ["Căn cứ", "Nguồn MAC"]           # cột ẩn được (mặc định ẩn)
EXTRA_ARP = {}       # {ip: MAC} dán từ bảng ARP/MAC của switch – điền MAC cho IP khác lớp mạng


def fill_mac(r, arp=None):
    """Điền MAC còn trống: ARP của máy rồi tới bảng switch đã dán; ghi 'Nguồn MAC'."""
    if r.get("MAC"):
        return r
    if arp and r["IP"] in arp:
        r["MAC"], r["Nguồn MAC"] = arp[r["IP"]], "ARP máy"
    elif r["IP"] in EXTRA_ARP:
        r["MAC"], r["Nguồn MAC"] = EXTRA_ARP[r["IP"]], "Bảng switch"
    return r


def annotate(r):
    import qc_brands
    return qc_brands.annotate(r)


def probe_ports(rows, workers=64, timeout=0.4):
    """Dò cổng (tuỳ chọn) để đoán loại: chỉ kết nối TCP rồi đóng, không gửi dữ liệu."""
    from qc_brands import SCAN_PORTS
    todo = [r for r in rows if "_ports" not in r]
    if not todo:
        return
    with ThreadPoolExecutor(max_workers=workers) as ex:
        for r, ports in zip(todo, ex.map(lambda r: open_ports(r["IP"], SCAN_PORTS, timeout), todo)):
            r["_ports"] = ports
# Biểu tượng quả cầu 16x16 (PNG) trước mỗi IP
GLOBE_PNG = "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAACq0lEQVR4XqWTO2hUQRSG/5m59+7du5vdZLOJ2UfQ+ExERESiQQsLRS1ECxPT2ghaKDZiJ3YiiNhEsLH20dhZW4tEiBgTEk1Mso/cvftIsnfvY2ZkVg2xEdEDUwzzfwfmP/8BttaoZFuv+buLKXX+pCGbj3clxT0icOV9T186fs2MaGchgl1SSlBmzLle+KZorz/Bs8Orm1rgZ4Of8Labk5dT6dSj3t5UplCuIvC9dn8BDbm+FGq1eqFSrtwqPT70/BdD8EIyjBGeuz11KZ5MvzSpD7fphtGoRpMxg6xWW4hZmqw1fBGLRTVXGNio26PLDw68UiwBJMne+ZRiYNOE0u5jQ11iabXJsmkL6U4T7z/bODLYg7eTRezOxfmH+XXKOa+EMhxcuT/kUIDIVktc37enP31+JMOHBrpYsxUiEdPR8kIEgUQsqkEIgYFckl08keFKqxjFUlx9p0cNdmGoPyr7+2Kk6YbwA45MtwVKVX+gO2EgojNUGx5yvVGyL2tKxShW69B5IqLT7bazRmrVkHqBRBhKLBTX4TQ8eAHH7NIa/FCg5DQBSOqFlChGsVqHclkITC/UAe5DSAKfC3z8Um1D6huTsxW4HsdiaQOligvJ9DajWLoSsEbAsXD8UF6OndopTg/nYEUYzo3kcXR/D5JxA5dO7mh7oswcPzMgRg7mpWIUS/H0SOD6/PXMSosU7Ka0TA2GzlByXAgh1ZDgrPltX1LJCIq2K+dKHtlo8deK1ZTCND9NTM8s3piZY93De5PcMjVWWw/Q02lC1wnUVJSh88t1PvV1gwnObcuiEzVI8ldB6koYsuy4Iha3NJcbaDj2aPHhjyBRlUIVS5WsWrk47ocoZPI5JaTfbI+0OCFLjqS9mawWcFKol4vjbVjFf4zw/16m3+sf1vk78d+KOQtvMmYAAAAASUVORK5CYII="


# ---------------------------------------------------------------- dải IP, tài khoản
def parse_ranges(text):
    """Trả về danh sách IP (chuỗi) theo thứ tự, không trùng."""
    out, seen = [], set()

    def add(ip):
        s = str(ip)
        if s not in seen:
            seen.add(s)
            out.append(s)

    for part in re.split(r"[,;\s]+", text.strip()):
        if not part:
            continue
        if "/" in part:
            net = ipaddress.ip_network(part, strict=False)
            for ip in (list(net.hosts()) or [net.network_address]):
                add(ip)
        elif "-" in part:
            a, b = part.split("-", 1)
            start = ipaddress.ip_address(a.strip())
            b = b.strip()
            end = ipaddress.ip_address(b) if "." in b else ipaddress.ip_address(".".join(a.strip().split(".")[:3] + [b]))
            if int(end) < int(start):
                start, end = end, start
            if int(end) - int(start) > 65535:
                raise ValueError("Dải IP quá lớn (tối đa 65.536 địa chỉ): " + part)
            for n in range(int(start), int(end) + 1):
                add(ipaddress.ip_address(n))
        else:
            add(ipaddress.ip_address(part))
    if not out:
        raise ValueError("Chưa nhập dải IP")
    return out


def split_cred(line):
    """'admin:123' | 'admin 123' | 'admin/123' -> ('admin', '123').
    Tách ở ký tự phân cách ĐẦU TIÊN, nên mật khẩu chứa ':', ' ', '/' vẫn giữ nguyên."""
    line = line.strip()
    m = re.search(r"[:/\s]", line)
    if not m:
        return line, ""
    user, rest = line[:m.start()], line[m.start():].lstrip()
    if rest[:1] in (":", "/"):          # "admin : 123" -> bỏ dấu phân cách và khoảng trắng quanh nó
        rest = rest[1:].lstrip()
    return user, rest


def parse_creds(text):
    """Mỗi dòng một tài khoản: user:mật khẩu, user mật khẩu hoặc user/mật khẩu."""
    creds = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        creds.append(split_cred(line))
    return creds


def cred_label(creds, idx):
    """Tên hiển thị của tài khoản thứ idx: 'admin' hoặc 'admin (mật khẩu #2)' nếu trùng user."""
    user = creds[idx][0] or "(không user)"
    same = [i for i, c in enumerate(creds) if c[0] == creds[idx][0]]
    return user if len(same) == 1 else f"{user} (mật khẩu #{same.index(idx) + 1})"


from qc_ui import ip_key, sort_rows, write_xlsx, NUMERIC_COLS  # noqa: E402,F401


# ---------------------------------------------------------------- mạng
IS_WIN = platform.system() == "Windows"
NO_WINDOW = 0x08000000 if IS_WIN else 0  # không bật cửa sổ đen khi gọi ping/arp


def ping_detail(ip, timeout_ms=1000):
    """Ping 1 lần. Trả về (online, thời gian ms hoặc None, TTL hoặc None)."""
    try:
        cmd = (["ping", "-n", "1", "-w", str(timeout_ms), ip] if IS_WIN
               else ["ping", "-c", "1", "-W", str(max(1, round(timeout_ms / 1000))), ip])
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           creationflags=NO_WINDOW, timeout=timeout_ms / 1000 + 3)
        txt = r.stdout.decode(errors="ignore")
        ttl = re.search(r"TTL[=:]\s*(\d+)", txt, re.I)
        # Windows trả mã 0 cả khi "Destination host unreachable" -> phải có TTL
        if r.returncode != 0 or not ttl:
            return False, None, None
        t = re.search(r"[=<]\s*([\d.]+)\s*ms", txt, re.I)
        return True, (round(float(t.group(1)), 1) if t else None), int(ttl.group(1))
    except Exception:
        return False, None, None


def ping(ip, timeout_ms=600):
    return ping_detail(ip, timeout_ms)[0]


def open_ports(ip, ports, timeout=0.6):
    found = []
    for p in ports:
        try:
            with socket.create_connection((ip, p), timeout=timeout):
                found.append(p)
        except OSError:
            pass
    return found


def arp_table():
    """Bảng ARP của máy tính: {ip: mac}. Chỉ có MAC của thiết bị cùng lớp mạng."""
    table = {}
    try:
        r = subprocess.run(["arp", "-a"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           creationflags=NO_WINDOW, timeout=10)
        for line in r.stdout.decode(errors="ignore").splitlines():
            m = re.search(r"(\d+\.\d+\.\d+\.\d+)\D+?([0-9a-fA-F]{2}([-:])(?:[0-9a-fA-F]{2}\3){4}[0-9a-fA-F]{2})", line)
            if m:
                table[m.group(1)] = norm_mac(m.group(2))
    except Exception:
        pass
    return table


def norm_mac(mac):
    h = re.sub(r"[^0-9a-fA-F]", "", mac or "")
    if len(h) != 12:
        return mac or ""
    return ":".join(h[i:i + 2] for i in range(0, 12, 2)).upper()


def hostname(ip):
    try:
        return socket.gethostbyaddr(ip)[0]
    except Exception:
        return ""


# ---------------------------------------------------------------- ONVIF
from qc_onvif import soap, tag, AuthError, post as _onvif_post  # noqa: E402


def onvif_call(ip, port, body, user, password, timeout=4, time_offset=dt.timedelta(0)):
    """Gửi lệnh ONVIF tới device_service; dùng WS-Security, và HTTP Digest/Basic nếu camera yêu cầu."""
    return _onvif_post(f"http://{ip}:{port}/onvif/device_service", body, user, password, timeout, time_offset)


def camera_time_offset(ip, port, timeout=4):
    """Lệch giờ giữa camera và máy tính (WS-Security cần giờ khớp)."""
    try:
        x = onvif_call(ip, port, '<GetSystemDateAndTime xmlns="http://www.onvif.org/ver10/device/wsdl"/>',
                       None, None, timeout)
        utc = re.search(r"<(?:\w+:)?UTCDateTime>(.*?)</(?:\w+:)?UTCDateTime>", x, re.S)
        if not utc:
            return dt.timedelta(0)
        u = utc.group(1)
        cam = dt.datetime(int(tag(u, "Year")), int(tag(u, "Month")), int(tag(u, "Day")),
                          int(tag(u, "Hour")), int(tag(u, "Minute")), int(tag(u, "Second")), tzinfo=dt.timezone.utc)
        return cam - dt.datetime.now(dt.timezone.utc)
    except Exception:
        return dt.timedelta(0)


def query_camera(ip, port, user, password, timeout=4, offset=dt.timedelta(0)):
    x = onvif_call(ip, port, '<GetDeviceInformation xmlns="http://www.onvif.org/ver10/device/wsdl"/>',
                   user, password, timeout, offset)
    info = {"Hãng": tag(x, "Manufacturer"), "Model": tag(x, "Model"), "Firmware": tag(x, "FirmwareVersion"),
            "Serial": tag(x, "SerialNumber"), "Hardware ID": tag(x, "HardwareId")}
    try:
        n = onvif_call(ip, port, '<GetNetworkInterfaces xmlns="http://www.onvif.org/ver10/device/wsdl"/>',
                       user, password, timeout, offset)
        info["MAC"] = norm_mac(tag(n, "HwAddress"))
    except Exception:
        pass
    return info


def scan_one(ip, ports, creds, timeout):
    """Trả về dict kết quả, hoặc None nếu không có thiết bị."""
    alive = ping(ip, int(timeout * 300))
    op = open_ports(ip, ports, timeout=min(1.0, timeout / 3))
    if not alive and not op:
        return None
    web_port = 80 if 80 in op else (op[0] if op else 80)
    row = {"IP": ip, "Trạng thái": "Có thiết bị, không thấy ONVIF", "_ports": list(op),
           "_web": f"http://{ip}" + ("" if web_port == 80 else f":{web_port}")}
    creds = creds or [("", "")]
    for p in op:
        offset = camera_time_offset(ip, p, timeout)
        auth_failed = False
        for i, (user, pw) in enumerate(creds):
            try:
                info = query_camera(ip, p, user, pw, timeout, offset)
            except AuthError:
                auth_failed = True
                continue
            except Exception:
                break  # cổng này không phải ONVIF -> thử cổng khác
            row.update({k: v for k, v in info.items() if v})
            if info.get("MAC"):
                row["Nguồn MAC"] = "ONVIF"
            row["Cổng ONVIF"] = p
            row["Tài khoản"] = cred_label(creds, i)
            row["_cred"] = (user, pw)
            row["_web_port"] = web_port
            row["Trạng thái"] = "OK" if info.get("Serial") else "OK (camera không trả serial)"
            return row
        if auth_failed:
            row["Cổng ONVIF"] = p
            row["Trạng thái"] = ("Sai user/mật khẩu (hoặc lệch giờ camera)" if len(creds) == 1
                                 else f"Sai cả {len(creds)} tài khoản (hoặc lệch giờ camera)")
            return row
    return row


def run_parallel(ips, fn, workers, on_result=None, on_progress=None, stop=None):
    results, done = [], 0
    with ThreadPoolExecutor(max_workers=workers) as ex:
        futs = [ex.submit(fn, ip) for ip in ips]
        for f in as_completed(futs):
            if stop is not None and stop.is_set():
                for g in futs:
                    g.cancel()
                break
            done += 1
            try:
                r = f.result()
            except Exception:
                r = None
            if r:
                results.append(r)
                if on_result:
                    on_result(r)
            if on_progress:
                on_progress(done, len(ips))
    return results


def scan(ips, ports, creds, timeout=4.0, workers=64, on_result=None, on_progress=None, stop=None):
    results = run_parallel(ips, lambda ip: scan_one(ip, ports, creds, timeout), workers,
                           on_result, on_progress, stop)
    arp = arp_table()
    for r in results:
        fill_mac(r, arp)
        annotate(r)
    results.sort(key=lambda r: ip_key(r["IP"]))
    return results


class PingMonitor:
    """Ping nhiều vòng, cộng dồn thống kê cho từng IP (dùng cho ping 1 lần và ping liên tục)."""

    def __init__(self, resolve_names=False, probe=False):
        self.state = {}
        self.resolve_names = resolve_names
        self.probe = probe          # dò cổng để đoán loại (chỉ IP online, chỉ khi người dùng tick)

    def round(self, ips, timeout_ms=1000, workers=64, on_progress=None, stop=None):
        results = run_parallel(ips, lambda ip: (ip, ping_detail(ip, timeout_ms)), workers,
                               None, on_progress, stop)
        now = dt.datetime.now().strftime("%H:%M:%S %d/%m")
        went_off, came_on = [], []
        for ip, (ok, ms, ttl) in results:
            s = self.state.setdefault(ip, {"IP": ip, "_web": f"http://{ip}", "_sent": 0, "_recv": 0,
                                           "_sum": 0.0, "_n": 0, "_ever": False})
            prev = s.get("Trạng thái")
            s["_sent"] += 1
            if ok:
                s["_recv"] += 1
                s["_ever"] = True
                s["Trạng thái"] = "Online"
                s["TTL"] = ttl
                s["Phản hồi (ms)"] = ms if ms is not None else ""
                if ms is not None:
                    s["_sum"] += ms
                    s["_n"] += 1
            else:
                s["Trạng thái"] = "Offline"
                s["Phản hồi (ms)"] = ""
            if prev and prev != s["Trạng thái"]:
                s["Đổi trạng thái"] = f"{now} → {s['Trạng thái']}"
                (came_on if ok else went_off).append(ip)
            s["Gửi/Nhận"] = f"{s['_sent']}/{s['_recv']}"
            s["Mất (%)"] = round(100 * (s["_sent"] - s["_recv"]) / s["_sent"])
            s["TB (ms)"] = round(s["_sum"] / s["_n"], 1) if s["_n"] else ""
        online = [s for s in self.state.values() if s.get("Trạng thái") == "Online"]
        need_mac = [s for s in self.state.values() if not s.get("MAC") and (s in online or s["IP"] in EXTRA_ARP)]
        if need_mac:
            arp = arp_table() if any(s in online for s in need_mac) else {}
            for s in need_mac:
                fill_mac(s, arp)
        if self.probe:
            probe_ports(online)
        if self.resolve_names:
            need = [s for s in online if "Tên máy" not in s]
            with ThreadPoolExecutor(max_workers=32) as ex:
                for s, name in zip(need, ex.map(lambda s: hostname(s["IP"]), need)):
                    s["Tên máy"] = name
        for s in self.state.values():
            if s.get("_ever") or s.get("MAC"):
                annotate(s)
        rows = sorted((dict(s) for s in self.state.values()), key=lambda r: ip_key(r["IP"]))
        return rows, went_off, came_on


def ping_sweep(ips, timeout_ms=1000, resolve_names=False, workers=64, on_progress=None, stop=None):
    return PingMonitor(resolve_names).round(ips, timeout_ms, workers, on_progress, stop)[0]


# ---------------------------------------------------------------- lưu thiết lập cho lần mở sau
from qc_store import (settings_path, load_settings, save_settings, protect, unprotect,  # noqa: E402,F401
                      app_dir, backup_dir, CameraStore)
import qc_trial  # noqa: E402


# ---------------------------------------------------------------- tự cập nhật
def version_tuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v))) or (0,)


def check_update(timeout=6):
    """Trả về dict thông tin bản mới nếu có bản mới hơn, None nếu đang là bản mới nhất."""
    req = urllib.request.Request(UPDATE_URL, headers={"User-Agent": "QuetCamera-updater",
                                                      "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        info = json.loads(r.read().decode("utf-8"))
    if APP_VERSION == "dev" or version_tuple(info.get("version")) > version_tuple(APP_VERSION):
        return info
    return None


def download_update(info, dest_dir, on_progress=None):
    """Tải file exe mới, kiểm tra SHA-256. Trả về đường dẫn file đã tải."""
    path = os.path.join(dest_dir, "QuetCamera.new.exe")
    h = hashlib.sha256()
    req = urllib.request.Request(info["url"], headers={"User-Agent": "QuetCamera-updater"})
    with urllib.request.urlopen(req, timeout=30) as r, open(path, "wb") as f:
        total = int(r.headers.get("Content-Length") or info.get("size") or 0)
        got = 0
        while True:
            chunk = r.read(65536)
            if not chunk:
                break
            f.write(chunk)
            h.update(chunk)
            got += len(chunk)
            if on_progress:
                on_progress(got, total)
    if info.get("sha256") and h.hexdigest().lower() != info["sha256"].lower():
        os.remove(path)
        raise ValueError("File tải về bị lỗi (sai mã kiểm tra). Hãy thử lại.")
    return path


def schedule_replace(new_path, target_path, pid, restart_cmd=None, wait_pids=None):
    """Windows: chạy 1 file .bat ẩn, đợi chương trình hiện tại thoát rồi thay file và mở lại.
    Ghi nhật ký vào %TEMP%\\quetcamera_update.log để tra lỗi.
    Exe một file (PyInstaller): đợi cả tiến trình mẹ (bootloader) thoát, và chạy .bat TÁCH KHỎI JOB của exe –
    nếu không, khi bootloader thoát, Windows tắt luôn mọi tiến trình trong job, kể cả bản vừa mở lại."""
    tmp = tempfile.gettempdir()
    bat = os.path.join(tmp, f"quetcamera_update_{pid}.bat")
    log = os.path.join(tmp, "quetcamera_update.log")
    restart = f'start "" {restart_cmd}' if restart_cmd else f'start "" "{target_path}"'
    pids = [pid] + [x for x in (wait_pids or []) if x and x != pid]
    lines = [
        "@echo off",
        "setlocal EnableDelayedExpansion",
        f'echo [%date% %time%] bat bat dau, cho PID {" ".join(map(str, pids))} thoat > "{log}"',
    ]
    for i, x in enumerate(pids):
        lines += [f":wait{i}",
                  f'tasklist /FI "PID eq {x}" /NH 2>nul | find " {x} " >nul',
                  f"if not errorlevel 1 (ping -n 2 127.0.0.1 >nul & goto wait{i})"]
    lines += [
        f'echo [%time%] chuong trinh da thoat >> "{log}"',
        "set n=0",
        ":move",
        f'move /y "{new_path}" "{target_path}" >> "{log}" 2>&1',
        "if errorlevel 1 (",
        "  set /a n+=1",
        f'  echo [%time%] file dang bi khoa, thu lai !n! >> "{log}"',
        "  if !n! lss 30 (ping -n 2 127.0.0.1 >nul & goto move)",
        f'  echo [%time%] KHONG thay duoc file >> "{log}"',
        "  goto end",
        ")",
        f'echo [%time%] da thay file, mo lai >> "{log}"',
        restart,
        ":end",
        'del "%~f0"',
    ]
    with open(bat, "w", encoding="mbcs" if IS_WIN else "utf-8", newline="\r\n") as f:
        f.write("\n".join(lines) + "\n")
    # Cửa sổ ẩn (CREATE_NO_WINDOW) + nhóm tiến trình riêng + tách khỏi job (CREATE_BREAKAWAY_FROM_JOB) nếu được
    flags = NO_WINDOW | 0x00000200
    env = clean_env()
    try:
        subprocess.Popen(["cmd", "/c", bat], creationflags=flags | 0x01000000, close_fds=True, env=env)
    except OSError:
        subprocess.Popen(["cmd", "/c", bat], creationflags=flags, close_fds=True, env=env)
    return bat


def clean_env():
    """Môi trường cho tiến trình mở lại: bỏ biến _PYI_* / _MEIPASS* của exe một file đang chạy.
    Exe mới thừa hưởng các biến này sẽ tưởng mình là tiến trình con của exe cũ (thư mục _MEI đã bị xoá) và thoát ngay."""
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("_PYI_", "_MEIPASS", "_MEI"))}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def onefile_parent_pid():
    """Exe một file: PID của bootloader (tiến trình mẹ) – cũng phải thoát hẳn trước khi thay file / mở lại."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        try:
            return os.getppid()
        except Exception:
            return None
    return None


# ---------------------------------------------------------------- giao diện
def enable_dpi_awareness():
    """Toạ độ đúng khi các màn hình có tỷ lệ (scale) khác nhau. Phải gọi trước tk.Tk()."""
    if not IS_WIN:
        return
    import ctypes
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)          # per-monitor
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def show_expired():
    import tkinter as tk
    from tkinter import messagebox
    root = tk.Tk()
    root.withdraw()
    messagebox.showwarning(APP_NAME, qc_trial.expired_message(), parent=root)
    root.destroy()


def run_gui(selftest_dir=None):
    enable_dpi_awareness()
    import tkinter as tk
    from tkinter import ttk, messagebox, filedialog
    from qc_ui import make_sort_table, make_range_input, SavedRanges, write_xlsx, write_xlsx_multi
    import qc_report as R
    import qc_tabs

    cfg = load_settings()
    root = tk.Tk()
    root.title(f"{APP_NAME} – IP, MAC, Serial (ONVIF)   ·   phiên bản {APP_VERSION}")
    if selftest_dir:
        root.geometry(cfg.get("geometry") or "1366x800")
    else:                                     # luôn mở phóng to; bấm thu nhỏ thì cửa sổ nằm giữa màn hình
        import qc_liveview
        rect = qc_tabs.start_rect(cfg.get("geometry"), qc_liveview.monitors())
        root.geometry(qc_tabs.geom(*rect) if rect else "1366x800")
        if IS_WIN:
            root.update_idletasks()
            root.state("zoomed")
    qc_tabs.apply_scaling(root)
    globe = tk.PhotoImage(data=GLOBE_PNG)
    q = queue.Queue()
    EXAMPLES = ("VD:  10.20.1.11-18  # CCTV   |   10.0.0.0/24   |   192.168.1.10-192.168.2.50   |   "
                "192.168.1.25, 192.168.5.1-100  (một dòng nhiều dải cách nhau dấu phẩy; dòng bắt đầu # là ghi chú)")

    SortTable = make_sort_table(tk, ttk, filedialog)
    RangeInput = make_range_input(tk, ttk)
    saved_ranges = SavedRanges(R.migrate_history(cfg), lambda items: save_settings({"saved_ranges": items}))
    ALL_RANGES = "Tất cả dải"

    ALL = "Tất cả"

    def range_filter_bar(parent, hint, table, extra=None):
        """Dòng gợi ý + bộ lọc theo Dải, Hãng (MAC), Loại (đoán) + ô hiện cột Căn cứ/Nguồn MAC + nút dán bảng ARP."""
        f = ttk.Frame(parent)
        f.pack(fill="x", pady=(8, 0))
        ttk.Label(f, text=hint, foreground="#555").pack(side="left")
        f2 = ttk.Frame(parent)
        f2.pack(fill="x", pady=(2, 4))
        vs, cbs = {}, {}
        for col, lbl, w in (("Dải", "Dải:", 18), ("Hãng (MAC)", "Hãng (MAC):", 18), ("Loại (đoán)", "Loại:", 18)):
            ttk.Label(f2, text=lbl).pack(side="left", padx=(0 if col == "Dải" else 10, 4))
            vs[col] = tk.StringVar(value=ALL_RANGES if col == "Dải" else ALL)
            cbs[col] = ttk.Combobox(f2, textvariable=vs[col], width=w, state="readonly",
                                    values=[ALL_RANGES if col == "Dải" else ALL])
            cbs[col].pack(side="left")
        v_cols = tk.BooleanVar(value=False)

        def show_cols():
            table.set_hidden([] if v_cols.get() else HIDDEN_COLUMNS)
        ttk.Checkbutton(f2, text="Hiện cột Căn cứ / Nguồn MAC", variable=v_cols, command=show_cols).pack(side="left", padx=10)
        show_cols()
        ttk.Button(f2, text="📋 Dán bảng ARP/MAC từ switch", command=lambda: arp_dialog(table)).pack(side="right")
        if extra:
            extra(f2)

        def apply(*_):
            sel = {c: v.get() for c, v in vs.items()}
            base = getattr(table, "base_filter", None)
            table.filter = lambda r: all(val in (ALL, ALL_RANGES) or r.get(c) == val for c, val in sel.items()) \
                and (base is None or base(r))
            table.render()
        for cb in cbs.values():
            cb.bind("<<ComboboxSelected>>", apply)

        def set_names(names):
            cbs["Dải"].configure(values=[ALL_RANGES] + list(names))
            if vs["Dải"].get() not in cbs["Dải"]["values"]:
                vs["Dải"].set(ALL_RANGES)
            apply()

        def refresh_values():
            for col in ("Hãng (MAC)", "Loại (đoán)"):
                vals = sorted({r.get(col) for r in table.rows if r.get(col)})
                cbs[col].configure(values=[ALL] + vals)
                if vs[col].get() not in cbs[col]["values"]:
                    vs[col].set(ALL)
        table.refresh_filters = refresh_values
        table.filter_vars = vs
        return set_names, apply

    def mac_menu(r, e):
        """Chuột phải một dòng: Sao chép MAC, Tra hãng MAC."""
        m = tk.Menu(root, tearoff=0)
        mac = r.get("MAC", "")
        m.add_command(label="Sao chép MAC", state="normal" if mac else "disabled",
                      command=lambda: (root.clipboard_clear(), root.clipboard_append(mac)))
        m.add_command(label="Tra hãng MAC", state="normal" if mac else "disabled", command=lambda: mac_info_box(mac))
        m.tk_popup(e.x_root, e.y_root)

    def mac_info_text(mac):
        import qc_oui
        import qc_brands
        info = qc_brands.mac_brand(mac)
        db = qc_oui.db()
        lines = [f"MAC: {qc_oui.pretty(mac)}"]
        if info["kind"] != "normal":
            lines.append(qc_oui.KIND_LABEL.get(info["kind"], "MAC không hợp lệ"))
        elif info["org"]:
            lines += [f"Tiền tố: {info['prefix']}", f"Tổ chức (IEEE): {info['org']}",
                      f"Tên gọn: {info['brand']}", f"Nhóm: {info['group'] or '(chưa phân nhóm)'}"]
        else:
            lines.append("Không có trong dữ liệu IEEE")
        lines.append(f"Ngày dữ liệu: {db.date or '(không có)'} – {len(db):,} tiền tố".replace(",", "."))
        return "\n".join(lines)

    def mac_info_box(mac=None):
        if mac is None:
            from tkinter import simpledialog
            mac = simpledialog.askstring("Tra hãng MAC", "Nhập MAC (aa:bb:cc:dd:ee:ff, aabb.ccdd.eeff…):", parent=root)
            if not mac:
                return
        messagebox.showinfo("Tra hãng MAC", mac_info_text(mac))

    def apply_arp(pairs, table=None):
        """Điền MAC từ bảng switch cho mọi bảng kết quả, gắn lại hãng/loại."""
        EXTRA_ARP.update(pairs)
        n = 0
        for t in (cam, pt):
            for r in t.rows:
                if not r.get("MAC") and r["IP"] in pairs:
                    r["MAC"], r["Nguồn MAC"] = pairs[r["IP"]], "Bảng switch"
                    n += 1
                    annotate(r)
            t.refresh_filters()
            t.render()
        return n

    def arp_dialog(table, text=None):
        """Hộp 'Dán bảng ARP/MAC từ switch': dán kết quả show arp / show ip arp / arp -a, hoặc mở file .txt/.csv.
        Không đăng nhập switch, không lưu mật khẩu."""
        import qc_oui
        win = tk.Toplevel(root)
        win.title("Dán bảng ARP/MAC từ switch")
        win.transient(root)
        win.geometry("720x480")
        ttk.Label(win, text="Dán kết quả 'show arp' / 'show ip arp' (Cisco, Hirschmann MTS, DrayTek), 'arp -a' của Windows,\n"
                            "hoặc mở file .txt/.csv có cột IP và MAC. MAC ở dạng aabb.ccdd.eeff, aa-bb-…, aa:bb:… đều được.",
                  justify="left").pack(anchor="w", padx=8, pady=6)
        box = tk.Text(win, font=("Consolas", 9), wrap="none")
        box.pack(fill="both", expand=True, padx=8)
        if text:
            box.insert("1.0", text)
        v = tk.StringVar(value="")
        ttk.Label(win, textvariable=v, foreground="#1F4E78").pack(anchor="w", padx=8)
        bf = ttk.Frame(win)
        bf.pack(fill="x", padx=8, pady=6)

        def open_file():
            fp = filedialog.askopenfilename(parent=win, filetypes=[("Văn bản / CSV", "*.txt *.csv *.log"), ("Tất cả", "*.*")])
            if fp:
                with open(fp, encoding="utf-8-sig", errors="replace") as fh:
                    box.delete("1.0", "end")
                    box.insert("1.0", fh.read())

        def do_apply():
            pairs, skipped = qc_oui.parse_arp_text(box.get("1.0", "end"))
            n = apply_arp(pairs)
            v.set(f"Đọc được {len(pairs)} cặp IP–MAC, bỏ qua {skipped} dòng không hiểu. Đã điền MAC cho {n} dòng.")
            win.result = (len(pairs), skipped, n)
        ttk.Button(bf, text="Mở file…", command=open_file).pack(side="left")
        ttk.Button(bf, text="✔ Áp dụng", command=do_apply).pack(side="left", padx=6)
        ttk.Button(bf, text="Đóng", command=win.destroy).pack(side="right")
        win.do_apply = do_apply
        win.box = box
        return win

    def ask_range_groups(rin):
        try:
            groups = R.parse_range_lines(rin.get_text())
        except R.RangeError as e:
            messagebox.showerror("Dải IP không hợp lệ", str(e))
            return None
        if not groups:
            messagebox.showerror("Thiếu dải IP", "Nhập ít nhất một dải IP (hoặc tick một dải đã lưu).")
            return None
        return groups

    # ===================== THANH TRÊN: TÊN, PHIÊN BẢN, CẬP NHẬT, GIỚI THIỆU =====================
    header = ttk.Frame(root)
    header.pack(fill="x", padx=8, pady=(8, 0))
    v_upd = tk.StringVar(value=f"Phiên bản {APP_VERSION}")
    b_about = ttk.Button(header, text="ⓘ Giới thiệu")
    b_about.pack(side="right", padx=(4, 0))
    mb_help = ttk.Menubutton(header, text="Trợ giúp")
    mb_help.pack(side="right", padx=(4, 0))
    help_menu = tk.Menu(mb_help, tearoff=0)
    mb_help["menu"] = help_menu
    b_upd = ttk.Button(header, text="⟳ Kiểm tra cập nhật")
    if not qc_trial.DAYS:
        b_upd.pack(side="right")
    b_sum = ttk.Button(header, text="📊 Xuất Excel tổng hợp")
    b_sum.pack(side="right", padx=(0, 16))
    ttk.Label(header, textvariable=v_upd, foreground="#555").pack(side="right", padx=(0, 10))
    v_trial = tk.StringVar()
    if qc_trial.DAYS:
        ttk.Label(header, textvariable=v_trial, foreground="#C00000").pack(side="right", padx=(0, 10))
    ttk.Label(header, text=APP_NAME.upper() + " – IP, MAC, Serial camera, Ping và Tìm kiếm",
              font=("Segoe UI", 11, "bold")).pack(side="left")
    nb = ttk.Notebook(root)
    nb.pack(fill="both", expand=True, padx=8, pady=(4, 8))

    # ===================== TAB 1: QUÉT CAMERA =====================
    t1 = ttk.Frame(nb, padding=8)
    nb.add(t1, text="  Quét camera (ONVIF)  ")
    top = ttk.Frame(t1)
    top.pack(fill="x")
    v_ports = tk.StringVar(value=cfg.get("cam_ports") or DEFAULT_PORTS)
    v_status = tk.StringVar(value="Nhập dải IP và các tài khoản camera rồi bấm Quét.")
    ttk.Label(top, text="Dải IP\n(mỗi dòng 1 dải,\n# tên ở cuối dòng):", justify="left").grid(row=0, column=0, sticky="nw")
    rin1 = RangeInput(top, saved_ranges, cfg.get("cam_range") or "192.168.1.1-254")
    rin1.frame.grid(row=0, column=1, rowspan=2, sticky="nw", padx=4)
    ttk.Label(top, text=EXAMPLES, foreground="#666", wraplength=560, justify="left").grid(
        row=2, column=1, sticky="w", padx=4)
    pf = ttk.Frame(top)
    pf.grid(row=3, column=1, sticky="w", padx=4, pady=(4, 0))
    ttk.Label(pf, text="Cổng ONVIF:").pack(side="left")
    ttk.Entry(pf, textvariable=v_ports, width=30).pack(side="left", padx=4)
    ttk.Label(top, text="Tài khoản (mỗi dòng 1 tài khoản)\nuser:pass  |  user pass  |  user/pass").grid(
        row=0, column=2, rowspan=3, sticky="ne", padx=(16, 4))
    creds_box = tk.Text(top, width=30, height=5, font=("Consolas", 10))
    creds_box.insert("1.0", unprotect(cfg.get("cam_creds", "")) or "admin:\n")
    creds_box.grid(row=0, column=3, rowspan=3, sticky="nw")
    btns = ttk.Frame(top)
    btns.grid(row=0, column=4, rowspan=3, sticky="n", padx=(12, 0))
    b_scan = ttk.Button(btns, text="▶ Quét")
    b_stop = ttk.Button(btns, text="■ Dừng", state="disabled")
    b_save = ttk.Button(btns, text="💾 Xuất Excel", state="disabled")
    b_sort = ttk.Button(btns, text="↺ Sắp theo IP")
    for i, b in enumerate([b_scan, b_stop, b_save, b_sort]):
        b.grid(row=i // 2, column=i % 2, padx=3, pady=2, sticky="ew")
    b_analyze = ttk.Button(btns, text="🔍 Phân tích hệ thống",
                           command=lambda: app.open_analysis(
                               [r["IP"] for r in cam.rows if str(r.get("Trạng thái", "")).startswith("OK")]))
    b_analyze.grid(row=2, column=0, columnspan=2, padx=3, pady=2, sticky="ew")
    filter_box1 = ttk.Frame(t1)
    filter_box1.pack(fill="x")
    cam = SortTable(t1, CAM_COLUMNS, globe=globe, widths={"IP": 150, "Dải": 110, "MAC": 140, "Hãng": 100, "Model": 140, "Firmware": 160,
                                      "Serial": 180, "Hardware ID": 100, "Cổng ONVIF": 80,
                                      "Tài khoản": 140, "Trạng thái": 240, "Hãng (MAC)": 110, "Loại (đoán)": 120,
                                      "Tin cậy": 75, "Căn cứ": 220, "Nguồn MAC": 90})
    cam.on_menu = mac_menu
    cam_set_ranges, _ = range_filter_bar(
        filter_box1, "Bấm vào IP (quả cầu) để mở web. Bấm tiêu đề cột để sắp xếp (bấm thêm cột = sắp nhiều cột).", cam)
    bar1 = ttk.Progressbar(t1, mode="determinate")
    bar1.pack(fill="x", pady=(6, 0))
    ttk.Label(t1, textvariable=v_status).pack(fill="x")
    st1 = {"stop": None, "map": {}, "groups": []}

    def scan_start():
        groups = ask_range_groups(rin1)
        if groups is None:
            return
        ips = R.all_ips(groups)
        try:
            ports = [int(p) for p in re.split(r"[,;\s]+", v_ports.get().strip()) if p]
            creds = parse_creds(creds_box.get("1.0", "end"))
        except Exception as e:
            messagebox.showerror("Dữ liệu không hợp lệ", str(e))
            return
        if not creds:
            messagebox.showerror("Thiếu tài khoản", "Nhập ít nhất một tài khoản (user:pass, user pass hoặc user/pass).")
            return
        if len(ips) > 4096 and not messagebox.askyesno("Dải IP lớn", f"Sẽ quét {len(ips)} địa chỉ. Tiếp tục?"):
            return
        st1["map"], st1["groups"] = R.ip_map(groups), groups
        cam_set_ranges([n for n, _ in groups])
        persist()
        cam.set_rows([])
        b_scan["state"], b_stop["state"], b_save["state"] = "disabled", "normal", "disabled"
        stop = threading.Event()
        st1["stop"] = stop

        def work():
            try:
                res = scan(ips, ports, creds, on_result=lambda r: q.put(("cam_row", r)),
                           on_progress=lambda d, t: q.put(("cam_prog", (d, t))), stop=stop)
                q.put(("cam_done", res))
            except Exception as e:
                q.put(("error", str(e)))

        threading.Thread(target=work, daemon=True).start()

    def scan_stop():
        if st1["stop"]:
            st1["stop"].set()
            v_status.set("Đang dừng…")

    def cam_save():
        p = cam.export("Danh sách camera", "DanhSachCamera_")      # thứ tự + bộ lọc đang hiển thị, có cột Dải
        if p:
            v_status.set("Đã lưu: " + p)

    b_scan["command"] = scan_start
    b_stop["command"] = scan_stop
    b_save["command"] = cam_save
    b_sort["command"] = cam.reset_sort

    # ===================== TAB 2: PING VÀ TÌM KIẾM (Ping dải IP + Bắt & lọc gói tin) =====================
    t2wrap = ttk.Frame(nb, padding=(4, 4, 4, 0))
    nb.add(t2wrap, text="  Ping và Tìm kiếm  ")
    pnb = ttk.Notebook(t2wrap)
    pnb.pack(fill="both", expand=True)
    t2 = ttk.Frame(pnb, padding=8)
    pnb.add(t2, text=" Ping dải IP ")
    top2 = ttk.Frame(t2)
    top2.pack(fill="x")
    v_ptimeout = tk.StringVar(value=str(cfg.get("ping_timeout", 1000)))
    v_online = tk.BooleanVar(value=cfg.get("ping_only_seen", True))
    v_names = tk.BooleanVar(value=cfg.get("ping_names", False))
    v_probe = tk.BooleanVar(value=cfg.get("ping_probe", False))
    v_loop = tk.BooleanVar(value=cfg.get("ping_loop", False))
    v_interval = tk.StringVar(value=str(cfg.get("ping_interval", 5)))
    v_beep = tk.BooleanVar(value=cfg.get("ping_beep", True))
    v_pstatus = tk.StringVar(value="Nhập dải IP rồi bấm Ping.")
    v_ponly = tk.BooleanVar(value=cfg.get("ping_export_online", False))
    ttk.Label(top2, text="Dải IP\n(mỗi dòng 1 dải,\n# tên ở cuối dòng):", justify="left").grid(row=0, column=0, sticky="nw")
    rin2 = RangeInput(top2, saved_ranges, cfg.get("ping_range") or "192.168.1.1-254")
    rin2.frame.grid(row=0, column=1, rowspan=3, sticky="nw", padx=4)
    opt = ttk.Frame(top2)
    opt.grid(row=0, column=2, rowspan=3, sticky="nw", padx=(16, 0))
    ttk.Label(opt, text="Chờ tối đa (ms):").grid(row=0, column=0, sticky="w")
    ttk.Entry(opt, textvariable=v_ptimeout, width=7).grid(row=0, column=1, sticky="w", padx=4)
    ttk.Checkbutton(opt, text="Ping liên tục, mỗi", variable=v_loop).grid(row=1, column=0, sticky="w", pady=(4, 0))
    f_int = ttk.Frame(opt)
    f_int.grid(row=1, column=1, sticky="w", pady=(4, 0))
    ttk.Entry(f_int, textvariable=v_interval, width=5).pack(side="left", padx=4)
    ttk.Label(f_int, text="giây").pack(side="left")
    ttk.Checkbutton(opt, text="Kêu bíp khi có IP mất kết nối", variable=v_beep).grid(row=2, column=0, columnspan=2, sticky="w")
    ttk.Checkbutton(opt, text="Ẩn IP chưa từng online", variable=v_online).grid(row=0, column=2, sticky="w", padx=(16, 0))
    ttk.Checkbutton(opt, text="Tra tên máy (chậm hơn)", variable=v_names).grid(row=1, column=2, sticky="w", padx=(16, 0), pady=(4, 0))
    ttk.Checkbutton(opt, text="Dò cổng để đoán loại thiết bị", variable=v_probe).grid(row=2, column=2, sticky="w", padx=(16, 0))
    btns2 = ttk.Frame(top2)
    btns2.grid(row=0, column=3, rowspan=3, sticky="n", padx=(16, 0))
    p_go = ttk.Button(btns2, text="▶ Ping")
    p_stop = ttk.Button(btns2, text="■ Dừng", state="disabled")
    p_save = ttk.Button(btns2, text="💾 Xuất Excel", state="disabled")
    p_sort = ttk.Button(btns2, text="↺ Sắp theo IP")
    for i, b in enumerate([p_go, p_stop, p_save, p_sort]):
        b.grid(row=i // 2, column=i % 2, padx=3, pady=2, sticky="ew")
    filter_box2 = ttk.Frame(t2)
    filter_box2.pack(fill="x")
    pt = SortTable(t2, PING_COLUMNS, globe=globe, widths={"IP": 150, "Dải": 110, "Trạng thái": 80, "Phản hồi (ms)": 100, "TB (ms)": 70,
                                      "Mất (%)": 65, "Gửi/Nhận": 80, "TTL": 50, "MAC": 140,
                                      "Tên máy": 200, "Đổi trạng thái": 170, "Hãng (MAC)": 110,
                                      "Loại (đoán)": 120, "Tin cậy": 75, "Căn cứ": 220, "Nguồn MAC": 90},
                   row_tag=lambda r: "on" if r.get("Trạng thái") == "Online" else ("off" if r.get("_ever") else ""))
    pt.on_menu = mac_menu
    pt.base_filter = lambda r: (not v_online.get()) or r.get("_ever")
    pt.filter = pt.base_filter
    ping_set_ranges, ping_apply = range_filter_bar(
        filter_box2, "Xanh = online, đỏ = mất kết nối. Bấm IP để mở web. Bấm tiêu đề cột để sắp xếp.", pt,
        extra=lambda f: ttk.Checkbutton(f, text="Xuất Excel chỉ IP online", variable=v_ponly).pack(side="right", padx=8))
    v_online.trace_add("write", lambda *a: ping_apply())
    bar2 = ttk.Progressbar(t2, mode="determinate")
    bar2.pack(fill="x", pady=(6, 0))
    ttk.Label(t2, textvariable=v_pstatus).pack(fill="x")
    st2 = {"stop": None, "map": {}, "groups": []}

    def ping_start():
        groups = ask_range_groups(rin2)
        if groups is None:
            return
        ips = R.all_ips(groups)
        try:
            tmo = int(v_ptimeout.get())
            interval = max(1.0, float(v_interval.get().replace(",", ".")))
        except Exception as e:
            messagebox.showerror("Dữ liệu không hợp lệ", str(e))
            return
        st2["map"], st2["groups"] = R.ip_map(groups), groups
        ping_set_ranges([n for n, _ in groups])
        persist()
        pt.set_rows([])
        p_go["state"], p_stop["state"], p_save["state"] = "disabled", "normal", "disabled"
        stop = threading.Event()
        st2["stop"] = stop
        loop, names, probe = v_loop.get(), v_names.get(), v_probe.get()

        def work():
            try:
                mon = PingMonitor(names, probe)
                n = 0
                while True:
                    n += 1
                    rows, off, on = mon.round(ips, tmo, on_progress=lambda d, t: q.put(("ping_prog", (d, t, n))),
                                              stop=stop)
                    q.put(("ping_round", (rows, n, off, on, loop)))
                    if not loop or stop.is_set() or stop.wait(interval):
                        break
                q.put(("ping_done", None))
            except Exception as e:
                q.put(("error", str(e)))

        threading.Thread(target=work, daemon=True).start()

    def ping_stop():
        if st2["stop"]:
            st2["stop"].set()
            v_pstatus.set("Đang dừng…")

    def ping_save():
        rows = [r for r in pt.visible() if not v_ponly.get() or r.get("Trạng thái") == "Online"]
        if not rows:
            return
        p = filedialog.asksaveasfilename(defaultextension=".xlsx", filetypes=[("Excel", "*.xlsx")],
                                         initialfile="Ping_" + dt.datetime.now().strftime("%Y%m%d_%H%M") + ".xlsx")
        if p:
            write_xlsx(p, rows, PING_COLUMNS, "Ping dải IP")
            v_pstatus.set("Đã lưu: " + p)
            try:
                os.startfile(p)
            except Exception:
                pass

    # ===================== EXCEL TỔNG HỢP (Ping + ONVIF, 5 sheet) =====================
    def summary_groups():
        out, seen = [], set()
        for g in (st1["groups"], st2["groups"]):
            for name, ips in g:
                if name not in seen:
                    seen.add(name)
                    out.append((name, ips))
        return out

    def export_summary(path=None):
        if not cam.rows and not pt.rows:
            messagebox.showinfo("Xuất Excel tổng hợp", "Chưa có kết quả quét camera hay ping nào.")
            return None
        if path is None:
            path = filedialog.asksaveasfilename(defaultextension=".xlsx", filetypes=[("Excel", "*.xlsx")],
                                                initialfile=R.default_summary_name())
            if not path:
                return None
        sheets = R.summary_sheets(cam.rows, pt.rows, summary_groups(), CAM_COLUMNS, PING_COLUMNS, APP_VERSION)
        write_xlsx_multi(path, sheets)
        if not selftest_dir:
            try:
                os.startfile(path)
            except Exception:
                pass
        return path

    b_sum["command"] = export_summary

    p_go["command"] = ping_start
    p_stop["command"] = ping_stop
    p_save["command"] = ping_save
    p_sort["command"] = pt.reset_sort

    # ===================== TAB 3–5: HÌNH ẢNH & FOCUS, XEM & ĐIỀU KHIỂN, LIVE VIEW =====================
    app = qc_tabs.App(root, nb, cfg, SortTable, globe, selftest=bool(selftest_dir))
    app.build_tabs()
    app.scan_ui = {"rin": rin1, "start": scan_start, "table": cam, "state": st1, "set_ranges": cam_set_ranges,
                   "ports": v_ports, "creds": creds_box}
    app.ping_ui = {"rin": rin2, "start": ping_start, "table": pt, "state": st2, "timeout": v_ptimeout,
                   "only_seen": v_online}
    app.export_summary = export_summary
    app.arp_dialog, app.apply_arp, app.mac_info_text = arp_dialog, apply_arp, mac_info_text
    app.ping_ui["probe"] = v_probe
    app.saved_ranges = saved_ranges
    import qc_tabs_capture
    app.capture = qc_tabs_capture.CaptureTab(pnb, app, arp=arp_table)
    app.ping_nb = pnb
    try:
        nb.select(int(cfg.get("tab", 0)))
    except Exception:
        pass

    # ===================== LƯU THIẾT LẬP =====================
    def persist():
        save_settings({
            "geometry": root.geometry(), "tab": nb.index(nb.select()),
            "cam_range": rin1.typed(),
            "cam_ports": v_ports.get().strip(), "cam_creds": protect(creds_box.get("1.0", "end").strip()),
            "ping_range": rin2.typed(), "ping_export_online": v_ponly.get(),
            "ping_timeout": v_ptimeout.get().strip(), "ping_only_seen": v_online.get(),
            "ping_names": v_names.get(), "ping_loop": v_loop.get(), "ping_interval": v_interval.get().strip(),
            "ping_beep": v_beep.get(), "ping_probe": v_probe.get(),
        })

    def on_close():
        persist()
        app.capture.close()
        app.close()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)

    # ===================== GIỚI THIỆU, CẬP NHẬT =====================
    def show_about():
        win = tk.Toplevel(root)
        win.title("Giới thiệu")
        win.resizable(False, False)
        win.transient(root)
        f = ttk.Frame(win, padding=20)
        f.pack()
        ttk.Label(f, text=APP_NAME.upper(), font=("Segoe UI", 14, "bold")).pack(anchor="w")
        ttk.Label(f, text="Quét IP, MAC, serial camera (ONVIF) và ping dải IP").pack(anchor="w", pady=(2, 10))
        ttk.Label(f, text=f"Phiên bản: {APP_VERSION}").pack(anchor="w")
        try:
            import qc_oui
            _db = qc_oui.db()
            ttk.Label(f, text=f"Dữ liệu hãng MAC (IEEE): {_db.date or 'không có'} – {len(_db):,} tiền tố".replace(",", ".")
                      ).pack(anchor="w")
        except Exception:
            pass
        ttk.Label(f, text=f"Tác giả: {APP_AUTHOR}").pack(anchor="w")
        mail = ttk.Label(f, text=f"Email: {APP_EMAIL}", foreground="#0563C1", cursor="hand2")
        mail.pack(anchor="w")
        mail.bind("<Button-1>", lambda e: webbrowser.open(f"mailto:{APP_EMAIL}"))
        ttk.Button(f, text="Đóng", command=win.destroy).pack(anchor="e", pady=(14, 0))
        win.grab_set()

    b_about["command"] = show_about

    def update_oui(on_done=None):
        """Trợ giúp -> Cập nhật dữ liệu hãng MAC: tải lại IEEE vào %APPDATA%\\QuetCamera; lỗi thì giữ bản đang có."""
        import qc_oui
        old = qc_oui.db().date
        v_upd.set("Đang tải dữ liệu hãng MAC từ IEEE…")

        def work():
            try:
                meta = qc_oui.update_user_db()
                q.put(("oui_ok", (old, meta, on_done)))
            except Exception as e:
                q.put(("oui_err", (str(e), on_done)))
        threading.Thread(target=work, daemon=True).start()

    help_menu.add_command(label="Tra hãng MAC…", command=lambda: mac_info_box())
    help_menu.add_command(label="Cập nhật dữ liệu hãng MAC", command=lambda: update_oui())
    help_menu.add_separator()
    help_menu.add_command(label="Giới thiệu", command=show_about)
    app.update_oui = update_oui

    def check_async(manual):
        def work():
            try:
                q.put(("upd_info", (check_update(), manual)))
            except Exception as e:
                q.put(("upd_err", (str(e), manual)))
        threading.Thread(target=work, daemon=True).start()

    def do_update(info):
        if not getattr(sys, "frozen", False) or not IS_WIN:
            messagebox.showinfo("Cập nhật", "Đang chạy bằng file .py – hãy tải bản mới tại:\n" + info["url"])
            return
        dest = os.path.dirname(sys.executable)
        if not os.access(dest, os.W_OK):
            dest = tempfile.gettempdir()
        v_upd.set("Đang tải bản mới…")
        b_upd["state"] = "disabled"

        def work():
            try:
                new = download_update(info, dest, lambda g, t: q.put(("upd_prog", (g, t))))
                q.put(("upd_ready", new))
            except Exception as e:
                q.put(("upd_err", (str(e), True)))
        threading.Thread(target=work, daemon=True).start()

    def manual_check():
        v_upd.set("Đang kiểm tra cập nhật…")
        check_async(True)

    b_upd["command"] = manual_check

    # ===================== VÒNG XỬ LÝ SỰ KIỆN =====================
    def poll():
        dirty = False
        try:
            while True:
                kind, a = q.get_nowait()
                if kind == "cam_row":
                    a["Dải"] = st1["map"].get(a["IP"], "")
                    annotate(fill_mac(a))
                    cam.add_row(a)
                    dirty = True
                elif kind == "cam_prog":
                    bar1["maximum"], bar1["value"] = a[1], a[0]
                    v_status.set(f"Đang quét {a[0]}/{a[1]} địa chỉ… tìm thấy {len(cam.rows)} thiết bị")
                elif kind == "cam_done":
                    for r in a:
                        r["Dải"] = st1["map"].get(r["IP"], "")
                    cam.set_rows(a)
                    cam.refresh_filters()
                    ok = sum(1 for r in a if r.get("Serial"))
                    n_new = app.import_scan(a)
                    v_status.set(f"Xong: {len(a)} thiết bị trả lời, {ok} camera lấy được serial."
                                 + (f" Đang đưa {n_new} camera vào danh sách dùng chung…" if n_new else ""))
                    b_scan["state"], b_stop["state"] = "normal", "disabled"
                    b_save["state"] = "normal" if a else "disabled"
                elif kind == "ping_prog":
                    d, t, n = a
                    bar2["maximum"], bar2["value"] = t, d
                    if n == 1:
                        v_pstatus.set(f"Đang ping {d}/{t}…")
                elif kind == "ping_round":
                    rows, n, off, on, loop = a
                    for r in rows:
                        r["Dải"] = st2["map"].get(r["IP"], "")
                    pt.set_rows(rows)
                    pt.refresh_filters()
                    p_save["state"] = "normal"
                    online = sum(1 for r in rows if r.get("Trạng thái") == "Online")
                    seen = sum(1 for r in rows if r.get("_ever"))
                    lost = seen - online
                    msg = f"{'Vòng ' + str(n) + ' – ' if loop else ''}{dt.datetime.now():%H:%M:%S}: " \
                          f"online {online}/{len(rows)}"
                    if loop:
                        msg += f", đang mất kết nối {lost}"
                        if off:
                            msg += f"  ⚠ vừa mất: {', '.join(off[:5])}{'…' if len(off) > 5 else ''}"
                            if v_beep.get():
                                root.bell()
                        if on:
                            msg += f"  ✓ có lại: {', '.join(on[:5])}{'…' if len(on) > 5 else ''}"
                    v_pstatus.set(msg)
                elif kind == "ping_done":
                    p_go["state"], p_stop["state"] = "normal", "disabled"
                    v_pstatus.set(v_pstatus.get() + "   (đã dừng)" if v_loop.get() else v_pstatus.get())
                elif kind == "upd_info":
                    info, manual = a
                    if info:
                        v_upd.set(f"Phiên bản {APP_VERSION} – có bản mới {info.get('version')}")
                        if messagebox.askyesno("Có bản cập nhật",
                                               f"Có phiên bản mới {info.get('version')} (đang dùng {APP_VERSION}).\n\n"
                                               f"{info.get('notes', '')}\n\nCập nhật ngay? Chương trình sẽ tự mở lại."):
                            do_update(info)
                    else:
                        v_upd.set(f"Phiên bản {APP_VERSION} – đang là bản mới nhất")
                        if manual:
                            messagebox.showinfo("Cập nhật", "Bạn đang dùng phiên bản mới nhất.")
                elif kind == "upd_err":
                    msg, manual = a
                    v_upd.set(f"Phiên bản {APP_VERSION} – không kiểm tra được cập nhật")
                    b_upd["state"] = "normal"
                    if manual:
                        messagebox.showwarning("Cập nhật", "Không kiểm tra/tải được bản mới:\n" + msg)
                elif kind == "upd_prog":
                    g, t = a
                    v_upd.set(f"Đang tải bản mới… {g * 100 // t if t else 0}%")
                elif kind == "oui_ok":
                    old, meta, cb = a
                    msg = (f"Đã cập nhật dữ liệu hãng MAC: {meta['rows']:,} tiền tố, ngày {meta['date']} "
                           f"(trước: {old or 'không có'}).").replace(",", ".")
                    v_upd.set(f"Phiên bản {APP_VERSION}")
                    for t in (cam, pt):
                        for r in t.rows:
                            annotate(r)
                        t.refresh_filters()
                        t.render()
                    if cb:
                        cb(True, msg)
                    else:
                        messagebox.showinfo("Dữ liệu hãng MAC", msg)
                elif kind == "oui_err":
                    err, cb = a
                    import qc_oui
                    msg = (f"Không tải được dữ liệu hãng MAC ({err}).\nVẫn dùng dữ liệu đang có, ngày "
                           f"{qc_oui.db().date or 'không có'}.")
                    v_upd.set(f"Phiên bản {APP_VERSION}")
                    if cb:
                        cb(False, msg)
                    else:
                        messagebox.showwarning("Dữ liệu hãng MAC", msg)
                elif kind == "upd_ready":
                    persist()
                    schedule_replace(a, sys.executable, os.getpid(), wait_pids=[onefile_parent_pid()])
                    root.destroy()
                    return
                elif kind == "error":
                    messagebox.showerror("Lỗi", a)
                    b_scan["state"], b_stop["state"] = "normal", "disabled"
                    p_go["state"], p_stop["state"] = "normal", "disabled"
        except queue.Empty:
            pass
        if dirty:
            cam.render()
        root.after(200, poll)

    root.after(200, poll)

    def trial_tick():
        """Bản dùng thử: hiện số ngày còn lại, hết hạn giữa chừng thì lưu thiết lập rồi đóng app."""
        left = qc_trial.days_left()
        if left == 0:
            persist()
            messagebox.showwarning(APP_NAME, qc_trial.expired_message())
            root.destroy()
            return
        v_trial.set(f"Còn {left} ngày dùng thử")
        root.after(30 * 60 * 1000, trial_tick)

    if qc_trial.DAYS and not selftest_dir:
        trial_tick()
    if selftest_dir:
        import qc_selftest
        root.after(1200, lambda: qc_selftest.run(app, selftest_dir))
    elif APP_VERSION != "dev" and not qc_trial.DAYS:
        root.after(1500, lambda: check_async(False))   # tự kiểm tra bản mới khi mở
    root.mainloop()
    return getattr(app, "selftest_code", 0)


# ---------------------------------------------------------------- dòng lệnh
def _console():
    """Bản .exe (--windowed) không có cửa sổ dòng lệnh: gắn vào console của cửa sổ đã gọi (nếu có) để in được,
    không có thì chuyển print sang 'hư không'."""
    if sys.stdout is None or sys.stderr is None:
        attached = False
        if IS_WIN:
            try:
                import ctypes
                attached = bool(ctypes.windll.kernel32.AttachConsole(-1))
            except Exception:
                attached = False
        for name in ("stdout", "stderr"):
            if getattr(sys, name) is None:
                try:
                    setattr(sys, name, open("CONOUT$", "w", encoding="utf-8") if attached
                            else open(os.devnull, "w", encoding="utf-8"))
                except Exception:
                    setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
    # Cửa sổ dòng lệnh Windows (cp1252/cp1258) không in được tiếng Việt -> ép UTF-8
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def _fetch_version_info(timeout=10):
    req = urllib.request.Request(UPDATE_URL, headers={"User-Agent": "QuetCamera-updater", "Cache-Control": "no-cache"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def update_cli(apply=False):
    """--update-check: mã thoát 10 = có bản mới, 0 = đang mới nhất, 1 = lỗi.
    --update-apply: tải, kiểm SHA-256, thay file exe đang chạy rồi chạy lại bằng --version (nhật ký %TEMP%\\quetcamera_update.log)."""
    if qc_trial.DAYS:
        print("Bản dùng thử không tự cập nhật.")
        return 2
    try:
        info = _fetch_version_info()
    except Exception as e:
        print(f"Không đọc được thông tin cập nhật: {e}")
        return 1
    newer = APP_VERSION == "dev" or version_tuple(info.get("version")) > version_tuple(APP_VERSION)
    print(f"Đang chạy: {APP_VERSION}")
    print(f"Trên mạng: {info.get('version')}")
    print(f"Có bản mới: {'có' if newer else 'không'}")
    if not apply:
        return 10 if newer else 0
    if not newer:
        print("Đang là bản mới nhất – không cần cập nhật.")
        return 0
    if not getattr(sys, "frozen", False):
        print("--update-apply chỉ dùng với QuetCamera.exe.")
        return 2
    dest = os.path.dirname(sys.executable)
    if not os.access(dest, os.W_OK):
        dest = tempfile.gettempdir()
    try:
        new = download_update(info, dest, None)
    except Exception as e:
        print(f"Tải bản mới lỗi: {e}")
        return 1
    print(f"Đã tải và kiểm SHA-256: {new}")
    schedule_replace(new, sys.executable, os.getpid(), restart_cmd=f'"{sys.executable}" --version',
                     wait_pids=[onefile_parent_pid()])
    print("Sẽ thay file khi chương trình thoát, rồi chạy lại bằng --version. Nhật ký: "
          + os.path.join(tempfile.gettempdir(), "quetcamera_update.log"))
    return 0


def mac_lookup_text(mac):
    import qc_oui
    import qc_brands
    info = qc_brands.mac_brand(mac)
    db = qc_oui.db()
    if info["kind"] != "normal":
        body = qc_oui.KIND_LABEL.get(info["kind"], "MAC không hợp lệ")
    elif info["org"]:
        body = f"{info['prefix']} ({info['org']}) -> {info['brand']} | nhóm: {info['group'] or '-'}"
    else:
        body = "không có trong dữ liệu IEEE"
    return f"{qc_oui.pretty(mac)}: {body} | dữ liệu IEEE {db.date}"


def main():
    _console()
    ap = argparse.ArgumentParser(description=f"{APP_NAME} {APP_VERSION} – {APP_AUTHOR} <{APP_EMAIL}>")
    ap.add_argument("--range", help="Dải IP cần quét camera, vd 192.168.1.1-254 (nhiều dải cách nhau dấu phẩy)")
    ap.add_argument("--range-file", help="File dải IP: mỗi dòng một dải, '# tên' cuối dòng = tên dải")
    ap.add_argument("--cred", action="append", default=[], help="Tài khoản user:mật khẩu (lặp lại được)")
    ap.add_argument("--user", help="(cũ) user")
    ap.add_argument("--password", default="", help="(cũ) mật khẩu")
    ap.add_argument("--ports", default=DEFAULT_PORTS)
    ap.add_argument("--timeout", type=float, default=4.0)
    ap.add_argument("--ping", nargs="?", const="", default=None,
                    help="Ping dải IP, vd 192.168.1.1-254. Có cả --range/--range-file thì ping + ONVIF, ra Excel tổng hợp")
    ap.add_argument("--names", action="store_true", help="Tra tên máy khi ping")
    ap.add_argument("--out", help="File Excel kết quả (.xlsx)")
    ap.add_argument("--version", action="store_true")
    ap.add_argument("--mac-lookup", metavar="MAC", help="Tra hãng theo MAC (dữ liệu IEEE)")
    ap.add_argument("--update-check", action="store_true", help="Kiểm tra bản mới (mã thoát 10 = có bản mới)")
    ap.add_argument("--update-apply", action="store_true", help="Tải bản mới, thay exe đang chạy")
    ap.add_argument("--selftest", metavar="THU_MUC", help="Tự kiểm tra giao diện với camera giả, chụp ảnh vào thư mục")
    a = ap.parse_args()
    if a.selftest:
        import qc_selftest
        sys.exit(qc_selftest.main(a.selftest, run_gui))
    if a.version:
        print(APP_VERSION)
        return
    if a.mac_lookup:
        print(mac_lookup_text(a.mac_lookup))
        return
    if a.update_check or a.update_apply:
        sys.exit(update_cli(apply=a.update_apply))
    if qc_trial.days_left() == 0:
        print(qc_trial.expired_message())
        if a.ping is None and not a.range and not a.range_file:
            show_expired()
        sys.exit(3)
    import qc_report as R
    from qc_ui import write_xlsx_multi
    text = ""
    if a.range_file:
        with open(a.range_file, encoding="utf-8-sig") as f:
            text = f.read()
    if a.range:
        text = (text + "\n" + a.range).strip()
    if a.ping is None and not text:
        run_gui()
        return
    try:
        cam_groups = R.parse_range_lines(text) if text else []
        ping_groups = R.parse_range_lines(a.ping) if a.ping else ([] if a.ping is None else cam_groups)
    except R.RangeError as e:
        print("Dải IP không hợp lệ:", e)
        sys.exit(2)
    if a.ping is not None and not cam_groups and not ping_groups:
        print("Thiếu dải IP cho --ping")
        sys.exit(2)
    ping_res, cam_res = [], []
    if a.ping is not None:
        pmap = R.ip_map(ping_groups)
        ping_res = ping_sweep(R.all_ips(ping_groups), int(a.timeout * 250), a.names)
        for r in ping_res:
            r["Dải"] = pmap.get(r["IP"], "")
        for r in ping_res:
            if r["Trạng thái"] == "Online":
                print(" | ".join(str(r.get(c, "")) for c in PING_COLUMNS[1:]))
        print(f"Online {sum(r['Trạng thái'] == 'Online' for r in ping_res)}/{len(ping_res)}")
    if cam_groups:
        creds = [split_cred(c) for c in a.cred]
        if a.user is not None:
            creds.insert(0, (a.user, a.password))
        ips = R.all_ips(cam_groups)
        cmap = R.ip_map(cam_groups)
        ports = [int(p) for p in re.split(r"[,;\s]+", a.ports.strip()) if p]
        print(f"Quét {len(ips)} địa chỉ ({len(cam_groups)} dải), cổng {ports}, {len(creds)} tài khoản …")
        cam_res = scan(ips, ports, creds, a.timeout, on_progress=lambda d, t: print(f"\r  {d}/{t}", end="", flush=True))
        print()
        for r in cam_res:
            r["Dải"] = cmap.get(r["IP"], "")
            print(" | ".join(str(r.get(c, "")) for c in CAM_COLUMNS[1:]))
    if not a.out:
        return
    if ping_res and cam_res or len(cam_groups) > 1 or len(ping_groups) > 1:
        groups = list({n: (n, ips) for n, ips in cam_groups + ping_groups}.values())
        write_xlsx_multi(a.out, R.summary_sheets(cam_res, ping_res, groups, CAM_COLUMNS, PING_COLUMNS, APP_VERSION))
    elif cam_res or cam_groups:
        write_xlsx(a.out, cam_res, CAM_COLUMNS, "Danh sách camera")
    else:
        write_xlsx(a.out, [r for r in ping_res if r["Trạng thái"] == "Online"], PING_COLUMNS, "Ping dải IP")
    print("Đã lưu", a.out)


if __name__ == "__main__":
    main()
