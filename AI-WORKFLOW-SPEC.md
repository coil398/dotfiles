# AI Workflow Architecture Spec

dotfilesのAgent / Skill運用の正本。スキルがどこに置かれてどう読み込まれるか、親エージェントが子（サブエージェント）をどう起動し、model / effortがどこで決まるか、生成・配布・hookがどう動くかをまとめる。対象runtimeはClaude Code、Codex、Cursor、OpenCode、Grok、Antigravity、Devin、DeepSeek Harness。

全project共通の作業方針・回答書式は[共通指示](.agents/global-instructions.md)を唯一の原本とし、dotfiles固有の保守指示は[project指示](AGENTS.md)に置く。runtimeごとの起動方式・model / effort・権限・待機方法はnative側に残す。個々のSkill本文やモデル表はここに再掲せず、実行時に読む原本を案内する。

## 常時指示の原本と配布

homeの`~/.agents/`にある個人管理symlinkは維持し、このrepositoryの`.agents`を指す管理symlinkだけ実directoryへ移行する。既存の実体`skills/` directoryにはsourceと同名の共有packageだけを実体copyで更新し、profile固有の他skillは保持する。repository内に`.agents/AGENTS.md`を作らず、projectの自動検出に共通本文が誤って混ざらないようにする。WSLからWindows Claude Codeへ配布するときは、`%USERPROFILE%\.agents\skills\`に共通指示が直接参照する12 package（`delegation`、`pir2`、`reviewer`、`code-review-guidance`、`instruction-refactor`、`ai-ltm`、`field-notes`、`research`、`codex`、`deepthink`、`logging`、`agy`）を実体copyする。同名packageの内容が異なる場合は既存をbackupして置き換え、同一ならそのまま維持する。profile固有の他skillは保持し、Windows側の独立cloneは変更しない。Windowsの`%USERPROFILE%\.claude\`にはClaude global entryとともに`dev-server.md`、`subagent-permissions.md`、`user-feedback-protocol.md`、`.claude/agents/explorer.md`、`codex`・`agy` native wrapperも配布する。Windows Cursorには`%USERPROFILE%\.cursor\rules\`の2 ruleに加え、`.cursor/agents/explorer.md`と`codex` wrapperを配布する。Windows側のClaudeにはspawn depthの環境変数は届かない。共通指示だけを配布するときは`bash etc/link.sh --global-instructions-only`を使う。

通常の`link.sh`と`--ai-runtimes-only`は、WSLではWindows Claudeのglobal `CLAUDE.md`・共通`AGENTS.md`・上記12 skill packageと補足文書・native wrapperを配布し、Windows Cursorの2 rule・explorer agent・`codex` wrapperも配布する。`--ai-runtimes-only`はWSL側のClaude native設定やskill treeを配布せず、OpenCodeのsyncも行わないため、全runtimeの配布完了とは扱わない。

| runtime | 共通本文の読込・配置 | runtime固有の差分 |
|---|---|---|
| Claude Code | `.claude/CLAUDE.md`から`@~/.agents/AGENTS.md`をimport。`.claude/agents/*.md`は`~/.claude/agents/`へファイル単位で配備し、WSLではWindows profileにも実体copy | Agent起動、model / effort、Teams、Codex連携は`.claude/CLAUDE.md` |
| Codex | `etc/sync-codex.sh`が共通原本の後ろにnative supplementを連結し、`.codex/AGENTS.md`を生成。`etc/link-codex-runtime.sh`は有効な`CODEX_HOME`（未設定時は`~/.codex`）へ管理対象の生成ファイル（`config.toml`・`AGENTS.md`・参照文書）と`.codex/root-delegation.md`、`CODEX_AGENT_FILE_ALLOWLIST`に列挙したagent定義（現在は`.codex/agents/explorer.toml`）を個別に配備し、既存のagent directoryと個人agentを保持 | `.codex/codex-native-supplement.md`、`.codex/root-delegation.md`、`.codex/config.base.toml` |
| Cursor | `etc/sync-cursor.sh`が共通本文を`.cursor/rules/shared-agents.mdc`へ全文展開。`link.sh`が`shared-agents.mdc`と`skill-procedure.mdc`をWSLの`~/.cursor/rules/`とWindowsの`%USERPROFILE%\.cursor\rules\`へ配備し、Windows側には通常fileとしてcopy | `.cursor/rules/skill-procedure.mdc`。両ruleは`alwaysApply: true`。`~/.cursor/AGENTS.md`は使わない |
| OpenCode | `etc/sync-opencode.sh`が共通本文と補足を、有効な`OPENCODE_CONFIG_DIR`、`XDG_CONFIG_HOME/opencode`、`$HOME/.config/opencode/`の優先順で選ぶdirectoryの`AGENTS.md`へ生成 | generator内のOpenCode補足とOpenCode標準tool |
| Antigravity | `etc/sync-antigravity.sh`が共通本文を`.gemini/GEMINI.md`へ全文展開し、`link.sh`が`~/.gemini/GEMINI.md`へ配備 | dotfiles pluginの`rules/AGENTS.md` |
| Grok | `.grok/rules/runtime.md`が`~/.agents/AGENTS.md`を明示的に読む | `.grok/rules/runtime.md` |
| Devin | `link.sh`が`~/.config/devin/AGENTS.md`（Windowsでは`%APPDATA%\devin\AGENTS.md`）を共通原本へ接続し、Unix系では`~/.config/devin/skills/`を`${XDG_DATA_HOME:-$HOME/.local/share}/dotfiles/devin-skills/`へsymlinkして非公開Skillを`private-*`名で実体配備。Windowsでは`%APPDATA%\devin\skills`へ実体配備 | `etc/sync-devin.sh`とDevinのnative設定 |
| DeepSeek Harness | `link.sh`は`$DSH_HOME/AGENTS.md`（未設定時は`~/.dsh/AGENTS.md`）と既定共有agents rootの`~/.agents/AGENTS.md`を共通原本へ接続する。公式instruction loaderはこの順で両方をユーザーglobal候補として読み、同一グループ内でtrim後の内容が同じ場合は一度だけ適用する。`DSH_AGENTS_HOME`を別pathに設定した場合、`link.sh`の配備先とは別に実効rootを確認する。project instruction chainは別に読み込む | DeepSeek Harnessのnative設定と有効なagent preset |

## 責任と読者

| 要素 | 責任 | 置き場所 |
|---|---|---|
| 全project共通の作業方針・回答書式 | 全runtimeで共有する唯一の指示本文 | `.agents/global-instructions.md` |
| dotfiles project指示 | このrepositoryの保守・生成・配布に限定した指示 | `AGENTS.md` |
| 親の進行用Skill | 対象・範囲・完了条件、担当の選択と配分、結果統合、最終判断 | `.agents/skills/<name>/SKILL.md`。runtime固有の進行はnative入口 |
| 実行者用Skill / reference | 割り当てられた仕事の専門手順、評価基準、返却内容 | Skillの`references/`、または独立して再利用する実行者Skill |
| 今回のタスク指示 | 対象と版、目的、確定事実、所有範囲、制約、重点、完了条件、資料の実体パス | 親から各担当へ渡す入力 |
| runtime設定・入口 | 起動API、model・推論量、権限、ツール、発見 | runtimeのconfig、native supplement、短い入口 |
| scripts / CI | 決まった変換、ビルド、検証、生成・配布 | `etc/`、またはSkillの`scripts/`・`tests/` |
| 運用文書 | 設計、原本の所在、保守方法、例外 | 本文書。READMEは入口 |

親がSkillを切り替えても新しい司令塔を起動するわけではない。同じ親が、その段階の手順を読む。委譲された担当は受けた作業を自分で行い、最上位の親向けの委譲規則を適用しない。短い単発作業や親だけで完結する対話に、不要なSkillや親子分割を加えない。

### 誰が何を読むか

| 場面 | 親 | 実行者 |
|---|---|---|
| 親が委任する | 進行手順、担当選択、入出力、結果契約、runtime方針を読む。専門本文を委任のためだけに先読みしない | 渡された専門Skill・referenceを自分で読む |
| 親が直接実行する | 実行者として該当する専門手順を読む | 親自身 |
| 親が結果を統合する | 返却と根拠を照合し、判定の対立や不足を確かめるのに必要な専門部分を読む | 根拠、確認範囲、未確認を返す |

親はロードしたSkillの実体から子が読める原本パスを解決して渡す。対象repoのcwdに個人Skillがあること、親の読込状態が子へ継承されること、同名Skillの自動選択には依存しない。常時の規則は[delegation](.agents/skills/delegation/SKILL.md)に従う。

通常の実行者へ親用の配分Skillを渡して工程を再起動させない。readerの結果は親へ返し、保存は親または許可済みwriterが行う。ビルドやテストの生成物も書き込みとして扱う。文章上の変更禁止、runtimeによるアクセス拒否、外部ツールの権限は別の事実である。

## 原本と参照関係

| 内容 | 正本 |
|---|---|
| 共通の作業・権限・委任境界 | [共通指示](.agents/global-instructions.md) |
| dotfiles固有の保守・配布 | [project指示](AGENTS.md) |
| 通常計画から専門検討・実装条件への統合 | [PIR²の専門検討から実装条件へ](.agents/skills/pir2/SKILL.md#専門検討から実装条件へ) |
| 事前検討の実行者手順と専門基準の再利用 | [pre-implementation.md](.agents/skills/code-review-guidance/references/pre-implementation.md) |
| 実装条件・前提不成立・修正方針の受け渡し | [implementation-delegation.md](.agents/skills/delegation/references/implementation-delegation.md) |
| 利用枠の事前確認とcooldown記録 | [quota-status.py](.agents/skills/delegation/scripts/quota-status.py) |
| レビュー対象・観点の解釈、配分、独立性、統合 | [reviewer](.agents/skills/reviewer/SKILL.md) |
| 指摘の採否・相反する案の裁定 | [finding-reconciliation.md](.agents/skills/reviewer/references/finding-reconciliation.md) |
| 実際の評価と観点別の専門基準 | [code-review-guidance](.agents/skills/code-review-guidance/SKILL.md)とそのreference |
| COVERAGE / VERDICT、重大度、未完了・集約の意味 | [result-contract.md](.agents/skills/code-review-guidance/references/result-contract.md) |
| テスト選択・実行 | [tester](.agents/skills/tester/SKILL.md)と[test-procedure.md](.agents/skills/tester/references/test-procedure.md) |
| 調査・分析・仮説 | [research](.agents/skills/research/SKILL.md)の担当reference |
| 振り返り | [retro](.agents/skills/retro/SKILL.md)の通常・meta reference |
| Codex app-serverへの相談・実装委譲 | [codex](.agents/skills/codex/SKILL.md)と[runner.md](.agents/skills/codex/references/runner.md) |
| agy ACPへの相談・実装委譲 | [agy](.agents/skills/agy/SKILL.md)と[runner.md](.agents/skills/agy/references/runner.md) |
| Google Colab VMでの計算実行 | [colab](.agents/skills/colab/SKILL.md)と[runner.md](.agents/skills/colab/references/runner.md) |
| Codex依頼の用途、入力、実行内容、返却、専門資料 | [用途別カタログ](.agents/skills/codex/references/use-cases.md)。親は該当節と専門資料の実体絶対pathをPROMPTへ渡し、runner経由のCodex自身が読む |
| PIR²の長期再開と実験 | [handoff.md](.agents/skills/pir2/references/handoff.md)、[experimental.md](.agents/skills/pir2/references/experimental.md) |
| Claudeのモデル使い分け | `.claude/CLAUDE.md`の「Claude Agent運用」 |
| Codex通常設定 | [.codex/config.base.toml](.codex/config.base.toml) |
| Codexの起動・モデル選択・委譲の受け渡し | [.codex/codex-native-supplement.md](.codex/codex-native-supplement.md)と[.codex/root-delegation.md](.codex/root-delegation.md) |
| Cursor Taskのモデル・実行方針 | [skill-procedure.mdc](.cursor/rules/skill-procedure.mdc) |
| 熟考（deepthink）の手順とFableの起動方法 | [deepthink](.agents/skills/deepthink/SKILL.md)と[model.md](.agents/skills/deepthink/references/model.md) |
| 実装前の前提・影響範囲の独立確認 | [premise-check](.agents/skills/premise-check/SKILL.md)と[checker.md](.agents/skills/premise-check/references/checker.md) |
| MCP構成 | [mcp-servers.json](mcp-servers.json) |
| 生成・配布 | [sync-codex.sh](etc/sync-codex.sh)、[sync-cursor.sh](etc/sync-cursor.sh)、[sync-opencode.sh](etc/sync-opencode.sh)、[link-codex-runtime.sh](etc/link-codex-runtime.sh)、[link.sh](etc/link.sh) |

PIR²、IR、debug、epic、review-prは共通レビューへ入力を渡し、返却を消費する。観点一覧や判定規則を別に保守しない。研究の不確実性、リファクタ提案、Git同期、熟考の十分性は各手順固有の意味を持ち、全体集約に参加する場合だけ共通結果契約へ接続する。

## 計画・実装・最終レビューの接続

親が要件と既存コードから暫定案を作り、実装全体へ波及する判断だけを専門担当へ渡す。専門担当は既存の観点別referenceを読み、今回守る条件・根拠・破る場合の不利益・確認方法・未決定を返す。親は相反する提案を`reviewer/references/finding-reconciliation.md`の「矛盾を見つけたとき」で裁定し、一つの構造・挙動・理由・確認方法・再検討条件へまとめ、実装者へ渡す。密接に関連する実装は1人の書き込み担当が持ち、独立単位の並列経路は保持する。

小変更は短い確認で進める。IR、debug、epic、writing-plan、deepplanは必要な場合だけPIR²の同じ専門検討手順を読む。実施済みの検討を工程名の違いで繰り返さず、通常の専門検討にdeepplan・特定モデル・外部Codex CLIを必須化しない。

最終レビューは、reviewerが実差分から選んだ基本観点（明示指定があればその観点）を、既定ではOpusとSolの独立した担当がそれぞれ全観点について評価し（明示指定や枯渇時の代替は`reviewer`正本と各runtimeの規則に従う）、追加観点も同Skillの選定に従う。実装が条件を満たすかと、その条件・設計が正しいかを両方検証する。重い設計判断は事前検討と別コンテキストで評価し、先行評価の結論を渡して誘導しない。親は採否を一次根拠と照合し、一つの修正方針を実装者へ返す。修正後は影響した観点・挙動だけ再確認する。

## スキル

### 3つの層

| 層 | 置き場所 | 中身 |
|---|---|---|
| 共有原本 | `.agents/skills/<name>/` | `SKILL.md`（手順本体）、`references/`（子に渡す専門手順）、`scripts/`、`assets/` |
| runtime入口 | `.claude/skills/`、`.cursor/skills/` | そのruntime固有の起動差分を持つ入口、またはそのruntime専用のSkill。本文は共有原本を読む |
| ホーム配備 | `~/.agents/skills`、`~/.claude/skills`、`~/.cursor/skills` など | `etc/link.sh`が配置する |

- 手順の本体は共有原本に1つだけ書く。runtime入口には、そのruntime固有の起動方法（子の起動API、model指定、CLI連携など）の差分だけを書く。
- 子に渡す専門手順（例: `research/references/explorer.md`、`code-review-guidance/references/<観点>.md`）も共有原本の`references/`に置く。親はそのファイルの絶対パスを子に渡し、子が自分でReadする。

### runtimeごとの入口

| runtime | 入口の形 | ホーム配備 |
|---|---|---|
| Claude Code | `.claude/skills/<name>` → `../../.agents/skills/<name>` の相対symlink。固有の起動機構が要る`codex`、`agy`、`deepthink`だけnativeの`SKILL.md` | `~/.claude/skills` → repoの`.claude/skills`（ディレクトリごとsymlink） |
| Codex | `.agents/skills/*`を直接読む | `~/.agents/skills` → repoの`.agents/skills`。`~/.codex`は管理対象だけ個別にリンク |
| Cursor | 共有Skillは`~/.agents/skills/*`から発見する。`.cursor/skills/<name>/SKILL.md`はCursor固有の起動差分を持つoverlayとCursor専用Skillだけに置き、overlayは本文として共有原本を読む。frontmatterの`name`はディレクトリ名と一致させる | `~/.agents/skills`を共用。`.cursor/skills/*`は`~/.cursor/skills/<name>`へ実体コピー |
| OpenCode | 登録を生成しない。`~/.agents/skills/*`と`~/.claude/skills/*`から発見する | `~/.agents/skills`を共用 |
| Antigravity | `~/.gemini/GEMINI.md`で共通指示を読み、dotfiles pluginの`rules/AGENTS.md`でagy用native指示を適用する。共有Skillは`.gemini/config/skills` → `.agents/skills`のsymlink。専用Skillはpluginの`skills/<name>/SKILL.md`で公開する | `~/.gemini/GEMINI.md`と`~/.gemini/config/`へ配備 |
| Grok | 共有`.agents/skills`と互換のCursor/Claude Skillを発見する | [Grok runtime boundary](#grok-runtime-boundary) |

### Antigravity 親のモデル役割

親のNeonが全体の進行・計画・受入を持ちます。用途の詳細は各共有Skillのカタログを参照します。

| model | 役割 | Skill と用途 | 使用量の枠 |
|---|---|---|---|
| Neon | 親、全体の進行・計画・受入 | — | Google「Gemini Models」 |
| Fable | 熟考担当。既定の熟考モデル | `deepthink` → `dotfiles:claude`「熟考」 | Claude Code |
| Astra | 込み入った幅広い相談 | `dotfiles:codex` `architecture` / `review_wide` | Codex |
| Opus | 独立レビュー | `dotfiles:claude`「独立レビュー」 | Claude Code CLI 直接起動 |
| Opus | 相談、前提検証・反証 | `dotfiles:claude` 各相談用途 | Google「Claude and GPT models」、枯渇時はClaude Code |
| Carbon | 第二意見、相談・反証・独立レビュー・設計相談・熟考・探索の最終フォールバック | 共有 `agy` Skill（`consult` / 探索は `consult_light`） | Google「Gemini Models」 |
| Luna | 手順まで決まった実装、コードの経路・仕組みの調査 | `dotfiles:codex`「範囲を決めた実装」「コード調査」（`worker`） | Codex |
| Sonnet | 目的・完了条件が決まり、既存パターン内で手順を任せる実装 | `dotfiles:claude`「範囲を決めた実装」 | Google「Claude and GPT models」、枯渇時はClaude Code |
| Sol | 原因・設計の判断を伴う実装、能力不足によるLuna・Sonnetからの引き継ぎ | `dotfiles:codex`「範囲を決めた実装」（`expert`）、`implementation handoff` | Codex |
| Haiku | 所在の探索、横断検索、ログの絞り込み | `dotfiles:claude`「探索」 | Claude Code |
| Helium | Codex枠とClaudeの両枠が尽きた後、または明示指定時の実装 | 共有 `agy` Skill の「範囲を決めた実装」（`high` / 難所は `xhigh`、`auto`） | Google「Gemini Models」 |

`/swarm` 起動時または `dotfiles:gemini-swarm` の明示時はAntigravity専用Skillの `dotfiles:gemini-swarm`（[.gemini/config/plugins/dotfiles/skills/gemini-swarm/SKILL.md](.gemini/config/plugins/dotfiles/skills/gemini-swarm/SKILL.md)）に従い、Geminiモデルのみで完結します。

実装の担当選択・切り替え・引き継ぎは[既定の実装担当](.agents/skills/delegation/references/implementation-delegation.md#既定の実装担当)、レビュー・相談・熟考・探索のフォールバックとユーザーが明示したモデルの優先は[Antigravityの規則](.gemini/config/plugins/dotfiles/rules/AGENTS.md)に従います。

### runtime固有の例外

- Claude native: `codex`（共有`codex-run.py`をbackground Bashで起動する入口）、`agy`（共有`agy-run.py`をbackground Bashで起動し、`agy acp`へ相談・実装を委譲する入口）、`harness-run`（共有`harness-run.py`をbackground Bashで起動する入口。Pi・Oh my Pi・OpenCode・DeepSeek Harnessを呼ぶopt-in経路）、`deepthink`（共有`deepthink`を読み、Agent toolで熟考の担当を起動する入口）。`design-review`は共有原本へのsymlinkだが、Claude Codeでは `skillOverrides` で無効化されている。`deepseek-ops` と `prompt-budget` はClaudeのSkill入口にlinkされず、Claude Codeでは使わない。
- Claudeで無効化: `.claude/settings.json`の`skillOverrides`で`off`にしたSkillはClaude Codeで起動しない（対象は同ファイル）。
- Codexで無効化: 共有`codex`、`harness-run`、`agy`。`etc/sync-codex.sh`の`CODEX_EXCLUDED_SHARED_SKILLS`に載せた名前を、生成`config.toml`の`[[skills.config]] enabled = false`で抑止する。`codex`の仕事はCodex内ではnative collaborationで行う。runner経由の子は他のAI CLIを起動できないが、親のCodexは共有`claude` Skillを使える。
- `deepthink`の手順は共有原本にあり、Cursor入口はCursorのTask指定だけを持つ。`geminify`はagy経由のGemini Heliumで日本語を書き直し、親が原文との意味の照合を行う。共有原本だけでruntime入口を持たない（Claudeは相対symlink）。
- Cursor入口なし: Cursor固有の起動差分がない共有Skillは`.cursor/skills`に入口を置かず、Cursorは`~/.agents/skills`の共有原本をそのまま読む。共有原本へ読み先を示すだけの入口は作らない。
- Claudeの`~/.claude/skills`はrepoの中を指すため、Claude Codeが`~/.claude/skills/synced/`に書くアカウントskillのキャッシュもrepoに入る。これは`.gitignore`で除外している。

Claude native入口、submoduleのSkill、`.system`、インストール済み外部plugin・個人Skillは管理対象ではない。互換発見されても管理対象へ編入しない。design-reviewが案内する外部design repoも外部原本として扱う。

### スキルを追加・変更するとき

1. 手順本体は`.agents/skills/<name>/SKILL.md`に書く。子に渡す手順は同じスキルの`references/`に置く。
2. Claudeは`.claude/skills/<name>` → `../../.agents/skills/<name>`の相対symlinkを作る。固有の起動機構が要る場合だけnativeの`SKILL.md`を置き、共有原本を読む形にする。
3. Cursorは`~/.agents/skills`から共有原本を読む。Cursor固有の起動差分（Task起動、model方針、CLI連携など）が要る場合だけ`.cursor/skills/<name>/SKILL.md`へoverlayを手書きし（名前は`bash etc/normalize-cursor-skill-names.sh`で揃う）、`bash etc/link.sh --codex-cursor-only`でホームへ配備する。
4. Codexは共有原本をそのまま読む。Codexで使わせない共有スキルは`CODEX_EXCLUDED_SHARED_SKILLS`に足し、`bash etc/sync-codex.sh`を実行する。
5. `bash etc/test-cursor-contracts.sh`、`bash etc/check-shared-drift.sh`、`python3 etc/audit-skill-agent-layout.py`（`/overlay-audit`）を通す。新しいSkillの発見は新規セッションで確認する。
6. Antigravity専用の手順は`.agents/skills`に置かない。`.gemini/config/plugins/<plugin>/skills/<name>/SKILL.md`に書き、同じpluginの`plugin.json`を置く。配備は`etc/link.sh`が`~/.gemini/config/plugins`へ行い、契約は`bash etc/test-antigravity-contracts.sh`で確認する。

非公開Skillは公開checkout隣の独立`private-skills`原本から、`etc/link.sh`が一時adapterを作りCodex/Cursor/Devinの独立rootへ`private-*`名で配備する。DevinはUnix系で`~/.config/devin/skills/`を`${XDG_DATA_HOME:-$HOME/.local/share}/dotfiles/devin-skills/`へsymlinkし、Windowsでは`%APPDATA%\devin\skills`へ実体配備する。取得・既存upstreamのclean fast-forward更新は`etc/init.sh`と`etc/cloud-bootstrap.sh`が共通のoptionalな`etc/sync-private-skills.sh`で行う。dirty・認証失敗・更新不成立でも原本と既存配備を消さず公開配備を継続する。非公開本文を共有SSOTへ混入させない。公開の役割分担には[directed-task-execution](.agents/skills/directed-task-execution/SKILL.md)を選び、同用途の私的旧Skillは私的内容が必要な場合だけ明示選択する。

## サブエージェント

### 共通の考え方

- 専門手順はSkillの`SKILL.md`と`references/`に置く。Claude CodeとCodexには探索担当の定義だけを置く。
- 親はruntime標準の汎用担当を起動し、読むべき手順ファイルの絶対パスをプロンプトで渡す。子はそれを自分でReadしてから作業する。
- 実装担当の既定だけは[implementation-delegation.md](.agents/skills/delegation/references/implementation-delegation.md)の「既定の実装担当」をSSOTとする。その他のruntime・担当のmodel/effort既定は引き続きruntime設定で決め、Skillにmodel表は置かない。例外は「そのモデルであること自体が目的」の場合だけ（Cursor探索担当の`composer-2.5[]`、reviewerのOpus・Sol各1体）。
- 難しい作業は、親が起動時にmodel・effortを明示して上書きする。起動時のeffort指定を使うかは各runtimeの方針に従う（Claudeは`.claude/CLAUDE.md`）。入力不足・権限・環境の失敗はモデル不足として扱わない。
- 委任した子の読み取り専用は、Claude・Codex・Cursor（`explorer`以外）では指示による境界であり、技術的な強制ではない。プロンプトで編集禁止と書いてよい出力パスを明示し、親が返却後に`git status`とdiffで確認する。
- 必要な観点と子の人数は別の入力である。固定人数を目的化しない。ただしレビューは、既定ではOpusとSolの独立した子を1体ずつ起動し、それぞれに選んだ全観点を渡す（代替・明示指定を含め`reviewer` Skillに従う）。

### 工程に応じた能力の配分

| 仕事 | 配分の基準 |
|---|---|
| 決まった受け渡し・起動・結果回収 | scriptを優先。エージェントが必要な場合だけ軽量設定 |
| 対象を限定した事実収集 | 取得・整理に十分な通常設定。難しい原因推論は分ける |
| 計画・専門検討・相反案の判断 | 判断の難しさと誤った場合の影響に応じた高い推論能力 |
| 決まった実装・修正 | 通常の実装設定。未解決の難所だけ強い担当へ |
| 最終レビュー | 通常レビューに十分な能力。状態・競合・権限などの難所は高い推論能力 |
| テスト | 起動・ログ回収は軽量化可能。設計・原因分析・最終受入は別の判断 |

能力、effort、context量、権限は別々に選ぶ。read-onlyだけで軽量化せず（ユーザーやruntime方針が事実収集担当に軽量モデルを指定した場合はそれに従う。ClaudeはHaiku）、全工程を最大effortにも固定しない。同名effortを別モデル間で同じ能力とはみなさない。製品の公開引数・設定が選択方法を所有し、工程名のルーターや必須設定項目は作らない。

### runtimeごとの比較

| | Claude Code | Codex | Cursor | OpenCode |
|---|---|---|---|---|
| 親 | 起動時のモデル（`/model`） | `gpt-6.2-sol` / `medium` | Auto | 有効設定 |
| 子の既定model | 親と同じ（`CLAUDE_CODE_SUBAGENT_MODEL`未設定）。例外は`.claude/CLAUDE.md` | `.codex/config.base.toml`の`[agents]` | 省略（親のAutoを継承） | OpenCode標準 |
| 子の既定effort | 子のmodelの`modelSettings.effortLevel`、なければ最上位の`effortLevel`。対応frontmatterで上書き可能 | `.codex/config.base.toml`の`[agents]` | 選択モデルとCursorの公開オプション | provider/modelの設定・variant |
| 既定の置き場所 | `.claude/CLAUDE.md`の方針 | `.codex/config.base.toml`の`[agents]` | AGENTSのCursor Task方針。探索だけ`.cursor/agents/explorer.md` | 有効なOpenCode設定directoryの`opencode.json`（生成） |
| 呼び出しごとの上書き | Agent toolの`model`（`sonnet`・`opus`・`haiku`・`fable`のエイリアスだけ受理）と`effort`（利用方針は`.claude/CLAUDE.md`） | spawnのmodel / reasoning_effort | Task起動時に公開されている指定。frontmatter/SDKと混同しない | `task` toolの公開引数。variant継承は実測が必要 |
| 専用エージェント定義 | `explorer`の1本だけ | `explorer`の1本 | `explorer`の1本だけ | なし |

### Claude Code

- 通常の専門検討・レビューは`Agent({ subagent_type: "general-purpose", model?, prompt })`で起動する。必要な実行条件を標準引数で表せない場合だけ最小のnative定義を使い、専門本文は複写しない。
- 委譲された担当がさらに起動できるのはread-onlyの探索担当だけとし、探索担当は再委譲しない。実装・レビュー・熟考の担当は入れ子で起動しない。Claude Codeでは`.claude/agents/explorer.md`、Codexでは`.codex/agents/explorer.toml`が探索担当を定義する。runner経由のCodexは`--disable multi_agent`で起動するため、探索担当を起動できない。Claudeの探索担当はAgent定義でEdit、Write、NotebookEdit、Agentをtoolから除外し、Bash経由の書き込みも指示で禁止する。Codexの探索担当はcustom agent定義でsandboxを上書きできないため、read-onlyは指示による境界とする。
- レビューは独立したレビュー担当が行う。親自身の評価で置き換えない。
- modelの優先順位: Agent toolの`model`引数 → agent定義のfrontmatter → `CLAUDE_CODE_SUBAGENT_MODEL` → 親のモデル。
- modelとeffortは別の選択である。`.claude/settings.json`の`modelSettings`はモデル別の`effortLevel`と`autoCompactWindow`を持ち、子にはその子のmodelの値が適用される。`effortLevel`がなければ最上位の`effortLevel`を使う。Skill/subagent frontmatterの`effort`とAgent toolの`effort`引数は個別に上書きでき、`CLAUDE_CODE_EFFORT_LEVEL`や設定上限の制約を受ける。設定変更は新しいセッションから反映される。
- Haikuは`claude-haiku-5-5`だけを使う。`.claude/settings.json`の`env.ANTHROPIC_DEFAULT_HAIKU_MODEL`で`haiku`エイリアスの解決先を固定し、`modelSettings`もそのキーに置く。子のmodel・effort・自動圧縮は子のtranscript（`message.model`、`effort`、`compactMetadata`）で確認する。effort非対応のモデルでは`effort`は記録されない。
- Claude CodeのHaiku指定と実装以外の担当model境界は`.claude/CLAUDE.md`の「Claude Agent運用」に置く。実装担当のruntime既定は[implementation-delegation.md](.agents/skills/delegation/references/implementation-delegation.md)の「既定の実装担当」を正本とする。
- Claude native Skillではdeepthink wrapperが熟考担当の既定modelをFableにする。Claude Codeの判断相談と担当modelの選択は`.claude/CLAUDE.md`の「Claude Agent運用」に従う。
- Agent toolの`model`にはClaudeのモデルしか指定できない。GPT系は共有`codex` Skill経由でCodex app-serverを使う。
  - 相談・レビューは`/codex`（read-only）、実装・修正でCodexを選んだ場合も`/codex`を使う（実装委譲はsandboxを上書きせず、ユーザーのCodex設定に従う）。`/pir2 --codex`はCodex実装担当の明示で、計画・レビュー・テストはClaudeが持つ。
  - Codex以外のharness（Pi、Oh my Pi、OpenCode、DeepSeek Harness）でCodexサブスクのgpt系modelやDeepSeekを使うopt-in経路は共有`harness-run`で、既定の実装担当は変わらない。親は共有`scripts/harness-run.py`をBashのbackground実行で起動し、1行JSONの`status`を確認する。
  - 親は共有`scripts/codex-run.py`をBashのbackground実行で起動し、通知後に1行JSONとartifactを確認する。timeout・親shell終了・runtimeの打ち切りでJSONを得られなかったjobは、そのjobの`CWD`に新しい書込みjob・レビュー・commitを割り当てない。`DONE_FILE`がまだなければこの制限を維持し、継続的なpollはしない。再開時に`DONE_FILE`を確認し、出現後は`DONE_FILE`、最終応答、events、stderr、stateを読んでjobの完了状態を受け入れる。この操作は完了markerの確認であり、jobの継続的なpollではない。
- 参照: <https://code.claude.com/docs/en/sub-agents.md>、<https://code.claude.com/docs/en/model-config.md>

### Codex

- `etc/sync-codex.sh`は`.agents/global-instructions.md`の後ろに`.codex/codex-native-supplement.md`を連結して`.codex/AGENTS.md`を生成する。`etc/link-codex-runtime.sh`は有効な`CODEX_HOME`（未設定時は`~/.codex`）へ管理対象の生成ファイル（`config.toml`・`AGENTS.md`・参照文書）と`.codex/root-delegation.md`、`CODEX_AGENT_FILE_ALLOWLIST`に列挙したagent定義（現在は`.codex/agents/explorer.toml`）を個別に配備し、既存のagent directoryと個人agentを保持する。
- 親が計画・統合・受入を持つ。子はbuilt-inの`default` / `worker`を使い、探索にはcustom定義の`explorer`を使う。
- 子の既定は`.codex/config.base.toml`の`[agents]`で決める。委譲された担当はread-onlyの探索担当だけを追加起動でき、探索担当は他のagentを起動しない。`.codex/agents/explorer.toml`の`developer_instructions`で探索担当の規則を渡す。

- 担当モデルと推論量は [Codex の用途別カタログ](.agents/skills/codex/references/use-cases.md#モデルと推論量) で選ぶ。
- [.codex/root-delegation.md](.codex/root-delegation.md)の「Concrete Work Delegation」が、実装・レビュー・テスト・探索を含む全委譲の受け渡しと受入の契約である。探索だけを渡すときは編集禁止を明示し、`.agents/skills/research/references/explorer.md`のパスを渡す。子はcommit・push・既存変更の破棄をしない。親は`git status`・diff・確認結果で受け入れる。
- 新しい子には`fork_turns="none"`を明示し、親の会話履歴ではなく自己完結した指示を渡す。これは起動方針であり、設定で強制されるものではない。
- 使えるモデルは`codex debug models`で確認する。CLIが古いと新しいモデルが一覧に出ないので、先に`codex update`する。

#### 待機設定

親が子を待つ設定は`.codex/config.base.toml`の`[features.multi_agent_v2]`にある（V2を有効化し、`wait_agent`の下限600000ms・未指定時1200000ms・上限3600000ms）。値はCodex 0.162.1の公開型と照合したもので、旧版・別backendでの受理は保証しない。

- 下限は無条件のsleepではない。子の完了通知・mailbox・ユーザーの追加入力で期限より早く戻る。
- 子が通知しないまま止まると、親の次の確認は最大で未指定時20分、明示的な長待機なら60分後になり得る。待機timeoutは子の実行期限ではなく、終了・失敗・再起動の根拠にしない。
- 単体運用へ一時的に限定するときは`codex -c 'agents.enabled=false' -c 'features.multi_agent_v2.enabled=false'`で起動する。
- Cursor側の待機方針（Foreground / Background の選び方）は`.cursor/rules/skill-procedure.mdc`に置く。数値や方針を専門Skillへ複製しない。

### Cursor

- Taskのmodelは通常省略して親の選択を引き継ぎ、判断の重い作業はnative Ruleと公開schemaから必要な明示選択を行う。特定モデルを使う既存の用途は次のとおり。
  - `explorer`: `composer-2.5[]`（空の角括弧は fast ではない標準版を選ぶ Cursor の指定）
  - `deepthink`・`deepplan`: 担当のモデルは固定せず、各runtimeのモデル方針に従う。ユーザーがモデルを指定したときの識別子は`.agents/skills/deepthink/references/model.md`。
- 委譲は標準Task（`subagent_type: "generalPurpose"`、通常model省略）で起動し、手順ファイルの絶対パスを渡す。
- 探索だけは`Task({ subagent_type: "explorer" })`で起動する。`.cursor/agents/explorer.md`（`composer-2.5[]`、`readonly: true`）が適用される。Cursorのエージェント定義はこの1本だけ。
- `readonly`はagent定義でしか設定できないため、探索以外のread-only担当（reviewerなど）はプロンプトで編集禁止を明示し、親が返却後に`git status` / diffを確認する。`readonly`という名前やfrontmatterから外部MCP全体の隔離を推測しない。
- 通常の専門検討も標準TaskでAuto/継承を使う。設計・実装・分析・レビューの難しい判断に対する明示選択は、そのアカウントとTaskの公開引数で利用可能な場合だけ行う。frontmatterのモデルbracket指定、CLIの`--model`、SDKのoptionsを同じ引数と仮定しない。実行モデルはTask cardや対応するusageで確認し、Autoや保存されたIDを実行確認の代わりにしない。
- Cursorからの`/codex`（`/pir2 --codex`を含む）は共有`scripts/codex-run.py`を実行するCLI連携で、Cursor自身のTask設定とは別管理。親Cursor agentは`generalPurpose` background Taskにscriptの実行と1行JSONの返却だけを任せる。完了後はartifactを確認する。

### OpenCode

- エージェントは生成しない。委譲にはOpenCode標準の担当と`task` toolを使う。
- 通常の専門検討・実装・レビューは選択中のprovider/modelを基準にし、model未指定の子はprimary modelを継承する。variant・推論パラメータはインストール版とprovider/modelの対応を確認し、子へのvariant継承を未実測で保証しない。generatorはmodel/providerを新しく固定せず、別製品のeffort引数やCLIを必須化しない。
- 詳細は[sync-opencode.sh Contract](#sync-opencodesh-contract)。

## 実行例

### PIR²からレビュー・テストへ

1. 同じ親が[pir2](.agents/skills/pir2/SKILL.md)を読み、対象版・要件・暫定案を確認する。必要な専門検討から条件・根拠・確認方法を統合し、担当範囲を確定して実装を進める。Claude Code親は既定の実装担当に従い、`/pir2 --codex`で既定経路を明示できる。`/pir2 --claude`はSonnetへの切り替えで、同じセッションの以後の委譲に適用する。
2. レビュー段階で親が[reviewer](.agents/skills/reviewer/SKILL.md)を読み、対象diff、受入条件、実装条件と設計理由・根拠、ユーザーが指定した観点と独立性を渡して担当を決める。
3. 評価子には`code-review-guidance/SKILL.md`の実体パス、選択したreference、対象と今回の重点を渡す。子が専門原本と共通結果契約を読み、評価して親へ返す。
4. 親が根拠と結果を統合する。修正後は影響した範囲を再確認する。
5. 親が[tester](.agents/skills/tester/SKILL.md)の進行を使い、実行者に`test-procedure.md`と実在するコマンド・許可した出力範囲を渡す。
6. 長期作業の中断・再開は全runtime共通の[handoff.md](.agents/skills/pir2/references/handoff.md)を読む。run 記録と一時作業dirの置き場正本は[sanitized-cwd.md](.agents/skills/pir2/references/sanitized-cwd.md)（予約スクリプト `reserve-run-dir.sh`、掃除は `bin/clean-ai-runs`）。終了時に[experimental.md](.agents/skills/pir2/references/experimental.md)のActiveな実験を確認し、対象なら`~/.local/state/ai-workflow/experimental-observations.md`へ観測を1件記録する。

最終レビューの既定構成（Opus・Sol各1体）と代替・明示指定の扱いはreviewerの正本に従う。

### research

親が[research](.agents/skills/research/SKILL.md)で問いと範囲を確定する。deep research は一次資料まで引用・参照を追跡し、検証対象の主張ごとの出典を扱う[手順](.agents/skills/research/references/deep-research.md)に従う。探索・技術比較を分ける場合は`references/explorer.md`・`tech-validator.md`、分析や仮説を分けるなら`thinker.md`・`hypothesizer.md`の実体パスと具体的なサブ問いを担当へ渡す。各子が事実と推測・不確実性を返し、保存する研究レポートは親が統合する。

### retro

親が[retro](.agents/skills/retro/SKILL.md)で対象の実績と明示されたモードを確定する。通常分析には`references/retrospector.md`、明示metaには`meta-retrospector.md`の実体パスを渡す。子は分析を返し、親が採否・変更・保存を判断する。通常の振り返りから勝手にworkflow骨格の変更へ広げない。

### deepthink

親が共有[deepthink](.agents/skills/deepthink/SKILL.md)と`references/model.md`を読み、runtime入口（Claudeは`.claude/skills/deepthink`、Cursorは`.cursor/skills/deepthink`）の起動方法でsingle / panelの熟考担当を起動する。担当へ親の仮説・候補・叩き台は渡さない。singleでは依頼原文と確定事実・制約、`deliberator.md`・`gate.md`・`explorer.md`の実体パスを渡し、担当がframing、探索単位ごとの探索担当の並列起動、熟考、`gate.md`による十分性の自己判定とラウンドの継続まで行う。親はframingと結論を依頼原文と照合し、最終判断する。panelでは親がframingを作り、問い・入力・レンズを渡す。親自身が統合・十分性確認を行う場合は`synthesizer.md`・`gate.md`を読み、委任する場合は各実体パスを担当へ渡す。担当の結果はチャットで返り、保存は保存先の指定があるときだけ親が行う。

### 短い通常作業

小さな単発修正は具体的なタスク指示と関連確認で完結する。レビューを行う場合は[reviewer](.agents/skills/reviewer/SKILL.md)を使い、独立した担当が評価する。短い作業のために全専門資料、別司令塔、多重のplan/reportを作らない。

## 生成・配布とhook

### AI Lint

`ai-lint/`の規則データとPython engineは、Claude Code、Codex、Cursor、OpenCode、Devin CLIの編集hookから追加行を調べ、hash/fingerprint・provenance・不要なgateやoption・互換経路・失敗抑制などを非blockの追加コンテキストとして警告する。Claude登録は`.claude/settings.json`の`Edit|Write|MultiEdit` entry、Codex登録は`etc/sync-codex.sh`の生成config、Cursor登録は`etc/sync-cursor.sh`の`postToolUse`、OpenCode登録は`.opencode/plugins/ai-lint.js`、Devin CLI登録は`etc/sync-devin.sh`の`PostToolUse`。Grok Buildの`PostToolUse`はpassive eventでstdoutを無視するため、AIへ追加コンテキストを返せず登録しない。規則追加・CLI・記録形式は[ai-lint/README.md](ai-lint/README.md)。

### Codex

- `etc/sync-codex.sh`は`config.base.toml`・`mcp-servers.json`から`.codex/generated/config.toml`を、`.agents/global-instructions.md`とnative supplementから`.codex/AGENTS.md`を生成する。`.claude/`の`user-feedback-protocol.md`・`dev-server.md`も`.codex/`へ生成する。project trustなどマシン固有の設定は既存の生成configから引き継ぐ。旧`.codex/config.toml`が生成物なら、`etc/link-codex-runtime.sh`がprivate backupへ移す。チャット書式は共通原本に含まれ、別ファイルを生成しない。
- Notion MCPはCodexのuser scopeには生成せず、必要なrepositoryの`.codex/config.toml`だけに置く。他runtimeのMCP生成は変えない。
- user scopeのNotion MCPは`mcp-remote`に`--device-code`を付け、保存済みの認証だけを使い、エージェントの起動時にブラウザを開かない。ログインは`npx -y -p mcp-remote mcp-remote-client https://mcp.notion.com/mcp --auth-timeout 600`で一度行い、認証は`~/.mcp-auth`に保存され各runtimeで共有される。
- `etc/link-codex-runtime.sh`が管理対象の生成ファイルを有効な`CODEX_HOME`（未設定時は`~/.codex`）へ個別にリンクする。管理外リンク・個人Skill・認証・履歴は保持する。
- Codexの`PostToolUse`は`Edit|Write|MultiEdit`に一致し、このmatcherはnativeの`apply_patch`にも一致する。そのため生成処理を直接登録せず、`python3 etc/sync-codex-hook.py`を登録している。helperは`tool_input.command`のpatchから変更パスを`event.cwd`基準で解決し、生成元（`SOURCE_FILES`）か`.agents/skills`直下の`SKILL.md`が変わった場合だけ`etc/sync-codex.sh`を1回実行する。通常の編集と同期成功は無出力で、失敗時だけ短い追加情報を返す。モデルは呼ばない。試験は`etc/test-codex-native-sync-hook.py`。
- Codex app-server helperは子プロセスへ`DOTFILES_AUTOSYNC_SKIP=1`を渡し、実行中は`${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles-autosync/holds/`に自分のPIDを記録したhold fileを保持する。session-start同期hookはlock取得後にlive holdを検出するとengineを起動せず、dead holdを除去してから通常起動するため、別sessionのautosyncがCodex job中のWIPを保全commit・pushしない。
- Claude Codeの`SessionStart`は、session-start同期hookをmatcher `startup`で登録する。再開・`/clear`・圧縮後は起動しないため、同じsessionで編集途中の変更を保全commit・pushしない。
- Claude Codeで共通原本・native生成元を編集したときは、`.claude/settings.json`のPostToolUseが`~/.claude/lib/sync-codex-hook.sh`（OpenCode・Devinも同様の`sync-*-hook.sh`）を呼ぶ。試験は`etc/test-sync-hooks.sh`。Cursor・AntigravityとClaudeのMCP登録は自動再生成しないため、`.agents/global-instructions.md`や`mcp-servers.json`を変えたら下の表のコマンドを実行する（ずれは`etc/test-all-contracts.sh`の`--check`で検出される）。
- 変更後の新規セッションで、生成された`config.toml`のhook commandとhook trustを確認する。

### Claude Code

`.claude/`がnative原本で、Codex/Cursorから逆生成しない。`.claude/CLAUDE.md`は`@~/.agents/AGENTS.md`で共通本文をimportする。`etc/link.sh`が`.claude/skills`ごと`~/.claude/skills`へリンクする。Claude native Skillだけが使う手順はそのSkillの`references/`に置く。

### Cursor

- 共有Skillは`~/.agents/skills`から発見される。`etc/link.sh`は`.cursor/skills`のoverlayとCursor専用Skillを`~/.cursor/skills`へ実体コピーする。repoから消した入口のホーム側コピーは自動で除去しないため、手で消す。共有専門資料はnative入口の実体から解決し、別配置では親が確認した実体パスを使う。
- `etc/sync-cursor.sh`は`.agents/global-instructions.md`全文を`.cursor/rules/shared-agents.mdc`へ展開し、MCP原本から`.cursor/mcp.json`を生成する。`.cursor/rules/skill-procedure.mdc`は手書きのnative Ruleで、両ruleの`alwaysApply`を維持する。`link.sh`は2つのruleをWSLとWindowsのCursor user rules directoryへ通常fileとして配備する。native Skill/Agent本文は再生成しない。
- `etc/sync-pstack.sh`は公式`https://github.com/cursor/plugins`の`pstack`を`~/.cursor/plugins/local/pstack`へコピーする。`etc/init.sh`、`install.sh`、`etc/cloud-bootstrap.sh`が実行する。marketplaceの同名pluginがある場合はコピーしない。Claude Codeのpstackは`.claude/settings.json`の`pstack@cursor-plugins`と`extraKnownMarketplaces.cursor-plugins`（`autoUpdate: true`、sourceはGitHub `cursor/plugins`）で宣言し、`link.sh`が`~/.claude/settings.json`へリンクする。Claude Codeはセッション開始後に未取得分を取得し、対話セッションの開始後にこのmarketplaceを更新する。
- `etc/sync-pstack-runtimes.sh`はCodexとGrok Buildへpstackを各runtime自身のplugin commandで登録する。Codexは`codex plugin marketplace add cursor/plugins`（登録済みなら`marketplace upgrade`）の後に`codex plugin add pstack@cursor-plugins`を実行し、marketplaceが指すClaude Code向けの`harness/pstack/claude-code`ツリーを`pstack:<name>`として読む。Grokは`grok plugin install cursor/plugins#pstack --trust`で入れ、登録済みなら`grok plugin update pstack`を実行する。marketplace・plugin登録はruntimeが持つmachine固有の状態で、`etc/sync-codex.sh`が保存する既存区画に入り、このcheckoutには書かない。`etc/init.sh`、`install.sh`、`etc/cloud-bootstrap.sh`が`sync-pstack.sh`の後に実行し、CLIが無い・失敗した場合も配備を続ける。隔離fixtureは`etc/test-sync-pstack-runtimes.sh`。
- pstackのSkill名は、2026-11-26時点で自作Skillと同名のものがない。Claude Code・Codex・Grokでは`pstack:`が付く。上流の`docs/harness/claude-code.md`はClaude Code向けのtool対応表で、Codex・Grok向けの対応表は上流にない。Codexではpstackの`Task`などCursor固有名をモデルが読み替える。
- pstackは`arena`・`interrogate`・`architect`を既定で複数モデルの並列で回し、Skill説明の一覧（59本、説明文で約12KB）が各sessionの文脈に入る。dotfilesは`pstack-models`のruleを配布しない（常時読込のruleを増やさないため）。panelを絞るときは各runtimeで`/setup-pstack`の予算を`small`にするか、panel roleの値を`inherit-parent`にする。
- `etc/sync-gemini-task-mcp.sh`は`coil398/gemini-task-mcp`を`${XDG_DATA_HOME:-$HOME/.local/share}/dotfiles/gemini-task-mcp`へ配置し、`gemini-web-mcp-cli`を導入する。`etc/init.sh`・`install.sh`が実行し、Claude Code用の`gemini-web-mcp` / `gemini-task-realtime`は`mcp-servers.json`で`claudeCodeOnly`管理する。初回のみ手動で`gemcli login`が必要。

### 原本と生成物の所有

| runtime | 手編集する native 側 | 生成物（手編集禁止） | 生成元 |
|---|---|---|---|
| Claude Code | `CLAUDE.md`, `.claude/CLAUDE.md`, `.claude/skills/*`, `.claude/settings.json` | — | — |
| 共通指示 | `.agents/global-instructions.md` | 各runtimeの配布先 | `etc/link.sh`とruntimeごとのsync |
| dotfiles project指示 | `AGENTS.md` | — | — |
| Codex | `.codex/codex-native-supplement.md`, `.codex/root-delegation.md`, `.codex/config.base.toml` | `.codex/AGENTS.md`, `.codex/generated/config.toml` | `etc/sync-codex.sh` |
| Cursor | `.cursor/agents/**`, `.cursor/skills/**`, `.cursor/rules/skill-procedure.mdc` | `.cursor/rules/shared-agents.mdc`, `.cursor/mcp.json` | `etc/sync-cursor.sh` |
| OpenCode | （生成 agents なし。委任は OpenCode 標準 agents） | `${TARGET_DIR}/AGENTS.md`, `opencode.json`（`OPENCODE_CONFIG_DIR` > `XDG_CONFIG_HOME/opencode` > `$HOME/.config/opencode/`） | `etc/sync-opencode.sh` |

- 生成物は手編集しない。共通方針は`.agents/global-instructions.md`、dotfiles固有の保守指示は`AGENTS.md`、runtime native sourceは各原本を直し、該当sync scriptで反映する。Claude native原本を他runtimeの内容から再生成しない。
- 全runtimeに適用する規則は`.agents/global-instructions.md`と`.agents/skills`に書き、native側はruntime固有の起動・設定・適合だけを持つ。runtime固有の最適化はnative overlayへ直接書いてよく、runtime間で挙動を完全に揃えることは目的にしない。
- workflow を変える差分では、対応する sync script・hook・生成物・README・`CLAUDE.md`・本書の説明が揃っているかを確認する。

### 変更したときの反映

全runtimeの配布と検証には`bash etc/sync-all.sh`を唯一の入口として使う。このscriptは`etc/link.sh`の全体モードを実行し、`claude` CLIがある場合はClaudeのuser-scope MCPを同期し、Cursor、Antigravity、OpenCode、Devin、Antigravity設定の`--check`を実行し、`etc/check-shared-drift.sh`を実行する。また、配布前後の追跡差分と未追跡file一覧を比較し、repository内のfileが再生成されたか検出する。各段階の結果を`OK`、`FAIL`、`SKIP`で記録し、失敗後も後続段階を続ける。`SYNC-ALL: COMPLETE`とexit code 0は全段階の成功、`SYNC-ALL: INCOMPLETE`とexit code 1は1つ以上の失敗、`SYNC-ALL: PARTIAL`とexit code 3は失敗がなく1つ以上の段階がskipされたことを示す。任意のpstack（`etc/sync-pstack.sh`と`etc/sync-pstack-runtimes.sh`）、private skills（`etc/sync-private-skills.sh`）、gemini-task-mcp（`etc/sync-gemini-task-mcp.sh`）の同期はこの入口の対象外とする。`etc/link.sh`の部分モードは指定された範囲だけを配布する。原本を変更した直後の初回実行では生成物が書き換わるため`generated-diff-check`が`FAIL`となり`INCOMPLETE`を返す。再生成された差分を確認してcommitした後に再実行し、`COMPLETE`を確認する。

| 変えたもの | 編集する原本 | 反映 |
|---|---|---|
| 共通の作業方針・回答書式 | `.agents/global-instructions.md` | `bash etc/link.sh --global-instructions-only` |
| 共有Skill / reference | `.agents/skills/**` | Codex・Claude・Cursor・OpenCode・Antigravityは既存リンク経由で反映。Cursor overlay（`.cursor/skills/**`）が変わったら`bash etc/link.sh --codex-cursor-only` |
| Claudeの探索担当 | `.claude/agents/explorer.md` | `bash etc/link.sh`。WSLではWindows profileにも配布 |
| Codexの探索担当 | `.codex/agents/explorer.toml` | `bash etc/link-codex-runtime.sh --write` |
| Claudeの子の既定model | `.claude/settings.json`の`env.CLAUDE_CODE_SUBAGENT_MODEL` | 新しいセッション |
| Claudeのモデル別effort・自動圧縮閾値 | `.claude/settings.json`の`modelSettings` | 新しいセッション |
| Claudeの担当ごとのモデル方針 | `.claude/CLAUDE.md`の「Claude Agent運用」 | 新しいセッション |
| ClaudeのSkillごとのmodel | 該当native Skillの`SKILL.md` | 即時 |
| Codexの子の既定・待機設定 | `.codex/config.base.toml` | `bash etc/sync-codex.sh` |
| Codexの委譲・モデル選択方針 | `.codex/codex-native-supplement.md`、`.codex/root-delegation.md` | `bash etc/sync-codex.sh`（`root-delegation.md` の初回配布は `bash etc/link-codex-runtime.sh --write`） |
| homeの`~/.codex`リンク | `etc/link-codex-runtime.sh` | `bash etc/link-codex-runtime.sh --write` |
| Cursor Rules / MCP | `.agents/global-instructions.md`、`mcp-servers.json`、`etc/sync-cursor.sh` | `bash etc/link.sh --global-instructions-only` |
| Cursorの探索担当のmodel | `.cursor/agents/explorer.md`の`model:` | `bash etc/link.sh --codex-cursor-only` |
| Codex・Cursorをまとめて | 上記 | `bash etc/link.sh --codex-cursor-only` |
| OpenCode | `.agents/global-instructions.md`、`mcp-servers.json`、`.opencode/plugins/*`、`etc/sync-opencode.sh` | `bash etc/link.sh --global-instructions-only`または`bash etc/sync-opencode.sh`（起動中ならOpenCodeを再起動） |
| Antigravity | `.agents/global-instructions.md`、`mcp-servers.json`、`etc/sync-antigravity.sh` | `bash etc/link.sh --global-instructions-only`または`bash etc/sync-antigravity.sh` |
| Antigravity CLIの権限 | `.gemini/antigravity-cli/permissions.json`、`etc/sync-antigravity-settings.sh` | `bash etc/sync-antigravity-settings.sh`または`bash etc/link.sh --ai-runtimes-only` |
| Devin | `.agents/global-instructions.md`、`.claude/settings.json`の権限・hook、`mcp-servers.json`、`etc/sync-devin.sh` | `bash etc/link.sh --global-instructions-only`または`bash etc/sync-devin.sh` |
| DeepSeek Harness | `.agents/global-instructions.md`と`$DSH_HOME`の有効値 | `bash etc/link.sh --global-instructions-only` |
| ClaudeのMCP登録 | `mcp-servers.json` | `bash etc/sync-mcp.sh` |
| Codex・Cursor・Grok・共有指示・Gemini・Devin・DeepSeek Harness。WSLではWindows Claude globalも含む | 上記 | `bash etc/link.sh --ai-runtimes-only`（WSL Claude native treeとOpenCode生成は対象外） |

配布は既存のbackup・リンク保全・materializeを使う。欠けた専門本文を他runtimeから再構築しない。`check-shared-drift.sh`と`audit-skill-agent-layout.py`は原本とruntimeの有効な配置を確認し、固定のAgent集合を必須にしない。自動syncの対象選択は既存hookが持つ。

## 追加先と保守方法

| 追加したい内容 | 置き場所 |
|---|---|
| 全project共通で守る制約・回答書式 | `.agents/global-instructions.md` |
| dotfiles repository内だけで守る保守規則 | `AGENTS.md` |
| 対象確定・配分・統合という一つの進行用途 | 既存の親Skill。別用途として独立するときだけ新規Skill |
| 既存の用途の専門手順・長い資料 | 既存packageのreference |
| 複数の進行から同じ仕事を直接依頼する専門手順 | 再利用する実行者Skill |
| 一回限りの対象・重点・確定事実 | 今回のタスク指示 |
| 決まった変換・ビルド・検証 | 既存script / test / CI |
| 標準起動引数で表現できない実行条件、互換入口 | 必要な短いnative入口 |

Skillの長さ・file数・階層を統一条件にしない。新規作成前に既存構造を確認し、同義Skill、モデル別Agent、専門知識の二重原本を増やさない。descriptionは能力と適用条件を短く示す。指示の監査・改善は[instruction-refactor](.agents/skills/instruction-refactor/SKILL.md)を使う。

### 変更時の最小確認

1. 主な読者、専門原本、呼出先、結果の消費先と今回の差分を確認する。委任と直接実行の読込が接続しているか、未使用referenceや子の親工程再起動がないか読む。
2. 変更した挙動だけ代表確認する。scriptは関連する既存試験を使い、必要な失敗ケースを最小追加する。
3. 相対参照は実体から解決し、Markdown・metadata・生成元/生成物・配布先を確認する。ファイル数や文字列一致だけを意味の正しさと扱わない。
4. 生成・配布に影響する原本を変えた場合だけ、上の反映を実行する。まとめた確認は`bash etc/test-all-contracts.sh`（隔離fixtureを含めるなら`--full`）。
5. 実行したコマンドと結果、未確認、残る例外を報告する。

### 実装と確認の区別

原本・参照・configが存在することを「実装済み」、コマンドや実際の処理結果を観測した範囲を「実行確認済み」、利用できないruntime・model metadata・外部アプリ等を「未確認」と分ける。配置確認とTask実行、行動上の禁止と技術的権限は別の確認である。保存した設定や子の自己申告は、実際に動いたモデルの証明にならない。

### 別リポジトリへの適用

[agent-skill-migrate](.agents/skills/agent-skill-migrate/SKILL.md)を明示的に使う。例: `$agent-skill-migrate mode=apply runtime=both scope=repo`に、対象repoと今回の要件を渡す。個人共通設定を変えるときだけ`scope=dotfiles`を選ぶ。

現在のHEAD・未コミット変更・既存文書から開始し、既存の専門知識・結果契約・有効な入口を保持して責任と参照先を揃える。対象repoの正式文書とREADMEへ現行形を残す。dotfilesの固定パス・人数・モデル別定義をコピーせず、管理外pluginや未指定repoへ範囲を広げない。

## sync-opencode.sh Contract

Default `bash etc/sync-opencode.sh` does:

- Generate `${TARGET_DIR}/opencode.json` from `mcp-servers.json` (excluding `claudeCodeOnly`, `codexOnly`, `cursorOnly` and `devinOnly`; `openCodeOnly` servers are included), an OpenCode-specific permission policy owned by the script (bash allow-by-default with dangerous-command asks, edit allow, read deny list inherited from `.claude/settings.json#permissions.deny`, and `external_directory: {"~/**": "allow"}` because OpenCode defaults it to ask and "always" approvals are session-scoped, which caused approval fatigue for any out-of-cwd reference; the Claude Code allow allowlist is intentionally not carried over), and `lsp: true` (OpenCode disables LSP when the key is omitted). `TARGET_DIR` is selected in this order: `OPENCODE_CONFIG_DIR`, `${XDG_CONFIG_HOME}/opencode` when set, then `${HOME}/.config/opencode/`.
- Sync OpenCode plugins from the repo-native SSOT `.opencode/plugins/*` to `${TARGET_DIR}/plugins/` with a provenance header. OpenCode has no settings.json-style hooks; hook equivalents are plugins. Orphan AUTO-GENERATED plugins are removed; files without the provenance header are kept.
- Generate `${TARGET_DIR}/AGENTS.md`: full copy of `.agents/global-instructions.md` plus an OpenCode-specific supplement owned by the script itself. For duplicate shared/Claude skill names, explicitly read the verified shared source; this is an instruction, not a loader-precedence setting. The supplement selects an execution path from the skill's requirements and available tools; skill names or stage counts do not create a blanket prohibition. Required independence, model choices, permissions and unsupported native features remain explicit.
- Generate no agents; delegation uses OpenCode's standard agents.
- Support `bash etc/sync-opencode.sh --check` (no write; exit non-zero if generated outputs would change).

Default `bash etc/sync-opencode.sh` does **not**:

- Generate agents or per-agent permissions. Read-only instructions to delegated agents are behavioral boundaries; the generated AGENTS.md supplement states this explicitly.
- Create repo-side native overlays (`.opencode/**` other than plugins). OpenCode stays generated under the effective `${TARGET_DIR}`.

Contract test: `bash etc/test-opencode-contracts.sh` (live `--check`, fake-HOME fresh sync + idempotency, MCP/permission shape, supplement sections, stale-reference regression, orphan cleanup + hand-written protection). It is included in the `etc/test-all-contracts.sh` aggregate runner.

This adapter does not register skills in `opencode.json`. Discovery uses `~/.agents/skills/**` and `~/.claude/skills/**`; `etc/link.sh` links the shared skill directory at `~/.agents/skills`.

## Grok runtime boundary

Grok reads global instructions from `~/.agents/AGENTS.md`, applies dotfiles `AGENTS.md` only when running in this repository, and uses its own `.grok/rules/runtime.md`.
`etc/link.sh` links individual native rules into `~/.grok/rules` without
replacing real user files or unrelated links. It does not generate Grok
credentials, model settings, permission policy or MCP. It installs Jev-owned
observation hooks via `jev-hooks/install.py`, preserving other hook entries.

Grok can discover shared `.agents/skills` and vendor-compatible Cursor/Claude
skills. Compatibility discovery does not make their tool names, model IDs or
agent roles native Grok interfaces. The Grok rule preserves portable intent
while requiring the actual Grok tool schema for execution. Existing Grok
models and compatibility settings remain user-owned; the Codex model ladder
does not apply to Grok.

`grok inspect --json` checks discovery without starting a model task. Inspect
output can include sensitive configuration; expose only needed path/name and
compatibility fields. Foreign-session resume is explicit and does not confer
authority from historical instructions.

## sync-antigravity.sh Contract

Default `bash etc/sync-antigravity.sh` does:

- Generate `.gemini/GEMINI.md` as the full text of `.agents/global-instructions.md` so the runtime receives the common instructions through its always-on global rule file.
- Generate `.gemini/config/mcp_config.json` from `mcp-servers.json` (excluding `claudeCodeOnly`, `openCodeOnly`, `codexOnly`, `cursorOnly`, and `devinOnly` servers).
- Warn if the native `.gemini/config/hooks.json` is missing. This adapter does not validate the native hook schema.
- Ensure `.gemini/config/skills` symlink points to `.agents/skills`.
- Support `bash etc/sync-antigravity.sh --check` (no write; exit non-zero if generated outputs would change).

`etc/link.sh` deploys `.gemini/GEMINI.md` to the always-on `~/.gemini/GEMINI.md`, Antigravity configuration to `~/.gemini/config/`, and links `~/.agents/skills` so shared skills are discovered. It also links `.gemini/config/plugins/`; the dotfiles plugin's `rules/AGENTS.md` supplies agy-specific instructions, and its skills are discovered without entering the shared skill tree.
`etc/sync-antigravity-settings.sh` merges `.gemini/antigravity-cli/permissions.json` into `permissions.allow` in `~/.gemini/antigravity-cli/settings.json` and into `userSettings.globalPermissionGrants.allow` in the Shared config `~/.gemini/config/config.json`, preserving existing settings and permission rules. Both files are validated before either is written, and `--check` verifies both. `etc/link.sh` runs it from `deploy_gemini_runtime`.
If Antigravity sync or any required link operation fails, `etc/link.sh` exits
nonzero and does not report the deployment as complete.

## Optional Jev judgments

`jev-hooks/` owns the shared API client, bounded policies, runtime adapters, and local usage reports. `etc/sync-codex.sh`, `etc/sync-cursor.sh`, `etc/sync-devin.sh`, and Grok deployment register their supported entrypoints. `TYPESAFE_API_KEY` normally comes from the hook process environment. On macOS, Codex hooks may also receive it from the user launchd environment when the hook process lacks it; `.zshrc` publishes an already-exported key with `launchctl setenv` during shell initialization. No secret file is sourced. Other runtimes and direct `ai-ltm` commands use their process environment only. Without a key, ordinary hooks return immediately without Python, network or state writes. Optional hooks preserve the original action on API failure or missing ai-ltm integration.

Codex receives tool feedback through supported additional context events. Cursor receives post-tool feedback and bounded Stop continuations. Grok hooks observe supported tool events; passive hook output is not treated as model context. Devin retains its bounded Stop adapter. Ordinary tool checks are advisory and do not rewrite tool input.

Antigravity registers `jev-permission-policy` under `PreToolUse` in `.gemini/config/hooks.json`. It calls the shared policy in `jev-hooks/src/jev_hooks/permission_hook.py` alongside the separate `jev-stop-guard` group. The shared permission adapters are available for other runtimes. Antigravity returns `allow` for approved calls, `deny` for hard refusals, and `ask` to use the runtime's approval flow when approval is unavailable.

Jev request metadata and estimated USD are recorded once per request in `usage.sqlite3`. Unknown usage or model pricing remains unknown. Reports contain no conversation or secret values. ai-ltm recall delivers bounded candidate content to the main agent; optional Jev annotations describe relevance and conflicts without removing or reordering candidates. The main agent chooses which memories to apply. Record classification advises the caller without saving or deleting data.

設定・利用量・推定費用の詳細は[jev-hooks/README.md](jev-hooks/README.md)。

## 同期の実行範囲と復旧

`git-sync` / `dotfiles-autosync`の依頼は、対象内の通常のWIP保全、競合統合、関連生成物・ホーム配備の整合、検証、commit・pushまでを含む。`git-sync`は本体同期のあと、同じターンで`check-updates`を実行する。手での`git pull`に置換しない。親はこれらを工程ごとに再承認させず、実コンテンツやgitlinkの競合も双方の意図を保持して統合する。共通手順は`.agents/skills/git-sync/SKILL.md`に置き、dotfilesは中央engine`etc/dotfiles-autosync.sh`を使う。

engineの非ゼロ終了とmarkerは失敗を正確に伝える境界であり、親の作業終了条件ではない。親はhook・generator・配備・通信等の原因を解消し、進行中操作を完了してengineへ戻る。既存のバックアップ・配備関数を使い、hook無効化や無条件retryを追加しない。実アクセス制御、送り先の未確定、保全不能など依存操作を実行できない条件だけを具体的に報告し、独立した作業は継続する。

`check-updates`は明示したSkill/plugin root内の独立cloneを既存upstreamへclean fast-forwardする。dotfiles・submodule同期やcommit/pushはその操作に含めない。

## 公開仕様の確認

公開runtime仕様を確かめる必要があるときは[Codex subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents)、[Cursor subagents](https://cursor.com/docs/subagents)、[Cursor skills](https://cursor.com/docs/skills)、[Claude Code subagents](https://code.claude.com/docs/en/sub-agents)、[Claude model configuration](https://code.claude.com/docs/en/model-config)、[OpenCode agents](https://opencode.ai/docs/agents/)、[OpenCode models](https://opencode.ai/docs/models/)、[OpenCode skills](https://opencode.ai/docs/skills/)等の公式資料と、実際の公開起動schema・local configを照合する。API機能とruntime設定を混同せず、設定整理だけでアプリのAPI移行を開始しない。
