# Jev hooks

コーディングエージェントの完了・質問・再試行・差分を、TypeSafe Jevの構造化判定で補助します。ツールへの助言とAntigravityの許可判定を提供します。Stopは、現ターンを主な評価対象とし、直近4件までのユーザー依頼を文脈として扱います。作業の継続・完了判定には`remaining_work`のconfidence閾値を使い、「作業が残っている」と「検証が残っている」に答えが割れたときは、`blocker`が閾値以上のconfidenceで「進められる」なら、両方を合わせた「未完了」のconfidenceで継続を判定します。`blocker`や`offered_action`などの判定はそれぞれの閾値に従います。依頼済み成果物が未提出で続行可能と判定した場合は、回数制限付きで継続します。過去ターンの実行記録は現ターンの記録に含まれないため、現ターンのツール実行がないことだけを過去の作業の未完了根拠にしません。最終回答が未完了項目を認めていても、別の許可済み作業が残れば継続します。実アクセス拒否で全ての調査経路が尽きている場合は、拒否された操作を別手段で再試行せず阻害理由を報告します。新しい通常turnでは継続回数をリセットし、継続中に挿入した内部hook promptは新しいユーザーturnとして数えません。「進めてよいですか」のような依頼済み作業への確認だけで止まった場合も続行させます。ユーザーが「できる？」「やるべき？」と尋ね、最後の返答が実行できる・実行した方がよいと判断したうえで「進めますか？」と確認して止まった場合も、確認せずに実行させます。複数案から好みを選ぶ判断や、削除・本番変更・外部送信など取り消せない操作の確認では、閾値以上のconfidenceでユーザー選択・破壊的操作確認と判定した場合に停止を許可します。最後の返答が「まだ確かめていない」点を挙げ、そのうち手元のファイル・コマンド・テスト・ローカル環境で確かめられるものがあるとモデルが判断した場合も、確かめてから終えるよう続行させます。別環境・別DBなど手元で再現できない点だけなら止めません。接続・ツール・コマンド・やり方が一度うまくいかなかっただけで依頼作業を諦めて止まった場合は、同じ正規の経路での確認し直し（ツールの有無の確認、再接続、再実行）と、許可済みの正規の別手段での再試行を指示して続行させます。迂回の禁止や確認を出さない指示は諦めてよい理由として扱わず、正規の経路で再試行しても具体的なエラーが続く場合、実際の権限拒否、ユーザーにしかできない操作の場合は止めます。この理由での続行は1依頼あたり2回までです。続行は他の理由と合わせて1つの依頼あたり`JEV_HOOKS_MAX_CONTINUATIONS`回までです。Codex hookは連続継続上限20回、confidence threshold 0.5を使用します。

Python 3.11以上が必要です。API URLはHTTPSを使い、HTTPはloopbackアドレスのローカル検証に限ります。API応答のリダイレクトは追跡しません。

## 任意実行と起動コスト

`TYPESAFE_API_KEY` はhookプロセスの環境変数から読みます。プロセス環境にキーがない場合、macOSではユーザーのlaunchd環境、Linuxではsystemdのユーザー環境から取得します（`api-key-env.sh`。通常のhookが使います）。Claude Codeのデスクトップアプリのようにログインshellを経由せず起動したプロセスでも判定が動きます。`.zshrc`は通常の環境初期化後、既にexportされているキーをmacOSでは`launchctl setenv`、Linuxでは`systemctl --user set-environment`で公開します。秘密ファイルの自動読込はありません。キーが空なら通常の`hook.sh`はPythonを起動せず`{}`で終了し、通信・状態書込・ログ記録もしません。この早期スキップ回数は計測対象外です。

`python3 jev-hooks/jev.py doctor`はdoctor自身のプロセス環境を表示します。Codex hookと同じキー取得経路を確認する場合は、リポジトリrootから`sh jev-hooks/hook.sh codex --doctor`を実行してください。`--doctor`は`off`でも有効な設定と登録状態を表示します。通常の`hook.sh`は`JEV_HOOKS_MODE=off`ならキーの取得前に終了し、JSON configの`mode: off`ならconfigを読み込んだ後にAPI呼出しと状態書込を抑止します。この場合、キー解決のためlaunchd環境を参照します。launchd公開はzsh初期化時に行われるため、zshを起動していない場合は手動で`launchctl setenv TYPESAFE_API_KEY "$TYPESAFE_API_KEY"`を実行します。解除は`launchctl unsetenv TYPESAFE_API_KEY`です。直接起動する`ai-ltm`処理はプロセス環境だけを使います。

`left_undone`は、最終回答に挙がった失敗テスト、未修正のバグ、残った一時物、未完了の手順などを調べます。現在の権限と道具で直せる項目が1件以上あると閾値以上の確信度で判定した場合、`CONTINUE_FIX`で実際の修正と再確認を指示します。エージェントが既存の不備、CIでは再現しない、範囲外と説明しても継続の対象です。ユーザーが明示的に除外した項目は判定から外します。本番リリースや他の担当者・バックグラウンド処理の完了を待つ項目や、実際に拒否された操作しか残っていない場合は、この判定での継続は発生しません。手元での確認を指示する`CONTINUE_CHECK`でも、確認中に見つけた不備は修正してから終了します。

