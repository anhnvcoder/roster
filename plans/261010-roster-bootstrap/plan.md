# roster — bootstrap plan

> Plan đã duyệt 2026-10-10. Khảo sát chi tiết: `survey.md`. Việc để sau: `later.md`.

## Status
- [x] 0 bootstrap
- [x] 1 config · [x] 2 engines/dry-run (+ roles/, templates/, card.py kéo sớm từ bước 3–4) · [x] 3 runner · [x] 4 init/build/remove · [x] 5 ask
- [x] 6 doctor · [x] 7 chạy thật (evidence/step7-*) · [x] 8 evals (dev 16/16, reviewer 3/3) · [x] 9 README/session/symlink (~/.local/bin/roster)

## Context

Hiện anh dùng Max/Opus cho mọi việc và giao việc qua chat. Mục tiêu là cách làm "model là nhân sự":
mỗi vai (lead/dev/reviewer/tester) có prompt cố định, còn người làm vai = engine + provider + model +
effort, đổi bằng config. Chọn model dựa trên eval, phần xác định được thì để code làm. Repo
`roster/` đang rỗng và chưa có git.

## Khảo sát — những gì tìm được

**CLI** (đều có trong PATH): claude 2.1.296, codex-cli 0.160.0, pi 1.0.2 (`@earendil-works/pi-coding-agent`),
python 3.14 (có `tomllib`). `which roster` → không có, tên dùng được. `~/.local/bin` có trong PATH.

| | claude | codex exec | pi |
|---|---|---|---|
| non-interactive | `-p` | `exec` (prompt từ stdin bằng `-`) | `-p` |
| model | `--model <alias\|id>` | `-m <id>` | `--provider <p> --model <id>` |
| effort | `--effort low..max` | `-c model_reasoning_effort="<x>"` | `--thinking off..max` |
| system prompt | `--append-system-prompt-file <f>` | (không có, nối vào prompt) | `--append-system-prompt <text\|file>` |
| quyền | `--permission-mode bypassPermissions` | lấy theo config.toml (đang là `never` + `danger-full-access`) | không có hệ thống quyền |
| provider | env `ANTHROPIC_BASE_URL`/`ANTHROPIC_AUTH_TOKEN` | `-c model_provider=<name>` (khai báo trong config.toml) | provider có sẵn hoặc `~/.pi/agent/models.json` |
| output máy đọc | `--output-format stream-json --verbose` (có `total_cost_usd`, `duration_ms`) | `--json`, `-o <last-msg-file>` | `--mode json`, `--no-session` |
| agent | `--agent <name>`; frontmatter hỗ trợ `model`, `effort`, `tools`, `permissionMode` (docs) | — | — |

**Phát hiện quan trọng — auth của max:** shell hiện đang export `ANTHROPIC_API_KEY`.
`claude auth status` → `authMethod: api_key`. Theo docs, ở chế độ `-p` key này **luôn thắng OAuth**.
Khi chạy với `env -u ANTHROPIC_API_KEY -u ANTHROPIC_AUTH_TOKEN -u ANTHROPIC_BASE_URL` thì kết quả là
`claude.ai`, `subscriptionType: max`. Vì vậy provider `max` không thể chỉ là "không set env gì": roster
phải **gỡ** 3 biến đó khỏi env của worker. Nếu không, mọi worker sẽ chạy bằng API key.

**Docs xác nhận:** hook PreToolUse vẫn chạy và vẫn deny được khi bật `bypassPermissions`, nên
`ssh-host-guard` và `aws-profile-guard` vẫn bảo vệ worker. `--model`/`--effort` trên CLI ghi đè
frontmatter của agent.

**Gateway công ty** (lấy từ `~/.paseo/config.json`, cách anh đang khai báo trong Paseo):
- Claude: `https://gateway.example.com/claude`, token gửi qua `ANTHROPIC_AUTH_TOKEN`.
- Codex: `https://gateway.example.com/codex/v1`. `~/.codex/config.toml` đã có
  `[model_providers.gw]` (wire_api=responses, token literal trong file, mặc định model `gpt-6-astra`).
- Token của cả hai trùng với `$CODEX_API_KEY` (tôi chỉ so khớp, không in giá trị). Vậy `key_env` của
  cả hai provider gateway là `CODEX_API_KEY`.

