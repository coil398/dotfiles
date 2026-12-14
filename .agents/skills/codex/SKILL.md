---
name: codex
description: "Codex app-serverへ相談、独立レビュー、または範囲を決めた実装を委譲する。Codexを指名した相談・実装・第二意見で使う。Codexを指名しない別アプローチや熟考には deepthink を使う。"
---

# /codex：Codex CLI への相談と実装委譲

`/codex <内容>` は、Codex CLI に第二意見（相談）または実装を依頼する入口です。どちらの場合も、呼び出し元が範囲・最終判断・受入を持ち、Codex の自己申告を受入結果へ変換しません。

## 用途別カタログ

用途の選択、Codexに依頼する作業、返却内容、必要な専門手順は[用途別カタログ](references/use-cases.md)を参照します。親は選んだ用途の節と必要な専門資料の実体絶対pathをPROMPTに含め、runner経由のCodexはその節と専門資料を自分で読みます。親のSkill読込状態はCodexへ継承されず、Codex runtimeでは共有`codex` Skill自体が無効化されるため、この明示的な受け渡しに依存します。

## 経路

- 相談・短いレビューは `SANDBOX=read-only` で runner へ委譲します。
- 実装は、ユーザーが Codex での実装を指定した場合、または親が Codex へ渡すと判断した場合に runner へ委譲します。`SANDBOX` は省略し、ユーザーの Codex 設定に従います。Claude の親は [implementation delegation の既定の実装担当](../delegation/references/implementation-delegation.md#既定の実装担当) に従います。 とくに、Luna への 1 job は 1 段（1 commit 相当の変更とその確認）に絞り、定義・設計は親が先に決め、段ごとに受け入れてから次を渡します。effort を上げて段をまとめず、原因推論や新しい計算の組み立てなど難しい作業は最初から `gpt-6.2-sol` / `high` に渡します。
- Codex runtime では本 Skill を使いません（`etc/sync-codex.sh` が無効化します）。Codex 自身の委譲は native collaboration で行います。
- 調査・仮説形成が主目的なら `/research` に接続します。
- background 完了通知が利用できる場合は、親は通知を受け取る実行方法で runner を起動し、待たずに別作業へ進みます。通知がないruntimeでは、この runner script のみを実行して結果を返す最小担当へ任せても構いません。
- 同じ `SESSION_FILE` は、前の文脈が必要な同一jobの継続にだけ使います。前の文脈が不要な別依頼は新しい thread で開始します。継続の可能性がある job では初回から未作成の `SESSION_FILE` を渡します。同じ `SESSION_FILE` を使うjobは同時に1つだけです。継続時は前のjobの `DONE_FILE` を確認してから、同じpathと新しい `RUN_ID` を渡します。
- 前のjobの最終リクエストが 150k token を超えた thread は継続せず、変更点と残作業だけを書いた新しい PROMPT で新規 thread を開始します（`codex-<RUN_ID>-events.jsonl` の最後の `thread/tokenUsage/updated` の `last.inputTokens` で確認）。

## model と effort

- 用途と標準配分の唯一の対応表は[用途別カタログ](references/use-cases.md#モデルと推論量)です。親は作業内容からその配分を選び、runnerへ渡します。runnerは値の形式だけを確認し、組合せを選び直しません。
- Codex CLIのmodel・effort catalogはAPIの`reasoning.effort`とは別です。CLIで使える値は`codex debug models`で確認し、標準配分にないeffortは明示指定がある場合だけ実際のCLI catalogで確認します。CLIにある値がAPIでも有効とは推測しません。
- `gpt-6-luna` からの引き継ぎは [implementation-delegation SSOT](../delegation/references/implementation-delegation.md#既定の実装担当) に従います。
- 定型操作にはscriptを優先し、指定手順の実行を担当に渡す場合は用途別カタログに従います。
- 使えるモデルは `codex debug models` で確認します。一覧にないモデルは CLI の更新（`codex update`）を先に確認します。
- 入力不足、要件未決定、権限、環境の問題では model を変更しません。runner は model を自動変更せず、Luna からの引き継ぎは [implementation-delegation SSOT](../delegation/references/implementation-delegation.md#既定の実装担当) の条件に従って親が判断します。
- 速さの枠は、ユーザーがその作業で Fast・Ultrafast の使用を明示的に許可した場合だけ、runner の `--service-tier` で指定します。Fast は `priority`、Ultrafast は `ultrafast` です。使える枠はモデルごとに違うので、`codex debug models` の `service_tiers` で確認します。許可が無い場合は渡さず、ユーザーの Codex 設定に従います。Codex の設定ファイル（`fast_mode`・`ultrafast_mode` など）は変えません。

## runner へ渡す入力

親は起動前に次を確定し、実在する値だけを渡します。

| 入力 | 内容 |
| --- | --- |
| `PROMPT` | 既定はfileを `--prompt-file` で渡します。runnerが保存するprompt artifactもPOSIXではmode `0600` です。`--prompt` は秘密を含まない短い問いに限ります。実装は目的・所有ファイル・変更禁止範囲・受入条件・実行する焦点を絞った確認 |
| `CWD` | 対象リポジトリの絶対 path |
| `SANDBOX` | 任意。指定時は `read-only`。実装では省略してユーザーの Codex 設定に従う |
| `SERVICE_TIER` | 任意。上の許可がある場合だけ `priority` または `ultrafast` |
| `MODEL` / `EFFORT` | 上の表から選んだ組合せ |
| `WORK_DIR` / `RUN_ID` | `WORK_DIR` は [pir2/references/sanitized-cwd.md](../pir2/references/sanitized-cwd.md) に従う絶対 path。親の `RUN_DIR` があればそれを使い、単発時は `../pir2/scripts/reserve-run-dir.sh` で確保し、同一依頼の継続では同じ `RUN_DIR` を再利用する。`RUN_ID` は一意な `[A-Za-z0-9._-]+` |
| `SESSION_FILE` | 継続の可能性がある場合に使う絶対 path。初回はfileと`.meta`の両方が未作成、継続時は両方が既存 |

PROMPT には「全文を cat/rg する」「MCP を使う」「外部状態を変更する」といった指示を含めません。

## GPTモデルへの指示

- GPTモデル（Astra・Sol・Luna など）は指示を字義どおりに実行します。PROMPT は省略せず、明示的に丁寧に書きます。
- GPTモデルは過剰設計に傾き、起こらない経路や重要でない端のケースを心配しがちです。PROMPT で現実に起こるケースと最小の変更に範囲を絞ります。
- Codex（Astra・Sol・Luna）を使う親は、依頼前の範囲制御と出力の監査に責任を持ちます。実装の受入時はテスト通過や完了申告だけで済ませず、差分の行数や構造の膨張、不要なパーサや列挙リストの増殖を確認し、過剰な変更を受け入れません。Astra・Sol の指摘も無批判に次周へ流さず、実害のある欠陥と重要でない端のケースを親が選別します。

## runner の完走と証拠

実行scriptは [`scripts/codex-run.py`](scripts/codex-run.py)、その入力・成果物・終了契約は [references/runner.md](references/runner.md) が正本です。開始済みjobは `wait_status=completed`、`done.created=true` と `EXIT` / `done.exit` / markerの一致を確認してから受け入れます。preflight拒否は `wait_status=invocation_error` でDONEなしです。workerを起動できない場合は `worker_start_failed`、`EXIT=125`、DONEなしです。timeout、supervisor異常終了、wait errorは `EXIT=null` の未完了結果として扱い、受け入れません。

Codex app-server helper はCodex app-server processへ `DOTFILES_AUTOSYNC_SKIP=1`、`CODEX_DELEGATED_BY_RUNNER=1`、`JEV_HOOKS_MODE=off` を渡します。実行中は `${XDG_STATE_HOME:-$HOME/.local/state}/dotfiles-autosync/holds/` に自分の PID を記録した hold file を保持します。session-start hook は lock 取得後に live hold があれば autosync engine を起動せず、dead hold は除去してから通常起動します。

runner script は Codex app-server の実行、長時間 job の完走・再開、job 固有の完了 marker、events、stderr、最終応答、thread/session、観測した cwd と要求入力を管理します。親はJSON要約の `EXIT`、thread_id、実行状態、証拠 path を受け取り、途中結果や存在しない結果を補いません。親が同じ Codex job を別経路で直接ポーリングしません。

timeout・親shell終了・runtimeの打ち切りでJSONを得られない場合を含む未終了jobの扱いと再開時の確認は、[references/runner.md](references/runner.md) の終了契約に従います。

runner は prompt、CWD、sandbox、scope、model、effort を親の入力から変更せず、自動 fallback、blind retry、権限昇格、approval bypass、hook trust bypass、外部送信を行いません。証拠保存先は job ごとに分け、既存の成果物を削除・上書きしません。session を継続する場合も CWD と sandbox の一致を確認し、不一致を別 session へ黙って切り替えません。

## 相談の境界と結果

相談担当は対象リポジトリを編集・作成・削除・stage・commit・push せず、破壊的 git 操作や外部・本番状態の変更を行いません。返却には `ANSWER`、`EVIDENCE`、`RISKS`、`NEXT_CHECKS` を含め、欠落情報は `BLOCKED` とします。相談結果は受入判定、レビュー結果、実装完了の証拠ではありません。

## 実装の境界と受入

- 親が計画・所有範囲・受入条件を持ち、job ごとに目的、対象版、許可・禁止ファイル、依存、受入条件、focused check を切り出します。
- 独立した job だけを別 `RUN_ID` で並列化します。同じファイル、共有契約、schema、lockfile、生成物を複数 session へ同時に割り当てず、順序依存の job は先行 diff を確認してから直列に渡します。
- Codex には commit・push、外部送信、本番操作、破壊的操作、権限昇格を許可しません。
- runner の完了前に review や受入へ進みません。親が起動前後の `git status`、対象 diff、変更ファイル、確認結果を照合し、Codex の変更申告と実差分の食い違いは原因を確認します。
- FAIL 時は親が実差分と review/test 結果から原因を特定し、影響する job だけを同じ thread の継続または新しい job として渡し直します。
- Codex が `CONSULT` で差し戻したら、親は根拠を実コードと照合して方針を決め、同じ thread の継続で次の指示を渡します。ユーザーの判断が要る論点はユーザーへ確認してから渡します。差し戻しを受けられるよう、実装 job では初回から未作成の `SESSION_FILE` を渡します。