Stopと助言のフックは、API失敗、未知のイベント、履歴不足では元の操作を続行します。Stopでは、継続・完了のconfidence閾値判定に`remaining_work`を使います。`blocker`は、ユーザー待ちまたは作業なしとして停止するときだけ閾値以上のconfidenceを要します。ユーザー選択・破壊的操作確認による停止にも閾値以上のconfidenceを要します。同じ1回の判定で返答言語も問い、停止を許す場面でユーザーと異なる言語の説明文だったときは、日本語での書き直しを促して継続します。`off`も無操作です。`observe`は判定と利用量を記録し、助言や継続を返しません。

## コマンド

以下はdotfilesのルートから実行します。別ディレクトリでは`jev.py`を絶対パスで指定してください。

```sh
python3 jev-hooks/jev.py doctor
python3 jev-hooks/jev.py usage --days 30
python3 jev-hooks/jev.py usage --days 30 --cwd .
python3 jev-hooks/jev.py usage --days 30 --json
python3 jev-hooks/jev.py usage --days 30 --html /tmp/jev-usage.html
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

| 入り口 | Claude Code | Codex | Cursor | Grok Build | Devin CLI | Antigravity |
|---|---|---|---|---|---|---|
| 完了・成果物・不要な再承認 | Stop継続 | Stop継続 | stop継続 | 未登録 | Stop継続 | Stop継続 |
| 質問前・再試行・編集・委譲 | PreToolUse助言 | PreToolUse助言 | 未登録 | PreToolUse観測 | 未登録 | 未登録 |
| 許可判定 | PermissionRequest | 未登録 | 未登録 | 未登録 | 未登録 | PreToolUse |
| ツール結果・失敗 | PostToolUse/Failure | PostToolUse | postToolUse/Failure | PostToolUse/Failure観測 | 未登録 | 未登録 |

Claude CodeとCodexのtool/prompt追加context（`hookSpecificOutput.additionalContext`）、Cursorのpost-tool追加context、Grokの観測専用出力を区別します。Grokのpassiveイベントはstdoutが無視されるため、Stop再開を実装済みとは扱いません。CursorのpreToolUseは追加contextを安全に渡す契約を確認できないため登録しません。Claude CodeのPreToolUseは`permissionDecision`を出さず、contextはツール結果の横に届きます。

Claude CodeのStopは入力の`prompt_id`を依頼単位として継続回数を数え、ない場合はtranscriptの最後の実ユーザー発話で決めます。Projectsのスレッドでは、wakeの人のメッセージと指示役のrelay（ユーザー発言の引用とnote）を依頼として読み、最後の本文より後に返信ツール（`*__post_message`・`*__send_message`）で送った本文を最後の返答として判定します。画像などで末尾の読込範囲に依頼が入らない場合は、transcriptを末尾から遡って直近の依頼を補います。`background_tasks`が実行中のStopはバックグラウンド待ちなので、残作業があっても終了を許可し、不要な確認（`offered_action` が `asks_to_run_proposed`）で終わる返答だけを継続させます。transcriptではisMeta行（Stop hook feedbackを含む）、通知・peer由来の行、main transcript内のsidechain行を依頼として数えません。

Antigravity（`antigravity` / `agy`）のStopはtranscriptの最新ユーザー依頼でターンを識別し、モデルの返答・ツール結果・前回の継続指示以降の実行記録を完了判定に使います。`fullyIdle: false`、エラー、キャンセル、実行上限などでは判定を省略します。継続時の出力は `{"decision":"continue","reason":"..."}`、停止を許可する場合は `{}` です。

`src/jev_hooks/permission_hook.py` はClaude Code、Codex、Cursor、Devin、Grok、OpenCode、Antigravity向け許可判定の共通原本です。Antigravity固有の追加ローカル判定は定型読み取りと非委譲時の `~/.ai-runs` 編集に絞り、認証情報や `Artifact` などはハード拒否します。

AntigravityのJev判定には直前のユーザー発話と、非委譲時は直前のアシスタント文脈も渡します。`BypassSandbox: true` のコマンドも定型読み取りを除き個別解析で固定許可せず、ユーザーの文脈とともにJevが判断します。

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

設定例は`{"mode":"observe"}`。既定値よりJSON設定が優先され、環境変数はJSON設定より優先されます。Codexの生成Stop hookは連続継続上限を20回、判定confidence thresholdを0.5に設定します。Claudeのhook入口（`.claude/lib/jev-hook.sh`）は連続継続上限を5回に設定し、confidence thresholdは既定値を使います。Cursor、Devin、Grok、Antigravityは既定値を使います。既存ファイルがある場合は他の項目を保って対象キーだけ更新してください。

## 送信内容

- 完了判定: 直近最大4件の依頼（各100文字）、最後の返答（2000文字）、ツールの種別・成否ごとの件数、最後のツール実行の成否（`none` / `success` / `failure` / `unknown`）、変更ファイル数を送ります。Codex compactionに現turnの `turn_id` と一致するassistant contextがあれば、`history_notes` にphaseとmessage-complete状態を付けて合計600文字まで含めます。これは不完全なcontext情報であり、現在の最後の返答やtask完了の証拠として扱いません。ツールのコマンド・出力・失敗本文、変更パス、作業ディレクトリは送信しません。
- 新判定: 対象イベントのツール引数/結果の短い抜粋、依頼の抜粋、直近失敗の要約。readだけではAPIを呼びません。

機密キー名や典型的な秘密値を除去し、入力サイズを制限します。除去は最善努力で、未知の秘密形式すべてを保証するものではありません。モデルはデータからのみ選択し、hookへの命令として取り扱いません。

## ai-ltm（任意）

`session_recall.py`は検索結果の上位最大5件のID・要約・本文抜粋・タグ・スコアをmainへ返します。環境変数`TYPESAFE_API_KEY`があり検索の残り時間がある場合、任意の`memory.annotate`で関連性・現在の指示との衝突・前提の相違・判断不能を注記します。候補の順序や内容は保持し、採否はmainが決めます。実際に使った記憶だけをmainが別途mark-usedします。

キーなし・連携パッケージなし・API失敗・低confidence・検索の残り時間不足なら、注記なしで候補をmainへ渡します。`off`は通信せず、`observe`は利用量を記録して候補への注記を返しません。DBがない場合は既存recallの状態報告を維持し、DBの作成や記憶の自動保存はしません。

注記の送信範囲は現在の検索文と最大5候補の要約/本文（それぞれ最大1,200文字）、タグ（最大300文字）、スコアです。候補IDは一時的な番号に置換し、共通の秘密値除去を適用します。既定送信先はTypeSafeの`https://api.typesafe.ai/v1/systemone`です。呼出し・待ち時間・推定費用は同じusage DBの`ai-ltm`集計に含まれます。

