# HANDOVER – QuetCamera

## Nhánh đang làm: `feat/phan-tich-luu-tru` (KHÔNG gộp vào `quet-camera` khi anh chưa duyệt – push `quet-camera` = máy công ty tự cập nhật)

### Đã xong, đã push (commit 8c4aed6)
Phân tích hệ thống (chỉ đọc) + API đầu ghi Hikvision/Dahua, tab Đường truyền & Lưu trữ, cài đặt video, phục hồi bản gốc hình ảnh,
PTZ chuột phải Live view. Exe thử: `dist_phan_tich_luu_tru\QuetCamera.exe` (selftest 27/27).

### Xong (04/12/2026, tối): nút "Sửa cảnh báo" + "Đồng bộ giờ" trong cửa sổ Phân tích
- `qc_fix.py` (TimeSource pc/device/ntp, sntp_query, sync_time, plan_fixes, apply_fix), `qc_onvif` get/set time + NTP,
  `qc_tabs_more`: `CheckTree`, `TimeSourceFrame`, `SyncTimeDialog`, `FixDialog`; selftest bước 30–31.
- Chạy riêng: `$env:QC_SELFTEST_ONLY="phan_tich,sua_canh_bao,dong_bo_gio"; python QuetCamera.py --selftest <thư mục>`.

### Việc tiếp theo (chưa làm)
- Thử trên thiết bị thật (đặt giờ/NTP qua ONVIF, ghi encoder, API HDD Hikvision/Dahua) trước khi đề xuất gộp vào `quet-camera`.

### Xong thêm (04/12/2026)
- Hộp "Áp dụng cho camera khác" (tab Xem & điều khiển → Cài đặt video): lọc theo loại, tick từng cái / tất cả
  (`qc_tabs_more.pick_cameras`, `tests/test_pick_cameras.py`, selftest bước 28–29). Toàn bộ 146 test + selftest 29/29 đạt.
- Quy tắc Claude chung: `scripts/quy-tac-claude/` – máy công ty chạy
  `powershell -ExecutionPolicy Bypass -File scripts\quy-tac-claude\cai-dat.ps1` một lần.

### Xong thêm (05/12/2026) – đều trên nhánh này, exe mới nhất: dist_nguon_obs\QuetCamera.exe (selftest 39/39)
- Tab "Ping và Tìm kiếm": thẻ Bắt & lọc gói tin (`qc_capture.py`, `qc_tabs_capture.py`) – Npcap hoặc Nghe + Dò.
- Live view: Video Wall (`wall_*` trong qc_liveview), ô giữ chỗ (`holds`), thêm nhiều camera, nút Cập nhật bố cục,
  chọn lưới bằng ô thả xuống, ô active nổi trên khi sửa Wall.
- Nguồn video OBS / Webcam / URL (`qc_sources.py`): DirectShow (webcam, OBS VirtualCam), OBS -> mediamtx (SRT/RTMP), URL.
- Tab Lưu trữ: bấm 1 lần vào ô để sửa nhóm.

### Việc tiếp theo (chưa làm)
- NDI (cần NDI Runtime) – anh hẹn làm sau.
- Thử thật: OBS VirtualCam + mediamtx với OBS thật; Npcap; đặt giờ/NTP, encoder, API HDD trên thiết bị thật.
- Chạy selftest webcam thật: `$env:QC_SELFTEST_WEBCAM="1"` (pytest: `QC_TEST_WEBCAM=1`).

### Ghi chú
- Commit: add từng file, message qua file + `git commit -F`; không commit `dist*`.
- Chưa kiểm thiết bị thật: API Hikvision/Dahua, ghi encoder, đặt giờ/NTP qua ONVIF.
