# Để sau (ngoài phạm vi v1)

- Chạy song song nhiều card / ready-queue theo dependency.
- http-worker cho `roster run`: roster nhét card + Read first vào prompt rồi tự ghi kết quả vào card.
- Gate tự động bằng Jev trong `run`/lead: "diff này có đụng auth/infra/DB không → cần reviewer judgment".
- Giới hạn ngân sách mỗi lần chạy (`claude --max-budget-usd`, tương đương cho các engine khác).
- Mỗi card chạy trong một git worktree riêng.
- Dashboard / board trạng thái.
- Codex: dùng env `OPENAI_BASE_URL` (cách Paseo làm) thay cho `model_providers` trong config.toml.
- Case eval lead khó hơn (cả fable và opus đều 9/9 ở case hiện tại — chạm trần) và chạy `--trials 3`.
