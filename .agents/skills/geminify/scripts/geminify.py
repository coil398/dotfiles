#!/usr/bin/env python3
"""Rewrite Japanese once through Gemini 3.8 Flash via the agy runner."""

from __future__ import annotations

import argparse
import base64
import json
import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

MODEL = "gemini-3.8-flash-high"
AGY_RUN = Path(__file__).resolve().parents[2] / "agy" / "scripts" / "agy-run.py"
WORK_DIR = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local" / "state")) / "geminify" / "agy-jobs"
SYSTEM_INSTRUCTION = """\
あなたは日本語の編集者です。与えられた文章を、人間が読んで自然に理解できる日本語に書き直してください。

守ること:
- 意味・事実・数値・固有名詞・コード・パス・URL・コマンドは変えない
- 情報を足さない。読みにくさの原因になる冗長な接続やメタ説明だけ整える
- AI翻訳調・硬すぎる文体・不自然な体言止めの連続を避ける
- 前置き・後書き・解説は出さない。書き直した本文だけを返す
"""


def read_source(args: argparse.Namespace) -> str:
    if args.text_b64:
        return base64.b64decode(args.text_b64).decode("utf-8")
    if args.file:
        return Path(args.file).read_text(encoding="utf-8")
    if not sys.stdin.isatty():
        return sys.stdin.read()
    raise SystemExit("対象文が空です。--text-b64、--file、または stdin を渡してください。")


def ask(prompt: str) -> str:
    """agy runnerで1 jobだけ起動し、最終応答本文を返す。"""
    WORK_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    run_id = f"geminify-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}"
    prompt_file = WORK_DIR / f"{run_id}-input.md"
    prompt_file.write_text(prompt, encoding="utf-8")
    proc = subprocess.run(
        [
            sys.executable, str(AGY_RUN),
            "--prompt-file", str(prompt_file),
            "--cwd", str(WORK_DIR),
            "--model", MODEL,
            "--mode", "plan",
            "--work-dir", str(WORK_DIR),
            "--run-id", run_id,
        ],
        capture_output=True,
        text=True,
    )
    lines = [line for line in proc.stdout.splitlines() if line.strip()]
    if not lines:
        raise SystemExit(f"agy の runner が要約を返しませんでした（exit {proc.returncode}）: {proc.stderr.strip()}")
    summary = json.loads(lines[-1])
    if summary.get("wait_status") != "completed" or summary.get("EXIT") != 0:
        raise SystemExit(f"agy の job が完了しませんでした: wait_status={summary.get('wait_status')} EXIT={summary.get('EXIT')} run_id={run_id}")
    body = (summary.get("final_response") or {}).get("body") or ""
    if not body.strip():
        raise SystemExit(f"agy の応答が空でした: run_id={run_id} warnings={summary.get('warnings')}")
    return body.strip()


def main() -> int:
    parser = argparse.ArgumentParser(description="Rewrite Japanese with Gemini 3.8 Flash via agy")
    parser.add_argument("--text-b64", help="UTF-8 source text, standard base64")
    parser.add_argument("--file", help="Path to a UTF-8 source file")
    args = parser.parse_args()

    source = read_source(args).strip()
    if not source:
        raise SystemExit("対象文が空です。")

    prompt = f"{SYSTEM_INSTRUCTION}\n\n---\n\n{source}"
    rewritten = ask(prompt)
    sys.stdout.write(rewritten if rewritten.endswith("\n") else rewritten + "\n")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except BrokenPipeError:
        raise SystemExit(0)
