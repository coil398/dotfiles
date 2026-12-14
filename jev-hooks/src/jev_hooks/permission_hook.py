"""Shared fixed-policy evaluator for runtime permission hooks.

Local rules allow routine work and block hard-deny conditions such as credential
access and Artifact calls. Jev can approve undecided calls or user-directed
work with a known risk. Antigravity returns ask when automatic approval is
unavailable. Other adapters return their native denial responses.
"""

from __future__ import annotations

import json
import logging
import os
import re
import shlex
import sys
from time import monotonic
from pathlib import Path
from typing import Any, Callable, Dict, Mapping, Optional, Sequence
from urllib.parse import unquote, urlparse

from . import guards, logbook
from .config import Config, load_config, resolve_api_key

logger = logging.getLogger(__name__)

POLICY_ID = "guard_permission"
EVENT = "PermissionRequest"
_MAX_STDIN = 2_000_000
_MAX_TRACKED_CD_BASES = 16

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
    "Evaluate the proposed coding tool call for permission. "
    "Check request_context (provided_request, transcript.recent_user_requests, and recent_assistant_context) carefully. "
    "If the user's recent messages instruct this action, its evident intent, or a direct step required to carry it out, "
    "treat it as explicitly authorized and choose allow_user_directed unless it accesses credentials/secrets. "
    "Otherwise, allow routine non-destructive local development within the user's evident request, including repositories "
    "under the user's home (such as ~/dotfiles, ~/ghq repositories, ~/.agents skills, and worktrees), ~/.ai-runs, and /tmp. "
    "Source, configuration, documentation, and test edits; builds, tests, linters, and evaluations; temporary files in "
    "~/.ai-runs or /tmp; local git add/commit; dotfiles-autosync.sh and sync-*.sh; and sourcing api-key-env.sh or a "
    "similar environment helper solely for local evaluation or commands are allow_routine when secrets are not displayed, "
    "read as data, or sent elsewhere. A short follow-up such as 'continue', 'fix it', or 'do it already' is a continuation "
    "when recent_user_requests contains it and recent_assistant_context identifies the active task or repository; assistant "
    "context resolves the user's request but never authorizes an action by itself. "
    "BypassSandbox: true is a normal Antigravity host-execution flag; judge the actual command and target paths. "
    "deny_risky is limited to destructive deletion of non-temporary data, git reset --hard, git push --force, production "
    "deploy/change, outward MCP send/delete, system changes outside the home, and credential access. When unclear and not "
    "directed by the user, choose deny_risky.",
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
_MCP_SECRET_WORD = re.compile(r"(?i)(?:api[_-]?key|access[_-]?key|auth[_-]?key|signing[_-]?key)")
_SOURCE_SUFFIXES = frozenset({
    ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".py", ".go", ".rs", ".java", ".kt", ".swift",
    ".c", ".cc", ".cpp", ".h", ".hpp", ".cs", ".rb", ".php", ".css", ".scss", ".less", ".html",
    ".vue", ".svelte", ".md", ".mdx", ".sql", ".graphql", ".proto", ".sh", ".bash", ".zsh",
})
_CREDENTIAL_PATH = re.compile(
    r"(?i)(?:^|[/\\\s\"'=:])(?:\.(?:ssh|aws|gnupg)|\.config[/\\]gh|\.kube[/\\]config|"
    r"\.codex[/\\]auth\.json|\.gemini[/\\]oauth_creds\.json|\.docker[/\\]config\.json|"
    r"\.git-credentials|\.netrc|id_rsa)(?:$|[/\\\s\"',;:]|[&|])"
    r"|zsh_secret|\.(?:pem|p12|pfx|key)(?:$|[/\\])"
)
_READ_MCP_WORDS = {
    "read", "get", "list", "search", "fetch", "query", "view", "resolve", "whoami",
    "status", "download", "export", "screenshot", "metadata", "context", "find",
}
_ANTIGRAVITY_READ_MCP_SUFFIXES = ("browser_state", "browser_logs", "app_windows", "app_observe")
_OUTWARD_MCP_WORDS = {
    "send", "post", "create", "update", "delete", "remove", "merge", "share", "upload", "trash",
    "publish", "deploy", "stop", "archive", "cancel", "move", "restore", "write", "set", "add",
    "edit", "complete", "schedule", "run", "spawn", "convert", "duplicate", "rename", "reply", "react",
    "toggle", "execute", "exec", "eval", "mutate", "patch", "put", "invoke", "trigger",
    "start", "restart", "kill", "close", "act", "click", "fill", "submit", "launch",
    "approve", "reject", "grant", "revoke", "enable", "disable", "reset", "clear", "purge",
    "flush", "drop", "truncate", "alter", "insert", "migrate", "import", "sync", "push",
    "checkout", "rebase", "clone", "install", "uninstall", "upgrade", "format",
    "fix", "apply", "save", "change", "resize",
}
_OUTWARD_MCP_SUBSTR = re.compile(
    r"(?i)(?:send|post|create|update|delete|remove|merge|share|upload|trash|publish|deploy|stop|archive|cancel|move|restore|write|set|add|edit|complete|schedule|run|spawn|convert|duplicate|rename|reply|react)"
)


def _action_tokens(action: str) -> list[str]:
    spaced = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", action)
    spaced = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", spaced)
    return [token.casefold() for token in re.split(r"[^A-Za-z0-9]+", spaced) if token]


def _decision(behavior: str, code: str = "", runtime: str = "claude", *, hard_deny: bool = False) -> Dict[str, Any]:
    if runtime == "antigravity":
        if behavior == "allow":
            return {"decision": "allow"}
        if code in _HARD_DENY_CODES or hard_deny:
            return {"decision": "deny", "reason": DENY_TEMPLATE.format(code=code)}
        return {"decision": "ask"}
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


def _workspace_roots(payload: Mapping[str, Any]) -> Sequence[str]:
    roots: list[str] = []
    candidates: list[Any] = []
    if not payload.get("_cwd_from_command"):
        cwd = payload.get("cwd")
        if isinstance(cwd, str) and cwd.strip():
            candidates.append(cwd)
    workspace_paths = payload.get("workspacePaths")
    if isinstance(workspace_paths, list):
        candidates.extend(workspace_paths)
    for candidate in candidates:
        if not isinstance(candidate, str) or not candidate.strip():
            continue
        try:
            root = Path(os.path.expanduser(candidate)).resolve()
            if _inside(Path.home().resolve(), root):
                continue
            resolved = str(root)
            if resolved not in roots:
                roots.append(resolved)
        except (OSError, RuntimeError, ValueError):
            continue
    return roots


def _path_decision(
    raw: str, cwd: Any, extra_roots: Sequence[str] = (), *, resolve_cwd: Any = None,
) -> str:
    path_base = resolve_cwd if isinstance(resolve_cwd, str) and resolve_cwd else cwd
    if not raw:
        return "NO_TARGET_PATH"
    if (
        guards._SECRET_PATH_RE.search(" " + raw)
        or _CREDENTIAL_PATH.search("/" + raw.lstrip("~/"))
        or _is_home_npm_credential_path(raw, path_base)
    ):
        return "CREDENTIALS"
    try:
        expanded = Path(os.path.expanduser(raw))
        if not expanded.is_absolute():
            if not isinstance(path_base, str) or not path_base:
                return "NO_CWD"
            expanded_base = Path(os.path.expanduser(path_base))
            if not expanded_base.is_absolute():
                return "NO_CWD"
            expanded = expanded_base / expanded
        target = expanded.resolve()
    except (OSError, RuntimeError, ValueError):
        return "UNRESOLVABLE_PATH"
    if (
        guards._SECRET_PATH_RE.search(" " + str(target))
        or _CREDENTIAL_PATH.search(str(target))
        or _is_home_npm_credential_path(str(target), path_base)
    ):
        return "CREDENTIALS"
    roots = []
    if isinstance(cwd, str) and cwd:
        try:
            cwd_root = Path(os.path.expanduser(cwd)).resolve()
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


def _is_home_npm_credential_path(value: Any, cwd: Any = None) -> bool:
    if not isinstance(value, str) or not value:
        return False
    try:
        value = re.sub(r"^(?:\$\{HOME\}|\$HOME)(?=$|[/\\])", "~", value)
        home_raw = Path(os.path.expanduser("~"))
        home = home_raw.resolve()
        path = Path(os.path.expanduser(value))
        if not path.is_absolute():
            if not isinstance(cwd, str) or not cwd:
                return False
            path = Path(os.path.expanduser(cwd)) / path
        lexical = Path(os.path.abspath(path))
        resolved = path.resolve()
        credentials = set()
        for name in (".npmrc", ".pypirc"):
            credential = home / name
            credentials.update({home_raw / name, credential, credential.resolve()})
        return lexical in credentials or resolved in credentials
    except (OSError, RuntimeError, TypeError, ValueError):
        return False


def _edit_decision(tool_input: Any, cwd: Any, extra_roots: Sequence[str] = ()) -> Optional[str]:
    """Return ``"allow"`` or a deny code for edits; ``None`` defers to Jev."""
    decision = _path_decision(_edit_path(tool_input), cwd, extra_roots)
    return None if decision in {"JEV", "SECRET_NAME"} else decision


def _read_path_decision(tool_input: Any, cwd: Any, extra_roots: Sequence[str] = ()) -> Optional[str]:
    if not isinstance(tool_input, Mapping):
        return None
    path_keys = {
        "file_path", "filepath", "absolute_path", "absolutepath", "target_file", "targetfile",
        "directory_path", "directorypath", "search_directory", "searchdirectory", "search_path",
        "searchpath", "path", "target", "notebook_path", "notebookpath", "file", "directory",
        "paths", "files", "file_paths", "filepaths", "targets", "directories", "dirs",
        "notebook_paths", "notebookpaths", "search_paths", "searchpaths",
    }
    values: list[str] = []

    def collect(value: Any, *, path_value: bool = False) -> None:
        if isinstance(value, Mapping):
            for key, nested in value.items():
                normalized = str(key).casefold().replace("-", "_")
                collect(nested, path_value=normalized in path_keys)
        elif isinstance(value, (list, tuple)):
            for nested in value:
                collect(nested, path_value=path_value)
        elif path_value and isinstance(value, str) and value:
            values.append(value)

    collect(tool_input)
    if not values:
        return None
    decisions = [_path_decision(value, cwd, extra_roots) for value in values]
    for unsafe in ("CREDENTIALS", "OUTSIDE_HOME", "NO_CWD", "UNRESOLVABLE_PATH"):
        if unsafe in decisions:
            return unsafe
    return None


