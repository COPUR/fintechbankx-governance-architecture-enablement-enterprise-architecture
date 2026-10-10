---
name: fbx-orchestrate
description: "Start a FinTechBankX work round through the fbx-orchestrator agent, which assigns each sub-task to the right agent at its pinned model and effort and applies the economy rules (one push per repo per round, diff-only re-checks, parity per head set, cheap agents for mechanical work). Use at the start of every round, or for any multi-step task, instead of choosing worker models by hand."
argument-hint: "[plan only] <work items or task>"
---

# fbx-orchestrate

1. Collect this round's work items: the thread's open checklist, the coordinator's latest relay, and open review findings on the PRs this thread owns. Note each repo's branch, its current head and the last reviewed head.
2. Call the Agent tool once with `subagent_type: fbx-orchestrator` and no `model` or `effort` override. In the prompt, give the work items, the repos and branches this thread owns, the last reviewed heads, and `plan only` if `$ARGUMENTS` starts with it.
3. When it returns, act on its report:
   - **Ready to push**: push each listed repo once, to its open PR branch, with the commit summary given. Do not push a repo whose local checks did not pass.
   - **Decisions needed**: put them to the owner on one decision card, with the recommended default.
   - **Hand-offs**: one end-of-round message to the coordinator with all heads, results and hand-offs together.
4. Do not start other workers for the same items in parallel. If the orchestrator reports that an agent is missing, update this session's EA checkout (see `.claude/README.md`, "Where sessions load agents from") and call it again.
