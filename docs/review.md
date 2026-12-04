# Review

Có ba loại: phản biện kế hoạch (advisor), review từng card (reviewer), review cuối run (reviewer
trên ghế `final`).

## Phản biện kế hoạch

`roster review <lead card>` chạy advisor trên ghế `plan` của profile đang dùng, viết `<id>.review.md`.

- **Bắt buộc bằng code:** kế hoạch cần phản biện (≥ 3 card, hoặc có card judgment / security; kế hoạch
  nhỏ tối đa 2 card pattern thì không cần) thì `roster run dev` từ chối (exit 2) cho tới khi có
  advisor `done`.
- Card judgment / security thêm vào sau khi advisor đã phản biện cũng bị từ chối cho tới khi một vòng
  advisor mới đọc nó. `roster review <lead>` chạy lại thì liệt kê plan hiện tại và đánh dấu card mới
  thêm hoặc đã đổi; vòng không có gì đổi thì chỉ kiểm lại các P0/P1 còn mở.
  Card thêm sau khi run đã có final review (card vá theo finding) thì không cần: review judgment
  của chính nó thay phần đó.
- **Định nghĩa dùng chung:** công thức số liệu, ánh xạ field ↔ cột, hợp đồng giữa các card được lead
  ghi một lần ở mục `## Definitions` của card lead; card khác trỏ tới, không chép lại. Advisor đối
  chiếu mọi card với mục đó trong cùng một vòng và nêu hết chỗ lệch một lượt (định nghĩa chép ở nhiều card làm critique lặp
  nhiều lượt, mỗi lượt lộ một chỗ lệch mới).
  - roster tự nhắc mọi card dev, tester và review của run đọc mục này, kể cả card phiên chính viết
    thêm sau review cuối. Vì thế luật rút ra từ một P0/P1 (ví dụ cách khôi phục dữ liệu test) được
    phiên chính ghi vào đây, để card sau không mắc lại.
- **Đối chiếu code và tình huống lỗi:** advisor đọc code đằng sau từng khẳng định của plan (field
  chứa gì, ai gọi hàm, query đếm dòng nào), tìm mọi chỗ đọc thứ card đổi mà không card nào sở hữu,
  kiểm chỗ ghi hai kho không chung transaction hay hai request cùng sửa một bản ghi (bước sau lỗi
  hay request kia chen giữa thì còn lại gì), và với thay đổi ship nhiều bước thì kiểm mục
  `## Rollout` của card lead: một thứ tự mà CI mọi repo đều qua, cách lùi từng bước.
- `--skip-plan-review` chỉ dùng khi bạn bảo bỏ bước này. Nó không bỏ qua câu hỏi `Q<n>` còn chưa trả lời
  của lead ([card](cards.md)): trả lời trước rồi mới critique.
- **Thêm ý kiến:** `--also <profile>` (lặp được) thêm advisor ngồi ghế `plan` của profile đó, ví dụ
  `--also codex-sub` là Astra high.
  - Các advisor chạy song song trong cùng một lệnh, mỗi người một card `<id>.review-<profile>.md` và
    không đọc kết luận của nhau.
  - Phiên chính sửa phát hiện P0/P1 của mọi advisor và đưa bạn xem từng kết luận; nếu chạy lại lead,
    roster chép phát hiện của mọi advisor đòi sửa vào card lead.
  - Provider của profile thêm phải nằm trong `allow_providers`, nếu không roster từ chối trước khi chạy
    advisor nào.

## Review từng card

`roster review <dev card>` viết `<id>.review.md` cạnh card (chỉ được sửa chính nó) rồi chạy trên ghế:

- card gắn `security`, hoặc gate xếp `judgment` vì rủi ro bảo mật (`auth`, `privacy`, `secrets`,
  `untrusted`) → ghế `security` (Opus xhigh);
