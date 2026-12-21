---
name: gemini-swarm
description: Antigravity の `/swarm` 起動時、または Gemini モデルだけで完結する swarm ワークフローを明示されたときに使います。親の Gemini Neon が計画と統合を担い、Gemini Helium に探索と実装、Gemini Carbon に設計相談と独立レビューを委譲し、`walkthrough.md` の作成まで行います。
---

# Gemini swarm ワークフロー

## 適用範囲と基本方針

Antigravity 組み込みの `swarm` ツールを明示的に使い、Gemini モデルのみで完結させます。Codex や Claude Code などの外部 CLI は起動しません。単独ファイルや小規模な変更では、不要なワーカーを増やしません。独立レビューと最終監査は Carbon の Verifier で行い、外部 CLI のレビュー担当は使いません。

## 役割とモデル

`swarm{action: "add"}` ではモデルを明示して固定します。必要に応じて起動前に `swarm{action: "models"}` で環境の利用可能なモデル表記を確認します。一覧に Gemini Carbon が無い環境では、Consultant と Verifier に同じ推論量の Gemini Hydrogen を使い、代替したことを最終報告に書きます。親の会話が Gemini Neon でない場合は、その旨をユーザーに伝えてから進めます。

| 役割 | モデル | Workspace | 担当 |
|---|---|---|---|
| Coordinator（親、現在の会話） | Gemini Neon (High) | main workspace | 進行、計画、ファイル重複のない作業分割、`share` branch の統合と `kill`、最終受入、`walkthrough.md` の出力を担います。 |
| Scout（探索・調査） | Gemini Helium (Medium)。広範囲または複雑な調査は Gemini Helium (High) | `workspace: "inherit"` | 読み取り専用でコード、呼び出し経路、仕様を調べ、`path:line` の根拠を添えて報告します。 |
| Consultant（設計相談・前提確認） | Gemini Carbon (High)。軽い確認は Gemini Carbon (Medium) | `workspace: "inherit"` | 読み取り専用で設計の穴、前提への反証、未決定事項を返します。 |
| Implementer（実装・修正） | Gemini Helium (High)。並行処理（concurrency）、複雑な状態遷移、失敗後の再修正などの難所は Gemini Helium (XHigh) | 単独は `workspace: "inherit"`、並列は `workspace: "share"` | 割り当てられた独立範囲を実装し、指定コマンドで検証します。 |
| Verifier（独立レビュー・検証） | Gemini Carbon (High) | `workspace: "inherit"` | 読み取り専用です。テスト実行はできますが編集は禁止です。元の依頼、計画、`Non-Goals`、`git diff <BASE_REV>`、テスト結果を照合し、`VERDICT: PASS` / `FAIL` と `path:line` の根拠、`walkthrough.md` 用チェックリスト材料を返します。 |

## 運用規律

各作業単位、修正ラウンド、レビューごとに新しいワーカーを起動します。役目を終えたワーカーは `swarm{action: "kill"}` で片付けます。

並列の共有 workspace で実装する前に `BASE_REV=$(git rev-parse HEAD)` を記録します。各 Implementer はローカル branch（例: `git checkout -b swarm/<worker>`）を作り、担当ファイルだけを stage して commit し、検証結果を報告します。`git add -A` は使いません。Coordinator は commit SHA と diff を確認し、main 側で `git merge --no-edit <worker-branch>` を完了してからワーカーを kill し、その後 `git worktree prune` を実行し、`git branch -d <worker-branch>` で branch を削除します。kill は共有 workspace を削除するため、必ず先に merge します。

`@name` は対象ワーカーを即座に起こします。brief と報告の宛先は必要なメンバーに限定します（例: `Report ONLY to @coordinator`）。不要な `@all` や無関係なメンバーへのメンションは避けます。main workspace での最終 commit は Coordinator が行い、push の可否は各 project の指示に従います。

## 手順

1. 調査と計画（Neon、必要に応じて Scout / Consultant）: 要件と対象コードを確認します。広範な調査では Scout を並列起動し、結果を回収してから kill します。ファイル所有権が重複しない作業単位、`Non-Goals`（触らない範囲）、検証コマンド、未決定事項を整理します。設計や前提に迷いがあれば Carbon に反証を求めます。ユーザー判断が必要な分岐は実装前に確認します。
2. 実装と統合（Helium）: `BASE_REV` を記録します。作業単位ごとに Implementer を起動し、並列では `workspace: "share"`、単独では `workspace: "inherit"` を使います。brief に目的、所有ファイル、変更禁止範囲、`Non-Goals`、完了条件、検証コマンドを明記します。共有 workspace のワーカーは merge、kill、branch 削除の順に統合します。main 側で全体のビルドとテストを実行します。
3. 独立レビューと修正（Carbon、必要に応じて Helium）: Verifier に渡す前に `git status --porcelain` で未追跡の新規ファイルを確認し、`workspace: "inherit"` などで見つかった場合は対象ファイルだけ `git add -N <file>` で `git diff <BASE_REV>` に含めます。新しい Carbon High Verifier に元の依頼、計画、`Non-Goals`、`git diff <BASE_REV>`、親の検証結果を渡し、実装者の会話履歴は渡しません。`VERDICT: FAIL` の場合は新しい Implementer で修正し、難所では Helium XHigh を使います。再テスト後、新しい Verifier で再確認します。修正と再確認は原則2周までとします。`VERDICT: PASS` を得たら Verifier を kill します。
4. walkthrough の出力と最終報告（Neon）: Verifier のチェックリスト材料を実差分と照合します。git 作業ツリー外の `<appDataDir>/brain/<conversation-id>/walkthrough.md` に書き出します。「暗黙の決定事項と確認点」「回帰リスクのある変更箇所（`path:line`）」「実施した検証と未検証の境界」「推奨する閲覧順」を含めます。最終回答で `walkthrough.md` のパスを案内し、ユーザー判断が必要な事項を簡潔に伝えます。
