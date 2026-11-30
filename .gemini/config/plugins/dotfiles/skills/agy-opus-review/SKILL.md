---
name: agy-opus-review
description: Antigravity の Claude Opus 5.5 に差分・コード・設計の独立レビューを依頼する（読み取り専用）。
---

# Antigravity Opus 5.5 独立レビュー

共有 agy runner で Claude Opus 5.5 を読み取り専用の独立レビュー担当として使う。実装担当と別系統のモデルで、欠陥・回帰・セキュリティ上の問題を確認する。

## 起動

共有原本 `~/.agents/skills/agy/SKILL.md` と `~/.agents/skills/agy/references/runner.md` に従い、`--model claude-opus-5-5-high --mode plan` を指定する。起動・待機は[runner-launch手順](~/.gemini/config/plugins/dotfiles/runner-launch.md)に従う。

起動前に `/usage` で `Claude and GPT models` の残量を確認する。枯渇している場合、またはrunner jobが枯渇で終了した場合は、同じPROMPTで `dotfiles:claude-acp` に切り替える。

## 独立性と参照資料

- 評価手順と合否契約は共有原本を使う。PROMPTに次の実体絶対パスを含め、担当自身が読むようにする。
  - `~/.agents/skills/code-review-guidance/SKILL.md`
  - `~/.agents/skills/code-review-guidance/references/result-contract.md`
- 実装者の会話履歴や、他の評価者の結論は渡さない。
- 編集・修正はさせず、指摘と根拠の返却だけを求める。

## 渡す情報

- 対象リポジトリ、比較範囲（base/head または対象ファイル・差分）
- 要件と受入条件
- 重点的に確認したい観点（例: correctness、security、regression、仕様準拠）
- 上記の共有レビュー資料の実体パス

## 受入

親は返却された `COVERAGE` / `VERDICT` と各指摘を実差分・仕様・テスト結果と照合し、採否を判断する。
