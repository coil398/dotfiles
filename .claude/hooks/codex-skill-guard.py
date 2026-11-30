#!/usr/bin/env python3
"""Require the shared codex Skill after the latest compact boundary."""
import json
import os
import re
import shlex
import sys


MESSAGE = (
    "codex-run.py を直接起動しようとした。先に Skill ツールで `codex` を読み込み、"
    "その手順（用途別カタログ・model と effort・委譲の規則）に従って依頼を書いてから起動する。"
    "要約の後は読み直す。"
)


def command_segments(command: str):
    """Yield shell command word lists, excluding here-document bodies."""
    lines = command.splitlines(keepends=True)
    kept = []
    delimiter = None
    strip_tabs = False
    for line in lines:
        if delimiter is not None:
            candidate = line.rstrip("\r\n")
            if strip_tabs:
                candidate = candidate.lstrip("\t")
            if candidate == delimiter:
                delimiter = None
            continue
        kept.append(line)
        match = re.search(r"<<(-?)\s*(?:'([^']+)'|\"([^\"]+)\"|([^\s;|&<>]+))", line)
        if match:
            strip_tabs = bool(match.group(1))
            delimiter = next(group for group in match.groups()[1:] if group is not None)

    lexer = shlex.shlex("".join(kept), posix=True, punctuation_chars=";&|\n")
    lexer.whitespace_split = True
    lexer.whitespace = " \t\r"
    lexer.commenters = ""
    words = []
    try:
        for word in lexer:
            if word in (";", "&&", "||", "|", "\n"):
                if words:
                    yield words
                    words = []
            elif word and set(word) <= set(";&|"):
                # shlex may group adjacent shell separators (for example ;\n).
                if words:
                    yield words
                    words = []
            else:
                words.append(word)
    except ValueError:
        return
    if words:
        yield words


def starts_codex_run(words: list[str]) -> bool:
    i = 0
    while i < len(words):
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", words[i]):
            i += 1
            continue
        name = os.path.basename(words[i])
        if name in {"env", "exec", "nohup", "setsid"}:
            i += 1
        elif name == "timeout":
            i += 2  # timeout's duration argument
        else:
            break
    if i >= len(words):
        return False
    executable = os.path.basename(words[i])
    if executable.endswith("codex-run.py"):
        return True
    return (re.fullmatch(r"python(?:3(?:\.\d+)?)?", executable) is not None
            and i + 1 < len(words) and words[i + 1].endswith("codex-run.py"))


def skill_loaded_after_compaction(path: str) -> bool:
    records = []
    with open(path, encoding="utf-8", errors="replace") as transcript:
        for line in transcript:
            try:
                records.append(json.loads(line))
            except json.JSONDecodeError:
                continue  # 書き込み途中の最後の行など
    last_boundary = -1
    for index, record in enumerate(records):
        if not isinstance(record, dict):
            continue
        if record.get("type") == "system" and record.get("subtype") == "compact_boundary":
            last_boundary = index
    for record in records[last_boundary + 1:]:
        if not isinstance(record, dict):
            continue
        message = record.get("message")
        if not isinstance(message, dict):
            continue
        content = message.get("content")
        if not isinstance(content, list):
            continue
        for item in content:
            if not isinstance(item, dict) or item.get("type") != "tool_use" or item.get("name") != "Skill":
                continue
            inputs = item.get("input")
            if not isinstance(inputs, dict):
                continue
            skill = inputs.get("skill")
            if isinstance(skill, str) and (skill == "codex" or skill.endswith(":codex")):
                return True
    return False


def main() -> None:
    try:
        data = json.load(sys.stdin)
    except (ValueError, TypeError):
        return
    tool_input = data.get("tool_input") or {}
    command = tool_input.get("command", "")
    if isinstance(command, list):
        command = " ".join(command)
    if not isinstance(command, str):
        return
    targeted = False
    for words in command_segments(command):
        if "--_worker" not in words and starts_codex_run(words):
            targeted = True
            break
    if not targeted:
        return
    transcript_path = data.get("transcript_path")
    if not isinstance(transcript_path, str) or not transcript_path:
        print(f"codex-skill-guard: transcript_path がありません。{MESSAGE}", file=sys.stderr)
        sys.exit(2)
    try:
        loaded = skill_loaded_after_compaction(transcript_path)
    except OSError as error:
        print(f"codex-skill-guard: transcript を読み込めません: {error}。{MESSAGE}", file=sys.stderr)
        sys.exit(2)
    if not loaded:
        print(MESSAGE, file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
