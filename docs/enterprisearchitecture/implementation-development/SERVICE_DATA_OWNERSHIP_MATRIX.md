# Service Data Ownership Matrix

This matrix formalizes **service‑level data ownership** prior to extraction. Each service owns its database schema and exposes data **only** via API contracts or events. No cross‑service direct DB access is permitted.

## Ownership Rules
- **Single owner** per data set (schema/database).
- **Access** via REST/async events only.
- **No shared database tables** across services.

## Ownership Matrix

| Bounded Context Service | Owned Data Stores | Primary Aggregates | Access Policy |
| --- | --- | --- | --- |
| Open Finance Context Service | `open_finance_*` schemas (consent, AIS read models, idempotency, audit) | Consent, Account Read Models, Payment Intent | API + events only; no direct DB access from other contexts |
| Payment Context Service | `payment_*` schemas (payment transactions, idempotency) | Payment, Funds Reservation | API + events only |
| Loan Context Service | `loan_*` schemas (loan accounts, schedules, amortization) | LoanAccount, LoanSchedule | API + events only |
| Risk Context Service | `risk_*` schemas (risk rules, decision logs) | RiskAssessment, RiskDecision | API + events only |
| Customer Context Service | `customer_*` schemas (profile, KYC state, identifiers) | CustomerProfile, KycStatus | API + events only |
| Compliance Context Service | `compliance_*` schemas (audit, dispute evidence) | AuditRecord, LiabilityEvidence | API + events only |
| Core Banking Accounts Ledger Service (`acc`) | `db_acc_accounts_ledger_<env>` (schema `sc_acc_accounts_ledger`) | Account, LedgerPosting | API + events only |
| Islamic Finance Financing Service (`isf`) | `db_isf_financing_<env>` (schema `sc_isf_financing`) | FinancingContract | API + events only |
| Open Finance Insurance Data and Quotes Service (`of`) | `db_of_insurance_data_quotes_<env>` | MotorPolicy (read model), MotorInsuranceQuote | API + events only |
| Open Finance FX Quotes Service (`of`, wave 5) | `db_of_fx_quotes_<env>` | FxQuote, FxDeal | API + events only |
| Payment Scheme Gateways (`psg`, one service per rail family: `svc-psg-ae`, `svc-psg-tr`, `svc-psg-swift`, `svc-psg-cbdc`) | One database per gateway, named as in the manifest (`db_psg_ae_<env>`, `db_psg_tr_<env>`, `db_psg_swift_<env>`, `db_psg_cbdc_<env>`) | SchemeInstruction, SchemeReturn, CutOffCalendar (`psg-ae`, `psg-tr`, `psg-swift`); SchemeInstruction and SchemeReturn (`psg-cbdc`), with the DLT-side transfer kept inside the gateway | API + events only; the rail's protocol stays inside its own gateway |
| Liquidity Position Service (`liq`) | `db_liq_liquidity_position_<env>` (schema `sc_liq_liquidity_position`) | LiquidityPosition, Prefunding, NostroAccount | API + events only |
| Digital Currency Wallet Service (`dcw`) | `db_dcw_wallet_<env>` (schema `sc_dcw_wallet`), one instance per jurisdiction | Wallet, ConversionOrder, CbdcTransfer, HoldingLimitPolicy | API + events only; the central-bank platform is the system of record |
| Process Orchestration (`bpo`) | `db_bpo_event_bridge_<env>`: the transactional outbox and the processed-event record of `bpo-event-bridge` (ADR-019). Camunda holds process state and history, one cluster per jurisdiction (ADR-039) | Process instance (Camunda, not a domain aggregate); outbox and processed-event record (bridge) | Contracts only: `bpo-process-api` and `evt.bpo.process`; domain services never read Camunda. An exporter cannot replace the outbox or the processed-event record without its own ADR |
| Engagement Notifications Service (`ntf`) | `db_ntf_notifications_<env>` | NotificationRequest | API + events only. Contact details (phone, e-mail, push token) are read from `cus` at send time and are not stored in `ntf`; a retry copy would be a declared PII store per jurisdiction, with its own ADR. Channel preference stays in `cus` |
| Regulatory Reporting Service (`reg`) | `db_reg_reporting_<env>` | RegulatoryReport, ReportSubmission | API + events only; reads other contexts through events and evidence APIs |
| Engagement Rewards Service (`rwd`) | `db_rwd_engagement_rewards_<env>` | Campaign, RewardGrant | API + events only; money moves through `acc` journal entries and holds |

## Notes
- Shared libraries (`shared-kernel`, `common-domain`) must remain **code‑level only** and must not imply shared persistence.
- Cross‑context access must use explicit OpenAPI contracts and event topics.
- Legacy topic `regulatory.report`, named by the review and not checked in this repository: it moves to `evt.reg.report` in three steps. (1) During D5.7, `reg` publishes the same facts to both topics, with the same payload and an `eventType` header. (2) Each consumer of the legacy topic moves to `evt.reg.report`, recorded in its provider README's `consumed_events`. (3) The legacy topic is removed from the Kafka manifest only when no consumer is left. Owners: Regulatory Reporting, and the Event Platform Squad for the removal.

