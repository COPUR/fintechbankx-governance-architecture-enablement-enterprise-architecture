---
name: fbx-contracts-and-events
description: "Contract-first rules for FinTechBankX APIs and events: where OpenAPI specs live per service and in the openapi catalog, the CI checks they must pass (Redocly lint, oasdiff breaking-change, FAPI/DPoP guard), API path and operationId naming, Kafka topic, event type, consumer group and DLQ naming, event envelope, versioning and compatibility, and the outbox/idempotency pattern. Use when adding or changing an endpoint, a domain event, a topic, a consumer, or a schema, or when publishing a contract to the catalog repos."
---

# Contracts and events

Standard: `NAMING_CONVENTION_DDD_EDA_BUSINESS_CONTEXT.md` (enterprise-architecture, `.../transformation/workspace-ddd-eda-2026-03-13/`; copies in the asyncapi catalog and schema registry). Guardrails for open finance: `docs/open-finance-guardrails-standards-catalog.md` and `docs/requirement-traceability-matrix.md` in `fintechbankx-governance-api-contracts-asyncapi-catalog`.

## 1. Contract first, provider first

1. Change the spec in the **provider** repo, in the same PR as the code that implements it.
2. Run the gates locally (below). A breaking change needs a new major version, not an edit.
3. Copy the released spec into `fintechbankx-governance-api-contracts-openapi-catalog/openapi/` and regenerate `docs/API_CATALOGUE.md` in a separate catalog PR. The catalog mirrors providers; it is never edited first.
4. Only then change consumers.

## 2. OpenAPI

| Where | File |
|---|---|
| Layout-A cores | `api/openapi/<context>-context.yaml` (loan, payment, customer, risk, compliance) |
| Open-finance and payment-capability services | `api/openapi/<capability>-service.yaml`; consent-auth also has `src/main/resources/openapi/internal-jwt-lifecycle-service.yaml` |
| Catalog | `fintechbankx-governance-api-contracts-openapi-catalog/openapi/*.yaml` |

Specs are OpenAPI 3.0.3. Naming:
- Path `/api/<bounded-context>/v<major>/<plural-resource>` (for example `/api/open-finance/v1/consents`).
- `operationId` is `<verb><AggregateOrCapability>`: `createConsent`, `verifyPayee`, `listCorporateAccounts`.
- Request and response bodies are named schemas. Never a free-form object; `Map<String,Object>` controllers fail CI.
- Mutating endpoints take an idempotency key header (the existing specs use `x-idempotency-key`; `IdempotencyKey` is in the shared kernel) and return the same result on replay.

Gates (all in `ci/test`):

```bash
npx -y @redocly/cli@1.27.1 lint api/openapi/*.yaml
bash scripts/ci/oasdiff-breaking.sh     # oasdiff 1.12.1 vs origin/main; fails on breaking changes
bash scripts/ci/fapi-dpop-guard.sh      # each spec mentions x-fapi-interaction-id and DPoP
```

The FAPI/DPoP guard exempts only `open-products-service.yaml` and `atm-directory-service.yaml`, which must declare `security: []` because they are public, and `internal-jwt-lifecycle-service.yaml`. Every other spec carries `Authorization`, `DPoP` and `x-fapi-interaction-id` parameters.

## 3. Events

