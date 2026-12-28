#!/usr/bin/env bash
# Contract test for .agents/skills/agy/scripts/agy-run.py using fake ACP servers.
# It never starts real CLIs or touches the network.
set -euo pipefail

DOT_DIR="$(cd -P "$(dirname "$0")/.." && pwd)"
RUNNER="${DOT_DIR}/.agents/skills/agy/scripts/agy-run.py"
TEST_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/agy-run-test.XXXXXX")"
TEST_ROOT="$(cd -P "$TEST_ROOT" && pwd)"
trap 'rm -rf "$TEST_ROOT"' EXIT

timeout 300 python3 - "$RUNNER" "$TEST_ROOT" <<'PY'
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

runner = sys.argv[1]
root = Path(sys.argv[2])
bin_dir = root / "bin"
bin_dir.mkdir()
cwd = root / "repo"
cwd.mkdir()
work = root / "jobs"
record = root / "fake-record.jsonl"

fake = bin_dir / "agy"
fake.write_text(r'''#!/usr/bin/env python3
import json, os, subprocess, sys, time
record = os.environ["FAKE_AGY_RECORD"]
scenario = os.environ.get("FAKE_AGY_SCENARIO", "ok")

def out(message):
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()

def note(**values):
    with open(record, "a") as stream:
        stream.write(json.dumps(values) + "\n")

def update(update_kind, **fields):
    out({"jsonrpc": "2.0", "method": "session/update",
         "params": {"sessionId": "s1", "update": {"sessionUpdate": update_kind, **fields}}})

assert sys.argv[1:3] == ["acp", "--add-dir"], sys.argv
note(event="start", argv=sys.argv[1:], cwd=os.getcwd(), autosync_skip=os.environ.get("DOTFILES_AUTOSYNC_SKIP"),
     delegated=os.environ.get("AGY_DELEGATED_BY_RUNNER"))
config = {"model": "gemini-4-carbon", "thought_level": "medium", "mode": "default"}
for line in sys.stdin:
    message = json.loads(line)
    method = message.get("method")
    params = message.get("params", {})
    if method is None:
        note(event="client_response", result=message.get("result"))
        continue
    if method == "initialize":
        result = {"protocolVersion": 1, "agentInfo": {"name": "fake", "version": "0.0.1"}}
    elif method == "session/new":
        note(event="session_new", cwd=params.get("cwd"))
        result = {"sessionId": "sess-1"}
    elif method == "session/load":
        note(event="session_load", sessionId=params.get("sessionId"))
        update("agent_message_chunk", content={"type": "text", "text": "OLD-HISTORY"})
        result = {}
    elif method == "session/set_model":
        name, _, level = params["modelId"].rpartition("-")
        config.update(model=name, thought_level=level)
        result = {}
        out({"jsonrpc": "2.0", "id": message["id"], "result": result})
        update("config_option_update",
               configOptions=[{"id": k, "currentValue": v} for k, v in config.items()])
        continue
    elif method == "session/set_mode":
        config["mode"] = params["modeId"]
        out({"jsonrpc": "2.0", "id": message["id"], "result": {}})
        update("config_option_update",
               configOptions=[{"id": k, "currentValue": v} for k, v in config.items()])
        continue
    elif method == "session/prompt":
        note(event="prompt", text=params["prompt"][0]["text"])
        update("tool_call", toolCallId="t1", name="read_file", kind="read", status="in_progress")
        update("tool_call_update", toolCallId="t1", status="completed")
        if scenario == "die":
            sys.exit(1)
        if scenario == "refusal":
            out({"jsonrpc": "2.0", "id": message["id"], "result": {"stopReason": "refusal"}})
            continue
        if scenario == "rpc_error_secret":
            out({"jsonrpc": "2.0", "id": message["id"], "error": {
                "code": -32000,
                "message": "auth failed: Bearer sk-secret-123 api_key: secret-456 API key: secret-789 token = tok-111 secret: sec-222 password=pw-333",
            }})
            continue
        if scenario == "spawn_child":
            child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
            child_pid_file = os.environ["FAKE_CHILD_PID_FILE"]
            tmp = child_pid_file + ".tmp"
            with open(tmp, "w") as stream:
                stream.write(f"{child.pid}\n")
            os.replace(tmp, child_pid_file)
            time.sleep(60)
            result = {"stopReason": "end_turn"}
            out({"jsonrpc": "2.0", "id": message["id"], "result": result})
            continue
        if scenario == "permission":
            out({"jsonrpc": "2.0", "id": 900, "method": "session/request_permission",
                 "params": {"sessionId": "s1",
                            "toolCall": {"name": "run_command", "kind": "execute"},
                            "options": [{"optionId": "allow", "kind": "allow_once"},
                                        {"optionId": "deny", "kind": "reject_once"}]}})
            reply = json.loads(sys.stdin.readline())
            note(event="permission_reply", reply=reply.get("result"))
        else:
            update("agent_message_chunk", content={"type": "text", "text": "an"})
            update("agent_message_chunk", content={"type": "text", "text": "swer"})
        result = {"stopReason": "end_turn", "usage": {"totalTokens": 7}}
    else:
        out({"jsonrpc": "2.0", "id": message["id"], "error": {"code": -32601, "message": method}})
        continue
    out({"jsonrpc": "2.0", "id": message["id"], "result": result})
''')
fake.chmod(0o700)
npx = bin_dir / "npx"
npx.write_text(r'''#!/usr/bin/env python3
import json, os, sys
record = os.environ["FAKE_AGY_RECORD"]
scenario = os.environ["FAKE_CLAUDE_SCENARIO"]

def out(message):
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()

def note(**values):
    with open(record, "a") as stream:
        stream.write(json.dumps(values) + "\n")

def update(update_kind, **fields):
    out({"jsonrpc": "2.0", "method": "session/update",
         "params": {"sessionId": "s1", "update": {"sessionUpdate": update_kind, **fields}}})

assert sys.argv[1:] == ["-y", "@agentclientprotocol/claude-agent-acp@0.113.0"], sys.argv
note(event="claude_start", argv=sys.argv[1:], cwd=os.getcwd(),
     delegated=os.environ.get("AGY_DELEGATED_BY_RUNNER"),
     anthropic_api_key=os.environ.get("ANTHROPIC_API_KEY"),
     anthropic_auth_token=os.environ.get("ANTHROPIC_AUTH_TOKEN"),
     claude_oauth_token=os.environ.get("CLAUDE_CODE_OAUTH_TOKEN"))
config = {"model": "default", "effort": "default", "mode": "auto"}
for line in sys.stdin:
    message = json.loads(line)
    method = message.get("method")
    if method is None:
        continue
    params = message["params"]
    note(event="claude_request", method=method, params=params)
    if method == "initialize":
        result = {"protocolVersion": 1, "agentInfo": {"name": "@agentclientprotocol/claude-agent-acp", "version": "0.113.0"}}
    elif method == "session/new":
        result = {"sessionId": "claude-sess-1", "configOptions": [
            {"id": key, "currentValue": value} for key, value in config.items()]}
    elif method == "session/load":
        update("agent_message_chunk", content={"type": "text", "text": "OLD-HISTORY"})
        result = {"configOptions": [
            {"id": key, "currentValue": value} for key, value in config.items()]}
    elif method == "session/set_config_option":
        key = params["configId"]
        value = params["value"]
        config[key] = "low" if scenario == "effort_mismatch" and key == "effort" else value
        result = {"configOptions": [
            {"id": k, "currentValue": v} for k, v in config.items()]}
        if key == "mode":
            update("current_mode_update", currentModeId=config["mode"])
    elif method == "session/prompt":
        note(event="claude_prompt", text=params["prompt"][0]["text"])
        update("agent_message_chunk", content={"type": "text", "text": "claude answer"})
        result = {"stopReason": "end_turn", "usage": {"totalTokens": 3}}
    else:
        out({"jsonrpc": "2.0", "id": message["id"],
             "error": {"code": -32601, "message": method}})
        continue
    out({"jsonrpc": "2.0", "id": message["id"], "result": result})
''')
npx.chmod(0o700)

