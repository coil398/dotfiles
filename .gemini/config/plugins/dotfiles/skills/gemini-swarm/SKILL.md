---
name: gemini-swarm
description: Use when Antigravity `/swarm` is started or a Gemini-only swarm workflow is explicitly requested. Gemini Neon coordinates, delegates exploration and implementation to Gemini Helium and design consultation and independent review to Gemini Carbon, and writes walkthrough.md.
---

# Gemini swarm workflow

## Scope

Use Antigravity's built-in `swarm` tool explicitly and complete the workflow with Gemini models only. Do not launch external CLIs such as Codex or Claude Code. Avoid adding workers for a single-file or small change that does not need them.

## Roles and models

Use `swarm{action: "add"}` with an explicit model. Check available model labels with `swarm{action: "models"}` first when needed.

| Role | Model | Workspace | Responsibility |
|---|---|---|---|
| Coordinator (parent/current conversation) | Gemini Neon (High) | main workspace | Drive work, plan, split non-overlapping files, integrate and kill share branches, accept results, write `walkthrough.md`. |
| Scout (exploration) | Gemini Helium (Medium); Gemini Helium (High) for broad or complex research | `workspace: "inherit"` | Read-only code, call path, and specification research with `path:line` evidence. |
| Consultant (design and assumptions) | Gemini Carbon (High); Gemini Carbon (Medium) for light checks | `workspace: "inherit"` | Read-only design gap, assumption challenge, and unresolved decision review. |
| Implementer | Gemini Helium (High); Gemini Helium (XHigh) for parallel work, complex state transitions, or difficult rework | Single worker: `workspace: "inherit"`; parallel: `workspace: "share"` | Implement the assigned independent scope and run specified checks. |
| Verifier (independent review) | Gemini Carbon (High) | `workspace: "inherit"` | Read-only (may run tests, must not edit). Compare request, plan, `Non-Goals`, `git diff <BASE_REV>`, and test results. Return `VERDICT: PASS | FAIL` with `path:line` evidence and checklist material for `walkthrough.md`. |

## Operating rules

Start a fresh worker for every work unit, rework round, and review. Clean up finished workers with `swarm{action: "kill"}`.

Before parallel shared-workspace implementation, record `BASE_REV=$(git rev-parse HEAD)`. Each Implementer creates a local branch (for example, `git checkout -b swarm/<worker>`), stages only assigned files, commits, and reports checks. Never use `git add -A`. The Coordinator verifies commit SHA and diff, merges on main with `git merge --no-edit <worker-branch>`, then kills the worker and deletes the branch with `git branch -D <worker-branch>`. Merge before kill because kill removes the share workspace and unmerged commits.

`@name` wakes that worker immediately. Address briefs and reports only to necessary members, such as `Report ONLY to @coordinator`; avoid unnecessary `@all` and unrelated mentions. The Coordinator owns final commits and pushes in the shared worktree.

## Workflow

1. **Research and plan (Neon, with Scout or Consultant as needed).** Confirm requirements and target code. Start Scout in parallel for broad research, collect its report, then kill it. Define independent work units with non-overlapping file ownership, `Non-Goals`, checks, and unresolved decisions. Ask Carbon for design challenge when assumptions or design are uncertain. Ask the user before implementation when a decision requires their judgment.
2. **Implement and integrate (Helium).** Record `BASE_REV`. Start an Implementer per work unit, using `workspace: "share"` for parallel work and `workspace: "inherit"` for a single worker. Brief it with purpose, owned files, prohibited scope, `Non-Goals`, completion criteria, and check commands. For share workers, merge, kill, then delete the branch in that order. Run full build and tests on main after integration.
3. **Independent review and rework (Carbon, Helium as needed).** Give a fresh Carbon High Verifier the original request, plan, `Non-Goals`, `git diff <BASE_REV>`, and parent check results, without implementer conversation history. On `VERDICT: FAIL`, use a fresh Implementer (Helium XHigh for difficult rework), retest, and get a fresh Verifier review. Limit rework and re-review to two rounds in principle. Kill the Verifier after `VERDICT: PASS`.
4. **Write walkthrough and report (Neon).** Compare verifier checklist material with the actual diff. Write `<appDataDir>/brain/<conversation-id>/walkthrough.md` outside the git worktree. Include implicit decisions and confirmation points, regression-prone changes with `path:line`, checks run and unverified boundaries, and a suggested reading order. In the final report, provide the walkthrough path and briefly note any decisions needing the user's judgment.
