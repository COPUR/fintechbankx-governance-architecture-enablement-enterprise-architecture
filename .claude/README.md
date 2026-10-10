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
| [`fbx-orchestrate`](skills/fbx-orchestrate/SKILL.md) | Starting a work round through `fbx-orchestrator` |

## Role agents

| Agent | Role | Model | Effort | Preloads |
|---|---|---|---|---|
| [`domain-architect`](agents/domain-architect.md) | Business and domain architecture: contexts, aggregates, context maps, new-repo proposals | `claude-opus-5-5` | `high` | `fbx-domain-map`, `fbx-monolith-extraction` |
| [`application-architect`](agents/application-architect.md) | Implements and reviews hexagonal services | `claude-fable-5-1` | `high` | `fbx-hexagonal-service`, `fbx-evidence-and-recovery` |
| [`data-contracts-architect`](agents/data-contracts-architect.md) | Data ownership, schemas, OpenAPI/AsyncAPI, events, catalogs | `claude-opus-5-5` | `high` | `fbx-contracts-and-events`, `fbx-domain-map` |
| [`platform-architect`](agents/platform-architect.md) | Kafka, identity, mesh, observability, Terraform, CI templates, cell-based resilience | `claude-opus-5-5` | `high` | `fbx-change-governance`, `fbx-evidence-and-recovery` |
| [`security-compliance-architect`](agents/security-compliance-architect.md) | FAPI 2.0 / DPoP, consent, PII, PCI DSS, audit evidence (review only, no edit tools) | `claude-opus-5-5` | `xhigh` | `fbx-evidence-and-recovery`, `fbx-contracts-and-events` |
| [`migration-lead`](agents/migration-lead.md) | Wave and slice planning, runbooks, cross-repo sequencing, honest status | `claude-opus-5-5` | `medium` | `fbx-monolith-extraction`, `fbx-change-governance` |
| [`quality-engineer`](agents/quality-engineer.md) | Test strategy, red-then-green proof, ArchUnit, contract and money tests | `claude-opus-5-5` | `high` | `fbx-evidence-and-recovery`, `fbx-hexagonal-service` |

### Model and effort

Each agent pins a full model ID and an `effort` level in its frontmatter, so a review never silently runs on a smaller model or a lower effort than intended, and an alias cannot move an agent to a model whose effort defaults differ. The level follows the task the agent does:

| Effort | Agents | Why |
|---|---|---|
| `xhigh` | `security-compliance-architect` | Hunting for vulnerabilities and unbacked compliance claims in banking flows: a miss is expensive, the agent only reads, and its runs are few. `max` is not used because it tends to overthink and costs more without a measured gain here. |
| `high` | `application-architect`, `quality-engineer`, `data-contracts-architect`, `platform-architect`, `domain-architect` | Changes to existing code, contracts, schemas and infrastructure, and judgements where edge cases matter (breaking changes, money scale, red-before-green proof, context boundaries). |
| `medium` | `migration-lead` | Planning, sequencing, runbooks and status documents with a clear scope. On Opus 5.5, `medium` matches Opus 5 at `high`. |

`application-architect` runs on Fable (`claude-fable-5-1`) because it implements and reviews the services, the owner's standing choice; where Fable is not available to the account, set it to `claude-opus-5-5` and keep `effort: high`. The other agents run on Opus 5.5 (`claude-opus-5-5`). `low` is not used by any role agent: each one changes or judges banking code or contracts.

An invocation that passes its own `effort`, or the `CLAUDE_CODE_EFFORT_LEVEL` environment variable, overrides these levels; an invocation `model` overrides the pin. Use that only for a one-off, and change a pin or level here only on purpose and record why.

The skills, `fbx-orchestrate` included, carry no `model` or `effort` key on purpose. They are reference material that any session or agent loads, and a skill's `model` or `effort` switches the loading session for the rest of its turn, which would silently lower or raise the level of whoever loaded it.

## Task agents

Role agents carry architecture judgement. Most worker steps need none, so four task agents do them on the cheapest model that is good enough. Pick by the task, not by the repo:

| Agent | Task | Model | Effort |
|---|---|---|---|
| [`fbx-scout`](agents/fbx-scout.md) | Read-only search: where something lives, what changed between commits | `claude-haiku-5-5` | `medium` |
| [`fbx-scribe`](agents/fbx-scribe.md) | Mechanical file work whose content is already decided: memory files, copying run outputs, exact text edits | `claude-haiku-5-5` | `low` |
| [`fbx-runner`](agents/fbx-runner.md) | Run builds, tests, parity runs and CI gates, read CI logs, report exactly; triage failures of known cause | `claude-sonnet-5-5` | `medium` |
| [`fbx-investigator`](agents/fbx-investigator.md) | Root cause of an unexplained failure, flaky test, parity regression or cut-over evidence | `claude-opus-5-5` | `high` |

The usual chain is `fbx-runner` first, then `fbx-investigator` only for a failure the runner classes as unknown, then the role agent that owns the fix (`application-architect` for service code). Reviews go straight to the role agent. A session that calls a task agent does not pass its own `model` or `effort`, so the pins hold.

## Orchestrator

[`fbx-orchestrator`](agents/fbx-orchestrator.md) (`claude-sonnet-5-5`, `medium`) plans a round. It splits a thread's work items into sub-tasks and returns an assignment table: agent, pinned model and effort, order, parallel group, the economy rule that applies, a "done when" and a ready-to-send brief per row. The six economy rules are written into it. Project sessions run with `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1`, so subagents cannot start agents; the orchestrator therefore has no Agent tool, and the calling session dispatches the rows. The [`fbx-orchestrate`](skills/fbx-orchestrate/SKILL.md) skill does both steps: `/fbx-orchestrate <work items>`, or `/fbx-orchestrate plan only <work items>` for the table alone. It carries no `model` or `effort` key, so the calling session keeps its own.

## Where sessions load agents from

Claude Code reads these definitions from the `.claude/agents/` folders it watches from session start (in project sessions, the repository checkouts that exist then) and picks up new or changed files in those folders at the session's next turn. Folders created later, and user-level `~/.claude/agents`, were not picked up mid-session in a test on 2026-10-10. A session gets them when its local checkout of this repository has them: after they merge to `main` and the checkout is updated, or sooner by checking out this branch in that checkout. A service repo gets them only when `scripts/claude/install-claude-assets.sh --project <repo>` is re-run there. Without them, a caller can pass `model` per call, but no pinned `effort` applies.

Every agent keeps to the same boundaries: repository rules first, everything it produces is Proposed, and no external actions (push, PR, deploy, apply, repo or topic creation) without the user. No agent here has the Agent tool (nested agents are off in project sessions), so each one ends its report with hand-offs and the calling session dispatches. Delegate from the main session, for example "use the data-contracts-architect agent to design the loan-disbursed event".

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
