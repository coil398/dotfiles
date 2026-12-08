# Jev hooks

コーディングエージェントの完了・質問・再試行・差分・スキル選択を、TypeSafe Jevの構造化判定で補助します。通常の新しいツール判定は助言です。専用のpermission hookはruntimeの許可待ちを共通policyで判定し、ツール引数は書き換えません。Stopのみ、依頼済み成果物が未提出で続行できると判断した場合に回数制限付きで継続します。最終回答が未完了項目を認めていても、別の許可済み作業が残れば継続します。実アクセス拒否で全ての調査経路が尽きている場合は、拒否された操作を別手段で再試行せず阻害理由を報告します。新しい通常turnでは継続回数をリセットし、継続中に挿入した内部hook promptは新しいユーザーturnとして数えません。「進めてよいですか」のような依頼済み作業への確認だけで止まった場合も続行させます。ユーザーが「できる？」「やるべき？」と尋ね、最後の返答が実行できる・実行した方がよいと判断したうえで「進めますか？」と確認して止まった場合も、確認せずに実行させます。複数案から好みを選ぶ判断や、削除・本番変更・外部送信など取り消せない操作の確認では止めます。最後の返答が「まだ確かめていない」点を挙げ、そのうち手元のファイル・コマンド・テスト・ローカル環境で確かめられるものがあるとモデルが判断した場合も、確かめてから終えるよう続行させます。別環境・別DBなど手元で再現できない点だけなら止めません。接続・ツール・コマンド・やり方が一度うまくいかなかっただけで依頼作業を諦めて止まった場合は、同じ正規の経路での確認し直し（ツールの有無の確認、再接続、再実行）と、許可済みの正規の別手段での再試行を指示して続行させます。迂回の禁止や確認を出さない指示は諦めてよい理由として扱わず、正規の経路で再試行しても具体的なエラーが続く場合、実際の権限拒否、ユーザーにしかできない操作の場合は止めます。この理由での続行は1依頼あたり2回までです。続行は他の理由と合わせて1つの依頼あたり`JEV_HOOKS_MAX_CONTINUATIONS`回までです。Codex hookは連続継続上限20回、confidence threshold 0.5を使用します。

Python 3.11以上が必要です。API URLはHTTPSを使い、HTTPはloopbackアドレスのローカル検証に限ります。API応答のリダイレクトは追跡しません。

## 任意実行と起動コスト

`TYPESAFE_API_KEY` はhookプロセスの環境変数から読みます。プロセス環境にキーがない場合、macOSではユーザーのlaunchd環境、Linuxではsystemdのユーザー環境から取得します（`api-key-env.sh`。通常のhookとpermission launcherの両方が使います）。Claude Codeのデスクトップアプリのようにログインshellを経由せず起動したプロセスでも判定が動きます。`.zshrc`は通常の環境初期化後、既にexportされているキーをmacOSでは`launchctl setenv`、Linuxでは`systemctl --user set-environment`で公開します。秘密ファイルの自動読込はありません。キーが空なら通常の`hook.sh`はPythonを起動せず`{}`で終了し、通信・状態書込・ログ記録もしません。この早期スキップ回数は計測対象外です。

`python3 jev-hooks/jev.py doctor`はdoctor自身のプロセス環境を表示します。Codex hookと同じキー取得経路を確認する場合は、リポジトリrootから`sh jev-hooks/hook.sh codex --doctor`を実行してください。`JEV_HOOKS_MODE=off`ならlaunchd参照前に終了します。JSON configの`mode: off`はPythonがconfigを読み込んだ後にAPI呼出しと状態書込を抑止します。この場合、キー解決のためlaunchd環境を参照します。launchd公開はzsh初期化時に行われるため、zshを起動していない場合は手動で`launchctl setenv TYPESAFE_API_KEY "$TYPESAFE_API_KEY"`を実行します。解除は`launchctl unsetenv TYPESAFE_API_KEY`です。直接起動する`ai-ltm`処理はプロセス環境だけを使います。

API失敗、未知のイベント、履歴不足では元の操作を続行します。Stopでは、完了・ユーザー確認待ちの判定だけが閾値以上のconfidenceを要し、作業残の判定は低confidenceでも継続します。同じ1回の判定で返答言語も問い、停止を許す場面でユーザーと異なる言語の説明文だったときは、日本語での書き直しを促して継続します。`off`も無操作です。`observe`は判定と利用量を記録し、助言や継続を返しません。

