---
id: e-p99-latency
role: dev
status: todo
attempts: 0
owns:
  - docs/investigations/
---
# e-p99-latency

## Goal
p99 latency of the API spikes to 8s several times a day across unrelated endpoints; nothing obvious in the logs. Find out why.

## Edge cases
- Spikes do not line up with deploys.

## Definition of Done
- [ ] Cause identified with traces; mitigation proposed.
