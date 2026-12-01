---
name: codex
description: Codex app-serverへコード調査、相談、独立レビュー、または範囲を決めた実装を委譲する。Codexを指名した相談・実装・第二意見と、Antigravityが親のときのコード調査・実装委譲で使う。Codexを指名しない別アプローチや熟考には deepthink を使う。
---

# /codex：Codex への相談と実装委譲

共有原本 `~/.agents/skills/codex/SKILL.md` を先に読み、用途は[用途別カタログ](~/.agents/skills/codex/references/use-cases.md)で選ぶ。依頼の入力、model / effort、実行script、受入条件は共有原本と[runner reference](~/.agents/skills/codex/references/runner.md)に従う。選んだカタログ節と必要な専門資料の実体絶対pathをPROMPTへ含め、担当Codex自身が参照できるようにする。Antigravity固有の起動方式だけを本ファイルで定める。

## 起動

共有Codex runnerは `~/.agents/skills/codex/scripts/codex-run.py`。共有原本の引数を組み立て、[runner-launch手順](~/.gemini/config/plugins/dotfiles/runner-launch.md)に従って `run_command` で起動する。

## 完了通知

開始済みjobは `wait_status=completed`、`done.created=true`、`EXIT` と marker の一致を確認して受け入れる。preflight拒否は `wait_status=invocation_error` で DONE なし、worker 起動失敗は `wait_status=worker_start_failed`、`EXIT=125`、DONE なし。timeout・supervisor異常終了・wait error は `EXIT=null` で完了扱いしない。DONEの無いjobは、helper（`codex-<RUN_ID>-pid`）と監督workerのprocessが残っているかを確かめる。残っていれば未終了として扱い、その `CWD` に新しい書込みjob・レビュー・commitを割り当てない。processが残っていないと確かめられたら、成功とはみなさず、先行diffと成果物を確認してから新しい `RUN_ID` で進める。詳細は runner reference の終了契約に従う。継続的なpollはせず、再開時に `DONE_FILE` を確認する。