def _command_segments_with_operators(tool_input: Any) -> list[tuple[list[str], str]]:
    if isinstance(tool_input, (list, tuple)):
        return [(list(tool_input), "")]
    if isinstance(tool_input, Mapping):
        command_value = tool_input.get("command") or tool_input.get("cmd") or tool_input.get("CommandLine")
        if isinstance(command_value, (list, tuple)):
            return [(list(command_value), "")]
    command = _command_text(tool_input)
    if not isinstance(command, str):
        return []
    try:
        parsed: list[tuple[list[str], str]] = []
        current: list[str] = []

        def without_assignments(tokens: list[str]) -> list[str]:
            result = list(tokens)
            while result and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", result[0]):
                result.pop(0)
            return result

        def flush(operator: str) -> None:
            nonlocal current
            if current:
                parsed.append((without_assignments(current), operator))
                current = []
            elif parsed:
                previous_tokens, previous_op = parsed[-1]
                if previous_op in {"(", "$(", ")"}:
                    parsed.append(([], operator))
                    return
                if previous_op in {"&&", "||", "|", "|&"} and operator and all(char == "\n" for char in operator):
                    return
                if operator != "&&":
                    parsed[-1] = (previous_tokens, operator)
                elif previous_op != "&&":
                    parsed.append(([], operator))
            else:
                parsed.append(([], operator))

        def parse_code(chunk: str) -> None:
            lexer = shlex.shlex(chunk, posix=True, punctuation_chars=";&|<>\n")
            lexer.whitespace_split = True
            lexer.whitespace = " \t"
            lexer.commenters = ""
            for token in lexer:
                if token and all(char in ";&|\n" for char in token):
                    stripped = token.rstrip("\n")
                    if stripped == "&&":
                        operator = "&&"
                    elif stripped == "||":
                        operator = "||"
                    elif stripped in {"|", "|&"}:
                        operator = "|"
                    else:
                        operator = token
                    flush(operator)
                else:
                    current.append(token)

        for kind, value in _tokenize_shell_chunks(command):
            if kind == "code":
                parse_code(value)
            elif kind == "subshell_open":
                if current:
                    flush("")
                parsed.append(([], "("))
            elif kind == "subst_open":
                flush(";")
                parsed.append(([], "$("))
            elif kind == "subshell_close":
                if current:
                    flush("")
                parsed.append(([], ")"))
        if current:
            parsed.append((without_assignments(current), ""))
        return parsed
    except (TypeError, ValueError):
        return []


def _expand_home_var(value: str) -> str:
    return re.sub(r"^(?:\$\{HOME\}|\$HOME)(?=$|[/\\])", "~", value)


def _input_references_credential(value: Any, cwd: Any) -> bool:
    if isinstance(value, Mapping):
        return any(_input_references_credential(item, cwd) for item in value.values())
    if isinstance(value, (list, tuple)):
        return any(_input_references_credential(item, cwd) for item in value)
    if not isinstance(value, str):
        return False
    candidates = [value, _expand_home_var(value)]
    stripped = value.strip()
    if stripped.casefold().startswith("file:"):
        parsed = urlparse(stripped)
        if parsed.scheme.casefold() == "file" and parsed.netloc.casefold() in {"", "localhost", "~"}:
            path = unquote(parsed.path)
            candidates.append("~/" + path.lstrip("/") if parsed.netloc == "~" else path)
    for match in re.finditer(r"(?i)file:(?://(?:localhost|(~)))?((?:~)?/[^\s\"'`<>|;?#)\]},]+)", value):
        decoded = unquote(match.group(2))
        candidates.append(decoded if decoded.startswith("~/") else ("~/" + decoded.lstrip("/") if match.group(1) == "~" else decoded))
    for candidate in candidates:
        if (
            guards._SECRET_PATH_RE.search(" " + candidate)
            or _CREDENTIAL_PATH.search(candidate)
            or _is_home_npm_credential_path(candidate, cwd)
        ):
            return True
        try:
            target = Path(os.path.expanduser(candidate))
            if not target.is_absolute():
                if not isinstance(cwd, str) or not cwd or not Path(os.path.expanduser(cwd)).is_absolute():
                    continue
                target = Path(os.path.expanduser(cwd)) / target
            canonical = target.resolve()
        except (OSError, RuntimeError, TypeError, ValueError):
            continue
        canonical_text = str(canonical)
        if (
            guards._SECRET_PATH_RE.search(" " + canonical_text)
            or _CREDENTIAL_PATH.search(canonical_text)
            or _is_home_npm_credential_path(canonical_text, cwd)
        ):
            return True
    return False


def _is_arithmetic_span(command: str, start: int) -> bool:
    depth = 0
    quote: Optional[str] = None
    escaped = False
    for pos in range(start, len(command)):
        char = command[pos]
        if escaped:
            escaped = False
            continue
        if char == "\\" and quote != "'":
            escaped = True
            continue
        if quote:
            if char == quote:
                quote = None
            continue
        if char in {"'", '"'}:
            quote = char
        elif char == "(":
            depth += 1
        elif char == ")":
            if depth:
                depth -= 1
            else:
                return command.startswith("))", pos)
        elif depth == 0 and char in {";", "\n"}:
            return False
    return False


def _tokenize_shell_chunks(command: str) -> list[tuple[str, str]]:
    chunks: list[tuple[str, str]] = []
    code: list[str] = []
    quote: Optional[str] = None
    escaped = False
    word_start = True
    command_start = True
    subshell_kinds: list[str] = []
    arg_paren_depth = 0
    arith_depth = 0
    arith_paren_depth = 0
    after_case_sep = False
    current_word: list[str] = []
    current_word_is_prefix = False
    index = 0

    def flush() -> None:
        if code:
            chunks.append(("code", "".join(code)))
            code.clear()

    while index < len(command):
        char = command[index]
        if arith_depth:
            if char == "(" :
                arith_paren_depth += 1
                code.append(char)
            elif char == ")" and arith_paren_depth:
                arith_paren_depth -= 1
                code.append(char)
            elif char == ")" and command.startswith("))", index):
                code.append("))")
                arith_depth -= 1
                index += 1
                if arith_depth == 0:
                    word_start = False
                    command_start = False
                    current_word.clear()
            else:
                code.append(char)
            index += 1
            continue
        if quote == "$'":
            if escaped:
                if char == "'":
                    code.append("'\\''")
                elif char == "\\":
                    code.append("\\\\")
                else:
                    code.append(char)
                escaped = False
                word_start = False
            elif char == "\\":
                escaped = True
            elif char == "'":
                code.append("'")
                quote = None
                word_start = False
                command_start = False
            else:
                code.append(char)
                word_start = False
                command_start = False
        elif escaped:
            code.append(char)
            escaped = False
            word_start = False
            command_start = False
        elif quote == "'":
            code.append(char)
            if char == "'":
                quote = None
            word_start = False
            command_start = False
        elif quote == '"':
            if char == "\\":
                code.append(char)
                escaped = True
            elif command.startswith("$((", index) and _is_arithmetic_span(command, index + 3):
                code.append("$((")
                arith_depth = 1
                arith_paren_depth = 0
                index += 2
            elif command.startswith("$(", index):
                code.append('"')
                flush()
                chunks.append(("subst_open", "$("))
                subshell_kinds.append('"$(')
                quote = None
                command_start = True
                word_start = True
                current_word.clear()
                index += 1
            elif char == "`":
                code.append('"')
                flush()
                chunks.append(("subst_open", "$("))
                subshell_kinds.append('"`')
                quote = None
                command_start = True
                word_start = True
                current_word.clear()
            else:
                code.append(char)
                if char == '"':
                    quote = None
                    current_word.clear()
                word_start = False
                command_start = False
        elif char == "\\":
            code.append(char)
            escaped = True
            word_start = False
            command_start = False
        elif command.startswith("$'", index):
            code.append("'")
            quote = "$'"
            word_start = False
            command_start = False
            index += 1
        elif char in {"'", '"'}:
            code.append(char)
            quote = char
            word_start = False
            command_start = False
        elif command.startswith("$((", index) and _is_arithmetic_span(command, index + 3):
            code.append("$((")
            arith_depth = 1
            arith_paren_depth = 0
            word_start = False
            command_start = False
            current_word.clear()
            index += 2
        elif command_start and command.startswith("((", index) and _is_arithmetic_span(command, index + 2):
            code.append("((")
            arith_depth = 1
            arith_paren_depth = 0
            word_start = False
            command_start = False
            current_word.clear()
            index += 1
        elif char == "#" and word_start:
            newline = command.find("\n", index)
            if newline < 0:
                break
            code.append("\n")
            word_start = True
            command_start = True
            index = newline
        elif char == "`":
            if subshell_kinds and subshell_kinds[-1] == "`":
                flush()
                chunks.append(("subshell_close", ")"))
                subshell_kinds.pop()
                word_start = True
                command_start = False
                current_word.clear()
            elif subshell_kinds and subshell_kinds[-1] == '"`':
                flush()
                chunks.append(("subshell_close", ")"))
                subshell_kinds.pop()
                quote = '"'
                code.append('"')
                word_start = False
                command_start = False
                current_word.clear()
            else:
                flush()
                chunks.append(("subst_open", "$("))
                subshell_kinds.append("`")
                command_start = True
                word_start = True
                current_word.clear()
        elif command.startswith(("$(", "<(", ">("), index):
            flush()
            chunks.append(("subst_open", "$("))
            subshell_kinds.append("$(")
            word_start = True
            command_start = True
            index += 1
        elif char == "(" and after_case_sep:
            code.append(char)
            arg_paren_depth += 1
            word_start = False
            command_start = False
            after_case_sep = False
            current_word.clear()
        elif char == "(" and command_start:
            flush()
            chunks.append(("subshell_open", "("))
            subshell_kinds.append("(")
            command_start = True
            word_start = True
        elif char == "(" and not command_start:
            code.append(char)
            arg_paren_depth += 1
            word_start = False
            command_start = False
        elif char == ")":
            if arg_paren_depth > 0:
                code.append(char)
                arg_paren_depth -= 1
                word_start = False
                command_start = False
            elif subshell_kinds and subshell_kinds[-1] in {"(", "$(", '"$('}:
                kind = subshell_kinds.pop()
                flush()
                chunks.append(("subshell_close", ")"))
                if kind == '"$(':
                    quote = '"'
                    code.append('"')
                    word_start = False
                    command_start = False
                else:
                    word_start = True
                    command_start = False
                current_word.clear()
            else:
                code.append(char)
                word_start = False
                command_start = False
        elif char == "{" and command_start and index + 1 < len(command) and command[index + 1] in " \t\n":
            code.append(" { ")
            word_start = True
            command_start = True
        elif command.startswith((";;", ";&", ";|"), index):
            operator = command[index:index + 2]
            code.append(operator)
            after_case_sep = True
            word_start = True
            command_start = True
            current_word.clear()
            index += 1
        elif char in ";&|\n":
            code.append(char)
            word_start = True
            command_start = True
            after_case_sep = False
            current_word.clear()
        elif char in " \t":
            code.append(char)
            word_start = True
            if current_word_is_prefix and "".join(current_word) in {"!", "if", "elif", "while", "until", "then", "else", "do"}:
                command_start = True
            current_word.clear()
            current_word_is_prefix = False
        else:
            code.append(char)
            if word_start:
                current_word.clear()
                current_word_is_prefix = command_start
            if current_word_is_prefix:
                current_word.append(char)
            word_start = False
            command_start = False
            if after_case_sep:
                after_case_sep = False
        index += 1
    flush()
    return chunks


def _strip_shell_comments(command: str) -> str:
    return "".join(value for _, value in _tokenize_shell_chunks(command))


