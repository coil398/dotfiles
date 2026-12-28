# Runner の起動と受け取り

共有 `/codex` runner と共有 agy runner は `run_command` で起動する。`CommandLine` は `python3 <script の絶対path> <引数>` とする。runnerはnetwork接続と `~/.ai-runs`、`~/.codex` などへの書込みを行う。

`WaitMsBeforeAsync` は数秒に設定してrunnerをbackground taskへ移し、`IsDaemon: false` のまま `NotificationTimeoutSeconds` を必ず設定する。完了は `Task id "<id>" finished with result:` で始まるsystem messageで受け取り、本文にあるrunnerの1行JSON要約を読む。`WaitMsBeforeAsync` 内に終わった場合（preflight拒否や起動失敗など）は、`run_command` の戻り値にあるJSON要約を読む。

`NotificationTimeoutSeconds` で起こされた時点で完了通知がまだない場合は、対象 `RUN_ID` の `DONE_FILE` があるかと、各runnerの終了契約が定めるprocessが残っているかだけを確認する。processが残っていれば未終了として完了通知を待ち、確認を繰り返さない。logのtailで進捗を追わず、同じjobを再起動しない。

受入判定は各runnerの終了契約に従う。`wait_status=completed`、`done.created=true`、`EXIT` とDONE markerの値が一致することを確認する。agy runnerでは要約の `warnings` と `OBSERVED_*` の値も確認する。未完了結果は `EXIT=null` として扱い、完了として受け入れない。
