# 0003. Mỗi run có thể có trần chi phí và giờ worker

- Trạng thái: Chấp nhận
- Ngày: 2026-11-26

## Bối cảnh

Một số run tiêu nhiều hơn dự kiến mà không ai dừng lại hỏi: svp `stage7-aws` qua 10 vòng critique,
`gitops-split` 19 lượt critique. Trần số vòng sửa (2) chặn từng card, không chặn cả run.

## Quyết định

`run.json` có thể khai `budget: {"usd": N, "hours": H}`. Trước mỗi lượt worker của run, roster cộng
chi phí và giờ của run trong sổ sự kiện; đã tới trần thì từ chối và bảo phiên chính hỏi người dùng:
nâng trần hay dừng run.

## Hệ quả

- Lượt không có giá (Codex trên gói thuê bao) chỉ cộng vào giờ; muốn tính tiền thì khai `prices` trong
  `roster.json`.
- Không khai `budget` thì không có trần, như trước.
