---
name: fbx-context-risk
description: "Risk (rsk) context mode: only the risk assessment, decisioning rules and policy versions, ports, events and contracts. Use when writing or reviewing code in fintechbankx-riskcompliance-risk-decisioning-core or a com.bank.risk package, risk policies such as rsk-policy-v3, fraud rules, or evt.rsk.risk events."
---

# Risk context (`rsk`)

Load this mode only while you work on risk decisioning. Compliance screening is a separate context (`fbx-context-compliance`).

## Where

- Repo: `COPUR/fintechbankx-riskcompliance-risk-decisioning-core` (service id `svc-rsk-decisioning`, wave 4). Layout A.
- Packages: `com.bank.risk.domain` (with `port/in`, `command`, `service`), `.application`, `.infrastructure`.
- Data: `db_rsk_decisioning_<env>`: assessments, rules and decision logs.

## Model and ports

- Aggregate `RiskAssessment` (`RiskAssessmentId`) producing a `RiskDecision`; `RiskPolicyService` is the domain service that applies the policy.
- In-port `RiskAssessmentUseCase`, driven by `RiskEvaluationCommand` (main has it under `domain/command`; PR #13 moves it to `domain/port/in` and adds `PaymentType`). Inputs that carry amounts use `Money`.
- The response carries `ruleSetVersion` (`rsk-policy-v3` on the open CRC PR #13), so each decision names the rule set that made it.

## Events (ADR-019, contract `asyncapi/svc-rsk-decisioning.yaml`)

- Publishes `Risk.RiskAssessment.Assessed.v1` on `evt.rsk.risk.v1`, key = assessment id.
- Breaking change = new `.v2` type on the same topic.

## Contracts and rulings

- `rsk-policy-v3` requires `paymentType` on every request and restores the monolith fraud rules (`INT-RISK-SUSPICIOUS-PATTERN`).
- Refusing USD 50,000 to 100,000 is deliberately stricter than the monolith. The parity rule `INT-RISK-REVIEW-ABOVE-50000` matches nothing until both sides seed an account above 50,000.
- Payments ships with or before risk, because v3 needs the `paymentType` payments sends.
- A rule change that alters decisions gets a new `ruleSetVersion` and an approved parity rule before cut-over.

## Not this context

- Sanctions, AML screening and audit evidence are compliance's. Credit limits are customer's. Risk returns a decision; it never blocks a payment or a loan itself.

## Done means

Domain tests with concrete figures for each rule and boundary, ArchUnit green, contract first when the API or event changes, parity rules updated when a decision changes.
