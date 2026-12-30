# Dotfiles Project Guidance

この指示はdotfiles repositoryを保守するときに適用します。全project共通の作業方針は `.agents/global-instructions.md` を原本とし、生成・配布先で読み込みます。このroot fileはdotfiles固有の保守方法だけを定めます。

## 変更後の完了手順

依頼の種類を問わず、dotfiles 管理下のファイルを変更したら、最上位のセッションは完了報告前に [dotfiles-autosync](.agents/skills/dotfiles-autosync/SKILL.md) を実行します。コミット済みで作業ツリーが clean でも、今回の変更の push とローカル・リモートの HEAD 一致まで確認します。

## dotfiles作業別reference

このrepository内のSkill/reference sourceは `.agents/skills/` にあります。

| 読む条件 | 読むもの |
|---|---|
| dotfilesで共通原本・runtime native source・adapter・hook・生成・配布経路を変更する | [AI-WORKFLOW-SPEC.md](AI-WORKFLOW-SPEC.md) とこの `AGENTS.md` |
| `.githooks/` を変更する | `.githooks/CLAUDE.md` |
| Neovim設定（`.config/nvim/`）を変更する | `.config/nvim/CLAUDE.md` |

## 原本と生成物

- AI workflowの構成・runtime間の接続仕様は [AI-WORKFLOW-SPEC.md](AI-WORKFLOW-SPEC.md) が正本です。
- 共通指示のsourceは `.agents/global-instructions.md`、dotfilesのproject指示はこの `AGENTS.md` です。root `CLAUDE.md` はこのfileだけを `@AGENTS.md` で読み込みます。
- Claude Codeはnativeの `.claude/CLAUDE.md` から `@~/.agents/AGENTS.md` で共通本文を読みます。Claude原本をCodex/OpenCodeの内容から生成しません。
- Codex nativeの原本は `.codex/codex-native-supplement.md`、`.codex/root-delegation.md`、`.codex/config.base.toml` です。`.codex/AGENTS.md` と `.codex/generated/config.toml` は生成物なので手編集せず、sourceまたはadapterを直して再生成します。
- Cursorの `.cursor/rules/shared-agents.mdc` と `.cursor/mcp.json` は生成物です。`.cursor/rules/skill-procedure.mdc`、`.cursor/agents/**`、`.cursor/skills/**` はnative側の原本です。
- `.codex/AGENTS.override.md` はrepo内の生成物編集に関する別の指示です。rootの `AGENTS.override.md` と混同せず、共通原本化・home配布・削除をしません。
- `AGENTS.md`、`.agents/skills/**`、`.agents/global-instructions.md`、runtime native sources、`mcp-servers.json`、`.codex/config.base.toml`、`etc/sync-*.sh` はworkflow/source fileとして扱います。
- 生成・配布に関わるsourceを変更したら、該当runtimeのsync/linkを実行し、sourceと生成物の差分を照合します。生成物の差分だけを手編集で作りません。
- 共通Skill・workflow・配布構造を変更する場合は、必要な原本・adapter・hook・README・仕様書の説明を揃えます。Skillの専用手順や長い知識は共有 `.agents/skills/` の該当原本に置き、native側へ複写しません。
- 方針変更後は、その作業で不要になった生成物・設定・hook登録をdiffで確認し、userの既存変更と区別して整理します。

## 配布コマンドの選択

| 対象 | コマンド |
|---|---|
| 共通指示のみ | `bash etc/link.sh --global-instructions-only` |
| Codex と Cursor のみ | `bash etc/link.sh --codex-cursor-only` |
| Codex、Cursor、Grok、共有指示、Gemini、Devin、DeepSeek Harness | `bash etc/link.sh --ai-runtimes-only` |
| OpenCode | `bash etc/sync-opencode.sh` または通常の `link.sh` |
| 全 runtime の配布と照合 | `bash etc/sync-all.sh`。最終行が `SYNC-ALL: COMPLETE` の場合だけ全反映済みとする |
| 既存設定のリンク再展開 | `sh etc/link.sh` |
| 新規セットアップ | 通常は `etc/init.sh`、Codespaces は `install.sh` |

