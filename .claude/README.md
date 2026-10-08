# Claude Code skills and agents for FinTechBankX

Project skills and role agents for the decomposition of `enterprise-loan-management-system` into DDD hexagonal services across the `COPUR/fintechbankx-*` repositories. They are grounded in this repository's strategy and naming documents and in what the service repositories actually contain, including the gaps.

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

## Role agents

| Agent | Role | Model | Preloads |
|---|---|---|---|
| [`domain-architect`](agents/domain-architect.md) | Business and domain architecture: contexts, aggregates, context maps, new-repo proposals | `opus` | `fbx-domain-map`, `fbx-monolith-extraction` |
| [`application-architect`](agents/application-architect.md) | Implements and reviews hexagonal services | `claude-fable-5-1` | `fbx-hexagonal-service`, `fbx-evidence-and-recovery` |
| [`data-contracts-architect`](agents/data-contracts-architect.md) | Data ownership, schemas, OpenAPI/AsyncAPI, events, catalogs | `opus` | `fbx-contracts-and-events`, `fbx-domain-map` |
| [`platform-architect`](agents/platform-architect.md) | Kafka, identity, mesh, observability, Terraform, CI templates, cell-based resilience | `opus` | `fbx-change-governance`, `fbx-evidence-and-recovery` |
| [`security-compliance-architect`](agents/security-compliance-architect.md) | FAPI 2.0 / DPoP, consent, PII, PCI DSS, audit evidence (review only, no edit tools) | `opus` | `fbx-evidence-and-recovery`, `fbx-contracts-and-events` |
| [`migration-lead`](agents/migration-lead.md) | Wave and slice planning, runbooks, cross-repo sequencing, honest status | `opus` | `fbx-monolith-extraction`, `fbx-change-governance` |
| [`quality-engineer`](agents/quality-engineer.md) | Test strategy, red-then-green proof, ArchUnit, contract and money tests | `opus` | `fbx-evidence-and-recovery`, `fbx-hexagonal-service` |

Models are pinned so a review never silently runs on a smaller model than the session that started it. `application-architect` runs on Fable (`claude-fable-5-1`); where Fable is not available to the account, set it to `opus` (Opus 5.5, `claude-opus-5-5`). The other role agents run on the `opus` alias. Change a pin only on purpose and record why here.

Every agent keeps to the same boundaries: repository rules first, everything it produces is Proposed, and no external actions (push, PR, deploy, apply, repo or topic creation) without the user. Agents cannot start other agents, so each one ends its report with hand-offs to the role that should pick up the next piece. Delegate from the main session, for example "use the data-contracts-architect agent to design the loan-disbursed event".

If the `book-skills` plugin is installed, each agent also names the book skills it may consult for depth. They are optional; the project skills stand on their own.

## Install into another repository

```bash
scripts/claude/install-claude-assets.sh --project <path-to-repo>   # writes <repo>/.claude/skills/fbx-* and .claude/agents/*
scripts/claude/install-claude-assets.sh --user                     # writes the user-level Claude directory instead
scripts/claude/install-claude-assets.sh --project <path-to-repo> --uninstall
```

The script copies files so the target repo can commit them, records what it wrote in `.claude/.fbx-assets`, upgrades those files when re-run, refuses to overwrite a same-named file it did not write (exit 3) unless `--force` is given, and supports `--dry-run`. Restart Claude Code after installing so new agents are picked up.

## Keeping them true

The skills cite real paths and also list known drift (missing Gradle wrappers, `.ci/allow-gradle-fail`, empty `settings.gradle`, the empty AsyncAPI catalog, legacy topic names, ADR number collisions). When a gap is fixed, update the skill in the same PR so agents stop working around it.
