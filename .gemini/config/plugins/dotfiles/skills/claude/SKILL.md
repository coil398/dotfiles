---
name: claude
description: Claudeへ熟考、相談、探索、独立レビュー、前提検証・反証、または範囲を決めた実装を委譲する。
---

# Claude への委譲

共有原本 `~/.agents/skills/claude/SKILL.md` を先に読み、用途と依頼内容は[用途別カタログ](~/.agents/skills/claude/references/use-cases.md)で選びます。Antigravity固有の起動方法だけを本fileで定めます。

独立レビューは共有原本の手順で Claude Code CLI を直接起動し、その出力を確認します。以下はレビュー以外の用途に適用します。

## 起動

共有agy runner `~/.agents/skills/agy/scripts/agy-run.py` の引数を組み立て、[runner-launch手順](~/.gemini/config/plugins/dotfiles/runner-launch.md)に従って `run_command` で起動します。

## 完了通知

開始済みjobは `wait_status=completed`、`done.created=true`、`EXIT` とmarkerの一致を確認します。完了時は共有原本が指定する `OBSERVED_*` とrunner referenceの `warnings` を照合します。未完了時は継続的にpollせず、再開時に `DONE_FILE` を確認します。DONEがないjobのprocessはrunner referenceの終了契約に定めるhelperとworkerで確認し、processが残っていれば未終了として扱います。
