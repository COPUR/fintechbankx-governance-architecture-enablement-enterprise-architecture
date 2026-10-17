---
name: fbx-context-customer
description: "Customer (cus) context mode: only the customer profile, KYC status, credit limit and credit reservation rules, ports, events and contracts. Use when writing or reviewing code in fintechbankx-customer-profile-kyc-core or a com.bank.customer package, or the evt.cus.customer events."
---

# Customer context (`cus`)

Load this mode only while you work on customer profile and KYC. Other contexts' rules are in their own `fbx-context-*` skills.

## Where

- Repo: `COPUR/fintechbankx-customer-profile-kyc-core` (service id `svc-cus-profile-kyc`, wave 4). Layout A.
- Packages: `com.bank.customer.domain`, `.application`, `.infrastructure`; shared code in `com.bank.shared.kernel`.
- Data: `db_cus_profile_kyc_<env>`. Customer is the only owner of profile, KYC and credit data; other services ask through the API or read events.

## Model

- Aggregate `Customer` with `CreditProfile`; `InsufficientCreditException` is the domain exception; `CustomerCreditSaga` in the application layer.
- Credit limit, reserved and available credit are `Money`. A reservation is tracked by a reference.
- Known drift: `CustomerRepository` sits in the domain root, not under `port/out`.

## Events (ADR-019, contract `asyncapi/svc-cus-profile-kyc.yaml`)

- Publishes on `evt.cus.customer.v1`, key = customer id: `Customer.Customer.{Created, ContactUpdated, CreditLimitUpdated, CreditReserved, CreditReleased, CreditScoreUpdated, KycStatusChanged}.v1`.
- Consumes nothing, so it owns no DLQ. Consumers skip types they don't handle and commit the offset.
- Contact and identity data in events are minimal; never publish document numbers or raw KYC evidence.

## Contracts and rulings

- Release by reference: a tracked reference releases at most what it holds (422 `RELEASE_EXCEEDS_RESERVATION`); a reference that matches no reservation always gets 422 `RESERVATION_NOT_FOUND`. Only a reference-less release touches untracked credit.
- A staff release with `x-idempotency-key: <compensation key>:operator` (at most 128 characters) is supported.
- Payments refuses a payment before screening when the customer's KYC status is unknown, so `KycStatusChanged` and the KYC read API must stay accurate.
- Loan keeps `CREDIT_RESERVATION_SWEEP_ENABLED=false` until customer PR #13 is deployed.
- The customer KMS database key is restricted to the listed key users and admin roles (`database_key_user_role_arns`, `database_key_admin_role_arns`); the role ARNs are operator facts, never invented.

## Not this context

- Loan terms, schedules and repayments are lending's. Risk scoring and decisions are risk's; customer stores the credit score it is sent.

## Done means

Domain test red then green with concrete figures, ArchUnit green, `DatabaseMigrationIT` green against PostgreSQL (`REQUIRE_TEST_DB=true`), contract first when an API or event changes.
