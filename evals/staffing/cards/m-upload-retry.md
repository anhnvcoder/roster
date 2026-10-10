---
id: m-upload-retry
role: dev
status: todo
attempts: 0
owns:
  - src/jobs/upload.job.ts
  - src/jobs/upload.job.spec.ts
---
# m-upload-retry

## Goal
Make the S3 upload job retry up to 3 times with exponential backoff on 5xx and timeout errors before failing the job.

## Edge cases
- 4xx errors do not retry.

## Definition of Done
- [ ] Job tests cover retry and give-up.