devin = bin_dir / "devin"
devin.write_text(r'''#!/usr/bin/env python3
import json, os, sys
record = os.environ["FAKE_AGY_RECORD"]
scenario = os.environ.get("FAKE_DEVIN_SCENARIO", "ok")

def out(message):
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()

def note(**values):
    with open(record, "a") as stream:
        stream.write(json.dumps(values) + "\n")

assert sys.argv[1:] == ["acp"], sys.argv
note(event="devin_start", argv=sys.argv[1:], cwd=os.getcwd(),
     acp_backend=os.environ.get("ACP_BACKEND"),
     delegated=os.environ.get("AGY_DELEGATED_BY_RUNNER"),
     autosync_skip=os.environ.get("DOTFILES_AUTOSYNC_SKIP"))
config = {"model": "default", "mode": "ask"}
for line in sys.stdin:
    message = json.loads(line)
    method = message.get("method")
    if method is None:
        continue
    params = message["params"]
    note(event="devin_request", method=method, params=params)
    if method == "initialize":
        result = {"protocolVersion": 1, "agentInfo": {"name": "devin", "version": "0.0.1"}}
    elif method == "session/new":
        result = {"sessionId": "devin-sess-1"}
    elif method == "session/load":
        out({"jsonrpc": "2.0", "method": "session/update",
             "params": {"sessionId": params.get("sessionId"), "update": {
                 "sessionUpdate": "agent_message_chunk",
                 "content": {"type": "text", "text": "OLD-HISTORY"}}}})
        result = {}
    elif method == "session/set_config_option":
        key = params["configId"]
        value = params["value"]
        config[key] = "ask" if scenario == "mode_mismatch" and key == "mode" else value
        result = {"configOptions": [
            {"id": k, "currentValue": v} for k, v in config.items()]}
    elif method == "session/prompt":
        note(event="devin_prompt", text=params["prompt"][0]["text"])
        out({"jsonrpc": "2.0", "method": "session/update",
             "params": {"sessionId": "devin-sess-1", "update": {
                 "sessionUpdate": "agent_message_chunk",
                 "content": {"type": "text", "text": "devin answer"}}}})
        result = {"stopReason": "end_turn", "usage": {"totalTokens": 4}}
    else:
        out({"jsonrpc": "2.0", "id": message["id"],
             "error": {"code": -32601, "message": method}})
        continue
    out({"jsonrpc": "2.0", "id": message["id"], "result": result})
''')
devin.chmod(0o700)