**OpenRouter:** có `OPENROUTER_API_KEY`, và `pi auth check --provider openrouter` → ready. Model thật
(xác nhận ở cả catalog pi lẫn `GET openrouter.ai/api/v1/models`): `deepseek/deepseek-v4-flash`,
`deepseek/deepseek-v4-pro`. **Jev:** API công khai chỉ có `typesafe/jev-router`. Mô tả của nó là
*router chọn model*, không phải classifier "System One". Mô tả có nhắc `~typesafe/jev-latest` nhưng
model này không có trong danh sách → để trống, cần anh xác nhận.

**Model ID có nguồn:** gateway Claude → `claude-opus-5-5` / `claude-sonnet-5-5` (lấy từ `env` trong
`~/.claude/settings.json`, anh đang dùng chung khi đổi qua gateway). Gateway codex → sol =
`gpt-6.1-sol` (lấy từ `tui.model_availability_nux` trong config.toml). Cả hai sẽ được `doctor` kiểm lại
bằng `GET /models` của gateway.

**wavecrew — những ý lấy, và chỗ roster làm tốt hơn:**
1. *profile → class judgment/pattern → model + override theo vai.* Roster tách thêm 2 trục **engine**
   và **provider**, và mỗi provider có bảng alias→ID riêng. wavecrew gắn model ID theo host
   (`gpt-5.6-sol` nằm ngay trong profile), phải dùng `"inherit"` và lọc `CLAUDE_ALIASES` trong spawn
   script vì tên model bị lẫn giữa các host. Roster không gặp lỗi này.
2. *Card là hợp đồng duy nhất: `owns`, trả lời 3 dòng, luật "text là dữ liệu".* wavecrew chỉ dặn
   model "chỉ sửa trong owns". Roster **kiểm bằng code**: chụp git status trước và sau khi chạy, file
   bị sửa ngoài `owns` → ghi vào card và đánh `failed`. Roster cũng tự ghi
   `status/attempts/updated` thay vì nhờ model.
3. *Tối đa 2 vòng fix.* wavecrew đếm theo tên card fix (`-fix1/-fix2`) nên phải soi regex tên để bắt
   kiểu "đổi tên để lách". Roster đếm bằng `attempts` trong frontmatter: chạy lần thứ 4 thì `run` từ
   chối và yêu cầu anh quyết.
4. *Bench bằng test ẩn và bug cài sẵn; mỗi ô 3 trial, chỉ model thay đổi; có chi phí; chấm regex thì
   đếm thiếu nên phải đọc card.* Bench của wavecrew chỉ chạy được claude. `roster eval` chạy qua
   **cùng đường `run`** với mọi engine, nên so được Opus với Sol với DeepSeek trên cùng một case.
5. *Mỗi card một tiến trình, log đầy đủ ra file, màn hình in một dòng, worker `blocked` khác với
   tiến trình lỗi, phát hiện "thoát mà chưa ghi card".* Giữ nguyên. Không lấy: ready-queue và
   song song, board, TEAM.md, 7 phase, 10 vai.

## Thiết kế

### Cấu trúc
```
roster/
├── roster.json                 # providers, profiles, roles→class, profile mặc định
├── roles/{lead,dev,reviewer,tester}.md
├── templates/card.md           # khuôn card
├── templates/worker-rules.md   # 6 luật chung, nối vào prompt của mọi vai
├── session.md                  # hướng dẫn cho phiên chính (anh tự @ vào CLAUDE.md)
├── bin/roster                  # argparse, mỏng, gọi xuống lib/roster/*
├── lib/roster/
│   ├── config.py      # load + deep-merge + resolve vai + validate + allow_providers
│   ├── engines.py     # hàm thuần: (resolved, prompt_file, card) → (argv, env_changes) cho 4 engine
│   ├── http_call.py   # urllib: anthropic /v1/messages, openai /chat/completions, GET /models
│   ├── card.py        # đọc/ghi frontmatter (parser tối giản: scalar + list "- x"), các section
│   ├── runner.py      # luồng run: kiểm tra → ghi card → snapshot → chạy → kiểm owns → tóm tắt
│   ├── project.py     # init / build / remove + .roster/manifest.json
│   ├── doctor.py
│   └── evals.py
├── evals/dev/parse-duration/{seed/,card.md,grade.py}
├── evals/reviewer/planted-bugs/{seed/,card.md,grade.py}
├── tests/{__init__,test_config,test_engines,test_card,test_runner,test_project,test_http,test_grades}.py
└── README.md
```
Module Python dùng snake_case (kebab-case thì không import được). File còn lại dùng kebab-case.

