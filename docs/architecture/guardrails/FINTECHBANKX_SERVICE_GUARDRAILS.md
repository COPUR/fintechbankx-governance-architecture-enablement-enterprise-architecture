# FinTechBankX service guardrails (profile for the split repositories)

Status: **Proposed**. Date: 2026-10-08. Owner: Architecture Board (governance pillar).

The normative source is `docs/HEXAGONAL_ARCHITECTURE_GUARDRAILS.md` in `COPUR/enterprise-loan-management-system`
("the monolith guardrails"). That document was written for one codebase with the root `com.bank.loanmanagement`.
This profile says how it applies to the 26 fintechbankx repositories. Where the two differ, this profile wins for
the fintechbankx repositories, and the difference is listed in section 6. Recorded as ADR-028 and ADR-029 in
`fintechbankx-governance-architecture-enablement-adr-runbooks`.

## 1. The 26 domains

The decomposition is the repository bootstrap manifest
(`docs/enterprisearchitecture/implementation-development/transformation/workspace-ddd-eda-2026-03-13/bootstrap/repository-bootstrap-manifest.csv`,
25 rows) plus this repository: 15 service repos, 6 platform repos, 5 governance repos. Actual vs canonical names,
service ids and event namespaces are in `.claude/skills/fbx-domain-map/SKILL.md`. The monolith-to-repo
[alignment matrix](../../alignment/MONOLITH_TO_REPO_ALIGNMENT_MATRIX.md) maps every monolith module onto these 26;
its check fails if a repository has no row. Monolith capabilities that fit none of the 26 are listed there as
`proposed:` repositories and wait for the user's decision; they are not silently folded into a domain they do not
belong to.

## 2. Package root and layer layout

**Package root: free per repository, one root per repository.** The root is a namespace, not an architectural
property, and renaming it in a running extraction only adds churn. Rules:

- Each repository has exactly one root for its own code, ending in its context or capability, and a context never
  imports another repository's root.
- Existing roots stay: `com.bank.<context>` (loan, payment, customer, risk, compliance cores) and
  `com.enterprise.openfinance.<capability>` (open-finance services and the bulk, recurring-mandates and
  request-to-pay repos).
- New repositories use `com.fintechbankx.<context>.<capability>`, for example `com.fintechbankx.ledger.accounts`.
- `shared-kernel` code is copied per repository under `<root>.shared` or kept as `com.bank.shared.kernel` where it
  already is; it carries value objects and base types only (ADR-021).

**Layer layout: mandatory.** Under the root:

```
<root>.domain                  aggregates, entities, value objects, domain events, domain services, exceptions
<root>.domain.port.in          use-case interfaces (*UseCase) and their commands and queries
<root>.domain.port.out         repository and external-service interfaces (*Repository, *Port)
<root>.application             use-case implementations, sagas, DTOs and mappers
<root>.infrastructure.<tech>   adapters: web|rest, persistence, outbox, messaging, external, security, config
```

- Use cases are interfaces in `domain.port.in`. Inbound adapters (controllers, consumers) depend on those
  interfaces, not on application classes.
- Adapter sub-packages are named by technology. The monolith guardrails' `infrastructure.adapter.in|out` nesting
  is not required; the direction is given by the port an adapter drives or implements.
- Multi-module builds (`<context>-domain`, `<context>-application`, `<context>-infrastructure`) and single-module
  builds are both allowed, as long as the packages above hold.

## 3. Enforced by ArchUnit (every service repository)

1. `domain..` depends on nothing in `application..`, `infrastructure..`, `org.springframework..`,
   `jakarta.persistence..`, `org.springframework.data..`, Kafka or Mongo client packages.
2. `application..` depends on nothing in `infrastructure..`.
3. Classes in `infrastructure..` annotated as controllers or listeners depend on `domain.port.in..` and not on
   `application..` implementations.
4. Implementations of `domain.port.out` interfaces live in `infrastructure..`.

The rules run on `./gradlew check` (ADR-027). They are also enforced centrally: the shared
`java-service-ci.yml` workflow in `fintechbankx-platform-delivery-iac-cicd-templates` runs its ArchUnit gate with the
four rules against the compiled classes, whatever the repository's own tests check. A repository's own ArchUnit test
does not prove conformance if its rules are looser than the shared gate's. Every repository with "Ports in: no"
below fails rule 3 when it adopts the shared workflow; `archunit-report-only` is a temporary escape hatch, removed
in the same layout pass. `allowEmptyShould(true)` only for a package that is empty on purpose.

## 4. Data rules

- One owner per data set; no service reads or writes another service's store; cross-context data moves by API or
  event (ADR-021).
- The engine is chosen per service. A system-of-record store carries versioned migrations (Flyway for SQL;
  Mongock or an equivalent versioned change log for MongoDB indexes and document changes) and is backed up.