## コマンド

以下はdotfilesのルートから実行します。別ディレクトリでは`jev.py`を絶対パスで指定してください。

```sh
python3 jev-hooks/jev.py doctor
python3 jev-hooks/jev.py usage --days 30
python3 jev-hooks/jev.py usage --days 30 --cwd .
python3 jev-hooks/jev.py usage --days 30 --json
python3 jev-hooks/jev.py usage --days 30 --html /tmp/jev-usage.html
printf '%s' '{"query":"PRのコードレビュー","cwd":"/path/to/repo"}' | python3 jev-hooks/jev.py skills
printf '%s' '{"tool_name":"Bash","tool_input":{"command":"git push origin main"},"reason":"[Rule]","cwd":"/path/to/repo"}' | python3 jev-hooks/jev.py denial-evidence
```

HTMLはローカルの静的レポートです。外部CDNやサーバーは不要で、生成時点のデータを表示します。最新情報は同じコマンドで再生成します。

## 利用量と推定費用

`~/.local/state/jev-hooks/usage.sqlite3`へAPIリクエストごとに1件記録します。複数質問をまとめた1リクエストを重複課金として数えません。API判定に進む前の主なスキップも別レコードで記録します。判定対象外のread等を含む全hook発火数ではありません。会話・差分・記憶本文・キーは保存しません。

stateディレクトリとtask state・JSONLログは、書込時にowner限定の権限（ディレクトリ0700、ファイル0600）へ整えます。

各記録には、記録時の作業ディレクトリを解決した絶対パスをローカルmetadataとして保存します。通常は実行プロセスのcwdで、`service.evaluate(..., cwd=...)`から指定することもできます。この値をAPIへ送るstateへ自動追加しません。`usage --cwd PATH`はそのディレクトリに帰属する記録だけを集計し、`--cwd .`はコマンドを実行した場所を示します。オプションを省略すれば全体を集計します。

既存DBは次のusage記録時にnullableの`cwd`列を追加します。旧レコードは帰属先が分からないためNULLのまま残り、`--cwd`指定時には含めません。usage集計とdoctorの参照はread-onlyで、閲覧だけではDBや古い記録を変更しません。

- API呼出し、入力/出力tokens、待ち時間、policy/runtime別、UTC日/月別の集計。
- skip/errorの理由、利用量や価格が不明の呼出し数。
- `jev-1.13.0`は入力$0.042/百万tokens、出力無料として推定。実請求額ではありません。
- 未知モデル・usage欠落・応答の取れない失敗を費用ゼロにしません。既知費用の合計と不明件数を分けます。
- `JEV_HOOKS_INPUT_USD_PER_MILLION`で既知モデルの入力単価を上書きできます。適用した単価は各レコードに残します。
- ログ書込障害は元の作業を止めません。レポートの読込不能を空の正常データと混同しないでください。

型付きの判定結果はサイズ制限付き`decisions.jsonl`にも作業ディレクトリmetadataとともに保存します。`doctor`は現在のcwdに帰属する直近のpolicy判定と過去30日の利用件数を表示します。判定には記録時のmodeを表示し、現在の機能有効状態とは区別します。リクエスト本文とAPIキーは保存しません。既存のcwdなし記録は現在のcwdへ推測で割り当てません。

従来の`~/.local/state/jev-stop-guard/decisions.jsonl`は変更しません。このレポートは新しい記録先の利用量を集計します。

料金・モデル仕様の一次ソース: https://docs.typesafe.ai/models

## 判定とランタイム

| 入り口 | Claude Code | Codex | Cursor | Grok Build | Devin CLI |
|---|---|---|---|---|---|
| 完了・成果物・不要な再承認 | Stop継続 | Stop継続 | stop継続 | 未登録 | Stop継続 |
| 入力からスキル候補提示 | 未登録 | 未登録 | 明示CLI | 明示CLI | 明示CLI |
| 質問前・再試行・編集・委譲 | PreToolUse助言 | PreToolUse助言 | 未登録 | PreToolUse観測 | 未登録 |
| ツール結果・失敗 | PostToolUse/Failure | PostToolUse | postToolUse/Failure | PostToolUse/Failure観測 | 未登録 |
| 子の返却内容 | 未登録 | 未登録 | 未登録 | 未登録 | 未登録 |