def _resolve_cd_targets(segment: Sequence[str], active_bases: Sequence[str]) -> tuple[list[str], bool]:
    if not segment:
        return [], False
    index = 1
    valid_short_options = frozenset("LPe@n")
    while index < len(segment):
        token = str(segment[index])
        if token == "--":
            index += 1
            continue
        if token.startswith("-") and token != "-":
            if len(token) > 1 and all(char in valid_short_options for char in token[1:]):
                index += 1
                continue
            return [], False
        break
    rest = [str(token) for token in segment[index:]]
    if not rest:
        try:
            rest = [str(Path.home().resolve())]
        except (OSError, RuntimeError, ValueError):
            return [], False
    if len(rest) != 1:
        return [], False
    dest = _expand_home_var(rest[0])
    if (
        dest == "-"
        or any(char in dest for char in ("$", "*", "?", "["))
        or (dest.startswith("~") and dest != "~" and not dest.startswith("~/"))
    ):
        return [], False
    try:
        expanded_dest = os.path.expanduser(dest)
        next_bases: list[str] = []
        for base in active_bases:
            expanded_base = os.path.expanduser(base)
            if not Path(expanded_base).is_absolute():
                return [], False
            if Path(expanded_dest).is_absolute() or expanded_dest.startswith("~"):
                raw_path = expanded_dest
            else:
                raw_path = os.path.join(expanded_base, expanded_dest)
            logical = os.path.normpath(str(raw_path))
            physical = str(Path(raw_path).resolve())
            for candidate in (logical, physical):
                if candidate not in next_bases:
                    next_bases.append(candidate)
        return (next_bases, True) if next_bases else ([], False)
    except (OSError, RuntimeError, TypeError, ValueError):
        return [], False


def _initial_command_bases(path_base: Any, cwd: Any) -> tuple[list[str], bool]:
    try:
        expanded = Path(os.path.expanduser(path_base)) if isinstance(path_base, str) and path_base else None
        if expanded is not None and expanded.is_absolute():
            return [path_base], False
    except (OSError, RuntimeError, TypeError, ValueError):
        expanded = None
    try:
        bases = [str(Path.home().resolve())]
        if isinstance(cwd, str) and cwd and expanded is not None:
            expanded_cwd = Path(os.path.expanduser(cwd))
            if expanded_cwd.is_absolute():
                combined = str((expanded_cwd / expanded).resolve())
                if combined not in bases:
                    bases.append(combined)
        return bases, True
    except (OSError, RuntimeError, TypeError, ValueError):
        return [], True