opencode = bin_dir / "opencode"
opencode.write_text(r'''#!/usr/bin/env python3
import json, os, sys
record = os.environ["FAKE_AGY_RECORD"]
scenario = os.environ.get("FAKE_OPENCODE_SCENARIO", "ok")

def out(message):
    sys.stdout.write(json.dumps(message) + "\n")
    sys.stdout.flush()

def note(**values):
    with open(record, "a") as stream:
        stream.write(json.dumps(values) + "\n")

assert sys.argv[1:] == ["acp"], sys.argv
note(event="opencode_start", argv=sys.argv[1:], cwd=os.getcwd(),
     acp_backend=os.environ.get("ACP_BACKEND"),
     delegated=os.environ.get("AGY_DELEGATED_BY_RUNNER"),
     autosync_skip=os.environ.get("DOTFILES_AUTOSYNC_SKIP"),
     anthropic_api_key=os.environ.get("ANTHROPIC_API_KEY"),
     anthropic_auth_token=os.environ.get("ANTHROPIC_AUTH_TOKEN"))
config = {"model": "default", "mode": "plan"}
has_effort = False
for line in sys.stdin:
    message = json.loads(line)
    method = message.get("method")
    if method is None:
        continue
    params = message["params"]
    note(event="opencode_request", method=method, params=params)
    if method == "initialize":
        result = {"protocolVersion": 1, "agentInfo": {"name": "opencode", "version": "0.0.1"}}
    elif method == "session/new":
        result = {"sessionId": "opencode-sess-1"}
    elif method == "session/load":
        out({"jsonrpc": "2.0", "method": "session/update",
             "params": {"sessionId": params.get("sessionId"), "update": {
                 "sessionUpdate": "agent_message_chunk",
                 "content": {"type": "text", "text": "OLD-HISTORY"}}}})
        result = {}
    elif method == "session/set_config_option":
        key = params["configId"]
        value = params["value"]
        config[key] = value
        if key == "effort":
            has_effort = True
        if scenario == "no_variant_stale" and key == "model":
            out({"jsonrpc": "2.0", "method": "session/update",
                 "params": {"sessionId": "opencode-sess-1", "update": {
                     "sessionUpdate": "config_option_update",
                     "configOptions": [
                         "malformed",
                         {"id": "mode", "currentValue": None},
                         {"id": "effort", "currentValue": "high"},
                     ]}}})
        opts = [
            {"id": "model", "currentValue": config["model"]},
            {"id": "mode", "currentValue": config["mode"]},
        ]
        if scenario == "with_variant":
            opts.append({"id": "effort", "currentValue": config.get("effort", "medium")})
        elif scenario == "ok" and has_effort:
            opts.append({"id": "effort", "currentValue": config["effort"]})
        result = {"configOptions": opts}
    elif method == "session/prompt":
        note(event="opencode_prompt", text=params["prompt"][0]["text"])
        out({"jsonrpc": "2.0", "method": "session/update",
             "params": {"sessionId": "opencode-sess-1", "update": {
                 "sessionUpdate": "agent_message_chunk",
                 "content": {"type": "text", "text": "opencode answer"}}}})
        result = {"stopReason": "end_turn", "usage": {"totalTokens": 5}}
    else:
        out({"jsonrpc": "2.0", "id": message["id"],
             "error": {"code": -32601, "message": method}})
        continue
    out({"jsonrpc": "2.0", "id": message["id"], "result": result})
''')
opencode.chmod(0o700)

prompt_file = root / "prompt.md"
prompt_file.write_text("question body\n")

def run(run_id, *extra, scenario="ok", path=None, mode="plan", model="gemini-4-carbon-high",
        extra_env=None):
    env = dict(os.environ)
    env.update(FAKE_AGY_RECORD=str(record), FAKE_AGY_SCENARIO=scenario,
               PATH=path if path is not None else f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
               XDG_STATE_HOME=str(root / "state"))
    if extra_env:
        env.update(extra_env)
    proc = subprocess.run(
        [sys.executable, runner, "--prompt-file", str(prompt_file), "--cwd", str(cwd),
         "--model", model, "--mode", mode, "--work-dir", str(work), "--run-id", run_id, *extra],
        env=env, text=True, capture_output=True, timeout=60, cwd=str(cwd))
    lines = proc.stdout.strip().splitlines()
    assert len(lines) == 1, (proc.stdout, proc.stderr)
    return proc.returncode, json.loads(lines[0])

def records():
    return [json.loads(line) for line in record.read_text().splitlines()]

def check(name, condition, detail=""):
    if not condition:
        print(f"FAIL {name}: {detail}")
        sys.exit(1)
    print(f"PASS {name}")

# 1. new session completes with observed values and the agy process cwd.
code, s = run("one")
check("new session completes", code == 0 and s["wait_status"] == "completed"
      and s["done"] == {"path": s["done"]["path"], "created": True, "exit": 0}, s)
check("final response", s["final_response"]["body"] == "answer", s["final_response"])
check("observed config", s["OBSERVED_MODEL"] == "gemini-4-carbon"
      and s["OBSERVED_THOUGHT_LEVEL"] == "high" and s["OBSERVED_MODE"] == "plan"
      and s["MODEL_MATCH_STATUS"] == "match" and s["MODE_MATCH_STATUS"] == "match", s)
check("tool calls counted", s["run"]["tool_call_count"] == 1 and s["warnings"] == [], s)
start = [r for r in records() if r["event"] == "start"][-1]
check("process cwd and env", start["cwd"] == str(cwd) and start["autosync_skip"] == "1"
      and start["delegated"] is None, start)
skills_root = str(Path(runner).absolute().parent.parent.parent)
check("agy receives shared skills directory",
      start["argv"] == ["acp", "--add-dir", skills_root], start["argv"])
prompt_text = [r for r in records() if r["event"] == "prompt"][-1]["text"]
check("delegation prefix", prompt_text.startswith("【runner から委譲された実行者")
      and "plan mode を終了しないでください（`exit_plan_mode` を呼ばない）。" in prompt_text
      and "plan mode ではコマンド実行（`run_command`）は承認されず拒否されるため、ファイルはファイル読み取り tool で読み、コマンドの実行結果が必要なら回答本文で親に依頼してください。" in prompt_text
      and prompt_text.endswith("question body\n"), prompt_text[:80])
artifacts = [p.name for p in work.iterdir() if p.name.startswith("agy-one-")]
check("artifacts", len(artifacts) == 9, sorted(artifacts))

# 2. the same RUN_ID is refused before start.
code, s = run("one")
check("run id collision", code == 2 and s["wait_status"] == "invocation_error"
      and s["done"]["created"] is False, s)

# 3. permission requests are rejected and surfaced.
code, s = run("perm", scenario="permission", mode="auto", model="gemini-helium-xhigh")
auto_start = [r for r in records() if r["event"] == "start"][-1]
check("auto mode sets delegated env", auto_start["autosync_skip"] == "1"
      and auto_start["delegated"] == "1", auto_start)
reply = [r for r in records() if r["event"] == "permission_reply"][-1]["reply"]
check("permission rejected", reply == {"outcome": {"outcome": "selected", "optionId": "deny"}}, reply)
check("permission surfaced", code == 0 and "permission_rejected" in s["warnings"]
      and "empty_final_response" in s["warnings"]
      and s["run"]["permission_rejected"] == [{"tool": "run_command", "kind": "execute"}], s)

