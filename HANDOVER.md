# HANDOVER – QuetCamera

## Tóm tắt (cho anh)
- v2.6.2 (25/12/2026): app luôn mở phóng to, hết lệch ra ngoài màn hình. Phát hành theo lệnh anh.
- v2.6.1 (25/12/2026): app nhận cập nhật từ repo public riêng `lehai01092017/QuetCamera-update` (chỉ có exe) để đóng
  repo MuaNL sang private. **Cần anh quyết:** khi các máy đã lên bản này thì chuyển MuaNL sang private.
- v2.6 (22/12/2026): Live View **mở nhiều bố cục cùng lúc** (chọn bố cục khác = mở cửa sổ riêng; nút "Đang mở (n)").
  Nhánh `feat/nhieu-bo-cuc` gộp `quet-camera` theo lệnh anh.
- v2.5 (05/12/2026): nhánh `feat/nguon-man-hinh` ĐÃ gộp `quet-camera` theo lệnh anh → GitHub Actions build, máy công ty
  tự cập nhật. Gồm: Live View thêm nguồn **Video (file)** và
  **Màn hình máy tính** có âm thanh; màn hình làm nguồn phát thì cửa sổ Live View không vào được; nhãn ô (nguồn = "Nguồn N:
  Tên", camera = IP như cũ, tên dài cắt "…"); góc phải dưới mỗi ô hiện tình trạng kết nối + tốc độ; báo lỗi file video
  (OneDrive chưa tải về / không giải mã); thanh tình trạng máy ở dưới cùng, 1 dòng, có GPU + Mạng.
- Exe thử: `dist_nguon_man_hinh3\QuetCamera.exe` (chưa mở chạy thử exe; đã kiểm bằng mã nguồn).

## Cập nhật
- 25/12/2026 · v2.6.1 = build 1.26, đã đăng cả kênh cũ và kênh mới; thử thật 1.25 → 1.26 đạt. pytest 234 đạt, 2 bỏ qua.
- 22/12/2026 · v2.6: pytest 227 đạt, 2 bỏ qua; selftest đạt (camera giả). Chưa thử camera thật + 2 màn hình thật.
  Cửa sổ của bố cục mở thêm có `DetachedWindow.layout` = tên (None = thuộc bố cục trong tab); lưới chính nhớ chỗ ở `win`.
- 05/12/2026 · `quet-camera` = v2.5: gộp `feat/nguon-man-hinh` (code 893de9a, phát hành bf41ab0, merge 68dff9f).
- Kiểm tra: `python -m pytest -q -p no:cacheprovider` → 222 đạt, 2 bỏ qua; `python QuetCamera.py --selftest <thư mục>`
  → 45/45 bước đạt.

## Đang làm dở
- Không có. Đã gộp + push `quet-camera`.

## Việc kế tiếp
1. Thử thật v2.6: mở 2 bố cục trên 2 màn hình với camera thật, lưu vị trí, mở lại app.
2. Thử thật: máy nhiều màn hình (chặn Live View vào màn làm nguồn), Stereo Mix / sound card, GPU NVIDIA (bộ đếm PDH).
3. NDI (nếu anh duyệt) – cần NDI Runtime.

## Lưu ý và bẫy
- **Bản dùng thử** (mã đã gộp `quet-camera`, bản thường không bị giới hạn): `python tools/build_dung_thu.py --phien-ban 2.6.2 --ngay 30`
  → `dist_dung_thu/`. Giới hạn ở `qc_trial.py` (bản thường `DAYS = 0`). Đóng gói xong phải chạy `--selftest` và so SHA-256:
  25/12/2026 máy DESKTOP-J6RGGO8 nhiều lần ghi exe ra ổ E bị sai vài byte (nghi RAM/CPU, chưa kết luận) → luôn so mã sau khi chép.
- **Phát hành = 2 bước**: push `quet-camera` → đợi Actions build xong → `python tools/dang_kenh.py --dang` (chép exe từ
  nhánh `quet-camera-exe` sang kênh mới). Quên bước 2 thì máy từ v2.6.1 không thấy bản mới. Máy bản cũ (≤ 1.25) vẫn đọc
  kênh cũ trong MuaNL; MuaNL thành private thì các máy đó phải cài tay.
- `keystore/muanl.jks` ở nhánh `main` của MuaNL đã từng public → coi như lộ, nên đổi khoá ký Android.
- `tests/test_windows.py` chạy bằng PowerShell; trong Git Bash bị trượt giả vì `find` của Unix che `find.exe`.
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
