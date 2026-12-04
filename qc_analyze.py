# -*- coding: utf-8 -*-
"""Phân tích, kiểm tra hệ thống camera + đầu ghi: mỗi thiết bị một loạt hạng mục Đạt / Cảnh báo / Lỗi
kèm khuyến nghị. Chỉ ĐỌC – không ghi gì xuống thiết bị (sửa cảnh báo / đồng bộ giờ: qc_fix)."""
from collections import defaultdict

import qc_fix as F
import qc_nvr as N
import qc_onvif as O

COLUMNS = ["STT", "IP", "Thiết bị", "Hãng / Model", "Hạng mục", "Kết quả", "Chi tiết", "Khuyến nghị"]
OK, WARN, ERR, INFO = "Đạt", "Cảnh báo", "Lỗi", "Thông tin"
CLOCK_WARN_S = 60


def _row(info, kind, item, result, detail="", advice="", fix=None):
    """fix: 'clock' | 'video' = nút Sửa cảnh báo tự sửa được."""
    r = {"IP": info["ip"], "Thiết bị": kind, "Hãng / Model": f"{info.get('maker', '')} {info.get('model', '')}".strip(),
         "Hạng mục": item, "Kết quả": result, "Chi tiết": detail, "Khuyến nghị": advice}
    if fix:
        r["fix"] = fix
    return r


enc_text = F.enc_text


def fixable(rows):
    """{ip: {'clock', 'video'}} – các cảnh báo tự sửa được."""
    out = {}
    for r in rows:
        if r.get("fix") and r["Kết quả"] in (WARN, ERR):
            out.setdefault(r["IP"], set()).add(r["fix"])
    return out


def analyze_device(info, timeout=4, check_snapshot=True):
    """Kiểm một thiết bị (dict từ CameraStore). Trả (danh sách dòng, tóm tắt {kind, firmware, model})."""
    rows = []
    cam = O.Camera.from_info(info, timeout=timeout)
    kind = "Camera"
    try:
        di = cam.device_info()
    except O.AuthError:
        return [_row(info, kind, "Kết nối ONVIF", ERR, "Sai tài khoản / không đủ quyền",
                     "Kiểm tra user/mật khẩu ONVIF (Hikvision: bật ONVIF và tạo user ONVIF riêng)")], {}
    except Exception as e:      # noqa: BLE001
        return [_row(info, kind, "Kết nối ONVIF", ERR, f"Không kết nối được: {e}",
                     "Kiểm tra mạng / IP / cổng ONVIF, thiết bị có bật nguồn")], {}
    try:
        n_vs = len(cam.video_sources())
    except Exception:
        n_vs = 0
    nvr = N.looks_like_nvr({**info, **di}, n_vs)
    kind = "Đầu ghi" if nvr else "Camera"
    rows.append(_row(info, kind, "Kết nối ONVIF", OK, f"Firmware {di.get('firmware', '')}, serial {di.get('serial', '')}"
                     + (f", {n_vs} nguồn video" if n_vs > 1 else "")))
    # đồng hồ + múi giờ
    try:
        t = cam.get_time()
    except Exception:
        t = None
    if t and t["utc"] is not None:
        s = (t["utc"] - F.now_utc()).total_seconds()
        mode = " (NTP)" if t["type"] == "NTP" else ""
        if abs(s) > CLOCK_WARN_S:
            rows.append(_row(info, kind, "Đồng hồ", WARN, f"Lệch {s:+.0f} giây so với máy tính{mode}",
                             "Bấm 'Đồng bộ giờ' / 'Sửa cảnh báo': giờ sai làm khó tìm lại video khi trích xuất",
                             fix="clock"))
        else:
            rows.append(_row(info, kind, "Đồng hồ", OK, f"Lệch {s:+.0f} giây{mode}"))
        if F.tz_differs(t["tz"]):
            rows.append(_row(info, kind, "Múi giờ", WARN,
                             f"{t['tz']} = {F.tz_label(F.tz_offset_s(t['tz']))}, máy tính {F.tz_label(F.pc_tz_offset_s())}",
                             "Giờ trên hình sẽ sai dù đồng hồ UTC đúng: đồng bộ giờ kèm múi giờ", fix="clock"))
    # luồng video
    try:
        encs = cam.video_encoders()
        if nvr and len(encs) > 4:
            rows.append(_row(info, kind, "Luồng video", INFO, f"{len(encs)} cấu hình encoder (đầu ghi)"))
        else:
            for i, c in enumerate(encs):
                main = i == 0
                warns = O.check_encoder(c, main)
                if warns:
                    rows.append(_row(info, kind, c["stream"], WARN, enc_text(c) + " – " + "; ".join(w[1] for w in warns),
                                     "; ".join(w[2] for w in warns), fix="video"))
                else:
                    rows.append(_row(info, kind, c["stream"], OK, enc_text(c)))
            if not encs:
                rows.append(_row(info, kind, "Luồng video", WARN, "Không đọc được cấu hình encoder"))
    except O.AuthError:
        rows.append(_row(info, kind, "Luồng video", ERR, "Tài khoản không đủ quyền đọc cấu hình video"))
    except Exception as e:      # noqa: BLE001
        rows.append(_row(info, kind, "Luồng video", WARN, f"Không đọc được ({e})"))
    # ảnh snapshot
    if check_snapshot and not nvr:
        uri = info.get("snapshot_uri")
        if not uri:
            rows.append(_row(info, kind, "Ảnh snapshot", INFO, "Camera không khai báo snapshot ONVIF"))
        else:
            try:
                st, body = cam.http_get(uri, timeout=timeout)
                if st == 200 and body[:2] == b"\xff\xd8":
                    rows.append(_row(info, kind, "Ảnh snapshot", OK, f"JPEG {len(body) // 1024} KB"))
                else:
                    rows.append(_row(info, kind, "Ảnh snapshot", WARN, f"HTTP {st}, không phải ảnh JPEG"))
            except Exception as e:      # noqa: BLE001
                rows.append(_row(info, kind, "Ảnh snapshot", WARN, f"Không lấy được ({e})",
                                 "Bật snapshot / kiểm tra quyền HTTP của tài khoản"))
    # đầu ghi: HDD + kênh
    if nvr or N.maker_of({**info, **di}) and n_vs > 1:
        rows += nvr_rows(cam, {**info, **di}, kind)
    return rows, {"kind": kind, "firmware": di.get("firmware", ""), "model": di.get("model", "") or info.get("model", "")}


