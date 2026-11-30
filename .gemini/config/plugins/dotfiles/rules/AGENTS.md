# agyの作業経路

親はNeonが全体の進行・計画・受入を担います。難しい判断は `deepthink` の手順に従い、既定でFableを `dotfiles:claude` の「熟考」用途から起動します。

- Fable: `deepthink` の熟考担当。`dotfiles:claude` の「熟考」
- Astra: 幅広い設計相談・レビュー。`dotfiles:codex` の `architecture` / `review_wide`
- Opus: 相談・反証・独立レビュー。`dotfiles:claude` の「一般相談・第二意見」「前提検証・反証」「独立レビュー」
- Carbon: 第二意見。共有 `agy` Skill の「一般相談・第二意見」
- Luna / Sol: 実装。`dotfiles:codex` の「範囲を決めた実装」
- Sonnet: Codex枠が尽きた後の実装。`dotfiles:claude` の「範囲を決めた実装」
- Hydrogen: Codex枠とClaude枠が尽きた後の最後の実装。共有 `agy` Skill の「範囲を決めた実装」

独立レビューは実装担当と分けます。読み取り専用の探索は親が行います。runnerの起動・待機・受領は `~/.gemini/config/plugins/dotfiles/runner-launch.md` に従います。custom agent（`--agent`、`.agents/agents/*.md`、ACPの `_meta.antigravity.systemPrompt`）を使わず、`swarm` と `agy -p` によるagyの入れ子起動も使いません。
