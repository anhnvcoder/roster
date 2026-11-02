# roster

Phiên Claude Code chính (người điều phối) giao việc dưới dạng **card** cho các **vai** cố định:
`lead` (lập kế hoạch), `advisor` (phản biện kế hoạch), `dev` (làm), `reviewer` (review), `tester`
(chạy test). Prompt của mỗi vai cố định trong `roles/`. **Ai đóng vai** thì là cấu hình: engine
(`claude`, `codex`, `pi`), provider (gói hay key nào trả tiền), model và effort, khai báo trong
`roster.json`. Những gì kiểm được bằng code thì code làm: card chỉ được sửa file trong `owns`, tối
đa 2 vòng sửa, log đầy đủ, chi phí cộng dồn.

Python 3.11+, chỉ dùng thư viện chuẩn. Cần `claude` (đăng nhập gói Claude); `codex`, `pi` và
`OPENROUTER_API_KEY` (cho Jev) là tuỳ chọn.

```bash
git clone git@github.com:anhnvcoder/roster.git ~/Dev/anhnv/tools/roster   # repo private
ln -s ~/Dev/anhnv/tools/roster/bin/roster ~/.local/bin/roster
roster doctor              # CLI, đăng nhập, key, model mỗi provider có thật không, ai ngồi ghế nào
python3 -m unittest        # chạy ở thư mục repo
```

## Bật cho một project

```bash
cd my-project
roster init     # tạo .roster.json và agent trong phiên, in bảng "ai làm ghế nào" và việc còn lại
```

Việc còn lại `init` in ra:

1. Giữ file của roster ngoài git: `.roster/`, `.roster.json`, `.claude/agents/roster-*.md`,
   `CLAUDE.local.md` vào `.git/info/exclude` (repo khách) hoặc `.gitignore` (repo của mình). Log
   trong `.roster/` chứa toàn bộ phiên làm việc của worker; `roster doctor` báo lỗi khi còn file nào
   git sẽ commit.
2. Cho phiên chính biết roster: `echo '@~/Dev/anhnv/tools/roster/session.md' >> CLAUDE.local.md`,
   rồi cho phép import file ngoài khi Claude Code hỏi.
3. Quyết định dữ liệu được đi đâu: `.roster.json` bắt đầu với `allow_providers` chỉ gồm provider
   mặc định (`claude-sub`). Thêm `openrouter-decisions` nếu cho Jev đọc card và diff, `claude-api`
   nếu muốn có thể dùng key trả phí, `company-claude`/`company-codex` nếu khách cho phép gateway
   công ty. Provider không có trong danh sách thì roster từ chối gửi, kể cả khi được bảo bằng prompt.
4. `roster doctor` (`--live` gọi thử mỗi model một lần), rồi mở phiên Claude Code mới.

`.roster.json` không ghim profile, nên project đi theo `roster.json` chung. `roster remove` gỡ đúng
những gì `init` tạo ra và giữ lại `.roster/runs`.

## Dùng hằng ngày

Trong phiên Claude Code của project, **chỉ khi anh nói "dùng roster …"** thì phiên chính mới đi qua
roster; hỏi đáp, đọc code, sửa nhỏ thì vẫn như Claude bình thường. Khi đã dùng, phiên chính làm theo
`session.md`:

```mermaid
flowchart TD
    ask(["Anh: dùng roster cho …"]) --> lead["① lead: đọc code, chia việc thành card<br/>owns · after · review: judgment / pattern / none"]
    lead --> critique{"② critique plan (advisor)"}
    critique -- revise --> edit["phiên chính sửa card"] --> critique
    critique -- approve --> stop(["③ DỪNG: anh duyệt plan<br/>review chéo? card_reviews?"])
    stop --> dev["④ card dev: Jev chọn hạng, tối đa 3 card song song<br/>roster kiểm owns, git history, số vòng"]
    human[["card human: anh tự làm<br/>tài khoản, key, lệnh chạm cloud"]] -.->|"after:"| dev
    dev --> gate["gate Jev đọc diff → judgment / pattern"]
    gate --> review{"⑤ review card<br/>(bỏ khi card_reviews, trừ card security)"}
    review -- changes-requested --> fix["⑥ vòng sửa: chạy lại ở hạng cao hơn, tối đa 2"] --> dev
    review -- approve --> more{"còn card?"}
    more -- còn --> dev
    more -- hết --> final{"⑦ final review: cả run như một khối<br/>đọc kỹ từng card chưa review riêng"}
    final -- "P0/P1 (+ P2 muốn sửa)" --> follow["card 9x: sửa, review như thường"] --> check
    final -- approve --> check{"final check (tester)"}
    check -- "gate FAIL" --> refix["sửa theo phát hiện, kiểm lại (không tính vòng sửa)"] --> check
    check -- "gate PASS" --> report(["⑧ roster status / stats → anh quyết commit, push"])
```

Ai ngồi ghế nào ở từng bước:

