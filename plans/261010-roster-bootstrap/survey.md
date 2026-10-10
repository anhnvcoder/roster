# Khảo sát (2026-10-10)

Mọi lệnh dưới đây chỉ đọc. Giá trị key/token không được in ra; chỗ nào cần biết thì chỉ so khớp.

## CLI

| CLI | Version | Đường dẫn |
|---|---|---|
| claude | 2.1.296 | `~/.local/bin/claude` |
| codex | codex-cli 0.160.0 | nvm node v24.12.0 |
| pi | 1.0.2 (`@earendil-works/pi-coding-agent`) | nvm node v24.12.0 |
| python3 | 3.14.8 (có `tomllib`) | `/opt/homebrew/bin/python3` |

`which roster` → không có, tên dùng được. `~/.local/bin` có trong PATH.

### claude (`claude --help`)
- `-p/--print`: non-interactive. `--output-format text|json|stream-json`; với `-p`, stream-json cần thêm `--verbose`.
- `--model <alias|id>`: alias gồm `fable`, `opus`, `sonnet`. `--effort low|medium|high|xhigh|max`.
- `--permission-mode acceptEdits|auto|bypassPermissions|manual|dontAsk|plan`.
- `--append-system-prompt <text>`. Có thêm `--append-system-prompt-file` và `--system-prompt-file`
  (ẩn trong help nhưng có trong docs cli-reference).
- `--agent <name>`, `--agents <json|file>`, `--tools`, `--allowedTools`, `--disallowedTools`.
- `--no-session-persistence`, `--max-budget-usd` (chỉ với `-p`).
- `claude auth status [--json|--text]`: trường `authMethod` ∈ none, claude.ai, oauth_token, api_key,
  api_key_helper, third_party.

Docs (do claude-code-guide tra, có trích dẫn):
- Frontmatter của subagent: `model` (alias, ID đầy đủ hoặc `inherit`), `effort`, `tools`,
  `disallowedTools`, `permissionMode`.
- Ở `-p`, `ANTHROPIC_API_KEY` **luôn được dùng nếu có**, kể cả khi đã login OAuth. `ANTHROPIC_AUTH_TOKEN`
  còn đứng trên nó nữa.
- Gateway: `ANTHROPIC_BASE_URL` + `ANTHROPIC_AUTH_TOKEN` (gửi `Authorization: Bearer`), hoặc
  `ANTHROPIC_API_KEY` (gửi `x-api-key`).
- `--model`/`--effort` trên CLI ghi đè frontmatter của agent.
- `--output-format json/stream-json` có `total_cost_usd` (ước tính phía client, có cả với gói
  subscription), `duration_ms`, `modelUsage`.
- PreToolUse hook vẫn chạy và vẫn deny được khi bật `bypassPermissions`.

### codex (`codex exec --help`)
- Prompt truyền qua argv, hoặc stdin khi không có argv hoặc khi argv là `-`.
- `-m <model>`; `-c key=value` (TOML) để ghi đè config, ví dụ `-c model_reasoning_effort="high"`,
  `-c model_provider="gw"`.
- `-s read-only|workspace-write|danger-full-access`; `-C <dir>`; `--skip-git-repo-check`;
  `--ephemeral`; `--json` (JSONL ra stdout); `-o <file>` (ghi message cuối ra file);
  `--output-schema <file>`.
- `-p/--profile` của codex là **profile config của codex**, không liên quan gì đến profile của roster.
- `codex login status`: hiện đang "Logged in using an API key".

### pi (`pi --help`)
- `-p`: non-interactive. `--provider <name> --model <id>` (cũng nhận dạng `provider/id[:thinking]`).
- `--thinking off|minimal|low|medium|high|xhigh|max`.
- `--append-system-prompt <text|file>`, `--system-prompt`.
- `--mode text|json|rpc`, `--no-session`, `--tools`, `--no-tools`, `--no-context-files`.
- `--approve/--no-approve`: có tin các file cục bộ của project (extension…) cho lần chạy này không.
- Không có hệ thống quyền: tool chạy với quyền của user (docs/security.md).
- Provider có sẵn đọc key từ env (ví dụ `OPENROUTER_API_KEY`). Endpoint tự khai báo trong
  `~/.pi/agent/models.json` (`baseUrl`, `api`: openai-completions…, `apiKey` có thể là `$ENV`).
  File này hiện **chưa có**.
- `pi auth check --provider openrouter` → `ready`.
- `pi --offline --list-models`: 400 model openrouter, 22 google, 16 anthropic.

## Auth và biến env (chỉ in tên)

