# FinTechBankX service guardrails (profile for the split repositories)

Status: **Proposed**. Date: 2026-10-08. Owner: Architecture Board (governance pillar).

The normative source is `docs/HEXAGONAL_ARCHITECTURE_GUARDRAILS.md` in `COPUR/enterprise-loan-management-system`
("the monolith guardrails"). That document was written for one codebase with the root `com.bank.loanmanagement`.
This profile says how it applies to the 26 fintechbankx repositories. Where the two differ, this profile wins for
the fintechbankx repositories, and the difference is listed in section 6. Recorded as ADR-028 and ADR-029 in
`fintechbankx-governance-architecture-enablement-adr-runbooks`.

## 1. The 26 repositories and their bounded contexts

"The 26 domains" in the programme statement means the 26 repositories of the repository bootstrap manifest
(`docs/enterprisearchitecture/implementation-development/transformation/workspace-ddd-eda-2026-03-13/bootstrap/repository-bootstrap-manifest.csv`,
25 rows) plus this repository: 15 service repos, 6 platform repos, 5 governance repos. Only the 15 service repos
hold business domains. They belong to six bounded contexts (ADR-023), each with its context code:

| Context | Code | Service repositories |
|---|---|---|
| Lending | `ln` | loan-lifecycle-core |
| Payments | `pay` | initiation-settlement, recurring-mandates, bulk-orchestration, request-to-pay |
| Customer | `cus` | customer-profile-kyc-core |
| Risk | `rsk` | risk-decisioning-core |
| Compliance | `cmp` | compliance-evidence-core |
| Open finance | `of` | consent-auth-service, retail-data, corporate-data, payee-verification, banking-metadata, open-data-products-catalog, open-data-atm-directory |

The platform repos (identity, mesh, event streaming, observability, Terraform modules, CI/CD templates) and the
governance repos carry no business domain. Actual vs canonical names, service ids and event namespaces are in
`.claude/skills/fbx-domain-map/SKILL.md`.

The monolith-to-repo [alignment matrix](../../alignment/MONOLITH_TO_REPO_ALIGNMENT_MATRIX.md) maps every monolith
module onto these 26; its check fails if a repository has no row. Monolith capabilities that fit none of the 26 are
listed there as `proposed:` repositories and wait for the user's decision; they are not silently folded into a
domain they do not belong to. **The decomposition is not closed yet:** the accounts, balances and ledger system of
record (matrix row UN-04) has no owner among the 26, and payments (LP-05) and the open-finance account read models
(OF-02, OF-03, OF-05) depend on it. Until UN-04 is decided, each dependant records an interim source (section 4).

## 2. Package root and layer layout

**Package root: free per repository, one root per repository.** The root is a namespace, not an architectural
property, and renaming it in a running extraction only adds churn. Rules:

- Each repository has exactly one root for its own code, ending in its context or capability, and a context never
  imports another repository's root.
- Existing roots stay: `com.bank.<context>` (loan, payment, customer, risk, compliance cores) and
  `com.enterprise.openfinance.<capability>` (open-finance services and the bulk, recurring-mandates and
  request-to-pay repos).