# 4. session continuation loads the saved session and ignores replayed history.
session = root / "sessions" / "nested" / "thread"
code, s = run("s1", "--session-file", str(session))
check("session saved", code == 0 and oct(session.parent.stat().st_mode & 0o777) == "0o700" and session.read_text() == "sess-1\n"
      and Path(str(session) + ".meta").read_text() == f"CWD={cwd}\nMODE=plan\nPROVIDER=agy\n", s)
code, s = run("s2", "--session-file", str(session))
loads = [r for r in records() if r["event"] == "session_load"]
check("session loaded", code == 0 and loads and loads[-1]["sessionId"] == "sess-1", s)
check("history excluded", s["final_response"]["body"] == "answer", s["final_response"])

# 5. a session recorded for another mode is refused.
code, s = run("s3", "--session-file", str(session), mode="auto")
check("session meta mismatch", code == 2 and s["wait_status"] == "invocation_error", s)

# 6. a missing agy CLI is an invocation error without DONE.
empty = root / "empty-bin"
empty.mkdir()
code, s = run("missing", path=str(empty))
check("agy missing", code == 5 and s["wait_status"] == "invocation_error"
      and s["done"]["created"] is False, s)
# 7. invalid arguments still return one JSON line.
proc = subprocess.run([sys.executable, runner, "--mode", "read-only"], text=True,
                      capture_output=True, timeout=60, cwd=str(cwd))
s = json.loads(proc.stdout.strip())
check("invalid arguments", proc.returncode == 2 and s["wait_status"] == "invocation_error"
      and s["done"]["created"] is False, proc.stdout)

# 8. agy dying mid-turn and a non end_turn stop reason are failures with DONE.
code, s = run("die", scenario="die")
check("agy exit is EXIT 4", code == 4 and s["wait_status"] == "completed"
      and s["done"]["exit"] == 4 and s["run"]["failure"], s)
code, s = run("refusal", scenario="refusal")
check("non end_turn is EXIT 3", code == 3 and s["stop_reason"] == "refusal"
      and s["done"]["exit"] == 3, s)

# 9. Claude ACP uses config options in order and has its own artifact prefix.
os.environ["FAKE_CLAUDE_SCENARIO"] = "ok"
code, s = run("claude-ok", "--provider", "claude", "--effort", "high", model="opus")
check("claude completes", code == 0 and s["wait_status"] == "completed"
      and s["OBSERVED_MODEL"] == "opus" and s["OBSERVED_EFFORT"] == "high"
      and s["OBSERVED_MODE"] == "plan"
      and s["OBSERVED_SOURCE"] == "acp.session/set_config_option", s)
claude_request_records = [r for r in records() if r.get("event") == "claude_request"]
claude_requests = [r["method"] for r in claude_request_records]
claude_config_ids = [r["params"]["configId"] for r in claude_request_records
                     if r["method"] == "session/set_config_option"]
check("claude config order", claude_config_ids == ["model", "effort", "mode"]
      and "session/set_model" not in claude_requests, claude_request_records)
claude_session_new = next(r["params"] for r in claude_request_records
                          if r["method"] == "session/new")
check("claude disables Remote Control at startup",
      claude_session_new.get("_meta") == {
          "claudeCode": {"options": {"settings": {"remoteControlAtStartup": False}}}
      }, claude_session_new)
claude_prompt = [r for r in records() if r.get("event") == "claude_prompt"][-1]["text"]
check("claude prefix and artifacts", claude_prompt.startswith("【runner から委譲された実行者")
      and "Agent tool・サブエージェント・Task を起動しない" in claude_prompt
      and "codex・agy・claude など別 AI CLI" in claude_prompt
      and len([p for p in work.iterdir() if p.name.startswith("claude-claude-ok-")]) == 9,
      claude_prompt[:120])

# Claude auto mode configures ACP auto and receives the implementation prefix without agy delegation env.
code, s = run("claude-auto", "--provider", "claude", "--effort", "high",
              mode="auto", model="sonnet")
check("claude auto completes", code == 0 and s["wait_status"] == "completed"
      and s["OBSERVED_MODEL"] == "sonnet" and s["OBSERVED_EFFORT"] == "high"
      and s["OBSERVED_MODE"] == "auto", s)
claude_auto_requests = [r for r in records() if r.get("event") == "claude_request"]
claude_auto_modes = [r["params"]["value"] for r in claude_auto_requests
                     if r["method"] == "session/set_config_option"
                     and r["params"]["configId"] == "mode"]
claude_auto_prompt = [r for r in records() if r.get("event") == "claude_prompt"][-1]["text"]
claude_auto_start = [r for r in records() if r.get("event") == "claude_start"][-1]
check("claude auto mode and prefix", claude_auto_modes[-1:] == ["auto"]
      and "依頼で指定された範囲のファイルだけを編集し、commit・push・stage はしないでください。"
      in claude_auto_prompt
      and "plan mode のため workspace のファイルを編集せず" not in claude_auto_prompt,
      claude_auto_prompt[:250])
check("claude auto omits agy delegated env", claude_auto_start["delegated"] is None,
      claude_auto_start)

# Claude default mode is used for read-only investigation and is passed through ACP unchanged.
code, s = run("claude-default", "--provider", "claude", "--effort", "high",
              mode="default", model="haiku")
check("claude default completes", code == 0 and s["wait_status"] == "completed"
      and s["OBSERVED_MODEL"] == "haiku" and s["OBSERVED_EFFORT"] == "high"
      and s["OBSERVED_MODE"] == "default", s)
claude_default_requests = [r for r in records() if r.get("event") == "claude_request"]
claude_default_modes = [r["params"]["value"] for r in claude_default_requests
                        if r["method"] == "session/set_config_option"
                        and r["params"]["configId"] == "mode"]