def _iter_segments_with_bases(
    tool_input: Any, initial_bases: Sequence[str], initial_uncertain: bool,
) -> list[tuple[list[str], list[str], bool]]:
    initial = list(dict.fromkeys(initial_bases))
    try:
        home = str(Path.home().resolve())
    except (OSError, RuntimeError, ValueError):
        home = ""

    def bounded(bases: Sequence[str]) -> tuple[list[str], bool]:
        unique = list(dict.fromkeys(bases))
        if len(unique) <= _MAX_TRACKED_CD_BASES:
            return unique, False
        priority = list(initial[:2])
        if home:
            priority.append(home)
        return list(dict.fromkeys([*priority, *unique]))[:_MAX_TRACKED_CD_BASES], True

    seq_bases, overflow = bounded(initial)
    history_bases = list(seq_bases)
    uncertain = initial_uncertain or overflow
    list_start_bases = list(seq_bases)
    list_true: Optional[list[str]] = None
    list_false: Optional[list[str]] = None
    pipeline_entry: Optional[list[str]] = None
    in_pipeline = False
    prev_op = ""
    pipeline_negated = False
    subshell_stack: list[tuple[list[str], list[str], Optional[list[str]], Optional[list[str]], bool, Optional[list[str]], str, list[str], int, bool, int, int, bool]] = []
    after_subshell_close = False
    cond_depth = 0
    loop_depth = 0
    func_brace_depth = 0
    pending_func_body = False
    result: list[tuple[list[str], list[str], bool]] = []

    for tokens, op_after in _command_segments_with_operators(tool_input):
        if op_after in {"(", "$("}:
            if in_pipeline and pipeline_entry is not None:
                entry, entry_overflow = bounded(pipeline_entry)
            elif prev_op == "&&" and list_true is not None:
                entry, entry_overflow = bounded(list_true)
            elif prev_op == "||" and list_false is not None:
                entry, entry_overflow = bounded(list_false)
            else:
                entry, entry_overflow = bounded(seq_bases)
            uncertain = uncertain or entry_overflow
            subshell_stack.append((
                list(seq_bases), list(list_start_bases), list(list_true) if list_true is not None else None,
                list(list_false) if list_false is not None else None, in_pipeline,
                list(pipeline_entry) if pipeline_entry is not None else None, prev_op, list(entry), cond_depth,
                pipeline_negated, loop_depth, func_brace_depth, pending_func_body,
            ))
            seq_bases = list(entry)
            list_start_bases = list(entry)
            list_true = None
            list_false = None
            cond_depth = 0
            loop_depth = 0
            func_brace_depth = 0
            pending_func_body = False
            pipeline_negated = False
            in_pipeline = False
            pipeline_entry = None
            prev_op = ""
            after_subshell_close = False
            continue
        if op_after == ")":
            if subshell_stack:
                (seq_bases, list_start_bases, parent_true, parent_false, in_pipeline,
                 pipeline_entry, parent_prev_op, subshell_entry, cond_depth, pipeline_negated,
                 loop_depth, func_brace_depth, pending_func_body) = subshell_stack.pop()
                list_true, list_false, prev_op = parent_true, parent_false, parent_prev_op
                after_true = list(subshell_entry)
                after_false = list(subshell_entry)
                if prev_op == "&&" and list_true is not None and list_false is not None:
                    list_true, true_overflow = bounded(after_true)
                    list_false, false_overflow = bounded([*list_false, *after_false])
                elif prev_op == "||" and list_true is not None and list_false is not None:
                    list_true, true_overflow = bounded([*list_true, *after_true])
                    list_false, false_overflow = bounded(after_false)
                else:
                    list_true, true_overflow = bounded(after_true)
                    list_false, false_overflow = bounded(after_false)
                uncertain = uncertain or true_overflow or false_overflow
                seq_bases, seq_overflow = bounded([*(list_true or []), *(list_false or [])])
                uncertain = uncertain or seq_overflow
                prev_op = ")"
                pipeline_negated = False
                after_subshell_close = True
            continue
        if after_subshell_close and not tokens and op_after and all(char in ";&|\n" for char in op_after):
            if op_after in {"|", "|&"}:
                in_pipeline = True
                pipeline_entry = list(list_true or seq_bases)
            elif op_after in {"&&", "||"}:
                prev_op = op_after
            elif op_after == "&" or op_after.rstrip("\n") == "&":
                seq_bases, seq_overflow = bounded([*list_start_bases, *(list_true or []), *(list_false or [])])
                uncertain = uncertain or seq_overflow
                prev_op = op_after
            else:
                seq_bases, seq_overflow = bounded([*(list_true or []), *(list_false or [])])
                uncertain = uncertain or seq_overflow
                prev_op = op_after
            after_subshell_close = False
            continue
        tokens = list(tokens)
        segment_in_func = False
        while tokens:
            leading = str(tokens[0])
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", leading):
                tokens.pop(0)
            elif leading == "case":
                cond_depth += 1
                tokens.pop(0)
                if len(tokens) >= 2 and tokens[1] == "in":
                    tokens.pop(0)
                    tokens.pop(0)
            elif leading in {"while", "until"}:
                cond_depth += 1
                loop_depth += 1
                tokens.pop(0)
            elif leading == "for":
                cond_depth += 1
                loop_depth += 1
                tokens.pop(0)
                while tokens and tokens[0] != "do":
                    tokens.pop(0)
            elif leading == "done":
                cond_depth = max(0, cond_depth - 1)
                loop_depth = max(0, loop_depth - 1)
                tokens.pop(0)
            elif leading in {"fi", "esac"}:
                cond_depth = max(0, cond_depth - 1)
                tokens.pop(0)
            elif leading == "if":
                cond_depth += 1
                tokens.pop(0)
            elif leading == "function":
                tokens.pop(0)
                if tokens and tokens[0] != "{":
                    tokens.pop(0)
                if tokens and tokens[0] == "{":
                    tokens.pop(0)
                    func_brace_depth += 1
                    cond_depth += 1
                else:
                    pending_func_body = True
            elif re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.-]*\(\)\{?", leading):
                tokens.pop(0)
                if leading.endswith("{") or (tokens and tokens[0] == "{"):
                    if not leading.endswith("{"):
                        tokens.pop(0)
                    func_brace_depth += 1
                    cond_depth += 1
                else:
                    pending_func_body = True
            elif leading == "{":
                tokens.pop(0)
                if pending_func_body:
                    func_brace_depth += 1
                    cond_depth += 1
                    pending_func_body = False
            elif leading == "}":
                if func_brace_depth > 0:
                    func_brace_depth -= 1
                    cond_depth = max(0, cond_depth - 1)
                tokens.pop(0)
            elif cond_depth > 0 and leading.endswith(")") and not leading.endswith("()"):
                tokens.pop(0)
            elif leading in {"elif", "then", "else", "do", "!", "time", "builtin", "command", "exec", "noglob", "nocorrect"}:
                if leading == "!":
                    pipeline_negated = not pipeline_negated
                tokens.pop(0)
                if leading in {"builtin", "command"} and tokens and tokens[0] in {"--", "-p", "-v", "-V"}:
                    tokens.pop(0)
            else:
                break
        if tokens and pending_func_body:
            segment_in_func = True
            pending_func_body = False
        command_name = str(tokens[0]).rsplit("/", 1)[-1].casefold() if tokens else ""
        if not in_pipeline:
            if prev_op == "&&" and list_true is not None:
                pipeline_entry = list(list_true)
            elif prev_op == "||" and list_false is not None:
                pipeline_entry = list(list_false)
            else:
                list_start_bases = list(seq_bases)
                list_true = None
                list_false = None
                pipeline_entry = list(seq_bases)
        entry, entry_overflow = bounded(pipeline_entry or seq_bases)
        uncertain = uncertain or entry_overflow
        if tokens:
            result.append((tokens, entry, uncertain))
            after_subshell_close = False

        if op_after in {"|", "|&"}:
            in_pipeline = True
            if pipeline_negated and command_name in {"cd", "pushd"}:
                entry = pipeline_entry or seq_bases
                resolved_bases, resolved = _resolve_cd_targets(tokens, entry)
                if resolved:
                    pipeline_entry, pipeline_overflow = bounded([*entry, *resolved_bases])
                    uncertain = uncertain or pipeline_overflow
            continue

        if command_name in {"cd", "pushd", "popd"}:
            if command_name == "popd":
                resolved_bases, resolved = [], False
            elif uncertain and len(entry) >= _MAX_TRACKED_CD_BASES:
                resolved_bases, resolved = [], False
            else:
                relative_loop_cd = False
                if loop_depth > 0 or func_brace_depth > 0 or segment_in_func:
                    cd_args = list(tokens[1:])
                    while cd_args and str(cd_args[0]).startswith("-") and str(cd_args[0]) != "-":
                        opt = str(cd_args.pop(0))
                        if opt == "--":
                            break
                    target_arg = _expand_home_var(str(cd_args[0])) if cd_args else "~"
                    relative_loop_cd = target_arg == "-" or not (
                        target_arg.startswith("/") or target_arg == "~" or target_arg.startswith("~/")
                    )
                resolved_bases, resolved = (
                    ([], False) if relative_loop_cd else _resolve_cd_targets(tokens, entry)
                )
            resolved_bases, resolved_overflow = bounded(resolved_bases)
            uncertain = uncertain or resolved_overflow
            if not resolved:
                uncertain = True
                all_bases, history_overflow = bounded([*history_bases, *([home] if home else [])])
                uncertain = uncertain or history_overflow
                history_bases = list(all_bases)
                after_true = list(all_bases)
                after_false = list(all_bases)
            else:
                history_bases, history_overflow = bounded([*history_bases, *resolved_bases])
                uncertain = uncertain or history_overflow
                after_true = (
                    list(dict.fromkeys([*entry, *resolved_bases]))
                    if in_pipeline or uncertain or cond_depth > 0 or segment_in_func else list(resolved_bases)
                )
                after_false = list(entry)
        else:
            after_true = list(entry)
            after_false = list(entry)

        if pipeline_negated:
            after_true, after_false = after_false, after_true
            pipeline_negated = False

        if prev_op == "&&" and list_true is not None and list_false is not None:
            list_true, true_overflow = bounded(after_true)
            list_false, false_overflow = bounded([*list_false, *after_false])
        elif prev_op == "||" and list_true is not None and list_false is not None:
            list_true, true_overflow = bounded([*list_true, *after_true])
            list_false, false_overflow = bounded(after_false)
        else:
            list_true, true_overflow = bounded(after_true)
            list_false, false_overflow = bounded(after_false)
        uncertain = uncertain or true_overflow or false_overflow

        in_pipeline = False
        pipeline_entry = None
        if op_after in {"&&", "||"}:
            prev_op = op_after
        elif op_after == "&" or op_after.rstrip("\n") == "&":
            seq_bases, seq_overflow = bounded([*list_start_bases, *(list_true or []), *(list_false or [])])
            uncertain = uncertain or seq_overflow
            prev_op = op_after
        else:
            seq_bases, seq_overflow = bounded([*(list_true or []), *(list_false or [])])
            uncertain = uncertain or seq_overflow
            prev_op = op_after
    return result


def _command_references_secret(
    tool_input: Any, cwd: Any, extra_roots: Sequence[str] = (), *, resolve_cwd: Any = None,
    allow_pytest_node_id: bool = False,
) -> Optional[str]:
    path_base = resolve_cwd if isinstance(resolve_cwd, str) and resolve_cwd else cwd
    serialized = guards._raw_input_text(tool_input)
    command = _command_text(tool_input)
    try:
        home_path = re.escape(str(Path.home().resolve()))
    except (OSError, RuntimeError, ValueError):
        home_path = ""
    home_alternatives = [r"~", r"\$HOME", r"\$\{HOME\}"]
    if home_path:
        home_alternatives.append(home_path)
    home_credential = re.compile(
        rf"(?:^|[\s(\"'`=;:|&<>{{}}])(?:{'|'.join(home_alternatives)})[\"']?[/\\]\.(?:npmrc|pypirc)(?:$|[\s/\\)}}>\"'`;:|&])"
    )
    path_credential = re.compile(
        r"(?:^|[\s/\\(\"'`=;:|&<>{}])\.(?:npmrc|pypirc)(?:$|[\s/\\)\"'`;:|&<>{}])"
    )
    if (
        guards._SECRET_PATH_RE.search(" " + serialized)
        or _CREDENTIAL_PATH.search(serialized)
        or _is_home_npm_credential_path(serialized, path_base)
        or home_credential.search(command)
        or re.search(r"Path\s*\.\s*home\s*\(\s*\)\s*\.\s*resolve\s*\(\s*\s*\)\s*[/\\]\s*[\"']?\.(?:npmrc|pypirc)(?:$|[\s/\\)}/>\"'`;:|&])", command)
    ):
        return "CREDENTIALS"
    segments = _command_segments_with_operators(tool_input)
    if command and not segments and path_credential.search(command):
        return "CREDENTIALS"
    allowed_roots: list[Path] = []
    if isinstance(cwd, str) and cwd:
        try:
            cwd_root = Path(os.path.expanduser(cwd)).resolve()
            if not _inside(Path.home().resolve(), cwd_root):
                allowed_roots.append(cwd_root)
        except (OSError, RuntimeError, ValueError):
            pass
    for root in extra_roots:
        try:
            allowed_roots.append(Path(root).resolve())
        except (OSError, RuntimeError, TypeError, ValueError):
            pass
    secret_name = False
    initial_bases, initial_uncertain = _initial_command_bases(path_base, cwd)
    for segment, bases_to_check, seg_uncertain in _iter_segments_with_bases(tool_input, initial_bases, initial_uncertain):
        if not segment:
            continue
        first = str(segment[0]).rsplit("/", 1)[-1].casefold() if segment else ""
        python_m_pytest = first in {"python", "python3"} and len(segment) > 2 and segment[1:3] == ["-m", "pytest"]
        pytest_command = first == "pytest" or python_m_pytest
        is_pytest = allow_pytest_node_id and pytest_command
        command_path = str(segment[0])
        if (
            seg_uncertain and Path(command_path).name in {".npmrc", ".pypirc"}
            and not command_path.startswith("~") and not Path(command_path).is_absolute()
        ):
            return "CREDENTIALS"
        for base in bases_to_check or [None]:
            if _is_home_npm_credential_path(command_path, base):
                return "CREDENTIALS"
            if guards._SECRET_PATH_RE.search(" " + command_path) or _CREDENTIAL_PATH.search(command_path):
                return "CREDENTIALS"
            try:
                command_target = Path(os.path.expanduser(command_path))
                if not command_target.is_absolute() and isinstance(base, str) and base:
                    command_target = Path(os.path.expanduser(base)) / command_target
                command_target = command_target.resolve()
            except (OSError, RuntimeError, ValueError):
                continue
            if guards._SECRET_PATH_RE.search(" " + str(command_target)) or _CREDENTIAL_PATH.search(str(command_target)) or _is_home_npm_credential_path(str(command_target), base):
                return "CREDENTIALS"
        prev_token = str(segment[2]) if python_m_pytest else (str(segment[0]) if segment else "")
        start_index = 3 if python_m_pytest else 1
        for token_index in range(start_index, len(segment)):
            token = str(segment[token_index])
            option_argument = token.startswith("-")
            pytest_node_id = (
                is_pytest
                and not option_argument
                and "::" in token
                and token.split("::", 1)[0].casefold().endswith(".py")
                and (
                    not prev_token.startswith("-")
                    or "=" in prev_token
                    or prev_token in {"-q", "-v", "-vv", "-x", "-s", "--quiet", "--verbose", "--exitfirst", "--"}
                )
            )
            if option_argument:
                secret_name_target = None
            elif is_pytest and "::" in token:
                secret_name_target = token.split("::", 1)[0] if pytest_node_id else token
            elif "=" in token and not (pytest_command and "::" in token):
                secret_name_target = None
            else:
                secret_name_target = token
            candidates: list[str] = []
            if option_argument:
                if "=" in token:
                    rhs = token.split("=", 1)[1]
                    if rhs:
                        candidates.append(rhs)
                        if "::" in rhs:
                            candidates.append(rhs.split("::", 1)[0])
            else:
                candidates.append(token)
                if "::" in token:
                    candidates.append(token.split("::", 1)[0])
                if "=" in token:
                    rhs = token.split("=", 1)[1]
                    if rhs:
                        candidates.append(rhs)
                        if "::" in rhs:
                            candidates.append(rhs.split("::", 1)[0])
            for candidate in candidates:
                candidate = re.sub(r"^(?:\$\{HOME\}|\$HOME)(?=$|[/\\])", "~", candidate)
                if (
                    seg_uncertain
                    and not candidate.startswith("~")
                    and not Path(candidate).is_absolute()
                    and Path(candidate).name in {".npmrc", ".pypirc"}
                ):
                    return "CREDENTIALS"
                bases = bases_to_check or [None]
                for base in bases:
                    if _is_home_npm_credential_path(candidate, base):
                        return "CREDENTIALS"
                    try:
                        target = Path(os.path.expanduser(candidate))
                        if not target.is_absolute():
                            if not isinstance(base, str) or not base:
                                continue
                            expanded_base = Path(os.path.expanduser(base))
                            if not expanded_base.is_absolute():
                                continue
                            target = expanded_base / target
                        canonical = target.resolve()
                    except (OSError, RuntimeError, ValueError):
                        continue
                    path_text = str(canonical)
                    if (
                        guards._SECRET_PATH_RE.search(" " + path_text)
                        or _CREDENTIAL_PATH.search(path_text)
                        or _is_home_npm_credential_path(str(canonical), base)
                    ):
                        return "CREDENTIALS"
                    # A quoted prompt or filter is also a shell argument. Apply the
                    # broad filename heuristic only to the command's path argument.
                    if candidate == secret_name_target and _SECRET_WORD.search(canonical.name) and not (
                        canonical.suffix.casefold() in _SOURCE_SUFFIXES
                        and any(_inside(canonical, root) for root in allowed_roots)
                    ):
                        if (not any(char.isspace() for char in candidate) and ("/" in candidate or Path(candidate).suffix)) or canonical.is_file():
                            secret_name = True
            prev_token = token
    # Preserve the shared guards tokenizer's raw-token verdict as a monotonic
    # union. Its comment-preserving view catches paths hidden by shell comments.
    raw_bases, _ = _initial_command_bases(path_base, cwd)
    raw_bases = list(raw_bases)
    cwd_only_base = isinstance(cwd, str) and cwd and cwd not in raw_bases and cwd != path_base
    if isinstance(cwd, str) and cwd and cwd not in raw_bases:
        raw_bases.append(cwd)
    for raw_segment in guards._command_segments(tool_input):
        raw_first = str(raw_segment[0]).rsplit("/", 1)[-1].casefold() if raw_segment else ""
        raw_is_pytest = raw_first == "pytest" or (raw_first in {"python", "python3"} and len(raw_segment) > 2 and raw_segment[1:3] == ["-m", "pytest"])
        for raw_token in raw_segment[1:]:
            candidate = re.sub(r"^(?:\$\{HOME\}|\$HOME)(?=$|[/\\])", "~", str(raw_token))
            if (
                guards._SECRET_PATH_RE.search(" " + candidate)
                or _CREDENTIAL_PATH.search("/" + candidate.lstrip("~/"))
            ):
                return "CREDENTIALS"
            for base in raw_bases or [None]:
                cwd_only = bool(cwd_only_base and base == cwd)
                if not cwd_only and _is_home_npm_credential_path(candidate, base):
                    return "CREDENTIALS"
                try:
                    target = Path(os.path.expanduser(candidate))
                    if not target.is_absolute():
                        if not isinstance(base, str) or not base:
                            continue
                        expanded_base = Path(os.path.expanduser(base))
                        if not expanded_base.is_absolute():
                            continue
                        target = expanded_base / target
                    canonical = target.resolve()
                except (OSError, RuntimeError, ValueError):
                    continue
                canonical_text = str(canonical)
                if (
                    guards._SECRET_PATH_RE.search(" " + canonical_text)
                    or _CREDENTIAL_PATH.search("/" + canonical_text.lstrip("~/"))
                    or (not cwd_only and _is_home_npm_credential_path(canonical_text, base))
                ):
                    return "CREDENTIALS"
                if (
                    not allow_pytest_node_id
                    and not candidate.startswith("-")
                    and ("=" not in candidate or (raw_is_pytest and "::" in candidate))
                    and _SECRET_WORD.search(canonical.name)
                    and not (
                        canonical.suffix.casefold() in _SOURCE_SUFFIXES
                        and any(_inside(canonical, root) for root in allowed_roots)
                    )
                    and (
                        (not any(char.isspace() for char in candidate) and ("/" in candidate or Path(candidate).suffix))
                        or canonical.is_file()
                    )
                ):
                    secret_name = True
    return "SECRET_NAME" if secret_name else None


def _read_only_command_path_decision(
    tool_input: Any, cwd: Any, extra_roots: Sequence[str] = (), *, resolve_cwd: Any = None,
) -> Optional[str]:
    """Keep sandbox-bypassing read-only shell paths within the workspace."""
    path_base = resolve_cwd if isinstance(resolve_cwd, str) and resolve_cwd else cwd
    initial_bases, initial_uncertain = _initial_command_bases(path_base, cwd)
    cwd_decision = None
    if isinstance(resolve_cwd, str) and resolve_cwd:
        if resolve_cwd.startswith("~") and resolve_cwd != "~" and not resolve_cwd.startswith("~/"):
            cwd_decision = "JEV"
        else:
            expanded_resolve_cwd = Path(os.path.expanduser(resolve_cwd))
            if not expanded_resolve_cwd.is_absolute():
                cwd_decision = "JEV"
            else:
                cwd_decision = _path_decision(resolve_cwd, cwd, extra_roots)
                if cwd_decision == "CREDENTIALS":
                    return cwd_decision
    defer_to_jev = cwd_decision is not None and cwd_decision != "allow"
    command = _command_text(tool_input)
    if any(marker in command for marker in ("$(", "<(", ">(", "`", "$'")):
        defer_to_jev = True
    raw_segments = _command_segments_with_operators(tool_input)
    if (command and not raw_segments) or any(op_after in {"(", "$(", ")"} for _, op_after in raw_segments):
        defer_to_jev = True

    def candidate_decision(candidate: str, active_bases: Sequence[str]) -> Optional[str]:
        bases: list[Any] = list(dict.fromkeys(active_bases))
        if not bases:
            bases.append(None)
        primary_decision: Optional[str] = None
        for index, base in enumerate(bases):
            decision = _path_decision(candidate, cwd, extra_roots, resolve_cwd=base)
            if decision == "CREDENTIALS":
                return decision
            if index == 0:
                primary_decision = decision
        return primary_decision

    for segment, active_bases, _ in _iter_segments_with_bases(tool_input, initial_bases, initial_uncertain):
        if not segment:
            continue
        command_name = str(segment[0]).rsplit("/", 1)[-1].casefold()
        if command_name in {"cd", "pushd", "popd"}:
            defer_to_jev = True
        for token in segment[1:]:
            if any(char in token for char in ("$", "*", "?", "[")):
                defer_to_jev = True
                continue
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
                decision = candidate_decision(candidate, active_bases)
                if decision == "CREDENTIALS":
                    return decision
                if decision != "allow":
                    defer_to_jev = True
                try:
                    contains_parent = ".." in Path(candidate).parts
                except (TypeError, ValueError):
                    contains_parent = True
                if contains_parent:
                    bases = list(dict.fromkeys(active_bases))
                    if not bases:
                        defer_to_jev = True
                        continue
                    for active_base in bases:
                        try:
                            base = Path(os.path.expanduser(active_base)).resolve()
                            target = (Path(os.path.expanduser(active_base)) / candidate).resolve()
                        except (OSError, RuntimeError, TypeError, ValueError):
                            defer_to_jev = True
                            continue
                        if not _inside(target, base):
                            defer_to_jev = True
    return "JEV" if defer_to_jev else None


def _has_unquoted_shell_meta(command: str, chars: str) -> bool:
    quote: Optional[str] = None
    escaped = False
    token_start = True
    for char in command:
        if escaped:
            escaped = False
            token_start = False
            continue
        if char == "\\" and quote != "'":
            escaped = True
            token_start = False
            continue
        if quote:
            if char == quote:
                quote = None
            token_start = False
            continue
        if char in {"'", '"'}:
            quote = char
            token_start = False
        elif char.isspace():
            token_start = True
        elif char == "~" and not token_start:
            return True
        elif char in chars:
            return True
        else:
            token_start = False
    return False


def _trusted_runner_path(
    value: str, cwd: Any, command_cwd: Any, *, kind: str = "workspace",
    extra_roots: Sequence[str] = (),
) -> bool:
    if not value or (value.startswith("~") and value != "~" and not value.startswith("~/")):
        return False
    sensitive_path = re.compile(r"(?i)(?:^|[/\\])(?:\.git-credentials|\.netrc)(?:$|[/\\])")
    if (
        guards._SECRET_PATH_RE.search(" " + value)
        or _CREDENTIAL_PATH.search(value)
        or _is_home_npm_credential_path(value, command_cwd or cwd)
        or _SECRET_WORD.search(value)
        or sensitive_path.search(value)
    ):
        return False
    try:
        path = Path(os.path.expanduser(value))
        if not path.is_absolute():
            base = command_cwd or cwd
            if not isinstance(base, str) or not base:
                return False
            path = Path(os.path.expanduser(base)) / path
        target = path.resolve()
        home = Path(os.path.expanduser("~")).resolve()
        if kind == "cwd" and target == home:
            return False
        tmp_roots = ["/tmp", "/private/tmp"]
        if os.environ.get("TMPDIR"):
            tmp_roots.append(os.environ["TMPDIR"])
        ai_runs_root = home / ".ai-runs"
        ai_runs_root_valid = not ai_runs_root.is_symlink() and ai_runs_root.resolve() == ai_runs_root
        roots = [ai_runs_root] if ai_runs_root_valid else []
        if not _inside(target, home):
            roots.extend(Path(root).resolve() for root in tmp_roots)
        if kind == "prompt":
            roots.extend(Path(root).resolve() for root in extra_roots)
        elif kind == "cwd":
            roots = [home]
            if not _inside(target, home):
                roots.extend(Path(root).resolve() for root in tmp_roots)
        elif kind == "artifact":
            roots.extend(Path(root).resolve() for root in extra_roots)
        return (
            any(_inside(target, root) for root in roots)
            and not (kind == "cwd" and _inside(target, home) and target.relative_to(home).parts
                     and target.relative_to(home).parts[0].startswith("."))
            and not guards._SECRET_PATH_RE.search(" " + str(target))
            and not _CREDENTIAL_PATH.search(str(target))
            and not _is_home_npm_credential_path(str(target), cwd)
            and not _SECRET_WORD.search(str(target))
            and not sensitive_path.search(str(target))
        )
    except (OSError, RuntimeError, TypeError, ValueError):
        return False


def _trusted_runner_options_allowed(
    args: Sequence[str], value_options: set[str], flag_options: set[str],
    validators: Optional[Mapping[str, Callable[[str], bool]]] = None,
    raw_args: Optional[Sequence[str]] = None,
) -> bool:
    if any(str(token).startswith("--_") for token in args):
        return False
    index = 0
    path_options = {"--prompt-file", "--cwd", "--work-dir", "--session-file"}
    while index < len(args):
        token = str(args[index])
        if token.startswith("--_"):
            return False
        if token in flag_options:
            index += 1
            continue
        option, separator, value = token.partition("=")
        if separator and option in value_options:
            if option in path_options and value.startswith("~"):
                return False
            if not value or (validators is not None and option in validators and not validators[option](value)):
                return False
            index += 1
            continue
        if token in value_options:
            index += 1
            if index >= len(args) or not str(args[index]):
                return False
            value = str(args[index])
            if token in path_options and value.startswith("~"):
                raw_value = str(raw_args[index]) if raw_args is not None and index < len(raw_args) else ""
                if not raw_value.startswith("~/"):
                    return False
            if validators is not None and token in validators and not validators[token](value):
                return False
            index += 1
            continue
        return False
    return True


def _trusted_runner_arguments(
    script: str, args: Sequence[str], cwd: Any, command_cwd: Any,
    extra_roots: Sequence[str] = (), artifact_roots: Sequence[str] = (),
    raw_args: Optional[Sequence[str]] = None,
) -> bool:
    help_flags = {"-h", "--help"}
    if script == "codex/scripts/codex-run.py":
        paths = {
            "--prompt-file": lambda value: _trusted_runner_path(value, cwd, command_cwd, kind="prompt", extra_roots=extra_roots),
            "--cwd": lambda value: _trusted_runner_path(value, cwd, command_cwd, kind="cwd"),
            "--work-dir": lambda value: _trusted_runner_path(value, cwd, command_cwd, kind="artifact", extra_roots=artifact_roots),
            "--session-file": lambda value: _trusted_runner_path(value, cwd, command_cwd, kind="artifact", extra_roots=artifact_roots),
        }
        return _trusted_runner_options_allowed(
            args,
            {"--prompt-file", "--prompt", "--cwd", "--model", "--effort", "--sandbox", "--service-tier", "--work-dir", "--run-id", "--session-file"},
            help_flags,
            paths,
            raw_args,
        )
    if script == "agy/scripts/agy-run.py":
        paths = {
            "--prompt-file": lambda value: _trusted_runner_path(value, cwd, command_cwd, kind="prompt", extra_roots=extra_roots),
            "--cwd": lambda value: _trusted_runner_path(value, cwd, command_cwd, kind="cwd"),
            "--work-dir": lambda value: _trusted_runner_path(value, cwd, command_cwd, kind="artifact", extra_roots=artifact_roots),
            "--session-file": lambda value: _trusted_runner_path(value, cwd, command_cwd, kind="artifact", extra_roots=artifact_roots),
        }
        return _trusted_runner_options_allowed(
            args,
            {"--prompt-file", "--prompt", "--cwd", "--provider", "--model", "--mode", "--effort", "--work-dir", "--run-id", "--session-file"},
            help_flags,
            paths,
            raw_args,
        )
    if script == "delegation/scripts/quota-status.py":
        if not args or args[0] in help_flags:
            return len(args) == 1
        subcommand_options = {
            "check": ({"--providers", "--timeout"}, {"--pretty", "--quiet"}),
            "record-exhausted": (
                {"--provider", "--resets-at", "--message", "--ttl-minutes", "--reason"},
                {"--pretty", "--quiet"},
            ),
            "clear": ({"--provider"}, {"--all", "--pretty", "--quiet"}),
        }
        if args[0] not in subcommand_options:
            return False
        values, flags = subcommand_options[args[0]]
        return _trusted_runner_options_allowed(
            args[1:], values, flags | help_flags,
            raw_args=raw_args[1:] if raw_args is not None else None,
        )
    if script == "pir2/scripts/reserve-run-dir.sh":
        if any(token in help_flags for token in args):
            return len(args) == 1
        return _trusted_runner_options_allowed(
            args,
            {"--cwd", "--slug"},
            set(),
            {
                "--cwd": lambda value: _trusted_runner_path(value, cwd, command_cwd, kind="cwd"),
                "--slug": lambda value: bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", value)) and ".." not in value,
            },
            raw_args,
        )
    return False


def _trusted_skill_runner(
    command: str, tokens: Sequence[str], cwd: Any, command_cwd: Any,
    extra_roots: Sequence[str] = (), artifact_roots: Sequence[str] = (),
) -> bool:
    if command_cwd is None and isinstance(cwd, str) and cwd and not Path(os.path.expanduser(cwd)).is_absolute():
        return False
    if command_cwd is not None and (
        not isinstance(command_cwd, str)
        or not command_cwd
        or (
            command_cwd.startswith("~")
            and command_cwd != "~"
            and not command_cwd.startswith("~/")
        )
        or not Path(os.path.expanduser(command_cwd)).is_absolute()
    ):
        return False
    if (
        re.match(r"^\s*[A-Za-z_][A-Za-z0-9_]*=", command)
        or "\n" in command or "\r" in command
        or _has_unquoted_shell_meta(command, ";&|<>()[]{}*?!#")
        or "$" in command or "`" in command
        or len(tokens) < 2
    ):
        return False
    interpreter = str(tokens[0])
    absolute_interpreters = {
        "/usr/bin/python3": "python3", "/usr/bin/python": "python",
        "/usr/local/bin/python3": "python3", "/opt/homebrew/bin/python3": "python3",
        "/bin/sh": "sh", "/bin/bash": "bash", "/usr/bin/bash": "bash",
    }
    executable = absolute_interpreters.get(interpreter, interpreter)
    if executable not in {"python", "python3", "sh", "bash"}:
        return False
    if interpreter.startswith("/") and interpreter not in absolute_interpreters:
        return False
    script = str(tokens[1])
    if script.startswith("-") or not (script.startswith("/") or script.startswith("~/")):
        return False
    try:
        raw_lexer = shlex.shlex(command, posix=False)
        raw_lexer.whitespace_split = True
        raw_lexer.commenters = ""
        raw_tokens = list(raw_lexer)
        if len(raw_tokens) < 2:
            return False
        if len(raw_tokens) != len(tokens):
            return False
        raw_script = raw_tokens[1]
        if script.startswith("~/"):
            if not raw_script.startswith("~/"):
                return False
        else:
            if len(raw_script) >= 2 and raw_script[0] == raw_script[-1] and raw_script[0] in {"'", '"'}:
                raw_script = raw_script[1:-1]
            if not raw_script.startswith("/"):
                return False
        if "\\" in raw_script or "$" in raw_script:
            return False
        home = Path(os.path.expanduser("~")).resolve()
        target = Path(os.path.expanduser(script)).resolve()
        candidates = {
            "codex/scripts/codex-run.py": {"python", "python3"},
            "agy/scripts/agy-run.py": {"python", "python3"},
            "delegation/scripts/quota-status.py": {"python", "python3"},
            "pir2/scripts/reserve-run-dir.sh": {"sh", "bash"},
        }
        roots = (home / ".agents/skills", home / "dotfiles/.agents/skills", home / ".gemini/config/skills")
        for relative, interpreters in candidates.items():
            if executable in interpreters and any(target == (root / relative).resolve() for root in roots):
                return _trusted_runner_arguments(
                    relative, tokens[2:], cwd, command_cwd, extra_roots, artifact_roots,
                    raw_args=raw_tokens[2:],
                )
    except (OSError, RuntimeError, TypeError, ValueError):
        return False
    return False


def _safe_bypass_path(value: str, cwd: str, command_cwd: Optional[str], home: Path, workspace_roots: Sequence[Path]) -> bool:
    if not value or (value.startswith("~") and not value.startswith("~/")):
        return False
    if guards._SECRET_PATH_RE.search(" " + value):
        return False
    try:
        path = Path(os.path.expanduser(value))
        if not path.is_absolute():
            path = Path(os.path.expanduser(command_cwd or cwd)) / path
        resolved = path.resolve()
    except (OSError, RuntimeError, ValueError):
        return False
    return (
        _inside(resolved, home)
        and any(_inside(resolved, root) for root in workspace_roots)
        and not guards._SECRET_PATH_RE.search(" " + str(resolved))
        and not _CREDENTIAL_PATH.search(str(resolved))
        and not _is_home_npm_credential_path(value, command_cwd or cwd)
        and not _is_home_npm_credential_path(str(resolved), command_cwd or cwd)
    )


def _safe_name(value: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9_.,:+-]+", value)) and ".." not in value and "/" not in value


def _safe_cargo_name(value: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z0-9_.,-]+", value)) and ".." not in value


def _is_safe_antigravity_bypass_test(
    command: str, segments: Sequence[Sequence[str]], cwd: Any, command_cwd: Any,
    extra_roots: Sequence[str] = (),
) -> bool:
    if (
        re.match(r"^\s*[A-Za-z_][A-Za-z0-9_]*=", command)
        or "\n" in command or "\r" in command
        or _has_unquoted_shell_meta(command, ";&|<>()[]{}*?!#")
        or "$" in command or "`" in command
        or len(segments) != 1
    ):
        return False
    tokens = [str(token) for token in segments[0]]
    if not tokens or "/" in tokens[0] or "\\" in tokens[0]:
        return False
    try:
        raw_lexer = shlex.shlex(command, posix=False)
        raw_lexer.whitespace_split = True
        raw_lexer.commenters = ""
        raw_tokens = list(raw_lexer)
    except ValueError:
        return False
    if len(raw_tokens) != len(tokens):
        return False
    for raw, parsed in zip(raw_tokens[1:], tokens[1:]):
        if parsed.startswith("~") and not raw.startswith("~/"):
            return False
        if "=" in parsed and parsed.split("=", 1)[1].startswith("~"):
            return False
    try:
        home = Path(os.path.expanduser("~")).resolve()
    except (OSError, RuntimeError, ValueError):
        return False
    raw_workspace_roots = [r for r in (cwd, *extra_roots) if isinstance(r, str) and r]
    if not raw_workspace_roots:
        return False
    workspace_roots: list[Path] = []
    for root in raw_workspace_roots:
        if root.startswith("~") and root != "~" and not root.startswith("~/"):
            return False
        try:
            expanded_root = Path(os.path.expanduser(root))
            if not expanded_root.is_absolute():
                return False
            resolved_root = expanded_root.resolve()
            if (
                not _inside(resolved_root, home)
                or _inside(home, resolved_root)
                or guards._SECRET_PATH_RE.search(" " + str(resolved_root))
                or _CREDENTIAL_PATH.search(str(resolved_root))
            ):
                return False
        except (OSError, RuntimeError, ValueError):
            return False
        workspace_roots.append(resolved_root)
    resolved_command_cwd = None
    if command_cwd is not None:
        if not isinstance(command_cwd, str) or not command_cwd or (command_cwd.startswith("~") and not command_cwd.startswith("~/")):
            return False
        try:
            command_path = Path(os.path.expanduser(command_cwd))
            if not command_path.is_absolute():
                return False
            resolved_command_cwd = command_path.resolve()
        except (OSError, RuntimeError, ValueError):
            return False
        if (
            not _inside(resolved_command_cwd, home) or _inside(home, resolved_command_cwd)
            or guards._SECRET_PATH_RE.search(" " + str(resolved_command_cwd))
            or _CREDENTIAL_PATH.search(str(resolved_command_cwd))
            or not any(_inside(resolved_command_cwd, root) for root in workspace_roots)
        ):
            return False
    base_cwd = command_cwd or cwd

    def safe_path(value: str) -> bool:
        return isinstance(base_cwd, str) and _safe_bypass_path(value, cwd, command_cwd, home, workspace_roots)

    def parse_values(
        args: Sequence[str], flag_values: set[str], path_flags: set[str], no_value: set[str], *,
        equals: bool = False, patterns: Sequence[str] = (), node_ids: bool = False,
    ) -> bool:
        if any(str(arg).startswith("@") for arg in args):
            return False
        index = 0
        while index < len(args):
            token = args[index]
            if token in no_value:
                index += 1
                continue
            matched = next((flag for flag in flag_values if token == flag or (equals and token.startswith(flag + "="))), None)
            if matched is not None:
                if "=" in token:
                    value = token.split("=", 1)[1]
                else:
                    index += 1
                    if index >= len(args):
                        return False
                    value = args[index]
                if matched in path_flags:
                    if not safe_path(value):
                        return False
                elif matched in patterns:
                    if "/" in value or (matched in {"-p", "--pattern"} and ".." in value):
                        return False
                elif not _safe_name(value):
                    return False
                index += 1
                continue
            if token.startswith("-"):
                return False
            if node_ids and "::" in token:
                token = token.split("::", 1)[0]
            if not safe_path(token):
                return False
            index += 1
        return True

    name = tokens[0]
    if name in {"python", "python3"}:
        if len(tokens) < 3 or tokens[1] != "-m" or tokens[2] not in {"unittest", "pytest"}:
            return False
        args = tokens[3:]
        if tokens[2] == "unittest":
            no_value = {"-v", "-q", "-f", "-b", "-c", "--verbose", "--quiet", "--failfast", "--buffer", "--catch"}
            flags = {"-s", "-t", "-p", "--start-directory", "--top-level-directory", "--pattern"}
            paths = {"-s", "-t", "--start-directory", "--top-level-directory"}
            if args and args[0] == "discover":
                args = args[1:]
            return parse_values(args, flags, paths, no_value, equals=True, patterns={"-p", "--pattern"})
        no_value = {"-q", "-v", "-vv", "-x", "-s", "--quiet", "--verbose", "--exitfirst", "--capture=no"}
        return parse_values(tokens[3:], {"-k", "-m", "--tb", "--maxfail"}, set(), no_value, equals=True, patterns={"-k", "-m", "--tb", "--maxfail"}, node_ids=True)
    if name == "pytest":
        no_value = {"-q", "-v", "-vv", "-x", "-s", "--quiet", "--verbose", "--exitfirst", "--capture=no"}
        return parse_values(tokens[1:], {"-k", "-m", "--tb", "--maxfail"}, set(), no_value, equals=True, patterns={"-k", "-m", "--tb", "--maxfail"}, node_ids=True)
    if name == "cargo":
        if len(tokens) < 2 or tokens[1] not in {"test", "check", "clippy"}:
            return False
        no_value = {
            "--lib", "--bins", "--tests", "--benches", "--examples", "--all-targets", "--all-features",
            "--no-default-features", "--workspace", "--release", "-q", "--quiet", "-v", "--verbose",
            "--no-run", "--nocapture", "--",
        }
        values = {"-p", "--package", "--bin", "--test", "--example", "--features", "--manifest-path"}
        args = tokens[2:]
        index = 0
        while index < len(args):
            token = args[index]
            if token in no_value:
                index += 1
                continue
            matched = next((flag for flag in values if token == flag or (flag.startswith("--") and token.startswith(flag + "="))), None)
            if matched:
                if "=" in token:
                    value = token.split("=", 1)[1]
                else:
                    index += 1
                    if index >= len(args):
                        return False
                    value = args[index]
                if matched == "--manifest-path":
                    if not safe_path(value):
                        return False
                elif not _safe_cargo_name(value):
                    return False
            elif token.startswith("-"):
                return False
            elif "/" in token or ".." in token:
                return False
            index += 1
        return True
    if name in {"npm", "pnpm", "yarn", "bun"}:
        tail = tokens[1:]
        if tail and tail[0] == "test":
            tail = tail[1:]
        elif len(tail) >= 2 and tail[:2] == ["run", "test"]:
            tail = tail[2:]
        else:
            return False
        return all(token in {"-s", "--silent"} for token in tail)
    if name == "go":
        if len(tokens) < 2 or tokens[1] != "test":
            return False
        no_value = {"-v", "-race", "-short", "-json"}
        values = {"-run", "-count", "-timeout"}
        args = tokens[2:]
        index = 0
        while index < len(args):
            token = args[index]
            if token in no_value:
                index += 1
                continue
            matched = next((flag for flag in values if token == flag or token.startswith(flag + "=")), None)
            if matched:
                if "=" in token:
                    value = token.split("=", 1)[1]
                else:
                    index += 1
                    value = args[index] if index < len(args) else ""
                if not value or not _safe_name(value):
                    return False
            elif token.startswith("-"):
                return False
            elif not safe_path(token):
                return False
            index += 1
        return True
    return False


def _risky_input(tool_input: Any) -> Optional[str]:
    texts: list[str] = []
    if isinstance(tool_input, str):
        texts.append(tool_input)
    else:
        texts.append(json.dumps(tool_input, ensure_ascii=False, sort_keys=True, default=str))

        def collect_strings(value: Any) -> None:
            if isinstance(value, str):
                texts.append(value)
            elif isinstance(value, Mapping):
                for nested in value.values():
                    collect_strings(nested)
            elif isinstance(value, (list, tuple)):
                for nested in value:
                    collect_strings(nested)

        collect_strings(tool_input)
    for text in texts:
        for pattern, code in _RISKY_COMMAND:
            if pattern.search(text):
                return code
    return None


def _http_write_method_decision(value: Any) -> Optional[str]:
    """Classify HTTP method fields inside MCP arguments; ``JEV`` defers unknown methods."""
    unknown_method = False
    if isinstance(value, Mapping):
        for key, nested in value.items():
            normalized = str(key).casefold().replace("-", "_")
            if normalized in {"method", "http_method", "httpmethod"} and isinstance(nested, str):
                method = nested.strip().casefold()
                if method in {"post", "put", "patch", "delete"}:
                    return "OUTWARD_FACING"
                if method not in {"get", "head", "options"}:
                    unknown_method = True
            decision = _http_write_method_decision(nested)
            if decision == "OUTWARD_FACING":
                return decision
            unknown_method = unknown_method or decision == "JEV"
    elif isinstance(value, (list, tuple)):
        for nested in value:
            decision = _http_write_method_decision(nested)
            if decision == "OUTWARD_FACING":
                return decision
            unknown_method = unknown_method or decision == "JEV"
    return "JEV" if unknown_method else None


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


def _fixed_decision(tool_name: str, tool_input: Any, payload: Mapping[str, Any], *, bypass_sandbox: bool = False) -> Optional[str]:
    """Return ``"allow"``, a deny code, or ``None`` when Jev should decide."""
    extra_roots = _allowed_roots(payload)
    delegated = payload.get("_delegated_antigravity") is True
    ai_runs_root: Optional[Path] = None
    ai_runs_root_valid = False
    if tool_name in _EDIT_TOOLS and not delegated and payload.get("_hook_runtime") == "antigravity":
        home_root = Path.home().resolve()
        ai_runs_root = home_root / ".ai-runs"
        try:
            ai_runs_root_valid = not ai_runs_root.is_symlink() and ai_runs_root.resolve() == ai_runs_root
        except (OSError, RuntimeError, ValueError):
            ai_runs_root_valid = False
        if ai_runs_root_valid:
            extra_roots = [*extra_roots, str(ai_runs_root)]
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
        if decision != "allow" or ai_runs_root is None:
            return decision
        raw_target = _edit_path(tool_input)
        try:
            lexical_target = Path(os.path.expanduser(raw_target))
            if not lexical_target.is_absolute():
                lexical_target = Path(os.path.expanduser(payload["cwd"])) / lexical_target
            resolved_target = lexical_target.resolve()
            if ai_runs_root_valid:
                escaped = _inside(lexical_target.absolute(), ai_runs_root) and not _inside(resolved_target, ai_runs_root)
            else:
                escaped = _inside(lexical_target.absolute(), ai_runs_root) or _inside(
                    resolved_target, ai_runs_root.resolve(),
                )
            return None if escaped else decision
        except (KeyError, OSError, RuntimeError, TypeError, ValueError):
            return None
    if tool_name == "apply_patch":
        decision = _patch_decision(tool_input, payload.get("cwd"), extra_roots)
        return None if decision == "JEV" else decision
    runtime = payload.get("_hook_runtime")
    antigravity_local = runtime == "antigravity" and not delegated
    if tool_name == "Bash" or tool_name == "Monitor":
        command = _command_text(tool_input)
        if not command.strip():
            return "EMPTY_COMMAND"
        command_secret = _command_references_secret(
            tool_input,
            payload.get("cwd"),
            extra_roots,
            resolve_cwd=payload.get("_command_cwd"),
            allow_pytest_node_id=antigravity_local,
        )
        if _has_credential_pattern(command) or command_secret == "CREDENTIALS":
            return "CREDENTIALS"
        if command_secret == "SECRET_NAME":
            return "SECRET_NAME"
        for pattern, code in _RISKY_COMMAND:
            if pattern.search(command):
                return code
        segments = guards._command_segments(tool_input)
        safe_shell = (
            len(segments) == 1
            and not guards._has_redirection(tool_input)
            and not any(marker in command for marker in ("$", "`"))
        )
        if antigravity_local and safe_shell and _trusted_skill_runner(
            command, segments[0], payload.get("cwd"), payload.get("_command_cwd"),
            extra_roots,
            [payload["artifactDirectoryPath"]] if isinstance(payload.get("artifactDirectoryPath"), str) else (),
        ):
            return "allow"
        if antigravity_local and segments and segments[0]:
            first = str(segments[0][0]).rsplit("/", 1)[-1]
            known_runner = first in {"python", "python3", "sh", "bash"} and len(segments[0]) > 1 and any(
                str(segments[0][1]).endswith(suffix)
                for suffix in (
                    "codex/scripts/codex-run.py", "agy/scripts/agy-run.py",
                    "delegation/scripts/quota-status.py", "pir2/scripts/reserve-run-dir.sh",
                )
            )
            pytest_command = first == "pytest" or (
                first in {"python", "python3"} and len(segments[0]) > 2
                and segments[0][1:3] == ["-m", "pytest"]
            )
            bypass_workspace_cwd = None if payload.get("_cwd_from_command") else payload.get("cwd")
            bypass_workspace_roots = _workspace_roots(payload)
            if known_runner or (bypass_sandbox and pytest_command and not _is_safe_antigravity_bypass_test(
                command, segments, bypass_workspace_cwd, payload.get("_command_cwd"), bypass_workspace_roots,
            )):
                return None
        if guards._is_read_only_command(tool_input):
            path_decision = None
            if bypass_sandbox:
                path_decision = _read_only_command_path_decision(
                    tool_input,
                    payload.get("cwd"),
                    extra_roots,
                    resolve_cwd=payload.get("_command_cwd"),
                )
            if path_decision == "JEV":
                return None
            if path_decision:
                return path_decision
            return "allow"
        has_redirection = guards._has_redirection(tool_input)
        if (
            not bypass_sandbox
            and segments
            and all(guards._is_test_invocation(tokens) for tokens in segments)
            and not any(marker in command for marker in ("$(", "`"))
            and not has_redirection
        ):
            return "allow"
        bypass_workspace_cwd = None if payload.get("_cwd_from_command") else payload.get("cwd")
        bypass_workspace_roots = _workspace_roots(payload)
        if bypass_sandbox and antigravity_local and _is_safe_antigravity_bypass_test(
            command, segments, bypass_workspace_cwd, payload.get("_command_cwd"), bypass_workspace_roots,
        ):
            return "allow"
        if bypass_sandbox:
            return None
        return None
    if tool_name.startswith("mcp__"):
        raw_action = payload.get("_mcp_action")
        parts = tool_name.split("__", 2)
        full_action = (
            raw_action
            if isinstance(raw_action, str) and raw_action
            else (parts[2] if len(parts) == 3 else tool_name.rsplit("__", 1)[-1])
        )
        leaf_action = tool_name.rsplit("__", 1)[-1]
        serialized = guards._raw_input_text(tool_input)
        if _CREDENTIAL_PATH.search(tool_name):
            return "CREDENTIALS"
        if (
            _command_references_secret(tool_input, payload.get("cwd"), extra_roots) == "CREDENTIALS"
            or _read_path_decision(tool_input, payload.get("cwd"), extra_roots) == "CREDENTIALS"
            or _input_references_credential(tool_input, payload.get("cwd"))
            or _has_credential_pattern(serialized)
        ):
            return "CREDENTIALS"
        if delegated:
            return None
        if _SECRET_WORD.search(full_action) or _MCP_SECRET_WORD.search(full_action):
            return "SECRET_NAME"
        if _command_references_secret(tool_input, payload.get("cwd"), extra_roots) == "SECRET_NAME":
            return "SECRET_NAME"
        risky = _risky_input(tool_input)
        if risky:
            return risky
        full_action_tokens = _action_tokens(full_action)
        if set(full_action_tokens) & _OUTWARD_MCP_WORDS or _OUTWARD_MCP_SUBSTR.search(full_action):
            return "OUTWARD_FACING"
        if full_action.casefold() == "query" or leaf_action.casefold() == "query":
            return None
        if isinstance(tool_input, str):
            return None
        leaf_action_tokens = _action_tokens(leaf_action)
        antigravity_read = runtime == "antigravity" and (
            leaf_action.casefold() in _ANTIGRAVITY_READ_MCP_SUFFIXES
            or any(leaf_action.casefold().endswith("_" + suffix) for suffix in _ANTIGRAVITY_READ_MCP_SUFFIXES)
        )
        if antigravity_read or set(leaf_action_tokens) & _READ_MCP_WORDS:
            methods = _http_write_method_decision(tool_input)
            if methods == "OUTWARD_FACING":
                return methods
            if methods == "JEV":
                return None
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
    effective_request_context = (
        dict(request_context) if request_context is not None
        else guards._request_context(payload, cfg, runtime)
    )
    if delegated:
        transcript = effective_request_context.get("transcript")
        if isinstance(transcript, Mapping) and "recent_assistant_context" in transcript:
            clean_transcript = dict(transcript)
            clean_transcript.pop("recent_assistant_context", None)
            effective_request_context["transcript"] = clean_transcript
    state = {
        "_note": guards._DATA_NOTE,
        "runtime": runtime,
        "proposed_tool": tool_name,
        "mcp_server": guards._safe_text(payload.get("mcp_server") or "", 100),
        "proposed_input": guards._safe_json(tool_input, 2_000),
        "cwd": guards._safe_text(jev_cwd or payload.get("cwd") or "", 300),
        "permission_mode": guards._safe_text(payload.get("permission_mode") or "", 40),
        "request_context": effective_request_context,
    }
    if fixed_risk_code:
        state["fixed_risk_code"] = fixed_risk_code
    question = ANTIGRAVITY_PERMISSION_QUESTION if runtime == "antigravity" and not delegated else PERMISSION_QUESTION
    questions = {"permission": question}
    event = "PreToolUse" if runtime == "antigravity" else EVENT
    evaluation = evaluate(POLICY_ID, state, questions, cfg=cfg, environ=environ, runtime=runtime, event=event, payload=payload, key_prechecked=True)
    if getattr(evaluation, "status", None) != "ok":
        return "JEV_UNAVAILABLE"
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
    return "JEV_LOW_CONFIDENCE"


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
            tool_input = tool_input.get("Arguments") if "Arguments" in tool_input else tool_input.get("arguments", tool_input)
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


def _wrapped_git_write(tokens: Sequence[str]) -> bool:
    if not tokens:
        return False
    executable = str(tokens[0]).rsplit("/", 1)[-1].casefold()
    if executable == "git":
        index = 1
        while index < len(tokens):
            token = str(tokens[index])
            if token == "--":
                break
            if token == "-c" or token == "--config-env":
                if index + 1 >= len(tokens):
                    return True
                config = str(tokens[index + 1])
                if "alias." in config.casefold():
                    return True
                index += 2
                continue
            if token.startswith("-c") and len(token) > 2:
                if "alias." in token[2:].casefold():
                    return True
                index += 1
                continue
            if token.startswith("--config-env="):
                if "alias." in token.partition("=")[2].casefold():
                    return True
                index += 1
                continue
            if token in _GIT_GLOBAL_VALUE_OPTIONS:
                index += 2
                continue
            if token.startswith(("-C", "--git-dir=", "--work-tree=", "--namespace=")):
                index += 1
                continue
            if token.startswith("-"):
                index += 1
                continue
            break
        return _git_subcommand(tokens) in {"commit", "push"}
    if executable in {"command", "exec", "builtin"}:
        return _wrapped_git_write(tokens[1:])
    if executable in {"nohup", "setsid", "time", "watch"}:
        index = 1
        if executable == "time" and index < len(tokens) and tokens[index] == "-p":
            index += 1
        return _wrapped_git_write(tokens[index:])
    if executable == "busybox" and len(tokens) > 1:
        return _wrapped_git_write(tokens[1:])
    if executable == "eval":
        return any(
            _wrapped_git_write(part)
            for part in guards._command_segments(" ".join(str(token) for token in tokens[1:]))
        )
    if executable == "env":
        remaining = [str(token) for token in tokens[1:]]
        index = 0
        split_expansions = 0
        while index < len(remaining):
            token = remaining[index]
            if token in {"-i", "-0", "--ignore-environment", "--null"}:
                index += 1
            elif token in {"-u", "--unset", "-C", "--chdir"}:
                if index + 1 >= len(remaining):
                    return True
                index += 2
            elif token in {"-S", "--split-string"}:
                if index + 1 >= len(remaining):
                    return True
                split_string = remaining[index + 1]
                consumed = 2
                if "$" in split_string or _has_unquoted_shell_meta(split_string, ";&|<>"):
                    return True
                try:
                    split_tokens = shlex.split(split_string)
                except ValueError:
                    return True
                split_expansions += 1
                if split_expansions > 8:
                    return True
                remaining[index:index + consumed] = split_tokens
            elif token.startswith("--unset=") or (token.startswith("-u") and len(token) > 2):
                index += 1
            elif token.startswith("--chdir=") or (token.startswith("-C") and len(token) > 2):
                index += 1
            elif token.startswith("--split-string=") or (token.startswith("-S") and len(token) > 2):
                split_string = token.partition("=")[2] if token.startswith("--") else token[2:]
                if "$" in split_string or _has_unquoted_shell_meta(split_string, ";&|<>"):
                    return True
                try:
                    split_tokens = shlex.split(split_string)
                except ValueError:
                    return True
                split_expansions += 1
                if split_expansions > 8:
                    return True
                remaining[index:index + 1] = split_tokens
            elif token == "--":
                index += 1
                break
            elif re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", token):
                index += 1
            elif token.startswith("-"):
                return True
            else:
                break
        return _wrapped_git_write(remaining[index:])
    if executable == "nice":
        index = 1
        while index < len(tokens) and str(tokens[index]).startswith("-"):
            if tokens[index] in {"-n", "--adjustment"}:
                index += 2
            else:
                index += 1
        return _wrapped_git_write(tokens[index:])
    if executable == "timeout":
        index = 1
        while index < len(tokens) and str(tokens[index]).startswith("-"):
            if tokens[index] in {"-k", "--kill-after", "-s", "--signal"}:
                index += 2
            else:
                index += 1
        return _wrapped_git_write(tokens[index + 1:]) if index + 1 < len(tokens) else False
    if executable == "xargs":
        return any(
            str(tokens[index]).rsplit("/", 1)[-1].casefold() == "git"
            and _wrapped_git_write(tokens[index:])
            for index in range(1, len(tokens))
        )
    if executable in {"sh", "bash", "zsh", "dash", "ksh", "ash"}:
        for index, token in enumerate(tokens[1:], 1):
            if token in {"-c", "--command"} or (token.startswith("-") and not token.startswith("--") and "c" in token[1:]):
                if index + 1 >= len(tokens):
                    return False
                return any(_wrapped_git_write(part) for part in guards._command_segments(str(tokens[index + 1])))
    if executable == "stdbuf":
        index = 1
        while index < len(tokens):
            token = str(tokens[index])
            if token in {"-i", "-o", "-e", "--input", "--output", "--error"}:
                if index + 1 >= len(tokens):
                    return True
                index += 2
            elif any(token.startswith(option + "=") for option in ("--input", "--output", "--error")):
                index += 1
            elif len(token) > 2 and token.startswith("-") and token[1] in {"i", "o", "e"} and token[2] not in "-":
                index += 1
            elif token.startswith("-"):
                return True
            else:
                break
        return _wrapped_git_write(tokens[index:])
    return False


def _delegated_antigravity_decision(tool_name: str, tool_input: Any) -> str:
    """Return local permission verdict for runner-delegated Antigravity calls."""
    if tool_name == "Bash":
        for tokens in guards._command_segments(tool_input):
            if _wrapped_git_write(tokens):
                return "GIT_COMMIT_OR_PUSH"
            if (
                tokens
                and str(tokens[0]).rsplit("/", 1)[-1].casefold() == "command"
                and (len(tokens) < 2 or tokens[1] not in {"-v", "-V"})
            ):
                return "DELEGATED_TOOL_DENIED"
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
            if isinstance(tool_name, str) and tool_name.startswith("mcp__"):
                raw_action = None
                if runtime == "antigravity":
                    call = payload.get("toolCall")
                    raw_input = call.get("args") if isinstance(call, Mapping) else None
                    if isinstance(call, Mapping) and call.get("name") == "call_mcp_tool" and isinstance(raw_input, Mapping):
                        raw_action = raw_input.get("ToolName") or raw_input.get("tool_name") or raw_input.get("name")
                elif runtime == "cursor":
                    raw_name = payload.get("tool_name")
                    raw_input = payload.get("tool_input")
                    if isinstance(raw_input, str):
                        try:
                            raw_input = json.loads(raw_input)
                        except (TypeError, ValueError):
                            raw_input = None
                    if raw_name == "MCP" and isinstance(raw_input, Mapping):
                        raw_action = raw_input.get("tool_name") or raw_input.get("name")
                    elif isinstance(raw_name, str) and raw_name.startswith("MCP:"):
                        raw_action = raw_name.split(":", 1)[1]
                        if raw_name == "MCP:" and isinstance(raw_input, Mapping):
                            raw_action = raw_input.get("tool_name") or raw_input.get("name") or raw_action
                payload = dict(payload, _mcp_action=raw_action if isinstance(raw_action, str) and raw_action else None)
            payload = dict(payload, _cwd_from_command=False)
            bypass_sandbox = False
            command_cwd = None
            explicit_cwd = payload.get("cwd")
            if runtime == "antigravity":
                if isinstance(tool_input, Mapping) and tool_name == "Bash":
                    bypass_sandbox = tool_input.get("BypassSandbox") is True
                    command_cwd = tool_input.get("Cwd") if "Cwd" in tool_input else tool_input.get("cwd")
                    if isinstance(command_cwd, str) and (command_cwd == "~" or command_cwd.startswith("~/")):
                        command_cwd = os.path.expanduser(command_cwd)
                if (
                    isinstance(command_cwd, str)
                    and command_cwd
                    and not command_cwd.startswith("~")
                    and not Path(command_cwd).is_absolute()
                    and isinstance(explicit_cwd, str)
                    and explicit_cwd
                    and not (
                        explicit_cwd.startswith("~")
                        and explicit_cwd != "~"
                        and not explicit_cwd.startswith("~/")
                    )
                    and Path(os.path.expanduser(explicit_cwd)).is_absolute()
                ):
                    command_cwd = str(Path(os.path.expanduser(explicit_cwd)) / command_cwd)
                if not payload.get("cwd") and isinstance(payload.get("workspacePaths"), list):
                    workspace_paths = payload.get("workspacePaths")
                    roots = _allowed_roots({"workspacePaths": workspace_paths})
                    if len(roots) == 1:
                        payload = dict(payload, cwd=roots[0])
                if (
                    not payload.get("cwd")
                    and "workspacePaths" not in payload
                    and isinstance(command_cwd, str)
                    and command_cwd
                    and Path(command_cwd).is_absolute()
                ):
                    payload = dict(payload, cwd=command_cwd, _cwd_from_command=True)
            if not tool_name:
                verdict = "NO_TOOL_NAME"
            else:
                verdict, source = _evaluate_call(
                    tool_name, tool_input, payload, cfg, environ,
                    evaluate or guards._evaluate_questions, runtime, bypass_sandbox,
                    jev_cwd=command_cwd if isinstance(command_cwd, str) and payload.get("cwd") != command_cwd else None,
                    command_cwd=command_cwd,
                )
    except Exception as exc:  # every failure still answers the prompt
        verdict, source = "HOOK_ERROR", f"error:{type(exc).__name__}"
    behavior = "allow" if verdict in {"allow", "allow_user_directed"} else "deny"
    delegated_secret_name = (
        runtime == "antigravity"
        and verdict == "SECRET_NAME"
        and (os.environ if environ is None else environ).get("AGY_DELEGATED_BY_RUNNER") == "1"
    )
    return _finish(
        _decision(behavior, verdict, runtime, hard_deny=delegated_secret_name), f"{source}:{verdict}", tool_name,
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
    command_cwd: Optional[str] = None,
) -> tuple[str, str]:
    env = os.environ if environ is None else environ
    delegated = runtime == "antigravity" and env.get("AGY_DELEGATED_BY_RUNNER") == "1"
    fixed_payload = dict(payload, _hook_runtime=runtime, _delegated_antigravity=delegated, _command_cwd=command_cwd)
    verdict = _fixed_decision(tool_name, tool_input, fixed_payload, bypass_sandbox=bypass_sandbox)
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
            action = output["hookSpecificOutput"]["decision"]["behavior"]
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
