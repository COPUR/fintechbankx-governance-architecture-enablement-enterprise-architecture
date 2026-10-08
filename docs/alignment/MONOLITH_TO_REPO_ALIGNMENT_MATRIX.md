# Monolith to repository alignment matrix

Status: **Proposed**. Last reconciled: 2026-10-08.

This matrix places every module, capability, data set, contract and infrastructure folder of the source monolith
`COPUR/enterprise-loan-management-system` (branch `master`) in the fintechbankx repository that owns it, and says how
far the move has got. It is the programme's source of truth for "where does this go" and "is it done".

- Source data: [`monolith-to-repo-alignment.csv`](monolith-to-repo-alignment.csv). Edit the CSV, never the generated
  section below.
- Regenerate: `node scripts/alignment/alignment-matrix.mjs`. CI (`ci/test`, via `npm test`) runs it with `--check` and
  fails when the CSV breaks the rules or this file is stale.
- Coverage check against a monolith checkout: `node scripts/alignment/alignment-matrix.mjs --coverage <monolith-checkout>`
  fails when a top-level folder, Gradle module or root Flyway migration has no row.
- Rules enforced by the script: every target is one of the 26 fintechbankx repos, the monolith itself, a
  `proposed:fintechbankx-<domain>-<capability>` name, or `-`; `in-progress` rows cite a pull request in the target repo;
  proposed repos carry status `proposed-new-repo`.
- The 26 repositories are the 26 domains of the architecture guardrails
  ([FINTECHBANKX_SERVICE_GUARDRAILS.md](../architecture/guardrails/FINTECHBANKX_SERVICE_GUARDRAILS.md)); the check fails
  if any of them has no row.
- Row ids (`LP-01`, `CR-03`, ...) are stable keys: a row is never renumbered and a retired id is never reused. The
  regression comparison against the monolith (ADR-029) keys its scenario catalog on these ids, so a capability that
  moves to another repository keeps its id and only `target_repo` changes.
- The `parity` column holds the latest regression-parity result for a row: matching, intentional (accepted)
  and regression scenario counts, then the scope: `response-only` while domain events are not compared, `full`
  once they are. A row with regressions cannot be cut over (ADR-029). The first run (2026-10-08,
  core services, local) covered the loan, payment, customer, risk and compliance services. Open finance needs its
  own oracle because the monolith's open-finance code runs on Spring Boot 4; it has its own run (2026-10-08).
  Recurring mandates, bulk and request to pay are not covered yet.
- Platform conventions (namespaces per context, Keycloak realm and per-service clients, MSK with IAM auth, mesh
  principals, Terraform module source) come from the platform contract of 2026-10-08, recorded as ADRs in
  `fintechbankx-governance-architecture-enablement-adr-runbooks`.

How rows move: the pillar that owns a repo opens the PR and the row goes to `in-progress` with the PR link; it goes to
`filled` when the PR is merged to `main` with green required gates. Status words follow the governance vocabulary:
nothing here is "deployed" until a release proves it.

Pillar ownership for the 2026-10-08 programme:

| Pillar | Repositories |
|---|---|
| Lending and payments services | loan lifecycle, initiation and settlement, recurring mandates, bulk orchestration, request to pay |
| Customer, risk and compliance services | customer profile and KYC, risk decisioning, compliance evidence |
| Open finance services | the seven `openfinance-*` repos |
| Platform repos | the six `platform-*` repos |
| Governance repos and alignment map | the five `governance-*` repos and this matrix |

## Pending decisions for the user

These questions are open in the project and change rows of this matrix. Each answer becomes an ADR or a row update.

| Question | Rows affected | Default if unanswered |
|---|---|---|
| Is the monolith's money AED or USD? Monolith migrations V1 to V4 have no currency column and the Java code falls back to USD in 71 places with no AED; AED only appears in the split services' configs | LP-02, LP-06 | None: currency is a required backfill parameter and deploy setting until answered |
| Do in-flight repayments finish in the monolith before cut-over? | LP-05, LP-06 | Yes: drain repayments in the monolith, then switch |
| One Kafka topic per event or per aggregate (ordering for sagas)? | GV-05, PL-06 | Per event, as in ADR-019 |
| Approve and create the 9 proposed repositories? | OF-08 to OF-12, UN-02, UN-03, UN-04, UN-08 | Nothing moves until the repos exist; UN-04 (accounts and ledger) is the most urgent |
| Owners for LP-03, CR-03, PL-05, PL-11, UN-01 | those rows | The proposed owner in the row |
| Accept the breaking `email` change in the customer API (catalog mirror fails oasdiff until accepted)? | CR-01, GV-03 | Not accepted; the catalog keeps email required |

<!-- alignment-matrix:begin (generated from monolith-to-repo-alignment.csv, do not edit) -->

### Status summary

| Status | Meaning | Rows |
|---|---|---:|
| `filled` | On the target repo main branch | 8 |
| `in-progress` | Open pull request in the target repo | 24 |
| `partial` | Some of it is on main; named gaps remain | 8 |
| `not-started` | Target agreed, nothing moved yet | 10 |
| `needs-decision` | Owner proposed; the user or Architecture Board decides | 6 |
| `no-owner` | No target repo | 0 |
| `proposed-new-repo` | Needs a repository that does not exist yet | 9 |
| `retire` | Not migrated on purpose | 5 |
| **total** | | **70** |

### Coverage per repository

Every one of the 26 fintechbankx repositories and the rows it receives from the monolith.

