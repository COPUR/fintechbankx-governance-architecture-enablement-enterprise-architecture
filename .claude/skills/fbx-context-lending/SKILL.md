---
name: fbx-context-lending
description: "Lending (ln) context mode: only the loan-lifecycle rules, aggregates, ports, events and contracts. Use when writing or reviewing code in fintechbankx-lendingpayments-loan-lifecycle-core or a com.bank.loan package: loan origination, approval, disbursement, installments, amortization, repayment allocation, the loan saga or evt.ln.loan events."
---

# Lending context (`ln`)

Load this mode only while you work in the loan context. Payments, customer, risk and open-finance rules are in their own `fbx-context-*` skills; don't apply them here.

## Where

- Repo: `COPUR/fintechbankx-lendingpayments-loan-lifecycle-core` (service id `svc-ln-loan-lifecycle`, wave 3). Layout A (see `fbx-hexagonal-service`).
- Packages: `com.bank.loan.domain` (module `loan-domain`), `com.bank.loan.application`, `com.bank.loan.infrastructure`; shared code in `com.bank.shared.kernel`. `legacy/` is read-only.
- Data: `db_ln_loan_lifecycle_<env>`, schema `sc_ln_loan_lifecycle`. No other service reads it.

## Model

- Aggregate `Loan` (with `LoanInstallment`, `LoanStatus`, `LoanTerm`, `InterestRate`, `PaymentDistribution`, `PaymentResult`); `LoanEligibilityService` is the domain service.
- Money is `com.bank.shared.kernel.domain.Money`. A schedule sums exactly to principal plus interest; the last installment absorbs the rounding difference, and a test pins it. State currency, scale and `RoundingMode` in every calculation.
- Known drift: `com.bank.loan.domain.Customer` belongs to the customer context. Use a `CustomerId` or a local read model in new code; don't extend that class.
- Known drift: `LoanRepository` sits in the domain root, not under `port/out`. New out-ports go under `domain/port/out`.

## Events (ADR-019, contract `asyncapi/svc-ln-loan-lifecycle.yaml` in the asyncapi catalog)

- Publishes on `evt.ln.loan.v1`, key = loan id, headers `eventType`, `eventId`, `correlationId`: `Lending.Loan.Created.v1`, `Approved`, `Rejected`, `Disbursed`, `Cancelled`, `PaymentMade`, `FullyPaid` (all `.v1`). Money is a decimal string plus currency.
- Consumes `evt.pay.payment.v1`, only `Payments.Payment.LoanPaymentCompleted.v1`; it reads the `eventType` header before parsing, applies a payment to the schedule once per `eventId` (inbox), and skips other types.
- Dead letters go to `evt.ln.loan.dlq.v1` after retries at 1 s, 2 s and 4 s, or at once for a record that breaks its contract.
- A breaking change is a new `.v2` event type on the same topic, never an edit of a `.v1` payload.

## Contracts with other contexts

- Customer credit: loan reserves and releases credit through the customer API (an out-port adapter), never through customer tables. Customer answers 422 `RESERVATION_NOT_FOUND` or `RELEASE_EXCEEDS_RESERVATION`; a reserve that hits either code raises a non-retryable 422 in loan.
- Loan answers 409 `CREDIT_RESERVATION_HELD_FOR_OPERATOR` while a reservation waits for an operator.
- `CREDIT_RESERVATION_SWEEP_ENABLED` stays `false` until customer PR #13 is deployed.
- Origination spans customer, risk, loan, payments and compliance. It is an event-driven saga (`LoanProcessingSaga`), never a distributed transaction.

## Not this context

- Payment execution, screening and settlement are payments'. Credit limits and KYC are customer's. Risk decisions are risk's.
- Islamic-finance products (AmanahFi, murabaha) have no repository yet. Don't add Sharia checks to loan code; raise it as a new-repo decision (`fbx-domain-map` section 4).

## Done means

Domain test red then green with concrete figures, ArchUnit green, the AsyncAPI contract changed first when an event changes, and `./gradlew test` (or `gradle test`) quoted.