claude_default_prompt = [r for r in records() if r.get("event") == "claude_prompt"][-1]["text"]
check("claude default mode and read-only prefix", claude_default_modes[-1:] == ["default"]
      and "読み取り調査の依頼です。ファイルを編集せず、読み取りと読み取り専用のコマンドで調べ、結果を本文で返してください。編集など承認が要る操作は拒否されます。"
      in claude_default_prompt, claude_default_prompt[:300])

# 10. A config mismatch fails before sending a prompt.
before_prompts = len([r for r in records() if r.get("event") == "claude_prompt"])
os.environ["FAKE_CLAUDE_SCENARIO"] = "effort_mismatch"
env = dict(os.environ)
env.update(FAKE_AGY_RECORD=str(record), PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
           XDG_STATE_HOME=str(root / "state"))
proc = subprocess.run([sys.executable, runner, "--prompt-file", str(prompt_file), "--cwd", str(cwd),
                       "--provider", "claude", "--model", "opus", "--effort", "high", "--mode", "plan",
                       "--work-dir", str(work), "--run-id", "claude-mismatch"],
                      env=env, text=True, capture_output=True, timeout=60, cwd=str(cwd))
lines = proc.stdout.strip().splitlines()
check("claude mismatch fails before prompt", proc.returncode != 0 and len(lines) == 1
      and "effort config option mismatch" in json.loads(lines[0])["run"]["failure"]
      and len([r for r in records() if r.get("event") == "claude_prompt"]) == before_prompts,
      proc.stdout)

# 11. Provider-specific validation rejects invalid combinations before launch.
os.environ["FAKE_CLAUDE_SCENARIO"] = "ok"
def rejected_before_launch(run_id, *extra, mode="plan", model="opus"):
    before = len([r for r in records() if r.get("event") == "claude_start"])
    code, result = run(run_id, *extra, mode=mode, model=model)
    after = len([r for r in records() if r.get("event") == "claude_start"])
    return code == 2 and result["wait_status"] == "invocation_error" and before == after, result

check("claude effort required", rejected_before_launch("claude-no-effort", "--provider", "claude")[0])
check("claude rejects invalid mode",
      rejected_before_launch("claude-invalid-mode", "--provider", "claude",
                             "--effort", "high", mode="read-only")[0])
code, result = run("agy-default-invalid", mode="default")
check("agy rejects default mode", code == 2 and result["wait_status"] == "invocation_error", result)
code, result = run("agy-effort-invalid", "--effort", "high")
check("agy rejects effort", code == 2 and result["wait_status"] == "invocation_error", result)
check("claude rejects default effort",
      rejected_before_launch("claude-default-effort", "--provider", "claude",
                             "--effort", "default")[0])

# 12. Devin ACP maps auto->bypass, strips ACP_BACKEND, and uses devin-* artifacts.
code, s = run("devin-plan", "--provider", "devin", mode="plan", model="swe-2-high",
              extra_env={"ACP_BACKEND": "host-backend", "FAKE_DEVIN_SCENARIO": "ok"})
devin_start = [r for r in records() if r.get("event") == "devin_start"][-1]
devin_reqs = [r for r in records() if r.get("event") == "devin_request"]
devin_config_ids = [r["params"]["configId"] for r in devin_reqs
                    if r["method"] == "session/set_config_option"]
check("devin plan completes", code == 0 and s["PROVIDER"] == "devin"
      and s["OBSERVED_MODEL"] == "swe-2-high" and s["OBSERVED_MODE"] == "plan"
      and s["MODE_MATCH_STATUS"] == "match"
      and s["OBSERVED_SOURCE"] == "acp.session/set_config_option"
      and "OBSERVED_EFFORT" not in s, s)
check("devin config order and ACP_BACKEND stripped",
      devin_config_ids == ["model", "mode"] and devin_start["acp_backend"] is None
      and devin_start["delegated"] is None and devin_start["autosync_skip"] == "1",
      (devin_config_ids, devin_start))
check("devin artifacts",
      len([p for p in work.iterdir() if p.name.startswith("devin-devin-plan-")]) == 9,
      [p.name for p in work.iterdir() if p.name.startswith("devin-devin-plan-")])

before_devin_reqs = len(devin_reqs)
code, s = run("devin-auto", "--provider", "devin", mode="auto", model="swe-2-high",
              extra_env={"ACP_BACKEND": "host-backend", "FAKE_DEVIN_SCENARIO": "ok"})
devin_auto_start = [r for r in records() if r.get("event") == "devin_start"][-1]
devin_auto_reqs = [r for r in records() if r.get("event") == "devin_request"][before_devin_reqs:]
devin_auto_mode = [r["params"]["value"] for r in devin_auto_reqs
                   if r["method"] == "session/set_config_option" and r["params"]["configId"] == "mode"]
devin_auto_prompt = [r for r in records() if r.get("event") == "devin_prompt"][-1]["text"]
check("devin auto maps to bypass", code == 0 and devin_auto_mode == ["bypass"]
      and s["OBSERVED_MODE"] == "bypass" and s["MODE_MATCH_STATUS"] == "match"
      and devin_auto_start["acp_backend"] is None and devin_auto_start["delegated"] is None
      and "依頼で指定された範囲のファイルだけを編集し" in devin_auto_prompt, s)

before_devin_prompts = len([r for r in records() if r.get("event") == "devin_prompt"])
code, s = run("devin-mismatch", "--provider", "devin", mode="auto", model="swe-2-high",
              extra_env={"FAKE_DEVIN_SCENARIO": "mode_mismatch"})
check("devin mismatch fails before prompt", code != 0
      and "mode config option mismatch" in s["run"]["failure"]
      and len([r for r in records() if r.get("event") == "devin_prompt"]) == before_devin_prompts, s)
code, s = run("devin-default-invalid", "--provider", "devin", mode="default", model="swe-2-high")
check("devin rejects default mode", code == 2 and s["wait_status"] == "invocation_error", s)
code, s = run("devin-effort-invalid", "--provider", "devin", "--effort", "high", model="swe-2-high")
check("devin rejects effort", code == 2 and s["wait_status"] == "invocation_error", s)
code, s = run("devin-missing", "--provider", "devin", path=str(empty), model="swe-2-high")
check("devin missing CLI is EXIT 5", code == 5 and s["wait_status"] == "invocation_error"
      and s["done"]["created"] is False, s)