Shell đang có: `ANTHROPIC_API_KEY`, `ANTHROPIC_DEFAULT_{OPUS,SONNET,HAIKU}_MODEL`, `CODEX_API_KEY`,
`CODEX_API_BASE` (host gateway.example.com), `OPENROUTER_API_KEY`, `GEMINI_API_KEY`.
Key được export từ macOS Keychain qua `dotfiles/zsh/custom/secret.zsh`.

- `claude auth status` với env hiện tại → `authMethod: api_key`, `apiKeySource: ANTHROPIC_API_KEY`.
- Cùng lệnh đó nhưng `env -u ANTHROPIC_API_KEY -u ANTHROPIC_AUTH_TOKEN -u ANTHROPIC_BASE_URL` →
  `authMethod: claude.ai`, `subscriptionType: max`.
- ⇒ Provider `max` phải chủ động gỡ các biến này khỏi env của worker.
- `ANTHROPIC_API_KEY` không được đặt trong `~/.claude/settings.json` hay dotfiles; chưa rõ ai export.
- `~/.claude/settings.json` `env` đặt `ANTHROPIC_DEFAULT_OPUS_MODEL=claude-opus-5-5`,
  `..._SONNET_MODEL=claude-sonnet-5-5`, `..._HAIKU_MODEL=claude-haiku-4-5`.

## Gateway công ty (gateway)

Nguồn: `~/.paseo/config.json`, `~/.codex/config.toml`, `dotfiles/.env.example`.
- Paseo khai báo 2 provider riêng:
  - `claude-gateway`: `ANTHROPIC_BASE_URL=https://gateway.example.com/claude`,
    `ANTHROPIC_AUTH_TOKEN=<literal>`
  - `codex-gateway`: `OPENAI_BASE_URL=https://gateway.example.com/codex/v1`, `OPENAI_API_KEY=<literal>`
- Hai token này giống nhau và trùng với `$CODEX_API_KEY` (đã so khớp, không in ra).
- `~/.codex/config.toml`: `model_provider = "gw"`, `model = "gpt-6-astra"`,
  `model_reasoning_effort = "high"`, `approval_policy = "never"`, `sandbox_mode = "danger-full-access"`.
  `[model_providers.gw]`: base_url `https://gateway.example.com/codex/v1`,
  `wire_api = "responses"`, `experimental_bearer_token` (literal), `requires_openai_auth = false`.
  `tui.model_availability_nux` có `gpt-6.1-sol`. `agents.default_subagent_model = "xgate/claude-fable-5-1"`.
- `models_cache.json` của codex đã cũ (2026-06-28: gpt-5.5, gpt-5.4-mini).

## OpenRouter

Nguồn: `GET https://openrouter.ai/api/v1/models` (public, không gửi key) và catalog của pi.
- `deepseek/deepseek-v4-flash`, `deepseek/deepseek-v4-pro`, `deepseek/deepseek-v4.1-flash`, `~deepseek/deepseek-v4-flash-latest`.
- `typesafe/jev-router` ("TypeSafe: Jev Router"): *"picks the best model and reasoning effort for each
  request… runs on Jev (`~typesafe/jev-latest`), TypeSafe's first System One model"*. Giá là -1
  (động). `~typesafe/jev-latest` không có trong danh sách công khai.
  ⇒ Cần anh xác nhận ID và dạng response trước khi dùng Jev làm gate.

## wavecrew (chỉ tham khảo)

Đã đọc: `wavecrew.config.json`, `adapters/codex/scripts/wavecrew_spawn.py`,
`bench/model-eval/README.md`, `docs/methodology.md` §7, §11, §12. Những ý lấy và chỗ làm tốt hơn
nằm trong `plan.md`. Số đo §7 (Sonnet 5.5 so với Opus 5.5, 3 trial mỗi ô): dev 34/34 ở cả hai, giá
$0.33 so với $0.83; reviewer 7/7 ở cả hai, $0.36 so với $0.93. Đổi effort của dev không làm thay đổi
chất lượng.

## Cập nhật sau `roster doctor` (bước 6)

`GET /models` trên gateway (danh sách thật, thay cho các ID đã suy ra lúc khảo sát):
- `subscription-agent` (Claude): claude-fable-5, claude-fable-5-1, claude-haiku-4-5, claude-opus-4-8,
  claude-opus-5, claude-opus-5-5, claude-sonnet-4-6, claude-sonnet-5, claude-gw-zai-…
  → **không có `claude-sonnet-5-5`**. Assumed: `company.sonnet = claude-sonnet-5` (sonnet mới nhất có trên gateway).
- `codex/v1`: chỉ có `gpt-5.6-sol` → `company-codex.sol = gpt-5.6-sol` (thay cho `gpt-6.1-sol`, giá trị
  lấy từ `tui.model_availability_nux`, vốn không có trên gateway).
