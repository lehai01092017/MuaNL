# HANDOVER – QuetCamera

## Nhánh đang làm: `feat/phan-tich-luu-tru` (KHÔNG gộp vào `quet-camera` khi anh chưa duyệt – push `quet-camera` = máy công ty tự cập nhật)

### Đã xong, đã push (commit 8c4aed6)
Phân tích hệ thống (chỉ đọc) + API đầu ghi Hikvision/Dahua, tab Đường truyền & Lưu trữ, cài đặt video, phục hồi bản gốc hình ảnh,
PTZ chuột phải Live view. Exe thử: `dist_phan_tich_luu_tru\QuetCamera.exe` (selftest 27/27).

### Đang làm dở (04/12/2026): nút "Sửa cảnh báo" + "Đồng bộ giờ" trong cửa sổ Phân tích
- XONG phần lõi (có test, `tests/test_fix.py` 9 test đạt):
  - `qc_onvif.py`: `Camera.get_time/get_ntp/set_time/set_ntp`, `posix_tz()`.
  - `qc_fix.py`: `TimeSource` (pc | device=đầu ghi/server | ntp, có `sntp_query`), `sync_time` (sao lưu `backup/<ip>_time_*.json`,
    sửa múi giờ nếu khác máy tính – chỉ khác dấu thì không đụng), `plan_fixes` / `apply_fix` (luồng video theo `recommend_encoder`, có sao lưu).
  - `qc_analyze.py`: dòng Đồng hồ/Múi giờ/luồng có khoá `fix` ('clock'|'video'), `fixable(rows)`.
  - `qc_mock.py`: đồng hồ giả (`clock_offset`), Set/GetNTP, SetSystemDateAndTime.
- CÒN LẠI:
  1. `qc_tabs_more.AnalysisWindow`: nút "🛠 Sửa cảnh báo…" (hộp thoại: danh sách việc từ `plan_fixes`, ô tick, cột Hiện tại / Sẽ đổi thành / Kết quả,
     khung chọn nguồn giờ) và "🕒 Đồng bộ giờ…" (chọn nguồn: máy tính / thiết bị (mặc định đầu ghi đầu tiên) / NTP + nút Kiểm tra;
     danh sách thiết bị có tick; xong thì tự Kiểm lại). Sửa dòng chú thích "Chỉ đọc…".
  2. Selftest bước 28 `sua_canh_bao`, 29 `dong_bo_gio` (mock clock_offset), chụp màn hình.
  3. HUONG_DAN.txt + CHANGELOG.md, chạy toàn bộ pytest, commit, push nhánh, build exe vào `dist_phan_tich_luu_tru`.

### Xong thêm (04/12/2026)
- Hộp "Áp dụng cho camera khác" (tab Xem & điều khiển → Cài đặt video): lọc theo loại, tick từng cái / tất cả
  (`qc_tabs_more.pick_cameras`, `tests/test_pick_cameras.py`, selftest bước 28–29). Toàn bộ 146 test + selftest 29/29 đạt.
- Quy tắc Claude chung: `scripts/quy-tac-claude/` – máy công ty chạy
  `powershell -ExecutionPolicy Bypass -File scripts\quy-tac-claude\cai-dat.ps1` một lần.

### Ghi chú
- Commit: add từng file, message qua file + `git commit -F`; không commit `dist*`.
- Chưa kiểm thiết bị thật: API Hikvision/Dahua, ghi encoder, đặt giờ/NTP qua ONVIF.
