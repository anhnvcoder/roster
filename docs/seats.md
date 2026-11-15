# Ai làm ghế nào

Nguồn thật là `roster.json`; `roster doctor` (và `roster init`) in bảng này cho đúng project và
profile đang dùng. Bảng dưới là của `claude-sub` (mặc định) và `codex-sub` lúc viết.

## Từng bước của một run

```
                     claude-sub (mặc định)   codex-sub
Bạn: "dùng roster cho …"
 │
 ▼  phiên chính viết card lead
① lead               Opus 5.5 high           Sol 6.1 high      đọc code, chia việc thành card dev
 │
 ▼  kế hoạch có ≥ 3 card, hoặc có card cần judgment / gắn security
② advisor            Fable 5.1 high          Astra high        approve | revise
                     + advisor của profile khác khi bạn bảo (--also <profile>), chạy song song
 │
 ▼  phiên chính sửa card theo phát hiện
③ DỪNG               bạn duyệt kế hoạch
 │
 ▼  từng card dev; card không phải chờ nhau thì chạy song song, tối đa 3
④ Jev xếp hạng       Jev 1.13 (cả hai)                         card security hay review: judgment: ít nhất senior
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
                     + reviewer của profile khác khi bạn bảo (--also <profile>), chạy lần lượt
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
⑧ báo cáo            roster status: ai làm, hạng, review, thời gian, chi phí, P2 còn lại → bạn quyết commit
```

- Mặc định là cột `claude-sub`. Cột `codex-sub` áp dụng khi run dùng profile đó (`run.json` hoặc
  `--profile`; codex phải đăng nhập ChatGPT).
- `claude-api` và provider Claude của gateway riêng xếp người như cột Claude, provider codex của gateway như cột codex, chỉ khác
  đường vào.
- Không có Jev (thiếu key, hoặc project không cho `openrouter-decisions`): dev chạy ghế mặc định của
  vai (Sonnet 5.5 high / Terra 6.1 high), mức review theo dòng `review:` của card.

## Bảng ghế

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

## Vì sao như vậy

- **Model mạnh nhất chỉ ở chỗ cần nhất.** Anthropic khuyên bắt đầu với Opus 5.5, nâng effort trước
  khi đổi model, và chỉ lên Fable 5.1 khi Opus ở xhigh/max vẫn không đủ. Vì thế Fable chỉ ngồi
  `expert` (card đã trượt ở Opus xhigh) và `advisor`.
- **Bên OpenAI tương tự:** Sol 6.1 gần bằng Astra mà rẻ hơn; Astra cho việc khó nhất, Terra 6.1 cho
  việc thường, Luna cho việc rõ ràng.
  - Cặp tương đương: Luna ↔ Haiku, Terra ↔ Sonnet, Sol ↔ Opus, Astra ↔ Fable.
  - Giá API (1M token vào/ra): Luna $0.10/$0.50, Terra 6.1 $1/$5, Sol 6.1 $2/$10, Astra $10/$50. Qua
    gói ChatGPT thì tính vào quota.
- **Dồn sức vào khâu kiểm:** advisor và review bảo mật được model hoặc effort cao nhất; người làm thì
  vừa đủ, trượt thì vòng sửa tự nâng hạng.
- **Fable tránh việc bảo mật:** Fable có bộ lọc an ninh mạng dễ chuyển yêu cầu sang Opus giữa chừng,
  khó đoán trong worker chạy không người. Quy tắc nằm ở `model_guards` ([cấu hình](config.md)).

## Dự phòng khi model không làm được

Hết quota, rate limit, model hay API lỗi, từ chối: roster chuyển sang bước dự phòng ngay trong lần
chạy đó.

- Claude: Fable → Opus → Sonnet, Opus → Sonnet, Haiku → Sonnet.
- Codex: Astra → Sol, Sol → Terra → Luna, Terra ↔ Luna.

## Đổi người làm bằng lời

Đổi được bất cứ lúc nào trong phiên: phiên chính ghi `.roster/runs/<run>/run.json` (áp dụng cho mọi
lệnh sau đó) hoặc thêm cờ vào đúng một lệnh. Không có câu nào dưới đây thì roster chỉ dùng
`claude-sub`.

| Bạn nói | Phiên chính làm |
|---|---|
| "dùng API" | `run.json` = profile `claude-api` (tốn tiền key trả phí) |
| "về lại sub", "bỏ API", "bỏ gateway" | xoá `run.json` |
| "dùng gateway" | `run.json` = các profile của gateway trong config riêng của máy, ví dụ `["gw-claude", "gw-codex"]` ([providers](providers.md#config-riêng-của-máy)) |
| "dùng gateway, lỗi thì về sub" | `run.json` = `["gw-claude", "gw-codex", "claude-sub"]` |
| "để gateway làm việc tay chân" | profile của project làm việc đó (card junior và mid qua gateway) |
| nêu tên một profile trong `.roster.json` của project | profile đó vào `run.json` |
| "thử ghế hẹp", "bớt Opus cho dev" | `run.json` = profile `claude-sub-lean`: như `claude-sub`, chỉ khác mô tả ghế mid/senior Jev đọc (card theo mẫu sẵn có, kể cả nhiều module, sang mid); đo bằng [`roster stats`](eval.md#sổ-sự-kiện-và-roster-stats) |
| "card này dùng API" | `--provider claude-api` cho đúng lệnh đó |
| "card này / review này / lead dùng codex của gateway" | `--engine codex --provider gw-codex --model sol` cho đúng lệnh đó |
| "chỉ codex review", "review bằng codex thôi" | `run.json` có `"review": "codex-sub"`: card vẫn theo profile của run, mọi review (plan, card, final) ngồi ghế review của `codex-sub` theo mức; profile khác cũng được (`"review": "gw-codex"`, `"review": "claude-api"`) |
| "review bằng agy", "codex hết quota, review bằng Argon" | `run.json` có `"review": "agy"` và `agy` trong `allow_providers` của project (sửa khi không card nào chạy): mọi review (plan, card, final) chạy Argon high qua agy |
| "mọi review của project dùng API" | `.roster.json` có `"review_profile": "claude-api"` (sửa giữa hai run): mọi run không có `review` trong `run.json` review trên profile đó |
| "chỉ review cuối", "bỏ review từng card", "ít quota" | `run.json` có `"card_reviews": "security"` ([review](review.md#ít-thời-gian-hay-quota)) |
| "review bằng Fable" | `roster review <card> --model fable` |
| "thêm advisor Astra", "review plan bằng cả Fable và Astra" | `roster review <lead card> --also codex-sub` (qua gateway: `--also gw-codex`) |
| "review chéo bằng codex", "thêm reviewer codex" | `roster review <dev card> --also codex-sub` cho card bạn nêu, không nêu thì card `security` |
