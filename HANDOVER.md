# HANDOVER – QuetCamera

## Tóm tắt (cho anh)
- Nhánh `feat/nguon-man-hinh` (CHƯA gộp `quet-camera`, máy công ty chưa nhận): Live View thêm nguồn **Video (file)** và
  **Màn hình máy tính** có âm thanh; màn hình làm nguồn phát thì cửa sổ Live View không vào được; nhãn ô (nguồn = "Nguồn N:
  Tên", camera = IP như cũ, tên dài cắt "…"); góc phải dưới mỗi ô hiện tình trạng kết nối + tốc độ; báo lỗi file video
  (OneDrive chưa tải về / không giải mã); thanh tình trạng máy ở dưới cùng, 1 dòng, có GPU + Mạng.
- Cần anh quyết: gộp nhánh này vào `quet-camera` (= phát hành cho máy công ty) khi anh thấy ổn.
- Exe thử: `dist_nguon_man_hinh3\QuetCamera.exe` (chưa mở chạy thử exe; đã kiểm bằng mã nguồn).

## Cập nhật
- 05/12/2026 · nhánh `feat/nguon-man-hinh`, commit code 893de9a (+ commit bàn giao này). Đã push.
- `quet-camera` = v2.4 (Video Wall 29 mẫu) – không đổi trong phiên này.
- Kiểm tra: `python -m pytest -q -p no:cacheprovider` → 222 đạt, 2 bỏ qua; `python QuetCamera.py --selftest <thư mục>`
  → 45/45 bước đạt.

## Đang làm dở
- Không có. Mọi việc đã commit + push trên `feat/nguon-man-hinh`.

## Việc kế tiếp
1. Anh xem exe `dist_nguon_man_hinh3`; anh bảo gộp thì: `git checkout quet-camera` → `git merge --no-ff feat/nguon-man-hinh`
   → chạy đủ pytest + selftest → push (GitHub Actions build, máy công ty tự cập nhật).
2. Thử thật: máy nhiều màn hình (chặn Live View vào màn làm nguồn), Stereo Mix / sound card, GPU NVIDIA (bộ đếm PDH).
3. NDI (nếu anh duyệt) – cần NDI Runtime.

## Lưu ý và bẫy
- `quet-camera` là nhánh phát hành: push vào là máy công ty tự cập nhật. Chỉ gộp khi anh bảo.
- Commit: add từng file, message qua file + `git commit -F`.
- **Heredoc trong công cụ Bash làm mất 1 dấu `\`** (`\\x00` thành byte NUL, `\\U` thành `\U` → SyntaxError). Chuỗi có `\`
  → dùng công cụ Edit. In tiếng Việt ra console Python: đặt `PYTHONIOENCODING=utf-8` (mặc định cp1252 lỗi).
- File OneDrive "chỉ trên mây" (thuộc tính 0x400000): `open()` / `av.open` báo `Invalid argument` – không phải lỗi codec.
  `qc_sources.check_video_file` mở thử + giải mã 1 khung trước khi thêm nguồn.
- GPU / mạng đọc qua PDH (`qc_health.PdhCounters`, `PdhAddEnglishCounterW`, bộ đếm `\GPU Engine(*)\Utilization
  Percentage`, `\Network Interface(*)\…`); % GPU = cộng theo loại engine, lấy loại cao nhất (giống Task Manager).
- Thanh tình trạng máy (`LiveTab._flow_health`): 1 dòng, mục tràn bị cắt "…" (`qc_liveview.fit_text`), pack `side=bottom`
  trước mọi widget khác. Chữ trên ô Live View: tuple text có phần tử thứ 7 = độ rộng tối đa.
- Exe đang mở thì PyInstaller không ghi đè → build ra `--distpath` mới. PyAV kèm theo không có SRT; RTMP không dùng nobuffer.
- Selftest chạy riêng: `QC_SELFTEST_ONLY="thong_tin,tat_thong_tin"` (bước 01 luôn chạy); không tự bật webcam.
- Notion: phiên này không có công cụ Notion → chưa đồng bộ.

## File cần đọc trước
`CHANGELOG.md` (mục "Chưa phát hành"), `RULES.md`, `qc_liveview.py` (`tile_title`, `fit_text`, render), `qc_tabs.py`
(LiveTab: health bar, chặn màn hình), `qc_sources.py` (`make_source`, `check_video_file`, nguồn màn hình), `qc_audio.py`,
`qc_health.py`, `qc_selftest.py` (bước 41–45).
