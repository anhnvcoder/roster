# Worker và chạy song song

## Chạy song song

Mỗi `roster run` / `roster review` là một tiến trình, nên phiên chính chạy được nhiều lệnh nền cùng
lúc như gọi subagent (tối đa 3). Trong lúc chạy, card và `owns` của nó nằm trong `.roster/active/`.

- Card có `owns` trùng card đang chạy (hoặc chính nó đang chạy) bị từ chối trước khi bắt đầu (exit 2,
  "not started").
- Một dòng `- ` của `owns` chứa nhiều đường dẫn (cách nhau bằng dấu cách) bị từ chối trước khi bắt đầu
  (exit 2): mỗi đường dẫn một dòng `- `, không thì card không sở hữu đường dẫn nào và fail ở bước kiểm `owns`.
- Khi kiểm `owns`, thay đổi nằm trong `owns` của card chạy cùng lúc được tính là của card đó.
- Thay đổi ngoài `owns` của mọi card thì card nào đang chạy cũng bị bắt, trừ khi worker (claude, codex hay agy,
  đọc từ luồng output của nó) của một card chạy cùng lúc đã gọi tool sửa đúng file đó còn worker của card này không nhắc tới: khi đó
  chỉ card kia bị bắt ("changed by a card alongside, not by this worker").