- còn lại → mức cao hơn giữa gate và dòng `review:` trong card; không có cả hai thì `judgment`;
- `review: none` thì bỏ qua, trừ khi gate hay `--level` đòi.

Reviewer làm gì:

- Soi 6 mặt: đúng đắn, bảo mật (kể cả dữ liệu cá nhân), dữ liệu, performance, phạm vi, test sẽ chập
  chờn (phụ thuộc thời gian hay trạng thái dùng chung).
- P0/P1 phải có đường xảy ra thật (input hay sự kiện mà card, project hay cách dùng bình thường tạo
  ra); lỗi chỉ input gượng ép mới gây ra là P2.
- Phát hiện mà card ghi bạn hay phiên chính đã chốt (hạ mức, nhận, dời sang card sau) thì không nêu lại
  ở mức cao hơn.
- Review lần sau của cùng card chuyển kết quả cũ, kèm `## Blockers / Questions` của lần đó, xuống
  `## Previous review` và nói từng phát hiện cũ đã sửa chưa.

Quy định cho phiên chính:

- Review mọi card dev đã xong trước khi commit, kể cả card tài liệu. `roster status` liệt kê card
  chưa có review.
- Card dừng `blocked` vì Blockers (câu hỏi, đường dẫn ngoài `owns`) thì trả lời và chạy lại trước khi
  review; roster từ chối review nó như vậy. Card chờ CI thì đã làm xong và được review.
- Như `run`, `review` nhận `--profile`, `--engine`, `--provider`, `--model`, `--effort` cho riêng lệnh đó.

## Review chéo

- **Theo một card:** `--also <profile>` thêm reviewer ngồi ghế cùng mức của profile đó
  (`--also codex-sub` với card `security` là Sol xhigh).
  - Chạy lần lượt (chạy cùng lúc thì hai lượt test đụng nhau ở DB test và Redis dùng chung), card
    riêng `<id>.review-<profile>.md`.
  - Card qua khi mọi reviewer `approve`; vòng sửa nhận phát hiện của mọi reviewer đòi sửa.
- **Theo run** (chỉ khi bạn bảo; mặc định mỗi review một người soát, phiên chính không hỏi): `"cross": true` trong `run.json` thì có
  thêm một người soát thuộc họ model khác, chạy sau người soát chính (bảng `review.cross.profiles`):
  - plan → advisor họ khác với lead (lead Claude → Astra);
  - card judgment / security → reviewer họ khác với người viết card (Claude viết → Codex soát, và
    ngược lại);
  - final review → reviewer họ khác với reviewer final chính;
  - card pattern thì không, để dành quota.
- Thiếu họ kia (project không cho, chưa đăng nhập, hết quota): roster bỏ qua với một dòng ghi chú,
  review chính quyết định. `--no-cross` tắt cho một lần.
- Chưa bật mặc định: chờ eval cho thấy reviewer codex bắt được lỗi mà Claude bỏ sót.

## Review cuối run

Review từng card chỉ so card đó với chính nó, nên lỗi nằm giữa các card không ai thấy: tên biến,
topic, mã lỗi lệch nhau; code lệch ADR; luồng đi qua nhiều card; việc không card nào nắm.

- **Khi nào:** mọi card sửa code đã approve (trước card kiểm cuối nếu plan có). roster từ chối chạy khi
  còn card dev chưa có review, trừ card lead ghi `review: none`.
- **Lệnh:** `roster review <lead card> --final` chạy một reviewer trên ghế `final` (Opus xhigh), đọc cả
  diff của run cùng Goal của lead, các ADR và Result từng card, viết `<id>.final-review.md`.
- **Hai lượt:**
  1. Tự soi trước mà chưa đọc review của từng card, để không bị neo (phiên chính tự bỏ những gì đã biết).
  2. Đọc các review và vòng sửa để kiểm: mỗi lỗi đã sửa có được sửa ở mọi chỗ cùng dạng, kể cả card
     khác; mỗi finding chưa sửa (thường là P2) có đúng mức không (lỗ hổng bảo mật bị xếp P2 thì nêu lại
     với đúng mức).
