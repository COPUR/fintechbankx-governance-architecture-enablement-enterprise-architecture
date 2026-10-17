---
name: fbx-domain-map
description: "Bounded-context and repository map for the FinTechBankX decomposition of the enterprise-loan-management-system monolith: which COPUR/fintechbankx-* repo owns which capability, aggregate, data store, service id and event namespace, the actual vs canonical repo names, the context codes, the extraction waves, and what in the monolith still has no home. Use when deciding where a change, aggregate, endpoint or event belongs, when a request names a repo by its canonical or old name, or when proposing a new repository."
---

# FinTechBankX domain and repository map

Sources of truth (enterprise-architecture repo, under `docs/enterprisearchitecture/implementation-development/`):
- `transformation/SPOTIFY_TRIBE_SQUAD_REPOSITORY_STRATEGY.md`: tribes, squads, ownership rules
- `transformation/workspace-ddd-eda-2026-03-13/bootstrap/repository-bootstrap-manifest.csv`: service id, app id, database, event namespace, wave
- `transformation/workspace-ddd-eda-2026-03-13/NAMING_CONVENTION_DDD_EDA_BUSINESS_CONTEXT.md`: naming standard
- `SERVICE_DATA_OWNERSHIP_MATRIX.md`: one owner per data set, API and events only

Each repo's `MIGRATION_GRANULARITY.md` says which monorepo paths it was seeded from.

## 1. Actual repository names vs canonical names

The GitHub repositories were created with longer names than the canonical names used in the strategy, the manifest and each repo's `MIGRATION_GRANULARITY.md`. Both refer to the same thing. Use the **actual** name for git and GitHub, and the **canonical** name when you write to the governance docs.

