# roster

Phiên Claude Code chính (người điều phối) giao việc dưới dạng **card** cho các **vai** cố định:

- `lead` lập kế hoạch, `advisor` phản biện kế hoạch, `dev` làm, `reviewer` review, `tester` chạy test.
  Prompt của mỗi vai cố định trong `roles/`.
- **Ai đóng vai** là cấu hình: engine (`claude`, `codex`, `pi`), provider (gói hay key nào trả tiền),
  model và effort, khai trong `roster.json`.
- **Những gì kiểm được bằng code thì code làm:** card chỉ được sửa file trong `owns`, tối đa 2 vòng
  sửa, kế hoạch phải qua phản biện, không review thì không có review cuối, log đầy đủ, chi phí cộng dồn.

Python 3.11+, chỉ dùng thư viện chuẩn. Cần `claude` (đăng nhập gói Claude); `codex`, `pi` và
`OPENROUTER_API_KEY` (cho [Jev](docs/jev.md)) là tuỳ chọn.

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

Rồi làm theo những gì `init` in ra:

1. **Giữ file của roster ngoài git:** `.roster/`, `.roster.json`, `.claude/agents/roster-*.md`,
   `CLAUDE.local.md` vào `.git/info/exclude` (repo khách) hoặc `.gitignore` (repo của mình). Log trong
   `.roster/` chứa toàn bộ phiên làm việc của worker; `roster doctor` báo lỗi khi còn file nào git sẽ commit.
2. **Cho phiên chính biết roster:** `echo '@~/Dev/anhnv/tools/roster/session.md' >> CLAUDE.local.md`,
   rồi cho phép import file ngoài khi Claude Code hỏi.
3. **Quyết định dữ liệu được đi đâu:** `allow_providers` trong `.roster.json` bắt đầu chỉ với
   `claude-sub`. Thêm khi cần:
   - `openrouter-decisions`: cho Jev đọc card và diff;
   - `claude-api`: có thể dùng key trả phí;
   - `company-claude` / `company-codex`: khách cho phép gateway công ty.

   Provider không có trong danh sách thì roster từ chối gửi, kể cả khi được bảo bằng prompt.
4. `roster doctor` (`--live` gọi thử mỗi model một lần), rồi mở phiên Claude Code mới.