def nvr_rows(cam, info, kind="Đầu ghi"):
    rows = []
    try:
        st = N.nvr_status(cam, info)
    except O.AuthError as e:
        return [_row(info, kind, "HDD / kênh ghi", ERR, str(e), "Tài khoản cần quyền xem cấu hình đầu ghi")]
    except Exception as e:      # noqa: BLE001
        return [_row(info, kind, "HDD / kênh ghi", INFO, str(e),
                     "Đầu ghi không phải Hikvision/Dahua hoặc chặn API HTTP: kiểm tra trên giao diện đầu ghi")]
    src = st["source"]
    if not st["hdd"]:
        rows.append(_row(info, kind, "HDD", ERR, f"Không có ổ cứng ({src})", "Lắp HDD và format trên đầu ghi"))
    for d in st["hdd"]:
        tot, free = d["total_gb"], d["free_gb"]
        cap = f"{tot / 1000:.1f} TB" if tot >= 1000 else f"{tot:.0f} GB"
        det = f"{d['name']}: {d['status']}, {cap}, trống {free:.0f} GB"
        if not d["ok"]:
            rows.append(_row(info, kind, "HDD", ERR, det, "Thay / format lại ổ cứng, kiểm tra SMART"))
        else:
            rows.append(_row(info, kind, "HDD", OK, det + (" (đầy – đang ghi đè, bình thường)" if tot and free < tot * 0.02 else "")))
    off = [c for c in st["channels"] if c["online"] is False]
    norec = [c for c in st["channels"] if c["online"] is not False and c["record"] is False]
    good = [c for c in st["channels"] if c["online"] is not False and c["record"] is not False]

    def chs(lst):
        return ", ".join(f"K{c['ch']}" + (f" ({c['ip']})" if c.get("ip") else "") for c in lst)
    if st["channels"]:
        rows.append(_row(info, kind, "Kênh camera", OK if not off else ERR,
                         f"{len(st['channels'])} kênh, {len(good)} đang ghi" + (f"; mất kết nối: {chs(off)}" if off else ""),
                         "Kiểm tra nguồn / mạng / tài khoản các camera mất kết nối" if off else ""))
    if norec:
        rows.append(_row(info, kind, "Ghi hình", WARN, "Không ghi: " + chs(norec),
                         "Bật lịch ghi (liên tục hoặc chuyển động) cho các kênh này"))
    return rows


def cross_checks(summaries):
    """So sánh giữa các thiết bị: cùng model khác firmware."""
    rows = []
    by_model = defaultdict(dict)
    for ip, s in summaries.items():
        if s.get("model") and s.get("firmware"):
            by_model[s["model"]].setdefault(s["firmware"], []).append(ip)
    for model, fws in by_model.items():
        if len(fws) > 1:
            det = "; ".join(f"{fw}: {', '.join(ips)}" for fw, ips in fws.items())
            newest = max(fws)
            ip0 = next(iter(next(iter(fws.values()))))
            rows.append({"IP": ip0, "Thiết bị": "Hệ thống", "Hãng / Model": model, "Hạng mục": "Firmware",
                         "Kết quả": WARN, "Chi tiết": f"Cùng model {model} nhưng {len(fws)} bản firmware – {det}",
                         "Khuyến nghị": f"Thống nhất firmware (bản mới nhất đang có: {newest})"})
    return rows


def summarize(rows):
    c = defaultdict(int)
    for r in rows:
        c[r["Kết quả"]] += 1
    devs = len({r["IP"] for r in rows if r["Thiết bị"] != "Hệ thống"})
    return f"{devs} thiết bị: {c[OK]} đạt, {c[WARN]} cảnh báo, {c[ERR]} lỗi"
