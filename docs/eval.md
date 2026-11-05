# Eval và thống kê

## Eval

- `evals/<role>/<case>/`: repo `seed/`, `card.md` và `grade.py` mà worker không thấy.
  - Mỗi lượt chạy trên bản sao mới của seed, qua đúng runner như `run`, không dự phòng, nên điểm thuộc
    về model được gọi.
  - So sánh: `roster eval reviewer --model fable --trials 3` rồi `--model opus`.
- `evals/gate/` và `evals/staffing/`: diff và card có nhãn để đo Jev. Project thêm ca thật của mình
  bằng `roster label` (lưu card như lúc chưa làm, vào `.roster/evals/` của project).
- Ca có `judge.json` được Jev chấm theo từng lỗi cài sẵn; `roster eval judge` đo chính Jev.
- Kết quả lưu ở `evals/<…>/results/<ngày>-<model>.json`. Lượt eval không ghi vào sổ sự kiện.

## Sổ sự kiện và `roster stats`

- Mỗi lần chạy card, review, critique, final review, mỗi kết quả gate, mỗi `accept`/`fixed`/`done` được ghi một
  dòng JSON vào `~/.local/state/roster/events.jsonl`, chung cho mọi dự án trên máy. Sổ còn lại khi
  `.roster/` của dự án mất.
- `roster stats [--project <root>] [--since YYYY-MM-DD]`: giờ và chi phí theo dự án, theo vai và ghế,
  review bắt được gì theo loại, gate p so với kết quả review, số lần roster báo và phiên chính tự sửa.
- `roster stats --import`: thêm lịch sử có từ trước sổ, đọc từ log và card của dự án đang đứng (verdict
  review chỉ biết được 2 vòng gần nhất).