```
                     claude-sub (mặc định)   codex-sub
Anh: "dùng roster cho …"
 │
 ▼  phiên chính viết card lead
① lead               Opus 5.5 high           Sol 6.1 high      đọc code, chia việc thành card dev
 │
 ▼  kế hoạch có ≥ 2 card, hoặc có card cần judgment / gắn security
② advisor            Fable 5.1 high          Astra high        approve | revise
                     + advisor của profile khác khi anh bảo (--also <profile>), chạy song song
 │
 ▼  phiên chính sửa card theo phát hiện
③ DỪNG               anh duyệt kế hoạch
 │
 ▼  từng card dev; card không phải chờ nhau thì chạy song song, tối đa 3
④ Jev xếp hạng       Jev 1.13 (cả hai)                         card security: ít nhất senior
  dev   junior       Haiku 5.5 medium        Luna high
        mid          Sonnet 5.5 high         Terra 6.1 high
        senior       Opus 5.5 high           Sol 6.1 high
        staff        Opus 5.5 xhigh          Sol 6.1 xhigh
  gate               Jev 1.13 (cả hai)                         đọc diff → judgment | pattern
 │
 ▼
⑤ reviewer security  Opus 5.5 xhigh          Sol 6.1 xhigh
           judgment  Opus 5.5 high           Sol 6.1 high
           pattern   Sonnet 5.5 high         Terra 6.1 high
                     + reviewer của profile khác khi anh bảo (--also <profile>), chạy lần lượt
 │
 ├─ approve ─────────────────────────────────▶ ⑦
 ▼  changes-requested
⑥ vòng sửa           chạy lại card dev ở hạng cao hơn một bậc, rồi review lại; tối đa 2 vòng
        expert       Fable 5.1 high          Astra high        chỉ tới được qua vòng sửa
                     (card security: Opus 5.5 xhigh)
 │
 ▼  mọi card sửa code đã approve
⑦ review cuối        Opus 5.5 xhigh          Sol 6.1 xhigh     cả run như một khối: chỗ giữa các card
                     P0/P1 → vòng bổ sung (cùng các P2 muốn sửa), review như thường
 │
 ▼
⑧ báo cáo            roster status: ai làm, hạng, review, thời gian, chi phí, P2 còn lại → anh quyết commit
```

- Phiên chính gọi ①, ②, ④, ⑤, ⑥, ⑦ bằng `roster run` / `roster review`. Jev xếp hạng và gate thì
  roster tự làm bên trong `roster run dev`; phát hiện của review được roster tự chép vào card ở
  vòng sửa.
- Mặc định là cột `claude-sub`. Cột `codex-sub` áp dụng khi run dùng profile đó (`run.json` hoặc
  `--profile`, codex phải đăng nhập ChatGPT). `claude-api` và `company-claude` xếp người như cột
  Claude, `company-codex` như cột codex, chỉ khác đường vào.
- Không có Jev (thiếu key hoặc project không cho `openrouter-decisions`) thì dev chạy ghế mặc định
  của vai (Sonnet 5.5 high / Terra 6.1 high), mức review theo dòng `review:` của card.
- ③ là chỗ dừng bắt buộc duy nhất khi mọi thứ suôn sẻ. Hai card chỉ được sửa chung một file (ví dụ
  `go.mod`) khi chạy nối nhau.
- ② được roster kiểm bằng code: run có card lead mà kế hoạch cần phản biện (≥ 3 card, hoặc có card
  judgment / security; kế hoạch nhỏ tối đa 2 card pattern thì không cần) thì `roster run dev` từ chối (exit 2) cho tới khi có advisor `done`. Card
  judgment / security thêm vào sau khi advisor đã phản biện cũng bị từ chối cho tới khi một vòng
  advisor mới đọc nó (`roster review <lead>` chạy lại thì liệt kê plan hiện tại, đánh dấu card mới
  thêm). `--skip-plan-review` chỉ dùng khi anh bảo bỏ bước này.

Trong lúc một run đang chạy, phiên chính không tự sửa code, cấu hình hay tài liệu của sản phẩm, kể
cả sửa nhỏ: mọi thay đổi đi qua card và review (nhiều sửa nhỏ gom chung một card). `roster status`
liệt kê file chưa commit bị sửa sau khi card cuối của run kết thúc, tức là không card nào làm và
không ai review. Ở thư mục nhiều repo, nơi các ticket khác và ghi chép công việc dùng chung repo, nó
chỉ xét các đường dẫn mà card của run sở hữu.

Phiên chính nạp `session.md` một lần lúc mở phiên. Khi file đổi sau khi một run đã bắt đầu,
`roster run`/`review`/`status` của run đó in một dòng nhắc đọc lại (mỗi lần đổi nhắc một lần).

Phiên chính dừng hỏi anh khi: card dừng `blocked` để hỏi; card hết 2 vòng sửa; roster báo sửa ngoài
`owns` hoặc HEAD bị đổi; review trả về lần hai cho cùng một việc; trước mọi commit hoặc push.

### Đổi người làm bằng lời

Đổi được bất cứ lúc nào trong phiên: phiên chính ghi `.roster/runs/<run>/run.json` (áp dụng cho mọi
lệnh sau đó) hoặc thêm cờ vào đúng một lệnh.

| Anh nói | Phiên chính làm |
|---|---|
| "dùng API" | `run.json` = profile `claude-api` (tốn tiền key trả phí) |
| "về lại sub", "bỏ API", "bỏ company" | xoá `run.json` |
| "dùng gateway công ty" | `run.json` = `["company-claude", "company-codex"]` |
| "dùng company, lỗi thì về sub" | `run.json` = `["company-claude", "company-codex", "claude-sub"]` |
| "để company làm việc tay chân" | profile của project làm việc đó (Acme: `company-hands`) |
| nêu tên một profile trong `.roster.json` của project | profile đó vào `run.json` |
| "card này dùng API" | `--provider claude-api` cho đúng lệnh đó |
| "card này / review này / lead dùng company codex" | `--engine codex --provider company-codex --model sol` cho đúng lệnh đó |
| "chỉ codex review", "review bằng codex thôi" | `run.json` có `"review": "codex-sub"`: card vẫn theo profile của run, mọi review (plan, card, final) ngồi ghế review của `codex-sub` theo mức; profile khác cũng được (`"review": "company-codex"`, `"review": "claude-api"`) |
| "mọi review của project dùng API" | `.roster.json` có `"review_profile": "claude-api"` (sửa giữa hai run): mọi run không có `review` trong `run.json` review trên profile đó |
| "review bằng Fable" | `roster review <card> --model fable` |
| "thêm advisor Astra", "review plan bằng cả Fable và Astra" | `roster review <lead card> --also codex-sub` (qua gateway: `--also company-codex`) |
| "review chéo bằng codex", "thêm reviewer codex" | `roster review <dev card> --also codex-sub` cho card anh nêu, không nêu thì card `security` |

