#!/usr/bin/env python3
"""Block the first codex-run.py invocation until its delegation scope is reviewed."""
import json
import os
import re
import shlex
import sys
from pathlib import Path


SOURCE = Path.home() / ".agents/skills/delegation/references/implementation-delegation.md"
DEFAULT_STATE = Path.home() / ".cache/agent-guards/delegation-seen.txt"
NOTICE = (
    "委譲の起動を 1 回止めた。下の規則に照らして依頼文（1 job は 1 段か、定義・設計を親が先に決めたか、"
    "難所を Sol/high へ回すべきでないか、effort を上げて段をまとめていないか）を見直し、"
    "直したうえで同じ --run-id で再実行すると通る。"
)


def invocation_key(command: str) -> str:
    marker = command.find("codex-run.py")
    tail = command[marker + len("codex-run.py"):]
    try:
        words = shlex.split(tail)
    except ValueError:
        words = tail.split()
    for option in ("--run-id", "--prompt-file"):
        for index, word in enumerate(words[:-1]):
            if word == option:
                return words[index + 1]
    for option in ("--run-id", "--prompt-file"):
        match = re.search(rf"(?:^|\s){option}\s+(['\"])(.*?)\1", tail)
        if match:
            return match.group(2)
    return command


def delegation_text() -> str:
    text = SOURCE.read_text()
    start = text.index("## 既定の実装担当")
    end = text.index("## 独立単位の並列化", start)
    return text[start:end].rstrip()


def main() -> None:
    try:
        data = json.load(sys.stdin)
    except (ValueError, TypeError):
        return
    command = data["tool_input"]["command"]
    if isinstance(command, list):
        command = " ".join(command)
    if not isinstance(command, str) or "codex-run.py" not in command or "--_worker" in command:
        return

    key = invocation_key(command)
    state = Path(os.environ.get("DELEGATION_GUARD_STATE", str(DEFAULT_STATE))).expanduser()
    state.parent.mkdir(parents=True, exist_ok=True)
    seen = state.read_text().splitlines() if state.exists() else []
    if key in seen:
        return
    with state.open("a") as handle:
        handle.write(key + "\n")

    print(NOTICE, file=sys.stderr)
    try:
        print(delegation_text(), file=sys.stderr)
    except (OSError, ValueError) as error:
        print(f"委譲規則の正本を読み出せません: {error}", file=sys.stderr)
    sys.exit(2)


if __name__ == "__main__":
    main()
