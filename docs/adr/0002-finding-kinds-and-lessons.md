# 0002. Finding có loại; lỗi lặp lại qua nhiều run được gom thành bài học

- Trạng thái: Chấp nhận
- Ngày: 2026-11-26

## Bối cảnh

Muốn biết lỗi nào nên thành check (ADR-0001) thì phải biết lỗi nào lặp lại. Sổ sự kiện chỉ đếm số
P0/P1/P2; finding nằm rải trong card review của từng run. Lần đầu làm việc này phải cho hai agent đọc
tay khoảng 1.400 finding.

## Quyết định

- Reviewer và advisor ghi loại sau mức: `P1 [concurrency] path:line — …`, chọn trong danh sách đóng
  (`security`, `data`, `concurrency`, `query`, `contract`, `logic`, `errors`, `test`, `docs`, `style`,
  `scope`, `ops`, và `plan-order`, `plan-dod`, `plan-card`, `plan-spec` cho plan). Sổ ghi số finding theo
  loại.
- `roster lessons` đọc mọi card review của project cộng các lần phiên chính sửa tay; finding cũ chưa có
  loại thì đoán từ chữ. Loại có P0, P1 hay sửa tay ở từ hai run trở lên là một bài học, kèm ví dụ và cách
  thường chặn bằng code.
- `roster retro <run>` nhìn lại một run và nêu loại lỗi đã gặp ở run trước; phiên chính đề xuất check
  thay vì thêm luật.

## Hệ quả

- Danh sách loại là đóng để đếm được; loại lạ được đếm là `other`. Thêm loại phải sửa `events.LABELS`,
  hai file vai và bảng cách chặn trong `lessons`.
- Đoán loại từ chữ thô (từ khoá Anh và Việt): đủ để thấy xu hướng trên dữ liệu cũ, không đủ để quyết định
  từng finding; dữ liệu mới có loại do reviewer ghi.
