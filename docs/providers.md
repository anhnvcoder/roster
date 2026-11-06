# Providers, profiles và model mới

- **Provider** là đường vào: một lần đăng nhập hoặc một key.
- **Profile** là cách xếp người cho mọi ghế qua một đường vào; profile cùng tên với provider của nó.

| Provider / profile | Đường vào | Ghi chú |
|---|---|---|
| `claude-sub` | đăng nhập gói Claude của `claude` | mặc định |
| `claude-api` | key Anthropic trả phí trong `ANTHROPIC_PAID_KEY` | chỉ khi bạn bảo; không dùng `ANTHROPIC_API_KEY` vì `claude -p` sẽ ưu tiên nó thay gói |
| `codex-sub` | đăng nhập ChatGPT của `codex` | roster từ chối nếu codex đang đăng nhập bằng API key, vì sẽ tính tiền key đó |
| `openrouter` | key OpenRouter, model rẻ chạy qua `pi` | `pi` không có sandbox |
| `openrouter-decisions` | cùng key OpenRouter, API decisions | chỉ dùng cho Jev |
| `agy` (profile `agy`) | Antigravity CLI (`agy -p`), login của bạn | engine `agy`: roster tự chạy, không cần dán. Profile `agy`: lead, advisor, review judgment/plan/security/final là Argon high; dev/tester không hạng và review pattern là Flash high; hạng junior Flash medium, mid Flash high, senior, staff và expert Argon high (agy không có xhigh); dự phòng Argon ↔ Flash. Không dùng Opus/Sonnet trong agy: quota Claude của gói agy hết sau vài phút chạy agent (hai card Opus song song hết trong ~75 giây); cần Claude thì chạy qua `claude-sub`. Model `argon` (Gemini 4 Argon), `flash` (Gemini 3.8 Flash); effort chỉ low/medium/high (xhigh/max chạy high). Không có chi phí trong output, chỉ token. agy đọc `AGENTS.md` (không đọc `CLAUDE.md`, roster nhắc trong prompt) và hook `~/.gemini/config/hooks.json` (gói `gemini` của dotfiles: 3 guard của Claude). `sandbox` bật thì thêm `--sandbox` (chỉ hạn chế terminal) |
| `agy` / `agy-manual` | agent của bạn (Antigravity), **bạn tự chạy** | engine `manual`: roster không gọi model nào. Nó in câu để dán vào agent ("đọc file prompt này, card này"), chờ card ghi `done`/`blocked` rồi vẫn kiểm `owns`, HEAD và ghi sổ như mọi worker. Dùng cho agent mà điều khoản không cho harness điều khiển |

Profile thêm: `fable` (như `claude-sub` nhưng lead dùng Fable), `ext` (dev dùng DeepSeek).

## Config riêng của máy

Provider chỉ máy bạn dùng (một gateway của công ty, một key riêng) không nên nằm trong `roster.json`
của repo. Khai nó trong `~/.config/roster/roster.json` (hoặc `$XDG_CONFIG_HOME/roster/roster.json`):
roster trộn file này ngay sau `roster.json`, trước `.roster.json` của project. Ví dụ một gateway có
cả Claude lẫn codex:

```json
{
  "providers": {
    "gw-claude": {"api": "anthropic", "base_url": "https://gateway.example.com/claude",
                  "key_env": "GW_API_KEY", "models": {"opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5-5"}},
    "gw-codex": {"api": "openai", "base_url": "https://gateway.example.com/codex/v1",
                 "key_env": "GW_API_KEY", "codex_provider": "gw", "models": {"sol": "gpt-6.1-sol"}}
  },
  "profiles": {
    "gw-claude": {"extends": "claude-sub", "judgment": {"provider": "gw-claude"}, "pattern": {"provider": "gw-claude"}}
  }
}
```

Project nào được dùng thì thêm `gw-claude` vào `allow_providers` của nó.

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

1. Sửa id trong `models` của các provider dùng nó (`claude-sub`, `claude-api`, và provider riêng của máy nếu có), ví
   dụ `"fable": "claude-fable-5-5"`. Muốn giữ cả hai thì thêm alias mới (`"fable55": …`).
2. `roster doctor --live`: provider có phục vụ id đó không, gọi thử được không.
3. `roster eval <role> --model <alias>` so với model đang ngồi ghế; `roster eval gate` nếu đổi Jev.
4. Đọc hướng dẫn của hãng rồi quyết định ghế. Ví dụ Fable mới mạnh hơn hẳn Opus thì có thể dời
   `staff` hoặc `lead` sang Fable; xem lại `model_guards` nếu bộ lọc của model mới thay đổi.
5. Commit; `roster doctor` in lại bảng ghế.

Model đang ghim id cụ thể (`claude-opus-5-5`, `gpt-6.1-sol`, …) chứ không dùng tên tự cập nhật, để
model không đổi ngầm và kết quả eval còn so sánh được.
