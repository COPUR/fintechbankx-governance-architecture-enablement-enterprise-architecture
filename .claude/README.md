# Claude Code skills and agents for FinTechBankX

Project skills, role agents and a domain guard hook for the decomposition of `enterprise-loan-management-system` into DDD hexagonal services across the `COPUR/fintechbankx-*` repositories. They are grounded in this repository's strategy and naming documents and in what the service repositories actually contain, including the gaps.

Claude Code loads them automatically in sessions opened in this repository. To use them in another repository, install them there (see below).

## Skills

| Skill | Use it when |
|---|---|
| [`fbx-domain-map`](skills/fbx-domain-map/SKILL.md) | Deciding which repo, context and squad own a capability, aggregate, endpoint or event; mapping actual repo names to canonical names; proposing a new repo |
| [`fbx-hexagonal-service`](skills/fbx-hexagonal-service/SKILL.md) | Building or reviewing a use case, aggregate, port, adapter or endpoint in a Java 23 / Spring Boot service |
| [`fbx-contracts-and-events`](skills/fbx-contracts-and-events/SKILL.md) | Changing an OpenAPI path, a domain event, a Kafka topic or consumer, or a catalog repo |
| [`fbx-monolith-extraction`](skills/fbx-monolith-extraction/SKILL.md) | Moving a slice out of the monolith, making a split repo build standalone, writing a RUNBOOK-EXTRACT runbook |
| [`fbx-change-governance`](skills/fbx-change-governance/SKILL.md) | Starting work in any fintechbankx repo: rules, ownership, required CI gates, publication guardrails, ADR triggers |
| [`fbx-evidence-and-recovery`](skills/fbx-evidence-and-recovery/SKILL.md) | Judging whether a claim is proven, reviewing tests, recovering from a wrong change or decision |

### Context modes

One skill per bounded context. Each holds only that context's repos, packages, aggregates, ports, events, contracts and known drift, so a session working in the loan context loads the loan rules and not the payment, consent or Islamic-finance ones. Claude loads the matching skill when the work names that context's repo or package; you can also call one directly, for example `/fbx-context-lending`.

| Skill | Context |
|---|---|
| [`fbx-context-lending`](skills/fbx-context-lending/SKILL.md) | `ln`: loan lifecycle, schedules, repayment allocation, `evt.ln.loan.v1` |
| [`fbx-context-payments`](skills/fbx-context-payments/SKILL.md) | `pay`: initiation and settlement, mandates, bulk files, request-to-pay |
| [`fbx-context-customer`](skills/fbx-context-customer/SKILL.md) | `cus`: profile, KYC status, credit limit and reservations |
| [`fbx-context-risk`](skills/fbx-context-risk/SKILL.md) | `rsk`: risk assessment and decision rules |
| [`fbx-context-compliance`](skills/fbx-context-compliance/SKILL.md) | `cmp`: screening, audit and liability evidence |
| [`fbx-context-openfinance`](skills/fbx-context-openfinance/SKILL.md) | `of`: consent, account and corporate data, payee, metadata, open data |

## Hooks

| Hook | Event | What it does |
|---|---|---|
| [`fbx_domain_guard.py`](hooks/README.md) | `PreToolUse` on `Write`, `Edit`, `MultiEdit` | Denies a change that adds Spring, JPA/Hibernate, Jackson, Kafka, Mongo or Lombok-logging imports or annotations to a domain package, and tells the model where the code belongs |

The hook is installed with the skills and agents but is off until the `hooks` block of [`hooks/settings.snippet.json`](hooks/settings.snippet.json) is merged into the repository's `.claude/settings.json`; see [`hooks/README.md`](hooks/README.md). The Money rule is an ArchUnit proposal, not a hook: [`MONEY_ARCHUNIT_RULE_PROPOSAL.md`](../docs/architecture/MONEY_ARCHUNIT_RULE_PROPOSAL.md).

## Role agents

| Agent | Role | Preloads |
|---|---|---|
| [`domain-architect`](agents/domain-architect.md) | Business and domain architecture: contexts, aggregates, context maps, new-repo proposals | `fbx-domain-map`, `fbx-monolith-extraction` |
| [`application-architect`](agents/application-architect.md) | Implements and reviews hexagonal services | `fbx-hexagonal-service`, `fbx-evidence-and-recovery` |
| [`data-contracts-architect`](agents/data-contracts-architect.md) | Data ownership, schemas, OpenAPI/AsyncAPI, events, catalogs | `fbx-contracts-and-events`, `fbx-domain-map` |
| [`platform-architect`](agents/platform-architect.md) | Kafka, identity, mesh, observability, Terraform, CI templates, cell-based resilience | `fbx-change-governance`, `fbx-evidence-and-recovery` |
| [`security-compliance-architect`](agents/security-compliance-architect.md) | FAPI 2.0 / DPoP, consent, PII, PCI DSS, audit evidence (review only, no edit tools) | `fbx-evidence-and-recovery`, `fbx-contracts-and-events` |
| [`migration-lead`](agents/migration-lead.md) | Wave and slice planning, runbooks, cross-repo sequencing, honest status | `fbx-monolith-extraction`, `fbx-change-governance` |
| [`quality-engineer`](agents/quality-engineer.md) | Test strategy, red-then-green proof, ArchUnit, contract and money tests | `fbx-evidence-and-recovery`, `fbx-hexagonal-service` |

Every agent keeps to the same boundaries: repository rules first, everything it produces is Proposed, and no external actions (push, PR, deploy, apply, repo or topic creation) without the user. Agents cannot start other agents, so each one ends its report with hand-offs to the role that should pick up the next piece. Delegate from the main session, for example "use the data-contracts-architect agent to design the loan-disbursed event".

If the `book-skills` plugin is installed, each agent also names the book skills it may consult for depth. They are optional; the project skills stand on their own.

## Install into another repository

```bash
scripts/claude/install-claude-assets.sh --project <path-to-repo>   # writes <repo>/.claude/skills/fbx-*, .claude/agents/* and .claude/hooks/*
scripts/claude/install-claude-assets.sh --user                     # writes the user-level Claude directory instead
scripts/claude/install-claude-assets.sh --project <path-to-repo> --uninstall
```

The script copies files so the target repo can commit them, records what it wrote in `.claude/.fbx-assets`, upgrades those files when re-run, refuses to overwrite a same-named file it did not write (exit 3) unless `--force` is given, and supports `--dry-run`. Restart Claude Code after installing so new agents are picked up.

## Keeping them true

The skills cite real paths and also list known drift (missing Gradle wrappers, `.ci/allow-gradle-fail`, empty `settings.gradle`, the empty AsyncAPI catalog, legacy topic names, ADR number collisions). When a gap is fixed, update the skill in the same PR so agents stop working around it.