- Chỉ chạy kiểm tra để xác nhận một nghi vấn, không chạy lại toàn bộ.
- **Sửa sau review cuối:** P0/P1 phải sửa trong vòng bổ sung duy nhất của run.
  - Một card, hoặc khi việc sửa trải nhiều vùng thì vài card có `owns` không chồng nhau (`90a-…`,
    `90b-…`): một dev và một review ôm hai chục việc không liên quan thì làm việc nào cũng kém.
  - Các card đó chỉ chạy song song khi không card nào build, dựng hay kiểm thứ card khác đang sửa;
    còn lại xếp thứ tự bằng `after:`.
  - Card bổ sung được review như thường; review cuối không chạy lại cho chúng.
- **Run gộp theo phần** (PR-A rồi PR-B): mỗi mốc merge có một review cuối. Lần sau đánh dấu các card
  xong từ lần trước và giữ kết luận cũ. Sửa nhỏ của phiên chính (`roster fixed`) sau review cuối không
  đòi review cuối mới; card kiểm cuối đọc nó.
- Run chỉ một card, hoặc kế hoạch nhỏ (tối đa 2 card pattern), không cần review cuối, trừ khi
  `card_reviews` được bật. `roster status` nhắc khi run đã xong mà chưa có. `--also` cũng dùng được ở đây.

## Ít thời gian hay quota

`"card_reviews"` trong `run.json` bỏ review từng card, dồn cho review cuối. Phiên chính chỉ bật khi
bạn bảo.

| `run.json` | Review riêng từng card | Review cuối |
|---|---|---|
| (không ghi) | mọi card | soát chỗ giữa các card |
| `"card_reviews": "security"` | chỉ card tag `security` | đọc kỹ từng card còn lại như reviewer riêng của nó, rồi soát cả run |
| `"card_reviews": "none"` | không card nào | đọc kỹ mọi card, rồi soát cả run |

- Khi bật, run nào cũng phải có review cuối, dù nhỏ.
- Phiên chính vẫn tự chạy `roster review <card>` được nếu muốn soát riêng một card.
- Đánh đổi: lỗi lộ muộn hơn (card sau đã xây lên trên nó), và một reviewer phải đọc diff của cả run.

## Loại finding và `roster lessons`

Mỗi finding ghi loại ngay sau mức: `P1 [concurrency] path:line — …`. Danh sách đóng ở
`roles/reviewer.md` (`security`, `data`, `concurrency`, `query`, `contract`, `logic`, `errors`, `test`,
`docs`, `style`, `scope`, `ops`) và `roles/advisor.md` (thêm `plan-order`, `plan-dod`, `plan-card`,
`plan-spec`). Sổ sự kiện ghi số finding theo loại (`labels`).

`roster lessons` đọc finding của mọi card review, critique và review cuối trong `.roster/runs/` của
project, cộng các lần phiên chính sửa tay (`roster fixed`). Finding cũ chưa có loại thì đoán từ chữ.
Loại có P0, P1 hay sửa tay ở từ hai run trở lên là một bài học: lệnh in ví dụ và cách thường chặn nó
bằng code. Từ đó: thêm `checks` cho project, một lint, hay một hook (luật "Code over prose").

`roster retro <run>` làm việc đó cho một run: loại lỗi P0, P1 hay sửa tay của run cũng có ở run trước
thì in kèm một finding của run này và một của run trước, để người đọc xem có đúng là một lỗi lặp lại
không. Finding không chữ nào chỉ ra loại (nằm ở `logic` vì thiếu loại khác) và lần sửa tay một P2 không
tính là lặp lại. Cách chặn in theo loại chỉ là gợi ý; hai finding chỉ chung loại thì không có gì để đề
xuất.