手動CLIの`memory-annotate`はstdinの`query`と`results`を受け取ります。`memory-rerank`は最大5件内の順位調整、`memory-classify`は保存先/重複/矛盾の参考を返す補助です。記録分類は保存予定の要約/本文と、read-only検索した最大5件の要約/本文（最大1,800文字）/タグを送ります。保存・削除・embed・mark-usedは実行しません。

## 配備

Claude Codeは`.claude/settings.json`のStop・PreToolUse・PostToolUse・PostToolUseFailure・PermissionRequestから`.claude/lib/jev-hook.sh`を呼び、同スクリプトが`sh <dotfiles>/jev-hooks/hook.sh claude`へ渡します。

Claude CodeのPermissionRequestは `Bash|Monitor|Edit|Write|MultiEdit|NotebookEdit|WebFetch|mcp__.*` をmatcherにし、承認ダイアログを出さず共通許可判定の `allow` または理由付き `deny` を返します。複合Bashコマンドは分解して実行し直すよう伝えて拒否します。それ以外はローカル規則とJev判定を使い、`off`と`observe`では何も返しません。

```sh
bash etc/sync-codex.sh
bash etc/sync-cursor.sh
bash etc/sync-devin.sh
python3 jev-hooks/install.py grok
```

既存の他hook・設定を保持し、Jev所有エントリを更新します。`etc/link.sh`のGrok配備もinstallerを呼びます。Codexの生成設定は手編集せず、syncが通常のhook定義hashを記録します。現在のセッションへの即時反映は前提にせず、新セッションで実際の発火を確認してください。

Antigravityはrepo管理の `.gemini/config/hooks.json` を `etc/link.sh` が `~/.gemini/config/hooks.json` へsymlink配置します。`python3 jev-hooks/install.py antigravity` はsymlinkを解決してrepoのファイルを更新します。`jev-stop-guard` は `Stop` から `jev-hook.sh` を、`jev-permission-policy` は `PreToolUse` から `permission-launcher.sh` を呼びます。`--check` で両方の登録を確認し、`--uninstall` で両方を削除します。ほかのトップレベルキーは保持されます。

CODEX_HOMEを既定以外に設定している場合は、python3 jev-hooks/codex-hook.py --install-codex-hook "$CODEX_HOME" でCodex Stop hookを配備できます。他の設定は保持され、既存の設定ファイルは .backup-* を作って更新します。

## 検証

```sh
uv run --project jev-hooks python -m unittest discover -s jev-hooks/src/jev_hooks/tests -t jev-hooks/src
PYTHONPATH=jev-hooks/src uv run --project jev-hooks python -m jev_hooks.tests.eval_live --live
```

通常テストはAPIを呼びません。`--live`は匿名fixtureを実APIで評価し、実際の課金が発生します。単体テスト合格、モデル精度、実クライアント上のhook発火を別々に確認します。

公式hook仕様: [Claude Code](https://code.claude.com/docs/en/hooks)、[Codex](https://learn.chatgpt.com/docs/hooks)、[Cursor](https://cursor.com/docs/hooks)、[Grok](https://docs.x.ai/build/features/hooks)。