- New repositories use `com.fintechbankx.<context>.<capability>`, for example `com.fintechbankx.cbk.accounts` (context code from ADR-018 section 6).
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
5. **One root per repository** (section 2): every class under `src/main/java` sits under the repository's one root,
   and no class lives in another context's aggregate package. The shared gate enforces it once a repository sets
   its `package-root` input (cicd-templates PR #11, 03b36e2); without the input the gate treats every package
   prefix with a `.domain` sub-package as a root, so a second root passes rules 1 to 4. Every service repository
   sets `package-root` when it adopts the shared workflow.

Rules 1 to 4 run on `./gradlew check` (ADR-027). They are also enforced centrally, once cicd-templates PR #11
merges: the shared
`java-service-ci.yml` workflow in `fintechbankx-platform-delivery-iac-cicd-templates` runs its ArchUnit gate with the
four rules against the compiled classes, whatever the repository's own tests check. A repository's own ArchUnit test
does not prove conformance if its rules are looser than the shared gate's. Every repository with "Ports in: no"
below fails rule 3 when it adopts the shared workflow; `archunit-report-only` is a temporary escape hatch, removed
in the same layout pass. `allowEmptyShould(true)` only for a package that is empty on purpose.

## 4. Data rules

- One owner per data set; no service reads or writes another service's store; cross-context data moves by API or
  event (ADR-021). A repository never holds another context's aggregate, not even as a copy: a copied aggregate is a
  second owner. Call the owning API or consume its events.
- The engine is chosen per service. A system-of-record store carries versioned migrations (Flyway for SQL;
  Mongock or an equivalent versioned change log for MongoDB indexes and document changes) and is backed up.
- A read model (for example the open-finance MongoDB and Redis read models, ADR-021 "Known deviations") is private
  to its service, uses its own credentials, and can be rebuilt from its source events or the owning API. This
  fits the guardrails.
- A dependency (read model or synchronous call) whose owning context is unhomed is a known deviation. The
  dependant names its interim source in its matrix row: the monolith behind an anti-corruption layer, or a stub
  that is never deployed to production. A slice with such a dependency is not cut over until the owner exists or
  the interim source is recorded (runbook `RUNBOOK-EXTRACT-service-cutover.md`, preconditions).
- Domain events go through the service's transactional outbox to one topic per aggregate,
  `evt.<ctx>.<aggregate>.v<major>`, keyed by the aggregate id, with the `eventType`, `eventId` and `correlationId`
  record headers (ADR-019, owner decision 2026-10-08). A consumer skips event types it does not handle and never
  dead-letters them. Per-event topics (`evt.<ctx>.<aggregate>.<event>.v1`) are not used.

## 4a. API and runtime rules

- TPP-facing ids (ADR-025 item 5): an id in the path that names the request's target answers one `404` with one
  fixed message per resource type whether it is unknown or belongs to another TPP; an id the body only references
  (`Data.ConsentId`) answers one uniform `403`. Account ids on account-information paths (retail, corporate and banking-metadata services) follow the path rule: an
  `AccountId` that does not exist, belongs to another PSU, or belongs to this PSU but is outside the consent gets the
  same `404` "Account not found", so the status never shows that an account exists outside what the PSU shared.
  `403` is kept for an account inside the consent whose token or consent lacks the endpoint's permission (for
  example balances without `ReadBalances`). Unserved paths stay deny-by-default `403`.
- Transport security at start-up: every service asserts when it starts that its datasource URL carries exactly one
  `sslmode=verify-full` (with the `rds-ca` `sslrootcert` where the chart mounts it) and that its Kafka client's
  `security.protocol` is `SASL_SSL` (MSK IAM, ADR-024 item 2) or `SSL` (Strimzi mutual TLS, ADR-024 item 4, the
  `kafka-strimzi` profile); `PLAINTEXT`, `SASL_PLAINTEXT` and an unset protocol refuse start-up. The check is on by
  default; only the `local` profile and tests switch it off. It covers routes a chart check cannot see (argument
  files, custom environment names); it adds to the chart refusals below, it does not replace them.
