---
name: fbx-orchestrate
description: "Start a FinTechBankX work round: the fbx-orchestrator agent plans it (which agent, at which pinned model and effort, in which order, under which economy rule), then this session dispatches each row. Use at the start of every round, or for any multi-step task, instead of choosing worker models by hand."
argument-hint: "[plan only] <work items or task>"
---

# fbx-orchestrate

Project sessions run with nested agents turned off (`CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH=1`), so the orchestrator plans and this session dispatches.

1. **Collect** this round's work items: the thread's open checklist, the coordinator's latest relay, and open review findings on the PRs this thread owns. Note each repo's path, branch, current head and last reviewed head.
2. **Plan.** Call the Agent tool once with `subagent_type: fbx-orchestrator` and no `model` or `effort` override. Give it the work items, the repos and branches this thread owns, and the last reviewed heads, and list any agent from its table missing from your Agent tool. If `$ARGUMENTS` starts with `plan only`, show the table and stop.
3. **Dispatch** the rows in the table's order. Rows in the same parallel group go in one message as several Agent calls. Pass each row's brief verbatim as the prompt. For pinned agents (role agents, `fbx-*`), pass no `model` or `effort`. For `general-purpose`, `Explore` or `Plan`, pass the row's `model` and `effort`. Dispatch conditional rows only when their condition is met.
4. **Check** each report against the row's "done when". A "passes" claim needs a command and exit code. Re-dispatch a row once with a sharper brief if it missed; otherwise carry the gap into the end-of-round message.
5. **Finish the round:**
   - Push each repo once, after its `fbx-runner` local-check row passed, to its open PR branch.
   - Put the owner's decisions on one decision card, with the default.
   - Send the coordinator one end-of-round message with every head, result and hand-off.