- A read model (for example the open-finance MongoDB and Redis read models, ADR-021 "Known deviations") is private
  to its service, uses its own credentials, and can be rebuilt from its source events or the owning API. This
  fits the guardrails.

## 5. Tests and fitness functions

- Test first: a behaviour change starts with a failing domain or application test (ADR-029). The shared
  `tdd-gate.yml` workflow in cicd-templates fails a PR that changes `src/main/` without `src/test/` (label
  `no-behaviour-change` opts out).
- Coverage: `./gradlew check` enforces at least 85 percent line coverage (ADR-027). The monolith guardrails'
  95 percent target for domain logic is reported per repository and becomes that repository's gate once met;
  a gate is never lowered.
- Persistence tests run against the real engine with Testcontainers, not H2 (H2 hides PostgreSQL behaviour such as
  `numeric` scale, locking and JSONB).
- Contract tests against the catalogued OpenAPI and AsyncAPI contracts.
- Regression parity against the monolith before a capability is cut over (ADR-029).

## 6. Differences from the monolith guardrails

| Monolith guardrails | This profile | Why |
|---|---|---|
| Root `com.bank.loanmanagement.<context>` | Free per repo, one root, new repos `com.fintechbankx.<context>.<capability>` | No split repo uses it; renaming adds churn without changing dependencies |
| `infrastructure.adapter.in|out` nesting | Technology sub-packages under `infrastructure` | Direction is carried by the port; ArchUnit rule 3 and 4 enforce it |
| Integration test example on H2 | Testcontainers with the real engine | H2 diverges from PostgreSQL and MongoDB |
| ">95% domain coverage" | 85% line gate now, 95% domain target ratcheted per repo | Today no repo meets 95%; a gate nobody meets gets disabled |
| "Two approvals required for main" | Repository settings decide | The user set required approvals to 0 on the fintechbankx repos on 2026-10-07; PRs and required checks stay |

## 7. Conformance on 2026-10-08

Scanned on each repository's newest pillar branch (or `main` where there is none) on 2026-10-08. "Ports in" means
use-case interfaces under `domain.port.in`. This is a snapshot; the owning pillar fixes its rows.

| Repository | Branch scanned | Domain free of framework | App free of infrastructure | Ports in | ArchUnit | Migrations | CI runs `check` | Break |
|---|---|---|---|---|---|---|---|---|
| loan-lifecycle-core | PR #14 | yes | yes | **no** | yes | Flyway | **no (`test`)** | ports in; ADR-027 |
| payment initiation-settlement | PR #14 | yes | yes | **no** | yes | Flyway | **no (`test`)** | ports in; ADR-027 |
| payment recurring-mandates | main | **no** (`DistributedConsentService` imports Spring) | yes | yes | **no** | **none** | yes | rule 1; ArchUnit; no own schema |
| payment bulk-orchestration | main | **no** (same class) | yes | yes | **no** | **none** | yes | rule 1; ArchUnit; no own schema |
| payment request-to-pay | main | **no** (same class) | yes | yes | **no** | Flyway | yes | rule 1; ArchUnit |
| customer-profile-kyc-core | PR #13 (c3596f2) | yes | yes | yes | yes | Flyway | yes | none found at c3596f2; the shared ArchUnit gate passes rules 1 to 4 |
| risk-decisioning-core | PR #13 (3caaccd) | yes | yes | yes | yes | Flyway | yes | none found at 3caaccd. Before 44043ea `RiskController` used `application.RiskAssessmentService` (rule 3), which the repo's own looser ArchUnit test let through |
| compliance-evidence-core | PR #13 | yes | yes | yes | yes | Flyway | yes | none found |
| consent-auth-service | PR #12 | yes | **no** (`AuthorizationCodePkceService` imports `infrastructure.config` and `infrastructure.rest`) | yes | **no** | **none**; consents and authorization codes are held in memory (`InMemoryConsentStore`), JPA only for internal secrets | **no (`test`)** | rule 2; ArchUnit; no system-of-record store; ADR-027 |
| retail-data-personal-financial | PR #13 | yes | yes | yes | **no** | read model | **no (`test`)** | ArchUnit; ADR-027 |
| corporate-data-business-financial | PR #13 | yes | yes | yes | **no** | read model | **no (`test`)** | ArchUnit; ADR-027 |
| payee-verification | PR #12 | yes | yes | yes | **no** | read model | **no (`test`)** | ArchUnit; ADR-027; 4 test classes |
| banking-metadata | PR #13 | yes | yes | yes | **no** | read model | **no (`test`)** | ArchUnit; ADR-027 |
| open-data-products-catalog | PR #14 | yes | yes | yes | yes | Flyway | yes | none found |
| open-data-atm-directory | open-finance branch, no PR yet | yes | yes | yes | yes | Flyway | yes | none found |

Platform and governance repositories hold no service code; their guardrails are the platform contract (ADR-023 to
ADR-025) and the catalog checks (ADR-022).
