# Cấu hình

Thứ tự trộn: `roster.json` (chung) < `.roster.json` gần nhất từ thư mục hiện tại trở lên < `run.json`
của run < cờ dòng lệnh. Dict trộn theo từng khoá; giá trị khác (chuỗi, danh sách) thì lớp sau thay.

## Mẫu

Một repo, chỉ dùng gói Claude và cho Jev đọc card, diff (ticket-booking):

```json
{"allow_providers": ["claude-sub", "openrouter-decisions"]}
```

Thư mục nhiều repo, công cụ bị sandbox chặn, một runtime dùng chung giữa các worktree và các file mà
phiên khác cũng sửa (svp):

```json
{
  "allow_providers": ["claude-sub", "openrouter-decisions"],
  "sandbox": false,
  "resources": {"svp-runtime": "cluster k3d, stack compose và các port cố định của svp"},
  "shared": ["backend/.env", "frontend/*.tsbuildinfo", "frontend/next-env.d.ts"]
}
```

`run.json` của một run (đặt cạnh `cards/`, phiên chính ghi khi bạn nói): review chéo, review trên key
trả phí, chỉ review riêng card security:

```json
{"cross": true, "review": "claude-api", "card_reviews": "security"}
```

## `roster.json` (chung)

| Khoá | Ý nghĩa |
|---|---|
| `profile` | profile mặc định (hoặc danh sách theo thứ tự ưu tiên) |
| `roles` | vai → lớp `judgment` hoặc `pattern` |
| `providers` | đường vào: `api` (`anthropic`, `openai`, `decisions`), `base_url`, `key_env`, `auth`, `codex_provider`, `pi_provider`, `models` (alias → id thật) |
| `gate` | model và `questions` của gate, `threshold` |
| `staffing` | model, `roles` được xếp hạng, `question`, `choices` (mô tả từng hạng), `floor` theo tag, `review_floor` theo dòng `review:` của card |
| `review.borderline` | khoảng xác suất được tính là judgment |
| `model_guards` | giữ một model khỏi vai hoặc tag, `instead` là ai ngồi thay |
| `profiles` | mỗi profile: `judgment`, `pattern`, `overrides` (theo vai), `tiers`, `review` (`judgment`, `pattern`, `plan`, `security`, `final`), `fallback`, `sandbox`, `extends` |

## `.roster.json` (của project)

Thường chỉ có:

