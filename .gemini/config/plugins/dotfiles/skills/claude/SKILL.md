---
name: claude
description: Claude（Opus / Sonnet）へ相談、独立レビュー、前提検証・反証、または範囲を決めた実装を委譲する。AntigravityのClaude枠が残っていれば先に使い、尽きたらClaude CodeをACP経由で使う。Antigravityが親のときの相談・レビューと、Codexの使用量が尽きたときの実装に使う。
---

# Claude への委譲

共有原本 `~/.agents/skills/claude/SKILL.md` を先に読み、用途と依頼内容は[用途別カタログ](~/.agents/skills/claude/references/use-cases.md)で選びます。Antigravity固有の経路選択と起動方式だけを本fileで定めます。

## 経路の選択

起動前に `AGY_CLI_DISABLE_AUTO_UPDATE=1 agy -p "/usage" --output-format json` を実行し、`command.data.groups[]` の `name` が `Claude and GPT models` のgroupにある `3p-weekly` と `3p-5h` の `remaining_fraction` を確認します。

- 両方が0より大きい場合はGoogle枠を使います。共有agy runnerを `--provider agy` で起動し、共有用途別カタログの `opus` / `sonnet` とeffortを `claude-opus-5-5-<effort>` / `claude-sonnet-5-5-<effort>` に読み替えます。AntigravityのClaudeは `low`、`medium`、`high` のみです。`xhigh` / `max` は `high` に読み替え、modeはカタログどおりにします。effortはmodel IDに含め、`--effort` は指定しません。
- どちらかが0の場合は共有原本の経路を使い、`--provider claude` で起動します。
- Google枠のjobのsummaryまたはerrに使用量の枯渇が示された場合は、同じPROMPTを `--provider claude` で起動し直します。新しい `RUN_ID` と新しい `SESSION_FILE`（または指定なし）を使います。枯渇判定に固定のエラー文字列を使いません。

runnerはproviderを自動で切り替えません。Google枠の実装（`--provider agy --mode auto`）は対象 `CWD` がagyのtrusted workspaceである必要があります。summaryの `warnings` に `permission_rejected` が出て作業が進んでいない場合は、trusted workspaceへの追加をユーザーに確認します。

## 起動と完了

共有agy runner `~/.agents/skills/agy/scripts/agy-run.py` の引数を組み立て、[runner-launch手順](~/.gemini/config/plugins/dotfiles/runner-launch.md)に従って `run_command` で起動します。完了時は共有原本とrunner referenceに記載された条件を確認し、Google枠では `OBSERVED_MODEL` / `OBSERVED_THOUGHT_LEVEL` / `OBSERVED_MODE`、Claude Codeでは共有原本の `OBSERVED_MODEL` / `OBSERVED_EFFORT` / `OBSERVED_MODE` を照合します。
