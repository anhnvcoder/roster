# Card

Mẫu ở `templates/card.md`.

## Đặt tên

- `id` là tên card và trùng tên file, đặt theo phase: `<NN>-<slug>`.
  - NN đếm theo hàng chục theo thứ tự chạy (`10`, `20`, …) để chèn được card sau này (`25-`).
  - Các card cùng bước chạy song song thêm chữ cái (`30a-`, `30b-`).
  - Slug nói card làm gì: `00-plan`, `10-adr`, `30a-gateway-ratelimit`, `80-final-check`, `90-followup`.
  - Số nói card chạy trước hay sau lần kiểm cuối:

    | Số | Card |
    |---|---|
    | `00` | plan của lead |
    | `01`–`79` | việc chính, theo thứ tự chạy; card thêm lúc 80 chưa chạy cũng chèn vào đây (`65-`, `75a-`) |
    | `80` | final check, luôn là bước cuối của việc chính |
    | `81`–`89` | không dùng |
    | `90`, `91` | follow-up của review: `90-p2-followup` gom P2, `91-final-fixes` sửa P0/P1 của final review |
    | `92`+ | việc thêm sau khi 80 đã chạy; 80 chạy lại dạng recheck sau đó |

    `roster run` cảnh báo (không chặn) card số 8x, và card dưới 80 viết thêm khi 80 đã chạy xong.
- Card review là `<id>.review.md`, review cuối là `00-plan.final-review.md`. Dấu `.` xếp sau tên card,
  nên review luôn nằm ngay dưới card của nó.
- Run cũ dùng kiểu `L-1`, `A-1` hay `<id>-review.md` vẫn chạy bình thường và giữ cách đặt tên đó.
  roster nhận card review bằng `role:` (reviewer, advisor), không bằng tên.

## File của một run

Mọi file của card trong `.roster/runs/<run>/` mang cùng id:

| File | Nội dung |
|---|---|
| `cards/<id>.md` | card |
| `cards/<id>.review.md` | card review hoặc phản biện của nó |
| `prompts/<id>.md` | prompt vai + luật chung đã ghép, gửi cho worker |
| `logs/<id>.log` | mọi lần chạy, nối vào nhau |
| `evidence/<id>/` | bằng chứng của card khi lead giao thư mục này trong `owns`: lệnh đã chạy và output, ảnh, script kiểm; reviewer đọc nó trước diff |
| `run.json` | cấu hình riêng của run ([cấu hình](config.md)) |
| `README.md` | do roster viết lại sau mỗi `run`/`review`/`status`: tổng giờ làm và giờ review, tổng tiền và % quota gói; rồi mọi card theo thứ tự kèm link, trạng thái, ai làm (model, effort, provider), thời gian và tốn gì (tiền, % quota 5 giờ/tuần), từng review kèm ai review, thời gian và tốn gì của review, và lời nhắc (thiếu review cuối, card chưa review, file bị sửa ngoài card). Không sửa tay |

## Frontmatter và các mục

