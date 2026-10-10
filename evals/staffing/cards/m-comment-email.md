---
id: m-comment-email
role: dev
status: todo
attempts: 0
owns:
  - src/notifications/
  - src/mail/templates/comment.hbs
---
# m-comment-email

## Goal
Send an email to a post's author when someone comments, using the existing mail service and a new template; respect the author's notification setting.

## Edge cases
- No email when the author comments on their own post.

## Definition of Done
- [ ] Notification tests pass.