# 13. OpenCode ACP allows provider/model:tag, optional effort, and maps auto->build.
code, s = run("opencode-plan", "--provider", "opencode", mode="plan",
              model="ollama-cloud/gpt-oss:120b", extra_env={"ACP_BACKEND": "host-backend"})
oc_start = [r for r in records() if r.get("event") == "opencode_start"][-1]
oc_reqs = [r for r in records() if r.get("event") == "opencode_request"]
oc_config_ids = [r["params"]["configId"] for r in oc_reqs
                 if r["method"] == "session/set_config_option"]
check("opencode plan omits effort and allows slash/colon model",
      code == 0 and s["PROVIDER"] == "opencode"
      and s["OBSERVED_MODEL"] == "ollama-cloud/gpt-oss:120b"
      and s["OBSERVED_MODE"] == "plan" and s["MODE_MATCH_STATUS"] == "match"
      and s["OBSERVED_SOURCE"] == "acp.session/set_config_option"
      and "OBSERVED_EFFORT" not in s and oc_config_ids == ["model", "mode"]
      and oc_start["acp_backend"] is None, (s, oc_config_ids, oc_start))
check("opencode artifacts",
      len([p for p in work.iterdir() if p.name.startswith("opencode-opencode-plan-")]) == 9,
      [p.name for p in work.iterdir() if p.name.startswith("opencode-opencode-plan-")])

before_oc_reqs = len(oc_reqs)
code, s = run("opencode-auto", "--provider", "opencode", "--effort", "high", mode="auto",
              model="anthropic/claude-fable-5", extra_env={"ACP_BACKEND": "host-backend"})
oc_auto_reqs = [r for r in records() if r.get("event") == "opencode_request"][before_oc_reqs:]
oc_auto_configs = [(r["params"]["configId"], r["params"]["value"]) for r in oc_auto_reqs
                   if r["method"] == "session/set_config_option"]
check("opencode auto maps to build with effort",
      code == 0 and oc_auto_configs == [("model", "anthropic/claude-fable-5"),
                                        ("effort", "high"), ("mode", "build")]
      and s["OBSERVED_MODE"] == "build" and s["MODE_MATCH_STATUS"] == "match"
      and s["OBSERVED_EFFORT"] == "high", (s, oc_auto_configs))

before_oc_reqs = len([r for r in records() if r.get("event") == "opencode_request"])
code, s = run("opencode-effort-default", "--provider", "opencode", "--effort", "default",
              mode="plan", model="ollama-cloud/gpt-oss:120b")
oc_def_reqs = [r for r in records() if r.get("event") == "opencode_request"][before_oc_reqs:]
oc_def_configs = [(r["params"]["configId"], r["params"]["value"]) for r in oc_def_reqs
                  if r["method"] == "session/set_config_option"]
check("opencode allows effort default",
      code == 0 and ("effort", "default") in oc_def_configs
      and s["OBSERVED_EFFORT"] == "default", (s, oc_def_configs))

code, s = run("opencode-default-invalid", "--provider", "opencode", mode="default",
              model="anthropic/claude-fable-5")
check("opencode rejects default mode", code == 2 and s["wait_status"] == "invocation_error", s)

# 14. SESSION_META PROVIDER mismatch is refused before launch.
code, s = run("session-provider-mismatch", "--provider", "devin",
              "--session-file", str(session), mode="plan", model="swe-2-high")
check("session meta provider mismatch", code == 2 and s["wait_status"] == "invocation_error"
      and "PROVIDER" in s["error"], s)

# 15. Provider session/load roundtrips, 0-turn non-publication, and legacy meta rejection.
claude_session = root / "sessions" / "claude-thread"
code, s = run("claude-s1", "--provider", "claude", "--effort", "high",
              "--session-file", str(claude_session), mode="plan", model="opus",
              extra_env={"FAKE_CLAUDE_SCENARIO": "ok"})
check("claude session saved with PROVIDER",
      code == 0 and claude_session.read_text() == "claude-sess-1\n"
      and Path(str(claude_session) + ".meta").read_text()
      == f"CWD={cwd}\nMODE=plan\nPROVIDER=claude\n", s)
before_claude_reqs = len([r for r in records() if r.get("event") == "claude_request"])
code, s = run("claude-s2", "--provider", "claude", "--effort", "high",
              "--session-file", str(claude_session), mode="plan", model="opus",
              extra_env={"FAKE_CLAUDE_SCENARIO": "ok"})
claude_load_reqs = [r["params"] for r in records() if r.get("event") == "claude_request"][before_claude_reqs:]
claude_load_params = next((r for r in claude_load_reqs if r.get("sessionId") == "claude-sess-1"), None)
check("claude session/load roundtrip disables Remote Control and excludes history",
      code == 0 and claude_load_params is not None
      and claude_load_params.get("_meta") == {
          "claudeCode": {"options": {"settings": {"remoteControlAtStartup": False}}}
      }
      and s["final_response"]["body"] == "claude answer", (s, claude_load_params))

claude_zero_turn = root / "sessions" / "claude-zero-turn"
code, s = run("claude-zero", "--provider", "claude", "--effort", "high",
              "--session-file", str(claude_zero_turn), mode="plan", model="opus",
              extra_env={"FAKE_CLAUDE_SCENARIO": "effort_mismatch"})
check("0-turn setup failure does not publish SESSION_FILE (claude)",
      code == 4 and not claude_zero_turn.exists()
      and not Path(str(claude_zero_turn) + ".meta").exists(), s)

devin_session = root / "sessions" / "devin-thread"
code, s = run("devin-s1", "--provider", "devin",
              "--session-file", str(devin_session), mode="plan", model="swe-2-high",
              extra_env={"FAKE_DEVIN_SCENARIO": "ok"})
