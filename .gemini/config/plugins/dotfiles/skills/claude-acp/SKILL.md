---
name: claude-acp
description: Antigravity の Claude 枠が尽きたとき、Claude Code の Opus を ACP 経由の読み取り専用相談役として使う。
---

# Claude Code ACP 相談

Antigravity の Claude 枠が尽きたときにClaude CodeのOpusへ読み取り専用の相談を行う。切替条件は、`AGY_CLI_DISABLE_AUTO_UPDATE=1 agy -p "/usage" --output-format json` の `command.data.groups[]` で `name` が `Claude and GPT models` のgroupを確認し、`3p-weekly` または `3p-5h` bucketの `remaining_fraction` が `0` であること、またはAntigravity Opusのrunner jobのsummary・errに使用量の枯渇が示されること。枯渇の判定に固定エラー文字列を使わない。

## 起動

共有agy runner `~/.agents/skills/agy/scripts/agy-run.py` に次を指定する。

```text
--provider claude --model opus --effort high --mode plan
```

軽い相談では `--effort medium` を使う。`--prompt-file`、`--cwd`、`--work-dir`、`--run-id`、`--session-file` は共有agy Skillの契約に従う。起動と待機は[runner-launch手順](~/.gemini/config/plugins/dotfiles/runner-launch.md)に従う。runnerは自動でproviderを切り替えない。切替は親が判断する。Antigravity Opusの `SESSION_FILE` はClaudeで継続できないため、切替後は新しい `SESSION_FILE`（または指定なし）で始める。

## 受入

共有agy runnerの終了契約を満たし、要約の `OBSERVED_MODEL`、`OBSERVED_EFFORT`、`OBSERVED_MODE` が指定値と一致することを確認する。Claude側は利用者のClaude設定とhookを読み込むため、回答冒頭にRemote Controlの案内など無関係な行が混ざることがある。その行は回答として扱わない。

Claudeは対象リポジトリを編集・作成・削除・stage・commit・pushせず、外部状態を変更しない。返却には `ANSWER`、`EVIDENCE`、`RISKS`、`NEXT_CHECKS` を含め、欠落情報は `BLOCKED` とする。相談結果は受入判定や実装完了の証拠ではない。