### roster.json (dạng rút gọn)
```json
{
  "profile": "default",
  "roles": {"lead": "judgment", "reviewer": "judgment", "dev": "pattern", "tester": "pattern"},
  "providers": {
    "max":           {"api": "anthropic", "models": {"opus": "opus", "sonnet": "sonnet", "fable": "fable"}},
    "company":       {"api": "anthropic", "base_url": "https://gateway.example.com/claude",
                      "key_env": "CODEX_API_KEY", "models": {"opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5-5"}},
    "company-codex": {"api": "openai", "base_url": "https://gateway.example.com/codex/v1",
                      "key_env": "CODEX_API_KEY", "codex_provider": "gw", "models": {"sol": "gpt-6.1-sol"}},
    "openrouter":    {"api": "openai", "base_url": "https://openrouter.ai/api/v1", "key_env": "OPENROUTER_API_KEY",
                      "pi_provider": "openrouter", "models": {"deepseek": "deepseek/deepseek-v4-flash", "jev": null}}
  },
  "profiles": {
    "default": {"judgment": {"engine": "claude", "provider": "max", "model": "opus",   "effort": "high"},
                "pattern":  {"engine": "claude", "provider": "max", "model": "sonnet", "effort": "medium"}},
    "company": {"judgment": {"engine": "claude", "provider": "company", "model": "opus",   "effort": "high"},
                "pattern":  {"engine": "claude", "provider": "company", "model": "sonnet", "effort": "medium"},
                "overrides": {"reviewer": {"engine": "codex", "provider": "company-codex", "model": "sol", "effort": "high"}}},
    "ext":     {"extends": "default",
                "overrides": {"dev": {"engine": "pi", "provider": "openrouter", "model": "deepseek", "effort": "medium"}}}
  }
}
```
- Model `null` = chưa điền. Resolve gặp nó thì báo rõ "model `jev` trên `openrouter` chưa điền ID".
- `max` chỉ hợp lệ với engine claude.

### Tổ hợp engine × provider (vi phạm → exit 2, kèm lý do)
| engine | hợp lệ khi | env đặt cho worker |
|---|---|---|
| claude | provider `max`, hoặc `api=anthropic` | luôn `-u ANTHROPIC_API_KEY`. max: gỡ thêm `AUTH_TOKEN`/`BASE_URL`. Provider khác: `ANTHROPIC_BASE_URL=<base_url>`, `ANTHROPIC_AUTH_TOKEN=$<key_env>` |
| codex | `api=openai` và có `codex_provider`, tên đó khai báo trong `~/.codex/config.toml` (đọc bằng tomllib; thiếu thì báo anh, **không sửa file**) | không đặt gì (codex lấy key theo config của nó) |
| pi | có `pi_provider` | không đặt gì (pi tự đọc env hoặc auth.json); provider tự khai thì phải có trong `~/.pi/agent/models.json`, thiếu thì báo |
| http | provider ≠ max | header `Authorization: Bearer $<key_env>`; với anthropic thêm `anthropic-version` |

Key chỉ được đọc lúc chạy và **không bao giờ in ra**: dry-run hiển thị `ANTHROPIC_AUTH_TOKEN=$CODEX_API_KEY`.

### Merge config
`roster.json` < `.roster.json` (tìm từ cwd ngược lên các thư mục cha) < flag (`--profile`, `--engine`,
`--provider`, `--model`, `--effort`; 4 flag sau chỉ áp cho vai đang chạy).
- Dict được merge đệ quy. Scalar và list thì lớp sau thay hẳn lớp trước.
- Profile có thể `extends` một profile khác.
- `allow_providers` (mặc định: không giới hạn) được kiểm **sau** khi resolve xong, kể cả khi provider
  đến từ flag. Không có flag nào bỏ qua được nó.

