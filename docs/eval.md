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
  review bắt được gì theo loại, gate p so với kết quả review, card dev/tester theo ghế đầu tiên (mỗi
  profile) và bao nhiêu phải quay lại sửa, số lần roster báo và phiên chính tự sửa.
- Lượt `blocked` ghi lý do (`why`, dòng STATUS của worker); `roster stats` gom theo loại (chờ việc
  ngoài, câu hỏi, quyền truy cập, môi trường, phụ thuộc card khác) để biết nên sửa prompt lead hay
  bổ sung tài nguyên. Chi phí ước lượng từ token: `prices` ([cấu hình](config.md)).
- `roster lessons` và `roster retro <run>` đọc finding của các card review (theo loại) cộng lần phiên
  chính sửa tay, để biết lỗi nào lặp lại và nên thành check ([review](review.md#loại-finding-và-roster-lessons)).
- `roster stats --by run` / `--by week` (cùng `--project`, `--since`): mỗi run hay mỗi tuần một dòng: số card,
  lượt chạy, giờ, chi phí, % quota agy, và tỉ lệ card được approve ngay review đầu (thước đo chất lượng lần làm đầu).
- agy không cho chi phí: roster đọc `agy usage` trước và sau mỗi lượt agy, ghi % cửa sổ 5 giờ và tuần đã
  tốn (`quota` trong sổ, cuối dòng kết quả `agy 5h −3% week −1%`). Quota là của tài khoản: lượt nào có
  agy khác chạy cùng lúc (card khác, phiên agy của bạn) bị đánh `(shared)`, con số là cận trên; cửa sổ
  hồi giữa chừng thì không ghi. `roster stats` có bảng "agy quota" theo vai và ghế: trung bình chỉ tính
  lượt chạy một mình.
- Claude (gói `claude-sub`) cũng vậy, không gọi thêm gì: roster đọc `rate_limit_event` mà chính Claude Code in
  trong stream-json của worker (cửa sổ `five_hour`, `seven_day`: % đã dùng và giờ hồi), lấy lần đầu và lần
  cuối của lượt. Lần đầu đến sau câu trả lời đầu nên phần đó không tính; Claude Code chỉ nêu cửa sổ nó
  thấy đáng nêu (thường chỉ `seven_day`), và phiên chính cùng gói nên lượt Claude hầu như luôn `(shared)`.
  Hết quota thì Blockers ghi giờ cửa sổ hồi (`claude left: week 0% full at Thu 10/12 15:00`).
- Codex (gói ChatGPT) không in hạn mức trong `--json`, nhưng ghi vào file session của chính nó
  (`$CODEX_HOME/sessions/**/rollout-*-<thread>.jsonl`, sự kiện `token_count`): roster đọc file đó sau lượt
  chạy, nhận cửa sổ theo `window_minutes` (300 là 5h, 10080 là tuần; gói chỉ có hạn tuần thì chỉ có cột tuần,
  gói không giới hạn thì không có gì), ghi `quota` và giờ hồi như Claude.
- So cách mô tả ghế: profile nào có `staffing.choices` riêng thì Jev đọc mô
  tả đó. `roster eval staffing --profile <p>` chấm nó trên các card có nhãn; chạy thật bằng `run.json`
  = profile đó rồi so cột "needed a fix round" với `claude-sub` trong `roster stats`. Đo bằng số card
  phải sửa sau review, không bằng tỉ lệ `done` (worker báo xong chưa phải là đúng).
- `roster stats --import`: thêm lịch sử có từ trước sổ, đọc từ log và card của dự án đang đứng (verdict
  review chỉ biết được 2 vòng gần nhất).
