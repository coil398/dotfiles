"""Adapt Antigravity Stop events to the common Jev completion policy."""

from __future__ import annotations

import json
import logging
import time
from typing import Any, Dict, Optional

from . import codex_hook, jev_client, logbook, policy
from .config import Config, load_config
from .transcript import antigravity_input_id, antigravity_turn_id

logger = logging.getLogger(__name__)
AskFn = Any


def to_codex_payload(payload: Dict[str, Any], cfg: Config) -> Dict[str, Any]:
    session = payload.get("conversationId")
    session = session if isinstance(session, str) else ""
    transcript = payload.get("transcriptPath")
    transcript = transcript if isinstance(transcript, str) else None
    reason = payload.get("terminationReason")
    error = payload.get("error")
    skip = ""
    if payload.get("fullyIdle") is False:
        skip = "BACKGROUND_TASKS_PENDING"
    elif isinstance(error, str) and error:
        skip = "ERROR_STOP"
    elif isinstance(reason, str) and reason and reason != "NO_TOOL_CALL":
        skip = f"TERMINATION_{reason}"

    turn = "" if skip else antigravity_turn_id(transcript, cfg.max_transcript_bytes)
    if not turn:
        last_input = payload.get("lastUserInput")
        if isinstance(last_input, str) and last_input:
            turn = antigravity_input_id(last_input)
        else:
            turn = session
    cwd = payload.get("cwd")
    if not isinstance(cwd, str) or not cwd:
        workspaces = payload.get("workspacePaths")
        cwd = workspaces[0] if isinstance(workspaces, list) and workspaces and isinstance(workspaces[0], str) else None
    execution = payload.get("executionNum")
    mapped: Dict[str, Any] = {
        "session_id": session,
        "turn_id": turn,
        "transcript_path": transcript,
        "cwd": cwd,
        "hook_event_name": "Stop",
        "_runtime": "antigravity",
        "model": payload.get("modelName"),
        "permission_mode": "default",
        "stop_hook_active": payload.get("continuationActive") is True or (type(execution) is int and execution > 0),
    }
    if skip:
        mapped["_skip"] = skip
    return mapped


def run_hook(
    stdin: Any, stdout: Any, environ: Optional[Dict[str, str]] = None, ask_fn: AskFn = jev_client.ask,
) -> int:
    started = time.monotonic()
    output: Dict[str, Any] = {}
    try:
        cfg = load_config(environ)
        if cfg.mode != "off":
            payload = json.load(stdin)
            if not isinstance(payload, dict):
                raise ValueError("Stop payload must be an object")
            mapped = to_codex_payload(payload, cfg)
            skip = mapped.get("_skip")
            if skip:
                record = {
                    "ts": logbook.now_iso(),
                    "mode": cfg.mode,
                    "event": "Stop",
                    "runtime": "antigravity",
                    "session_id": mapped["session_id"],
                    "turn_id": mapped["turn_id"],
                    "stop_hook_active": mapped["stop_hook_active"],
                    "verdict": policy.SKIPPED,
                    "reason_code": skip,
                    "action": "allow",
                    "elapsed_ms": int((time.monotonic() - started) * 1000),
                }
            else:
                outcome = codex_hook.evaluate(mapped, cfg, environ=environ, ask_fn=ask_fn)
                record = outcome.record
                if outcome.blocks:
                    output = {"decision": "continue", "reason": outcome.output.get("reason", "")}
            logbook.append(cfg.state_path(), record, cfg.log_max_bytes, cwd=mapped["cwd"])
    except Exception as exc:
        logger.warning("antigravity_stop_failed error=%s", type(exc).__name__)
        output = {}
    stdout.write(json.dumps(output, ensure_ascii=False))
    stdout.flush()
    return 0
