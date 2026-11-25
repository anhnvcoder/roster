# Kiến trúc

roster là một CLI Python không phụ thuộc gói ngoài (`bin/roster` → `lib/roster/`). Mỗi lệnh đọc cấu
hình, làm một việc trên một card hay một run, rồi thoát. Không có tiến trình nền, không có
database: trạng thái nằm trong file card và trong sổ sự kiện của máy.

Ba nguyên tắc quyết định cách các phần ghép với nhau:

1. **Card là kết quả.** Ngữ cảnh giữa các bước đi qua file card (`.roster/runs/<run>/cards/*.md`),
   mỗi worker là một phiên mới. Câu trả lời của worker được kiểm nhưng không được tin; roster đọc card
   và cây git.
2. **Code trước, model sau.** Cái gì quyết được không cần model thì roster tự quyết trước khi tốn một
   lượt model: thứ tự plan, phạm vi `owns`, giới hạn số, check của project, thư mục bằng chứng. Model
   chỉ làm phần cần phán đoán (chia việc, viết code, review). Lý do: [ADR-0001](adr/0001-code-checks-before-model-review.md).
3. **Mọi lượt chạy vào một sổ.** `events.jsonl` của máy ghi từng lượt worker, gate, `accept`, `fixed`;
   `stats`, `lessons`, `retro` và ngân sách run đọc từ đó.

## Ở mỗi bước, cái gì do code quyết, cái gì do model?

```mermaid
flowchart LR
    plan["lead viết plan<br/><i>model</i>"] --> pcheck["kiểm plan<br/>after · owns · DoD · Definitions<br/><b>code</b>"]
    pcheck --> critique["critique plan<br/><i>model</i>"]
    critique --> dev["card dev<br/><i>model</i>"]
    dev --> after["sau lượt chạy<br/>owns · HEAD · limits · checks · evidence<br/><b>code</b>"]
    after -- "finding" --> dev
    after --> gate["gate chọn mức review<br/><i>Jev</i>"]
    gate --> review["review card, review cuối<br/><i>model</i>"]
    review --> learn["stats · lessons · retro<br/><b>code</b>"]
```

Đây là luồng khái niệm, không phải thứ tự gọi hàm. Các ô **code** là `runner.plan_problems`,
`runner._work` (kiểm `owns`, HEAD) với `limits` và `checks`, rồi `events` và `lessons`. Một
finding của bước "sau lượt chạy" quay về đúng worker đó một lần trước review, không tính là vòng sửa.

## Các module

| Module | Việc | Đọc / ghi |
|---|---|---|
| `cli` | phân lệnh, in lỗi cấu hình | — |
| `config` | trộn `roster.json` < `.roster.json` < `run.json`, chọn engine, model, ghế cho một vai | file cấu hình |
| `card` | đọc, ghi frontmatter và section của card | card |
| `runner` | chạy một vai trên một card: dựng prompt, khởi worker, kiểm sau khi chạy (owns, HEAD, section bị xoá), vòng limits và check, ghi sổ; kiểm plan (`plan_problems`) | card, log, cây git, sổ |
| `limits` | đếm phần card thêm vào so với `limits` của project (comment, độ dài dòng, file) | cây git |
| `checks` | chạy `checks` của project trên từng repo card đổi; kiểm script và thư mục bằng chứng | cây git, `evidence/` |
| `engines` | dựng lệnh cho claude, codex, agy, pi, http | — |
| `staffing`, `gate`, `judge` | hỏi Jev: hạng của card, mức review của một diff, chấm eval | HTTP |
| `review` | viết card review, critique, review cuối; chạy reviewer song song hoặc chéo họ model | card |
| `active` | khoá chạy song song: hai card có `owns` chồng nhau không chạy cùng lúc; tài nguyên `uses` | `.roster/active/` |
| `status`, `watch` | trạng thái một run, tiến độ trong lúc chạy, P2 còn lại, `followup` | card, log |
| `events` | sổ sự kiện, `stats`, lý do blocked, ước lượng chi phí | `events.jsonl` |
| `lessons` | `lessons` và `retro`: loại lỗi quay lại qua nhiều run | card review, sổ |
| `drafts` | `draft` (lead từ file ticket), `explore` (tester dùng như người dùng) | card mới |
| `doctor`, `project` | kiểm máy và cấu hình; `init`, `build`, `remove` trong project | cấu hình, `.claude/agents/` |
| `evals`, `http_call` | eval từng vai; gọi HTTP một lần (`roster ask`) | `evals/` |

`runner` lớn nhất (khoảng 2.200 dòng) vì mọi kiểm sau lượt chạy cần cùng một ảnh chụp trước và sau
của các repo. Phần nào tách được mà không phải truyền ảnh chụp qua lại thì đã nằm ở `limits`, `checks`,
`active`.

## Dữ liệu

| Ở đâu | Chứa gì | Ai ghi |
|---|---|---|
| `roster.json` (repo này) và `~/.config/roster/roster.json` | provider, model, ghế, profile, câu hỏi gate | người dùng |
| `.roster.json` (gốc project) | provider được dùng, `shared`, `resources`, `limits`, `checks`, `plan_rules`, `feature_map` | người dùng |
| `.roster/runs/<yymmdd>-<slug>/` | `cards/` (kết quả), `logs/` (output worker), `prompts/`, `evidence/<card>/`, `run.json` | roster, worker, phiên chính |
| `.roster/active/` | card nào đang chạy, sở hữu gì | `active` |
| `$XDG_STATE_HOME/roster/events.jsonl` | mọi lượt chạy của mọi project trên máy | `events` |

`.roster/` bị gitignore trong project; sổ sự kiện nằm ngoài project nên xoá worktree không mất lịch sử.

## Quyết định

Các quyết định có thể bị hỏi lại "sao lại thế này" nằm ở [docs/adr/](adr/README.md). Lịch sử trước
khi có ADR (chọn ghế, Jev, review chéo, lean) ghi trong commit message và các tài liệu theo chủ đề.
