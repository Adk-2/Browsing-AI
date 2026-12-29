# Release preparation checklist

This is a reviewable portfolio release candidate, not an authorization to publish.
Entry HEAD is `93ad2ec`; substantial Milestone 19 work was already uncommitted. Final
evaluation/documentation preserve that work. The new runner observed one failed
expiry scenario; an initial full-suite run observed one async recovery failure. Both
remain documented even though isolated/sequential checks passed.

## Completed evidence

- [x] Actual system/module/call-chain/lifecycle/security/deployment review written.
- [x] Current README, genuine frontend captures, case study and timed demo guide prepared.
- [x] Fixed development research questions evaluated without changing serving behavior.
- [x] Frozen quality replay/review binding and security evaluation executed offline.
- [x] Browser completion, unauthorized proposals, queued cancellation and real SSE
  reconnect scenarios measured; failed expiry trial retained.
- [x] Container startup, active-job/SSE shutdown and history after recreation verified
  against a newly owned volume; original data/volumes untouched.
- [x] Dedicated real PostgreSQL/Redis cases executed using new tmpfs services.
- [x] Full regression executed; original failure log retained and unchanged sequential
  rerun recorded separately. No timeouts/assertions were loosened for the scorecard.
- [x] TypeScript checks/production compilation and Python dependency integrity checked.
- [x] Source/fixture hashes and screenshot preservation checked; local documentation
  links and narrow Git candidate/credential/cache audit recorded.
- [x] No paid service, live generation, model download or unnecessary install performed.

## Before authorizing a commit/tag

- [ ] Review all diffs, including **pre-existing Milestone 19 changes**, rather than
  treating `git diff` as Milestone 20-only work.
- [ ] Decide whether to commit Milestone 19 separately before the evaluation/docs.
  Do not use a blanket staging command that obscures ownership of existing work.
- [ ] Investigate timing-sensitive expiry/async recovery observations or explicitly
  accept the limited portfolio scope; do not describe all recorded trials as green.
- [ ] Accept the published research limitations: 5/21 reference-complete answerable
  development responses, 14/21 false abstentions, 5/14 fully correct frozen quality
  answers under assistant-authored review. No live-model accuracy claim.
- [ ] Manually inspect release candidates for private data; the provided filename/key
  signature audit does not prove general DLP or detect every credential format.
- [ ] Confirm ignored `.env`, `.local`, databases, caches, runtime outputs and new test
  volumes are not selected as release source. Keep all existing user data/volumes.
- [ ] Review immutable dependency/base-image pins and their maintenance policy; no CVE
  clean bill, reproducible-bitwise-build or image-size optimization claim was made.
- [ ] Choose a versioning policy. Frontend package version remains `0.18.0`; milestone
  numbers do not automatically assign a semantic version or authorize a tag.
- [ ] Provision/review a trusted local self-hosted runner only if wanted. A workflow
  file and local CI-equivalent success do not establish a remote Actions run.
- [ ] Obtain explicit authorization for staging, committing, tagging, publishing or
  pushing. None of these actions was performed by Milestone 20.

## Recommended commit message

For a **scoped Milestone 20** commit after reviewing the existing Milestone 19 work:

```text
docs: finalize WebWeaver portfolio and reproducible offline evaluation

Document actual architecture, trade-offs, demo flow and release limitations.
Add bounded fixture evaluation and read-only release audit tooling.
Record passing checks alongside research failures and timing-sensitive trials.
Preserve offline defaults, serving behavior and existing user data.
```

This is proposed text only. If earlier deployment changes are intentionally combined,
rewrite the commit scope/title to include them; do not imply they originated in this
documentation milestone. The checklist deliberately contains no executable staging,
tagging or publishing command.
