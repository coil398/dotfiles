---
name: agy-opus-redteam
description: Antigravity の Claude Opus 5.5 に実装計画・設計方針・仮説の前提検証と反証を依頼する（読み取り専用）。
---

# Antigravity Opus 5.5 前提検証・反証

共有 agy runner で Claude Opus 5.5 を読み取り専用の反証担当として使い、実装計画・設計方針・検証仮説の盲点を洗い出す。

## 起動

共有原本 `~/.agents/skills/agy/SKILL.md` と `~/.agents/skills/agy/references/runner.md` に従い、`--model claude-opus-5-5-high --mode plan` を指定する。起動・待機は[runner-launch手順](~/.gemini/config/plugins/dotfiles/runner-launch.md)に従う。

起動前に `/usage` で `Claude and GPT models` の残量を確認する。枯渇している場合、またはrunner jobが枯渇で終了した場合は、同じPROMPTで `dotfiles:claude-acp` に切り替える。

## 渡す情報

- 変更対象または検証対象のファイルパス（絶対パス）
- 採用しようとしている方針・計画・仮説の要約
- 特に壊れると困る条件や制約

PROMPTには賛同や言い換えを求めず、次の 4 点だけを実コード・実データの根拠付きで返すよう指定する。

1. 前提の誤り: 計画が暗黙に仮定していて、実コードや利用者側と食い違う点
2. 破綻する条件: 境界値、競合、エラー経路、既存利用者への破壊的影響
3. 過剰設計・対症療法: 構造で解くべき箇所を迂回している点、不要な抽象や互換経路
4. 最小の別解: より安全または単純な代替案がある場合のみ、その具体的な差分

## 受入

親は指摘を実コードと照合し、妥当なものだけを計画へ反映してから実装へ進む。