Không có câu nào trong số đó thì roster chỉ dùng `claude-sub`.

## Mặc định: ai làm ghế nào

Nguồn thật là `roster.json`; `roster doctor` (và `roster init`) in bảng này cho đúng project và
profile đang dùng. Bảng dưới là của `claude-sub` (mặc định) và `codex-sub` lúc viết README.

| Ghế | `claude-sub` | `codex-sub` |
|---|---|---|
| lead | Opus 5.5 high | Sol 6.1 high |
| advisor (phản biện kế hoạch) | Fable 5.1 high | Astra high |
| reviewer judgment | Opus 5.5 high | Sol 6.1 high |
| reviewer pattern | Sonnet 5.5 high | Terra 6.1 high |
| reviewer security | Opus 5.5 xhigh | Sol 6.1 xhigh |
| review cuối run (`final`) | Opus 5.5 xhigh | Sol 6.1 xhigh |
| dev/tester junior | Haiku 5.5 medium | Luna high |
| dev/tester mid | Sonnet 5.5 high | Terra 6.1 high |
| dev/tester senior | Opus 5.5 high | Sol 6.1 high |
| dev/tester staff | Opus 5.5 xhigh | Sol 6.1 xhigh |
| dev/tester expert | Fable 5.1 high | Astra high |
| dev/tester chưa xếp hạng | Sonnet 5.5 high | Terra 6.1 high |
| card hoặc kế hoạch gắn `security` mà ghế là Fable | Opus 5.5 xhigh | (không đổi) |

Vì sao như vậy:

- **Model mạnh nhất chỉ ở chỗ cần nhất.** Anthropic khuyên bắt đầu với Opus 5.5, nâng effort trước
  khi đổi model, và chỉ lên Fable 5.1 khi Opus ở xhigh/max vẫn không đủ. Vì thế Fable chỉ ngồi
  `expert` (card đã trượt ở Opus xhigh) và `advisor`. Bên OpenAI tương tự: Sol 6.1 gần bằng Astra mà
  rẻ hơn, Astra cho việc khó nhất, Terra 6.1 cho việc thường, Luna cho việc rõ ràng. Cặp tương
  đương: Luna ↔ Haiku, Terra ↔ Sonnet, Sol ↔ Opus, Astra ↔ Fable. Giá API (1M token vào/ra): Luna
  $0.10/$0.50, Terra 6.1 $1/$5, Sol 6.1 $2/$10, Astra $10/$50; qua gói ChatGPT thì tính vào quota.
- **Dồn sức vào khâu kiểm:** advisor và review bảo mật được model hoặc effort cao nhất; người làm
  thì vừa đủ, trượt thì vòng sửa tự nâng hạng.
- **Fable tránh việc bảo mật:** Fable có bộ lọc an ninh mạng dễ chuyển yêu cầu sang Opus giữa chừng,
  khó đoán trong worker chạy không người. Quy tắc nằm ở `model_guards` (xem dưới).

Khi một model không làm được (hết quota, rate limit, model hay API lỗi, từ chối), roster chuyển sang
bước dự phòng ngay trong lần chạy đó: Fable → Opus → Sonnet, Opus → Sonnet, Haiku → Sonnet; bên
codex Astra → Sol, Sol → Terra → Luna, Terra ↔ Luna.

## Providers và profiles

**Provider** là đường vào (một lần đăng nhập hoặc một key). **Profile** là cách xếp người cho mọi
ghế qua một đường vào; profile cùng tên với provider của nó.

| Provider / profile | Đường vào | Ghi chú |
|---|---|---|
| `claude-sub` | đăng nhập gói Claude của `claude` | mặc định |
| `claude-api` | key Anthropic trả phí trong `ANTHROPIC_PAID_KEY` | chỉ khi anh bảo; không dùng `ANTHROPIC_API_KEY` vì `claude -p` sẽ ưu tiên nó thay gói |
| `codex-sub` | đăng nhập ChatGPT của `codex` | roster từ chối nếu codex đang đăng nhập bằng API key, vì sẽ tính tiền key đó |
| `company-claude`, `company-codex` | gateway công ty (gateway), key trong `GW_API_KEY` | chỉ khi anh bảo |
| `openrouter` | key OpenRouter, model rẻ chạy qua `pi` | `pi` không có sandbox |
| `openrouter-decisions` | cùng key OpenRouter, API decisions | chỉ dùng cho Jev |

Profile thêm: `fable` (như `claude-sub` nhưng lead dùng Fable), `ext` (dev dùng DeepSeek).

`"profile"` có thể là danh sách theo thứ tự ưu tiên, ví dụ `["claude-sub", "openrouter"]`: khi gói
đầu không làm được, cùng vai và cùng ghế chạy ở profile sau, xếp theo cách của profile đó. Profile
dự phòng mà project không cho phép thì bị bỏ qua. `--profile` và `run.json` thay cả danh sách.

Key không bao giờ ghi vào file: provider chỉ nêu tên biến môi trường (`key_env`), và chỉ tiến trình
worker nhận giá trị. Với `claude-sub`, roster gỡ `ANTHROPIC_API_KEY/AUTH_TOKEN/BASE_URL` khỏi worker.

## Jev

Jev (`typesafe/jev-1.13`, ghim bản `typesafe/jev-1.13-20260917`) không viết chữ, chỉ trả lời câu
hỏi có kiểu (có/không, chọn một) kèm xác suất, qua Decisions API của OpenRouter. Khoảng 1 giây và vài
phần nghìn xu mỗi lần. roster dùng Jev ở 3 chỗ:

| Việc | Gửi gì | Hỏi gì |
|---|---|---|
| **Xếp hạng card** (dev, tester) trước khi chạy | toàn bộ nội dung card | chọn junior/mid/senior/staff theo mô tả trong `staffing.choices`; hỏi 2 lần trong cùng lần gọi với thứ tự đảo, vì Jev nghiêng về phương án đứng đầu; khác nhau thì lấy hạng cao hơn |
| **Gate** (card dev vừa xong) | diff các file card đó sở hữu, cắt ở 60k ký tự | 9 câu có/không: `auth`, `infra`, `schema`, `money`, `deletion`, `facts`, `privacy`, `secrets`, `untrusted` (chạy chương trình ngoài trên dữ liệu người dùng, parse file họ upload); lấy xác suất cao nhất |
| **Chấm eval** (`roster eval`) | Result và Blockers của card review | mỗi lỗi cài sẵn một câu |

Gate: từ 0.5 trở lên là review judgment, trong khoảng 0.35–0.65 cũng tính judgment. Gate chỉ nâng
được mức review, không hạ dòng `review:` mà lead đã ghi. Card ghi lại `review`, `review_p` và
`review_on` (rủi ro bật cao nhất). Project tự thêm hoặc bỏ câu hỏi trong `.roster.json`:

```json
"gate": {"questions": {"contract": "Does this change remove, rename, or change the type … ?", "facts": null}}
```

Không có `OPENROUTER_API_KEY` hoặc project không cho `openrouter-decisions` thì roster bỏ qua Jev:
card chạy ở ghế mặc định của vai, mức review theo dòng `review:` trong card. Không gửi file ngoài
`owns`, không gửi biến môi trường; nhưng gate không lọc nội dung diff, nên file chứa secret mà card
sửa sẽ đi cùng diff.

Hỏi trực tiếp: `git diff | roster ask jev "Does this diff touch authentication?"` (in `answer: yes 0.97`).

## Card

Mẫu ở `templates/card.md`. `id` là tên card và trùng tên file, đặt theo phase: `<NN>-<slug>`, NN đếm
theo hàng chục theo thứ tự chạy (`10`, `20`, …) để chèn được card sau này (`25-`), các card cùng bước
chạy song song thêm chữ cái (`30a-`, `30b-`), slug nói card làm gì (`00-plan`, `10-adr`,
`30a-gateway-ratelimit`, `80-final-check`, `90-followup`). Card review là `<id>.review.md` (review
cuối `00-plan.final-review.md`): dấu `.` xếp sau tên card, nên review luôn nằm ngay dưới card của nó.
Run cũ dùng kiểu `L-1`, `A-1` hay `<id>-review.md` vẫn chạy bình thường và giữ cách đặt tên đó. Roster
nhận card review bằng `role:` (reviewer, advisor), không bằng tên.

Run đặt tên theo phase có `README.md` trong thư mục run, do roster viết lại sau mỗi `run`/`review`
và mỗi lần `roster status`: mọi card theo thứ tự kèm link, trạng thái, ai làm, kết luận review (link
tới card review), thời gian, chi phí, tổng, và lời nhắc nếu thiếu review cuối hay có file bị sửa
ngoài card. Không sửa tay file này. Mọi file của card trong
`.roster/runs/<run>/` mang cùng id: `cards/<id>.md` (card), `prompts/<id>.md` (prompt vai + luật
chung đã ghép, gửi cho worker), `logs/<id>.log` (mọi lần chạy), `cards/<id>.review.md` (card review
hoặc phản biện của nó).

Frontmatter: `id`, `role`, `status`, `updated`, `attempts`, `owns`; tuỳ
chọn `tags` (`security` cho card về xác thực, phân quyền, lỗ hổng), `tier` (ghim hạng, không bị nâng),
`sandbox: false` (tắt sandbox cho riêng card này, ví dụ render bằng trình duyệt headless). Các mục:
Goal, Read first, Edge cases, Definition of Done, Result, Blockers / Questions. Kết quả đọc từ Result
và Blockers của card, không đọc từ câu trả lời của worker.

roster tự lo những gì code làm được:

- Ghi `status`, `attempts`, `updated`; card mà worker bỏ dở thì đánh `failed`.
- **Diff riêng của card:** card dev chụp cây thư mục làm việc trước lần chạy đầu và sau lần chạy
  mới nhất (`base_tree`, `head_tree`, dựng bằng index tạm, không đụng index thật hay HEAD). Gate và
  reviewer dùng `git diff <base_tree> <head_tree> -- <owns>`, nên card sau không bị tính cả thay đổi
  card trước để lại ở cùng đường dẫn. Ở thư mục chứa nhiều repo (Acme), mỗi repo mà `owns` nằm
  trong có một cặp, ghi dạng `<repo>=<tree id>`.
- **Giới hạn:** lần chạy đầu cộng tối đa 2 vòng sửa; lần thứ 4 bị từ chối (exit 3). Lần chạy dừng
  `blocked` (để hỏi) không tính, và lần sau giữ nguyên hạng. Lần chạy làm xong việc rồi dừng `blocked`
  chỉ để chờ CI (`STATUS: blocked — waiting on …`) thì tính như `done`: review sau đó đòi sửa thì lần
  sau là vòng sửa và lên hạng, còn chạy lại chỉ để đọc kết quả CI thì không tính. Chạy lại card đã
  `done` khi chưa review nào đòi sửa (kiểm lại, hoặc nhận câu trả lời cho câu hỏi của nó) cũng không tính.