| Actual repo (`COPUR/...`) | Canonical name | Service id | Event namespace | Wave | Seeded from (monorepo) |
|---|---|---|---|---|---|
| `fintechbankx-lendingpayments-loan-lifecycle-core` | `fintechbankx-lending-loan-lifecycle-service` | `svc-ln-loan-lifecycle` | `evt.ln.loan` | 3 | `loan-context`, `loan-service` → `legacy/` |
| `fintechbankx-lendingpayments-payment-orchestration-initiation-settlement` | `fintechbankx-payments-initiation-settlement-service` | `svc-pay-initiation-settlement` | `evt.pay.payment` | 3 | `payment-context`, `payment-service` → `legacy/` |
| `fintechbankx-lendingpayments-payment-orchestration-recurring-mandates` | `fintechbankx-payments-recurring-mandates-service` | `svc-pay-recurring-mandates` | `evt.pay.mandate` | 3 | `recurringpayments` capability of `open-finance-context` |
| `fintechbankx-lendingpayments-payment-orchestration-bulk-orchestration` | `fintechbankx-payments-bulk-orchestration-service` | `svc-pay-bulk-orchestration` | `evt.pay.bulk` | 3 | `bulkpayments` capability of `open-finance-context` |
| `fintechbankx-lendingpayments-payment-orchestration-request-to-pay` | `fintechbankx-payments-request-to-pay-service` | `svc-pay-request-to-pay` | `evt.pay.rtp` | 3 | `requesttopay` capability of `open-finance-context` |
| `fintechbankx-customer-profile-kyc-core` | `fintechbankx-customer-profile-kyc-service` | `svc-cus-profile-kyc` | `evt.cus.customer` | 4 | `customer-context` |
| `fintechbankx-riskcompliance-risk-decisioning-core` | `fintechbankx-risk-decisioning-service` | `svc-rsk-decisioning` | `evt.rsk.risk` | 4 | `risk-context` |
| `fintechbankx-riskcompliance-compliance-evidence-core` | `fintechbankx-compliance-evidence-service` | `svc-cmp-evidence` | `evt.cmp.compliance` | 4 | `compliance-context` |
| `fintechbankx-openfinance-consent-auth-service` | `fintechbankx-openfinance-consent-authorization-service` | `svc-of-consent-authorization` | `evt.of.consent` | 2 | `services/openfinance-consent-authorization-service` |
| `fintechbankx-openfinance-retail-data-personal-financial` | `fintechbankx-openfinance-personal-financial-data-service` | `svc-of-personal-financial-data` | `evt.of.account` | 2 | `services/openfinance-personal-financial-data-service` |
| `fintechbankx-openfinance-corporate-data-business-financial` | `fintechbankx-openfinance-business-financial-data-service` | `svc-of-business-financial-data` | `evt.of.corporate` | 2 | `services/openfinance-business-financial-data-service` |
| `fintechbankx-openfinance-payee-metadata-payee-verification` | `fintechbankx-openfinance-payee-verification-service` | `svc-of-payee-verification` | `evt.of.payee` | 1 | `services/openfinance-confirmation-of-payee-service` |
| `fintechbankx-openfinance-payee-metadata-banking-metadata` | `fintechbankx-openfinance-banking-metadata-service` | `svc-of-banking-metadata` | `evt.of.metadata` | 2 | `services/openfinance-banking-metadata-service` |
| `fintechbankx-openfinance-open-data-products-catalog` | `fintechbankx-openfinance-open-products-catalog-service` | `svc-of-open-products-catalog` | `evt.of.products` | 1 | `services/openfinance-open-products-service` |
| `fintechbankx-openfinance-open-data-atm-directory` | `fintechbankx-openfinance-atm-directory-service` | `svc-of-atm-directory` | `evt.of.atm` | 1 | `services/openfinance-atm-directory-service` |
| `fintechbankx-platform-identity-iam-keycloak-ldap` | `fintechbankx-platform-identity-keycloak-ldap` | `svc-idn-keycloak-ldap` | `evt.idn.identity` | 0 | Keycloak, Envoy, Vault assets |
| `fintechbankx-platform-mesh-security-service-mesh` | `fintechbankx-platform-service-mesh-security` | `svc-msh-security` | `evt.msh.policy` | 0 | Istio mTLS, RBAC, network policy |
| `fintechbankx-platform-event-streaming-kafka` | `fintechbankx-platform-event-streaming` | `svc-evt-streaming` | `evt.evt.platform` | 0 | Kafka config, publishers, topic scripts |
| `fintechbankx-platform-observability-sre-operations` | `fintechbankx-platform-observability-sre` | `svc-obs-sre` | `evt.obs.telemetry` | 0 | Prometheus, Grafana, alert rules |
| `fintechbankx-platform-delivery-iac-cicd-templates` | `fintechbankx-platform-delivery-templates` | `svc-dly-templates` | `evt.dly.pipeline` | 0 | CI templates, microservice skeleton |
| `fintechbankx-platform-delivery-iac-terraform-modules` | `fintechbankx-platform-terraform-modules` | `svc-iac-modules` | `evt.iac.module` | 0 | `modules/microservice-base`, `services/<slug>` |
| `fintechbankx-governance-api-contracts-openapi-catalog` | `fintechbankx-contracts-openapi-catalog` | `svc-ctr-openapi-catalog` | `evt.ctr.openapi` | 4 | copies of every `api/openapi/*.yaml` |
| `fintechbankx-governance-api-contracts-asyncapi-catalog` | `fintechbankx-contracts-asyncapi-catalog` | `svc-ctr-asyncapi-catalog` | `evt.ctr.asyncapi` | 4 | naming and guardrail docs (no specs yet) |
| `fintechbankx-governance-api-contracts-schema-registry` | `fintechbankx-contracts-schema-registry` | `svc-ctr-schema-registry` | `evt.ctr.schema` | 4 | `database/*.sql` (no Avro/JSON schemas yet) |
| `fintechbankx-governance-architecture-enablement-adr-runbooks` | `fintechbankx-governance-architecture-adr-runbooks` | `svc-gov-architecture-runbooks` | `evt.gov.architecture` | 4 | ADRs, runbooks, compliance mappings |
| `fintechbankx-governance-architecture-enablement-enterprise-architecture` | `fintechbankx-enterprise-architecture` | n/a | n/a | n/a | architecture docs, strategy, PlantUML |
| `neo-fintechbankx-corebanking-accounts-ledger-service` | same | `svc-acc-accounts-ledger` | `evt.acc.account` | 3 | new (ADR-030): accounts and ledger, from the amanahfi accounts context and the bank-wide intent |
| `neo-fintechbankx-islamicfinance-financing-service` | same | `svc-isf-financing` | `evt.isf.financing` | 5 | new (ADR-030): amanahfi financing core, masrufi product types |
| `neo-fintechbankx-openfinance-insurance-data-quotes` | same | `svc-of-insurance-data-quotes` | `evt.of.insurance` | 2 | new (ADR-030): `insurancedata`, `insurancequotes`. No `-service` suffix: created that way |
| `neo-fintechbankx-openfinance-fx-quotes-service` | same | `svc-of-fx-quotes` | `evt.of.fx` | 5 (deferred) | new (ADR-030): `fxservices`, after the accounts ledger is live |
| `enterprise-loan-management-system` | (source monorepo) | n/a | n/a | n/a | everything above, plus the modules still unhomed in section 4 |

## 2. Tribes and squads

- **Lending and Money Movement Tribe:** Loan Lifecycle Squad (loan), Payment Orchestration Squad (initiation-settlement), Recurring and Bulk Payments Squad (mandates, bulk, request-to-pay), Customer and KYC Squad, Risk and Compliance Decisioning Squad.
- **Open Finance Tribe:** Consent and Authorization, Retail Financial Data, Corporate Financial Data, Payee and Metadata, Open Data squads.
- **Platform and Reliability Tribe:** Identity, Mesh Security, Event Platform, DevSecOps Enablement, Observability and SRE, Infrastructure and Data Platform squads.
- **Governance and Contract Control:** API Governance Guild (three contract repos), Architecture Board (adr-runbooks).

