# 0001. Kiểm bằng code trước khi tốn một lượt model review

- Trạng thái: Chấp nhận
- Ngày: 2026-11-26

## Bối cảnh

Đo trên sổ sự kiện (4.302 lượt, 10/10 tới 25/11/2026): critique plan đòi sửa ở 81% vòng (671 P1),
review card judgment đòi sửa ở 27% (1.579 P2), phiên chính sửa tay 361 lần. Đọc lại khoảng 1.400 finding
của một dự án khách hàng nhiều repo và svp thấy một phần lặp lại theo mẫu mà máy bắt được: hai card sở hữu cùng file mà không có
`after:`, final check không chạy sau mọi card dev, DoD grep cả `git diff`, script bằng chứng thiếu
`pipefail` nên không thể fail, luật lệnh của project (`docker` thiếu `env -u`, `kubectl` thiếu
`--context`). Mỗi lỗi như vậy tốn một vòng model để tìm và một vòng nữa để sửa; viết thêm một dòng
luật bằng chữ vào prompt không ngăn được lần sau.

Cách làm này theo "Code over prose": lỗi cần sửa lần thứ hai thì chặn ở tầng thấp nhất làm được
(thiết kế, lint/test/hook, rồi mới tới chữ).

## Quyết định

- Trước critique, roster tự kiểm plan (`runner.plan_problems`): thứ tự `after:` (chồng `owns`, final
  check, vòng lặp), chữ của từng card (thiếu Goal/DoD, grep diff không lọc `^+`, `plan_rules` của
  project, chép lại `## Definitions`). Kết quả vào card critique thành finding và in cảnh báo khi card
  liên quan chạy.
- Sau mỗi card dev, cùng lượt với `limits`, roster chạy `checks` của project (`.roster.json`) trên từng
  repo card đổi, kiểm script trong `evidence/<card>/` có dừng ở lỗi đầu tiên, và thư mục bằng chứng card
  sở hữu không bị để trống. Finding trả về đúng worker đó một lần, không tính vòng sửa.
- Reviewer đọc bằng chứng trước diff.
- Check cụ thể của một project nằm ở project (script trong project, `checks`, `plan_rules`); roster chỉ
  giữ những kiểm đúng cho mọi project.

## Hệ quả

- Mỗi lỗi máy bắt được không còn tốn vòng review; chi phí là thời gian chạy check sau mỗi card (giới hạn
  bằng `timeout` từng check).
- Một check báo nhầm sẽ làm worker sửa thứ không sai. Vì vậy chỉ thêm check khi lỗi đã lặp lại và đã đo
  số lần báo nhầm trên code hiện có (ví dụ `plan_rules` cho svp bị bỏ vì DoD hợp lệ dùng
  `env -u … docker run` và `go test -count=50`).
- Plan có `after:` vòng tròn trước đây làm roster đệ quy tới crash; bước kiểm plan nay báo nó thành
  finding.
