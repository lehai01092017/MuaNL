# RULES – QuetCamera (quy ước làm việc, anh duyệt; agent tuân theo)

- (04/12/2026) Việc mới làm trên nhánh riêng; chỉ gộp vào `quet-camera` khi anh bảo rõ, vì push `quet-camera` là các máy công ty tự cập nhật exe.
- (04/12/2026) Ghi xuống thiết bị (cài đặt video, hình ảnh, giờ) luôn sao lưu cấu hình cũ trước và có nút khôi phục.
- (04/12/2026) Phần "Phân tích hệ thống" chỉ đọc; chỉ ghi khi anh bấm "Sửa cảnh báo" / "Đồng bộ giờ" và xác nhận.
- (04/12/2026) Hạn mức Claude ≥ 95% thì chạy bàn giao ngay; ngữ cảnh ~80% thì ghi HANDOVER rồi để nén và làm tiếp.
- (05/12/2026) Mỗi lần sửa chỉ chạy test + selftest của phần bị ảnh hưởng; chạy đủ khi build exe hoặc trước khi gộp `quet-camera`.
- (05/12/2026) Build exe thử ra thư mục `dist_*` mới khi anh đang mở exe cũ; không tự tắt phần mềm của anh.
- (05/12/2026) Tự kiểm tra không được tự bật webcam / camera của máy anh; chỉ bật khi đặt biến môi trường riêng.
- (25/12/2026) Kênh cập nhật công khai chỉ chứa exe, hướng dẫn và version.json; không đưa mã nguồn lên đó.
- (05/12/2026) Nguồn video OBS: làm VirtualCam, Webcam/USB, SRT và RTMP qua mediamtx trước; NDI để sau.
