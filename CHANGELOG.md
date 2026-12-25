# CHANGELOG – QuetCamera

## v2.6.2 – 25/12/2026 (bản build 1.x trên GitHub)
- App luôn mở phóng to toàn màn hình, trên màn hình dùng lần trước. Sửa lỗi cửa sổ mở lệch ra ngoài màn hình.

## v2.6.1 – 25/12/2026 (bản build 1.x trên GitHub)
- Đổi nơi nhận bản cập nhật sang kênh riêng của QuetCamera. Cần cập nhật lên bản này để tiếp tục nhận các bản sau.

## v2.6 – 22/12/2026 (bản build 1.x trên GitHub)
- **Live View – mở nhiều bố cục cùng lúc**: chọn bố cục khác thì mở ra cửa sổ riêng, bố cục đang mở không bị đóng.
  Nút "Đang mở (n)" để mở / đóng / đưa vào tab từng bố cục; mỗi cửa sổ có "💾 Cập nhật" riêng, nhớ màn hình + vị trí;
  mở lại app tự khôi phục mọi bố cục đang mở. Tắt được để quay về cách cũ (chọn là thay bố cục trong tab).

## v2.5 – 05/12/2026 (bản build 1.x trên GitHub)
- **Live View – nguồn Video (file) và Màn hình máy tính**: quay 1 màn hình làm nguồn phát; chọn âm thanh (âm thanh
  Windows qua Stereo Mix hoặc sound card), video file lấy tiếng trong file; nghe tiếng 1 nguồn mỗi lúc + vạch mức âm.
  Màn hình đang làm nguồn phát: cửa sổ Live View không vào được (tách cửa sổ, F11, trải màn hình, kéo vào đều bị chặn).
- Nhãn góc trái trên mỗi ô: nguồn (OBS / webcam / video / màn hình) hiện "Nguồn N: Tên của nguồn"; camera hiện IP
  như cũ (kèm main/sub). Tên dài tự cắt "…" cho vừa ô (cả nhãn tình trạng góc phải dưới).
- Thêm nguồn Video: mở thử file trước khi thêm, báo rõ lỗi – file OneDrive chỉ nằm trên mây (chưa tải về máy),
  file không có hình, file hỏng / không giải mã được.
- Thanh tình trạng máy chuyển xuống dưới cùng tab Live view, gọn trên 1 dòng: CPU, RAM, App (CPU/RAM của QuetCamera),
  **GPU %**, **Mạng ↓↑** (bộ đếm hiệu năng Windows – PDH), ổ đĩa %, số luồng + tổng tốc độ, cảnh báo luồng.
  Bỏ dòng mô tả "Cuộn chuột…" ở dưới lưới.
- Góc phải dưới mỗi ô luôn hiện tình trạng kết nối + tốc độ luồng: "● Đang phát · 2,35 Mbps · 15 fps" (xanh),
  "● Đang kết nối…" / "● Không có hình mới N s" (vàng), "● Mất kết nối (lần N)" (đỏ).
- Nguồn Video chọn được nhiều loại file: mp4, m4v, mkv, avi, mov, ts, m2ts, mts, flv, wmv, asf, webm, mpg, mpeg, vob,
  3gp, ogv, mxf, dv, luồng thô H.264 / H.265, gif.

## v2.4 – 05/12/2026 (bản build 1.x trên GitHub)
- **Video Wall nhiều bố cục hơn**: 29 mẫu – mẫu lớn (1 lớn + 16, 1 lớn giữa + 32, 1 lớn giữa + 20, 2 lớn + 16, 4 lớn + 20,
  3 lớn + 18), thêm PIP 3–4 ô, mọi bố cục lưới (tới 8×8 = 64 ô); lưới tuỳ chọn cột × hàng (tối đa 8×8).
  Ô lớn trong Wall tự dùng luồng chính, ô nhỏ luồng phụ. Sửa: thanh sức khoẻ hiện đúng tên camera có cảnh báo.

