# HANDOVER – QuetCamera

## Tóm tắt (cho anh)
- Đã gộp toàn bộ việc của nhánh `feat/phan-tich-luu-tru` vào `quet-camera` ngày 05/12/2026 → GitHub Actions build bản 1.x,
  các máy công ty tự cập nhật. Gồm: phân tích hệ thống + sửa cảnh báo + đồng bộ giờ, tab Đường truyền & Lưu trữ,
  cài đặt video, phục hồi bản gốc hình ảnh, PTZ chuột phải, tab Ping và Tìm kiếm (bắt & lọc gói tin), Live view
  (Video Wall, bố cục lưới phổ biến, ô giữ chỗ, cập nhật bố cục, nguồn OBS / Webcam, thông tin camera + sức khoẻ máy).
- Chưa thử trên thiết bị thật: API HDD Hikvision/Dahua, ghi encoder, đặt giờ/NTP, OBS thật + mediamtx, Npcap.
- Cần anh quyết: có làm NDI không (cần NDI Runtime trên máy).

- MỚI (05/12): nhánh `feat/video-wall-bo-cuc` (Video Wall 29 mẫu + lưới tuỳ chọn 8×8) ĐÃ gộp `quet-camera` theo lệnh
  anh = bản v2.4 (GitHub Actions build đạt).
- ĐANG LÀM: nhánh `feat/nguon-man-hinh` (d2891da, CHƯA gộp `quet-camera`): Live View thêm nguồn Video (file, nhiều loại,
  có tiếng) + Màn hình máy tính (gdigrab) có chọn âm thanh (Stereo Mix = âm thanh Windows / sound card), nghe 1 nguồn
  mỗi lúc + vạch mức âm (`qc_audio.py`, winmm qua ctypes); màn hình làm nguồn phát thì cửa sổ Live View không vào được.
  216 test + selftest 45/45 đạt; exe thử `dist_nguon_man_hinh`. Chưa thử: nhiều màn hình thật (máy này 1 màn hình,
  thử bằng QC_FAKE_MONITORS), Stereo Mix (máy này chưa bật). Anh nói "chưa tắt máy, cần sửa tiếp".
  Thêm (05/12 tối): nhãn camera về IP như cũ, cắt tên dài; báo lỗi file video (OneDrive chưa tải về / không giải mã);
  thanh tình trạng máy xuống đáy, 1 dòng, có GPU + Mạng (PDH). 222 test + selftest 45/45 đạt; exe `dist_nguon_man_hinh3`.

## Cập nhật
- 05/12/2026 · nhánh `quet-camera` = `feat/phan-tich-luu-tru` (gộp thẳng; code 91059a8, bàn giao ed13de9 + commit này).
- Kiểm tra: `python -m pytest -q -p no:cacheprovider` → 209 đạt, 1 bỏ qua (webcam thật, cần `QC_TEST_WEBCAM=1`);
  `python QuetCamera.py --selftest <thư mục>` → 42/42 bước đạt. Exe build thử nằm trong `dist_*` (không commit).

## Đang làm dở
- Không có. Mọi việc trong phiên đã commit + push.

## Việc kế tiếp
1. Xem kết quả GitHub Actions của lần push `quet-camera` (build + pytest + selftest trên runner Windows).
2. Thử thật ở công ty: OBS Virtual Camera, OBS → mediamtx (SRT 8890 / RTMP 1935, đọc RTSP 8554), Npcap (thẻ Bắt & lọc gói tin),
   đồng bộ giờ + sửa cảnh báo trên 1–2 camera / đầu ghi thử trước.
3. NDI (nếu anh duyệt) – cần NDI Runtime; làm thành nguồn mới trong `qc_sources.py`.

## Lưu ý và bẫy
- `quet-camera` là nhánh phát hành: push vào là máy công ty tự cập nhật. Việc mới làm trên nhánh riêng, chỉ gộp khi anh bảo.
- Commit: add từng file, message qua file + `git commit -F`; PowerShell làm hỏng nháy kép trong `-m`.
- Sửa file bằng script Python trong heredoc: chuỗi có `\n` dễ bị lệch → dùng công cụ Edit cho đoạn có `\n`.
- Exe đang mở thì PyInstaller không ghi đè được (`PermissionError` khi xoá exe cũ) → build ra `--distpath` mới, không tắt app của anh.
- PyAV đi kèm KHÔNG có SRT; RTMP đọc được nhưng không dùng `fflags=nobuffer` (gây I/O error). Webcam / OBS VirtualCam đọc
  bằng `dshow:video=<tên>`; liệt kê thiết bị qua log `list_devices` của PyAV.
- Selftest chạy riêng vài bước: `$env:QC_SELFTEST_ONLY="video_wall,giu_cho"` (bước 01 luôn chạy). Selftest KHÔNG tự bật webcam
  (`QC_SELFTEST_WEBCAM=1` mới bật).
- Sức khoẻ máy dùng Windows API qua ctypes (`qc_health.py`) – không cài psutil.
- Notion: chưa có công cụ Notion trong phiên này nên chưa đồng bộ; trang Notion của dự án chưa ghi link ở đây.

## File cần đọc trước
`CHANGELOG.md` (mục v2.3), `HUONG_DAN.txt`, `RULES.md`, `qc_selftest.py` (danh sách bước), `qc_liveview.py` (lưới, Video Wall),
`qc_sources.py`, `qc_capture.py`, `qc_fix.py`, `scripts/quy-tac-claude/` (quy tắc Claude cho máy công ty: chạy `cai-dat.ps1` 1 lần).
