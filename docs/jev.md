# Jev

Jev (`typesafe/jev-1.13`, ghim bản `typesafe/jev-1.13-20260917`) không viết chữ: nó chỉ trả lời câu
hỏi có kiểu (có/không, chọn một) kèm xác suất, qua Decisions API của OpenRouter. Khoảng 1 giây và vài
phần nghìn xu mỗi lần.

## roster dùng Jev ở đâu

| Việc | Gửi gì | Hỏi gì |
|---|---|---|
| **Xếp hạng card** (dev, tester) trước khi chạy | toàn bộ nội dung card | chọn junior/mid/senior/staff theo mô tả trong `staffing.choices`; hỏi 2 lần trong cùng lần gọi với thứ tự đảo, vì Jev nghiêng về phương án đứng đầu; khác nhau thì lấy hạng cao hơn |
| **Gate** (card dev vừa xong) | diff các file card đó sở hữu, cắt ở 60k ký tự | 9 câu có/không: `auth`, `infra`, `schema`, `money`, `deletion`, `facts`, `privacy`, `secrets`, `untrusted` (chạy chương trình ngoài trên dữ liệu người dùng, parse file họ upload); lấy xác suất cao nhất |
| **Chấm eval** (`roster eval`) | Result và Blockers của card review | mỗi lỗi cài sẵn một câu |

## Gate

- Từ 0.5 trở lên là review judgment; trong khoảng 0.35–0.65 cũng tính judgment.
- Gate chỉ nâng được mức review, không hạ dòng `review:` mà lead đã ghi.
- Card ghi lại `review`, `review_p` và `review_on` (rủi ro bật cao nhất).
- Project tự thêm hoặc bỏ câu hỏi trong `.roster.json`:

```json
"gate": {"questions": {"contract": "Does this change remove, rename, or change the type … ?", "facts": null}}
```

## Khi không có Jev, và dữ liệu gửi đi

- Không có `OPENROUTER_API_KEY`, hoặc project không cho `openrouter-decisions`: roster bỏ qua Jev.
  Card chạy ở ghế mặc định của vai, mức review theo dòng `review:` trong card.
- Jev trả lỗi (hết credit, endpoint từ chối): roster vẫn chạy, ghi `no Jev: <lỗi>` vào dòng staffing
  của card, và hạng, mức review đi theo luật như khi không có Jev. `roster doctor` hỏi Jev một câu thật
  (vài phần nghìn cent) nên báo `✗` ngay, không chỉ xem model có trong danh sách.
- Không gửi file ngoài `owns`, không gửi biến môi trường.
- Gate không lọc nội dung diff: file chứa secret mà card sửa sẽ đi cùng diff.

Hỏi trực tiếp: `git diff | roster ask jev "Does this diff touch authentication?"` (in `answer: yes 0.97`).