## v2.3 – 05/12/2026 (bản build 1.x trên GitHub)
- **Nạp IP từ Excel**: nút "Nạp IP từ Excel…" dưới ô Dải IP (tab Quét + tab Ping). Đọc .xlsx/.xlsm không cần thư viện
  ngoài, .csv/.txt; cột "IP" + cột "Dải"/"Nhóm"/"Khu vực" thành tên dải; IP liên tiếp gộp thành dải; file app xuất
  chỉ lấy sheet có cột IP (không nạp nhầm cả dải từ sheet thống kê). Selftest bước 22.
- Sửa test giao diện chập chờn: đóng cửa sổ tách bỏ biến Tk ngay trên luồng chính (trước đây có lúc bị dọn trên
  luồng zoom quang -> "main thread is not in main loop").

- **Phân tích hệ thống** (tab Quét, `qc_analyze.py`, chỉ đọc): ONVIF, lệch giờ, từng luồng, snapshot, khác firmware;
  đầu ghi Hikvision ISAPI / Dahua CGI đọc ổ cứng + trạng thái ghi từng kênh (`qc_nvr.py`). Xuất Excel.
- **Tab Đường truyền & Lưu trữ** (`qc_storage.py`, `qc_tabs_more.py`): Mbps, GB/ngày, TB/tháng, số ổ theo RAID 0/1/5/6/10,
  ngày lưu thực tế, khuyến nghị switch; lấy nhóm từ cài đặt thật của camera đã quét.
- **Hình ảnh & Focus**: "Phục hồi bản gốc (trước lần chỉnh đầu)" + "Chọn bản sao lưu…".
- **Live view**: chuột phải ô -> "Điều khiển PTZ…" (cửa sổ nổi, phím mũi tên, preset).
- **Cài đặt video** (thẻ trong tab Xem & điều khiển): ONVIF Media2 (H.265) / Media1, giới hạn theo Options của camera,
  nút Khuyến nghị, áp dụng nhiều camera, sao lưu + khôi phục. Camera giả hỗ trợ Media2 + API đầu ghi.
- **Áp dụng cài đặt video cho camera khác**: hộp tick theo loại (hãng + model), tick từng camera / tất cả; giữ thông báo
  kết quả "x/y camera OK".
- **Sửa cảnh báo** (cửa sổ Phân tích): danh sách Hiện tại -> Sẽ đổi thành (giờ, luồng video), tick chọn, sửa có sao lưu,
  liệt kê riêng cảnh báo phải xử lý tay. **Đồng bộ giờ**: theo máy tính / thiết bị (mặc định đầu ghi) / máy chủ NTP,
  sửa cả múi giờ; thêm kiểm tra "Múi giờ" trong phân tích (`qc_fix.py`, `CheckTree`, `TimeSourceFrame`).
- **Tab Đường truyền & Lưu trữ**: bấm 1 lần vào ô để sửa thông số nhóm ngay trong bảng (ô sửa đúng khung ô, danh sách giá trị tự mở; Enter/Esc, kiểm tra số);
  khung "Sửa nhóm" luôn hiện kể cả cửa sổ thấp. Selftest bước 32–33.
- **Tab "Ping và Tìm kiếm"** (đổi tên từ Ping dải IP): thẻ mới **Bắt & lọc gói tin** (`qc_capture.py`, `qc_tabs_capture.py`):
  Npcap (wpcap.dll qua ctypes) bắt toàn bộ gói; không có Npcap -> Nghe + Dò (SADP, ONVIF WS-Discovery, SSDP, mDNS, Dahua);
  giải mã ARP/DHCP/SADP/WS-Discovery/SSDP/mDNS/NetBIOS/LLDP/TCP/ICMP; lọc kiểu Wireshark (ip/mac/port/giao thức,
  and/or/not, ngoặc, CIDR, tiền tố MAC); danh sách thiết bị theo MAC; mở .pcap/.pcapng, lưu .pcap, xuất Excel.
  35 test (`tests/test_capture.py`), selftest bước 34.
