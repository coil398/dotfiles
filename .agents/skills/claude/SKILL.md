---
name: claude
description: "Claude Codeへ熟考、相談、探索、独立レビュー、前提検証・反証、範囲を決めた実装を共有 runner（agy-run.py）で委譲する。"
---

# /claude：Claude Code への相談と実装委譲

`/claude <内容>` はClaudeへ相談・探索・実装などを依頼する入口です。親が範囲、最終判断、受入を持ち、担当の自己申告を受入結果へ変換しません。

## 用途別カタログ

用途、親が渡す内容、返却内容は[用途別カタログ](references/use-cases.md)を参照します。親は該当する節と必要な専門資料の実体絶対pathをPROMPTに含めます。

## 独立レビュー

[独立レビューの手順](references/use-cases.md#独立レビュー)に従い、共有 agy runner（`agy-run.py`）を `--provider claude --model opus --effort high --mode plan` で直接起動します。Google 枠の `agy --mode plan` は `git diff` などのコマンド実行を拒否するため、独立レビューでは `fable`・`haiku` と同様に Google 枠を使わず Claude Code ACP を直接使います。再レビューも同じ手順です。

## 起動経路

Google枠にない `fable` と `haiku`、および独立レビューの `opus` は常に `--provider claude` で起動します。独立レビュー以外の `opus` / `sonnet` の起動前に `AGY_CLI_DISABLE_AUTO_UPDATE=1 agy -p "/usage" --output-format json` を実行し、`command.data.groups[]` から `name` が `Claude and GPT models` のgroupを見つけ、その `3p-weekly` と `3p-5h` の `remaining_fraction` を確認します。このprint modeのslash commandは使用量を読み取るだけで、modelを呼びません。

- 両方が0より大きい場合はGoogle枠を使います。共有agy runnerを `--provider agy` で起動し、用途別カタログの `opus` / `sonnet` とeffortを `claude-opus-5-6-<effort>` / `claude-sonnet-5-6-<effort>` に読み替えます。effortは `low`、`medium`、`high` から選び、`xhigh` / `max` は `high` にします。effortはmodel IDに含め、`--effort` は付けません。
- どちらかの残量が0なら `--provider claude` で起動します。
- Google枠のjobが使用量の枯渇で終了した場合は、同じPROMPT、新しい `RUN_ID`、新しい `SESSION_FILE`（または指定なし）で `--provider claude` を起動します。枯渇判定に固定のエラー文字列を使いません。runnerはproviderを自動で切り替えません。
- Google枠の実装（`--provider agy --mode auto`）では対象 `CWD` がagyのtrusted workspaceであることを確認します。`permission_rejected` が出た場合はtrusted workspaceへの追加を利用者に確認します。

GoogleのClaude枠とClaude Code枠をまとめて事前確認する場合は `~/.agents/skills/delegation/scripts/quota-status.py check --providers google_claude,claude_code` を使います。Claude Code枠で上限に達した場合は同スクリプトの `record-exhausted --provider claude_code --message "<上限メッセージ>"`（または `--resets-at`）で記録し、リセット時刻まで再試行を見送ります。

入力・成果物・終了契約は[agy runner reference](../agy/references/runner.md)を正本として参照します。起動と待機の方法は各runtimeの入口が定めます。受入時はGoogle枠で `OBSERVED_MODEL` / `OBSERVED_THOUGHT_LEVEL` / `OBSERVED_MODE`、Claude Codeで `OBSERVED_MODEL` / `OBSERVED_EFFORT` / `OBSERVED_MODE` を要求値と照合します。background完了通知が利用できる場合は、通知を受け取る実行方法で起動し、待たずに別作業へ進みます。

## model と effort

用途ごとの唯一の配分表は[用途別カタログ](references/use-cases.md#モデルと推論量)です。runnerへ渡すmodel、effort、modeはその表から選びます。

## runner へ渡す入力

親は対象と版、目的、確認済み事実、許可・禁止範囲、PROMPT、CWD、配分表のmodel・effort・modeを確定します。runner固有の引数と保存条件は [agy runner reference](../agy/references/runner.md) に従います。

## runner の完走と証拠

開始済みjobはrunner referenceの終了契約に従い、`wait_status=completed`、`done.created=true`、`EXIT` とDONE markerの一致を確認します。summaryの `OBSERVED_MODEL`、`OBSERVED_EFFORT`、`OBSERVED_MODE` も要求値と照合します。詳細な成果物と未完了jobの扱いはrunner referenceを参照します。

## 相談の境界と結果

相談・前提検証・独立レビューは対象を編集せず、runnerを `--mode plan` で起動します。結果の返却形式と受入境界は用途別カタログに従います。相談結果は受入判定や実装完了の証拠ではありません。

探索は `--mode default` で起動し、対象を編集しません。

## 実装の境界と受入

実装は `--mode auto` で起動します。親が計画、所有範囲、受入条件を持ち、runner完了後に実status、diff、変更file、確認結果を照合します。commit、push、最終受入は親が行います。