- **Vòng sửa:** nếu review mới nhất yêu cầu sửa, roster chép phát hiện vào card thành mục
  `## Fix round N — review findings` rồi nâng một hạng. Card đã `done` mà không review nào đòi sửa,
  chạy lại chỉ để kiểm lại (ví dụ card kiểm cuối sau khi code chỗ khác đổi), thì giữ nguyên hạng.
  Card `done` kèm câu hỏi mà câu trả lời thêm việc cũng vậy: phiên chính ghi câu trả lời vào card
  và chạy lại trước khi review, không nhờ reviewer đòi phần đó (sẽ thành vòng sửa, nâng hạng).
- **Log:** mọi lần chạy của card được ghi nối vào `.roster/runs/<run>/logs/<id>.log`;
  `roster status` cộng thời gian và chi phí của tất cả.

## Review

`roster review <dev card>` viết `<id>.review.md` cạnh card (chỉ được sửa chính nó) rồi chạy trên ghế:

- card gắn `security`, hoặc gate xếp `judgment` vì rủi ro bảo mật (`auth`, `privacy`, `secrets`,
  `untrusted`) → ghế `security` (Opus xhigh);
- còn lại → mức cao hơn giữa gate và dòng `review:` trong card; không có cả hai thì `judgment`;
  `review: none` thì bỏ qua, trừ khi gate hay `--level` đòi.

Review lần sau của cùng card chuyển kết quả cũ xuống mục `## Previous review`, và reviewer nói từng
phát hiện cũ đã sửa chưa. P0/P1 phải có đường xảy ra thật (input hay sự kiện mà card, project hay cách dùng bình
thường tạo ra); lỗi chỉ input gượng ép mới gây ra là P2. Phát hiện mà card ghi anh hay phiên chính đã chốt (hạ
mức, nhận, dời sang card sau) thì reviewer không nêu lại ở mức cao hơn. Muốn review chéo (Claude viết, Codex review cùng): `--also <profile>` thêm
reviewer ngồi ghế cùng mức của profile đó (`--also codex-sub` với card `security` là Sol xhigh),
chạy lần lượt (chạy cùng lúc thì hai lượt test đụng nhau ở DB test và Redis dùng chung), card riêng `<id>.review-<profile>.md`. Card qua khi mọi reviewer `approve`; vòng
sửa nhận phát hiện của mọi reviewer đòi sửa. **Ít thời gian hay quota:** `"card_reviews": "security"` trong
`run.json` thì chỉ card `security` được review riêng, `"none"` thì không card nào; final review khi đó đọc kỹ
từng card chưa có review riêng rồi mới soát cả run, và run nào cũng phải có final review. **Review chéo theo run** (anh chọn khi duyệt plan,
phiên chính hỏi): `"cross": true` trong `run.json` thì có thêm một người soát thuộc họ model khác,
chạy sau người soát chính (bảng `review.cross.profiles`): plan → advisor họ khác với lead (lead
Claude → Astra); card judgment/security → reviewer họ khác với người viết card (Claude viết →
Codex soát, và ngược lại); final review → reviewer họ khác với reviewer final chính. Card pattern
không có, để dành quota. Thiếu họ kia (project không cho, chưa đăng nhập,
hết quota) thì roster bỏ qua với một dòng ghi chú, review chính quyết định; `--no-cross` tắt cho
một lần. Chưa bật tự động: chờ eval cho thấy reviewer codex bắt
được lỗi mà Claude bỏ sót. Reviewer soi 6 mặt: đúng đắn, bảo mật (kể cả dữ liệu cá nhân), dữ liệu,
performance, phạm vi, test sẽ chập chờn (phụ thuộc thời gian hay trạng thái dùng chung). Như `run`, `review` nhận `--profile`, `--engine`, `--provider`, `--model`,
`--effort` cho riêng lệnh đó.

**Review cuối run:** review từng card chỉ so card đó với chính nó, nên lỗi nằm giữa các card (tên
biến, topic, mã lỗi lệch nhau; code lệch ADR; luồng đi qua nhiều card; việc không card nào nắm)
không ai thấy. Khi mọi card sửa code đã approve, `roster review <lead card> --final` chạy một
reviewer trên ghế `final` (Opus xhigh), đọc cả diff của run cùng Goal của lead, các ADR và Result
từng card, viết `<id>.final-review.md`. Nó làm hai lượt: tự soi trước mà chưa đọc review của từng
card (không bị neo; phiên chính tự bỏ những gì đã biết), rồi mới đọc các review và vòng sửa để
kiểm mỗi lỗi đã sửa có được sửa ở mọi chỗ cùng dạng, kể cả card khác, và mỗi finding chưa sửa
(thường là P2) có đúng mức theo bảng không: lỗ hổng bảo mật bị xếp P2 thì nêu lại với đúng mức.
Nó chỉ chạy kiểm tra để xác
nhận một nghi vấn, không chạy lại toàn bộ. P0/P1 của nó phải sửa trong vòng bổ sung duy nhất của
run: một card, hoặc khi việc sửa trải nhiều vùng thì vài card có `owns` không chồng nhau (`90a-…`,
`90b-…`), vì một dev và một review ôm hai chục việc không liên quan thì làm việc nào cũng kém. Các
card đó chỉ chạy song song khi không card nào build, dựng hay kiểm thứ card khác đang sửa (build
image từ source, test cả repo); còn lại xếp thứ tự bằng `after:`;
`roster status` nhắc khi run đã xong mà chưa có review cuối. Run chỉ một card, hoặc kế hoạch nhỏ
(tối đa 2 card pattern), không cần review cuối: review của từng card đã đọc hết. `--also` cũng dùng được ở đây.

`roster review <lead card>` chạy advisor trên ghế `plan` của profile đang dùng, viết
`<id>.review.md`. Muốn thêm ý kiến từ model khác: `--also <profile>` (lặp được) thêm advisor ngồi
ghế `plan` của profile đó, ví dụ `--also codex-sub` là Astra high. Các advisor chạy song song trong
cùng một lệnh, mỗi người một card `<id>.review-<profile>.md` và không đọc kết luận của nhau. Phiên
chính sửa phát hiện P0/P1 của mọi advisor và đưa anh xem từng kết luận; nếu chạy lại lead, roster
chép phát hiện của mọi advisor đòi sửa vào card lead. Provider của profile thêm phải nằm trong `allow_providers` của project, nếu
không roster từ chối trước khi chạy advisor nào.

