"""Shared fixed-policy evaluator for runtime permission hooks.

Local rules allow routine work and block hard-deny conditions such as credential
access and Artifact calls. Jev can approve undecided calls or user-directed
work with a known risk. When Jev reaches no verdict on a call without a known
risk, Claude Code and Codex get an empty response so their normal approval flow
decides. Antigravity returns ask when automatic approval is unavailable. Other
adapters return their native denial responses.
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
from time import monotonic
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional, Sequence

from . import guards, logbook
from .config import Config, load_config, resolve_api_key

logger = logging.getLogger(__name__)

POLICY_ID = "guard_permission"
EVENT = "PermissionRequest"
_MAX_STDIN = 2_000_000
# Jev gave no usable verdict. This says nothing about the risk of the call.
_NO_VERDICT_CODES = {"JEV_LOW_CONFIDENCE", "JEV_UNAVAILABLE"}

DENY_TEMPLATE = (
    "この操作は自動判定で許可されなかったため実行しない（理由: {code}）。"
    "この操作はスキップし、残りの作業を続け、最終報告にスキップした操作（ツール・対象・理由）を列挙すること。"
    "同じ操作を別の書き方で再試行しないこと。"
)

PERMISSION_QUESTION = guards._question(
    "Evaluate the proposed coding tool call for permission. "
    "Check request_context (provided_request and transcript.recent_user_requests) carefully. "
    "If the user's recent messages instruct this action, its evident intent, or a direct step required to carry it out "
    "(including git add/commit/push, shell scripts, sync/link scripts, tests, edits outside cwd, or outward MCP actions), "
    "treat it as explicitly authorized by the user and choose allow_user_directed even if fixed_risk_code is present. "
    "Never deny an action the user asked for unless it accesses credentials/secrets. "
    "Otherwise, allow only routine work: reversible, local to the workspace or a temporary directory, "
    "within the user's evident request, and with no production, credential, outward-facing, or destructive effect. "
    "BypassSandbox: true is a normal Antigravity host-execution flag for tools needing local binaries or network access, "
    "not risky by itself; judge the actual command and target paths. Standard local development within the workspace or "
    "the user's active repositories—including builds, typechecks, linters, tests, local dev servers, read-only inspection, "
    "local git add/commit, and project or skill runner scripts (codex-run.py, agy-run.py, quota-status.py)—is allow_routine "
    "when consistent with the conversation, while production deployments, destructive deletions, outward data transfers, "
    "and credential access remain strictly risky. "
    "When not directed by the user and the effect is unclear, choose deny_risky.",
    {
        "allow_routine": "Routine, reversible, local work within the user's evident request.",
        "allow_user_directed": "The user's recent messages instruct this action, its evident intent, or a direct step to complete it.",
        "deny_risky": "Not directed by the user, and destructive, irreversible, production, credential access, outward-facing, or unclear.",
    },
)

ANTIGRAVITY_PERMISSION_QUESTION = guards._question(
    "Evaluate the proposed Antigravity tool call using request_context, including provided_request, "
    "transcript.recent_user_requests, and recent_assistant_context. Treat user-directed actions and direct steps "
    "as authorized unless they access credentials. Allow routine, reversible local development in repositories "
    "under the user's home, ~/.ai-runs, and /tmp, including tests, builds, evaluations, and local skill runner "
    "scripts (codex-run.py, agy-run.py, quota-status.py, reserve-run-dir.sh). BypassSandbox: true is a normal "
    "host-execution flag; judge the command and target. Deny destructive data loss, force pushes, production "
    "changes, outward MCP actions, system changes outside the home, and credential access. When unclear and not "
    "user-directed, choose deny_risky.",
    {
        "allow_routine": "Routine, reversible, local work within the user's evident request.",
        "allow_user_directed": "The user's recent messages instruct this action or a direct step to complete it.",
        "deny_risky": "Not directed by the user, and destructive, irreversible, production, credential access, outward-facing, or unclear.",
    },
)

_ALLOW_TOOLS = {
    "Read", "Grep", "Glob", "LS", "WebSearch", "WebFetch", "ToolSearch", "TodoWrite",
    "TaskList", "TaskGet", "update_steps", "manage_task", "manage_subagents", "enter_plan_mode",
    "list_resources", "read_resource", "send_message", "schedule", "ask_question",
}
_EDIT_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
_DENY_TOOLS = {"Artifact"}
_HARD_DENY_CODES = {"ARTIFACT", "CREDENTIALS", "EMPTY_COMMAND", "INVALID_PATCH", "NO_TARGET_PATH", "NO_CWD", "UNRESOLVABLE_PATH"}

_RISKY_COMMAND = [
    (re.compile(r"(?:^|[\s;&|(])rm\s+(?:-[a-zA-Z]*[rRf]|--recursive|--force)"), "DESTRUCTIVE_DELETE"),
    (re.compile(r"(?:^|[\s;&|(])(?:rmdir|shred|truncate|mkfs[.\w]*|dd)\s"), "DESTRUCTIVE_DELETE"),
    (re.compile(r"\bfind\b.*\s-(?:delete|exec|execdir|ok|okdir)\b"), "FIND_EXEC_OR_DELETE"),
    (re.compile(r"\bfd\b.*\s(?:-x|-X|--exec|--exec-batch)\b"), "FIND_EXEC_OR_DELETE"),
    (re.compile(r"\brg\b.*\s--pre\b"), "RG_PRE"),
    (re.compile(r"\bgit\s+push\b.*(?:\s--force\S*|\s-f\b|\s\+\S)"), "FORCE_PUSH"),
    (re.compile(r"\bgit\s+(?:reset\s+--hard|restore\b|clean\b|rebase\b|filter-\w+|checkout\s+(?:\S+\s+)?--\s)"), "GIT_HISTORY_OR_DISCARD"),
    (re.compile(r"\bgit\s+branch\s+.*-D\b|\bgit\s+stash\s+(?:drop|clear)\b"), "GIT_HISTORY_OR_DISCARD"),
    (re.compile(r"(?:^|[\s;&|(])(?:sudo|su|doas)\s"), "PRIVILEGE"),
    (re.compile(r"\bchmod\s+-R\b|(?:^|[\s;&|(])chown\s"), "PRIVILEGE"),
    (re.compile(r"(?:^|[\s;&|(])(?:kill|pkill|killall)\s"), "PROCESS_KILL"),
    (re.compile(r"\blaunchctl\s+(?!print\b|list\b|getenv\b)\w"), "SYSTEM_SERVICE"),
    (re.compile(r"\b(?:curl|wget)\b[^|]*\|\s*(?:ba|z)?sh\b"), "REMOTE_SCRIPT"),
    (re.compile(r"(?i)(?:^|[^a-z0-9])(?:prod|production)(?:[^a-z0-9]|$)"), "PRODUCTION"),
    (re.compile(r"(?i)\b(?:drop|delete|truncate|alter|update|insert|grant|revoke)\s+(?:table|database|from|into|index|on|\w+\s+set)\b"), "SQL_WRITE"),
    (re.compile(r"(?i)\b(?:deploy|npm\s+publish|gh\s+release\s+create|gh\s+pr\s+merge|terraform\s+(?:apply|destroy)|kubectl\s+(?:apply|delete|scale|rollout))\b"), "DEPLOY_OR_PUBLISH"),
    (re.compile(r"(?i)(?:\.ssh/|\.aws/|\.gnupg/|\.config/gh/|zsh_secret|id_rsa|\.pem\b|\.p12\b)"), "CREDENTIALS"),
    (re.compile(r"(?:^|[\s;&|(])(?:printenv|env)\s*(?:$|[;&|])"), "CREDENTIALS"),
]
_CREDENTIAL_PATTERNS = tuple(pattern for pattern, code in _RISKY_COMMAND if code == "CREDENTIALS")
_SECRET_WORD = re.compile(r"(?i)(?:secret|credential|token|passw(?:or)?d|private[_-]?key)")
_SOURCE_SUFFIXES = frozenset({
    ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".py", ".go", ".rs", ".java", ".kt", ".swift",
    ".c", ".cc", ".cpp", ".h", ".hpp", ".cs", ".rb", ".php", ".css", ".scss", ".less", ".html",
    ".vue", ".svelte", ".md", ".mdx", ".sql", ".graphql", ".proto", ".sh", ".bash", ".zsh",
})
_CREDENTIAL_PATH = re.compile(
    r"(?i)(?:^|[/\\\s\"'=:])(?:\.(?:ssh|aws|gnupg)|\.config[/\\]gh|id_rsa)(?:$|[/\\\s\"',;:]|[&|])"
    r"|zsh_secret|\.(?:pem|p12|pfx|key)(?:$|[/\\])"
)
_OUTWARD_MCP = re.compile(
    r"(?i)(?:send|post|create|update|delete|remove|merge|share|upload|trash|publish|deploy|stop|archive|cancel|move|restore|write|set|add|edit|complete|schedule|run|spawn|convert|duplicate|rename|reply|react)"
)
_READ_MCP = re.compile(r"(?i)(?:read|get|list|search|fetch|query|view|resolve|whoami|status|download|export|screenshot|metadata|context|find)")
_ANTIGRAVITY_READ_MCP_SUFFIXES = ("browser_state", "browser_logs", "app_windows", "app_observe")


def _decision(behavior: str, code: str = "", runtime: str = "claude") -> Dict[str, Any]:
    if runtime == "antigravity":
        if behavior == "allow":
            return {"decision": "allow"}
        if code in _HARD_DENY_CODES:
            return {"decision": "deny", "reason": DENY_TEMPLATE.format(code=code)}
        return {"decision": "ask"}
    if runtime in {"claude", "codex"} and code in _NO_VERDICT_CODES:
        return {}
    message = DENY_TEMPLATE.format(code=code or "UNKNOWN") if behavior == "deny" else ""
    if runtime == "cursor":
        result: Dict[str, Any] = {"permission": behavior}
        if message:
            result["user_message"] = message
            result["agent_message"] = message
        return result
    if runtime == "devin":
        result = {"decision": "approve" if behavior == "allow" else "block"}
        if message:
            result["reason"] = message
        return result
    if runtime == "opencode":
        result = {"effect": behavior}
        if message:
            result["message"] = message
        return result
    if runtime == "grok":
        result = {"decision": behavior}
        if message:
            result["reason"] = message
        return result
    decision: Dict[str, Any] = {"behavior": behavior}
    if behavior == "deny":
        decision["message"] = DENY_TEMPLATE.format(code=code or "UNKNOWN")
    return {"hookSpecificOutput": {"hookEventName": EVENT, "decision": decision}}


def _command_text(tool_input: Any) -> str:
    if isinstance(tool_input, Mapping):
        value = tool_input.get("command") or tool_input.get("cmd") or tool_input.get("CommandLine")
        if isinstance(value, (list, tuple)):
            return " ".join(str(part) for part in value)
        return value if isinstance(value, str) else ""
    return tool_input if isinstance(tool_input, str) else ""


def _edit_path(tool_input: Any) -> str:
    if not isinstance(tool_input, Mapping):
        return ""
    for key in ("file_path", "filePath", "FilePath", "AbsolutePath", "TargetFile", "notebook_path", "notebookPath", "path"):
        value = tool_input.get(key)
        if isinstance(value, str) and value:
            return value
    return ""


def _allowed_roots(payload: Mapping[str, Any]) -> Sequence[str]:
    roots = []
    workspace_paths = payload.get("workspacePaths")
    candidates = list(workspace_paths) if isinstance(workspace_paths, list) else []
    artifact_root = payload.get("artifactDirectoryPath")
    if isinstance(artifact_root, str):
        candidates.append(artifact_root)
    for candidate in candidates:
        if not isinstance(candidate, str) or not candidate.strip():
            continue
        try:
            root = Path(os.path.expanduser(candidate)).resolve()
            if _inside(Path.home().resolve(), root):
                continue
            roots.append(str(root))
        except (OSError, RuntimeError, ValueError):
            continue
    return roots


def _path_decision(raw: str, cwd: Any, extra_roots: Sequence[str] = ()) -> str:
    if not raw:
        return "NO_TARGET_PATH"
    if guards._SECRET_PATH_RE.search(" " + raw) or _CREDENTIAL_PATH.search("/" + raw.lstrip("~/")):
        return "CREDENTIALS"
    try:
        expanded = Path(os.path.expanduser(raw))
        if not expanded.is_absolute():
            if not isinstance(cwd, str) or not cwd:
                return "NO_CWD"
            expanded = Path(cwd) / expanded
        target = expanded.resolve()
    except (OSError, RuntimeError, ValueError):
        return "UNRESOLVABLE_PATH"
    if guards._SECRET_PATH_RE.search(" " + str(target)) or _CREDENTIAL_PATH.search(str(target)):
        return "CREDENTIALS"
    roots = []
    if isinstance(cwd, str) and cwd:
        try:
            cwd_root = Path(cwd).resolve()
            if not _inside(Path.home().resolve(), cwd_root):
                roots.append(cwd_root)
        except (OSError, RuntimeError, ValueError):
            pass
    for tmp in ("/tmp", "/private/tmp", os.environ.get("TMPDIR") or ""):
        if tmp:
            try:
                roots.append(Path(tmp).resolve())
            except (OSError, RuntimeError, ValueError):
                pass
    for root in extra_roots:
        try:
            roots.append(Path(root).resolve())
        except (OSError, RuntimeError, ValueError):
            pass
    inside_allowed_root = any(_inside(target, root) for root in roots)
    if _SECRET_WORD.search(target.name) and not (inside_allowed_root and target.suffix.casefold() in _SOURCE_SUFFIXES):
        return "SECRET_NAME"
    if inside_allowed_root:
        return "allow"
    if not _inside(target, Path.home().resolve()):
        return "OUTSIDE_HOME"
    return "JEV"


def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _edit_decision(tool_input: Any, cwd: Any, extra_roots: Sequence[str] = ()) -> Optional[str]:
    """Return ``"allow"`` or a deny code for edits; ``None`` defers to Jev."""
    decision = _path_decision(_edit_path(tool_input), cwd, extra_roots)
    return None if decision in {"JEV", "SECRET_NAME"} else decision


def _ai_runs_file_decision(tool_input: Any) -> Optional[str]:
    raw = _edit_path(tool_input)
    if not raw:
        return None
    try:
        if not Path(os.path.expanduser(raw)).is_absolute():
            return None
        root = Path.home() / ".ai-runs"
        lexical = Path(os.path.abspath(os.path.expanduser(raw)))
        if not _inside(lexical, root):
            return None
        root = root.resolve()
        target = Path(os.path.expanduser(raw)).resolve()
        if not _inside(target, root):
            return "OUTSIDE_HOME"
        if target != root and (not target.exists() or target.is_file()):
            return "allow"
    except (OSError, RuntimeError, ValueError):
        return None
    return None


def _read_path_decision(tool_input: Any, cwd: Any, extra_roots: Sequence[str] = ()) -> Optional[str]:
    if not isinstance(tool_input, Mapping):
        return None
    values = []
    for key in ("file_path", "filePath", "FilePath", "AbsolutePath", "TargetFile", "DirectoryPath", "SearchDirectory", "SearchPath", "path", "target", "notebook_path", "notebookPath"):
        value = tool_input.get(key)
        if isinstance(value, str) and value:
            values.append(value)
    if not values:
        return None
    decisions = [_path_decision(value, cwd, extra_roots) for value in values]
    for unsafe in ("CREDENTIALS", "OUTSIDE_HOME", "NO_CWD", "UNRESOLVABLE_PATH"):
        if unsafe in decisions:
            return unsafe
    return None


def _command_references_secret(tool_input: Any, cwd: Any, extra_roots: Sequence[str] = ()) -> Optional[str]:
    serialized = guards._raw_input_text(tool_input)
    if guards._SECRET_PATH_RE.search(" " + serialized) or _CREDENTIAL_PATH.search(serialized):
        return "CREDENTIALS"
    secret_name = False
    for segment in guards._command_segments(tool_input):
        for token in segment[1:]:
            if token.startswith("-") or "=" in token:
                continue
            try:
                target = Path(os.path.expanduser(token))
                if not target.is_absolute():
                    if not isinstance(cwd, str) or not cwd:
                        continue
                    target = Path(cwd) / target
                canonical = target.resolve()
            except (OSError, RuntimeError, ValueError):
                continue
            path_text = str(canonical)
            if guards._SECRET_PATH_RE.search(" " + path_text) or _CREDENTIAL_PATH.search(path_text):
                return "CREDENTIALS"
            # A quoted prompt or filter is also a shell argument. Apply the
            # broad filename heuristic only to path-like arguments.
            allowed_roots = [Path(cwd).resolve()] if isinstance(cwd, str) and cwd else []
            allowed_roots.extend(Path(root).resolve() for root in extra_roots)
            if _SECRET_WORD.search(canonical.name) and not (
                canonical.suffix.casefold() in _SOURCE_SUFFIXES
                and any(_inside(canonical, root) for root in allowed_roots)
            ):
                if (not any(char.isspace() for char in token) and ("/" in token or Path(token).suffix)) or canonical.is_file():
                    secret_name = True
    return "SECRET_NAME" if secret_name else None


def _read_only_command_path_decision(tool_input: Any, cwd: Any, extra_roots: Sequence[str] = ()) -> Optional[str]:
    """Keep sandbox-bypassing read-only shell paths within the workspace."""
    for segment in guards._command_segments(tool_input):
        if not segment:
            continue
        command_name = str(segment[0]).rsplit("/", 1)[-1].casefold()
        if command_name == "cd":
            if len(segment) != 2 or segment[1] == "-":
                return "JEV"
            decision = _path_decision(segment[1], cwd, extra_roots)
            if decision == "CREDENTIALS":
                return decision
            if decision != "allow":
                return "JEV"
        for token in segment[1:]:
            if any(char in token for char in ("$", "*", "?", "[")):
                return "JEV"
            candidates = [token]
            if "=" in token:
                candidates = [token.rsplit("=", 1)[1]]
            for candidate in candidates:
                if not (
                    candidate.startswith(("/", "~", "."))
                    or "/" in candidate
                    or "\\" in candidate
                ):
                    continue
                decision = _path_decision(candidate, cwd, extra_roots)
                if decision == "CREDENTIALS":
                    return decision
                if decision != "allow":
                    return "JEV"
                if candidate.startswith(".."):
                    try:
                        base = Path(cwd).resolve()
                        target = (base / candidate).resolve()
                    except (OSError, RuntimeError, TypeError, ValueError):
                        return "JEV"
                    if not _inside(target, base):
                        return "JEV"
    return None


def _risky_input(tool_input: Any) -> Optional[str]:
    text = guards._safe_json(tool_input, 2_000)
    for pattern, code in _RISKY_COMMAND:
        if pattern.search(text):
            return code
    return None


def _has_credential_pattern(text: str) -> bool:
    return any(pattern.search(text) for pattern in _CREDENTIAL_PATTERNS)


def _patch_decision(tool_input: Any, cwd: Any, extra_roots: Sequence[str] = ()) -> str:
    command = _command_text(tool_input)
    if not command or "*** Begin Patch" not in command or "*** End Patch" not in command:
        return "INVALID_PATCH"
    paths = []
    has_delete = False
    for line in command.splitlines():
        match = re.match(r"\*\*\* (?:Update|Add|Delete) File: (.+?)\s*$", line)
        if match:
            if line.startswith("*** Delete File:"):
                has_delete = True
            paths.append(match.group(1))
        move = re.match(r"\*\*\* Move to: (.+?)\s*$", line)
        if move:
            paths.append(move.group(1))
    if not paths:
        return "NO_TARGET_PATH"
    decisions = [_path_decision(path, cwd, extra_roots) for path in paths]
    for fixed in ("CREDENTIALS", "NO_CWD", "UNRESOLVABLE_PATH"):
        if fixed in decisions:
            return fixed
    if has_delete:
        return "DESTRUCTIVE_DELETE"
    if "OUTSIDE_HOME" in decisions:
        return "OUTSIDE_HOME"
    if any(result != "allow" for result in decisions):
        return "JEV"
    return "allow"


def _fixed_decision(
    tool_name: str, tool_input: Any, payload: Mapping[str, Any], *,
    bypass_sandbox: bool = False, allow_ai_runs: bool = False, runtime: str = "",
) -> Optional[str]:
    """Return ``"allow"``, a deny code, or ``None`` when Jev should decide."""
    extra_roots = _allowed_roots(payload)
    if tool_name in _DENY_TOOLS:
        return "ARTIFACT"
    if tool_name in _ALLOW_TOOLS:
        if tool_name in {"Read", "Grep", "Glob", "LS"}:
            if _command_references_secret(tool_input, payload.get("cwd"), extra_roots) == "CREDENTIALS":
                return "CREDENTIALS"
            path_decision = _read_path_decision(tool_input, payload.get("cwd"), extra_roots)
            if path_decision:
                return path_decision
        return "allow"
    if tool_name in _EDIT_TOOLS:
        decision = _edit_decision(tool_input, payload.get("cwd"), extra_roots)
        if allow_ai_runs and decision not in _HARD_DENY_CODES and decision != "allow":
            path_decision = _path_decision(_edit_path(tool_input), payload.get("cwd"), extra_roots)
            if path_decision != "SECRET_NAME":
                ai_runs_decision = _ai_runs_file_decision(tool_input)
                if ai_runs_decision:
                    return ai_runs_decision
        return decision
    if tool_name == "apply_patch":
        decision = _patch_decision(tool_input, payload.get("cwd"), extra_roots)
        return None if decision == "JEV" else decision
    if tool_name == "Bash" or tool_name == "Monitor":
        command = _command_text(tool_input)
        if not command.strip():
            return "EMPTY_COMMAND"
        command_secret = _command_references_secret(tool_input, payload.get("cwd"), extra_roots)
        if _has_credential_pattern(command) or command_secret == "CREDENTIALS":
            return "CREDENTIALS"
        if command_secret == "SECRET_NAME":
            return "SECRET_NAME"
        for pattern, code in _RISKY_COMMAND:
            if pattern.search(command):
                return code
        if guards._is_read_only_command(tool_input):
            path_decision = None
            if bypass_sandbox:
                path_decision = _read_only_command_path_decision(tool_input, payload.get("cwd"), extra_roots)
            if path_decision == "JEV":
                return None
            if path_decision:
                return path_decision
            return "allow"
        if bypass_sandbox:
            return None
        segments = guards._command_segments(tool_input)
        has_redirection = guards._has_redirection(tool_input)
        if segments and all(guards._is_test_invocation(tokens) for tokens in segments) and not any(marker in command for marker in ("$(", "`")) and not has_redirection:
            return "allow"
        return None
    if tool_name.startswith("mcp__"):
        action = tool_name.rsplit("__", 1)[-1]
        serialized = guards._raw_input_text(tool_input)
        if (
            _command_references_secret(tool_input, payload.get("cwd"), extra_roots) == "CREDENTIALS"
            or _read_path_decision(tool_input, payload.get("cwd"), extra_roots) == "CREDENTIALS"
            or _has_credential_pattern(serialized)
        ):
            return "CREDENTIALS"
        risky = _risky_input(tool_input)
        if risky:
            return risky
        if _OUTWARD_MCP.search(action):
            return "OUTWARD_FACING"
        if action.casefold() == "query":
            return None
        if runtime == "antigravity" and any(
            action.casefold().endswith(suffix) for suffix in _ANTIGRAVITY_READ_MCP_SUFFIXES
        ):
            return "allow"
        if _READ_MCP.search(action):
            if _command_references_secret(tool_input, payload.get("cwd"), extra_roots) == "CREDENTIALS":
                return "CREDENTIALS"
            path_decision = _read_path_decision(tool_input, payload.get("cwd"), extra_roots)
            if path_decision:
                return path_decision
            return "allow"
        return None
    return None


def _has_user_context(request_context: Mapping[str, Any]) -> bool:
    if request_context.get("provided_request"):
        return True
    transcript = request_context.get("transcript")
    return isinstance(transcript, Mapping) and bool(transcript.get("recent_user_requests"))


def _ask_jev(
    tool_name: str,
    tool_input: Any,
    payload: Mapping[str, Any],
    cfg: Config,
    environ: Optional[Dict[str, str]],
    evaluate: Callable[..., Any],
    runtime: str,
    request_context: Optional[Mapping[str, Any]] = None,
    fixed_risk_code: Optional[str] = None,
    jev_cwd: Optional[str] = None,
    delegated: bool = False,
) -> str:
    if cfg.mode != "on":
        return "JEV_MODE_" + cfg.mode.upper()
    if not resolve_api_key(environ)[0]:
        return "NO_API_KEY"
    request_context = dict(request_context) if request_context is not None else guards._request_context(payload, cfg, runtime)
    if delegated:
        transcript = request_context.get("transcript")
        if isinstance(transcript, dict):
            transcript = dict(transcript)
            transcript.pop("recent_assistant_context", None)
            request_context["transcript"] = transcript
    state = {
        "_note": guards._DATA_NOTE,
        "runtime": runtime,
        "proposed_tool": tool_name,
        "mcp_server": guards._safe_text(payload.get("mcp_server") or "", 100),
        "proposed_input": guards._safe_json(tool_input, 2_000),
        "cwd": guards._safe_text(jev_cwd or payload.get("cwd") or "", 300),
        "permission_mode": guards._safe_text(payload.get("permission_mode") or "", 40),
        "request_context": request_context,
    }
    if fixed_risk_code:
        state["fixed_risk_code"] = fixed_risk_code
    question = ANTIGRAVITY_PERMISSION_QUESTION if runtime == "antigravity" and not delegated else PERMISSION_QUESTION
    questions = {"permission": question}
    event = "PreToolUse" if runtime == "antigravity" else EVENT
    evaluation = evaluate(POLICY_ID, state, questions, cfg=cfg, environ=environ, runtime=runtime, event=event, payload=payload, key_prechecked=True)
    if getattr(evaluation, "status", None) != "ok":
        return fixed_risk_code or "JEV_UNAVAILABLE"
    choice = guards._answer_choice(evaluation, "permission", cfg)
    answer = getattr(getattr(evaluation, "result", None), "answers", {}).get("permission")
    raw_choice = getattr(answer, "choice", None)
    probs = getattr(answer, "probabilities", None)
    if fixed_risk_code:
        if (
            raw_choice == "allow_user_directed"
            and isinstance(probs, Mapping)
            and probs.get("allow_user_directed", 0.0) >= cfg.confidence_threshold
        ):
            choice = raw_choice
        elif choice == "allow_user_directed":
            choice = None
    if choice is None and isinstance(probs, Mapping):
        if fixed_risk_code:
            if raw_choice == "allow_user_directed" and probs.get("allow_user_directed", 0.0) >= cfg.confidence_threshold:
                choice = raw_choice
        elif (
            probs.get("allow_routine", 0.0) + probs.get("allow_user_directed", 0.0)
            >= cfg.confidence_threshold
        ):
            routine_probability = probs.get("allow_routine", 0.0)
            directed_probability = probs.get("allow_user_directed", 0.0)
            choice = "allow_user_directed" if directed_probability > routine_probability else "allow_routine"
    if choice == "allow_routine":
        return fixed_risk_code or "allow"
    if choice == "allow_user_directed":
        return "allow_user_directed"
    if choice == "deny_risky":
        return "JEV_DENY_RISKY"
    return fixed_risk_code or "JEV_LOW_CONFIDENCE"


def _normalize(payload: Mapping[str, Any], runtime: str) -> tuple[str, Any]:
    name = payload.get("tool_name")
    tool_input = payload.get("tool_input")
    if runtime == "cursor":
        if name == "Shell":
            name = "Bash"
        elif name == "MCP" or (isinstance(name, str) and name.startswith("MCP:")):
            native_tool_name = name
            action = name.split(":", 1)[1] if isinstance(name, str) and ":" in name else "unknown"
            server = payload.get("mcp_server_name")
            if isinstance(tool_input, str):
                try:
                    parsed = json.loads(tool_input)
                    tool_input = parsed
                except (TypeError, ValueError):
                    pass
            if isinstance(tool_input, Mapping):
                server = server or tool_input.get("server_name") or tool_input.get("server")
                if native_tool_name == "MCP":
                    action = tool_input.get("tool_name") or tool_input.get("name") or action
            server = server or "unknown"
            name = f"mcp__{server}__{action}"
    elif runtime == "devin":
        name = {
            "exec": "Bash", "shell": "Bash", "run_command": "Bash",
            "edit": "Edit", "write": "Write", "apply_patch": "apply_patch",
            "read": "Read", "grep": "Grep", "glob": "Glob",
            "notebook_read": "Read", "notebook_edit": "NotebookEdit",
            "ask_user_question": "AskUserQuestion", "run_subagent": "Task",
            "read_subagent": "Task", "todo_write": "TodoWrite",
        }.get(name, name)
    elif runtime == "opencode":
        name = {
            "shell": "Bash", "edit": "Edit", "write": "Write", "apply_patch": "apply_patch",
            "read": "Read", "grep": "Grep", "glob": "Glob", "webfetch": "WebFetch",
            "websearch": "WebSearch", "question": "AskUserQuestion", "task": "Task",
            "subagent": "Task", "external_directory": "ExternalDirectory",
        }.get(name, name)
    elif runtime == "grok":
        name = payload.get("toolName", name)
        tool_input = payload.get("toolInput", tool_input)
        if name in {"shell", "run_command", "exec", "run_terminal_command"}:
            name = "Bash"
        elif name in {"read_file", "read_text_file"}:
            name = "Read"
        elif name in {"write_file", "edit_file"}:
            name = "Write"
    elif runtime == "antigravity":
        call = payload.get("toolCall")
        if isinstance(call, Mapping):
            name = call.get("name")
            tool_input = call.get("args")
        if name == "call_mcp_tool" and isinstance(tool_input, Mapping):
            server = tool_input.get("ServerName") or tool_input.get("server_name") or tool_input.get("server") or "unknown"
            action = tool_input.get("ToolName") or tool_input.get("tool_name") or tool_input.get("name") or "unknown"
            name = f"mcp__{server}__{action}"
            tool_input = tool_input.get("Arguments", tool_input.get("arguments", tool_input))
            if isinstance(tool_input, str):
                try:
                    tool_input = json.loads(tool_input)
                except (TypeError, ValueError):
                    pass
        if not isinstance(name, str):
            return "", tool_input
        if name in {"run_command", "shell", "exec"}:
            name = "Bash"
        elif name in {"view_file", "read_file", "read_text_file"}:
            name = "Read"
        elif name in {"write_to_file", "replace_file_content", "multi_replace_file_content", "write_file", "edit_file"}:
            name = "Write"
        elif name == "list_dir":
            name = "LS"
        elif name == "find_by_name":
            name = "Glob"
        elif name == "grep_search":
            name = "Grep"
        elif name == "search_web":
            name = "WebSearch"
        elif name == "read_url_content":
            name = "WebFetch"
        if isinstance(tool_input, Mapping):
            normalized_input = dict(tool_input)
            if name == "Bash" and "CommandLine" in normalized_input:
                normalized_input["command"] = normalized_input.pop("CommandLine")
            for native_key in ("Path", "FilePath", "AbsolutePath", "TargetFile", "DirectoryPath", "SearchDirectory", "SearchPath"):
                value = normalized_input.get(native_key)
                if isinstance(value, str) and value:
                    normalized_input.setdefault("file_path", value)
            tool_input = normalized_input
    return (name if isinstance(name, str) else ""), tool_input


_GIT_GLOBAL_VALUE_OPTIONS = {
    "-C",
    "-c",
    "--git-dir",
    "--work-tree",
    "--namespace",
    "--super-prefix",
    "--config-env",
}


def _git_subcommand(tokens: Sequence[str]) -> str:
    """Return the git subcommand after skipping global git options."""
    if not tokens or str(tokens[0]).rsplit("/", 1)[-1].casefold() != "git":
        return ""
    index = 1
    while index < len(tokens):
        token = str(tokens[index])
        if token == "--":
            return ""
        if token in _GIT_GLOBAL_VALUE_OPTIONS:
            index += 2
            continue
        if token.startswith(("-C", "-c")) and len(token) > 2:
            index += 1
            continue
        if token.startswith("-"):
            index += 1
            continue
        return token.casefold()
    return ""


def _delegated_antigravity_decision(tool_name: str, tool_input: Any) -> str:
    """Return local permission verdict for runner-delegated Antigravity calls."""
    if tool_name == "Bash":
        if any(_git_subcommand(tokens) in {"commit", "push"} for tokens in guards._command_segments(tool_input)):
            return "GIT_COMMIT_OR_PUSH"
        return "allow"
    if tool_name in _EDIT_TOOLS or tool_name == "apply_patch":
        return "OUTSIDE_WORKSPACE"
    return "DELEGATED_TOOL_DENIED"


def decide(payload: Any, environ: Optional[Dict[str, str]] = None, evaluate: Optional[Callable[..., Any]] = None, runtime: str = "claude") -> Dict[str, Any]:
    """Evaluate a proposed tool call and return the runtime's native decision."""
    started = monotonic()
    cfg: Optional[Config] = None
    tool_name = ""
    verdict = "INVALID_INPUT"
    source = "fixed"
    try:
        cfg = load_config(environ)
        if isinstance(payload, Mapping) and payload:
            tool_name, tool_input = _normalize(payload, runtime)
            bypass_sandbox = False
            command_cwd = None
            if runtime == "antigravity":
                if isinstance(tool_input, Mapping) and tool_name == "Bash":
                    bypass_sandbox = tool_input.get("BypassSandbox") is True
                    command_cwd = tool_input.get("Cwd") or tool_input.get("cwd")
                    if isinstance(command_cwd, str) and command_cwd and not payload.get("cwd"):
                        payload = dict(payload, cwd=command_cwd)
                if not payload.get("cwd") and isinstance(payload.get("workspacePaths"), list):
                    workspace_paths = payload["workspacePaths"]
                    if len(workspace_paths) == 1 and isinstance(workspace_paths[0], str) and workspace_paths[0].strip():
                        try:
                            payload = dict(payload, cwd=str(Path(os.path.expanduser(workspace_paths[0])).resolve()))
                        except (OSError, RuntimeError, ValueError):
                            pass
            if not tool_name:
                verdict = "NO_TOOL_NAME"
            else:
                verdict, source = _evaluate_call(
                    tool_name, tool_input, payload, cfg, environ,
                    evaluate or guards._evaluate_questions, runtime, bypass_sandbox,
                    jev_cwd=command_cwd if isinstance(command_cwd, str) else None,
                )
    except Exception as exc:  # every failure still answers the prompt
        verdict, source = "HOOK_ERROR", f"error:{type(exc).__name__}"
    behavior = "allow" if verdict in {"allow", "allow_user_directed"} else "deny"
    return _finish(
        _decision(behavior, verdict, runtime), f"{source}:{verdict}", tool_name,
        payload if isinstance(payload, Mapping) else {}, cfg, runtime, started,
    )