### Card (`templates/card.md`)
Frontmatter: `id`, `role`, `status` (todo|doing|done|blocked|failed), `updated` (UTC ISO), `attempts`,
`owns:` (list). Các section: Goal · Read first · Edge cases · Definition of Done · `## Result` (≤15 dòng)
· `## Blockers / Questions` (kèm các dòng `Assumed:`).
Vị trí quy ước: `.roster/runs/<run-id>/cards/<id>.md`. Card nằm ngoài đó thì run-id = `adhoc`.

### `roster run <role> <card> [--profile X] [--dry-run] [...]`
1. Resolve config → kiểm tổ hợp, allow_providers, key có trong env không, model đã điền chưa.
   `role` truyền vào phải trùng `role:` trong card.
2. `attempts ≥ 3` mà status ≠ done → từ chối, exit 3: "đã dùng hết 2 vòng fix — cần anh quyết".
3. Ghi prompt đã ghép (roles/<role>.md + worker-rules) vào
   `.roster/runs/<id>/prompts/<card>.md`. Prompt gửi đi chỉ là đường dẫn card.
4. `--dry-run`: in lệnh và các thay đổi env, không ghi gì vào card. Với http thì in method, URL,
   header (key ẩn) và tóm tắt body. Ví dụ:
   `env -u ANTHROPIC_API_KEY -u ANTHROPIC_AUTH_TOKEN -u ANTHROPIC_BASE_URL claude -p --model sonnet --effort medium --permission-mode bypassPermissions --output-format stream-json --verbose --append-system-prompt-file .roster/runs/r1/prompts/T-1.md "Card: /abs/.roster/runs/r1/cards/T-1.md"`
   `codex exec -C <proj> --skip-git-repo-check -m gpt-6.1-sol -c model_reasoning_effort="high" -c model_provider="gw" --json -o .roster/runs/r1/logs/T-1.last.txt -` (prompt đưa vào qua stdin)
   `pi -p --no-session --no-approve --mode json --provider openrouter --model deepseek/deepseek-v4-flash --thinking medium --append-system-prompt <prompt-file> "Card: …"`
5. Chạy thật: ghi `status=doing`, `attempts+1`, `updated` → chụp git status (đường dẫn + sha1 của file
   bẩn) → chạy, toàn bộ stdout/stderr ghi vào `.roster/runs/<id>/logs/<card>.log` (đầu file có lệnh và
   config đã resolve) → đọc lại card.
6. Sau khi chạy (đều là code xác định):
   - card vẫn ở `doing`/`todo` → đặt `failed` và ghi blocker "worker thoát mà chưa cập nhật card".
   - có file sửa ngoài `owns` (không tính `.roster/` và chính card) → ghi blocker và đặt `failed`.
     Không phải git repo → bỏ qua bước này và ghi rõ trong tóm tắt.
   - kiểm câu trả lời cuối có đúng 3 dòng `STATUS:/FILES:/OPEN:` không, và STATUS có khớp card không.
     Chỉ để báo, không dùng làm kết quả.
7. In một dòng, ví dụ:
   `T-1 dev claude/max/sonnet:medium → done · reply ok · owns ok · 1m12s · $0.31 · .roster/runs/r1/logs/T-1.log`
   Exit code: 0 = done, 1 = blocked/failed/vi phạm, 2 = lỗi config, 3 = hết vòng fix.
- Engine http ở `run`: v1 chỉ hỗ trợ `--dry-run`. Chạy thật thì báo lỗi và chỉ sang `roster ask`
  (anh đã chọn; http-worker để ở later.md).

### `roster ask <alias[@provider]> "prompt" [< file]`
- Alias có ở đúng một provider thì dùng provider đó. Có ở nhiều provider thì bắt ghi `@provider`.
- Chặn theo `allow_providers`.
- stdin nối sau prompt. In nội dung trả lời; `--json` in toàn bộ response.
- effort: api openai → gửi `reasoning_effort`. api anthropic → v1 chưa gửi; khi làm sẽ tra skill
  `claude-api` để dùng đúng tham số, không đoán.