## Chạy song song

Mỗi `roster run` / `roster review` là một tiến trình, nên phiên chính có thể chạy nhiều lệnh nền
cùng lúc như gọi subagent. Trong lúc chạy, card và `owns` của nó nằm trong `.roster/active/`:

- card có `owns` trùng card đang chạy (hoặc chính nó đang chạy) bị từ chối trước khi bắt đầu
  (exit 2, "not started");
- khi kiểm `owns`, thay đổi nằm trong `owns` của card chạy cùng lúc được tính là của card đó;
  thay đổi ngoài `owns` của mọi card thì card nào đang chạy cũng bị bắt, trừ khi worker (claude)
  của một card chạy cùng lúc đã gọi tool sửa đúng file đó còn worker của card này không nhắc tới:
  khi đó chỉ card kia bị bắt (kết quả ghi "changed by a card alongside, not by this worker").

Card dùng chung thứ ngoài file (database, port, dev server, render nặng) phải được lead xếp nối
nhau bằng `after:` trong danh sách Result của card lead (card không có trường `after:`). File sinh ra trong lúc chạy (cache, log, coverage) phải nằm trong `.gitignore`.

## Worker được làm gì

- **claude:** `bypassPermissions` (không có người duyệt), nhưng luôn bị chặn
  `git commit/push/reset/rebase`, mọi lệnh đụng index hay working tree (`git add/stash/checkout/
  switch/restore/rm/clean`) và `pkill`/`killall` (codex không có danh sách chặn: luật ghi trong
  prompt), và trừ khi project, profile, vai hoặc card ghi `sandbox: false`,
  chạy trong sandbox của Claude Code: lệnh shell chỉ ghi được trong project và thư mục tạm, vẫn tới
  được database trên localhost. Sandbox chỉ áp cho lệnh shell, không áp cho công cụ sửa file.
  Toolchain cần ghi cache ngoài project hoặc kiểm chứng chỉ TLS của macOS thì không chạy được trong
  sandbox: Go báo `operation not permitted` ở `~/Library/Caches/go-build` và lỗi x509 khi tải module
  (thử ngày 2026-10-11). Project kiểu đó đặt `"sandbox": false` trong `.roster.json`.
- **codex:** với sandbox thì `-s workspace-write` có mạng; không thì theo `~/.codex/config.toml`.
- **pi:** không có sandbox; `doctor` và `--dry-run` có cảnh báo.
- **Lượt chạy bị dừng từ bên ngoài** (giết tiến trình, máy treo) hoặc engine không làm được (phiên
  đăng nhập hết hạn, hết quota, API lỗi, sau khi đã thử hết fallback): card còn `doing`, `roster status`
  ghi "not running: its last run was cut off". Lần chạy lại giữ hạng và không tính là vòng sửa.
- **Sau mỗi lần chạy, mọi engine:** file sửa ngoài `owns` (kể cả file bị ignore như `.env`) hoặc
  HEAD bị đổi bởi một lệnh git commit/reset/rebase/checkout/… của worker thì card `failed`; HEAD đổi
  mà worker không chạy lệnh nào như vậy (phiên chính commit card khác trong lúc card chạy) thì tóm
  tắt ghi `HEAD moved meanwhile, not by this worker` và card không fail. File bị ignore mà công cụ build ghi lại mỗi lần chạy (ví dụ
  `web/*.tsbuildinfo`, `web/next-env.d.ts`) thì khai vào `shared` của `.roster.json`. Phiên chính xác nhận không phải lỗi của worker (anh tự sửa file đó,
  một phiên khác) thì `roster accept <card> "<lý do>"` trả card về trạng thái worker đã báo; lần
  dừng `blocked` khi đó không tính là vòng sửa. Thư mục chứa nhiều repo cạnh nhau thì kiểm từng repo. Ở đó các
  ticket và phiên khác làm song song, nên file đổi ở repo mà card không sở hữu đường dẫn nào chỉ
  tính cho worker khi chính lệnh hoặc lần sửa của worker nhắc tới nó (với claude chỉ đọc input
  của tool, không đọc output; lệnh chỉ đọc như Read/Grep, `cat`, `stat`, `git diff`, `sed` không
  `-i` không tính, và lệnh chạy sau lần sửa cuối của file cũng không tính). Còn lại thì tóm tắt ghi `changed meanwhile … not by this worker`
  và card không fail. HEAD cũng vậy: HEAD đổi ở repo đó chỉ tính cho worker khi một lệnh của nó
  vừa chạy git commit/reset/rebase/checkout/… vừa nhắc tới repo; không thì ghi `HEAD moved
  meanwhile`. Worktree bị xoá trong lúc card chạy thì ghi `removed meanwhile`; chỉ fail khi đó là
  repo card sở hữu đường dẫn hoặc lệnh của worker xoá nó.
- **Worker không chịu thoát:** card đã xong mà tiến trình còn chạy quá 2 phút (thường do một lệnh
  con treo) thì roster dừng nó cùng mọi thứ nó khởi động; tóm tắt ghi `stopped`. Ctrl-C cũng dừng
  worker.
- **Mac không ngủ giữa chừng:** trên macOS, roster giữ máy thức (`caffeinate -i -s`; `-s` chỉ có tác dụng khi cắm sạc) trong lúc worker
  chạy, vì phiên chính ngồi chờ thì máy ngủ theo thời gian rảnh và worker ngủ theo. Gập máy thì vẫn ngủ.
  Máy chạy pin hay bật Low Power Mode thì `roster run`/`review` in `# warning: this Mac is …` trước khi chạy:
  build, diễn tập, số đo chậm vài lần và có thể fail chỉ vì thế.
