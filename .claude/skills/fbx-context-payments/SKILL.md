---
name: fbx-context-payments
description: "Payments (pay) context mode: only the payment initiation and settlement, recurring mandates, bulk files and request-to-pay rules, ports, events and contracts. Use when writing or reviewing code in the four fintechbankx-lendingpayments-payment-orchestration-* repos, a com.bank.payment package or com.enterprise.openfinance.{bulkpayments,recurringpayments,requesttopay}."
---

# Payments context (`pay`)

Load this mode only while you work on payments. Lending, customer, risk and consent rules are in their own `fbx-context-*` skills.

## Where

| Repo (`COPUR/...`) | Service id | Layout and package | Topic |
|---|---|---|---|
| `fintechbankx-lendingpayments-payment-orchestration-initiation-settlement` | `svc-pay-initiation-settlement` | A, `com.bank.payment` | `evt.pay.payment.v1` |
| `...-recurring-mandates` | `svc-pay-recurring-mandates` | B, `com.enterprise.openfinance.recurringpayments` | `evt.pay.mandate.v1` |
| `...-bulk-orchestration` | `svc-pay-bulk-orchestration` | B, `com.enterprise.openfinance.bulkpayments` | `evt.pay.bulk.v1` |
| `...-request-to-pay` | `svc-pay-request-to-pay` | B, `com.enterprise.openfinance.requesttopay` | `evt.pay.rtp.v1` |

Data: `db_pay_<capability>_<env>`, one store per repo.

## Model and ports

- Initiation-settlement: aggregate `Payment` (`PaymentStatus`, `PaymentType`, `AccountId`, `LoanId`); `PaymentRepository` in the domain root (drift: new out-ports go under `domain/port/out`).
- Mandates: `RecurringPaymentUseCase`; out-ports `VrpConsentPort`, `VrpPaymentPort`, `VrpIdempotencyPort`, `VrpLockPort`, `VrpCachePort`.
- Bulk: `BulkPaymentUseCase`; out-ports `BulkFilePort`, `BulkReportPort`, `BulkConsentPort`, `BulkIdempotencyPort`, `BulkCachePort`. Events go through a transactional outbox (`sc_pay_bulk_orchestration.outbox_event`).
- RtP: `PayRequestUseCase`; out-ports `PayRequestRepositoryPort`, `PayRequestNotificationPort`, `PayRequestCachePort`.
- Amounts are `Money`, never a bare `BigDecimal` or `double`.

## Events (ADR-019, contracts `asyncapi/svc-pay-*.yaml`)

- One topic per aggregate, key = aggregate id, headers `eventType`, `eventId`, `correlationId`, plus `x-fapi-interaction-id` and `traceparent` when present.
- Types: `Payments.Payment.{Created, ProcessingStarted, Completed, Failed, Cancelled, Refunded, LoanPaymentCreated, LoanPaymentCompleted, LoanPaymentFailed}.v1`; `Payments.Mandate.{Created, Revoked, PaymentAccepted}.v1`; `Payments.BulkFile.{Accepted, Completed, Rejected}.v1`; `Payments.PayRequest.{Created, Accepted, Rejected}.v1`.
- Bulk events carry ids, counts and amounts only. Payee IBANs and item lines are never published.
- Breaking change = new `.v2` type on the same topic.

## Contracts and rulings

- Payments reads the customer's KYC status and refuses before screening when it is unknown.
- Risk policy `rsk-policy-v3` requires `paymentType` on every assessment request.
- Bulk stores the consent expiry: a retry after expiry gets 403, and a retry of a Stopped file gets 403.
- RtP keeps its own payment consents; the TPP that created a pay request decides it.
- TPP-facing APIs (ADR-025): an unknown or foreign id in the path gets a fixed 404; an id in the body, a header or the query gets a uniform 403.
- Known drift: `open-finance-domain/.../DistributedConsentService.java` in mandates, bulk and RtP imports Spring and Lombok into the domain and duplicates consent logic owned by `openfinance-consent-auth-service`. The domain guard hook lets you edit it but blocks new framework code; move logic out rather than adding to it.

## Not this context

- Consent issuance and authorization are open finance's (`fbx-context-openfinance`). KYC and credit limits are customer's. Fraud and risk scoring are risk's; payments calls risk through a port.
- No Sharia or AmanahFi checks in payment code; that module has no repository yet.

## Done means

Domain test red then green, ArchUnit green, contract first when an API or event changes, the FAPI/DPoP guard and Redocly lint passing, local runs quoted.
