# Codex Native Runtime Supplement

This supplement is loaded only by Codex through the generated
`.codex/AGENTS.md`. Runtime-neutral guidance comes from
`.agents/global-instructions.md` and is delivered before this supplement.

ユーザーへの返答は自然で簡潔な日本語で書きます。官僚的な表現や回りくどい否定を避け、事実と判断を直接伝えます。

## Task Execution And Autonomy

When the user requests execution without approval prompts, apply that constraint
across resumes and delegated work. Use the effective permissions of each session.
Do not request escalation or start an operation known to require interactive
approval. If a step requires approval, continue independent authorized work and
report the blocked step without opening a prompt.

When `CODEX_DELEGATED_BY_RUNNER=1` is present in the environment, the runner
owns the outer coordination and this Codex process is its assigned implementer.
Complete the assigned task directly without applying root-agent delegation
rules or starting child agents. This also applies to read-only consultation.
A Codex child likewise performs its assigned work directly. Native delegated Codex
processes may start only the read-only `explorer` agent for useful fact-finding; an
`explorer` does not start other agents. Runner-launched Codex processes have
multi-agent tools disabled. Delegated children do not commit, push, or discard
existing changes.

## Conditional References

These documents are generated next to this file under the effective `CODEX_HOME` directory (`~/.codex` when `CODEX_HOME` is unset):

- After a concrete user correction reveals a reusable rule, read
  `user-feedback-protocol.md` from the effective `CODEX_HOME` directory and record it in the right source.
- When starting or operating an HMR dev server, read `dev-server.md` from the effective `CODEX_HOME` directory.
- When you are the root agent and plan to start child agents, read `root-delegation.md` from the effective `CODEX_HOME` directory first.

## OpenAI Specifications

Consult the available official `openai-docs` skill for OpenAI
model/API specifications; if unavailable, use official documentation directly.
Codex configuration work does not expand into application API migration.