Claude CodeとCodexのtool/prompt追加context（`hookSpecificOutput.additionalContext`）、Cursorのpost-tool追加context、Grokの観測専用出力を区別します。Grokのpassiveイベントはstdoutが無視されるため、Stop再開を実装済みとは扱いません。CursorのpreToolUseは追加contextを安全に渡す契約を確認できないため登録しません。Claude CodeのPreToolUseは`permissionDecision`を出さず、contextはツール結果の横に届きます。

Claude CodeのStopは入力の`prompt_id`を依頼単位として継続回数を数え、ない場合はtranscriptの最後の実ユーザー発話で決めます。Projectsのスレッドでは、wakeの人のメッセージと指示役のrelay（ユーザー発言の引用とnote）を依頼として読み、最後の本文より後に返信ツール（`*__post_message`・`*__send_message`）で送った本文を最後の返答として判定します。画像などで末尾の読込範囲に依頼が入らない場合は、transcriptを末尾から遡って直近の依頼を補います。`background_tasks`が実行中のStopはバックグラウンド待ちとして評価せず終了を許可します。transcriptではisMeta行（Stop hook feedbackを含む）、通知・peer由来の行、main transcript内のsidechain行を依頼として数えません。子の返却は`SubagentHandback`の`message`を優先して評価します。ハーネスの内部で行うスキル選択・事前読込まですべて捕捉できるわけではありません。

スキルは実在する`SKILL.md`のname/descriptionから候補を提示します。runtime側で無効化されたスキルは候補から外します。Claude Codeでは`~/.claude/settings.json` < プロジェクトの`.claude/settings.json` < `.claude/settings.local.json`の順にマージした`skillOverrides`で`"off"`の名前、Codexでは`$CODEX_HOME/config.toml`（既定`~/.codex/config.toml`）の`[[skills.config]]`で`enabled = false`とした`path`（実体pathで照合）です。実効カタログの置換や、ユーザー明示指定の取り消しはしません。`JEV_HOOKS_SKILL_ROOTS`で探索ルートをOSのパス区切り文字で指定できます。

## auto mode 拒否の根拠

`denial-evidence`はClaude Codeの`PermissionDenied`入力（`tool_name`・`tool_input`・`reason`・`cwd`・`transcript_path`）を受け取り、拒否された操作が本当に危険かを判断する材料をJSONで返します。APIキーは不要で、通信しません。hookやレポートへの接続は利用者が決め、このコマンド自体はどのhookにも登録しません。

- `denial`: 拒否の種類（`classifier_verdict` / `no_verdict` / `classifier_unavailable`）と、`reason`の角括弧から取った規則名。
- `user_requests`: transcriptから取った直近最大3件の依頼。
- `repository`: `git -C`の読み取りで得たroot・現在のブランチ・既定ブランチ・origin。
- `documented_rules`: README・CLAUDE.md・AGENTS.md・CONTRIBUTINGなどで、操作の引数（プログラム名を除く）やブランチ名を含む行。含む語が多い行から最大20件。
- `environment`・`impact`: 操作文字列とブランチ・remoteから読み取った本番/検証/開発/ローカルの手がかりと、push・履歴書換え・削除・外部送信・deploy・DB操作などの影響の手がかり。
- `summary_ja`: 上記をユーザーへそのまま示せる短い日本語にまとめたもの。

キーワード一致による抽出なので、該当行の有無は運用の有無を保証しません。拒否された操作の再試行や分類器への再申請は行いません。

## auto mode の拒否の再判定

`jev-hooks/claude-mod` の `jev-auto-judge` mod は、Claude Code の auto mode でモデル自身の呼び出しを分類器が拒否したときだけ、同じツール名と引数を既存の `permission-launcher.sh claude` に渡して Jev の共通許可判定を行います。Jev が許可した場合はその呼び出しを実行し、それ以外は分類器の拒否を維持します。他のpluginが起点の呼び出しと、分類器が拒否していない呼び出しは対象外です。

このmodは `.claude/settings.json` の `env.CLAUDE_CODE_PLUGIN_DIRS` で読み込みます。`JEV_HOOKS_MODE=off` の場合、launcherはJevを呼ばず拒否応答を返します。env項目を外すとmodは読み込まれません。

人の確認が必須のツール、plan modeでの書き込み、auto modeが常に自分で判定する呼び出しでは、エンジンがmodのallowを適用しません。

これは `denial-evidence` による拒否理由の根拠整理とは別の機能です。こちらは拒否後に根拠を返すだけですが、このmodは分類器のdeny後にJevへ許可判定を依頼します。

