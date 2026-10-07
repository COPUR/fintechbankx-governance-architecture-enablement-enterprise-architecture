---
name: fbx-evidence-and-recovery
description: "Evidence standard and recovery playbook for work on the FinTechBankX loan, payment, open-finance and risk services: what counts as proof (re-run gates, red-then-green tests, ArchUnit, contract lint, cited file:line), how to review for invented or weak evidence such as compliance banners, how to record decisions, and which recovery step to take (retry, rework, revert, supersede, escalate). Use when reviewing a change, judging whether a claim is real, writing a PR or status update, or handling a wrong decision or a broken extraction."
---

# Evidence and recovery playbook

## 1. Evidence hierarchy (strongest first)

1. **Mechanical proof you ran:** the repo's gate re-executed on the change (`./gradlew test`, `archTest`, Redocly/AsyncAPI lint, gitleaks), with its exit code and test count.
2. **Red then green:** the new test fails on the code before the change and passes after it. Prove it by stashing the production change or checking out the parent commit in a throwaway worktree (`git worktree add ../tmp-red HEAD~1`).
3. **Cited reading:** `repo/path/File.java:123`, which the reader can open and check.
4. **Claims:** anything else, including old reports, ✅ banners in docs, regression reports under `test-reports/` and anything a previous session said. Mark them `unverified` until they reach level 1 or 2.

A test that cannot fail proves nothing. A green CI run on a branch that skipped tests (`-x test`, `--if-present` with no script) proves only that it compiled.

## 2. Reviewing for weak or invented evidence

- **Re-run, don't read the log.** Compare test counts and exit codes with what the author claimed.
- **Check each test fails for the right reason:** asserts on the specific domain exception (`InsufficientCreditException`, a rejected state transition), not "any exception".
- **Check citations against the code.** Line numbers drift; repos were split from the monorepo, so a path that existed in `enterprise-loan-management-system` may not exist in the fintechbankx repo.
- **Check the boundary, not only the behaviour:** a passing feature test with a JPA annotation in the domain module is still a failed change (see `fbx-hexagonal-service`).
- **Money and regulation get extra scrutiny:** rounding (`Money`, `BigDecimal` scale and `RoundingMode`), interest and installment schedules, idempotency keys, consent expiry, KYC state transitions and audit evidence need a test with concrete figures, not just a happy path.
- **Converging findings** from independent reviewers are a strong signal. Turn them into backlog items unless an acceptance criterion fails.

## 3. Decisions

- Record any non-trivial decision with its reversibility. Architecture decisions go to an ADR in `fintechbankx-governance-architecture-enablement-adr-runbooks/docs/adr/`; smaller ones in the PR description.
- An irreversible decision (data migration, contract removal, repo rename, topic deletion) needs the owner's explicit approval before it takes effect.
- Never delete a decision. Supersede it and link both ways.

## 4. Recovery ladder: use the cheapest rung that works

| Rung | When | How |
|---|---|---|
| Retry | A command or artifact is malformed | Fix the input once, naming what was wrong |
| Rework | A finding breaks an acceptance criterion or a guardrail | Change the code on the same branch; keep commits small |
| Revert | The change is wrong or the rework loop isn't converging after two passes | `git revert <sha>` per commit, newest first; never rewrite shared history |
| Supersede | A recorded decision proved wrong | New ADR with `Supersedes ADR-NNN` |
| Restore coupling explicitly | An extraction broke a caller in the monorepo | Re-route the caller through the published API/event (anti-corruption adapter) rather than copying the domain code back |
| Escalate | Only the owner can resolve it: a regulatory or security risk, a cross-context ownership dispute, missing business rules | Say once what is blocked and what you need |

## 5. Containment habits

- Nothing leaves the machine (push, PR, comment, deploy, apply) unless the user asked for it.
- Measure before asserting timing, coverage or behaviour.
- Keep one story or one extraction slice in flight at a time.
- When a status doc says "Completed", check the code or the CI run that would prove it before repeating it.

Related: `fbx-change-governance`, `fbx-hexagonal-service`.
