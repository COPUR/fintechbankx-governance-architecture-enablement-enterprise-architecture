---
name: fbx-change-governance
description: "How to make a change in any COPUR/fintechbankx-* repository or the enterprise-loan-management-system monorepo without breaking its governance: read the repo's rules first, respect ownership metadata, publication guardrails, the required CI gates (ci/build, ci/test, ci/security), status vocabulary, ADR triggers and review cadence. Use before starting work in an unfamiliar fintechbankx repo, when choosing a branch, commit or acceptance command, or when a default conflicts with a repo rule."
---

# Change governance across the FinTechBankX repositories

**Repository rules outrank agent defaults.** Every fintechbankx repository is a governed extraction from `enterprise-loan-management-system`; the enterprise-architecture repository is the source of truth for naming, ownership and guardrails.

## 1. Before the first edit

1. Read, in this order: `AGENTS.md` / `CLAUDE.md` (if present), `README.md` (ownership block), `CONTRIBUTING.md`, `MIGRATION_GRANULARITY.md`, `.github/workflows/*`, and the repo's own `.claude/skills/*/SKILL.md`. Load at most three skills per task.
2. Find the owner. The ownership metadata (`bounded_context`, `owning_squad`, `owning_tribe`, `review_cadence`, `data_owner`, `upstream_dependencies`, `published_events`, `consumed_events`) lives in `README.md` and `CODEOWNERS`. The canonical table is `docs/enterprisearchitecture/implementation-development/transformation/SPOTIFY_TRIBE_SQUAD_REPOSITORY_STRATEGY.md` in the enterprise-architecture repo. Use `fbx-domain-map` to place the change.
3. Isolate. Work on a branch cut from the trunk (`main`), never on `main`, `dev` or `staging`. Release branches are `release/<yyyy-mm>-<stream>`, hotfixes `hotfix/<ticket-or-incident-id>`; agent work uses the prefix the session or repo prescribes (for example `claude/...` or `codex/...`).
4. Measure the acceptance command, don't guess it. Run the gate you will cite once before you change anything, record how long it took and how many tests ran. If it is already red on the trunk, say so before you start.

## 2. The gates every repo runs

`.github/workflows/required-gates.yml` is the same everywhere (Java 23 Temurin, Node 22):

| Check | What it runs | Run it locally as |
|---|---|---|
| `ci/build` | `gradle --no-daemon clean assemble -x test` if a Gradle root exists; `npm ci && npm run build --if-present` if `package.json` exists | same commands (use `./gradlew` where a wrapper is committed) |
| `ci/test` | `gradle test`; `npm test --if-present`; Redocly lint of `openapi/*.yaml`, `api/openapi/*.yaml` or `src/main/resources/openapi/*.yaml`; in service repos also `scripts/ci/oasdiff-breaking.sh` (oasdiff 1.12.1 against `origin/main`) and `scripts/ci/fapi-dpop-guard.sh`; AsyncAPI validate of `asyncapi/*.y*ml`; **no `Map<String,Object>` in `*Controller.java`** | `npx -y @redocly/cli@1.27.1 lint <spec>`, `bash scripts/ci/oasdiff-breaking.sh`, `bash scripts/ci/fapi-dpop-guard.sh`, `npx -y @asyncapi/cli@2.13.0 validate <spec>` |
| `ci/security` | gitleaks 8.24.3 with the repo's `.gitleaks.toml` | `gitleaks detect --source . --no-git --redact --config .gitleaks.toml` |

Some repos also run `strict-mtls-enforcement.yml` (`npm run validate:strict-mtls`).

Known gaps you must not mistake for a pass:
- Only `fintechbankx-lendingpayments-payment-orchestration-request-to-pay` commits a Gradle wrapper; elsewhere CI uses a system `gradle` (9.x, Java 23 toolchain).
- `.ci/allow-gradle-fail` (all `openfinance-*` repos and `platform-event-streaming-kafka`) makes Gradle build and test failures non-blocking. A green check there does not mean the code compiles. Never add this marker; removing it is the goal.
- `riskcompliance-*` `settings.gradle` includes no modules, and `customer-profile-kyc-core` has no `settings.gradle` and references `:shared-kernel` which it does not contain, so those builds don't exercise the module tests yet.
- The `Jenkinsfile`, `.gitlab-ci.yml` and `templates/github/workflows/ci.yml` copies reference monorepo-only paths (`tools/validation/*`, `services/openfinance-*`). They are not gates in the split repos.

`.github/workflows/publication-guardrails.yml` (documentation repos) also fails on:
- local machine paths and identity strings (macOS, Linux or Windows user home-directory prefixes, and the owner's local username);
- secret-like patterns (private key headers, cloud access key ids, GitHub tokens, a `secret` + `key` identifier, a password assignment);
- README links whose repo-local target does not exist.

So: write paths as placeholders (`<repo-root>/...`, `$HOME/...`), never paste real credentials or placeholder assignments that look like them, and check every relative link you add to a `README.md`.

## 3. Rules that need an ADR or Board approval

Raise an ADR in `fintechbankx-governance-architecture-enablement-adr-runbooks` (`docs/adr/ADR-NNN-kebab-title.md`, sections `Status`, `Date`, `Context`, `Decision`, `Consequences`) and stop for the owner's decision when a change would:
- move a capability or aggregate to a different bounded context or repository;
- let one service read another service's database or schema (forbidden by `SERVICE_DATA_OWNERSHIP_MATRIX.md`);
- put domain logic in a platform repository;
- break or re-version a published API or event contract;
- name a repo, app, topic or schema outside the naming standard (`NAMING_CONVENTION_DDD_EDA_BUSINESS_CONTEXT.md`);
- weaken an ownership, contract or security control.

ADR numbers have collided before: the monorepo spreads ADRs over `docs/adr/`, `docs/architecture/adr/` and `docs/architecture/decisions/`, holds two different ADR-007s and two different ADR-012s, and runs to ADR-015. Take the next number after the highest one across **all** of those folders and the adr-runbooks repo, and name any ADR you supersede.

## 4. Status vocabulary and honesty

- Describe target-state material as **Proposed** until the owning squad has merged and released it. Do not call anything "deployed", "production-ready" or "compliant" unless you can cite the evidence (a run, a release, a signed review).
- Several historic docs carry ✅ "COMPLIANT" banners. Treat them as claims, not evidence (see `fbx-evidence-and-recovery`).

## 5. Commits and pull requests

- Conventional commits, scoped by area, as the history shows: `docs(architecture): ...`, `ci: ...`, `chore(migration): ...`, `feat(<context>): ...`.
- Keep each commit green on its own, so any commit is a safe rollback point.
- If the repo pins generated files (OpenAPI bundles, golden snapshots, manifests), regenerate them in the same commit.
- PRs are drafts until the three required checks pass. The PR body says which repo rules applied and which gate output proves the change.
- External actions (push, PR, comment, release, deploy, `terraform apply`, topic creation on a shared cluster) happen only when the user asked for them.

## Checklist

- [ ] repo rules and ownership block read; owning squad known
- [ ] branch is off `main` and follows the repo's prefix rule
- [ ] acceptance command measured on the trunk first
- [ ] no local paths, identities or secret-like strings added
- [ ] README links resolve
- [ ] ADR raised for any change listed in section 3
- [ ] `ci/build`, `ci/test`, `ci/security` equivalents run locally and green

Related: `fbx-domain-map`, `fbx-evidence-and-recovery`, `fbx-contracts-and-events`.