| Khoá | Khi nào |
|---|---|
| `allow_providers` | luôn có: provider nào dữ liệu được đi tới ([bật cho project](../README.md#bật-cho-một-project)) |
| `sandbox: false` | công cụ của project bị sandbox chặn |
| `profile` | muốn ghim một profile |
| `profiles` | profile riêng (ví dụ một profile để việc tay chân chạy qua gateway) |
| `gate`, `staffing` | câu hỏi gate riêng, mô tả hạng riêng |
| `review_profile` | mọi review của project trên một profile (ví dụ `claude-api`) |
| `shared` | đường dẫn mà phiên khác hay bạn cũng sửa, xoá, commit, amend trong lúc card chạy (ví dụ mọi folder không phải code như `plans/`, `docs/`, `infra/`, ghi chép của mọi ticket). Ở đó thay đổi ngoài `owns` và HEAD đổi chỉ tính cho worker khi chính lệnh của nó nhắc tới, và `roster status` không coi là sửa sau run |
| `resources` | tài nguyên dùng chung (dưới) |
| `prices` | `{"codex-sub/sol": {"input": 1.25, "output": 10, "cache_read": 0.125}}` (USD mỗi triệu token; số ở đây chỉ là ví dụ, điền giá thật của gói bạn dùng): `roster stats` tính chi phí ước lượng từ token cho lượt mà engine không báo giá (Codex), ghi `~$… from tokens`; để trống thì các lượt đó vẫn là `unpriced` |
| `plan_rules` | `[{"pattern": "\\bgo test\\b", "why": "Go checks run through make"}]`: dòng Definition of Done khớp `pattern` là finding của critique plan (lệnh project cấm gọi thẳng) |
| `feature_map` | đường tới tài liệu bản đồ tính năng của project (`docs/feature-map.md`): mỗi tính năng có gì, người dùng tới đó bằng đường nào, cái gì chứng minh nó chạy. Lead, tester và reviewer được trỏ tới nó để dùng chung một bộ từ; `roster explore` đi theo nó |
| `checks` | lệnh kiểm của project roster chạy sau mỗi card dev, trước review ([dưới](#check-của-project)) |
| `limits` | giới hạn số của project (dòng mỗi khối comment, ký tự mỗi dòng comment, dòng mỗi file): roster đếm trên phần card dev vừa thêm, trước review ([dưới](#giới-hạn-của-project)) |

`roster init` không ghim profile, nên project đi theo `roster.json` chung. Không chép bảng mặc định vào đây, nếu không project sẽ không nhận được thay đổi của `roster.json` sau này.

## `run.json` (của một run)

| Khoá | Ý nghĩa |
|---|---|
| `profile` | profile (hoặc danh sách) cho mọi card của run |
| `review` | profile cho mọi review của run (plan, card, final) |
| `cross` | review chéo từ họ model khác ([review](review.md#review-chéo)) |
| `card_reviews` | `security` hoặc `none`: dồn review từng card cho review cuối ([review](review.md#ít-thời-gian-hay-quota)) |
| `p2` | `"followup"`: P2 còn lại sau review được gom bằng `roster followup` thành một card dev và phiên chính chạy luôn, không hỏi lại bạn; không có khoá này thì bạn quyết từng P2 |
| `budget` | `{"usd": 60, "hours": 12}`: khi sổ sự kiện cho thấy run đã tiêu tới mức này (tiền theo giá engine báo, giờ của mọi worker), roster không chạy thêm worker nào của run và bảo hỏi bạn: nâng mức hay dừng run |

## Tài nguyên dùng chung

`owns` chỉ chặn hai card cùng project sửa một file. Cluster k3d, stack compose, port cố định hay một
lần build nặng thì nằm ngoài project: hai worktree của một repo hay hai project khác nhau vẫn có thể
giẫm lên nhau.

- Khai trong `.roster.json`, mỗi tên kèm một dòng mô tả:

  ```json
  "resources": {"k3d-svp": "cluster k3d svp và registry của nó", "compose": "stack compose của repo"}
  ```

- Card dùng tài nguyên nào thì ghi `uses: [k3d-svp]`. Lead được roster đưa danh sách này và tự ghi;
  card review thừa hưởng `uses` của card dev. Tên phải có trong `resources`, gõ sai là exit 2.
- Trong lúc card chạy, roster giữ các tên đó trong sổ chung của cả máy (`~/.local/state/roster/uses/`)
  và từ chối (exit 2, nêu card đang giữ) mọi card khác ở bất kỳ project hay worktree nào cần cùng tên.
- Hai worktree dùng chung tên tài nguyên khi `.roster.json` của chúng khai báo giống nhau.
- **Port cố định không cần khai:** `uses: [port:3002]` hợp lệ ở mọi dự án mà không cần có trong
  `resources`, nên hai dự án cùng cần một port sẽ tự chạy lần lượt. Lead tự ghi cho card mở server
  trên port cố định.

## Giới hạn của project

Worker được dặn đếm vẫn hay ước lượng, rồi review đánh trượt card vì thừa một dòng, tốn một vòng sửa.
Project khai giới hạn trong `.roster.json` thì roster tự đếm:

```json
"limits": {
  "comment_lines": 4,
  "comment_chars": 120,
  "comment_head_lines": {"*/.github/workflows/**": 8},
  "comment_skip": "^\\s*(#|//)\\s*(shellcheck|renovate:|zizmor:)|^\\s*//(nolint|go:)",
  "comment_doc": {"first": "^\\s*# --", "next": "^(func|type|package|var|const)\\b"},
  "file_lines": {"*docs/adr/0*.md": 200}
}
```

- Comment là dòng chỉ có comment (`#`, `//`, `--` tuỳ đuôi file); trong Markdown chỉ tính comment
  nằm trong khối code có ngôn ngữ (```` ```sh ````, ```` ```go ````...), ngoài khối `#` là heading.
  `comment_skip`: directive của công cụ, không tính là comment. `comment_doc`: khối là doc comment
  của ngôn ngữ (dòng đầu khớp `first`, hoặc dòng code ngay sau khớp `next`) thì không giới hạn.
  File sinh (có dòng `// Code generated ... DO NOT EDIT.`) không đo: đo file nguồn của nó.
- Glob so với đường từ gốc project, kể cả worktree (`.worktrees/backend-r6/docs/adr/...`), và `*` khớp cả
  `/`: viết `*docs/adr/0*.md` thì bắt cả bản trong worktree.
- `line_chars` `{glob: n}`: dòng card thêm dài quá `n` ký tự (bọc văn bản); trong Markdown bỏ qua dòng bảng và
  dòng trong khối code. Bắt cả kiểu nối dòng để lách `file_lines`. Dòng card chỉ chạm vào (thay một
  dòng cũ vốn đã vượt, dài thêm không quá nửa `n`) không tính: bọc nó có thể đẩy file quá `file_lines`.
- Trần của `file_lines` là một số, hoặc `{"lines": 150, "counted": "^#{2,4} [0-9]+\\.", "at": 10, "then": 200}`:
  file có từ `at` dòng khớp `counted` trở lên (ADR có 10 mục § đánh số) được `then` dòng, còn lại `lines`.
- Chỉ tính phần card thêm: dòng comment nó thêm quá dài (cả dòng code có comment đuôi ` # `/` // `
  làm dòng vượt `comment_chars`), khối comment chứa dòng nó thêm quá số dòng,
  file nó làm dài thêm mà vượt trần. Vi phạm có sẵn từ trước không tính.
- Card dev xong mà vượt: roster ghi danh sách vào mục `## Over the project's limits` của card và cho
  đúng worker đó chạy thêm một lần chỉ để sửa các dòng ấy. Lần này không tính là vòng sửa. Còn vượt
  sau lần đó thì để review xử lý (dòng kết quả ghi `still over limits`).
- Không cần `limits`, roster vẫn bắt file card thêm mới bắt đầu bằng `#!` mà mode 644 (công cụ ghi file
  của worker không đặt bit chạy, README gọi `scripts/x.sh` thì hỏng ở mọi clone mới): vào cùng danh
  sách, worker `chmod +x` (hoặc bỏ dòng `#!` nếu file chỉ để source).

## Check của project

Một dòng trong Definition of Done là văn xuôi: worker có thể bỏ qua. Check mà project khai trong
`.roster.json` thì roster tự chạy sau mỗi card dev, trước review, cùng lượt với `limits`:

```json
"checks": [
  {"name": "diff-check", "run": "local-checks/diff-check.sh {repo} --base {base} -- {paths}",
   "paths": ["backend*/**", "worker*/**"], "timeout": 300}
]
```

- `run` là lệnh shell, chạy ở gốc project, một lần cho mỗi repo card đã đổi. `{repo}`: repo đó tính
  từ gốc; `{base}`: cây (tree) của repo trước khi card chạy; `{paths}`: các đường `owns` của card trong
  repo đó (đã quote, tính từ repo).
- `paths` (không bắt buộc): glob tính từ gốc; check chỉ chạy khi card đổi file khớp.
- Exit khác 0 là một finding, kèm 25 dòng cuối output. Finding vào mục `## Over the project's limits`
  cùng các dòng vượt `limits`, đúng worker đó sửa một lần (không tính vòng sửa), roster chạy lại
  check; còn fail thì để review (`still failing checks`).
- Card sở hữu `evidence/<card>/` của run mà để trống khi xong cũng là finding: lead giao thư mục đó
  cho card cần bằng chứng hơn một lệnh qua (chạy trên database, màn hình, race, script kiểm), và
  reviewer đọc nó trước diff.
- Không cần `checks`, roster vẫn kiểm script shell card ghi vào `evidence/<card>/` của run: thiếu
  `set -e` và `pipefail` ở 30 dòng đầu thì là finding, vì bước hỏng (hay bước nằm trong ống như
  `cmd | grep -v x`) vẫn kết thúc thành công và check không thể fail.
- Thêm check khi cùng một lỗi phải sửa lần thứ hai (`roster lessons` gom các lỗi lặp lại).