- **Live view – Video Wall**: ô đặt tự do theo tỉ lệ, kéo di chuyển / kéo cạnh-góc đổi cỡ, PIP chồng lớp (z-order),
  dính cạnh ô khác + mép khung (đường dóng) và bắt dính lưới, 8 mẫu, thêm / nhân đôi / xoá / lên trên / xuống dưới,
  luồng chính/phụ theo cỡ ô, lưu trong bố cục + cửa sổ tách / F11. Selftest bước 35, 6 test mới.
- **Live view**: ô thả xuống chọn lưới (thay nút 1·4·8…, cả cửa sổ tách); chọn nhiều camera (Ctrl/Shift) đưa vào ô trống;
  **ô giữ chỗ (để chờ)** – bỏ qua khi thêm camera, có IP chờ thì tự điền khi camera có trong danh sách, lưu cùng bố cục;
  **Cập nhật bố cục** đang mở (nút đổi thành "💾 Cập nhật", có thông báo, hỏi khi ghi đè tên khác).
  Video Wall: ô đang chọn nổi lên trên khi sửa, bấm nhả lên PIP bị che để chọn, ẩn chữ của ô bị che. Selftest bước 36–37.
- **Nguồn video OBS / Webcam / URL** (`qc_sources.py`): Webcam / USB / OBS Virtual Camera (DirectShow qua PyAV, liệt kê
  theo tên), OBS qua mediamtx (đẩy SRT / RTMP, app đọc RTSP / RTMP, hiện sẵn cấu hình OBS), URL trực tiếp; thử kết nối;
  vào danh sách camera dùng chung -> Live view / Video Wall; không lẫn vào tab ONVIF. Đọc RTMP bỏ `nobuffer` (lỗi I/O).
  Thử thật: webcam USB 640x480; RTMP qua máy chủ giả. Selftest 38–39 (webcam thật chỉ khi QC_SELFTEST_WEBCAM=1).
- **Bố cục lưới phổ biến**: 2, 3 (1 lớn + 2), 6 (1 lớn + 5), 9, 10 (2 lớn + 8), 12, 13 (1 lớn giữa + 12), 20, 25, 36
  (cùng 1/4/8/16/32/64) – `GRID_SPECS` chung một cách tính; ô lớn dùng luồng chính; lưới tự tăng 4 -> 9 -> 16 -> 25 -> 36 -> 64.
  Selftest bước 40.
- **Live view – Thông tin camera + Sức khoẻ máy**: nút bật/tắt lớp thông tin từng ô (chuẩn nén, độ phân giải, fps,
  tốc độ truyền, cảnh báo mất kết nối / không có hình / kết nối lại / fps thấp, viền đỏ); thanh sức khoẻ CPU, RAM, app,
  ổ đĩa, tổng luồng + tốc độ (`qc_health.py`, Windows API qua ctypes, không cần psutil). Selftest 41–42.
- Selftest chạy riêng vài bước: biến `QC_SELFTEST_ONLY=tu1,tu2` (bước 01 luôn chạy).
- `scripts/quy-tac-claude/`: quy tắc Claude Code chung (bàn giao khi hạn mức 95%, nén ngữ cảnh 80%) + script cài cho máy khác.
- Selftest bước 23–31; camera giả khởi động nhanh (bỏ getfqdn ~4,5 s/lần).

## v2.2 – 04/12/2026
- **Hãng thiết bị theo MAC**: dữ liệu IEEE MA-L/MA-M/MA-S (54.649 tiền tố, ngày 2026-12-04) trong `data/oui_db.txt.gz`
  (`tools/build_oui.py`, dự phòng Wireshark manuf), tra khớp tiền tố dài nhất (10.000 MAC ≈ 0,02 s);
  MAC ngẫu nhiên/quản trị cục bộ, multicast, không hợp lệ được nhận ra riêng.
