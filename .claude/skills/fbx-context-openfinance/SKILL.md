---
name: fbx-context-openfinance
description: "Open finance (of) context mode: only the consent and authorization, account and transaction data, corporate data, payee verification, banking metadata, open products and ATM rules, ports, events and contracts. Use when writing or reviewing code in the seven fintechbankx-openfinance-* repos or a com.enterprise.openfinance.<capability> package outside the payment capabilities."
---

# Open finance context (`of`)

Load this mode only while you work on the open-finance services. Bulk, mandates and request-to-pay are payments (`fbx-context-payments`), even though their package root is also `com.enterprise.openfinance`.

## Where (all layout B, package `com.enterprise.openfinance.<capability>`)

| Repo (`COPUR/fintechbankx-openfinance-...`) | Capability package | In-port | Topic |
|---|---|---|---|
| `consent-auth-service` | `consentauthorization` | `ConsentManagementUseCase`, `PkceAuthorizationUseCase` | `evt.of.consent.v1` |
| `retail-data-personal-financial` | `personalfinancialdata` | `AccountInformationUseCase` | consumes consent; DLQ `evt.of.account.dlq.v1` |
| `corporate-data-business-financial` | `businessfinancialdata` | `CorporateTreasuryUseCase` | consumes consent; DLQ `evt.of.corporate.dlq.v1` |
| `payee-metadata-banking-metadata` | `bankingmetadata` | `MetadataUseCase` | consumes consent; DLQ `evt.of.metadata.dlq.v1` |
| `payee-metadata-payee-verification` | `payeeverification` | `VerifyPayeeUseCase` | `evt.of.payee.v1` |
| `open-data-products-catalog` | `openproducts` | `OpenProductsUseCase` | none |
| `open-data-atm-directory` | `atmdirectory` | `AtmDirectoryUseCase` | none |

Each repo has its own store (`db_of_<capability>_<env>`, Mongo or PostgreSQL). Read models are built from the consent events and the bank's APIs, never from another service's database.

## Events (ADR-019)

- Consent publishes `OpenFinance.Consent.{Created, Authorized, Revoked, Expired}.v1` on `evt.of.consent.v1`, key = consent id. Data services consume them; an unknown type is skipped, a missing header is counted, warned and committed, and a header/envelope mismatch for a handled type goes to the service's DLQ.
- Payee verification publishes `OpenFinance.PayeeVerification.VerificationCompleted.v1` on `evt.of.payee.v1`.
- Open finding: the retail, corporate and metadata read models are not yet fully rebuildable from events. Don't make it worse.

## Security and contract rules

- TPPs authenticate with FAPI 2.0 and DPoP-bound tokens only; one Keycloak client per service.
- ADR-025: an unknown or foreign id in the path gets a fixed 404; an id in the body, a header or the query gets a uniform 403. Responses never tell a TPP whether another customer's resource exists.
- Only the customer authorizes a consent. Consent expiry is capped at 90 days until the owner decides the 365-day card.
- Every data call checks consent scope, status and expiry through the service's consent out-port before reading data.
- Echo `x-fapi-interaction-id`; never put customer identifiers in Micrometer tags.

## Ports and drift

- Out-ports per data service: `*ConsentPort`, `*ReadPort`, `*CachePort` (for example `AisConsentPort`, `BalanceReadPort`, `AccountReadPort`, `TransactionReadPort`).
- Known drift: payee-verification keeps its ports under `application/port` instead of `domain/port`. New ports go under `domain/port`.
- Known drift: metadata's `GatewaySecurityTest` sits outside the test source set and never compiles.

## Not this context

- Payment execution, mandates, bulk files and RtP are payments'. Customer profile and KYC are customer's.

## Done means

Domain test red then green, JaCoCo line coverage at least 0.85, ArchUnit green where the repo has it, Redocly lint, oasdiff and the FAPI/DPoP guard passing, contract first when an API or event changes. Consent and TPP-facing changes also get a review from the security-compliance-architect agent.