| Pillar | Repository | Rows | Status of its rows |
|---|---|---:|---|
| governance | [governance-architecture-enablement-enterprise-architecture](https://github.com/COPUR/fintechbankx-governance-architecture-enablement-enterprise-architecture) | 2 | filled 1, not-started 1 |
| governance | [governance-architecture-enablement-adr-runbooks](https://github.com/COPUR/fintechbankx-governance-architecture-enablement-adr-runbooks) | 2 | in-progress 2 |
| governance | [governance-api-contracts-openapi-catalog](https://github.com/COPUR/fintechbankx-governance-api-contracts-openapi-catalog) | 2 | in-progress 1, not-started 1 |
| governance | [governance-api-contracts-asyncapi-catalog](https://github.com/COPUR/fintechbankx-governance-api-contracts-asyncapi-catalog) | 1 | in-progress 1 |
| governance | [governance-api-contracts-schema-registry](https://github.com/COPUR/fintechbankx-governance-api-contracts-schema-registry) | 2 | filled 1, in-progress 1 |
| platform | [platform-identity-iam-keycloak-ldap](https://github.com/COPUR/fintechbankx-platform-identity-iam-keycloak-ldap) | 4 | filled 1, not-started 1, needs-decision 1, retire 1 |
| platform | [platform-mesh-security-service-mesh](https://github.com/COPUR/fintechbankx-platform-mesh-security-service-mesh) | 2 | filled 1, not-started 1 |
| platform | [platform-event-streaming-kafka](https://github.com/COPUR/fintechbankx-platform-event-streaming-kafka) | 2 | in-progress 1, not-started 1 |
| platform | [platform-observability-sre-operations](https://github.com/COPUR/fintechbankx-platform-observability-sre-operations) | 4 | filled 2, not-started 1, needs-decision 1 |
| platform | [platform-delivery-iac-cicd-templates](https://github.com/COPUR/fintechbankx-platform-delivery-iac-cicd-templates) | 3 | filled 1, partial 1, not-started 1 |
| platform | [platform-delivery-iac-terraform-modules](https://github.com/COPUR/fintechbankx-platform-delivery-iac-terraform-modules) | 2 | filled 1, not-started 1 |
| lending-payments | [lendingpayments-loan-lifecycle-core](https://github.com/COPUR/fintechbankx-lendingpayments-loan-lifecycle-core) | 3 | in-progress 2, needs-decision 1 |
| lending-payments | [lendingpayments-payment-orchestration-initiation-settlement](https://github.com/COPUR/fintechbankx-lendingpayments-payment-orchestration-initiation-settlement) | 4 | in-progress 2, partial 1, needs-decision 1 |
| lending-payments | [lendingpayments-payment-orchestration-recurring-mandates](https://github.com/COPUR/fintechbankx-lendingpayments-payment-orchestration-recurring-mandates) | 1 | partial 1 |
| lending-payments | [lendingpayments-payment-orchestration-bulk-orchestration](https://github.com/COPUR/fintechbankx-lendingpayments-payment-orchestration-bulk-orchestration) | 1 | partial 1 |
| lending-payments | [lendingpayments-payment-orchestration-request-to-pay](https://github.com/COPUR/fintechbankx-lendingpayments-payment-orchestration-request-to-pay) | 1 | partial 1 |
| customer-risk-compliance | [customer-profile-kyc-core](https://github.com/COPUR/fintechbankx-customer-profile-kyc-core) | 3 | in-progress 2, needs-decision 1 |
| customer-risk-compliance | [riskcompliance-risk-decisioning-core](https://github.com/COPUR/fintechbankx-riskcompliance-risk-decisioning-core) | 4 | in-progress 2, not-started 2 |
| customer-risk-compliance | [riskcompliance-compliance-evidence-core](https://github.com/COPUR/fintechbankx-riskcompliance-compliance-evidence-core) | 2 | in-progress 2 |
| open-finance | [openfinance-consent-auth-service](https://github.com/COPUR/fintechbankx-openfinance-consent-auth-service) | 1 | in-progress 1 |
| open-finance | [openfinance-retail-data-personal-financial](https://github.com/COPUR/fintechbankx-openfinance-retail-data-personal-financial) | 1 | in-progress 1 |
| open-finance | [openfinance-corporate-data-business-financial](https://github.com/COPUR/fintechbankx-openfinance-corporate-data-business-financial) | 1 | in-progress 1 |
| open-finance | [openfinance-payee-metadata-payee-verification](https://github.com/COPUR/fintechbankx-openfinance-payee-metadata-payee-verification) | 1 | in-progress 1 |
| open-finance | [openfinance-payee-metadata-banking-metadata](https://github.com/COPUR/fintechbankx-openfinance-payee-metadata-banking-metadata) | 1 | in-progress 1 |
| open-finance | [openfinance-open-data-products-catalog](https://github.com/COPUR/fintechbankx-openfinance-open-data-products-catalog) | 1 | in-progress 1 |
| open-finance | [openfinance-open-data-atm-directory](https://github.com/COPUR/fintechbankx-openfinance-open-data-atm-directory) | 1 | in-progress 1 |

### Proposed new repositories

Agent sessions cannot create repositories. Each row needs the user (Architecture Board) to approve the name and create the repo.

| Row | Proposed repository | Capability | Monolith source |
|---|---|---|---|
| OF-08 | `fintechbankx-openfinance-corporate-treasury-service` | Corporate treasury | open-finance-context corporatetreasury capability |
| OF-09 | `fintechbankx-openfinance-fx-remittance-service` | FX and remittance | open-finance-context fxservices capability |
| OF-10 | `fintechbankx-openfinance-insurance-policy-data-service` | Insurance policy data | open-finance-context insurancedata capability |
| OF-11 | `fintechbankx-openfinance-insurance-quote-service` | Insurance quotes | open-finance-context insurancequotes capability |
| OF-12 | `fintechbankx-openfinance-dynamic-onboarding-service` | Dynamic onboarding (account opening via open finance) | open-finance-context dynamiconboarding capability |
| UN-02 | `fintechbankx-islamicfinance-amanahfi-platform` | AmanahFi Islamic finance platform | amanahfi-platform/* (onboarding, accounts, payments, murabaha, compliance, risk, api-gateway, event-streaming, shared-kernel) |
| UN-03 | `fintechbankx-islamicfinance-masrufi-framework` | MasruFi Islamic finance extension (murabaha, musharakah, ijarah) | masrufi-framework |
| UN-04 | `fintechbankx-corebanking-accounts-ledger-service` | Core banking accounts, balances and ledger | bank-wide-services, bankwide (README placeholders) |
| UN-08 | `fintechbankx-analytics-reporting-service` | Reporting and analytics read model | src/main/java/com/loanmanagement/analytics |

### Waiting on a decision

| Row | Capability | Proposed owner | Notes |
|---|---|---|---|
| LP-03 | Loan origination workflow (applications, underwriting, officers) | [lendingpayments-loan-lifecycle-core](https://github.com/COPUR/fintechbankx-lendingpayments-loan-lifecycle-core) | Left out of the loan slice on purpose (see RUNBOOK-EXTRACT-ln-loan-lifecycle). Default proposal: loan lifecycle owns applications and underwriting as a second slice. |
| LP-07 | Open-finance payment initiation (PISP) | [lendingpayments-payment-orchestration-initiation-settlement](https://github.com/COPUR/fintechbankx-lendingpayments-payment-orchestration-initiation-settlement) | Pending user decision: does the PISP payment intent sit in open finance (consent-bound intent published as an event, execution in payments) or entirely in payments? Default proposal: entirely in payments, initiation-settlement already serves the TPP payment initiation endpoints under /open-finance/v1 and checks the consent through the consent API. The monolith payment-submitted event schema is held out of the schema registry until this is decided (GV-06). No fintechbankx repo carries the openfinance.paymentinitiation packages yet, Terraform stub services/payment-initiation-service in the terraform-modules repo. |
| CR-03 | Party master data (parties, groups, roles) | [customer-profile-kyc-core](https://github.com/COPUR/fintechbankx-customer-profile-kyc-core) | Proposed owner: customer profile. No migration exists for party tables. |
| PL-05 | DPoP and FAPI resource-server library | [platform-identity-iam-keycloak-ldap](https://github.com/COPUR/fintechbankx-platform-identity-iam-keycloak-ldap) | Library code used by every service. Proposed: publish as a versioned library from the identity repo instead of copying into each service. |
| PL-11 | Health indicators, metrics federation, incident prediction | [platform-observability-sre-operations](https://github.com/COPUR/fintechbankx-platform-observability-sre-operations) | Health indicators belong in each service (Actuator). Federation and incident prediction proposed for observability. |
| UN-01 | Shared kernel (AggregateRoot, DomainEvent, Money) | - | Copied per service today. Option: publish a versioned fintechbankx shared-kernel library. Never shared persistence or business rules. |

### Regression parity with the monolith

Latest parity run per row (ADR-029). A row with regressions cannot be cut over. A row without regressions is not yet cut-over evidence: every run so far is response-only (domain events are not compared, ADR-029 decision 2.3), and only a run with `PARITY_CUTOVER=true` rejects accepted differences whose rule is not approved. Precondition 9 of the cut-over runbook holds only for a `full` run made with `PARITY_CUTOVER=true`. Scenarios are keyed by row id in the regression suite (enterprise-loan-management-system `regression-parity/`).

| Row | Capability | Target repo | Match | Intentional | Regression | Scope | Run |
|---|---|---|---:|---:|---:|---|---|
| LP-01 | Loan lifecycle: origination, approval, disbursement, schedule, repayment allocation | [lendingpayments-loan-lifecycle-core](https://github.com/COPUR/fintechbankx-lendingpayments-loan-lifecycle-core) | 1 | 19 | 0 | response-only | 2026-10-08 loan-c9de96c |
| LP-05 | Payment initiation and settlement (incl. loan repayments) | [lendingpayments-payment-orchestration-initiation-settlement](https://github.com/COPUR/fintechbankx-lendingpayments-payment-orchestration-initiation-settlement) | 0 | 14 | **1** | response-only | 2026-10-08 payment-b743d48 |
| LP-10 | Request to pay | [lendingpayments-payment-orchestration-request-to-pay](https://github.com/COPUR/fintechbankx-lendingpayments-payment-orchestration-request-to-pay) | 3 | 12 | 0 | response-only | 2026-10-08 rtp-d6049d7 |
| CR-01 | Customer profile, KYC state, credit limit and reservation | [customer-profile-kyc-core](https://github.com/COPUR/fintechbankx-customer-profile-kyc-core) | 4 | 9 | 0 | response-only | 2026-10-08 customer-8794365 |
| CR-04 | Risk assessment and decisioning | [riskcompliance-risk-decisioning-core](https://github.com/COPUR/fintechbankx-riskcompliance-risk-decisioning-core) | 1 | 11 | 0 | response-only | 2026-10-08 risk-e4b497a |
| CR-08 | Compliance screening and evidence | [riskcompliance-compliance-evidence-core](https://github.com/COPUR/fintechbankx-riskcompliance-compliance-evidence-core) | 1 | 9 | 0 | response-only | 2026-10-08 compliance-a4a8f20 |
| OF-01 | Consent and authorization | [openfinance-consent-auth-service](https://github.com/COPUR/fintechbankx-openfinance-consent-auth-service) | 2 | 7 | 0 | response-only | 2026-10-08 consent-9cf9b09 |
| OF-02 | Personal (retail) account and transaction data | [openfinance-retail-data-personal-financial](https://github.com/COPUR/fintechbankx-openfinance-retail-data-personal-financial) | 5 | 4 | 0 | response-only | 2026-10-08 retail-4e7ae2c |
| OF-03 | Business (corporate) financial data | [openfinance-corporate-data-business-financial](https://github.com/COPUR/fintechbankx-openfinance-corporate-data-business-financial) | 5 | 4 | 0 | response-only | 2026-10-08 corporate-9191e8b |
| OF-04 | Confirmation of payee | [openfinance-payee-metadata-payee-verification](https://github.com/COPUR/fintechbankx-openfinance-payee-metadata-payee-verification) | 2 | 3 | 0 | response-only | 2026-10-08 payee-efdb79b |
| OF-05 | Banking metadata enrichment | [openfinance-payee-metadata-banking-metadata](https://github.com/COPUR/fintechbankx-openfinance-payee-metadata-banking-metadata) | 5 | 3 | 0 | response-only | 2026-10-08 metadata-bfdadb3 |
| OF-06 | Open products catalog | [openfinance-open-data-products-catalog](https://github.com/COPUR/fintechbankx-openfinance-open-data-products-catalog) | 4 | 2 | 0 | response-only | 2026-10-08 products-6172f37 |
| OF-07 | ATM directory | [openfinance-open-data-atm-directory](https://github.com/COPUR/fintechbankx-openfinance-open-data-atm-directory) | 2 | 3 | 0 | response-only | 2026-10-08 atm-b39d088 |

### Full matrix

#### governance

| Row | Monolith source | Capability | Target repo | Kind | Status | PR | Notes |
|---|---|---|---|---|---|---|---|
| GV-01 | docs/architecture/adr, docs/adr, docs/architecture/decisions | Architecture decision records | [governance-architecture-enablement-adr-runbooks](https://github.com/COPUR/fintechbankx-governance-architecture-enablement-adr-runbooks) | docs | `in-progress` | [#9](https://github.com/COPUR/fintechbankx-governance-architecture-enablement-adr-runbooks/pull/9) | PR #9: one folder, unique numbers, CI guard. PR #10 (stacked) adds ADR-017 (monolith ADR-015) and programme ADRs 018 to 027. |
| GV-02 | docs/operations (ST-039 drills, open-finance observability), docs/technical/LOCAL_K8S_ISTIO_RUNBOOK.md | Operational runbooks | [governance-architecture-enablement-adr-runbooks](https://github.com/COPUR/fintechbankx-governance-architecture-enablement-adr-runbooks) | docs | `in-progress` | [#10](https://github.com/COPUR/fintechbankx-governance-architecture-enablement-adr-runbooks/pull/10) | Five monolith runbooks plus a generic strangler cut-over runbook, extraction runbooks stay in each service repo. |
| GV-03 | api/openapi/*.yaml | OpenAPI contracts | [governance-api-contracts-openapi-catalog](https://github.com/COPUR/fintechbankx-governance-api-contracts-openapi-catalog) | api | `in-progress` | [#12](https://github.com/COPUR/fintechbankx-governance-api-contracts-openapi-catalog/pull/12) | 13 specs mirrored on main and none drifted today. PR #12 adds catalog/index.json, a CI index check and a weekly provider drift report. Recurring mandates, bulk and request to pay specs still to be mirrored by their pillar. |
| GV-04 | api/contracts/consumer-provider-core.yaml, api/contracts/security-event-contracts.yaml, api/contracts/runtime-route-contracts.yaml | Consumer-provider contract expectations | [governance-api-contracts-openapi-catalog](https://github.com/COPUR/fintechbankx-governance-api-contracts-openapi-catalog) | api | `not-started` |  | Only consumer-provider-core has content. The security-event and runtime-route contract files are empty. |
| GV-05 | domain events in each context (no AsyncAPI in the monolith) | AsyncAPI event contracts | [governance-api-contracts-asyncapi-catalog](https://github.com/COPUR/fintechbankx-governance-api-contracts-asyncapi-catalog) | event | `in-progress` | [#10](https://github.com/COPUR/fintechbankx-governance-api-contracts-asyncapi-catalog/pull/10) | PR #9: loan, payment, request to pay and customer specs. PR #10 (stacked) adds catalog/index.json, a topic-naming and envelope check and an AsyncAPI 3 breaking-change gate (removed or no-longer-required fields, type, const, validation keywords, Kafka topic, partitions, cleanup.policy, lower retention, message key). Stacked on #10: PR #11 risk (evt.rsk.risk.assessed.v1) and compliance (evt.cmp.compliance.screened.v1), PR #12 consent and payee, PR #13 lending (loan repayment consumer, loan DLQ). Mandates and bulk have no contract yet. DLQs are consumer-owned (ADR-019, 2026-10-08): a consumer dead-letters to <own namespace>.dlq.v1, the check rejects consuming another namespace's DLQ and declaring a DLQ without consuming. |
| GV-06 | contracts/events/open-finance/payment-submitted-v1.schema.json | Event payload schemas | [governance-api-contracts-schema-registry](https://github.com/COPUR/fintechbankx-governance-api-contracts-schema-registry) | event | `in-progress` | [#9](https://github.com/COPUR/fintechbankx-governance-api-contracts-schema-registry/pull/9) | Envelope plus payload JSON Schemas synced from the AsyncAPI catalog, FULL compatibility gate (both directions, const, validation keywords, x-event-type). Merges after the asyncapi stack and is re-synced then. The imported monolith payment-submitted schema is held out until LP-07 is decided. |
| GV-07 | security/database/*.sql | Database security and partitioning reference SQL | [governance-api-contracts-schema-registry](https://github.com/COPUR/fintechbankx-governance-api-contracts-schema-registry) | data | `filled` |  | Reference copies under database/, not run by any service. |
| GV-08 | docs/enterprisearchitecture, docs/puml, docs/security-architecture | Architecture docs and diagrams | [governance-architecture-enablement-enterprise-architecture](https://github.com/COPUR/fintechbankx-governance-architecture-enablement-enterprise-architecture) | docs | `filled` |  | On main. |
| GV-09 | tools/validation-node (granular sync to target repos) | Monolith-to-repo sync tooling | [enterprise-loan-management-system](https://github.com/COPUR/enterprise-loan-management-system) | code | `in-progress` | [#102](https://github.com/COPUR/enterprise-loan-management-system/pull/102) | Stays in the monolith until cut-over. PR #102 stops the sync dropping port/out packages. |
| GV-10 | catalog-info.yaml | Service catalog descriptor | [governance-architecture-enablement-enterprise-architecture](https://github.com/COPUR/fintechbankx-governance-architecture-enablement-enterprise-architecture) | docs | `not-started` |  | Standard owned here, each target repo should carry its own catalog-info.yaml. |

#### platform

| Row | Monolith source | Capability | Target repo | Kind | Status | PR | Notes |
|---|---|---|---|---|---|---|---|
| PL-01 | k8s/istio, scripts/istio, security/network, security/service-architecture | Istio strict mTLS, authorization and network policy | [platform-mesh-security-service-mesh](https://github.com/COPUR/fintechbankx-platform-mesh-security-service-mesh) | infra | `filled` |  | On main. |
| PL-02 | k8s/sidecar | Sidecar injection and monitoring templates | [platform-mesh-security-service-mesh](https://github.com/COPUR/fintechbankx-platform-mesh-security-service-mesh) | infra | `not-started` |  | Not present in the mesh repo. |
| PL-03 | k8s/envoy, security/vault, security/secrets | Edge Envoy, Vault and secret references | [platform-identity-iam-keycloak-ldap](https://github.com/COPUR/fintechbankx-platform-identity-iam-keycloak-ldap) | infra | `filled` |  | Static configuration on main. |
| PL-04 | (none in monolith) | Keycloak realm, clients, roles (incl. SERVICE role for client credentials) | [platform-identity-iam-keycloak-ldap](https://github.com/COPUR/fintechbankx-platform-identity-iam-keycloak-ldap) | infra | `not-started` |  | The monolith has no realm export to move, it has to be authored. Required by the service-token policy. |
| PL-05 | src/main/java/com/loanmanagement/security/keycloak (DPoP filter, FAPI), security/zerotrust | DPoP and FAPI resource-server library | [platform-identity-iam-keycloak-ldap](https://github.com/COPUR/fintechbankx-platform-identity-iam-keycloak-ldap) | code | `needs-decision` |  | Library code used by every service. Proposed: publish as a versioned library from the identity repo instead of copying into each service. |
| PL-06 | Kafka config, publishers, scripts/kafka | Kafka topics, publisher library, topic provisioning | [platform-event-streaming-kafka](https://github.com/COPUR/fintechbankx-platform-event-streaming-kafka) | infra | `in-progress` | [#11](https://github.com/COPUR/fintechbankx-platform-event-streaming-kafka/pull/11) | PR #11: standalone build, no CI bypass, evt.<ctx>.<agg>.<event>.v1 topics. Main also holds com.amanahfi.events code that belongs with UN-02. |
| PL-07 | integration-context/kafka-connect-open-finance-smt, infrastructure/kafka-connect | Kafka Connect SMT and open-finance connectors | [platform-event-streaming-kafka](https://github.com/COPUR/fintechbankx-platform-event-streaming-kafka) | code | `not-started` |  | Not present in the Kafka repo. |
| PL-08 | monitoring/prometheus, monitoring/grafana | Prometheus rules and Grafana dashboards | [platform-observability-sre-operations](https://github.com/COPUR/fintechbankx-platform-observability-sre-operations) | infra | `filled` |  | On main under scripts/prometheus and scripts/grafana. |
| PL-09 | monitoring/alertmanager, loki, tempo, alloy, otel-collector, jmx | Alerting, logs, traces, collector | [platform-observability-sre-operations](https://github.com/COPUR/fintechbankx-platform-observability-sre-operations) | infra | `not-started` |  | Not present in the observability repo. |
| PL-10 | k8s/observability | Mesh observability | [platform-observability-sre-operations](https://github.com/COPUR/fintechbankx-platform-observability-sre-operations) | infra | `filled` |  | On main. |
| PL-11 | src/main/java/com/bank/monitoring (health, federation), com/bank/ml/anomaly SystemPerformanceAnomalyDetector, IncidentPredictionService | Health indicators, metrics federation, incident prediction | [platform-observability-sre-operations](https://github.com/COPUR/fintechbankx-platform-observability-sre-operations) | code | `needs-decision` |  | Health indicators belong in each service (Actuator). Federation and incident prediction proposed for observability. |
| PL-12 | infra/terraform modules/microservice-base, infra/terraform/services/* | Terraform service module and per-service stacks | [platform-delivery-iac-terraform-modules](https://github.com/COPUR/fintechbankx-platform-delivery-iac-terraform-modules) | infra | `filled` |  | On main. Service repos reference microservice-base at ref=main. |
| PL-13 | infrastructure/aws/terraform | AWS landing zone (EKS, VPC, data stores) | [platform-delivery-iac-terraform-modules](https://github.com/COPUR/fintechbankx-platform-delivery-iac-terraform-modules) | infra | `not-started` |  | Not present in the terraform-modules repo. |
| PL-14 | ci/templates, templates/microservice, buildSrc | CI templates, service skeleton, build conventions | [platform-delivery-iac-cicd-templates](https://github.com/COPUR/fintechbankx-platform-delivery-iac-cicd-templates) | infra | `filled` |  | On main. buildSrc conventions are copied per repo. |
| PL-15 | docker-compose.yml, docker-compose.open-finance-eventing.yml, docker/init-scripts, production/deployment | Local and compose-based runtime | [platform-delivery-iac-cicd-templates](https://github.com/COPUR/fintechbankx-platform-delivery-iac-cicd-templates) | infra | `not-started` |  | Each service should ship its own compose for local runs, shared stack proposed under cicd-templates. |
| PL-16 | src/main/java/com/bank/infrastructure/resilience | Circuit breaker and resilience helpers | - | code | `partial` |  | Code-only building block, copied into services that need it (Resilience4j). Not a runtime. |

#### lending-payments

| Row | Monolith source | Capability | Target repo | Kind | Status | PR | Notes |
|---|---|---|---|---|---|---|---|
| LP-01 | loan-context/* (domain, application, infrastructure), src/main/java/com/loanmanagement/loan, src/main/java/com/bank/loan | Loan lifecycle: origination, approval, disbursement, schedule, repayment allocation | [lendingpayments-loan-lifecycle-core](https://github.com/COPUR/fintechbankx-lendingpayments-loan-lifecycle-core) | code | `in-progress` | [#14](https://github.com/COPUR/fintechbankx-lendingpayments-loan-lifecycle-core/pull/14) | Deployable loan-bootstrap module with Helm and Terraform. Reference template for the other contexts. Review 2026-10-08 blockers being fixed by the lending pillar: credit refusal still disburses, retries double-reserve credit, missing ownership checks. Parity run 2026-10-08-loan-c9de96c (re-runs with customer c66689a on suite f5379e6 with customer 36a01e2 on suite 47a4dd5 and with customer 8794365 on suite e9c065e with exact money scale, same counts): five accepted-difference rules are Proposed pending Architecture Board approval (INT-LOAN-CURRENCY-REQUIRED, INT-LOAN-CURRENCY-MISMATCH, INT-LOAN-SCHEDULE-BALANCE, INT-LOAN-RATE-BASIS) or the user (INT-LOAN-PRINCIPAL-PAYOFF changes when a loan closes: the monolith closed at principal, the service still owes scheduled interest). |
| LP-02 | src/main/resources/db/migration V2 loans, V3 loan_installments, db/migration/loan/V1 | Loan data split | [lendingpayments-loan-lifecycle-core](https://github.com/COPUR/fintechbankx-lendingpayments-loan-lifecycle-core) | data | `in-progress` | [#14](https://github.com/COPUR/fintechbankx-lendingpayments-loan-lifecycle-core/pull/14) | Schema sc_ln_loan_lifecycle with outbox, backfill plus verify job. Loan backfill runs before the payment backfill. Pending user answer: AED or USD. Monolith money tables have no currency column and code falls back to USD, currency is a required backfill parameter until answered. Migrated-record read parity is not built yet in the regression suite (#103): it needs a monolith with the production data model, so this row cannot pass a cut-over gate yet. |
| LP-03 | src/main/resources/db/migration V10 underwriters, V11 loan_officers, V12 loan_applications | Loan origination workflow (applications, underwriting, officers) | [lendingpayments-loan-lifecycle-core](https://github.com/COPUR/fintechbankx-lendingpayments-loan-lifecycle-core) | data | `needs-decision` | [#14](https://github.com/COPUR/fintechbankx-lendingpayments-loan-lifecycle-core/pull/14) | Left out of the loan slice on purpose (see RUNBOOK-EXTRACT-ln-loan-lifecycle). Default proposal: loan lifecycle owns applications and underwriting as a second slice. |
| LP-04 | loan-service/ (README only) | Loan service placeholder | - | code | `retire` |  | README placeholder with no code. Superseded by LP-01. |
| LP-05 | payment-context/*, src/main/java/com/loanmanagement/payment, src/main/java/com/bank/application/service/PaymentServiceWithResilience.java | Payment initiation and settlement (incl. loan repayments) | [lendingpayments-payment-orchestration-initiation-settlement](https://github.com/COPUR/fintechbankx-lendingpayments-payment-orchestration-initiation-settlement) | code | `in-progress` | [#14](https://github.com/COPUR/fintechbankx-lendingpayments-payment-orchestration-initiation-settlement/pull/14) | Idempotency key and outbox evt.pay.payment. Calls an accounts API that no repo owns yet (see UN-04). Review 2026-10-08 blockers being fixed by the lending pillar: missing ownership checks on account and customer ids. Parity run 2026-10-08-payment-b743d48 composed with customer 8794365, risk e4b497a and compliance a4a8f20 (suite 9a265dc): the kycVerified defect is fixed, the one regression is PM-06 (the monolith refuses TRANSFER 12000.00 USD and MOBILE_PAYMENT 5000.01 USD as fraud, the services accept: the risk policy lacks those rules and payments sends no payment type). INT-PAYMENT-SCREENING-DELEGATED says PM-06 is 422, so rule and behaviour disagree, lending and the customer, risk and compliance pillar restore the rules or propose a difference rule for the user. Cut-over also waits for UN-04 or a recorded interim accounts source (guardrails section 4). |
| LP-06 | src/main/resources/db/migration V3 payment_processing_schema, V4 payments, db/migration/payment/V1 | Payment data split | [lendingpayments-payment-orchestration-initiation-settlement](https://github.com/COPUR/fintechbankx-lendingpayments-payment-orchestration-initiation-settlement) | data | `in-progress` | [#14](https://github.com/COPUR/fintechbankx-lendingpayments-payment-orchestration-initiation-settlement/pull/14) | Schema sc_pay_initiation_settlement. Backfill reuses loan ids so it runs after LP-02. Pending user answer: do in-flight repayments finish in the monolith before cut-over. Backfill must upsert rows changed since the previous run (ADR-026). |
| LP-07 | open-finance-context paymentinitiation capability | Open-finance payment initiation (PISP) | [lendingpayments-payment-orchestration-initiation-settlement](https://github.com/COPUR/fintechbankx-lendingpayments-payment-orchestration-initiation-settlement) | code | `needs-decision` |  | Pending user decision: does the PISP payment intent sit in open finance (consent-bound intent published as an event, execution in payments) or entirely in payments? Default proposal: entirely in payments, initiation-settlement already serves the TPP payment initiation endpoints under /open-finance/v1 and checks the consent through the consent API. The monolith payment-submitted event schema is held out of the schema registry until this is decided (GV-06). No fintechbankx repo carries the openfinance.paymentinitiation packages yet, Terraform stub services/payment-initiation-service in the terraform-modules repo. |
| LP-08 | open-finance-context recurringpayments capability | Recurring payments and mandates | [lendingpayments-payment-orchestration-recurring-mandates](https://github.com/COPUR/fintechbankx-lendingpayments-payment-orchestration-recurring-mandates) | code | `partial` |  | Domain, application and adapters on main. No Spring Boot application, database migration or Helm chart yet. |
| LP-09 | open-finance-context bulkpayments capability | Bulk payment files and orchestration | [lendingpayments-payment-orchestration-bulk-orchestration](https://github.com/COPUR/fintechbankx-lendingpayments-payment-orchestration-bulk-orchestration) | code | `partial` |  | Domain, application and adapters on main. No Spring Boot application, database migration or Helm chart yet. |
| LP-10 | open-finance-context requesttopay capability | Request to pay | [lendingpayments-payment-orchestration-request-to-pay](https://github.com/COPUR/fintechbankx-lendingpayments-payment-orchestration-request-to-pay) | code | `partial` |  | Code and one Flyway migration on main, Gradle wrapper committed. No Spring Boot application or Helm chart yet. Publishes to legacy rtp.pay_requests.v1. PR #14 (d6049d7) adds the Boot service, its own database, MSK IAM and the catalog oasdiff script, parity run 2026-10-08-request-to-pay-d6049d7 with the 15 proposed INT-RTP-* rules, four of them rest on ADR-030, held for the user, and INT-RTP-OTHER-TPP-403 changes to 404 under ADR-025 item 5. |
| LP-11 | open-finance-context/open-finance-infrastructure db/migration/openfinance V1 outbox, V2 payment eventing | Open-finance outbox and payment eventing tables | [lendingpayments-payment-orchestration-initiation-settlement](https://github.com/COPUR/fintechbankx-lendingpayments-payment-orchestration-initiation-settlement) | data | `partial` |  | Shared outbox table is split: each publishing service owns its own outbox in its own schema (ADR database-per-service). |
| LP-12 | payment-service/ (README only) | Payment service placeholder | - | code | `retire` |  | README placeholder with no code. Superseded by LP-05. |

#### customer-risk-compliance

| Row | Monolith source | Capability | Target repo | Kind | Status | PR | Notes |
|---|---|---|---|---|---|---|---|
| CR-01 | customer-context/*, src/main/java/com/loanmanagement/customer | Customer profile, KYC state, credit limit and reservation | [customer-profile-kyc-core](https://github.com/COPUR/fintechbankx-customer-profile-kyc-core) | code | `in-progress` | [#13](https://github.com/COPUR/fintechbankx-customer-profile-kyc-core/pull/13) | Stacked on PR #11 (standalone build). Saga removed, idempotent credit reserve and release. SERVICE-role read of full customer data is being replaced by a credit-position API (GET /api/v1/customers/{id}/credit, /credit/reservations, /credit/releases). PR #13 supersedes the closed PR #12. Intentional differences from the monolith: the token's customer_id claim is the end-user principal in every service, and customer onboarding gains a staff identity-link step that sets that Keycloak attribute. Parity at 435aa83 (suite #103 7598989, --require-all): two 400s became 422 (CU-02 reserve currency mismatch, announced, CU-10 credit limit below used credit, intended per customer 9b88249 as 422 CREDIT_LIMIT_BELOW_USED_CREDIT, accepted under INT-ERROR-422). |
| CR-02 | src/main/resources/db/migration V1 customers, V1 customer_management_schema, V5 sample customers, db/migration/customer/V1 | Customer data split | [customer-profile-kyc-core](https://github.com/COPUR/fintechbankx-customer-profile-kyc-core) | data | `in-progress` | [#13](https://github.com/COPUR/fintechbankx-customer-profile-kyc-core/pull/13) | Schema sc_cus_profile_kyc, customer_id keeps the monolith id as text. V5 sample customers is dev seed data only and is not migrated. PR #13 supersedes the closed PR #12. Migrated-record read parity is not built yet in the regression suite (#103): it needs a monolith with the production data model, so this row cannot pass a cut-over gate yet. |
| CR-03 | src/main/java/com/loanmanagement/party (Party, PartyGroup, PartyRole) | Party master data (parties, groups, roles) | [customer-profile-kyc-core](https://github.com/COPUR/fintechbankx-customer-profile-kyc-core) | code | `needs-decision` |  | Proposed owner: customer profile. No migration exists for party tables. |
| CR-04 | risk-context/* | Risk assessment and decisioning | [riskcompliance-risk-decisioning-core](https://github.com/COPUR/fintechbankx-riskcompliance-risk-decisioning-core) | code | `in-progress` | [#13](https://github.com/COPUR/fintechbankx-riskcompliance-risk-decisioning-core/pull/13) | Stacked on PR #11 (standalone build, before it CI ran 0 tests). Risk AsyncAPI contract (evt.rsk.risk.assessed.v1) in asyncapi-catalog PR #11. PR #13 supersedes the closed PR #12. |
| CR-05 | src/main/resources/db/migration V15 risk_assessments | Risk data split | [riskcompliance-risk-decisioning-core](https://github.com/COPUR/fintechbankx-riskcompliance-risk-decisioning-core) | data | `in-progress` | [#13](https://github.com/COPUR/fintechbankx-riskcompliance-risk-decisioning-core/pull/13) | Schema sc_rsk_decisioning with legacy_credit_risk_assessment. PR #13 supersedes the closed PR #12. |
| CR-06 | src/main/resources/db/migration V14 credit_reports | Credit bureau reports | [riskcompliance-risk-decisioning-core](https://github.com/COPUR/fintechbankx-riskcompliance-risk-decisioning-core) | data | `not-started` |  | Proposed owner: risk decisioning (bureau data feeds the decision). Not in risk PR #12. |
| CR-07 | src/main/java/com/bank/ml/anomaly FraudDetectionMLService, TransactionPatternAnalyzer, MLAnomalyDetectionService | Fraud and transaction anomaly scoring | [riskcompliance-risk-decisioning-core](https://github.com/COPUR/fintechbankx-riskcompliance-risk-decisioning-core) | code | `not-started` |  | Left unwired by the payments extraction, belongs to risk. |
| CR-08 | compliance-context/* | Compliance screening and evidence | [riskcompliance-compliance-evidence-core](https://github.com/COPUR/fintechbankx-riskcompliance-compliance-evidence-core) | code | `in-progress` | [#13](https://github.com/COPUR/fintechbankx-riskcompliance-compliance-evidence-core/pull/13) | Stacked on PR #11 (standalone build). AUDITOR role is read-only. Compliance AsyncAPI contract (evt.cmp.compliance.screened.v1) in asyncapi-catalog PR #11. PR #13 supersedes the closed PR #12. |
| CR-09 | src/main/resources/db/migration V13 compliance_reports | Compliance data split | [riskcompliance-compliance-evidence-core](https://github.com/COPUR/fintechbankx-riskcompliance-compliance-evidence-core) | data | `in-progress` | [#13](https://github.com/COPUR/fintechbankx-riskcompliance-compliance-evidence-core/pull/13) | Schema sc_cmp_evidence, backfill upserts because reports still change before cut-over. PR #13 supersedes the closed PR #12. |

#### open-finance

| Row | Monolith source | Capability | Target repo | Kind | Status | PR | Notes |
|---|---|---|---|---|---|---|---|
| OF-01 | open-finance-context consent capability, services/openfinance-consent-authorization-service (incl. db/migration V1) | Consent and authorization | [openfinance-consent-auth-service](https://github.com/COPUR/fintechbankx-openfinance-consent-auth-service) | code | `in-progress` | [#12](https://github.com/COPUR/fintechbankx-openfinance-consent-auth-service/pull/12) | Deployable on main (Boot app, Helm, Terraform). PR #12 restores dropped out-ports and removes the CI bypass. AsyncAPI contract proposed in asyncapi-catalog PR #12 (stacked on #10), becomes contract-only in the catalog index when it merges. Parity 2026-10-08 run6 (monolith cfce13d, numbers compared exactly): 0 regressions. Intended differences proposed by open finance (squad proposes, Architecture Board approves): INT-OF-CONSENT-TPP-ISOLATION-404 (a TPP sees only consents it created, 404 not 403, decision 11) and INT-OF-CONSENT-ACCOUNT-IDS-ADDITIVE (accountIds chosen by the PSU at authorization, [] before, decision 12). /oauth2, /internal, first-party /api/v1 consent routes and events are not covered yet. |
| OF-02 | open-finance-context accountinformation capability, services/openfinance-personal-financial-data-service | Personal (retail) account and transaction data | [openfinance-retail-data-personal-financial](https://github.com/COPUR/fintechbankx-openfinance-retail-data-personal-financial) | code | `in-progress` | [#13](https://github.com/COPUR/fintechbankx-openfinance-retail-data-personal-financial/pull/13) | Deployable on main, CI bypass removed in PR #13. |
| OF-03 | services/openfinance-business-financial-data-service | Business (corporate) financial data | [openfinance-corporate-data-business-financial](https://github.com/COPUR/fintechbankx-openfinance-corporate-data-business-financial) | code | `in-progress` | [#13](https://github.com/COPUR/fintechbankx-openfinance-corporate-data-business-financial/pull/13) | Deployable on main, CI bypass removed in PR #13. Open question for the corporate squad and compliance (open finance decisions.md): a RESTRICTED masked corporate balance is unreachable under the entitlement rule derived from scopes (PR #14 585b736). Parity run2: OF-BFD-02 returns a derived FULL entitlement where the monolith returns RESTRICTED masked, accepted only by the pending_decision rule INT-OF-BFD-ENTITLEMENT-FROM-SCOPES (open finance decision 4), so a PARITY_CUTOVER run fails on it until the user decides. |
| OF-04 | open-finance-context payeeverification capability, services/openfinance-confirmation-of-payee-service | Confirmation of payee | [openfinance-payee-metadata-payee-verification](https://github.com/COPUR/fintechbankx-openfinance-payee-metadata-payee-verification) | code | `in-progress` | [#12](https://github.com/COPUR/fintechbankx-openfinance-payee-metadata-payee-verification/pull/12) | Deployable on main, CI bypass removed in PR #12. Only 4 test classes. AsyncAPI contract proposed in asyncapi-catalog PR #12 (stacked on #10), becomes contract-only in the catalog index when it merges. Parity loads the monolith rows through setup/align-of-fixtures.sql (the production import path), the service seeds stay demo data. |
| OF-05 | open-finance-context bankingmetadata capability, services/openfinance-banking-metadata-service | Banking metadata enrichment | [openfinance-payee-metadata-banking-metadata](https://github.com/COPUR/fintechbankx-openfinance-payee-metadata-banking-metadata) | code | `in-progress` | [#13](https://github.com/COPUR/fintechbankx-openfinance-payee-metadata-banking-metadata/pull/13) | Deployable on main, CI bypass removed in PR #13. Account-level metadata reads return 403 until the consent service issues the READMETADATA scope (PR #14 2464932), the monolith also returns 403 there because its consent services lack the scope, so this is parity, not a regression. |
| OF-06 | open-finance-context productcatalog capability, services/openfinance-open-products-service | Open products catalog | [openfinance-open-data-products-catalog](https://github.com/COPUR/fintechbankx-openfinance-open-data-products-catalog) | code | `in-progress` | [#13](https://github.com/COPUR/fintechbankx-openfinance-open-data-products-catalog/pull/13) | Deployable on main, CI bypass removed in PR #13. Parity loads the monolith rows through setup/align-of-fixtures.sql (the production import path), the service seeds stay demo data. |
| OF-07 | open-finance-context atmdata capability, services/openfinance-atm-directory-service | ATM directory | [openfinance-open-data-atm-directory](https://github.com/COPUR/fintechbankx-openfinance-open-data-atm-directory) | code | `in-progress` | [#13](https://github.com/COPUR/fintechbankx-openfinance-open-data-atm-directory/pull/13) | Deployable on main, CI bypass removed in PR #13. Parity loads the monolith rows through setup/align-of-fixtures.sql (the production import path), the service seeds stay demo data. |
| OF-08 | open-finance-context corporatetreasury capability | Corporate treasury | *fintechbankx-openfinance-corporate-treasury-service* (proposed) | code | `proposed-new-repo` |  | Terraform stub services/corporate-treasury-service already exists in the terraform-modules repo. |
| OF-09 | open-finance-context fxservices capability | FX and remittance | *fintechbankx-openfinance-fx-remittance-service* (proposed) | code | `proposed-new-repo` |  | Terraform stub services/fx-remittance-service already exists. |
| OF-10 | open-finance-context insurancedata capability | Insurance policy data | *fintechbankx-openfinance-insurance-policy-data-service* (proposed) | code | `proposed-new-repo` |  | Terraform stub services/insurance-policy-data-service already exists. |
| OF-11 | open-finance-context insurancequotes capability | Insurance quotes | *fintechbankx-openfinance-insurance-quote-service* (proposed) | code | `proposed-new-repo` |  | Terraform stub services/insurance-quote-service already exists. Could share one repo with OF-10 if the user prefers fewer repos. |
| OF-12 | open-finance-context dynamiconboarding capability | Dynamic onboarding (account opening via open finance) | *fintechbankx-openfinance-dynamic-onboarding-service* (proposed) | code | `proposed-new-repo` |  | Terraform stub services/dynamic-onboarding-service already exists. Must call customer profile for KYC rather than own customer data. |
| OF-13 | open-finance-context shared packages (domain, application, infrastructure) | Open-finance shared building blocks | - | code | `partial` |  | Copied into each open-finance repo as code only. Never a shared runtime or shared database. Never another context's aggregate: recurring-mandates, bulk-orchestration and request-to-pay main carry copies of the consent context's Consent and Participant aggregates and ConsentAuthorizationSaga under a second root (guardrails rule 5), lending PRs #13, #13 and #14 remove them and call the consent API. |
| OF-14 | services/helm/open-finance-service | Generic open-finance Helm chart | [platform-delivery-iac-cicd-templates](https://github.com/COPUR/fintechbankx-platform-delivery-iac-cicd-templates) | infra | `partial` |  | Each open-finance repo carries its own chart, the template chart lives in cicd-templates. |

#### unhomed

| Row | Monolith source | Capability | Target repo | Kind | Status | PR | Notes |
|---|---|---|---|---|---|---|---|
| UN-01 | shared-kernel, common/*, shared-infrastructure, src/main/java/com/loanmanagement/shared | Shared kernel (AggregateRoot, DomainEvent, Money) | - | code | `needs-decision` |  | Copied per service today. Option: publish a versioned fintechbankx shared-kernel library. Never shared persistence or business rules. |
| UN-02 | amanahfi-platform/* (onboarding, accounts, payments, murabaha, compliance, risk, api-gateway, event-streaming, shared-kernel) | AmanahFi Islamic finance platform | *fintechbankx-islamicfinance-amanahfi-platform* (proposed) | code | `proposed-new-repo` |  | Proposed as one repo keeping its module structure, split by context later. Its event code currently sits in the Kafka repo. |
| UN-03 | masrufi-framework | MasruFi Islamic finance extension (murabaha, musharakah, ijarah) | *fintechbankx-islamicfinance-masrufi-framework* (proposed) | code | `proposed-new-repo` |  | Library-style extension module. Could live inside UN-02 instead of its own repo. |
| UN-04 | bank-wide-services, bankwide (README placeholders) | Core banking accounts, balances and ledger | *fintechbankx-corebanking-accounts-ledger-service* (proposed) | code | `proposed-new-repo` |  | Highest priority gap: payments already call GET /api/v1/accounts/{id} at ACCOUNTS_SERVICE_BASE_URL and nothing serves it. |
| UN-05 | api-gateway (commented out in settings.gradle) | API gateway | [platform-identity-iam-keycloak-ldap](https://github.com/COPUR/fintechbankx-platform-identity-iam-keycloak-ldap) | infra | `retire` |  | Edge is Envoy plus Istio ingress (PL-03, PL-01). No separate gateway service. |
| UN-06 | src/main/java/com/loanmanagement/banking/service/BankingFeaturesService.java | Java 21 feature demonstration | - | code | `retire` |  | Demo code with no business capability. |
| UN-07 | archive, temp-src, simple-test, standalone-test, tdd-test, test-plugin-compatibility, testing, data/test-outputs | Legacy scaffolding and test experiments | - | code | `retire` |  | Not migrated. Useful fixtures move with the service that owns the data. |
| UN-08 | src/main/java/com/loanmanagement/analytics | Reporting and analytics read model | *fintechbankx-analytics-reporting-service* (proposed) | code | `proposed-new-repo` |  | DashboardController and RiskAnalyticsService read across customer, loan and risk tables. Replace with an event-fed read model. |
| UN-09 | postman, tools/api-testing, scripts/performance | API test collections and performance scripts | - | code | `partial` |  | Move each collection to the service it exercises. |

<!-- alignment-matrix:end -->