- **Worker không gọi worker:** worker đọc `CLAUDE.md`/`CLAUDE.local.md` của project, nên thấy cả
  `session.md`. Roster đánh dấu tiến trình worker (`ROSTER_WORKER`) và từ chối `roster run`/`review`
  gọi từ bên trong; đầu `session.md` cũng dặn worker bỏ qua file đó.
- **Luật của project thắng:** worker coi CLAUDE.md, AGENTS.md và các file luật chúng trỏ tới là chỉ
  thị cao hơn prompt vai, và dừng `blocked` nếu card đòi điều luật cấm. Codex chỉ tự nạp
  `AGENTS.md`: project chỉ có `CLAUDE.md` (như svp) thì prompt của worker codex có thêm một dòng bảo
  đọc `CLAUDE.md` trước khi làm. Luật chung của anh tới codex qua `~/.codex/AGENTS.md`.
- **Ngân sách:** provider có thể đặt `max_budget_usd`; hiện không đặt, vì cắt ngang lúc đang chạy
  tốn hơn là tiết kiệm.

## Cấu hình

Thứ tự trộn: `roster.json` (chung) < `.roster.json` gần nhất từ thư mục hiện tại trở lên < `run.json`
của run < cờ dòng lệnh. Dict trộn theo từng khoá; giá trị khác (chuỗi, danh sách) thì lớp sau thay.

**`roster.json`:**

| Khoá | Ý nghĩa |
|---|---|
| `profile` | profile mặc định (hoặc danh sách theo thứ tự ưu tiên) |
| `roles` | vai → lớp `judgment` hoặc `pattern` |
| `providers` | đường vào: `api` (`anthropic`, `openai`, `decisions`), `base_url`, `key_env`, `auth`, `codex_provider`, `pi_provider`, `models` (alias → id thật) |
| `gate` | model và `questions` của gate, `threshold` |
| `staffing` | model, `roles` được xếp hạng, `question`, `choices` (mô tả từng hạng), `floor` theo tag |
| `review.borderline` | khoảng xác suất được tính là judgment |
| `model_guards` | giữ một model khỏi vai hoặc tag, `instead` là ai ngồi thay |
| `profiles` | mỗi profile: `judgment`, `pattern`, `overrides` (theo vai), `tiers`, `review` (`judgment`, `pattern`, `plan`, `security`, `final`), `fallback`, `sandbox`, `extends` |

**`.roster.json` của project** thường chỉ có: `allow_providers`; `sandbox: false` nếu công cụ của
project bị sandbox chặn; `profile` nếu muốn ghim; `profiles` riêng (ví dụ `company-hands`); câu hỏi
gate riêng; mô tả hạng riêng; `shared` là các đường dẫn mà phiên khác hay chính anh cũng sửa, xoá,
commit, amend trong lúc card chạy (Acme: mọi folder không phải code, như `plans/`, `docs/`,
`infra/`, ghi chép của mọi ticket). Ở đó thay đổi ngoài `owns` và HEAD đổi chỉ tính cho worker khi
chính lệnh của nó nhắc tới, và `roster status` không coi là sửa sau run. Không chép bảng mặc định
vào đây, nếu không project sẽ không nhận được thay đổi của `roster.json` sau này.

**Tài nguyên dùng chung giữa các project và worktree.** `owns` chỉ chặn hai card cùng project sửa
một file. Cluster k3d, stack compose, port cố định hay một lần build nặng thì nằm ngoài project:
hai worktree của một repo (svp và `svp-web`) hay hai project khác nhau vẫn có thể giẫm lên nhau.
Khai báo các tài nguyên đó trong `.roster.json` của project, mỗi tên kèm một dòng mô tả:

```json
"resources": {"k3d-svp": "cluster k3d svp và registry của nó", "compose": "stack compose của repo"}
```

Card dùng tài nguyên nào thì ghi `uses: [k3d-svp]` (lead được roster đưa danh sách này và tự ghi;
card review thừa hưởng `uses` của card dev). Tên phải có trong `resources`, gõ sai là exit 2. Trong
lúc card chạy, roster giữ các tên đó trong sổ chung của cả máy (`~/.local/state/roster/uses/`), và
từ chối (exit 2, nêu card đang giữ) mọi card khác ở bất kỳ project hay worktree nào cần cùng tên.
Hai worktree dùng chung tên tài nguyên khi `.roster.json` của chúng khai báo giống nhau.

**Cấu hình mẫu.** Một repo, chỉ dùng gói Claude và cho Jev đọc card, diff (ticket-booking):

```json
{"allow_providers": ["claude-sub", "openrouter-decisions"]}
```

Thư mục nhiều repo, công cụ bị sandbox chặn, một runtime dùng chung giữa các worktree và các file
build mà mọi card đều ghi lại (svp):

```json
{
  "allow_providers": ["claude-sub", "openrouter-decisions"],
  "sandbox": false,
  "resources": {"svp-runtime": "cluster k3d, stack compose và các port cố định của svp"},
  "shared": ["backend/.env", "frontend/*.tsbuildinfo", "frontend/next-env.d.ts"]
}
```

`run.json` của một run (đặt cạnh `cards/`, phiên chính ghi khi anh nói): review chéo, review trên key
trả phí, chỉ review riêng card security:

```json
{"cross": true, "review": "claude-api", "card_reviews": "security"}
```

| Engine | Chạy | Dùng với |
|---|---|---|
| `claude` | `claude -p` | `claude-sub`, hoặc provider có `api: anthropic` |
| `codex` | `codex exec` | provider có `api: openai` và `codex_provider` (`openai` có sẵn, hoặc khai trong `~/.codex/config.toml`) |
| `pi` | `pi -p` | provider có `pi_provider` |
| `http` | một lần gọi API | provider có `base_url` và `key_env`; chỉ cho `roster ask`, `run` chỉ in thử |