- **Tên hãng gọn + nhóm** (`qc_brands.py`, 87 hãng, regex theo tên tổ chức – mỗi regex đã kiểm khớp dữ liệu IEEE).
  Không có trong IEEE: Pelco, Xiongmai, Aruba (đăng ký dưới HPE), QEMU/KVM (MAC quản trị cục bộ); Imou = Huacheng Network.
- **Đoán loại thiết bị** + độ tin cậy + căn cứ (ONVIF, hãng, cổng mở); ONVIF ≠ hãng MAC thì ghi cả hai (OEM).
  Dò cổng tuỳ chọn ở tab Ping (mặc định tắt, chỉ mở/đóng TCP).
- **Dán bảng ARP/MAC từ switch** (Cisco, Hirschmann, DrayTek, `arp -a`, CSV) điền MAC cho IP khác VLAN; cột "Nguồn MAC".
- Cột Hãng (MAC)/Loại/Tin cậy/Căn cứ/Nguồn MAC ở tab Quét + Ping, lọc theo Hãng và Loại, chuột phải Sao chép/Tra hãng MAC,
  menu Trợ giúp (Tra hãng MAC, Cập nhật dữ liệu hãng MAC), Excel tổng hợp thêm sheet `Theo_hang`, `--mac-lookup`.
- Đối chiếu dữ liệu dự án (34 MAC): 33/34 đúng nhóm hoặc hợp lý (lệch: card mạng TP-Link gắn trên PC).

## v2.1 (1.14) – 03/12/2026
- **Live view viết lại**: tách cửa sổ giữ đúng bố cục (số ô, camera, luồng, zoom); menu "Sang màn hình ▸",
  "Trải ra tất cả màn hình"; cửa sổ mới tự đặt sang màn hình chưa có Live view; kéo camera vào ô ở mọi màn hình.
- **F11/Esc**: bỏ `bind_all`; F11 ở cửa sổ tách chỉ bật/tắt chính nó; F11 ở tab mở cửa sổ toàn màn hình đúng lưới +
  tên bố cục, F11 lần 2/Esc đóng. Tiêu đề mọi cửa sổ: `Live view – <tên bố cục>[*] – Màn hình N – K ô`.
- **Toàn màn hình đúng màn hình**: `MonitorFromWindow` + `overrideredirect(True)` + geometry = đúng `rcMonitor`
  (cách 1 trong hướng dẫn; qua được test L4 trên máy 2 màn hình, GetWindowRect = rcMonitor). Toạ độ âm viết `+-57`
  (Tk hiểu `-57` là cách mép dưới – lỗi này làm cửa sổ lệch khi màn hình phụ nằm trên/trái màn hình chính).
- **Bố cục nhiều màn hình**: lưu tên màn hình + vị trí tương đối (đổi độ phân giải vẫn đúng); màn hình mất -> về màn hình chính.
- **Zoom chuột**: zoom số ×1–×20 quanh con trỏ, kéo để di chuyển, phím 0 bỏ zoom; 1×1: zoom quang trước (ONVIF PTZ
  kể cả camera chỉ có zoom, CGI Dahua/Vivotek dự phòng), hết tele tự sang zoom số; Stop sau 300 ms, Auto Focus sau 500 ms;
  trả ống kính về vị trí ban đầu khi thoát (AbsoluteMove, không có thì zoom ngược đúng thời gian, có cảnh báo).
  Thử thật 03/12: HED2PER3 (C1–C4) không có dịch vụ PTZ, CGI `devVideoInput.cgi?action=getCaps` trả 404 -> không zoom quang qua CGI;
  FD9383-HV (C5–C7) `getparam.cgi?capability_image_c0_remotefocus` = '0' (ống kính cố định) -> chỉ zoom số.
  Camera PTZ Avonic không kết nối được từ máy thử -> zoom quang mới kiểm trên camera giả (PTZ chỉ-zoom, có/không báo vị trí).
