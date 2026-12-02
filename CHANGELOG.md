# CHANGELOG – QuetCamera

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
