# agyの作業経路

親はNeonが全体の進行・計画・受入を担います。難しい判断は `deepthink` の手順に従い、既定でFableを `dotfiles:claude` の「熟考」用途から起動します。

ユーザーが特定のモデルを明示した場合は、既定や枯渇順にかかわらず、ユーザーがその役割に指定したモデルを使います。以下、GoogleのClaude枠とClaude Code枠を合わせて「Claudeの両枠」と呼びます。

委譲前の利用枠の確認には `python3 ~/.agents/skills/delegation/scripts/quota-status.py check` を使い、Google枠・Codex枠の残量とClaude Code枠のcooldown状態を確認します。Claude Code枠などで上限に達した場合は `python3 ~/.agents/skills/delegation/scripts/quota-status.py record-exhausted --provider <provider> --message "<上限メッセージ>"`（または `--resets-at`）でリセット時刻を記録し、それまではフォールバック先を選びます。

- Fable: `deepthink` の熟考担当。`dotfiles:claude` の「熟考」
- Astra: 幅広い設計相談・レビュー。`dotfiles:codex` の `architecture` / `review_wide`。Codex枠が尽きたらClaudeの両枠のどちらかが残っていればOpus、Claudeの両枠も尽きたらCarbon（`consult`）
- Opus: 相談・反証・独立レビュー。`dotfiles:claude` の「一般相談・第二意見」「前提検証・反証」「独立レビュー」。相談・反証はClaudeの両枠（GoogleのClaude枠を先に使い、枯渇時はClaude Code枠）を使い、両方尽きたらCodex枠がある場合はSol（`dotfiles:codex` の `expert`、設計・広範囲ならAstra `architecture`）、Codex枠も尽きたらCarbon（`consult`）。独立レビューはClaude Code枠（`--provider claude`）のみを使い、Claude Code枠が尽きたらCodex枠がある場合はSol（`review`、広範囲ならAstra `review_wide`）、Codex枠も尽きたらCarbon（`consult`）
- Carbon: 第二意見。Claudeの両枠とCodex枠がどちらも尽きたときは、共有 `agy` Skillの `consult` で相談・反証・独立レビュー・設計相談・熟考を担う最終フォールバック。探索はHaikuのClaude Code枠とLunaのCodex枠がどちらも尽きたときに `consult_light` を担う。`agy models` の一覧に `gemini-4-carbon-*` が無い環境では、`consult` に `gemini-4-hydrogen-high`、`consult_light` に `gemini-4-hydrogen-medium` を使う
- Lunaは手順まで決まった実装、Solは原因・設計の判断を伴う実装。`dotfiles:codex` の「範囲を決めた実装」（`worker` / `expert`）。
- Sonnetは目的・完了条件が決まり、既存パターン内で手順を任せる実装。`dotfiles:claude` の「範囲を決めた実装」。
- Claudeの実装はGoogleのClaude枠を先に使い、枯渇時はClaude Codeへ。Codex枠が尽きたらLunaの作業はSonnet、Solの作業はOpus。Claudeの両枠が尽きたらSonnetの作業はSol。Codex枠とClaudeの両枠が尽きたら共有 `agy` SkillでHelium high / autoを使い、Sol相当の難所はHelium xhigh / autoにします。
- Haikuは所在の探索・横断検索・ログの絞り込み。`dotfiles:claude` の「探索」。コードを読んで経路や仕組みを整理する調査はLuna。`dotfiles:codex` の「コード調査」。HaikuのClaude Code枠とLunaのCodex枠の片方が尽きたら残っている側を使い、どちらも尽きたら、独立した探索が必要な場合はCarbon（`consult_light`）、親の直接確認で足りる場合は親Neonが直接探索します。
- FableのClaude Code枠が尽きた場合は、枯渇による切り替えを明示してAstraを使い、Codex枠も尽きていればGoogleのClaude枠でOpus、Codex枠とGoogleのClaude枠も尽きていればCarbon（`consult`）を使います。代替担当には `deepthink` の役割referenceの実体絶対パスを渡し、同じ single / panel の入力で起動します。

