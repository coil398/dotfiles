---
name: agy-opus-consult
description: Antigravity の Claude Opus 5.5 に設計相談、第二意見、詰まった不具合の原因切り分けを依頼する（読み取り専用）。
---

# Antigravity Opus 5.5 相談

共有 agy runner で Claude Opus 5.5 を読み取り専用の相談担当として使う。設計判断の相談、第二意見、不具合の原因切り分けに使う。

## 起動

- 標準モデル: `claude-opus-5-5-high`
- 軽い相談: `claude-opus-5-5-medium`

共有原本 `~/.agents/skills/agy/SKILL.md` と `~/.agents/skills/agy/references/runner.md` に従い、`--model claude-opus-5-5-high --mode plan` を指定する。軽い相談は `--model claude-opus-5-5-medium` を使う。起動・待機は[runner-launch手順](~/.gemini/config/plugins/dotfiles/runner-launch.md)に従う。

起動前に `/usage` で `Claude and GPT models` の残量を確認する。枯渇している場合、またはrunner jobが枯渇で終了した場合は、同じPROMPTで `dotfiles:claude-acp` に切り替える。

## 渡す情報

- 問いと、答えで決めたい判断
- 対象リポジトリ、関連ファイルの絶対パス、必要に応じて対象版やエラーログの抜粋
- 親が確認済みの事実と制約
- 読み取り専用であること（ファイル編集や git 操作をしないこと）

## 返却契約

PROMPTには次の見出しで簡潔に返すよう指定する。

- `ANSWER`: 結論と推奨案
- `EVIDENCE`: 読んだファイルやログの `path:line` 根拠
- `RISKS`: 見落としやすい副作用や前提の弱点
- `NEXT_CHECKS`: 親が確認すべき最小の手順（情報不足で判断できない場合は `BLOCKED` と不足事項）

親は返却を実コードと照合して最終判断を行う。
