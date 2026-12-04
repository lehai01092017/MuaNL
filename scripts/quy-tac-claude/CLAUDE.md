# Quy tắc chung (mọi dự án)

## 1. Bàn giao khi sắp hết hạn mức
- Trong việc dài, kiểm tra hạn mức giữa các bước bằng `mcp__ccd_session_mgmt__get_usage` (giới hạn 5 giờ và theo tuần).
- Từ 90%: commit sớm phần đã chạy được (trên nhánh đang làm, add từng file).
- Từ 95%: chạy bàn giao dự án ngay (skill `ban-giao`):
  - ghi `HANDOVER.md` gồm việc đã xong, việc đang dở và các bước còn lại;
  - cập nhật CHANGELOG;
  - commit và push nhánh đang làm.
  - Không tự gộp vào nhánh phát hành/main nếu dự án đòi duyệt.
  - Xong thì báo anh.

## 2. Ngữ cảnh đạt 80%: ghi dự án ra file → nén → chạy tiếp
- Theo dõi phần `context.percentUsed` của `get_usage`.
- Khi ngữ cảnh đạt khoảng 75–80%, ghi trạng thái dự án ra `HANDOVER.md`:
  - việc đang làm, file đã sửa;
  - lệnh test, bước còn lại;
  - quyết định của anh.
- Sau đó để Claude Code nén ngữ cảnh. Biến `CLAUDE_AUTOCOMPACT_PCT_OVERRIDE=80` trong `~/.claude/settings.json` làm việc nén tự chạy ở 80%.
- Sau khi nén, đọc lại `HANDOVER.md` rồi làm tiếp đúng việc đang dở, không hỏi lại anh.