| Trường | Ai ghi | Nghĩa | Ví dụ |
|---|---|---|---|
| `id`, `role` | lead | tên card (trùng tên file), vai: `lead`, `dev`, `tester`, `reviewer`, `advisor`, `human` | `30-db-schema`, `dev` |
| `status` | lead `todo`; worker, roster | `todo`, `doing`, `done`, `blocked`, `failed` | `done` |
| `updated` | worker, roster | lần đổi cuối, UTC | `2026-12-05T19:48:36Z` |
| `attempts` | lead `0`; roster | số lượt chạy (lượt sửa sau review cũng tính) | `2` |
| `owns` | lead | đường dẫn card được sửa | `src/app/`, `tests/` |
| `tags` | lead, tuỳ chọn | `security` cho card về xác thực, phân quyền, lỗ hổng | `[security]` |
| `uses` | lead, tuỳ chọn | tài nguyên dùng chung card giữ ([cấu hình](config.md#tài-nguyên-dùng-chung)) | `[k3d-svp, port:3002]` |
| `sandbox` | lead, tuỳ chọn | `false`: tắt sandbox cho card này (server lắng nghe port, trình duyệt, cài package) | `false` |
| `tier` | lead, tuỳ chọn | ghim hạng, lượt sửa không nâng | `senior` |
| `worker` | roster | ai chạy lượt gần nhất: `engine/provider/model:effort` | `agy/agy/neon:high` |
| `last_run` | roster | lượt gần nhất mất bao lâu, tốn gì (tiền, % quota gói) | `5m33s · agy 5h −5% week −1%` |
| `staffing` | roster | vì sao ngồi ghế đó (hạng, nâng hạng ở lượt sửa, sandbox tắt) | `escalated senior → staff (fix round 1)` |
| `tier_used` | roster | hạng đã chạy | `staff` |
| `base_tree`, `head_tree` | roster | ảnh cây thư mục trước lượt đầu và sau lượt mới nhất: diff riêng của card | id git tree |
| `review`, `review_p`, `review_on` | roster (gate) | loại review gate chọn, xác suất cần review, vì sao | `judgment`, `0.99`, `schema` |

Template [templates/card.md](../templates/card.md) có sẵn các trường lead ghi; các trường tuỳ chọn và trường của
roster nằm trong comment của frontmatter (xem ở bản thô, bảng render của GitHub không hiện comment).
- Các mục: Goal, Read first, Edge cases, Definition of Done, Result, Blockers / Questions.
- Kết quả đọc từ Result và Blockers của card, không đọc từ câu trả lời của worker.
- `role: human`: bước chỉ bạn làm được (tài khoản, key, lệnh chạm cloud). roster không chạy nó; phiên
  chính giao các bước cho bạn và đánh `done` khi bạn báo.
- Card tester `done` khi đã tính xong gate, PASS hay FAIL; `roster status` hiện `gate FAIL`, và
  `roster run` trả exit 1 khi FAIL.
- Chạy lại card tester đã `done` (ví dụ final check sau khi có card sửa code mới): roster ghi vào card
  mục `## Recheck — changed since the last check` liệt kê các card dev xong sau lúc lần kiểm trước bắt đầu (kể cả card xong trong lúc nó chạy). Tester
  chỉ chạy lại những gì các card đó chạm tới cùng các kiểm rẻ trên toàn bộ thay đổi (typecheck, phạm vi
  file), phần còn lại giữ kết quả lần trước.

## roster tự lo những gì code làm được

- **Trạng thái:** ghi `status`, `attempts`, `updated`, và `worker` (ai chạy card: `engine/provider/model:effort`, là ghế đã trả lời nếu có fallback) và `last_run` (lượt vừa chạy tốn gì, đọc được không cần lệnh: `3m48s · $0.46 · claude week <1%` hay `9m12s · agy 5h −4% week −1%`); card mà worker bỏ dở thì đánh `failed`. Worker
  xoá hay cắt cụt mục có sẵn trong card (thường do script ghi Result khớp nhầm chỗ Goal trích tên
  heading) thì roster đặt lại mục đó từ card lúc lượt chạy bắt đầu, kèm dòng `roster: put back …`; chỉ
  khi mất hẳn `## Result` thì card `failed`.
- **Diff riêng của card:**
  - Card dev chụp cây thư mục làm việc trước lần chạy đầu và sau lần chạy mới nhất (`base_tree`,
    `head_tree`), dựng bằng index tạm, không đụng index thật hay HEAD.
  - Gate và reviewer dùng `git diff <base_tree> <head_tree> -- <owns>`, nên card sau không bị tính cả
    thay đổi card trước để lại ở cùng đường dẫn.
  - Ở thư mục chứa nhiều repo, mỗi repo mà `owns` nằm trong có một cặp, ghi dạng `<repo>=<tree id>`.
- **Giới hạn vòng:** lần chạy đầu cộng tối đa 2 vòng sửa; lần thứ 4 bị từ chối (exit 3). Card lead
  cũng vậy: critique vẫn `revise` sau 2 vòng lead sửa thì `roster run lead` bị từ chối, phiên chính
  hỏi bạn (tách plan, chấp nhận phát hiện, hay bỏ critique). Không tính:
  - lần chạy dừng `blocked` để hỏi (lần sau giữ nguyên hạng);
  - lần chạy làm xong việc rồi dừng chỉ để chờ CI (`STATUS: blocked — waiting on …`): tính như
    `done`, chạy lại để đọc kết quả CI thì không tính;
  - chạy lại card đã `done` khi chưa review nào đòi sửa (kiểm lại, nhận câu trả lời cho câu hỏi của nó,
    card tester kiểm lại sau Gate FAIL).
- **Câu hỏi của lead:** quyết định nào là của bạn thì lead ghi thành dòng `- Q<n>: … — recommended: …`
  trong Blockers / Questions của card lead; đáp án làm đổi bộ card thì lead chưa viết card dev mà dừng
  `blocked`. Phiên chính hỏi bạn từng vòng rồi ghi `- A<n>: …` bên dưới. Còn `Q<n>` chưa có `A<n>` thì
  `roster run` từ chối mọi card dev và tester của run (exit 2), kể cả khi có `--skip-plan-review`
  ([ADR 0004](adr/0004-lead-questions-hold-the-plan.md)).
- **Kiểm plan trước critique:** thứ tự `after:` (hai card chồng `owns`, final check, vòng lặp) và chữ
  của từng card (thiếu Goal/DoD, DoD grep cả `git diff`, `plan_rules` của project, chép lại
  `## Definitions`) vào card critique thành finding ([workers](workers.md)).
- **Kiểm sau lượt chạy của card dev:** `limits`, `checks` của project, script và thư mục bằng chứng;
  lỗi ghi vào `## Over the project's limits`, đúng worker sửa một lần, không tính vòng sửa.
- **Vòng sửa:** review mới nhất yêu cầu sửa thì roster chép phát hiện vào card thành mục
  `## Fix round N — review findings` rồi nâng một hạng.
  - Card `done` kèm câu hỏi mà câu trả lời thêm việc: phiên chính ghi câu trả lời vào card và chạy lại
    trước khi review, không nhờ reviewer đòi phần đó (sẽ thành vòng sửa, nâng hạng).
- **Việc làm ngoài roster:** `roster done <card> "…"` ghi vào `## Done outside roster` (khi nào, ở
  PR/commit nào, đã kiểm gì; `--review` thêm dòng `- review: …`) và đặt `done`, không đổi `attempts`.
  Card đã `done` nhờ chính lần chạy của nó thì bị từ chối (sửa nhỏ sau đó là `roster fixed`).
- **Card chưa chạy mà đường dẫn đã đổi:** commit sau `updated` của card chạm `owns` (ở HEAD, hoặc ở
  `origin/HEAD`/`main`/`master` mà checkout của card chưa có) và file trong `owns` sửa chưa commit sau
  thời điểm đó: `roster status` hiện `owns changed since written`; lần chạy đầu ghi chúng vào mục
  `## Changed since this card was written` để worker đối chiếu Goal, làm phần còn thiếu hoặc dừng
  `blocked`.
- **Log và chi phí:** mọi lần chạy ghi nối vào `logs/<id>.log`; `roster status` cộng thời gian và chi
  phí của tất cả, `roster stats` đọc sổ sự kiện chung của máy; `roster retro <run>` nhìn lại một run,
  `roster followup <run>` gom P2 còn lại thành một card (card đó mang `sandbox: false` và `uses` của
  các card dev sở hữu file nó sửa, vì check của chúng cũng là check của nó).