### `roster init` / `build` / `remove`
- `init` (ở cwd): tạo `.roster.json` = `{"profile": "default", "allow_providers": [<các provider
  profile hiện tại dùng>]}`, tức là chặt nhất có thể, rồi chạy `build`. Ghi `.roster/manifest.json`
  liệt kê mọi thứ đã tạo, kể cả thư mục `.claude/agents` nếu trước đó chưa có.
- `build`: sinh `.claude/agents/roster-<role>.md` **chỉ cho vai claude/max** (anh đã chọn). Frontmatter
  gồm `name`, `description`, `model`, `effort`. Dòng đầu body:
  `<!-- generated — edit roles/ and rebuild -->`. Body là role + worker-rules, cùng nguồn với `run`.
  Vai claude/≠max thì in nhắc "dùng `roster run`".
- `remove`: xoá đúng các file trong manifest (chỉ khi file còn dòng generated), xoá `.roster.json`
  và manifest, rồi xoá các thư mục rỗng mà init đã tạo. **Giữ `.roster/runs/`** và in ra là đã giữ.
- Không đụng `~/.claude/agents`, không đụng `CLAUDE.md`, không đụng `.gitignore` của project (chỉ in
  gợi ý thêm `.roster/`).

### `roster doctor`
- Kiểm CLI và version.
- `claude auth status`, chạy với env đã gỡ → phải ra `claude.ai`/max. Cảnh báo nếu shell có
  `ANTHROPIC_API_KEY`.
- Với từng provider: key_env có hay không (chỉ in tên). Gọi `GET /models` (timeout 5s, không tốn
  token) và kiểm từng model ID trong bảng alias có thật không. Bước này bắt được ID bịa hoặc sai tên.
- `codex_provider` có trong config.toml không. `pi auth check --provider`.
- Bảng profile hiện tại: vai → engine/provider/model/effort, hợp lệ hay không, có bị allow_providers
  chặn không, và lệnh dry-run tương ứng.

### `roster eval <role> [--case X] [--trials N] [flag override]`
- Copy `seed/` sang thư mục tạm → `git init` và commit → đặt card vào
  `.roster/runs/eval/cards/` → chạy **đúng luồng runner** → `python3 grade.py <workspace>` →
  in bảng: case · engine/provider/model:effort · điểm · status · thời gian · chi phí (claude:
  `total_cost_usd`; codex/pi/http: token hoặc cost nếu có, không có thì `?`).
- `dev/parse-duration`: hàm `parse_duration("1h30m") → 5400` có spec trong README của seed, 2 test lộ
  ra, ~12 test ẩn nằm trong `grade.py`. Điểm = số test ẩn qua.
- `reviewer/planted-bugs`: module ~80 dòng, 3 bug cài sẵn mà smoke test vẫn xanh. Card yêu cầu
  review, `owns` = chính card. Điểm = số bug được nêu (regex trên card, đếm thiếu được ghi rõ). Sửa
  code seed → bị cờ.

### Prompt vai và luật
- `templates/worker-rules.md`: 6 luật ở mục 6 của brief, nguyên văn ý.
- `lead.md`: đọc code; chia việc thành card có `owns` không chồng nhau; ghi rõ card nào cần reviewer
  judgment (dấu hiệu: đụng auth/infra/DB/tiền); ghi card vào `.roster/runs/<id>/cards/`.
- `reviewer.md`: chỉ review, không sửa code. Bảng severity cố định (P0: bảo mật/mất dữ liệu/crash;
  P1: sai so với spec/DoD; P2: bảo trì), verdict theo luật (có P0/P1 → changes-requested). Không có
  chỉ tiêu "tìm đủ N lỗi".
- `session.md`: phiên chính chỉ giao bằng đường dẫn card, đọc kết quả từ card, tối đa 2 vòng fix, và
  các điểm phải dừng hỏi anh.

## Các bước (mỗi bước chạy được + test xanh → commit conventional, không ghi AI)

0. `git init`, `.gitignore` (`__pycache__/`, `.roster/`), lưu `plans/261010-roster-bootstrap/{plan,survey,later}.md`.
   → `chore: bootstrap repo and plan`
