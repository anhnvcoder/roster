# Providers, profiles và model mới

- **Provider** là đường vào: một lần đăng nhập hoặc một key.
- **Profile** là cách xếp người cho mọi ghế qua một đường vào; profile cùng tên với provider của nó.

| Provider / profile | Đường vào | Ghi chú |
|---|---|---|
| `claude-sub` | đăng nhập gói Claude của `claude` | mặc định |
| `claude-api` | key Anthropic trả phí trong `ANTHROPIC_PAID_KEY` | chỉ khi anh bảo; không dùng `ANTHROPIC_API_KEY` vì `claude -p` sẽ ưu tiên nó thay gói |
| `codex-sub` | đăng nhập ChatGPT của `codex` | roster từ chối nếu codex đang đăng nhập bằng API key, vì sẽ tính tiền key đó |
| `company-claude`, `company-codex` | gateway công ty (gateway), key trong `GW_API_KEY` | chỉ khi anh bảo |
| `openrouter` | key OpenRouter, model rẻ chạy qua `pi` | `pi` không có sandbox |
| `openrouter-decisions` | cùng key OpenRouter, API decisions | chỉ dùng cho Jev |

Profile thêm: `fable` (như `claude-sub` nhưng lead dùng Fable), `ext` (dev dùng DeepSeek).

## Profile dự phòng

`"profile"` có thể là danh sách theo thứ tự ưu tiên, ví dụ `["claude-sub", "openrouter"]`:

- khi gói đầu không làm được, cùng vai và cùng ghế chạy ở profile sau, xếp theo cách của profile đó;
- profile dự phòng mà project không cho phép thì bị bỏ qua;
- `--profile` và `run.json` thay cả danh sách.

## Key

- Key không bao giờ ghi vào file: provider chỉ nêu tên biến môi trường (`key_env`), và chỉ tiến trình
  worker nhận giá trị.
- Với `claude-sub`, roster gỡ `ANTHROPIC_API_KEY/AUTH_TOKEN/BASE_URL` khỏi worker.

## Engine

| Engine | Chạy | Dùng với |
|---|---|---|
| `claude` | `claude -p` | `claude-sub`, hoặc provider có `api: anthropic` |
| `codex` | `codex exec` | provider có `api: openai` và `codex_provider` (`openai` có sẵn, hoặc khai trong `~/.codex/config.toml`) |
| `pi` | `pi -p` | provider có `pi_provider` |
| `http` | một lần gọi API | provider có `base_url` và `key_env`; chỉ cho `roster ask`, `run` chỉ in thử |

## Khi có model mới

Ví dụ Fable 5.5 hay Opus 6 ra mắt. Ghế chỉ tham chiếu alias (`fable`, `opus`), nên:

1. Sửa id trong `models` của các provider dùng nó (`claude-sub`, `claude-api`, `company-claude`), ví
   dụ `"fable": "claude-fable-5-5"`. Muốn giữ cả hai thì thêm alias mới (`"fable55": …`).
2. `roster doctor --live`: provider có phục vụ id đó không, gọi thử được không.
3. `roster eval <role> --model <alias>` so với model đang ngồi ghế; `roster eval gate` nếu đổi Jev.
4. Đọc hướng dẫn của hãng rồi quyết định ghế. Ví dụ Fable mới mạnh hơn hẳn Opus thì có thể dời
   `staff` hoặc `lead` sang Fable; xem lại `model_guards` nếu bộ lọc của model mới thay đổi.
5. Commit; `roster doctor` in lại bảng ghế.

Model đang ghim id cụ thể (`claude-opus-5-5`, `gpt-6.1-sol`, …) chứ không dùng tên tự cập nhật, để
model không đổi ngầm và kết quả eval còn so sánh được.