check("devin session saved with PROVIDER",
      code == 0 and devin_session.read_text() == "devin-sess-1\n"
      and Path(str(devin_session) + ".meta").read_text()
      == f"CWD={cwd}\nMODE=plan\nPROVIDER=devin\n", s)
before_devin_reqs = len([r for r in records() if r.get("event") == "devin_request"])
code, s = run("devin-s2", "--provider", "devin",
              "--session-file", str(devin_session), mode="plan", model="swe-2-high",
              extra_env={"FAKE_DEVIN_SCENARIO": "ok"})
devin_load_reqs = [r for r in records() if r.get("event") == "devin_request"][before_devin_reqs:]
check("devin session/load roundtrip excludes history",
      code == 0 and any(r["method"] == "session/load" and r["params"]["sessionId"] == "devin-sess-1"
                        for r in devin_load_reqs)
      and s["final_response"]["body"] == "devin answer", (s, devin_load_reqs))

devin_zero_turn = root / "sessions" / "devin-zero-turn"
code, s = run("devin-zero", "--provider", "devin",
              "--session-file", str(devin_zero_turn), mode="auto", model="swe-2-high",
              extra_env={"FAKE_DEVIN_SCENARIO": "mode_mismatch"})
check("0-turn setup failure does not publish SESSION_FILE (devin)",
      code == 4 and not devin_zero_turn.exists()
      and not Path(str(devin_zero_turn) + ".meta").exists(), s)

legacy_session = root / "sessions" / "legacy-agy-thread"
legacy_session.write_text("legacy-sess-1\n")
Path(str(legacy_session) + ".meta").write_text(f"CWD={cwd}\nMODE=plan\n")
code, s = run("devin-legacy-meta", "--provider", "devin",
              "--session-file", str(legacy_session), mode="plan", model="swe-2-high")
check("legacy meta without PROVIDER refused by devin",
      code == 2 and s["wait_status"] == "invocation_error"
      and "PROVIDER" in s["error"], s)
code, s = run("agy-legacy-meta", "--session-file", str(legacy_session), mode="plan")
check("legacy meta without PROVIDER accepted by agy",
      code == 0 and s["wait_status"] == "completed", s)

oc_session = root / "sessions" / "opencode-thread"
code, s = run("opencode-s1", "--provider", "opencode",
              "--session-file", str(oc_session), mode="plan", model="ollama-cloud/gpt-oss:120b",
              extra_env={"FAKE_OPENCODE_SCENARIO": "ok"})
check("opencode session saved with PROVIDER",
      code == 0 and oc_session.read_text() == "opencode-sess-1\n"
      and Path(str(oc_session) + ".meta").read_text()
      == f"CWD={cwd}\nMODE=plan\nPROVIDER=opencode\n", s)
before_oc_reqs = len([r for r in records() if r.get("event") == "opencode_request"])
code, s = run("opencode-s2", "--provider", "opencode",
              "--session-file", str(oc_session), mode="plan", model="ollama-cloud/gpt-oss:120b",
              extra_env={"FAKE_OPENCODE_SCENARIO": "ok"})
oc_load_reqs = [r for r in records() if r.get("event") == "opencode_request"][before_oc_reqs:]
check("opencode session/load roundtrip excludes history",
      code == 0 and any(r["method"] == "session/load" and r["params"]["sessionId"] == "opencode-sess-1"
                        for r in oc_load_reqs)
      and s["final_response"]["body"] == "opencode answer", (s, oc_load_reqs))

# 16. OpenCode full configOptions syncs effort when present and drops stale effort when absent.
code, s = run("opencode-variant", "--provider", "opencode", mode="plan",
              model="anthropic/claude-fable-5",
              extra_env={"FAKE_OPENCODE_SCENARIO": "with_variant"})
check("opencode observes effort without --effort on variant model",
      code == 0 and s.get("OBSERVED_EFFORT") == "medium", s)
code, s = run("opencode-no-variant", "--provider", "opencode", mode="plan",
              model="ollama-cloud/gpt-oss:120b",
              extra_env={"FAKE_OPENCODE_SCENARIO": "no_variant_stale"})
check("opencode clears stale effort when absent from configOptions and guards notification",
      code == 0 and "OBSERVED_EFFORT" not in s and s["OBSERVED_MODE"] == "plan", s)

# 17. SIGTERM to helper kills spawned child process group and removes .hold file.
child_pid_file = root / "child.pid"
state_home = root / "state-sigterm"
holds_dir = state_home / "dotfiles-autosync" / "holds"
sig_env = dict(os.environ)
sig_env.update(
    FAKE_AGY_RECORD=str(record),
    FAKE_AGY_SCENARIO="spawn_child",
    FAKE_CHILD_PID_FILE=str(child_pid_file),
    PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
    XDG_STATE_HOME=str(state_home),
)
proc = subprocess.Popen(
    [sys.executable, runner, "--prompt-file", str(prompt_file), "--cwd", str(cwd),
     "--model", "gemini-4-carbon-high", "--mode", "plan",
     "--work-dir", str(work), "--run-id", "sigterm-tree"],
    env=sig_env, text=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=str(cwd),
)
pid_file = work / "agy-sigterm-tree-pid"
child_pid = None
try:
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if pid_file.exists() and child_pid_file.exists() and list(holds_dir.glob("*.hold")):
            break
        time.sleep(0.05)
    check("spawn_child test setup ready",
          pid_file.exists() and child_pid_file.exists() and bool(list(holds_dir.glob("*.hold"))),
          (pid_file.exists(), child_pid_file.exists(), list(holds_dir.glob("*.hold"))))
    helper_pid = int(pid_file.read_text().strip())
    child_pid = int(child_pid_file.read_text().strip())
    os.kill(helper_pid, signal.SIGTERM)
    out_text, err_text = proc.communicate(timeout=30)
    lines = out_text.strip().splitlines()
    check("sigterm helper returns EXIT 4",
          proc.returncode == 4 and len(lines) == 1
          and json.loads(lines[0])["wait_status"] == "completed"
          and json.loads(lines[0])["done"]["exit"] == 4, (proc.returncode, out_text, err_text))
    def child_alive(pid):
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        stat_path = Path(f"/proc/{pid}/stat")
        if stat_path.exists():
            parts = stat_path.read_text().split()
            if len(parts) > 2 and parts[2] == "Z":
                return False
        return True
    gone_deadline = time.monotonic() + 5
    while time.monotonic() < gone_deadline and child_alive(child_pid):
        time.sleep(0.05)
    check("spawned child terminated on helper SIGTERM", not child_alive(child_pid), child_pid)
    check("hold file removed on helper SIGTERM", not list(holds_dir.glob("*.hold")),
          list(holds_dir.glob("*.hold")))