## Khi có model mới

Ví dụ Fable 5.5 hay Opus 6 ra mắt. Ghế chỉ tham chiếu alias (`fable`, `opus`), nên:

1. Sửa id trong `models` của các provider dùng nó (`claude-sub`, `claude-api`, `company-claude`),
   ví dụ `"fable": "claude-fable-5-5"`. Muốn giữ cả hai thì thêm alias mới (`"fable55": …`).
2. `roster doctor --live`: provider có phục vụ id đó không, gọi thử được không.
3. `roster eval <role> --model <alias>` so với model đang ngồi ghế; `roster eval gate` nếu đổi Jev.
4. Đọc hướng dẫn của hãng rồi quyết định ghế. Ví dụ Fable mới mạnh hơn hẳn Opus thì có thể dời
   `staff` hoặc `lead` sang Fable; xem lại `model_guards` nếu bộ lọc của model mới thay đổi.
5. Commit; `roster doctor` in lại bảng ghế.

Model đang ghim id cụ thể (`claude-opus-5-5`, `gpt-6.1-sol`, …) chứ không dùng tên tự cập nhật, để
model không đổi ngầm và kết quả eval còn so sánh được.

## Lệnh

| Lệnh | Việc |
|---|---|
| `roster run <role> <card> [--skip-plan-review] [--dry-run]` | chạy một card; một dòng tóm tắt, log đầy đủ trong `.roster/runs/<run>/logs/` |
| `roster review <card> [--level L] [--final] [--also P] [--dry-run]` | card dev: review thay đổi; card lead: advisor phản biện kế hoạch, `--final` review cả run; `--also` thêm reviewer/advisor của profile P |
| `roster status [run]` | mỗi card một dòng: ai làm, hạng, review, trạng thái, thời gian, chi phí (token với worker không có giá, như codex); cộng tổng; các P2 còn lại trong review cuối |
| `roster stats [--project <root>] [--since YYYY-MM-DD] [--import]` | đọc sổ sự kiện chung của máy (`~/.local/state/roster/events.jsonl`: mỗi lần chạy card/review/critique, mỗi kết quả gate, mỗi `accept`/`fixed`, của mọi dự án; còn lại khi `.roster/` mất): giờ và chi phí theo dự án, theo vai và ghế, review bắt được gì theo loại, gate p so với kết quả review. `--import` thêm lịch sử có từ trước sổ, đọc từ log và card của dự án đang đứng |
| `roster init [--profile P]`, `build`, `remove` | bật roster cho project, tạo lại agent, gỡ sạch |
| `roster doctor [--profile P] [--live] [-v]` | tóm tắt: công cụ, đăng nhập, provider, Jev, ai ngồi ghế nào, còn lỗi gì; `--live` gọi thử mỗi model; `-v` in từng bước kiểm, id model, chuỗi dự phòng và lệnh của worker |
| `roster ask <model[@provider]> "prompt"` | một lần gọi HTTP, không công cụ (hỏi ý kiến, hỏi Jev) |
| `roster gate <card>` | hỏi lại gate cho một card |
| `roster fixed <card> "<finding>: <đã sửa gì>"` | phiên chính tự sửa một lỗi nhỏ đã chỉ rõ cách sửa (vài dòng trong `owns` của card đã xong): ghi vào card mục `## Main session fixes`, dời `head_tree`; không tính vòng sửa, không cần review lại (final review / final check đọc nó) |
| `roster accept <card> "<lý do>"` | card bị kiểm `owns`/HEAD đánh `failed` nhầm: trả về trạng thái worker đã báo (`blocked` không tính vòng sửa) |
| `roster label <card> --gate risky\|plain --tier T` | giữ một card thật làm ca có nhãn trong eval của project |
| `roster eval <role> [--case C] [--trials N]` | chấm vai trên bộ eval; `eval gate`, `eval staffing`, `eval judge` cho Jev |

`run`, `review`, `eval` nhận `--profile`, `--engine`, `--provider`, `--model`, `--effort`; `doctor` nhận `--profile`.

## Eval

- `evals/<role>/<case>/`: repo `seed/`, `card.md` và `grade.py` mà worker không thấy. Mỗi lượt chạy
  trên bản sao mới của seed, qua đúng runner như `run`, không dự phòng, nên điểm thuộc về model được
  gọi. So sánh: `roster eval reviewer --model fable --trials 3` rồi `--model opus`.
- `evals/gate/` và `evals/staffing/`: diff và card có nhãn để đo Jev; project thêm ca thật của mình
  bằng `roster label` (lưu card như lúc chưa làm, vào `.roster/evals/` của project).
- Ca có `judge.json` được Jev chấm theo từng lỗi cài sẵn; `roster eval judge` đo chính Jev.
- Kết quả lưu ở `evals/<…>/results/<ngày>-<model>.json`.

## Trong repo

| Đường dẫn | Nội dung |
|---|---|
| `bin/roster` | điểm vào CLI |
| `lib/roster/` | `config` (trộn cấu hình, chọn người), `engines` (dựng lệnh), `runner` (chạy và kiểm card), `staffing`, `gate`, `review`, `active` (chạy song song), `status`, `doctor`, `project` (init/remove), `evals`, `judge`, `http_call`, `card` |
| `roles/` | prompt từng vai |
| `templates/` | mẫu card và luật chung cho mọi worker |
| `session.md` | hướng dẫn cho phiên chính (project import qua `CLAUDE.local.md`) |
| `roster.json` | cấu hình chung |
| `evals/` | bộ eval và kết quả |
| `tests/` | test (`python3 -m unittest`) |