- Card dùng chung thứ ngoài file (database, port, dev server, render nặng) phải được lead xếp nối nhau
  bằng `after:` trong danh sách Result của card lead (card không có trường `after:`), hoặc khai qua
  `uses` ([cấu hình](config.md#tài-nguyên-dùng-chung)).
- Card chạy khi card trong `after:` của nó (dòng Result của lead) chưa `done`: roster vẫn chạy nhưng in
  `# warning: ... runs after ...` (main session có thể cố ý chạy sớm khi card kia blocked ở câu hỏi
  không đụng tới card này). Card `<n>-final-check` bắt đầu khi một card dev của run đang chạy (card sửa
  viết thêm sau plan không có dòng Result nên `after:` không giữ được) cũng in `# warning:`: thay đổi
  của card kia không nằm trong cái final check thấy.
- Hai card chỉ được sửa chung một file (ví dụ `go.mod`) khi chạy nối nhau. roster tự kiểm thứ tự này
  trong danh sách Result của lead, không cần model: hai card có `owns` chồng nhau mà không có đường
  `after:` nối chúng, hoặc card `<n>-final-check` không chạy sau mọi card dev, được đưa vào card
  critique của plan thành P1 và in `# warning:` khi một trong hai card chạy. Card viết thêm sau plan
  (follow-up, fix) không có dòng trong Result nên không bị kiểm. Cùng lượt đó roster kiểm chữ của từng
  card: thiếu `## Goal` hay `## Definition of Done`, DoD grep cả `git diff` mà không lọc `^+`, dòng DoD
  khớp `plan_rules` của project, và card chép lại dòng trong `## Definitions` của lead. Cùng lượt, roster đối chiếu `owns` với cây file: card sửa một file mà không nhận test của chính
  file đó (`x.test.ts`, `test_x.py`, `x_test.go`…, cùng ngôn ngữ, cùng khu vực trong cây) mà không card
  nào nhận, hay nhận một file không tồn tại trong khi repo có file cùng tên ở chỗ khác (sai thư mục).
- File sinh ra trong lúc chạy (cache, log, coverage) phải nằm trong `.gitignore`.

## Worker được làm gì

### claude

- `bypassPermissions` (không có người duyệt), nhưng luôn bị chặn:
  - `git commit/push/reset/rebase`;
  - mọi lệnh đụng index hay working tree (`git add/stash/checkout/switch/restore/rm/clean`);
  - `pkill`/`killall`.
- Chạy trong sandbox của Claude Code, trừ khi project, profile, vai hoặc card ghi `sandbox: false`:
  - lệnh shell chỉ ghi được trong project và thư mục tạm, vẫn tới được database trên localhost;
  - sandbox chỉ áp cho lệnh shell, không áp cho công cụ sửa file;
  - toolchain cần ghi cache ngoài project hoặc kiểm chứng chỉ TLS của macOS thì không chạy được (Go báo
    `operation not permitted` ở `~/Library/Caches/go-build` và lỗi x509 khi tải module, thử ngày
    2026-10-11): project kiểu đó đặt `"sandbox": false` trong `.roster.json`;
  - card mở server lắng nghe port, chạy trình duyệt (Playwright) hay bundler build cũng cần
    `sandbox: false` trên card; card review của nó cũng chạy ngoài sandbox để chạy lại được các
    check đó (reviewer vẫn không sở hữu đường dẫn nào).

### codex và pi

- **codex:** không có danh sách chặn, luật ghi trong prompt. Với sandbox thì `-s workspace-write` có
  mạng; không thì theo `~/.codex/config.toml`. Codex chỉ tự nạp `AGENTS.md`: project chỉ có
  `CLAUDE.md` thì prompt của worker codex có thêm một dòng bảo đọc `CLAUDE.md` trước khi làm. Luật
  chung của bạn tới codex qua `~/.codex/AGENTS.md`.
- **pi:** không có sandbox; `doctor` và `--dry-run` có cảnh báo.

## roster kiểm gì sau mỗi lần chạy (mọi engine)

- **File sửa ngoài `owns`** (kể cả file bị ignore như `.env`) → card `failed`, với các ngoại lệ:
  - file bị ignore mà công cụ build ghi lại (`*.tsbuildinfo`, `.terraform.lock.hcl` của module, cache)
    chỉ được ghi chú, không fail; riêng file dotenv (`.env*`) vẫn fail, trừ khi card là lead, advisor
    hay reviewer (chỉ ghi card; card nó viết hay nhắc `.env`): khi đó ghi chú để phiên chính xem ai sửa;
  - đường dẫn trong `shared` của `.roster.json` (phiên khác hay bạn cũng sửa) chỉ tính cho worker khi
    chính lệnh của nó nhắc tới.
  - reviewer và advisor chỉ đọc: file đổi trong lúc chúng chạy chỉ tính cho chúng khi lệnh của chúng
    nhắc tới file đó; còn lại ghi `changed meanwhile, not by this read-only worker`.
  - file nằm trong thư mục bị ignore lúc card bắt đầu, ghi từ trước lúc đó, giờ hiện ra vì luật ignore
    đổi (card sửa `.gitignore`) thì không tính là đổi.
- **Card bị worker cắt mất mục** (script ghi Result từ chỗ đầu tiên gặp chữ `## Result`, mà Goal
  hay Read first có trích): roster đặt lại các mục bị mất hay bị cắt cụt từ card lúc lượt chạy bắt
  đầu, giữ Result và Blockers của worker, ghi dòng `roster: put back …`; chỉ fail khi mất hẳn Result.
- **HEAD bị đổi** bởi một lệnh git commit/reset/rebase/checkout/… của worker → card `failed`.
  - HEAD đổi mà worker không chạy lệnh nào như vậy (phiên chính commit card khác trong lúc card chạy)
    thì ghi `HEAD moved meanwhile, not by this worker`, card không fail.
  - Lệnh git chạy ở thư mục ngoài repo (bản clone trong `/tmp`) hay `git checkout` không kèm tên nhánh
    thì không tính.
- **Thư mục chứa nhiều repo cạnh nhau** thì kiểm từng repo. Ở đó các ticket và phiên khác làm song
  song, nên ở repo mà card không sở hữu đường dẫn nào:
  - file đổi chỉ tính cho worker khi chính lệnh hoặc lần sửa của worker nhắc tới nó (với claude chỉ đọc
    input của tool, không đọc output; lệnh chỉ đọc như Read/Grep, `cat`, `stat`, `git diff`, `sed`
    không `-i` không tính; lệnh chạy sau lần sửa cuối của file cũng không tính), còn lại ghi
    `changed meanwhile … not by this worker`;
  - HEAD đổi chỉ tính khi lệnh của worker vừa đổi history vừa nhắc tới repo đó;
  - worktree bị xoá trong lúc card chạy thì ghi `removed meanwhile`; chỉ fail khi đó là repo card sở
    hữu đường dẫn hoặc lệnh của worker xoá nó.
- **Commit của người khác vào chính file card sở hữu** (bạn `pull`, phiên chính commit) trong lúc card
  chạy: card không fail, nhưng diff của card (base_tree → head_tree) lẫn thay đổi đó. roster ghi mục
  `## Upstream changes` vào card (repo, hai HEAD, các file) và dặn reviewer bỏ phần đó ra. Trước khi
  chạy, `roster run` cảnh báo khi repo đang dở merge/rebase/cherry-pick hoặc thua upstream (theo lần
  fetch gần nhất). Quy định cho phiên chính: chỉ `pull`/`merge`/`rebase` giữa các card.
- **Giới hạn, check của project, bằng chứng** (card dev `done`): phần card thêm vượt `limits`, một
  `checks` của project fail, dòng card thêm có id card của run hay chữ roster (trừ thư mục `.roster/`
  trong danh sách ignore; không kiểm ở chính repo roster), script trong `evidence/<card>/` không dừng
  ở lỗi đầu tiên, hay thư mục bằng chứng card sở hữu còn trống → roster ghi danh sách vào mục `## Over the project's limits` và cho
  đúng worker đó chạy thêm một lần chỉ để sửa (không tính vòng sửa); còn lại thì để review
  ([cấu hình](config.md#check-của-project), [ADR-0001](adr/0001-code-checks-before-model-review.md)).
- **Báo nhầm:** phiên chính xác nhận không phải lỗi của worker (bạn tự sửa file đó, một phiên khác) thì
  `roster accept <card> "<lý do>"` trả card về trạng thái worker đã báo; lần dừng `blocked` khi đó không
  tính là vòng sửa.

## Khi lần chạy không trọn

- **Bị dừng từ bên ngoài** (giết tiến trình, máy treo) hoặc engine không làm được (phiên đăng nhập hết
  hạn, hết quota, API lỗi, phiên claude, codex hay agy bị cắt giữa chừng: luồng output dừng mà không có dòng kết quả,
  dù mã thoát là 0; sau khi đã thử hết fallback): card còn `doing`, `roster status` ghi
  "not running: its last run was cut off". Lần chạy lại giữ hạng và không tính là vòng sửa. Máy mất
  mạng (`offline`: không tới được API) thì dừng ngay, không thử fallback, vì model nào cũng cần cùng
  mạng đó.
- **Worker không chịu thoát:** card đã xong mà tiến trình còn chạy quá 2 phút (thường do một lệnh con
  treo) thì roster dừng nó cùng mọi thứ nó khởi động; tóm tắt ghi `stopped`. Ctrl-C cũng dừng worker.
- **Mac không ngủ giữa chừng:** trên macOS, roster giữ máy thức (`caffeinate -i -s`; `-s` chỉ có tác
  dụng khi cắm sạc) trong lúc worker chạy. Gập máy thì vẫn ngủ. Máy chạy pin hay bật Low Power Mode thì
  `roster run`/`review` in `# warning: this Mac is …` trước khi chạy: build, diễn tập, số đo chậm vài
  lần và có thể fail chỉ vì thế.

## Ranh giới

- **Worker không gọi worker:** worker đọc `CLAUDE.md`/`CLAUDE.local.md` (codex: `AGENTS.override.md`)
  của project. Worker claude không nạp `session.md` dù `CLAUDE.local.md` import nó (roster truyền
  `claudeMdExcludes`); codex chỉ thấy một dòng trỏ tới nó. roster đánh dấu tiến trình worker
  (`ROSTER_WORKER`) và từ chối `roster run`/`review` gọi từ bên trong; đầu `session.md` cũng dặn worker
  bỏ qua file đó.
- **Luật của project thắng:** worker coi CLAUDE.md, AGENTS.md và các file luật chúng trỏ tới là chỉ thị
  cao hơn prompt vai, và dừng `blocked` nếu card đòi điều luật cấm.
- **Ngân sách:** provider có thể đặt `max_budget_usd` cho một lượt; hiện không đặt, vì cắt ngang lúc
  đang chạy tốn hơn là tiết kiệm. Trần cho cả run là `budget` trong `run.json`: roster kiểm trước mỗi
  lượt, không cắt lượt đang chạy ([ADR-0003](adr/0003-run-budget.md)).