finally:
    if child_pid is not None:
        try:
            os.kill(child_pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    if proc.poll() is None:
        proc.kill()
        proc.wait()

# 18. rpc_error credentials are redacted in run.log, state.txt, stderr, and JSON run.failure.
code, s = run("secret-redact", scenario="rpc_error_secret")
secrets = ("sk-secret-123", "secret-456", "secret-789", "tok-111", "sec-222", "pw-333")
run_log_text = Path(s["artifacts"]["RUN_LOG_FILE"]).read_text()
state_text = Path(s["artifacts"]["STATE_FILE"]).read_text()
stderr_text = Path(s["artifacts"]["STDERR_FILE"]).read_text()
failure_text = s["run"]["failure"] or ""
check("rpc_error credentials redacted everywhere",
      code == 4
      and "[redacted]" in failure_text
      and "[redacted]" in run_log_text
      and "[redacted]" in state_text
      and all(secret not in blob
              for secret in secrets
              for blob in (failure_text, run_log_text, state_text, stderr_text)),
      (failure_text, run_log_text, state_text))

# 19. Leading dash in --model / --run-id and CLIs inside --cwd are rejected before launch.
base_env = dict(os.environ, FAKE_AGY_RECORD=str(record),
                PATH=f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                XDG_STATE_HOME=str(root / "state"))
p = subprocess.run([sys.executable, runner, "--prompt-file", str(prompt_file), "--cwd", str(cwd),
                    "--model=-foo", "--mode", "plan", "--work-dir", str(work),
                    "--run-id=dash-model"], env=base_env, text=True, capture_output=True,
                   timeout=60, cwd=str(cwd))
s = json.loads(p.stdout.strip())
check("leading dash --model=-foo rejected by validation",
      p.returncode == 2 and s["wait_status"] == "invocation_error"
      and "--model must match" in s.get("error", ""), (p.returncode, s))
p = subprocess.run([sys.executable, runner, "--prompt-file", str(prompt_file), "--cwd", str(cwd),
                    "--model=gemini-4-carbon-high", "--mode", "plan", "--work-dir", str(work),
                    "--run-id=-bad"], env=base_env, text=True, capture_output=True,
                   timeout=60, cwd=str(cwd))
s = json.loads(p.stdout.strip())
check("leading dash --run-id=-bad rejected by validation",
      p.returncode == 2 and s["wait_status"] == "invocation_error"
      and "--run-id must match" in s.get("error", ""), (p.returncode, s))

cwd_bin = cwd / "bin"
cwd_bin.mkdir()
cwd_agy = cwd_bin / "agy"
cwd_agy.write_text("#!/bin/sh\nexit 0\n")
cwd_agy.chmod(0o700)
code, s = run("cli-in-cwd", path=str(cwd_bin))
check("CLI inside --cwd rejected",
      code == 5 and s["wait_status"] == "invocation_error", s)

cwd_link_bin = cwd / "link-bin"
cwd_link_bin.mkdir()
(cwd_link_bin / "agy").symlink_to(fake)
code, s = run("cli-symlink-in-cwd", path=str(cwd_link_bin))
check("symlink inside --cwd pointing outside rejected",
      code == 5 and s["wait_status"] == "invocation_error", s)

ext_link_bin = root / "ext-link-bin"
ext_link_bin.mkdir()
(ext_link_bin / "agy").symlink_to(cwd_agy)
code, s = run("cli-symlink-into-cwd", path=str(ext_link_bin))
check("symlink outside --cwd pointing inside --cwd rejected",
      code == 5 and s["wait_status"] == "invocation_error", s)

# 20. Claude ACP strips inherited Anthropic API-key env vars while keeping OAuth and other providers.
code, s = run("claude-env-strip", "--provider", "claude", "--effort", "high", model="opus",
              extra_env={
                  "FAKE_CLAUDE_SCENARIO": "ok",
                  "ANTHROPIC_API_KEY": "sk-parent-key",
                  "ANTHROPIC_AUTH_TOKEN": "tok-parent-auth",
                  "CLAUDE_CODE_OAUTH_TOKEN": "oauth-keep",
              })
claude_env_start = [r for r in records() if r.get("event") == "claude_start"][-1]
check("claude strips Anthropic API key env vars and preserves OAuth token",
      code == 0
      and claude_env_start["anthropic_api_key"] is None
      and claude_env_start["anthropic_auth_token"] is None
      and claude_env_start["claude_oauth_token"] == "oauth-keep",
      (code, claude_env_start))

code, s = run("opencode-env-keep", "--provider", "opencode", mode="plan",
              model="ollama-cloud/gpt-oss:120b",
              extra_env={
                  "ANTHROPIC_API_KEY": "sk-parent-key",
                  "ANTHROPIC_AUTH_TOKEN": "tok-parent-auth",
              })
oc_env_start = [r for r in records() if r.get("event") == "opencode_start"][-1]
check("non-claude provider preserves Anthropic API key env vars",
      code == 0
      and oc_env_start["anthropic_api_key"] == "sk-parent-key"
      and oc_env_start["anthropic_auth_token"] == "tok-parent-auth",
      (code, oc_env_start))

print("ALL PASS")
PY