1. `roster.json` + `config.py` + `test_config` (merge 3 lớp, extends, override, alias, model null,
   tổ hợp sai, allow_providers với run/ask, flag không vượt được). → `feat: config merge and role resolution`
2. `engines.py` + `bin/roster run --dry-run` + `test_engines` (4 engine × provider hợp lệ ra đúng argv/env;
   key không lọt ra output; max gỡ biến env). → `feat: engine command builders and dry-run`
3. `card.py` + `runner.py` + `test_card`/`test_runner` (worker giả là một script nhỏ sửa card và in 3
   dòng: kiểm log đúng chỗ, attempts, vi phạm owns, card không được cập nhật, hết vòng fix).
   → `feat: run cards with logs and owns check`
4. `roles/`, `templates/`, `project.py` (init/build/remove) + `test_project` (chụp cây thư mục trước
   init, sau remove phải y hệt). → `feat: roles, card template, init/build/remove`
5. `http_call.py` + `ask` + `test_http` (server giả bằng `http.server` trên cổng ngẫu nhiên).
   → `feat: one-shot ask over http`
6. `doctor.py`, chạy thật trên máy. → `feat: doctor`
7. **Chạy thật** một card nhỏ claude/max trong project thử ở scratchpad (git init → `roster init` →
   card → `roster run dev`). Kiểm card, log, 3 dòng. Thử `roster remove`. Lưu bằng chứng vào
   `plans/…/evidence/`. Nếu worker lồng nhau bị ảnh hưởng bởi env `CLAUDECODE`/`CLAUDE_CODE_*` thì
   sửa ở bước này.
8. `evals/` (2 case) + `evals.py` + `test_grades`. Chạy mỗi case 1 lần với profile default.
   → `feat: role evals for dev and reviewer`
9. `README.md` (thêm model, thêm provider, chuyển vai sang engine khác, bật cho project) +
   `session.md`. Symlink **ngoài repo, chỉ làm khi anh duyệt plan này**:
   `ln -s ~/Dev/anhnv/tools/roster/bin/roster ~/.local/bin/roster`. → `docs: readme and session guide`

## Verification (đối chiếu DoD)
- `python3 -m unittest` xanh: config merge, allow_providers, dry-run 4 engine, runner, init/remove, grader.
- `roster doctor` trên máy thật: báo đúng tình trạng (cảnh báo ANTHROPIC_API_KEY, jev chưa điền, v.v.).
- `roster run <role> <card> --dry-run --profile {default,company,ext}` cho mọi vai, cộng thêm 1 tổ hợp
  sai (claude + company-codex) → lỗi rõ.
- Bước 7: card chuyển sang `done`, log nằm ở `.roster/runs/<id>/logs/<card>.log`, 3 dòng đúng format.
  `remove` gỡ sạch.
- Bước 8: `roster eval dev` và `roster eval reviewer` in ra điểm, thời gian, chi phí.

## Assumed (anh có thể sửa khi duyệt)
- "Một profile có vai `ext`": tôi hiểu là profile `ext` chuyển **dev** sang pi/openrouter/deepseek,
  không thêm vai mới, vì vai nào cũng cần prompt riêng mà brief không nói `ext` làm gì.
- Vòng fix = chạy lại cùng một card; `attempts` 1 = lần đầu, 2–3 = fix.
- `init` mặc định chặt: `allow_providers` chỉ gồm các provider mà profile đang dùng.
- Worker codex lấy quyền theo config.toml của anh (đang là full-access). Pi chạy `--no-approve`, tức
  là không nạp extension cục bộ của project.
- http gửi key bằng `Authorization: Bearer` cho cả 2 api (giống `ANTHROPIC_AUTH_TOKEN`).

## Cần anh điền (không chặn DoD)
- ~~**Jev**~~ — anh chọn `typesafe/jev-1.13` (2026-10-10). Model này không chạy qua chat/completions
  (OpenRouter trả 400: "decisions model … use /api/alpha/decisions"). Nên tạo provider riêng
  `openrouter-decisions` (`api: decisions`, cùng key OpenRouter); `ask` gửi `{model, state, questions}`:
  prompt là câu hỏi yes/no (`noul`), stdin là state, còn `--questions` dùng cho choice/score. Model
  không có trong `/models` nên doctor kiểm qua `/models/<id>/endpoints`. Gọi thật: diff CSV → yes 0.02,
  diff login lockout → yes 0.97, diff mở SSH trong Terraform → yes 0.96 (~1s, $0.000014 mỗi lần).
