---
name: fbx-context-compliance
description: "Compliance (cmp) context mode: only the compliance screening, audit and liability evidence rules, ports, events and contracts. Use when writing or reviewing code in fintechbankx-riskcompliance-compliance-evidence-core or a com.bank.compliance package, screening decisions, audit records or evt.cmp.compliance events."
---

# Compliance context (`cmp`)

Load this mode only while you work on compliance screening and evidence. Risk scoring is a separate context (`fbx-context-risk`).

## Where

- Repo: `COPUR/fintechbankx-riskcompliance-compliance-evidence-core` (service id `svc-cmp-evidence`, wave 4). Layout A.
- Packages: `com.bank.compliance.domain` (with `port/in`, `command`, `service`), `.application`, `.infrastructure`.
- Data: `db_cmp_evidence_<env>`: screening results, audit records, liability and dispute evidence.

## Model and ports

- Aggregate `ComplianceResult` (`ComplianceResultId`) holding a `ComplianceDecision`; `ComplianceRuleService` is the domain service.
- In-port `ComplianceScreeningUseCase`, driven by `ComplianceScreeningCommand`.

## Events (ADR-019, contract `asyncapi/svc-cmp-evidence.yaml`)

- Publishes `Compliance.ComplianceScreening.Screened.v1` on `evt.cmp.compliance.v1`, key = screening id, plus `traceparent` when the request was traced.
- Breaking change = new `.v2` type on the same topic.

## Rules

- A compliance claim needs evidence: a test, a log record or a cited control. A banner or a doc that says "compliant" is not evidence (`fbx-evidence-and-recovery`).
- No PII beyond what the decision needs in events or logs; never log full account numbers or card PANs.
- Schema changes go through Flyway; on CRC PR #13 the service refuses to start while a migration is pending.

## Not this context

- Fraud and credit risk decisions are risk's. KYC status is customer's; compliance may read it, never own it.

## Done means

Domain test red then green, ArchUnit green, `DatabaseMigrationIT` green, contract first when an API or event changes. A security or compliance change also gets a review from the security-compliance-architect agent.
