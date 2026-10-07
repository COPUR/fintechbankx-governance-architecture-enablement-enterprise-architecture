---
name: fbx-monolith-extraction
description: "Strangler-fig procedure for moving a capability out of the enterprise-loan-management-system monolith into its COPUR/fintechbankx-* repository: scope a slice, move contracts first, then domain and application, then adapters, split the data, route traffic behind a cutover flag, keep a rollback, and record it in MIGRATION_GRANULARITY.md and a RUNBOOK-EXTRACT runbook. Use when extracting or re-syncing code from the monorepo, making a split repo build standalone, removing residual coupling, or proposing a new repository for an unhomed module (amanahfi, masrufi, core banking)."
---

# Extracting a capability from the monolith

Template: `docs/transformation-outputs/migration-runbook-template.md` in `fintechbankx-governance-architecture-enablement-adr-runbooks` (runbook id `RUNBOOK-EXTRACT-<context>-<service>`). Order and wave come from `repository-bootstrap-manifest.csv` (platform wave 0, open data and payee 1, open finance 2, lending and payments 3, customer, risk, compliance and contracts 4).

## 1. Scope one slice

- One aggregate or one use-case family per slice (for example "loan schedule generation", not "lending").
- Write down what stays behind in the monolith and how it will call the new service.
- Check the target repo's `MIGRATION_GRANULARITY.md`: the seed already copied `<context>` → `.` and sometimes `<x>-service` → `legacy/`. You are turning that seed into a working service, not re-copying it.

## 2. Make the target repo build and test on its own first

Before moving any behaviour, the target must pass `ci/build` and `ci/test` for real:
- `settings.gradle` includes the domain, application and infrastructure modules (today `riskcompliance-*` include none and `customer-profile-kyc-core` has no `settings.gradle`).
- No project dependency on a module the repo doesn't contain (`:shared-kernel`, `:shared-infrastructure`, `:common-*`). Either vendor the minimal shared-kernel classes the context needs (as `loan-lifecycle-core` did) or consume a published artifact.
- A version catalog referenced as `libs.*` must exist (`gradle/libs.versions.toml`).
- Commit a Gradle wrapper.
- Remove `.ci/allow-gradle-fail` once the build is green. Treat that removal as the slice's exit criterion, not optional cleanup.

## 3. Move in this order (one PR each where possible)

| Step | What | Proof |
|---|---|---|
| 1. Contracts | OpenAPI path and event contract for the slice, in the target repo | Redocly, oasdiff, FAPI/DPoP guard green |
| 2. Domain + application | Aggregates, value objects, events, ports, use cases; characterization tests copied from the monolith run green first | domain and application tests, ArchUnit |
| 3. Adapters | Persistence (own schema `sc_<ctx>_<cap>`, own DB `db_<ctx>_<cap>_<env>`), web, messaging (outbox), external clients | Testcontainers integration tests |
| 4. Monolith side | Replace the in-process call with an anti-corruption adapter calling the new API or consuming its events, behind a feature flag | monolith tests green with the flag off and on |
| 5. Data | Backfill or dual-write with reconciliation; the monolith stops writing the moved tables | reconciliation report with row counts and checksums |
| 6. Cutover | Route traffic with the flag or a mesh rule; watch SLOs and the `x-fapi-interaction-id` trace | smoke tests, error budget |
| 7. Delete | Remove the dead code and tables from the monolith | build green, no references |

Rollback at every step: flag off, traffic back to the monolith, revert to the rollback tag. Never drop monolith tables until the new service has run through a full business cycle (month-end for loans and payments).

## 4. Data rules

- The new service owns its schema from day one; the monolith may not read it.
- No shared database, not even temporarily, without an ADR naming the end date.
- Money, balances and schedules are migrated with reconciliation evidence, never "best effort".
- PII stays in the customer context; other contexts keep `CustomerId` plus the minimum attributes they need.

## 5. Residual coupling to remove

- Classes from another context inside a domain module (for example `Customer` in `com.bank.loan.domain`).
- Consent logic copied into the payment-capability repos (`DistributedConsentService`): call `openfinance-consent-auth-service` instead.
- Copies of `infra/terraform/<slug>/main.tf` whose `source = "../../modules/microservice-base"` no longer resolves. Reference the module from `fintechbankx-platform-delivery-iac-terraform-modules` by git source and tag.
- CI files (`Jenkinsfile`, `.gitlab-ci.yml`) pointing at monorepo-only `tools/validation/*`.

## 6. Proposing a new repository

For unhomed monolith modules (`amanahfi-platform/*`, `masrufi-framework`, `integration-context`, core banking under `bank-wide-services`), propose, don't create:
1. The bounded context, its aggregates and the squad that would own it.
2. A name per `fintechbankx-<domain>-<capability>-service`, a context code (new ones need Board approval), service id, event namespace and wave.
3. An ADR plus a new row for the manifest and the tribe/squad table.
Repository creation is an external action: draft it and wait for the user.

## 7. Record it

- Update the target's `MIGRATION_GRANULARITY.md` (applied rules, sync date) and README ownership block.
- Fill the runbook's change plan, rollback plan, acceptance checklist and evidence links.
- Update `docs/enterprisearchitecture/project-management/EXECUTION_STATUS_AND_NEXT_STEPS.md` only with what you can prove (see `fbx-evidence-and-recovery`).

Related: `fbx-domain-map`, `fbx-hexagonal-service`, `fbx-contracts-and-events`, `fbx-change-governance`.