`--ai-runtimes-only` は WSL から実行すると Windows Claude の global entry と共通スキルも配布します。WSL 側の Claude native 設定・skills と OpenCode の生成は対象外です。

## リンクと既存設定の保全

- setup/linkは冪等に保ちます。新しいdotfileや `.claude/` 直下のnative source、`.codex/agents/*.toml` を追加したら、`etc/link.sh` の除外・allowlistと実際のhome配置を確認します。
- `link.sh` は `~/dotfiles` がない場合、自身の物理位置からrepository rootを解決します。任意のcheckout位置で動くことを保ちます。
- link処理で既存の実directoryを置き換えず、nested symlinkを作りません。組込みskillや既存のuser設定を保全します。
- `~/.codex` 全体をsymlinkにせず、管理対象だけを個別配置します。認証・履歴・組込み/個人skillを保全します。Cursor skillはhomeへ実体copyする既存処理を使います。
- `.codex/agents/*.toml` は `etc/link-codex-runtime.sh` の `CODEX_AGENT_FILE_ALLOWLIST` に列挙したものだけを `$CODEX_HOME/agents/` へ個別にlinkします。新しいagent定義を追加したらallowlistも更新します。
- `.claude/skills` はClaude home側へlinkします。Claude globalの共通本文は `~/.agents/AGENTS.md` へ、共有skillは `~/.agents/skills` へ配布します。
- `.claude/agents/*.md` はClaude nativeのagent定義として `~/.claude/agents/` へファイル単位でlinkし、既存の実 directory と個人agentを保持します。
- `.devin/` をrootに置きません。`link.sh` のhidden-file loopにより `~/.devin` へ誤linkされる可能性があります。project configが必要なら、先にlink処理の除外対象へ加えます。

## MCP とフック

- `mcp-servers.json` はuser-scope MCPのsourceです。entryとruntime filterはJSONおよび各sync実装から確認します。Claudeのuser-scope反映は `bash etc/sync-mcp.sh` を使います。この処理は原本にない管理対象登録も除去するため、対象と副作用を確認します。
- project固有MCPは対象repositoryの `.mcp.json` に置き、homeへlinkしません。`claude` commandをMCP設定用aliasへ置き換えません。
- Codex/Cursor/Devin/Grok/Claude/Antigravity の任意 Jev hookに関するsource、送信範囲、設定、利用量・推定費用は `jev-hooks/README.md` を参照します。
- AI Lintは編集直後に追加行の不穏な実装パターンを警告する非block hookです。規則は `ai-lint/rules.json`、Claude登録は `.claude/settings.json`、Codex登録は `etc/sync-codex.sh`、Cursor登録は `etc/sync-cursor.sh`、OpenCode登録は `.opencode/plugins/ai-lint.js`、Devin CLI登録は `etc/sync-devin.sh` が正本です。Grok BuildのPostToolUseはpassive eventでstdoutをモデル文脈へ返さないため登録しません。

## Claude の設定

- `.claude/lib/` はhomeのsymlink経由で動作します。`SCRIPT_DIR` の解決は `cd -P` を使い、相対参照がrepositoryの実体へ届くことを確認します。
- `.claude/settings.json` を変えたらhome linkと内容を照合します。UIのatomic renameでhome側が実fileになっていた場合は、その変更を保全・統合してから既存配布手順で反映します。起動時cacheの変更は新しいsessionで確認します。
- `.claude/` の変更は全projectへ届きます。`<!-- CORE -->` で囲まれた保護領域（例: `.agents/skills/instruction-refactor/SKILL.md`）は明示依頼なしに変更しません。

## シェルと tmux

- `.zshrc` のPATH追加ではOS分岐を考慮します。tmux設定は `tmux source-file ~/.tmux.conf` で反映を確かめます。