Mẫu `.roster.json` cho một repo và cho thư mục nhiều repo: [cấu hình](docs/config.md#mẫu).
`roster remove` gỡ đúng những gì `init` tạo ra và giữ lại `.roster/runs`.

## Dùng hằng ngày

Trong phiên Claude Code của project, **chỉ khi anh nói "dùng roster …"** thì phiên chính mới đi qua
roster; hỏi đáp, đọc code, sửa nhỏ thì vẫn như Claude bình thường. Khi đã dùng, phiên chính làm theo
`session.md`:

```mermaid
flowchart TD
    ask(["Anh: dùng roster cho …"]) --> lead["① lead: đọc code, chia việc thành card<br/>owns · after · review: judgment / pattern / none"]
    lead --> critique{"② critique plan (advisor)"}
    critique -- revise --> edit["phiên chính sửa card"] --> critique
    critique -- approve --> stop(["③ DỪNG: anh duyệt plan"])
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

- ③ là chỗ dừng bắt buộc duy nhất khi mọi thứ suôn sẻ. Model nào ngồi từng ghế: [ai làm ghế nào](docs/seats.md).
- Phiên chính gọi các bước bằng `roster run` / `roster review`. Jev xếp hạng và gate thì roster tự làm
  bên trong `roster run dev`; phát hiện của review được roster tự chép vào card ở vòng sửa.
- Muốn đổi người làm (dùng API, dùng codex review, chỉ review cuối, …) thì nói bằng lời:
  [bảng câu nói](docs/seats.md#đổi-người-làm-bằng-lời).
- Trong lúc run chạy, phiên chính không tự sửa code, cấu hình hay tài liệu của sản phẩm: mọi thay đổi đi
  qua card và review, trừ sửa nhỏ đã chỉ rõ cách sửa (`roster fixed`). `roster status` liệt kê file bị
  sửa sau khi card cuối kết thúc mà không card nào làm (ở thư mục nhiều repo: chỉ trong đường dẫn mà
  card của run sở hữu).
- Phiên chính **dừng hỏi anh** khi: card dừng `blocked` để hỏi; card hết 2 vòng sửa; roster báo sửa
  ngoài `owns` hoặc HEAD bị đổi; review trả về lần hai cho cùng một việc; tới card `human`; trước mọi
  commit hoặc push.
- Phiên chính nạp `session.md` một lần lúc mở phiên. File đổi sau khi run đã bắt đầu thì
  `roster run`/`review`/`status` của run đó nhắc đọc lại một lần.

## Lệnh

| Lệnh | Việc |
|---|---|
| `roster run <role> <card> [--skip-plan-review] [--dry-run]` | chạy một card; một dòng tóm tắt, log đầy đủ trong `.roster/runs/<run>/logs/` |
| `roster review <card> [--level L] [--final] [--also P] [--dry-run]` | card dev: review thay đổi; card lead: advisor phản biện kế hoạch, `--final` review cả run; `--also` thêm reviewer/advisor của profile P |
| `roster status [run]` | mỗi card một dòng: ai làm, hạng, review, gate, trạng thái, thời gian, chi phí; tổng; P2 còn lại; card chưa review; review cuối còn thiếu |
| `roster watch [run] [--every MIN]` | một dòng cho mỗi thay đổi của card trong run (bắt đầu, xong kèm verdict hay gate, dừng vì sao), và cứ MIN phút (mặc định 10) một dòng cho mỗi card đang chạy: đã bao lâu, đang làm gì. Phiên chính chạy nó dưới monitor để tự báo tiến độ |
| `roster stats [--project <root>] [--since D] [--import]` | thống kê từ sổ sự kiện chung của máy ([eval và thống kê](docs/eval.md)) |
| `roster init [--profile P]`, `build`, `remove` | bật roster cho project, tạo lại agent, gỡ sạch |
| `roster doctor [--profile P] [--live] [-v]` | công cụ, đăng nhập, provider, Jev, ai ngồi ghế nào, còn lỗi gì; `--live` gọi thử mỗi model; `-v` in từng bước kiểm |
| `roster ask <model[@provider]> "prompt"` | một lần gọi HTTP, không công cụ (hỏi ý kiến, hỏi Jev) |
| `roster gate <card>` | hỏi lại gate cho một card |
| `roster fixed <card> "<finding>: <đã sửa gì>"` | phiên chính tự sửa một lỗi nhỏ đã chỉ rõ cách sửa: ghi vào `## Main session fixes`, dời `head_tree`; không tính vòng sửa, không review lại (final review / final check đọc nó) |
| `roster accept <card> "<lý do>"` | card bị kiểm `owns`/HEAD đánh `failed` nhầm: trả về trạng thái worker đã báo |
| `roster label <card> --gate risky\|plain --tier T` | giữ một card thật làm ca có nhãn trong eval của project |
| `roster eval <role> [--case C] [--trials N]` | chấm vai trên bộ eval; `eval gate`, `eval staffing`, `eval judge` cho Jev |

`roster watch` chạy mãi tới khi bị dừng; `run`, `review`, `eval` nhận `--profile`, `--engine`, `--provider`, `--model`, `--effort`; `doctor` nhận `--profile`.

## Tài liệu chi tiết

| Tài liệu | Nội dung |
|---|---|
| [docs/seats.md](docs/seats.md) | ai ngồi ghế nào ở từng bước, vì sao, dự phòng khi model lỗi, đổi người làm bằng lời |
| [docs/providers.md](docs/providers.md) | provider, profile, key, engine, khi có model mới |
| [docs/jev.md](docs/jev.md) | Jev xếp hạng card và gate quyết mức review |
| [docs/cards.md](docs/cards.md) | đặt tên card, file của một run, frontmatter, roster tự lo gì |
| [docs/review.md](docs/review.md) | phản biện kế hoạch, review từng card, review chéo, review cuối, chế độ ít quota |
| [docs/workers.md](docs/workers.md) | chạy song song, worker được làm gì, roster kiểm gì sau mỗi lần chạy |
| [docs/config.md](docs/config.md) | mẫu cấu hình, `roster.json`, `.roster.json`, `run.json`, tài nguyên dùng chung |
| [docs/eval.md](docs/eval.md) | eval của từng vai, sổ sự kiện, `roster stats` |

## Trong repo

| Đường dẫn | Nội dung |
|---|---|
| `bin/roster` | điểm vào CLI |
| `lib/roster/` | `config` (trộn cấu hình, chọn người), `engines` (dựng lệnh), `runner` (chạy và kiểm card), `staffing`, `gate`, `review`, `active` (chạy song song), `status`, `events` (sổ sự kiện, stats), `doctor`, `project` (init/remove), `evals`, `judge`, `http_call`, `card` |
| `roles/` | prompt từng vai |
| `templates/` | mẫu card và luật chung cho mọi worker |
| `session.md` | hướng dẫn cho phiên chính (project import qua `CLAUDE.local.md`) |
| `roster.json` | cấu hình chung |
| `docs/` | tài liệu chi tiết |
| `evals/` | bộ eval và kết quả |
| `tests/` | test (`python3 -m unittest`) |