- ~~`ANTHROPIC_API_KEY` trong shell~~ — anh đã bỏ (2026-10-10). Shell đăng nhập sạch: không còn biến,
  `claude auth status` → claude.ai / max. Roster vẫn gỡ nó khỏi worker max để phòng nó quay lại.

## later.md (không làm ở v1)
Chạy song song / ready-queue · http-worker cho `run` · Jev gate tự động trong run · giới hạn ngân sách
(`--max-budget-usd`) · mỗi card một worktree · lưu lịch sử kết quả eval · dashboard.

## Bổ sung 2026-10-10 (anh gửi giữa chừng): Fable, tags, fallback, kết quả eval

Không đổi cấu trúc; thêm profile, guard, fallback và file kết quả eval.

**Alias đã kiểm bằng lần gọi thật trên Max** (init event của `claude -p --model <x>`):
`fable` → claude-fable-5-1 · `opus` → claude-opus-5-5 · `sonnet` → claude-sonnet-5-5 ·
`haiku` → **claude-haiku-4-5** (do `ANTHROPIC_DEFAULT_HAIKU_MODEL` trong `~/.claude/settings.json`).
Anh bảo sửa → đã đổi settings.json thành `claude-haiku-5-5`, kiểm lại: `haiku` → claude-haiku-5-5 ⇒
`max.models.haiku = "haiku"`.
Gateway có `claude-fable-5-1` ⇒ thêm `company.models.fable`.

1. **Profile `fable`** = `extends: default` + override `lead → claude/max/fable/high`. Reviewer vẫn là
   opus/high (thừa kế judgment của default).
2. **Guard cho model có safeguard** — `roster.json`:
   `"model_guards": {"fable": {"roles": ["reviewer"], "tags": ["security"]}}`.
   Khi resolve ra `fable` cho vai reviewer, hoặc cho card có `tags` chứa `security`, roster bỏ fable
   và dùng model kế tiếp trong chuỗi fallback. Không có model kế tiếp thì báo lỗi. Chỉ `--model`
   trên dòng lệnh mới vượt được guard (đó là "override rõ ràng").
   Card có thêm trường tuỳ chọn `tags: [security]`.
3. **Fallback**: khai báo trong profile, `"fallback": {"fable": ["opus", "sonnet"]}` (đặt ở default,
   các profile extends sẽ thừa kế), cùng engine/provider/effort.
   Kích hoạt khi worker **chưa cập nhật card** và gặp một trong các trường hợp: model không có
   (claude: `error: model_not_found` / HTTP 404), rate limit hoặc hết quota (429, `rate_limit`,
   "usage limit"), lỗi API (`is_error` + `api_error`, 5xx/529), hoặc từ chối (`stop_reason:
   refusal`, hoặc câu trả lời không đúng 3 dòng mà có dạng từ chối).
   Mỗi lần fallback ghi một dòng vào log: `# fallback: <gốc> → <thay> · reason: <lý do>`. Dòng tóm tắt
   cũng ghi lại. `attempts` chỉ tăng 1 cho cả chuỗi, tức là fallback không tính là vòng fix.
4. **Eval**: thêm case `evals/lead/split-feature/`. `roster eval lead|reviewer --model fable|opus`
   ghi kết quả ra `evals/<role>/results/<yyyy-mm-dd>-<model>.json` (điểm, thời gian, token, chi phí,
   model thật đã trả lời), cùng ngày cùng model thì nối thêm trial. Eval **tắt fallback**, để số
   đo đúng là của model được chọn; nếu model lỗi thì trial ghi là lỗi.

Assumed:
- Profile `company` vẫn giữ reviewer = codex/sol như brief ban đầu. Câu "reviewer mặc định Opus ở mọi
  profile" tôi hiểu là "không profile nào đưa reviewer sang Fable", và guard bảo đảm điều đó.
  Muốn company reviewer = opus thì chỉ cần sửa 1 dòng.
- Chỉ flag `--model` trên dòng lệnh mới tính là override rõ ràng; override trong file config không tính.

