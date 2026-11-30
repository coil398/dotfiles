---
name: claude
description: "Claude Code（Opus / Sonnet）へ ACP 経由で相談、独立レビュー、前提検証・反証、または範囲を決めた実装を委譲する。Claude を指名した相談・レビュー・実装と、Codex の使用量が尽きたときの実装の引き継ぎで使う。"
---

# /claude：Claude Code への相談と実装委譲

`/claude <内容>` は共有agy runnerを通じてClaude Codeへ相談または実装を依頼する入口です。親が範囲、最終判断、受入を持ち、担当の自己申告を受入結果へ変換しません。

## 用途別カタログ

用途、親が渡す内容、返却内容は[用途別カタログ](references/use-cases.md)を参照します。親は該当する節と必要な専門資料の実体絶対pathをPROMPTに含めます。

## 経路

共有agy runner `../agy/scripts/agy-run.py` に `--provider claude` を付けて起動します。入力・成果物・終了契約は[agy runner reference](../agy/references/runner.md)を正本として参照します。起動と待機の方法は各runtimeの入口が定めます。background完了通知が利用できる場合は、通知を受け取る実行方法で起動し、待たずに別作業へ進みます。

## model と effort

用途ごとの唯一の配分表は[用途別カタログ](references/use-cases.md#モデルと推論量)です。runnerへ渡すmodel、effort、modeはその表から選びます。

## runner へ渡す入力

親は対象と版、目的、確認済み事実、許可・禁止範囲、PROMPT、CWD、配分表のmodel・effort・modeを確定します。runner固有の引数と保存条件は [agy runner reference](../agy/references/runner.md) に従います。

## runner の完走と証拠

開始済みjobはrunner referenceの終了契約に従い、`wait_status=completed`、`done.created=true`、`EXIT` とDONE markerの一致を確認します。summaryの `OBSERVED_MODEL`、`OBSERVED_EFFORT`、`OBSERVED_MODE` も要求値と照合します。詳細な成果物と未完了jobの扱いはrunner referenceを参照します。

## 相談の境界と結果

相談・レビュー・前提検証は対象を編集せず、runnerを `--mode plan` で起動します。結果の返却形式と受入境界は用途別カタログに従います。相談結果は受入判定や実装完了の証拠ではありません。

## 実装の境界と受入

実装は `--mode auto` で起動します。親が計画、所有範囲、受入条件を持ち、runner完了後に実status、diff、変更file、確認結果を照合します。commit、push、最終受入は親が行います。
