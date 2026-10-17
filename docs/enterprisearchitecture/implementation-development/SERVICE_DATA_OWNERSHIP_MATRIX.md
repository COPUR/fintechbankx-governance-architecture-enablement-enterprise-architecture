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

## Notes
- Shared libraries (`shared-kernel`, `common-domain`) must remain **code‑level only** and must not imply shared persistence.
- Cross‑context access must use explicit OpenAPI contracts and event topics.

