# roster

> **English summary.** roster turns one Claude Code (or Codex) session into the coordinator of a
> small team of AI workers with fixed roles: a lead plans the work as task cards, an advisor
> critiques the plan, developers each take a card in a fresh process, a reviewer checks each change,
> and a tester checks the whole. Every role can run on a different model or provider, and whatever
> can be checked in code (owned paths, git history, line limits, run order, project checks, budget)
> is checked by roster rather than trusted to the model. Python 3.11+, standard library only.
> The documentation below is in Vietnamese; the role prompts and code are in English.
> MIT licensed.

**roster biến một phiên Claude Code (hoặc Codex) thành người điều phối một nhóm AI có vai rõ ràng**: một AI lên
kế hoạch, một AI khác phản biện kế hoạch, nhiều AI làm từng phần việc, một AI khác review từng phần,
một AI kiểm cuối. Mỗi việc chạy trong một tiến trình riêng với context sạch, và những gì kiểm được
bằng code thì roster kiểm bằng code, không dựa vào lời hứa của model.

## Vì sao cần

Một phiên Claude làm từ đầu tới cuối một việc lớn thường gặp ba vấn đề:

- **Tự soát code của chính mình** thì khó thấy lỗi của mình.
- **Phiên càng dài càng quên**, chi tiết đầu việc bị trộn hoặc lẫn với cuối việc.
- **Không có chốt chặn:** model có thể sửa lan ra ngoài phạm vi, tự commit, sửa mãi một lỗi không xong,
  và không ai đo nó tốn bao nhiêu.

## roster làm gì

- **Chia việc thành card.** Mỗi card là một file Markdown: mục tiêu, các trường hợp cần lường trước,
  điều kiện xong (chạy được để kiểm), và `owns`: những file card đó được sửa.
- **Mỗi vai một prompt cố định** trong `roles/`: `lead` lên plan, `advisor` phản biện plan, `dev` làm,
  `reviewer` review, `tester` chạy test. Bước chỉ người làm được (tạo tài khoản, điền key) là card
  `human`.
- **Ba tầng soát:** phản biện plan trước khi code, review từng card sau khi làm, và review cuối cho
  những gì nằm giữa các card. Lỗi P0/P1 phải sửa xong mới đi tiếp.
- **Chốt chặn bằng code:** card sửa file ngoài `owns`, tự đổi git history hay hết 2 vòng sửa thì bị dừng;
  không review thì không có review cuối; hai card dùng chung một port hay một cluster thì chạy lần lượt.
- **Đúng model cho đúng việc:** ai ngồi ghế nào là cấu hình (engine `claude`, `codex` hay `pi`; gói hay
  key nào trả tiền; model; effort). Việc vặt cho model rẻ, việc tiền, bảo mật, hạ tầng cho model mạnh;
  card trượt review thì tự lên hạng. Mặc định dùng gói Claude, review có thể chuyển sang Codex.
- **Theo dõi được:** `roster status` cho từng card ai làm, bao lâu, tốn bao nhiêu, review nói gì;
  `roster watch` báo tiến độ trong lúc chạy; `roster stats` thống kê qua mọi dự án.

**Khi nào nên dùng:** việc lớn (vài card trở lên) hoặc rủi ro (tiền, auth, dữ liệu, hạ tầng). Việc nhỏ,
sửa nhanh hay khám phá thì dùng Claude Code bình thường sẽ nhanh hơn: roster chậm hơn vì soát kỹ hơn.

## Cài đặt