- **Nhiều dải IP**: ô nhiều dòng, `# tên dải`, đếm sống + báo lỗi theo dòng, dải đã lưu có ô tick (dùng chung 2 tab,
  chuyển từ lịch sử cũ), cột "Dải" + lọc theo dải; "📊 Xuất Excel tổng hợp" 5 sheet (Tong_hop, Camera_ONVIF, Ping_IP,
  Theo_dai, Thong_tin) – không ghi mật khẩu; `write_xlsx_multi` không cần thư viện.
- **Tự cập nhật mở lại được app**: trước đây sau khi thay file, app mới thoát ngay vì thừa hưởng biến `_PYI_*`/`_MEIPASS*`
  của exe cũ. Nay xoá các biến đó, đợi cả tiến trình mẹ, chạy .bat tách khỏi job. (Bản 1.10–1.13 vẫn dùng .bat cũ nên lần
  cập nhật từ các bản đó lên vẫn phải tự mở lại app một lần; từ bản này trở đi tự mở lại.)
- Dòng lệnh: `--range-file`, `--ping` + `--range` ra Excel tổng hợp, `--update-check` (mã 10 = có bản mới), `--update-apply`.

## v2 (1.8 trở đi) – 02/12/2026
- Tab **Hình ảnh & Focus**: chọn từng camera / chọn tất cả, đọc thông số theo dải `GetOptions` của từng camera,
  ghi song song tối đa 8 camera (chỉ trường được tick), **Auto Focus hàng loạt** (ONVIF, CGI Honeywell/Dahua, CGI Vivotek),
  Focus/Zoom giữ–nhả, sao lưu cấu hình trước mọi lần ghi + **Khôi phục**, xuất Excel, ảnh chụp camera đang chọn.
- Tab **Xem & điều khiển**: luồng chính, PTZ 8 hướng + Home + Zoom + tốc độ, phím mũi tên, preset (gọi / lưu mới),
  **mắt cá** dewarp 1O / 1P / 2P / 4R / 1O3R, kiểu lắp trần/tường/bàn, tự dò vòng tròn ảnh, kéo/cuộn chuột đổi hướng nhìn.
- Tab **Live view**: lưới 1/4/8/16/32/64, kéo–thả camera, luồng phụ tự động từ 9 ô, tự kết nối lại,
  **tách cửa sổ nhiều màn hình**, F11 toàn màn hình, **lưu/nạp bố cục** (tự khôi phục khi mở, màn hình mất -> về màn hình chính).
- Danh sách camera dùng chung (lấy từ tab Quét hoặc thêm tay), lưu trong thiết lập, mật khẩu mã hoá DPAPI.
- Tách mã thành module `qc_*.py`; camera ONVIF giả + pytest; `--selftest` chụp ảnh giao diện; CI chạy pytest + selftest + thử exe.
- Đọc luồng bằng **PyAV** (mở nhiều camera song song; OpenCV chỉ dự phòng vì khoá mở tuần tự: 7 camera ~17 s -> ~1,2 s).
- Thử camera thật (L4): HTTPS tự ký khi gọi CGI, tốc độ Focus theo dải MoveOptions của camera (vd −100..100),
  Auto Focus khi camera đang AUTO (MANUAL -> AUTO), RTSP mặc định của hãng khi camera không trả profile.
- Exe ~85 MB (OpenCV + PyAV; bỏ FFmpeg đi kèm OpenCV qua QuetCamera.spec để dưới giới hạn 100 MB/file của GitHub).

## v1 (1.1 – 1.7)
- Quét ONVIF (IP, MAC, hãng, model, firmware, serial), nhiều tài khoản, ping dải IP / ping liên tục, sắp xếp nhiều cột,
  xuất Excel, tự cập nhật.