Status bổ sung: [x] config+guard · [x] fallback · [x] eval lead + results · [x] chạy eval fable vs opus

### Kết quả eval fable vs opus (2026-10-10, mỗi ô 1 trial, Max, effort high)

| Vai | Model (thật) | Điểm | Thời gian | Chi phí ước tính | Token out | Cache read |
|---|---|---|---|---|---|---|
| lead | claude-fable-5-1 | 9/9 | 97s | $0.84 | 5.2k | 173k |
| lead | claude-opus-5-5 | 9/9 | 66s | $0.36 | 6.2k | 162k |
| reviewer | claude-fable-5-1 | 3/3 | 76s | $0.73 | 3.8k | 137k |
| reviewer | claude-opus-5-5 | 3/3 | 33s | $0.24 | 2.4k | 126k |

Đọc: điểm bằng nhau; Fable chậm hơn 1.5–2.3× và tốn hơn 2.3–3× (`total_cost_usd` là ước tính phía
client; trên Max thứ thật sự bị trừ là quota). Cả hai reviewer có thêm 1 phát hiện P2 hợp lệ ngoài 3 bug cài sẵn.
Chưa kết luận được: 1 trial/ô, và case lead quá dễ (cả hai 9/9, chạm trần). Muốn phân biệt Fable
và Opus ở vai lead thì cần một case khó hơn (codebase lớn hơn, dependency giữa các card, yêu cầu mơ hồ
phải hỏi) và `--trials 3`. File thô: `evals/<role>/results/2026-10-10-<model>.json`.

## Trạng thái cuối phiên 2026-10-10
DoD bản đầu: xong cả 9 mục. Jev đã nối xong (decisions API). Fallback chéo provider đã xong (xem Bổ sung 2). Không còn câu hỏi nào chờ anh.
(`ANTHROPIC_API_KEY`: anh đã bỏ khỏi shell.) Việc nên làm tiếp: case eval lead khó hơn + 3 trial (ghi ở later.md).


## Bổ sung 2 (2026-10-10): fallback chéo engine/provider theo hạn mức

Anh hỏi company có linh hoạt được không (gateway có claude lẫn codex, mỗi model một hạn mức), và
chọn qua AskUserQuestion:
- **Hết Max → sang company ở cuối chuỗi**, nhưng chỉ khi `allow_providers` của project cho phép.
  default: `fable → opus → sonnet → claude/company/opus → codex/company-codex/sol`;
  `opus → sonnet → claude/company/opus → codex/company-codex/sol`;
  `sonnet → claude/company/sonnet → codex/company-codex/astra`.
- **company xoay claude ↔ codex**: lead `opus → codex sol → sonnet`; reviewer `codex sol →
  claude opus → codex astra`; dev/tester `sonnet → codex astra → claude opus`.

Cơ chế: một bước fallback là alias (cùng engine/provider) hoặc `engine/provider/model`. Bước đầu
lỗi config thì vẫn báo lỗi; các bước sau mà project không dùng được (không có trong allow_providers,
tổ hợp sai, alias sai) thì bị bỏ qua và ghi vào `skipped`. Khi chạy, bước nào thiếu key/CLI cũng bị bỏ
qua và ghi log. 402 / payment required / `deactivated_workspace` được tính là "rate limit or quota".
`init` nêu tên các provider mà chỉ fallback mới dùng, để anh tự thêm vào allow_providers.
Đã thay câu hỏi "company reviewer = sol hay opus": reviewer vẫn là sol, opus nằm trong chuỗi fallback.

Kiểm thật (2026-10-10): **gateway công ty đang trả `402 Payment Required`, code
`deactivated_workspace`** cho cả `claude -p` (claude-opus-5-5) lẫn `codex exec` (gpt-6-astra,
gpt-5.6-sol). Vì vậy chưa xác nhận được `astra = gpt-6-astra` (nguồn: `model` trong
~/.codex/config.toml; `/models` của gateway chỉ liệt kê gpt-5.6-sol). Mẫu output 402 đã được đưa
vào test. Khi gateway mở lại: chạy `roster doctor --profile company`, hoặc một card nhỏ với
`--profile company`.