Python 3.11+, chỉ dùng thư viện chuẩn. Cần `claude` (đăng nhập gói Claude) hoặc `codex` (đăng nhập
ChatGPT, xem [chỉ có Codex](#chỉ-có-codex)); `pi` và `OPENROUTER_API_KEY` (cho [Jev](docs/jev.md),
model nhỏ chấm rủi ro) là tuỳ chọn. Không có Jev, card chạy ở hạng `mid` (card `security` hay `review: judgment` từ `senior`)
và mức review theo dòng `review:` của card.

```bash
git clone <địa chỉ repo roster> ~/tools/roster
ln -s ~/tools/roster/bin/roster ~/.local/bin/roster
roster doctor              # CLI, đăng nhập, key, model mỗi provider có thật không, ai ngồi ghế nào
python3 -m unittest        # chạy ở thư mục repo
```

Provider chỉ máy bạn dùng (gateway của công ty, key riêng) khai trong `~/.config/roster/roster.json`,
không sửa `roster.json` của repo: [config riêng của máy](docs/providers.md#config-riêng-của-máy).

## Bật cho một project

```bash
cd my-project
roster init     # tạo .roster.json và agent trong phiên, in bảng "ai làm ghế nào" và việc còn lại
```

Rồi làm theo những gì `init` in ra:

1. **Giữ file của roster ngoài git:** `.roster/`, `.roster.json`, `.claude/agents/roster-*.md`,
   `CLAUDE.local.md` vào `.git/info/exclude` (repo khách) hoặc `.gitignore` (repo của mình). Log trong
   `.roster/` chứa toàn bộ phiên làm việc của worker; `roster doctor` báo lỗi khi còn file nào git sẽ commit.
2. **Cho phiên chính biết roster:** `echo '@~/tools/roster/session.md' >> CLAUDE.local.md` (đúng đường dẫn bạn cài),
   rồi cho phép import file ngoài khi Claude Code hỏi.
3. **Quyết định dữ liệu được đi đâu:** `allow_providers` trong `.roster.json` bắt đầu chỉ với
   `claude-sub`. Thêm khi cần:
   - `openrouter-decisions`: cho Jev đọc card và diff;
   - `claude-api`: có thể dùng key trả phí;
   - provider riêng của máy (ví dụ gateway công ty), khi project đó cho phép.

   Provider không có trong danh sách thì roster từ chối gửi, kể cả khi được bảo bằng prompt.
4. `roster doctor` (`--live` gọi thử mỗi model một lần), rồi mở phiên Claude Code mới (hoặc Codex,
   [chỉ có Codex](#chỉ-có-codex)).

Mẫu `.roster.json` cho một repo và cho thư mục nhiều repo: [cấu hình](docs/config.md#mẫu).

### Chỉ có Codex

`roster init --profile codex-sub` cho một project mà mọi ghế chạy trên `codex` và `allow_providers`
chỉ có `codex-sub`. Không provider Claude nào được phép thì phiên chính là Codex CLI:

- `init` ghi `AGENTS.override.md` thay cho bước `CLAUDE.local.md`. Codex không có `@import`, và file
  này thay `AGENTS.md` cùng thư mục, nên nó dặn Codex đọc `AGENTS.md` (hoặc `CLAUDE.md`) của project
  rồi đọc `session.md`. Đã có `AGENTS.override.md` của bạn thì `init` không đụng tới, chỉ in dòng cần
  thêm. Giữ file đó ngoài git như các file khác của roster.
- Mở Codex với quyền đầy đủ (`codex --sandbox danger-full-access`): roster ghi trạng thái ngoài
  project (`~/.local/state/roster/`) và tự chạy các worker `codex`.
- Chi phí hiện `$?` vì codex chạy theo quota gói ChatGPT; `roster status` ghi số token.
`roster remove` gỡ đúng những gì `init` tạo ra và giữ lại `.roster/runs`.

## Dùng hằng ngày

Trong phiên Claude Code của project, **chỉ khi bạn nói "dùng roster …"** thì phiên chính mới đi qua
roster; hỏi đáp, đọc code, sửa nhỏ thì vẫn như Claude bình thường. Khi đã dùng, phiên chính đọc rồi làm
theo `docs/session-flow.md`:

```mermaid
flowchart TD
    ask(["Bạn: dùng roster cho …"]) --> lead["① lead: đọc code, chia việc thành card<br/>owns · after · review: judgment / pattern / none"]
    lead --> qs{"lead hỏi Q1, Q2… kèm đề xuất?"}
    qs -- có --> answer["phiên chính hỏi bạn từng vòng, ghi A1, A2…<br/>còn Q chưa có A: roster giữ mọi card dev"]
    answer -- "đáp án đổi bộ card" --> lead
    answer -- "đổi vài dòng: phiên chính sửa card" --> pcheck
    qs -- không --> pcheck["roster kiểm plan, không model<br/>after · owns · DoD · Definitions"] --> critique{"② critique plan (advisor)"}
    critique -- revise --> edit["phiên chính sửa card"] --> critique
    critique -- approve --> stop(["③ DỪNG: bạn duyệt plan"])
    stop --> dev["④ card dev: Jev chọn hạng, tối đa 3 card song song<br/>roster kiểm owns, git history, số vòng"]
    human[["card human: bạn tự làm<br/>tài khoản, key, lệnh chạm cloud"]] -.->|"after:"| dev
    dev --> after["roster kiểm sau lượt chạy, không model<br/>limits · checks của project · evidence<br/>có lỗi → đúng worker sửa một lần"]
    after --> gate["gate Jev đọc diff → judgment / pattern"]
    gate --> review{"⑤ review card<br/>(bỏ khi card_reviews, trừ card security)"}
    review -- changes-requested --> fix["⑥ vòng sửa: chạy lại ở hạng cao hơn, tối đa 2"] --> dev
    review -- approve --> more{"còn card?"}
    more -- còn --> dev
    more -- hết --> final{"⑦ final review: cả run như một khối<br/>đọc kỹ từng card chưa review riêng"}
    final -- "P0/P1 (+ P2 muốn sửa)" --> follow["card 9x: sửa, review như thường"] --> check
    final -- approve --> check{"final check (tester)"}
    check -- "gate FAIL" --> refix["sửa theo phát hiện, kiểm lại (không tính vòng sửa)"] --> check
    check -- "gate PASS" --> report(["⑧ roster status · retro → bạn quyết commit, push"])
```

- ③ là chỗ dừng bắt buộc duy nhất khi mọi thứ suôn sẻ. Model nào ngồi từng ghế: [ai làm ghế nào](docs/seats.md).
- Phiên chính gọi các bước bằng `roster run` / `roster review`. Jev xếp hạng và gate thì roster tự làm
  bên trong `roster run dev`; phát hiện của review được roster tự chép vào card ở vòng sửa.
- Muốn đổi người làm (dùng API, dùng codex review, chỉ review cuối, …) thì nói bằng lời:
  [bảng câu nói](docs/seats.md#đổi-người-làm-bằng-lời).
- Trong lúc run chạy, phiên chính không tự sửa code, cấu hình hay tài liệu của sản phẩm: mọi thay đổi đi
  qua card và review, trừ sửa nhỏ đã chỉ rõ cách sửa (`roster fixed`). `roster status` liệt kê file bị
  sửa sau khi card cuối kết thúc mà không card nào làm (ở thư mục nhiều repo: chỉ trong đường dẫn mà
  card của run sở hữu).
- Việc của một card mà vẫn làm ngoài roster (ở phiên chính, sub agent riêng, tay) thì ghi ngay vào
  card đó bằng `roster done`: card thành `done`, `roster status` hiện `outside roster`, review riêng
  hoặc review cuối đọc đúng commit/PR được nêu. Card chưa chạy mà đường dẫn nó sở hữu đã bị đổi sau khi
  viết (commit ở nhánh của nó hay ở main, hoặc sửa chưa commit) thì `roster status` hiện `owns changed
  since written`, và lần chạy đầu ghi các thay đổi đó vào card cho worker.
- Phiên chính **dừng hỏi bạn** khi: card dừng `blocked` để hỏi; card hết 2 vòng sửa; roster báo sửa
  ngoài `owns` hoặc HEAD bị đổi; review trả về lần hai cho cùng một việc; tới card `human`; trước mọi
  commit hoặc push.
- Phiên chính luôn nạp `session.md`, chỉ khoảng 1 KB: khi nào dùng roster, và đọc `docs/session-flow.md`
  trước lệnh roster đầu tiên của phiên hay sau khi compact. Flow đổi sau khi run đã bắt đầu thì
  `roster run`/`review`/`status` của run đó nhắc đọc lại một lần.

## Lệnh

| Lệnh | Việc |
|---|---|
| `roster run <role> <card> [--skip-plan-review] [--dry-run]` | chạy một card; một dòng tóm tắt, log đầy đủ trong `.roster/runs/<run>/logs/` |
| `roster review <card> [--level L] [--final] [--also P] [--dry-run]` | card dev: review thay đổi; card lead: advisor phản biện kế hoạch, `--final` review cả run; `--also` thêm reviewer/advisor của profile P |
| `roster status [run]` | mỗi card một dòng: ai làm, hạng, review, gate, trạng thái, thời gian, chi phí; tổng; P2 còn lại; card chưa review; review cuối còn thiếu |
| `roster watch [run] [--every MIN]` | một dòng cho mỗi thay đổi của card trong run (bắt đầu, xong kèm verdict hay gate, dừng vì sao), và cứ MIN phút (mặc định 10) một dòng cho mỗi card đang chạy: đã bao lâu, đang làm gì. Phiên chính chạy nó dưới monitor để tự báo tiến độ |
| `roster stats [--project <root>] [--since D] [--import]` | thống kê từ sổ sự kiện chung của máy ([eval và thống kê](docs/eval.md)) |
| `roster draft <slug> --from <file>…` | tạo run mới có card lead trỏ vào file ticket hay spec project đã có; phiên chính viết nốt phần file không nói được (phạm vi, ràng buộc, worktree) rồi chạy lead |
| `roster explore <slug> --target <nơi>` | tạo run có một card tester dùng sản phẩm như người dùng (theo `feature_map` nếu có), báo từng lỗi tái hiện được kèm bằng chứng; không sửa gì, phiên chính biến P0/P1 thành card dev |
| `roster followup [run]` | gom P2 còn lại của các review mới nhất thành một card dev `9N-p2-followup` sở hữu các file chúng nêu (chỉ viết card, không chạy) |
| `roster retro [run]` | một run nhìn lại: chi phí, card cần vòng sửa, lần blocked, phiên chính sửa tay, finding theo loại, và loại lỗi đã gặp ở run trước (nên thành check) |
| `roster lessons [--since RUN] [--min-runs N]` | loại lỗi quay lại qua nhiều run của project (theo nhãn reviewer ghi, hoặc đoán từ chữ với finding cũ), kèm ví dụ và cách thường chặn được bằng code ([review](docs/review.md#loại-finding-và-roster-lessons)) |
| `roster init [--profile P]`, `build`, `remove` | bật roster cho project, tạo lại agent, gỡ sạch |
| `roster doctor [--profile P] [--live] [-v]` | công cụ, đăng nhập, provider, Jev, ai ngồi ghế nào, còn lỗi gì; `--live` gọi thử mỗi model; `-v` in từng bước kiểm |
| `roster ask <model[@provider]> "prompt"` | một lần gọi HTTP, không công cụ (hỏi ý kiến, hỏi Jev) |
| `roster gate <card>` | hỏi lại gate cho một card |
| `roster fixed <card> "<finding>: <đã sửa gì>"` | phiên chính tự sửa một lỗi nhỏ đã chỉ rõ cách sửa: ghi vào `## Main session fixes`, dời `head_tree`; không tính vòng sửa, không review lại (final review / final check đọc nó) |
| `roster done <card> "<PR/commit; đã kiểm gì>" [--review "<ai review, ở đâu>"]` | việc của card đã làm ngoài roster: ghi vào `## Done outside roster`, đặt `done`; có `--review` thì card không còn trong danh sách chưa review |
| `roster accept <card> "<lý do>"` | card bị kiểm `owns`/HEAD đánh `failed` nhầm: trả về trạng thái worker đã báo |
| `roster label <card> --gate risky\|plain --tier T` | giữ một card thật làm ca có nhãn trong eval của project |
| `roster eval <role> [--case C] [--trials N]` | chấm vai trên bộ eval; `eval gate`, `eval staffing`, `eval judge` cho Jev |

`roster watch` chạy mãi tới khi bị dừng; `run`, `review`, `eval` nhận `--profile`, `--engine`, `--provider`, `--model`, `--effort`; `doctor` nhận `--profile`.

## Tài liệu chi tiết

| Tài liệu | Nội dung |
|---|---|
| [docs/architecture.md](docs/architecture.md) | các module, dữ liệu, cái gì do code quyết và cái gì do model |
| [docs/adr/](docs/adr/README.md) | quyết định kiến trúc và lý do |
| [docs/seats.md](docs/seats.md) | ai ngồi ghế nào ở từng bước, vì sao, dự phòng khi model lỗi, đổi người làm bằng lời |
| [docs/providers.md](docs/providers.md) | provider, profile, key, engine, khi có model mới |
| [docs/jev.md](docs/jev.md) | Jev xếp hạng card và gate quyết mức review |
| [docs/cards.md](docs/cards.md) | đặt tên card, file của một run, frontmatter, roster tự lo gì |
| [docs/review.md](docs/review.md) | phản biện kế hoạch, review từng card, review chéo, review cuối, chế độ ít quota |
| [docs/workers.md](docs/workers.md) | chạy song song, worker được làm gì, roster kiểm gì sau mỗi lần chạy |
| [docs/config.md](docs/config.md) | mẫu cấu hình, `roster.json`, `.roster.json`, `run.json`, tài nguyên dùng chung |
| [docs/eval.md](docs/eval.md) | eval của từng vai, sổ sự kiện, `roster stats` |
| [docs/lite.md](docs/lite.md) | dùng roster khi ít thời gian, ít quota: khi nào không dùng, profile `lite`, các thứ có thể cắt |

## Trong repo

| Đường dẫn | Nội dung |
|---|---|
| `bin/roster` | điểm vào CLI |
| `lib/roster/` | `config` (trộn cấu hình, chọn người), `engines` (dựng lệnh), `runner` (chạy và kiểm card, kiểm plan), `limits`, `checks` (check của project, bằng chứng), `staffing`, `gate`, `review`, `active` (chạy song song), `status` (cả `followup`), `watch`, `events` (sổ sự kiện, stats), `lessons` (cả `retro`), `drafts` (`draft`, `explore`), `doctor`, `project` (init/remove), `evals`, `judge`, `http_call`, `card`; xem [kiến trúc](docs/architecture.md) |
| `roles/` | prompt từng vai |
| `templates/` | mẫu card và luật chung cho mọi worker |
| `session.md` | phần phiên chính luôn nạp (project import qua `CLAUDE.local.md`), khoảng 1 KB; flow đầy đủ nó đọc khi dùng roster nằm ở `docs/session-flow.md`, bảng đổi người làm ở `docs/who-works.md` |
| `roster.json` | cấu hình chung |
| `docs/` | tài liệu chi tiết |
| `evals/` | bộ eval và kết quả |
| `tests/` | test (`python3 -m unittest`) |
| `.github/workflows/test.yml` | CI chạy test trên Python 3.11 và 3.13 |

## Giấy phép

[MIT](LICENSE). Báo lỗi bảo mật: xem [SECURITY.md](SECURITY.md); đóng góp: [CONTRIBUTING.md](CONTRIBUTING.md).
