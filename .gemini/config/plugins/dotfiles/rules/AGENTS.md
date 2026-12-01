# agyの作業経路

親はNeonが全体の進行・計画・受入を担います。難しい判断は `deepthink` の手順に従い、既定でFableを `dotfiles:claude` の「熟考」用途から起動します。

- Fable: `deepthink` の熟考担当。`dotfiles:claude` の「熟考」
- Astra: 幅広い設計相談・レビュー。`dotfiles:codex` の `architecture` / `review_wide`
- Opus: 相談・反証・独立レビュー。`dotfiles:claude` の「一般相談・第二意見」「前提検証・反証」「独立レビュー」
- Carbon: 第二意見。共有 `agy` Skill の「一般相談・第二意見」
- Lunaは手順まで決まった実装、Solは原因・設計の判断を伴う実装。`dotfiles:codex` の「範囲を決めた実装」（`worker` / `expert`）。
- Sonnetは目的・完了条件が決まり、既存パターン内で手順を任せる実装。`dotfiles:claude` の「範囲を決めた実装」。
- Claudeの実装はGoogleのClaude枠を先に使い、枯渇時はClaude Codeへ。Codex枠が尽きたらLunaの作業はSonnet、Solの作業はOpus。Claudeの両枠が尽きたらSonnetの作業はSol。両経路が尽きたら共有 `agy` Skillの実装（Hydrogen high / auto）。
- Haikuは所在の探索・横断検索・ログの絞り込み。`dotfiles:claude` の「探索」。コードを読んで経路や仕組みを整理する調査はLuna。`dotfiles:codex` の「コード調査」。

親は受入差分・因果の根拠・所在が分かるファイルを直接読み、独立した調査を並列に渡して結果を統合できます。分割・引き継ぎは `~/.agents/skills/delegation/references/implementation-delegation.md` に従います。

独立レビューは実装担当と分けます。runnerの起動・待機・受領は `~/.gemini/config/plugins/dotfiles/runner-launch.md` に従います。custom agent（`--agent`、`.agents/agents/*.md`、ACPの `_meta.antigravity.systemPrompt`）を使わず、`swarm` と `agy -p` によるagyの入れ子起動も使いません。