- Chart refusals: a service chart fails to render, from values or `extraEnv`, when it sets anything in at least
  these classes (reference implementation: cicd-templates `_helpers.tpl`):
  - config sources: `SPRING_CONFIG_IMPORT`, `SPRING_CONFIG_LOCATION` and `SPRING_CONFIG_ADDITIONAL_LOCATION`; a
    service that needs a config tree gets it only through a chart-rendered value on the fixed mount
    `optional:configtree:/etc/fintechbankx/config/`;
  - profiles: the `local` profile and any `SPRING_PROFILES_*` override;
  - the start-up assertion's off switch (for example `FINTECHBANKX_TLS_ENFORCE`) and `SPRING_APPLICATION_JSON`;
  - JVM option routes (`JAVA_TOOL_OPTIONS`, `JDK_JAVA_OPTIONS`, `_JAVA_OPTIONS`) that name the datasource, TLS or
    the trust store, the Kafka protocol, the start-up assertion, `spring.config` or `spring.profiles`, or read
    options from a file;
  - Kafka TLS values: `security.protocol` other than `SASL_SSL` or `SSL` matching the chart's Kafka runtime (MSK or
    Strimzi), and any endpoint identification other than `https`;
  - sources the guard cannot read: `envFrom`, `ExternalSecret` `dataFrom`, `valueFrom` on a checked name, variable
    references (`$(VAR)`, `${...}`), and non-ASCII or malformed names;
  - data-store and Kafka client override keys in any spelling, whether set as `value`, `valueFrom` or through an
    `ExternalSecret` (no datasource, Flyway, Liquibase or R2DBC URL keys, and no key that overrides a data store's
    or the Kafka client's TLS settings; the reference guard lists the exact prefixes);
  - a `DB_URL` that breaks the strict rules: TLS parameters only in the query string, `sslmode` exactly once and
    equal to `verify-full`, `sslrootcert` set once to the mounted bundle, lower-case names and no parameter that can
    bypass certificate or host name verification.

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
| payment recurring-mandates | main (9d35116) | **no** (`DistributedConsentService` imports Spring) | yes | yes | **no** | **none** | yes | rule 1; ArchUnit; no own schema; rule 5: second root `com.enterprise.openfinance.domain|application|infrastructure` holds copies of the consent context's `Consent` and `Participant` aggregates and `ConsentAuthorizationSaga`. PR #13 removes the second root |
| payment bulk-orchestration | main (1c8301d) | **no** (same class) | yes | yes | **no** | **none** | yes | rule 1; ArchUnit; no own schema; rule 5: same copied consent and participant aggregates. PR #13 removes the second root |
| payment request-to-pay | main (00d8207) | **no** (same class) | yes | yes | **no** | Flyway | yes | rule 1; ArchUnit; rule 5: same copied consent and participant aggregates. PR #14 removes the second root |
| customer-profile-kyc-core | PR #13 (c3596f2) | yes | yes | yes | yes | Flyway | yes | none found at c3596f2; the shared ArchUnit gate passes rules 1 to 4 |
| risk-decisioning-core | PR #13 (3caaccd) | yes | yes | yes | yes | Flyway | yes | none found at 3caaccd. Before 44043ea `RiskController` used `application.RiskAssessmentService` (rule 3), which the repo's own looser ArchUnit test let through |
| compliance-evidence-core | PR #13 | yes | yes | yes | yes | Flyway | yes | none found |
| consent-auth-service | PR #12 | yes | **no** (`AuthorizationCodePkceService` imports `infrastructure.config` and `infrastructure.rest`) | yes | **no** | **none**; consents and authorization codes are held in memory (`InMemoryConsentStore`), JPA only for internal secrets | **no (`test`)** | rule 2; ArchUnit; no system-of-record store; ADR-027. Platform's root scan of main: rule 5 fails (nested root `consentauthorization.jwtlifecycle.domain`) and main does not compile (missing `domain.port.out.ConsentStore`) |
| retail-data-personal-financial | PR #13 | yes | yes | yes | **no** | read model | **no (`test`)** | ArchUnit; ADR-027 |
| corporate-data-business-financial | PR #13 | yes | yes | yes | **no** | read model | **no (`test`)** | ArchUnit; ADR-027 |
| payee-verification | PR #12 | yes | yes | yes | **no** | read model | **no (`test`)** | ArchUnit; ADR-027; 4 test classes |
| banking-metadata | PR #13 | yes | yes | yes | **no** | read model | **no (`test`)** | ArchUnit; ADR-027 |
| open-data-products-catalog | PR #14 | yes | yes | yes | yes | Flyway | yes | none found |
| open-data-atm-directory | open-finance branch, no PR yet | yes | yes | yes | yes | Flyway | yes | none found |

Platform and governance repositories hold no service code; their guardrails are the platform contract (ADR-023 to
ADR-025) and the catalog checks (ADR-022).