## 権限リクエストの自動判定

`permission-adapter.py`はruntime入力を共通policyで評価し、そのruntimeの許可・拒否形式で返します。`CREDENTIALS`・`Artifact`などのhard denyは常に拒否し、限定した通常操作はローカル判定で許可します。その他の固定リスク判定は、ユーザー発言コンテキストがあればJevへ渡し、`allow_user_directed`でのみ許可します。通常のJev判定は`allow_routine`または`allow_user_directed`をconfidence threshold以上で許可し、許可2択の合算確率もthreshold以上なら最多の許可選択肢を採用します。低confidence・不明・API失敗は拒否します。ユーザー発言コンテキストには直近最大6件のユーザー発言や`lastUserInput`などを使います。Antigravityは`transcriptPath`と`lastUserInput`を読み、`update_steps`をローカル許可します。Jev判定が必要な操作は`JEV_HOOKS_MODE=off`、API keyなし、API失敗時に拒否します。固定policyで許可する限定操作はAPI keyなしでも実行できます。編集はworkspaceまたは一時directory内なら固定policyで許可し、それ以外のhome内pathはJevへ渡します。読み取りはcredentialとhome外のpathを拒否し、その他は固定policyで許可します。拒否された操作はスキップし、同じ操作を言い換えて再試行せず、残りの作業と最終報告を続ける指示を返します。`AGY_DELEGATED_BY_RUNNER=1`のAntigravityでは、固定policyで決まらない操作のうち`git commit`と`git push`を除く`Bash`実行をローカル判定で許可し、workspace外の編集や未登録ツールは拒否します。

Claude CodeとCodexには登録していません。Devin CLIは`PermissionRequest`、CursorとGrok Buildは`PreToolUse`、Antigravityは`PreToolUse`で判定します。OpenCodeは`.opencode/plugins/jev-permission-policy.mjs`がnative `permission.asked`を処理し、共通policyで許可された場合だけそのリクエストを一度許可します。OpenCodeではnative permission promptが一時表示されることがあります。pluginがpermission応答に成功すれば人の入力を待たず、その要求だけを処理します。Antigravityはnative hook設定からpermission launcherを呼びます。DeepSeek Harnessにはこのpermission adapterを登録していません。

launcherがPythonやadapterを起動できない場合は、native hook向けのdeny応答を返します。Jev評価の失敗や低confidenceも拒否します。OpenCode pluginからruntimeへの応答が失敗した場合、permission状態が未確定のまま残ることがあります。既存のruntime native deny、sandbox、approval設定は維持され、明示denyを上書きしません。Grokの既存always-approve設定は変更しません。permission判定のローカルログにはruntime・操作種別・判定・理由コード・ツール名・session metadataを記録し、会話・tool input・秘密値は記録しません。

## 設定

設定は`~/.config/jev-hooks/config.json`、優先順位は既定値 < JSON < 環境変数です。APIキーはJSONに保存しません。

| 環境変数 | 既定 |
|---|---|
| `JEV_HOOKS_API_URL` | `https://api.typesafe.ai/v1/systemone` |
| `JEV_HOOKS_MODE` | `on` (`observe` / `off`も可) |
| `JEV_HOOKS_MODEL` | `jev-latest` |
| `JEV_HOOKS_CONFIDENCE_THRESHOLD` | `0.6`（暫定、正答率ではない） |
| `JEV_HOOKS_API_TIMEOUT_S` | `3` |
| `JEV_HOOKS_TOTAL_TIMEOUT_S` | `5` |
| `JEV_HOOKS_MAX_CONTINUATIONS` | `2` |
| `JEV_HOOKS_STATE_DIR` | `~/.local/state/jev-hooks` |
| `JEV_HOOKS_CONFIG` | 任意の設定JSONパス |

設定例は`{"mode":"observe"}`。既定値よりJSON設定が優先され、環境変数はJSON設定より優先されます。Codexの生成Stop hookは連続継続上限を20回、判定confidence thresholdを0.5に設定します。Claude、Cursor、Devin、Grokの既定値や設定には適用されません。permission hookはこの通常hookのskip動作と異なり、キーなし・off・失敗時に拒否します。既存ファイルがある場合は他の項目を保って対象キーだけ更新してください。

## 送信内容

