# FinTechBankX programme: consolidated project memory

As of 2026-10-17, end of round 10. This is the single hand-over record for the monolith-to-microservices programme. It is compiled from the project memory and the final state each working thread wrote when the project was wrapped up. Where they disagree, the threads' final state wins. Heads are short commit SHAs on each PR's branch. Nothing listed here is merged unless it says so; the owner merges.

Contents:

1. [Programme and guardrails](#1-programme-and-guardrails)
2. [Standing owner rules](#2-standing-owner-rules)
3. [Repositories, open PRs and final heads](#3-repositories-open-prs-and-final-heads)
4. [What is done](#4-what-is-done)
5. [Open findings](#5-open-findings)
6. [Waiting on the owner](#6-waiting-on-the-owner)
7. [How to resume](#7-how-to-resume)

## 1. Programme and guardrails

### Goal

Extract the monolith `COPUR/enterprise-loan-management-system` (branch `master`) into the 26 guardrail domains as DDD hexagonal Spring Boot microservices in the `COPUR/fintechbankx-*` repositories, test-driven, each with deployment scripts, and then regress every service against the monolith with the parity suite (monolith PR #103).

Nine monolith capabilities fit no domain: amanahfi, masrufi, the accounts ledger, analytics, and five open-finance extensions. Where they go is an open owner decision.

### Architecture guardrails (binding)

- One package root per service, no cross-repo imports, hexagonal ports and adapters, the five ArchUnit rules, private data stores, TDD (a failing test before the fix).
- Guardrail 4a, TLS: exactly one `sslmode=verify-full` with the RDS CA bundle as root cert; Kafka uses `SASL_SSL` or `SSL` only; the startup TLS assertion is on by default and off only for the local profile and tests. Services need `SPRING_PROFILES_ACTIVE=local` to start without TLS (the fbx-local compose in cicd-templates).
- Charts: every service chart vendors the chart guard from cicd-templates as `templates/_fbx_helpers.tpl`, checked byte for byte by `scripts/ci/verify-vendored-guard.sh`. The 15 services still vendor the 6b6c317 guard (sha256 prefix 8ba2e4a1). The new reference guard on cicd-templates #11 has sha256 prefix b5c1d46f; services re-vendor after cicd-templates merges. The "Chart refusals" list in EA is a minimum; the cicd-templates `_helpers.tpl` is its reference.
- Charts ship no network, mesh, secret-store or alert resources, and no datasource, flyway, liquibase or r2dbc URL keys. Migration Jobs run on their own hook ServiceAccount; the helper supplies the component label. Quote every interpolated value.
- Events (ADR-019): one Kafka topic per aggregate, `evt.<ctx>.<aggregate>.v<major>`, keyed by aggregateId, with an `eventType` header. Unknown types are skipped; a missing header is counted, warned and committed; a header/envelope mismatch for a handled type goes to the DLQ (`evt.<ctx>.<aggregate>.dlq.v<major>`, consumer-owned). A breaking change is a new `.v2` stream.
- TPP APIs (ADR-025): a fixed 404 for an unknown path id, a uniform 403 for body, header or query ids. TPPs are DPoP-only; DPoP is not required for internal service callers.
- Platform rules: secrets live under `<env>/<slug>/...`; MSK egress only for pods labelled `app.kubernetes.io/component: service`; one Keycloak client per service with `aud` equal to the service id; alerts live only in observability, routed by squad; no identifiers in Micrometer tags; the Keycloak link alert stays at warning until customer #13 deploys; outbox follows ADR-021 decision 4.
- Contracts: payments refuses before screening when KYC is unknown; risk policy rsk-policy-v3 requires `paymentType`; customer credit release answers 422 `RESERVATION_NOT_FOUND` or `RELEASE_EXCEEDS_RESERVATION`; loan answers 409 `CREDIT_RESERVATION_HELD_FOR_OPERATOR`, and a reserve hitting either code raises a non-retryable 422; `CREDIT_RESERVATION_SWEEP_ENABLED` stays false until customer #13 deploys; consent expiry is capped at 90 days pending a card.

### Parity

- Only a full `PARITY_CUTOVER=true` run is cut-over evidence. `--cutover` fails on any unapproved rule; `sameAs` makes a differing response a NOT_UNIFORM regression.
- The approval list (shared folder `governance/parity-rules/APPROVAL_LIST.md`) tracks the registry at #103 08202bc5: 111 rules (90 approve, 14 approve once decided, 4 decide, 3 document only). The five round-5 rules and CU-14 are still proposed, so `--cutover` keeps failing until the owner approves.
- Round-10 parity (response-only, registry 08202bc5/02912978, 111 rules): 14 rows, R = 0, no NOT_UNIFORM, identical to round 9. Without rules every row fails, as expected. Match/intentional/regression per row: LP-01 loan f9ecadf 1/19/0; LP-05 payments 6fa68d0 0/16/0; CR-01 (with CU-14) customer bf75f74 4/10/0; CR-04 risk a2f7bb0 1/13/0; CR-08 compliance 9ff63d6 1/9/0; LP-08 mandates 65d4bd5 5/14/0; LP-09 bulk ac886e7 3/15/0; LP-10 RtP 71a8abf 3/12/0; retail 3/6/0; metadata 3/5/0; corporate 4/5/0; payee 2/3/0; ATM 2/3/0; products 4/2/0 (open finance at its final heads). CRC's rows ran on its round-10 heads; CRC's later final heads (a649298, d859eb3, 33214cd) are not yet in a parity run. Run folders: shared folder `regression/runs/2026-10-17-<row>-<head>/`.
- Why `--cutover` still fails: no rule is approved (two are pending_decision, expiring 2026-11-08); domain events and stored state are not compared; migrated-record parity (LP-02, CR-02) is not built; a cut-over run needs a fresh ephemeral environment, never run live.
- Not covered: event and stored-state comparison (the cut-over blocker); LP-02 and CR-02; loan's 422 on reserve; the risk and compliance runtime-role guards (off under the local profile); products' history guard and records with no eventType in retail, metadata and corporate.
- The ephemeral environment has not run live; cut-over evidence needs a fresh environment. `LEGACY_OPEN_FINANCE_HOST` is an unknown operator fact.

## 2. Standing owner rules

- **Model and effort.** Pick each agent's model and effort for its task: smallest models at low effort for mechanical work (file and memory edits, searches), mid-tier at medium for builds, tests and parity runs, the largest at high only for unknown root causes and for the pinned role agents. Thread sessions run at medium. Max effort only when the owner names a problem for it. Per-task table: shared folder `governance/model-and-effort.md`.
- **Economy harness** (shared folder `governance/economy-plan.md`). Work in rounds: one push per repo per round, one end-of-round message per thread, one coordinator relay per round (blockers excepted), diff-only re-checks, parity per frozen head set. Repeat until there is no blocker or major and R = 0.
- **Resume rule.** When the owner writes "resume", select the recommended option on pending choices, resume the task, and finish by writing updated per-thread memory. The owner wants no idle waiting.
- **No hosted GitHub Actions.** Evidence is quoted local runs, listed per repo type in shared folder `governance/ci-runner/README.md` (with `run-workflow-job.py`, `check-guardrail-fixtures.sh` and `tool-downloads-by-arch.snippet.sh`). A red hosted check on a private repo is the billing block (runner id 0, about 3 s), not a finding.
- **Self-hosted Mac runner.** Longer term, CI runs on the owner's Mac: `setup-fbx-ci-runner.sh` starts a Lima arm64 Ubuntu VM with one runner per private repo, label `fbx-ci`, and sets the repository variable `CI_RUNNER`. It refuses public repos and refuses to run if the `ci-runner` user is an admin. Private repos use `runs-on: ${{ vars.CI_RUNNER || 'ubuntu-latest' }}`; public repos keep hosted runners (free). The owner said "Switch all" and "yes, switch the runner".
- **What agents never do.** Merge, delete branches, change branch protection, create labels, apply Terraform, or touch production. Required approvals are 0 on `main`; CODEOWNERS (@COPUR) only enforce if code-owner review is turned on.
- **Commits.** End with the Co-Authored-By and Claude-Session trailers. No model identifiers, local paths or secrets in commits, PRs or pushed files.

## 3. Repositories, open PRs and final heads

All PRs are drafts unless marked open. The owning thread pushes only to its own PR branch.

### Lending and payments (branch `claude/lending-payments-deployable-zxfdi1`, loan and payments on `claude/project-thread-ty79y4`)

| Repo | PR | Head | Visibility |
|---|---|---|---|
| lendingpayments-loan-lifecycle-core | #14 | f9ecadf | public |
| lendingpayments-payment-orchestration-initiation-settlement (payments) | #14 | 6fa68d0 | private |
| lendingpayments-payment-orchestration-recurring-mandates | #13 | 65d4bd5 | public |
| lendingpayments-payment-orchestration-bulk-orchestration | #13 | ac886e7 | public |
| lendingpayments-payment-orchestration-request-to-pay | #14 | 71a8abf | public |
| governance-api-contracts-asyncapi-catalog | #13 | b5d98e9 | public |

### Customer, risk and compliance (branch `claude/customer-risk-compliance-deployable-ygi0zo`)

| Repo | PR | Head |
|---|---|---|
| customer-profile-kyc-core | #13 | a649298 |
| riskcompliance-risk-decisioning-core | #13 | d859eb3 |
| riskcompliance-compliance-evidence-core | #13 | 33214cd |
| governance-api-contracts-asyncapi-catalog | #11 | 0637cb1 |

Customer #13 merges after, or together with, loan #14's credit adapter change (reserve and release return the credit position; errors are 404 or 422).

### Open finance (branch `claude/openfinance-deployable-ra36dq`)

| Repo | PR | Head | Visibility |
|---|---|---|---|
| openfinance-consent-auth-service | #13 | ee83d61 | private |
| openfinance-payee-metadata-payee-verification | #13 | c7cc611 | public |
| openfinance-open-data-atm-directory | #14 | 328bb06 | public |
| openfinance-open-data-products-catalog | #14 | fd513b9 | public |
| openfinance-retail-data-personal-financial | #14 | 545909f | private |
| openfinance-payee-metadata-banking-metadata | #14 | 0e2de7f | private |
| openfinance-corporate-data-business-financial | #14 | d249d47 | private |
| governance-api-contracts-asyncapi-catalog | #12 | 11068e3 | public |

### Platform (branch `claude/platform-deployable-tkl0z7`)

| Repo | PR | Head |
|---|---|---|
| platform-delivery-iac-terraform-modules | #11 | 02b963e |
| platform-delivery-iac-cicd-templates | #11 | 033332f |
| platform-event-streaming-kafka | #12 | 68bd911 |
| platform-mesh-security-service-mesh | #11 | 03d61ae |
| platform-identity-iam-keycloak-ldap | #11 | 963c089 |
| platform-observability-sre-operations | #11 | 8c05484 |

Kafka #12 replaces Kafka #11 (#11's net tree is an ancestor of #12). Close #11.

### Governance (branch `claude/governance-alignment-5f4h5h`)

| Repo | PR | Head |
|---|---|---|
| governance-architecture-enablement-enterprise-architecture (EA) | #15 (open) | 7b6ca3f |
| governance-architecture-enablement-adr-runbooks | #10 | 1e1c4c9 |
| governance-api-contracts-openapi-catalog | #12 | 5256729 |
| governance-api-contracts-schema-registry | #9 | 66e2a5b |
| governance-api-contracts-asyncapi-catalog | #10 | 0c6977f (all seven checks green) |

### Agent harness (EA, branch `claude/agent-model-effort-5vbd5q`)

| PR | Head | Note |
|---|---|---|
| EA #16 | 25fc74b | Stacked on #15; contains #15 at 02734f5, so it is behind #15's 7b6ca3f. Touches only `.claude/`. |

### Regression (monolith)

| PR | Head | Note |
|---|---|---|
| enterprise-loan-management-system #103 | 02912978 | Parity suite and registry (08202bc5 plus the runner switch on 20 jobs); base `master`. Last role-agent re-check at 08202bc5: 0 blocking, 0 major, 0 minor. |

Local gate at 08202bc5 (harness, oracles and catalog are byte-identical at 02912978): parity-harness 187, open-finance-oracle 48, monolith-oracle 8 tests, 0 failed.

### Agent hooks (EA)

| PR | Head | Note |
|---|---|---|
| EA #17 | 945abb2 | Agent hooks and per-context skills; independent of #15 and #16. |

### Older PRs from the superseded "Fix gaps" work (branch `claude/project-thread-nfwa8t`, open, waiting to be merged or closed)

| Repo | PR | What |
|---|---|---|
| open finance corporate, ATM, products, metadata, retail | #13 each | Remove the CI bypass |
| openfinance payee-verification | #12 | Remove the CI bypass |
| openfinance consent-auth | #12 | Restore seven dropped out-ports, remove the bypass |
| risk, compliance, customer | #11 each | Standalone module builds |
| platform-event-streaming-kafka | #11 | Superseded by #12: close |
| adr-runbooks | #9 | Unique ADR numbers and CI check; governance #10 builds on it |
| enterprise-loan-management-system | #102 | Sync script no longer drops `port/out`; blocked until #101 lands, then merge `master` into it; CodeQL needs code scanning enabled by an admin |

Do not re-sync split repos from the monolith until #102 is merged; after any re-sync, check each repo for `domain/port/out`.

## 4. What is done

- **All service repos are deployable services.** Loan, payments, mandates, bulk, request-to-pay, customer, risk, compliance and the seven open-finance services each have a hexagonal Spring service with its own database and migrations, a Helm chart vendoring the guard, the startup TLS assertion, Terraform and CI gates. Open-finance services also have data-migration rehearsals.
- **Local evidence, last rounds** (no hosted Actions):
  - Lending: gradle check loan 357/0, payments 271/0, mandates 232/0, RtP 307/0, bulk 285/0 (on a fresh DB); chart guard verifier passes in all five charts; catalog npm test 50/50. Round 10: fixtures passed and path and secret scans exit 0 on all six.
  - CRC: gradle with a required test DB on PostgreSQL 16: customer 424, risk 289, compliance 268 tests, 0 failures; helm render and must-fail probes, verify-vendored-guard, kubeconform, terraform test (customer 17), redocly, oasdiff, FAPI/DPoP, AsyncAPI validate, gitleaks and guardrail fixtures pass.
  - Open finance: gradle check exits 0 in all seven (consent 376, payee 219, ATM 140, products 125, retail 269, metadata 245, corporate 269 tests; some DB and cache integration tests skipped without a container runtime); every Helm step exits 0; the image cacerts check holds 0 RDS CAs in retail, metadata and corporate; asyncapi #12 npm test 54/54.
  - Platform: cicd-templates validate-chart 537/537, npm test 314 pass and 1 skipped; Kafka 48/48; mesh 167/167 and strict-mTLS over 642 documents; identity 96/96; observability validate-all passed (647 redaction checks, 274 of 274 mutants killed). 15 of 15 service chart helm jobs passed locally at the round-9 service heads.
- **Round-9 majors fixed:** the scan passing silently without ripgrep (now a pinned ripgrep 14.1.0 download with a checksum); the stray `$` in open finance's `deployability.yml:51` image reference; governance's filter that dropped whole lines on placeholder or boolean prefixes.
- **CRC:** `DatabaseMigration` refuses the context while a Flyway migration is pending (red first in all three); charts refuse the JPA, SQL-init, Hibernate and persistence key families (risk and compliance) with pinned reject probes; the customer KMS database key limits key users to RDS and Secrets Manager via `kms:ViaService`, allows CreateGrant only for AWS resources, requires same-account key users, and adds `database_key_admin_role_arns` with denies on key-policy, deletion and disable actions.
- **Platform:** CODEOWNERS on cicd-templates guard and CI files; ServiceMonitor namespace quoted; the guard refuses `spring.main.*` and Kafka SASL/JAAS names; mesh gives lending migration Jobs their own hook ServiceAccounts; identity and observability run on `CI_RUNNER` with read-only tokens and arch-pinned downloads.
- **Governance:** the secret-scan reference is asyncapi #10 0c6977f: top-level `permissions: contents: read`, rg with `--hidden`, a fixture self-test run before the scan (`scripts/ci/check-guardrail-fixtures.sh`, 40 must-hit and 33 must-pass lines), and the exemption hook `.github/guardrail-exemptions.txt` (file, TAB, exact line text, TAB, reason). EA 4a rewritten; ADR-019 mismatch rule limited to handled types; approval list at 111 rules; EA workflows on `CI_RUNNER`.
- **Runner switch:** the private repos EA, payments, monolith #103, open finance's private four, identity and observability use `vars.CI_RUNNER`. Public repos stay on hosted runners.
- **Agent harness (EA #16):** pinned role agents (security-compliance at xhigh; application, quality, data-contracts, platform and domain architects at high; migration lead at medium), cheap task agents (scout, scribe, runner, investigator) and a round planner `fbx-orchestrator` with the `fbx-orchestrate` skill. The planner only plans, because project sessions allow no nested agents; the session dispatches its rows. Agents load only from `.claude/agents` folders a session watched since start.
- **Closed:** customer #12 (superseded by #13, which contains it); asyncapi #9 (closed unmerged, superseded by #10); the security-audit skill PR merged.

## 5. Open findings

Severity is the review's. "Seen at" heads are the heads the finding was read on.

### Governance scan reference

The review rated 1d2f6b8; 0c6977f (the newer reference, green) has not been rated yet.

- MAJOR, seen at 11068e3: the PATTERN at `publication-guardrails.yml:30` is double-escaped, so plain password assignments are not reported. Not re-checked at the newer reference.
- MAJOR: branch provenance. The open-finance copies cite 54a6c94, which is not reachable from 11068e3. The canonical branch for the reference is undecided.
- MAJOR (security) / minor (platform): dot-paths were not scanned without `--hidden`. 0c6977f adds `--hidden`; copies still at 1d2f6b8 or older carry the gap.
- Minors at 1d2f6b8: a getter, env lookup or get-method followed by a literal passes; quoted keys ending in password are not reported (0 of 3 shapes, top priority); backtick, env.NAME-shaped and Terraform-shaped literals pass; a required-variable form stops at the first space; a value opening with a comma, semicolon or hash reads as empty. Residuals named at 0c6977f: an uppercase `env.HUNTER` passes, and a comment after a real placeholder passes.
- Process: the shared fixture checker tests the 0c6977f design, so it is not an acceptance test for 1d2f6b8 copies. The CI_RUNNER contract is undocumented in EA `required-gates.yml:15`. The catalog check `check-asyncapi-catalog.mjs:80-82` is fail-open.

### Lending (round-10 heads)

- Round-9 guardrail major fixed in all six.
- MINOR: loan, payments and mandates exempt a literal env-fallback test-DB password at `publication-guardrails.yml:98`; remove the fallback and its entry (RtP already requires `TEST_DB_PASSWORD`).
- MINOR: the inline exemption block differs from governance's exemption file.
- MAJOR once hidden paths are scanned: literal CI database passwords in hidden workflow files (loan 6, payments 6, mandates 2, RtP 2, bulk 2). Same class as open finance below.
- The review's round-10 diff of lending was still running at the wrap-up.

### CRC

- MINOR (each repo): the exemption lists are whole-file globs on test sources with no line text; rewrite as exact path plus line text, ideally into governance's exemption file.
- MINOR (customer): the Hibernate and SQL-init key family still renders at `_helpers.tpl:256`; risk and compliance refuse it.
- MINOR (each): the service's own Flyway-mode key still renders (customer :256, risk :248, compliance :234). Defence in depth only.
- MINOR (customer): KMS key administration goes to IAM through the root statement at `main.tf:71`; platform named the key-admin roles (below), wiring them is next. IAM evaluation is unverified (mocked provider).
- Open with others: observability outbox-age alert merge; the compliance AsyncAPI data-contracts review; the KMS sandbox apply and snapshot-restore drill (needs AWS access).

### Open finance

- MAJOR (consent): the scanner self-test was deleted in ee83d61; the column-name exemption ignores the value after the name in 8 files; the comparison-operator ALLOW entry matches a truncated token (`ConfiguredInternalCredentialAdapter.java:24`); a colon-free shell default (`verify-backfill.sh:50`) is not reported.
- MAJOR (all seven): dot-paths are not scanned in their copies (0 of 30 probes reported).
- MAJOR: literal CI database passwords in the `.github` workflows of consent, ATM, payee and products, and consent's `.gitlab-ci.yml`. Owners confirm they are CI-only, and rotate if reused anywhere.
- MAJOR (metadata): 13 test files under `shared/` are excluded by `build.gradle:66-70`, so `GatewaySecurityTest` never compiles.
- Correction: open finance's round-9 gate note says no Java changed; five test files did change. The changed classes were run (consent 25, ATM 24, payee 24, 0 failures); full suites were not re-run on those heads.
- History: 12 generic-API-key hits in a gitleaks history scan, all short test or fixture values (unverified). Rotate any real value; a history rewrite needs owner approval.
- Minors: quoted key with the value on the next line; consent CODEOWNERS misses gitleaks files and `guard-upstream-cases.sh`; stale `.gitleaksignore` entries (retail 2, corporate 5, metadata 6); ATM now refuses a namespace value while the other six charts still take it; corporate uses `redis:7` where others use `redis:7-alpine`; payee and products have unpinned downloads; a broad `*.err` gitignore in products.
- Carried: the read model is not rebuildable from events in retail, metadata and corporate; Mongo-backed integration tests are unverified without docker.
- Next port: 0c6977f will hit the `env("TEST_DB_PASSWORD", "<literal>")` fallbacks in payee and products.

### Platform

- Next re-vendor (service threads): re-pin the guard digest to b5c1d46f and add the CODEOWNERS block; replace the amd64-only oasdiff, gitleaks and kubeconform downloads with the arch snippet, or they fail on the arm64 runner.
- Next round (platform): add the schema-management key refusal to the reference guard (with must-fail and pass cases); the chart README CODEOWNERS handle is still a placeholder; `charts/fintechbankx-service/.debug/` is tracked; compose tests leave a large temporary PostgreSQL directory per run; service-env still accepts `SPRING_MAIN_*` and Kafka security names; Terraform gate scope and the Keycloak pgaudit bypass pass-through; the mesh review of `verify-vendored-guard.sh` was not done.
- MAJOR if persistent: `CI_RUNNER` runners would be shared between untrusted PR jobs and gates; fork-PR execution is an open question; ephemeral runners need a change to the runner script. The runner must also provide Docker for service containers, passwordless sudo for install steps, and arm64 execution.
- Observability: the Keycloak link alert returns to critical after customer #13 deploys.

### Agent harness

- The orchestrator has only run in plan mode; the first real round should dispatch its rows and check each against its "done when".
- EA #16 is behind #15; merge #15's head into it (no rebase) before #16 merges.

## 6. Waiting on the owner

### Merges, in order

1. **Platform** (no order among them): terraform-modules #11, cicd-templates #11, Kafka #12, mesh #11, identity #11, observability #11. Close Kafka #11.
2. **Provider services**: loan #14 with or before customer #13; payments #14, mandates #13, bulk #13, RtP #14; risk #13, compliance #13; the seven open-finance PRs.
3. **Catalogs**: asyncapi #10 first, then #11, #12 and #13, each only after its provider PRs. Whichever of #12 or #13 merges second uses the review's resolved README (shared folder `review/round9/asyncapi-README-resolved-proposed.md`). After #13, governance runs one schema-registry sync.
4. **Governance**: adr-runbooks #10 (after ADR #9), openapi #12, schema-registry #9, then EA #15, then EA #16. EA #17 (agent hooks) is independent and can merge any time.
5. **Monolith**: #101, then #102 after `master` is merged into it; #103 once its checks are green (confirm CodeQL works on the arm64 runner, or keep `codeql.yml` on `ubuntu-latest`).
6. **Older "Fix gaps" PRs**: merge or close the open-finance bypass removals, consent #12 and risk, compliance and customer #11 (the newer pillar PRs carry the same intent).

### Approvals and cards

- Approve governance's splice push: three files from asyncapi 0c6977f into EA, adr-runbooks, openapi and schema-registry (EA keeps its `CI_RUNNER` lines).
- Answer the open decision cards: consents; accounts; Keycloak permission residual-risk sign-off; loan payoff; PISP intent; compliance reason codes; credit score on events and the loan-eligibility owner; corporate balances; parity approver; PR plan secret read; VRP and bulk file; PEP thresholds; RtP decider (accept and reject authority) and RtP consent naming and validity; attested defaults; products import credential and `operator_arn`; RESTRICTED balances (retail); `log_statement=ddl`; the 90-day versus 365-day consent cap; CRC's Resume/Push/Stop card; lending's bulk refuse-probe card; bulk consent-to-file binding and replay; payments screening attestation; outbox gauge; mandates and accounts API owner; the held RtP PSU-bound token.
- Approve the parity rules in the approval list, including the five round-5 rules and CU-14.
- Decide where the nine unhomed monolith capabilities go.
- Decide whether agent pins and commit trailers may carry model identifiers (the trailer requirement and the no-identifier rule conflict).
- Confirm the canonical branch for the scan reference.
- Review EA #17, the agent hooks and per-context skills.

### Operator facts and infrastructure

- Per environment: account ids and Identity Center role suffixes for customer's `database_key_user_role_arns` (deployer tf-apply role, DBA permission-set role, a restore role only if restores run outside Terraform; no cross-account backup roles) and `database_key_admin_role_arns` (deployer `gha-<env>-cus-profile-kyc-tf-apply` plus a break-glass administrator role; DisableKey and EnableKey for break-glass only). Enter them in `environments/*.tfvars` before the first customer apply.
- Run CRC's `db/bootstrap/roles.sql` on Aurora dev as the `rds_superuser` master user, and the Aurora PostgreSQL 16 drill (AUDIT: SESSION DDL, `session_replication_role`, `kms:GenerateDataKey`).
- AWS access for the KMS sandbox apply and restore drill.
- `LEGACY_OPEN_FINANCE_HOST` for the ephemeral parity environment.
- Confirm the literal CI database passwords are CI-only, and rotate any that are reused.

### Runner and billing

- GitHub Actions billing or spending limit: private-repo hosted checks cannot start until it is raised or the Mac runner is up.
- Mac runner: download `setup-fbx-ci-runner.sh` from the shared folder `governance/ci-runner/`, run it with `--status` from your own admin account first, then with no flags, and answer yes at the last step to set `CI_RUNNER`. `ci-runner` must stay a Standard user; if it was given admin, remove that (`sudo dseditgroup -o edit -d ci-runner -t user admin`).
- After the runner is online, `CI_RUNNER=fbx-ci` on the private repos: EA, payments, the monolith, consent, retail, metadata, corporate, identity and observability. Never on a public repo.

### Repository settings

- Delete the stray `claude/project-thread-nfwa8t` branches in EA (b1520c9) and schema-registry (1869a65).
- Create the `contract-break-approved` label once repos adopt the shared workflows.
- Turn on code-owner review on `main` if CODEOWNERS should enforce.
- Enable code scanning in the monolith for CodeQL.

## 7. How to resume

1. Fetch each PR branch and compare its head with section 3 before working.
2. Port the scan reference asyncapi #10 0c6977f: copy `publication-guardrails.yml`, `scripts/ci/check-guardrail-fixtures.sh` and `.github/guardrail-exemptions.txt`; keep a private repo's `CI_RUNNER` lines. Run `bash scripts/ci/check-guardrail-fixtures.sh .github/workflows/publication-guardrails.yml` (must print "fixtures passed"), then the two scan steps under `bash -eo pipefail`. Exemptions are exact file plus line text plus reason; no globs, directories or blanket test or README entries.
3. Local evidence per repo type: shared folder `governance/ci-runner/README.md`. Run a workflow job's `run:` steps with `run-workflow-job.py`. Run gradle with `REQUIRE_TEST_DB=true` and a local PostgreSQL, and never with `-q` (it hides compile errors and leaves stale test XML).
4. Local builds need JDK 23 from its GitHub release (the Adoptium API is blocked by the proxy) and Gradle 8.14.3; `services.gradle.org` returns 403 through the proxy, so gradle inside Docker fails.
5. Fix the open findings in section 5 in one push per repo, quote the evidence on each PR, then run the review on the diff and regression parity on the new head set. Repeat until there is no blocker or major and R = 0.
6. Load the pinned agents by detaching an EA checkout to `claude/agent-model-effort-5vbd5q` until #15 and #16 merge; start a round with `/fbx-orchestrate`.