| Element | Format | Example |
|---|---|---|
| Topic (one per aggregate, ADR-019) | `evt.<ctx>.<aggregate>.v<major>`, where `evt.<ctx>.<aggregate>` is the producing service's namespace and `<aggregate>` its short name, not the class name | `evt.ln.loan.v1`; `Risk.RiskAssessment.*` on `evt.rsk.risk.v1`, `Payments.PayRequest.*` on `evt.pay.rtp.v1`, `Payments.BulkFile.*` on `evt.pay.bulk.v1` |
| Event type (`eventType` header and payload) | `<Context>.<Aggregate>.<PastTenseEvent>.v<major>` | `Lending.Loan.Disbursed.v1` on `evt.ln.loan.v1` |
| Consumer group | `cg.<service-id>.<purpose>.v<major>` | `cg.svc-cmp-evidence.payment-compliance-check.v1` |
| Dead-letter topic (consumer-owned: the consumer's own namespace, ADR-019) | `evt.<ctx>.<aggregate>.dlq.v<major>` | `evt.ln.loan.dlq.v1` for a loan consumer failing on a payment event |

Context codes: `of`, `ln`, `pay`, `cus`, `rsk`, `cmp`, `idn`, `msh`, `evt`, `obs`, `dly`, `iac`, `ctr`, `gov`. Each service's namespace is fixed in `repository-bootstrap-manifest.csv` (for example `evt.ln.loan`, `evt.pay.mandate`, `evt.cus.customer`); a service publishes only under its own namespace.

Envelope (every event): `eventId` (UUID), `eventType`, `occurredAt` (UTC ISO-8601), `aggregateId`, `aggregateVersion`, `correlationId` / `x-fapi-interaction-id`, `causationId`, `producer` (service id), then the `data` payload. Keys are the aggregate id so one aggregate's events stay ordered in one partition of its aggregate topic. Headers `eventType`, `eventId` and `correlationId` repeat the envelope; consumers route on `eventType` and skip types they do not handle. A breaking change to one event is a new event major on the same topic (dual-publish both majors); the topic major changes only with key, partitions or cleanup policy. Payloads carry ids and facts, not PII snapshots; mask or omit personal data.

Compatibility (ADR-019 s5): adding an optional field, or a new event type on an aggregate topic, is non-breaking. Removing or renaming a field, changing a type or changing semantics is a new **event** major on the **same** topic: publish both `...Disbursed.v1` and `...Disbursed.v2` (same key, in that order) until every consumer of v1 has moved, then stop v1 with an announced end date. The **topic** major (`evt.ln.loan.v2`) changes only when the record key, partition count or cleanup policy changes, with dual-publish to both topics. Consumers are found from their `receive` operations in the AsyncAPI catalog and `consumes` in `catalog/index.json`.

Reliability:
- Publish through a **transactional outbox** written in the same transaction as the aggregate; a relay publishes to Kafka. Never publish to Kafka inside the DB transaction and never "save then publish" without an outbox. The relay writes the aggregate topic with the `eventType` header and reports `outbox.oldest.pending.age.seconds`, plus `outbox.parked.events` and `outbox.parked.rows` for parked records (Kafka repo `docs/guides/SERVICE_CLIENT_CONFIGURATION.md`). The monorepo's consent service has a reference (`services/openfinance-consent-authorization-service/.../infrastructure/persistence/ConsentOutboxJpaEntity.java`); the split consent repo does not carry it yet.
- Consumers are idempotent (store processed `eventId`s) and send poison messages to the DLQ in their **own** namespace after bounded retries, with the `dlq-*` headers naming the source topic and group.
- Cross-context workflows (loan origination, disbursement, repayment) are sagas with compensating events, per ADR-003 (saga pattern) in the monorepo.

## 4. Gaps in the catalogs today (treat as work, not as the standard)

- `fintechbankx-governance-api-contracts-asyncapi-catalog` has no AsyncAPI files yet. New event contracts go in `asyncapi/<service-id>.yaml` (AsyncAPI 2.6 or 3.0) so the existing `ci/test` step `npx -y @asyncapi/cli@2.13.0 validate asyncapi/*.yaml` picks them up.
- `fintechbankx-governance-api-contracts-schema-registry` holds SQL (`database/*.sql`), not event schemas.
- `fintechbankx-platform-event-streaming-kafka/scripts/kafka/create-topics.sh` on `main` still creates legacy dotted topics (`customer.created`, `loan.application.approved`, replication factor 1); Kafka PR #12 replaces them with the per-aggregate topics. Until it merges, provision only aggregate topics and never per-event ones.
- The `open-finance-context.yaml` in the catalog has no paths.

## Checklist

- [ ] provider spec changed with the code; catalog follows in its own PR
- [ ] Redocly, oasdiff and FAPI/DPoP guards pass locally
- [ ] names follow the standard and the service's namespace
- [ ] breaking change → new major version and migration plan
- [ ] outbox, idempotent consumer, DLQ
- [ ] README `published_events` / `consumed_events` updated

Related: `fbx-domain-map`, `fbx-hexagonal-service`, `fbx-change-governance`.
