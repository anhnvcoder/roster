---
id: m-hashtag-limit
role: dev
status: todo
attempts: 0
owns:
  - src/posts/dto/create-post.dto.ts
  - src/components/PostComposer.tsx
---
# m-hashtag-limit

## Goal
Reject posts with more than 10 hashtags in `CreatePostDto` validation and show a counter `n/10` in the composer.

## Edge cases
- Hashtags counted case-insensitively, duplicates once.

## Definition of Done
- [ ] Validation and component tests pass.