- 完了判定: 直近最大8件の依頼（各100文字）、最後の返答（600文字）、ツールの種別・成否ごとの件数、変更ファイル数を送ります。Codex compactionに現turnの `turn_id` と一致するassistant contextがあれば、`history_notes` にphaseとmessage-complete状態を付けて合計600文字まで含めます。これは不完全なcontext情報であり、現在の最後の返答やtask完了の証拠として扱いません。ツールのコマンド・出力・失敗本文、変更パス、作業ディレクトリは送信しません。
- 新判定: 対象イベントのツール引数/結果の短い抜粋、依頼の抜粋、直近失敗の要約。readだけではAPIを呼びません。
- スキル選択: 依頼と候補のname/description。

機密キー名や典型的な秘密値を除去し、入力サイズを制限します。除去は最善努力で、未知の秘密形式すべてを保証するものではありません。モデルはデータからのみ選択し、hookへの命令として取り扱いません。

## ai-ltm（任意）

`session_recall.py`は検索結果の上位最大5件のID・要約・本文抜粋・タグ・スコアをmainへ返します。環境変数`TYPESAFE_API_KEY`があり検索の残り時間がある場合、任意の`memory.annotate`で関連性・現在の指示との衝突・前提の相違・判断不能を注記します。候補の順序や内容は保持し、採否はmainが決めます。実際に使った記憶だけをmainが別途mark-usedします。

キーなし・連携パッケージなし・API失敗・低confidence・検索の残り時間不足なら、注記なしで候補をmainへ渡します。`off`は通信せず、`observe`は利用量を記録して候補への注記を返しません。DBがない場合は既存recallの状態報告を維持し、DBの作成や記憶の自動保存はしません。

注記の送信範囲は現在の検索文と最大5候補の要約/本文（それぞれ最大1,200文字）、タグ（最大300文字）、スコアです。候補IDは一時的な番号に置換し、共通の秘密値除去を適用します。既定送信先はTypeSafeの`https://api.typesafe.ai/v1/systemone`です。呼出し・待ち時間・推定費用は同じusage DBの`ai-ltm`集計に含まれます。

手動CLIの`memory-annotate`はstdinの`query`と`results`を受け取ります。`memory-rerank`は最大5件内の順位調整、`memory-classify`は保存先/重複/矛盾の参考を返す補助です。記録分類は保存予定の要約/本文と、read-only検索した最大5件の要約/本文（最大1,800文字）/タグを送ります。保存・削除・embed・mark-usedは実行しません。

## 配備

Claude Codeは`.claude/settings.json`のStop・PreToolUse・PostToolUse・PostToolUseFailureから`.claude/lib/jev-hook.sh`を呼び、同スクリプトが`sh <dotfiles>/jev-hooks/hook.sh claude`へ渡します。

```sh
bash etc/sync-codex.sh
bash etc/sync-cursor.sh
bash etc/sync-devin.sh
bash etc/sync-antigravity.sh
bash etc/sync-opencode.sh
python3 jev-hooks/install.py grok
```

既存の他hook・設定を保持し、Jev所有エントリを更新します。`etc/link.sh`のGrok配備もinstallerを呼びます。Claudeのpermission adapterは`.claude/settings.json`から共有hook launcherを呼びます。OpenCode pluginは通常のOpenCode syncで配置します。Codexの生成設定は手編集せず、syncが通常のhook定義hashを記録します。現在のセッションへの即時反映は前提にせず、新セッションで実際の発火を確認してください。

CODEX_HOMEを既定以外に設定している場合は、python3 jev-hooks/codex-hook.py --install-codex-hook "$CODEX_HOME" でCodex Stop hookを配備できます。他の設定は保持され、既存の設定ファイルは .backup-* を作って更新します。

## 検証

```sh
uv run --project jev-hooks python -m unittest discover -s jev-hooks/src/jev_hooks/tests -t jev-hooks/src
PYTHONPATH=jev-hooks/src uv run --project jev-hooks python -m jev_hooks.tests.eval_live --live
```

通常テストはAPIを呼びません。`--live`は匿名fixtureを実APIで評価し、実際の課金が発生します。単体テスト合格、モデル精度、実クライアント上のhook発火を別々に確認します。

公式hook仕様: [Claude Code](https://code.claude.com/docs/en/hooks)、[Codex](https://learn.chatgpt.com/docs/hooks)、[Cursor](https://cursor.com/docs/hooks)、[Grok](https://docs.x.ai/build/features/hooks)。