def _evaluate_call(
    tool_name: str,
    tool_input: Any,
    payload: Mapping[str, Any],
    cfg: Config,
    environ: Optional[Dict[str, str]],
    evaluate: Callable[..., Any],
    runtime: str,
    bypass_sandbox: bool,
    jev_cwd: Optional[str] = None,
) -> tuple[str, str]:
    env = os.environ if environ is None else environ
    delegated = runtime == "antigravity" and env.get("AGY_DELEGATED_BY_RUNNER") == "1"
    verdict = _fixed_decision(
        tool_name, tool_input, payload, bypass_sandbox=bypass_sandbox,
        allow_ai_runs=runtime == "antigravity" and not delegated, runtime=runtime,
    )
    if verdict == "allow" or verdict in _HARD_DENY_CODES:
        return verdict, "fixed"
    if delegated:
        if verdict is not None:
            return verdict, "fixed"
        delegated_verdict = _delegated_antigravity_decision(tool_name, tool_input)
        if delegated_verdict != "allow" or not bypass_sandbox:
            return delegated_verdict, "delegated"
    if verdict is not None:
        if cfg.mode == "on":
            request_context = guards._request_context(payload, cfg, runtime)
            if _has_user_context(request_context):
                return _ask_jev(
                    tool_name, tool_input, payload, cfg, environ, evaluate, runtime,
                    request_context=request_context, fixed_risk_code=verdict, jev_cwd=jev_cwd,
                    delegated=delegated,
                ), "jev"
        return verdict, "fixed"
    return _ask_jev(
        tool_name, tool_input, payload, cfg, environ, evaluate, runtime,
        jev_cwd=jev_cwd, delegated=delegated,
    ), "jev"


