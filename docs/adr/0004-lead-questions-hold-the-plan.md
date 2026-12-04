# 0004. Câu hỏi của lead chưa được trả lời thì giữ mọi card của plan

- Trạng thái: Chấp nhận
- Ngày: 2026-12-04

## Bối cảnh

Lead vẫn được dặn "mập mờ làm đổi thứ sẽ làm ra là blocker, không phải giả định", nhưng 11 card lead
của các run trước đều kết thúc `done` với 5–26 dòng câu hỏi hay `Assumed:` trong Blockers. Câu trả lời
tới sau khi card dev đã viết xong, có run trả lời rải hai ngày và một lần thay mọi câu trả lời trước;
vòng critique đầu của cả 4 run đọc kỹ đều `revise`. Không có code nào giữ card dev lại trong lúc câu
hỏi còn mở: chỉ có lời dặn trong `session.md`.

## Quyết định

- Lead ghi mỗi quyết định của người dùng thành một dòng `- Q<n>: … — recommended: …` trong
  Blockers / Questions, hỏi theo từng lớp (câu hỏi phụ thuộc câu đang mở để lượt sau). Đáp án làm đổi
  bộ card hay `owns` thì chưa viết card dev, dừng `blocked`; còn lại viết card theo đề xuất và câu hỏi
  nêu các card nó chạm.
- Phiên chính hỏi người dùng từng vòng trước critique và ghi `- A<n>: …`.
- `roster run` từ chối card dev và tester của run khi một `Q<n>` chưa có `A<n>`. `--skip-plan-review`
  không gỡ được: lối ra là ghi `A<n>` ("theo đề xuất").

## Hệ quả

- Plan có quyết định mở tốn thêm một lượt lead khi đáp án làm đổi bộ card; đổi lại card dev được viết
  sau khi quyết định đã chốt, ít phải viết lại và ít vòng critique `revise` vì mập mờ.
- Gate chỉ kiểm hình thức (Q nào cũng có A), không kiểm câu trả lời đúng hay sai.
- Dòng `Assumed:` không bị giữ: lead vẫn chịu luật "giả định làm đổi thứ sẽ làm ra là một câu hỏi".
- Câu hỏi kiểu tự do của các run cũ ("Q1 (card 70, …)") không khớp dạng `Q<n>:` nên run đang dở không bị
  chặn.
- Critique (`roster review <lead>`) không bị code chặn; thứ tự trả lời trước critique nằm ở `session.md`.