親は受入差分・因果の根拠・所在が分かるファイルを直接読み、独立した調査を並列に渡して結果を統合できます。

作業を分けるときは、各単位を1つの関心事とし、他の単位と重ならないファイル範囲を割り当てます。担当者が単独で実行できる確認コマンドを定め、親の会話文脈がなくても依頼文だけで作業できる内容にします。親が完了条件を書けない単位はLuna・Sonnetに渡さず、先に調査を切り出すかSolに渡します。並列化は、書き込むファイル、共有契約、生成物、実装順序が競合しない場合に限ります。競合する作業は1人にまとめるか直列にします。前提違いが返ったら、担当者に範囲を広げさせず、親が計画を直します。計画の反証をOpusの「前提検証・反証」に依頼するときは、分割案（単位・担当・完了条件）も渡します。分割・引き継ぎは `~/.agents/skills/delegation/references/implementation-delegation.md` に従います。

実装を受け入れる前に、実装担当とは別の担当者による独立レビューを必ず行います。通常はOpusに `dotfiles:claude` の「独立レビュー」（Claude Code枠、`--provider claude`）を依頼します。Claude Code枠が尽きたらCodex枠がある場合はSol（設計・広範囲ならAstra）、Codex枠も尽きたらCarbon（`consult`）を使います。共有 `reviewer` の2体構成でOpusのClaude Code枠またはCodex枠の片方が尽きた場合は、モデル未指定の枠に限って欠けた側をCarbon（`consult`）で補い、明示されたモデルを起動できない場合は未完了として返します。OpusのClaude Code枠とCodex枠がどちらも尽きた場合はCarbon単独の独立評価として受け入れます。代替モデル・体数と理由を結果に記します。親が実行したテスト・確認の結果を依頼に含めます。大きい差分、またはsecurity・データ・並行処理に関わる高リスクの差分は、受け入れ前にAstraへ `dotfiles:codex` の `review_wide` による最終監査を原則1回依頼します。依頼では現実に成立する重大な実害に絞り、理論上の端のケースを完了阻害にしないよう明示します。Astraの指摘を修正した後はAstraによる再監査を反復せず、親が実差分とテストで確認して収束させます（大きな設計変更を伴う場合を除く）。Codex枠が尽きたらClaudeの両枠のどちらかが残っていればOpus、Claudeの両枠も尽きたらCarbon（`consult`）を使います。それ以外の差分にはAstraの最終監査を使いません。

独立レビュー・最終監査と修正の反復上限、2周目以降のスコープ限定、および既PASS評価者の再実行省略は `~/.agents/skills/delegation/references/implementation-delegation.md` の「再実装」に従います。

Solが同じ問題で2回失敗したら、同じ依頼を繰り返さず、親が失敗内容と原因の見立てを整理してAstraに `dotfiles:codex` の `architecture`（読み取りのみ）で相談します。Codex枠が尽きたらClaudeの両枠のどちらかが残っていればOpus、Claudeの両枠も尽きたらCarbon（`consult`）を使います。実装は引き継がせず、相談結果をもとに親が計画を直します。

runnerの起動・待機・受領は `~/.gemini/config/plugins/dotfiles/runner-launch.md` に従います。custom agent（`--agent`、`.agents/agents/*.md`、ACPの `_meta.antigravity.systemPrompt`）と `agy -p` によるagyの入れ子起動は使いません。通常運用では `swarm` を使わず、ユーザーが `/swarm` を起動したとき、または `dotfiles:gemini-swarm` を明示したときは `dotfiles:gemini-swarm`（`~/.gemini/config/plugins/dotfiles/skills/gemini-swarm/SKILL.md`）の手順に従い Gemini モデルのみで完結させます。終了を待つ通常コマンドを `run_command` でバックグラウンド化する場合（`IsDaemon: false`）は、`NotificationTimeoutSeconds` を必ず設定し、通知時点で進捗のない通常コマンドは打ち切るか代替手段へ切り替えて無期限待機を防ぎます。