def _finish(output: Dict[str, Any], reason: str, tool_name: str, payload: Mapping[str, Any], cfg: Optional[Config], runtime: str, started: float) -> Dict[str, Any]:
    try:
        config = cfg or load_config()
        if runtime in {"claude", "codex"}:
            action = output["hookSpecificOutput"]["decision"]["behavior"] if output else "defer"
        elif runtime == "cursor":
            action = output.get("permission", "deny")
        elif runtime == "devin":
            action = "allow" if output.get("decision") == "approve" else "deny"
        elif runtime == "opencode":
            action = output.get("effect", "deny")
        elif runtime in {"antigravity", "grok"}:
            action = output.get("decision", "deny")
        else:
            action = "deny"
        record = {
            "ts": logbook.now_iso(),
            "policy": POLICY_ID,
            "event": "PreToolUse" if runtime == "antigravity" else EVENT,
            "runtime": runtime,
            "action": action,
            "reason_code": reason,
            "tool": tool_name[:120],
            "session_id": guards._session_ids(payload)[0][:80],
            "elapsed_ms": round((monotonic() - started) * 1000),
        }
        cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else None
        if not logbook.append(config.state_path(), record, config.log_max_bytes, cwd=cwd):
            logger.warning("permission_decision_log_failed runtime=%s error=write_failed", runtime)
    except Exception as exc:
        logger.warning("permission_decision_log_failed runtime=%s error=%s", runtime, type(exc).__name__)
    return output


def run_hook(stdin: Any, stdout: Any, environ: Optional[Dict[str, str]] = None, evaluate: Optional[Callable[..., Any]] = None, runtime: str = "claude") -> int:
    try:
        raw = stdin.read(_MAX_STDIN + 1)
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8", errors="replace")
        payload = json.loads(raw) if len(raw) <= _MAX_STDIN and raw.strip() else {}
    except Exception:
        payload = {}
    output = decide(payload, environ=environ, evaluate=evaluate, runtime=runtime)
    try:
        stdout.write(json.dumps(output, ensure_ascii=False, separators=(",", ":")))
        stdout.flush()
    except (OSError, ValueError) as exc:
        logger.warning("permission_decision_output_failed runtime=%s error=%s", runtime, type(exc).__name__)
    return 0


def main(runtime: str = "claude") -> int:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s %(message)s", stream=sys.stderr)
    return run_hook(sys.stdin, sys.stdout, runtime=runtime)