## 3. Aggregates and data ownership

| Context (code) | Primary aggregates | Data store pattern |
|---|---|---|
| Lending (`ln`) | `LoanAccount` / `Loan`, `LoanSchedule`, installments, amortization | `db_ln_loan_lifecycle_<env>`, schema `sc_ln_loan_lifecycle` |
| Payments (`pay`) | `Payment`, `FundsReservation`, mandates, bulk files, RtP requests | `db_pay_<capability>_<env>` |
| Customer (`cus`) | `CustomerProfile`, `KycStatus`, credit limit and reservation | `db_cus_profile_kyc_<env>` |
| Risk (`rsk`) | `RiskAssessment`, `RiskDecision`, rules, decision logs | `db_rsk_decisioning_<env>` |
| Compliance (`cmp`) | `AuditRecord`, `LiabilityEvidence`, dispute evidence | `db_cmp_evidence_<env>` |
| Open Finance (`of`) | `Consent`, account and transaction read models, payment intent, idempotency, `MotorPolicy` (read model), `MotorInsuranceQuote`, `FxQuote`, `FxDeal` | `db_of_<capability>_<env>` |
| Core banking (`acc`) | `Account`, `LedgerPosting` | `db_acc_accounts_ledger_<env>`, schema `sc_acc_accounts_ledger` |
| Islamic finance (`isf`) | `FinancingContract` (murabaha; ijarah, musharakah, salam, istisna and qard hassan as product types) | `db_isf_financing_<env>`, schema `sc_isf_financing` |

Rules that never bend: one owner per data set; no service reads another service's tables; cross-context data moves by OpenAPI call or event. `shared-kernel` is code only (value objects, `AggregateRoot`, `DomainEvent`), never shared persistence and never business rules.

Typical cross-context flows:
- **Loan origination:** customer (credit reservation, KYC state) → risk (decision) → loan (create, schedule) → payments (disbursement) → compliance (evidence). This spans contexts, so it is a saga driven by events, not a distributed transaction.
- **Repayment:** payments (settled) → loan (allocate to installments; `LoanFullyPaid` when cleared) → customer (release credit).
- **Open-finance payment:** consent (authorized) → payments (initiation-settlement) → payee verification before execution.

## 4. Monolith modules and their homes (ADR-030)

The nine capabilities that had no repository now have a home. Analytics is retired, not moved.
- `amanahfi-platform/*`: financing core goes to `neo-fintechbankx-islamicfinance-financing-service`; onboarding to customer-profile-kyc; accounts to the accounts ledger; payments to payments initiation-settlement; risk to risk-decisioning; compliance to compliance-evidence (Sharia rules as a rule set). Its api-gateway, event-streaming and shared kernel are retired.
- `masrufi-framework`: product types of the Islamic finance service. The extension of the credit system is retired.
- Accounts ledger (amanahfi accounts, bank-wide intent): `neo-fintechbankx-corebanking-accounts-ledger-service`.
- Analytics: retired. Risk analytics becomes a read model in risk-decisioning; consent analytics and masking become a read model in consent-authorization.
- `corporatetreasury` goes to business-financial-data-service. `dynamiconboarding` goes to the accounts ledger (KYC through customer, consent through consent). `insurancedata` and `insurancequotes` go to `neo-fintechbankx-openfinance-insurance-data-quotes`. `fxservices` goes to `neo-fintechbankx-openfinance-fx-quotes-service` (wave 5, after the ledger).

Still without a home (not among the nine capabilities):
- `integration-context/kafka-connect-open-finance-smt`: no decision yet.
- `common/*`, `shared-infrastructure`: code shared by contexts; split into per-service copies or a published library, never a shared runtime.
- `bank-wide-services`, `bankwide`: README placeholders. Their accounts and ledger intent is the accounts ledger; the rest is unassigned.

A proposed new runtime repo follows `fintechbankx-<domain>-<capability>-service`, gets one owning squad, a context code, a manifest row and a wave.

## 5. Placing a change

1. Name the aggregate the change mutates. The repo that owns that aggregate owns the change.
2. If the change only reads another context's data, it consumes an API or event; it never adds a table join.
3. If two contexts must change together, change the contract first in the provider, then the consumer (see `fbx-contracts-and-events`).
4. If the capability fits no row above, stop and raise it as a new-repo proposal.

Related: `fbx-hexagonal-service`, `fbx-contracts-and-events`, `fbx-monolith-extraction`, `fbx-change-governance`.
