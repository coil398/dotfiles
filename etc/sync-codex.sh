#!/usr/bin/env bash
# Sync Codex config from dotfiles SSOT to Codex-native dotfiles targets.
#
# SSOT:
#   - $DOT_DIR/mcp-servers.json          (MCP servers)
#   - $DOT_DIR/.agents/global-instructions.md (shared global instructions)
#   - $DOT_DIR/.codex/codex-native-supplement.md (Codex-native global supplement)
#   - $DOT_DIR/.agents/skills/*          (shared skill definitions)
#   - $DOT_DIR/.claude/user-feedback-protocol.md (referenced instructions)
#   - $DOT_DIR/.claude/dev-server.md           (referenced instructions)
#
# Generated (AUTO-GENERATED, do not hand-edit):
#   - $DOT_DIR/.codex/generated/config.toml
#   - $DOT_DIR/.codex/AGENTS.md           (common instructions + Codex-native supplement)
#   - $DOT_DIR/.codex/user-feedback-protocol.md
#   - $DOT_DIR/.codex/dev-server.md
#
# Codex reads the shared skills in .agents/skills directly.  Shared skills
# listed in CODEX_EXCLUDED_SHARED_SKILLS are disabled in the generated config.
#
# Re-running is idempotent.

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"

MCP_SRC="${DOT_DIR}/mcp-servers.json"
GLOBAL_INSTRUCTIONS_SRC="${DOT_DIR}/.agents/global-instructions.md"
CLAUDE_DIR="${DOT_DIR}/.claude"
CODEX_DIR="${DOT_DIR}/.codex"
CODEX_NATIVE_SUPPLEMENT_SRC="${CODEX_DIR}/codex-native-supplement.md"
CODEX_BASE_CONFIG="${CODEX_DIR}/config.base.toml"
CODEX_GENERATED_DIR="${CODEX_DIR}/generated"
CODEX_CONFIG="${CODEX_GENERATED_DIR}/config.toml"
CODEX_LEGACY_CONFIG="${CODEX_DIR}/config.toml"
CODEX_CONFIG_PRESERVE="$CODEX_CONFIG"
SHARED_SKILLS_DIR="${DOT_DIR}/.agents/skills"

log()  { echo "[sync-codex] $*" >&2; }
warn() { echo "[sync-codex] warn: $*" >&2; }

if ! command -v jq >/dev/null 2>&1; then
  warn "required dependency missing: jq"
  exit 1
fi

# Windows-native jq emits CRLF line terminators, which leak \r into generated
# TOML keys/values (e.g. [mcp_servers."codex\r"]) and break key matching.
# Wrap jq to strip CR from its output so generation is byte-clean on any OS.
# Defined AFTER the availability check above so `command -v jq` still tests the
# real binary, not this function.
jq() { command jq "$@" | tr -d '\r'; }

if [ ! -f "$MCP_SRC" ]; then warn "required SSOT missing: $MCP_SRC"; exit 1; fi
if [ ! -f "$GLOBAL_INSTRUCTIONS_SRC" ]; then warn "required SSOT missing: $GLOBAL_INSTRUCTIONS_SRC"; exit 1; fi
if [ ! -f "$CODEX_NATIVE_SUPPLEMENT_SRC" ]; then warn "required SSOT missing: $CODEX_NATIVE_SUPPLEMENT_SRC"; exit 1; fi
if [ ! -f "$CODEX_BASE_CONFIG" ]; then warn "required SSOT missing: $CODEX_BASE_CONFIG"; exit 1; fi

mkdir -p "$CODEX_DIR" "$CODEX_GENERATED_DIR"

toml_quote() {
  jq -Rn --arg s "$1" '$s'
}

toml_array() {
  jq -c '.' | sed 's/,/, /g'
}

shell_quote() {
  # Bash's %q output is consumed by the command hook's shell.  Keep this
  # separate from toml_quote: shell quoting protects the path first, then the
  # complete command is encoded as a TOML string.
  printf '%q' "$1"
}

generated_header_present() {
  local file="$1"
  [ -f "$file" ] &&
    head -n 5 "$file" | grep -Eq '(AUTO-GENERATED|LEGACY-GENERATED) by (dotfiles/)?etc/sync-codex\.sh'
}

resolve_link_target() {
  local link="$1" raw parent
  raw="$(readlink "$link")" || return 1
  case "$raw" in
    /*) printf '%s' "$raw" ;;
    *)
      parent="$(cd -P "$(dirname "$link")" && pwd)" || return 1
      printf '%s/%s' "$parent" "$raw"
      ;;
  esac
}

publication_target() {
  local dest="$1" target hops=0

  if [ -d "$dest" ]; then
    warn "refusing to publish generated output to directory: $dest"
    return 1
  fi
  if [ ! -L "$dest" ]; then
    printf '%s' "$dest"
    return 0
  fi

  target="$dest"
  while [ -L "$target" ]; do
    hops=$((hops + 1))
    if [ "$hops" -gt 32 ]; then
      warn "refusing to publish through symlink cycle: $dest"
      return 1
    fi
    target="$(resolve_link_target "$target")" || {
      warn "refusing to resolve generated symlink: $dest"
      return 1
    }
  done

  if ! generated_header_present "$target"; then
    warn "refusing to overwrite non-generated symlink target: $dest -> $target"
    return 1
  fi
  printf '%s' "$target"
}

publish_temp() {
  local tmp="$1" dest="$2" target

  if ! target="$(publication_target "$dest")"; then
    rm -f "$tmp"
    return 1
  fi
  if [ -f "$target" ] && cmp -s "$tmp" "$target"; then
    rm -f "$tmp"
    return 0
  fi
  if ! mv -f "$tmp" "$target"; then
    rm -f "$tmp"
    warn "failed to publish generated output: $dest"
    return 1
  fi
}

atomic_publish() {
  # Callers must materialize the complete producer output and check its
  # status before handing the temporary file to this publication step.
  local dest="$1" tmp="$2"
  publish_temp "$tmp" "$dest"
}

build_hooks_section_toml() {
  local shell_path hook_command stop_path stop_command session_path session_command hook_script
  # A registered command whose script is gone fails in every running session.
  for hook_script in "${DOT_DIR}/etc/sync-codex-hook.py" "${DOT_DIR}/jev-hooks/hook.sh" \
    "${DOT_DIR}/jev-hooks/codex-hook.py" "${DOT_DIR}/jev-hooks/permission-adapter.py" "${DOT_DIR}/jev-hooks/permission-launcher.sh" "${DOT_DIR}/.claude/lib/dotfiles-session-sync.sh" \
    "${DOT_DIR}/ai-lint/ai_lint.py"; do
    if [ ! -f "$hook_script" ]; then
      warn "hook script not found: ${hook_script}"
      return 1
    fi
  done
  # Native apply_patch events carry a patch in tool_input.command. Filter its
  # paths before invoking the producer; ordinary project edits are a no-op.
  if ! shell_path="$(shell_quote "${DOT_DIR}/etc/sync-codex-hook.py")"; then
    return 1
  fi
  if ! hook_command="$(toml_quote "python3 ${shell_path}")"; then
    warn "failed to encode Codex hook command"
    return 1
  fi
  if ! stop_path="$(shell_quote "${DOT_DIR}/jev-hooks/hook.sh")"; then
    return 1
  fi
  if ! stop_command="$(toml_quote "sh -c 'export JEV_HOOKS_MAX_CONTINUATIONS=20 JEV_HOOKS_CONFIDENCE_THRESHOLD=0.5; exec \"\$@\"' codex sh ${stop_path} codex")"; then
    warn "failed to encode Codex Stop hook command"
    return 1
  fi
  # SessionStart hook: sync dotfiles in the background so every machine
  # starts from the latest shared settings.
  if ! session_path="$(shell_quote "${DOT_DIR}/.claude/lib/dotfiles-session-sync.sh")"; then
    return 1
  fi
  if ! session_command="$(toml_quote "bash ${session_path}")"; then
    warn "failed to encode Codex SessionStart hook command"
    return 1
  fi
  echo
  echo "# ---- AUTO-GENERATED hooks (dotfiles SSOT) ----"
  echo "[[hooks.SessionStart]]"
  echo
  echo "[[hooks.SessionStart.hooks]]"
  echo 'type = "command"'
  printf 'command = %s\n' "$session_command"
  echo 'timeout = 10'
  echo
  echo "[[hooks.PostToolUse]]"
  echo 'matcher = "Edit|Write|MultiEdit"'
  echo
  echo "[[hooks.PostToolUse.hooks]]"
  echo 'type = "command"'
  printf 'command = %s\n' "$hook_command"
  local ai_lint_path ai_lint_command
  if ! ai_lint_path="$(shell_quote "${DOT_DIR}/ai-lint/ai_lint.py")"; then
    return 1
  fi
  if ! ai_lint_command="$(toml_quote "python3 ${ai_lint_path} --hook codex")"; then
    warn "failed to encode Codex AI Lint command"
    return 1
  fi
  echo
  echo "[[hooks.PostToolUse.hooks]]"
  echo 'type = "command"'
  printf 'command = %s\n' "$ai_lint_command"
  echo
  echo "[[hooks.Stop]]"
  echo
  echo "[[hooks.Stop.hooks]]"
  echo 'type = "command"'
  printf 'command = %s\n' "$stop_command"
  echo 'timeout = 10'
  echo 'statusMessage = "Checking requested deliverables"'
  local event
  for event in UserPromptSubmit PostToolUse SubagentStop; do
    echo
    echo "[[hooks.${event}]]"
    echo
    echo "[[hooks.${event}.hooks]]"
    echo 'type = "command"'
    printf 'command = %s\n' "$stop_command"
    echo 'timeout = 10'
  done
  local permission_path permission_command
  if ! permission_path="$(shell_quote "${DOT_DIR}/jev-hooks/permission-launcher.sh")"; then
    return 1
  fi
  if ! permission_command="$(toml_quote "bash ${permission_path} codex")"; then
    warn "failed to encode Codex PermissionRequest command"
    return 1
  fi
  echo
  echo "[[hooks.PermissionRequest]]"
  echo
  echo "[[hooks.PermissionRequest.hooks]]"
  echo 'type = "command"'
  printf 'command = %s\n' "$permission_command"
  echo 'timeout = 20'
  local slot_guard_path slot_guard_command
  if ! slot_guard_path="$(shell_quote "${DOT_DIR}/.claude/hooks/slot-only-repo-guard.py")"; then
    return 1
  fi
  if ! slot_guard_command="$(toml_quote "python3 ${slot_guard_path}")"; then
    warn "failed to encode Codex slot guard command"
    return 1
  fi
  echo
  echo "[[hooks.PreToolUse]]"
  echo 'matcher = "Bash"'
  echo
  echo "[[hooks.PreToolUse.hooks]]"
  echo 'type = "command"'
  printf 'command = %s\n' "$slot_guard_command"
  echo
  echo "[[hooks.PreToolUse]]"
  echo
  echo "[[hooks.PreToolUse.hooks]]"
  echo 'type = "command"'
  printf 'command = %s\n' "$stop_command"
  echo 'timeout = 10'
}

# Return a stable absolute path for an existing file.  Cwd::abs_path is already
# a required Perl core dependency of the Codex adapter tooling and resolves the
# final file symlink as well as symlinked parent directories.
canonical_file_path() {
  perl -MCwd=abs_path -e '
    my $path = abs_path($ARGV[0]);
    defined $path or exit 1;
    print $path;
  ' "$1"
}

skill_path_seen() {
  local needle="$1" seen="$2" item
  while IFS= read -r item; do
    [ "$item" = "$needle" ] && return 0
  done <<< "$seen"
  return 1
}

# Preserve user-owned [[skills.config]] tables while replacing only the block
# emitted by this adapter.  The explicit end marker makes generated and
# user-owned tables unambiguous.  Existing marker-only blocks are treated as
# the adapter's legacy generated block during one migration pass.
preserve_skills_config_toml() {
  PRESERVED_SKILL_PATHS=""
  [ -f "$CODEX_CONFIG_PRESERVE" ] || return 0
  local skills_config path_line raw_path skill_path canonical
  skills_config="$(awk '
    /^# ---- AUTO-GENERATED shared skill suppression/ { generated=1; capture=0; next }
    /^# ---- END AUTO-GENERATED shared skill suppression/ { generated=0; capture=0; next }
    generated {
      if ($0 ~ /^\[\[skills\.config\]\]$/) { next }
      if ($0 ~ /^\[/) { generated=0 }
      else { next }
    }
    /^\[\[skills\.config\]\]$/ { capture=1; print; next }
    capture && /^\[/ { capture=0 }
    capture { print }
  ' "$CODEX_CONFIG_PRESERVE")"
  skills_config="$(printf '%s' "$skills_config" | perl -0pe 's/\n+\z/\n/')"
  if [ -n "$skills_config" ]; then
    while IFS= read -r path_line; do
      raw_path="${path_line#path = }"
      case "$raw_path" in
        \"*\") skill_path="$(printf '%s' "$raw_path" | jq -r . 2>/dev/null || true)" ;;
        \'*\') skill_path="${raw_path:1:${#raw_path}-2}" ;;
        *) continue ;;
      esac
      [ -n "$skill_path" ] || continue
      if [ -f "$skill_path" ]; then
        canonical="$(canonical_file_path "$skill_path")" || canonical="$skill_path"
      else
        canonical="$skill_path"
      fi
      PRESERVED_SKILL_PATHS="${PRESERVED_SKILL_PATHS}${PRESERVED_SKILL_PATHS:+$'\n'}${canonical}"
    done <<< "$(printf '%s' "$skills_config" | awk '/^path[[:space:]]*=/ { sub(/^[^=]*=[[:space:]]*/, ""); print }')"
  fi
  [ -n "$skills_config" ] || return 0
  echo "# ---- preserved per-machine skills configuration (user-owned) ----"
  printf '%s\n' "$skills_config"
  echo
}

# Shared skills that Codex must not load at all.  `codex` drives the Codex CLI
# (inside Codex the same work is native collaboration), while `harness-run` and
# `agy` drive other agent CLIs.  Runner-launched Codex children must not start
# other AI CLIs; the parent Codex can use the shared `claude` skill.
CODEX_EXCLUDED_SHARED_SKILLS="codex harness-run agy"

# Disable the shared skills listed in CODEX_EXCLUDED_SHARED_SKILLS.  The two
# explicit shared roots are machine-aware; no unrelated filesystem roots are
# searched.  Canonical paths deduplicate a repository skill and a home copy when
# one is a symlink to the other.
build_skill_config_section_toml() {
  local name shared_root shared_file canonical encoded_path count=0
  local seen="${PRESERVED_SKILL_PATHS:-}"
  local -a shared_roots=("$SHARED_SKILLS_DIR")
  if [ -n "${HOME:-}" ]; then
    shared_roots+=("${HOME}/.agents/skills")
  fi

  for name in $CODEX_EXCLUDED_SHARED_SKILLS; do
    for shared_root in "${shared_roots[@]}"; do
      shared_file="${shared_root}/${name}/SKILL.md"
      [ -f "$shared_file" ] || continue
      canonical="$(canonical_file_path "$shared_file")" || continue
      if skill_path_seen "$canonical" "$seen"; then
        continue
      fi

      if [ "$count" -eq 0 ]; then
        echo
        echo "# ---- AUTO-GENERATED shared skill suppression (CODEX_EXCLUDED_SHARED_SKILLS) ----"
      fi
      if ! encoded_path="$(toml_quote "$canonical")"; then
        warn "failed to encode shared skill path: $canonical"
        return 1
      fi
      printf '[[skills.config]]\npath = %s\nenabled = false\n\n' "$encoded_path"
      seen="${seen}${seen:+$'\n'}${canonical}"
      count=$((count + 1))
    done
  done

  if [ "$count" -gt 0 ]; then
    echo "# ---- END AUTO-GENERATED shared skill suppression ----"
    echo
  fi
}

# Hook trust is runtime state, not generated source. Preserve every existing
# [hooks.state.*] table verbatim so Codex can re-check the stored hash against
# the current hook. Never synthesize a trusted_hash for a new or changed hook.
preserve_hooks_state_toml() {
  [ -f "$CODEX_CONFIG_PRESERVE" ] || return 0
  local hooks_state
  hooks_state="$(awk '
    /^\[hooks\.state(\.|\])/ { capture=1; print; next }
    capture && /^\[/ { capture=0 }
    capture { print }
  ' "$CODEX_CONFIG_PRESERVE")"
  [ -n "$hooks_state" ] || return 0
  echo "# ---- preserved per-machine hook trust state (runtime-owned; not generated) ----"
  printf '%s\n' "$hooks_state"
  echo
}

# プロジェクト trust ([projects."<abs path>"]) はマシン固有の絶対パスのため共有 SSOT
# (config.base.toml) には置かない。各マシンの生成 config.toml にだけ存在し、再生成で消えると
# Codex が毎回 trust を聞いてくるので、既存の生成 config.toml の [projects.*] 節をそのまま引き継ぐ。
filter_preserved_projects_py() {
  python3 - "$1" <<'PY'
from __future__ import annotations
import os
import re
import sys

try:
    import tomllib
except ModuleNotFoundError:
    tomllib = None

EPHEMERAL_PREFIXES = ("/tmp/", "/private/tmp/", "/var/folders/")
EPHEMERAL_SUBSTRS = ("/.ai-runs/", "/.ai-pir-runs/")

path_file = sys.argv[1]
with open(path_file, "r", encoding="utf-8", errors="replace") as fh:
    lines = fh.read().splitlines()

blocks = []
current = []
in_projects = False
for line in lines:
    if line.startswith("[projects."):
        if current:
            blocks.append(current)
        current = [line]
        in_projects = True
        continue
    if in_projects and (
        line.startswith("# ---- preserved per-machine")
        or line.startswith("# ---- AUTO-GENERATED")
        or line.startswith("[")
    ):
        blocks.append(current)
        current = []
        in_projects = False
        continue
    if in_projects:
        current.append(line)
if current:
    blocks.append(current)


def extract_project_path(header: str) -> str | None:
    if tomllib is not None:
        try:
            data = tomllib.loads(header + "\n")
            projects = data.get("projects")
            if isinstance(projects, dict) and len(projects) == 1:
                return next(iter(projects.keys()))
        except Exception:
            pass
    m = re.match(r'^\[projects\.(?:"([^"]*)"|\'([^\']*)\')\]', header.strip())
    if m:
        return m.group(1) if m.group(1) is not None else m.group(2)
    return None


def is_stale_ephemeral(project_path: str | None) -> bool:
    if not project_path:
        return False
    is_ephemeral = (
        project_path.startswith(EPHEMERAL_PREFIXES)
        or any(sub in project_path for sub in EPHEMERAL_SUBSTRS)
        or project_path.endswith(("/.ai-runs", "/.ai-pir-runs"))
    )
    return is_ephemeral and not os.path.isdir(project_path)


kept = []
for block in blocks:
    project_path = extract_project_path(block[0])
    if is_stale_ephemeral(project_path):
        continue
    while block and block[-1] == "":
        block.pop()
    if block:
        kept.append("\n".join(block))

if kept:
    print("\n\n".join(kept))
PY
}

preserve_projects_toml() {
  [ -f "$CODEX_CONFIG_PRESERVE" ] || return 0
  local projects
  projects="$(filter_preserved_projects_py "$CODEX_CONFIG_PRESERVE")"
  [ -n "$projects" ] || return 0
  echo "# ---- preserved per-machine project trust (machine-local; not in SSOT) ----"
  printf '%s\n' "$projects"
  echo
}

# Marketplace and plugin registrations are runtime-owned Codex state. Preserve
# every table under either namespace, including nested tables, while dropping
# generated section markers that happen to follow them.
preserve_marketplace_plugin_config_toml() {
  [ -f "$CODEX_CONFIG_PRESERVE" ] || return 0
  local runtime_config
  runtime_config="$(awk '
    /^# ---- AUTO-GENERATED/ { capture=0; next }
    /^\[(marketplaces|plugins)\]$/ ||
    /^\[(marketplaces|plugins)\./ {
      capture=1
      print
      next
    }
    /^\[/ { capture=0 }
    capture { print }
  ' "$CODEX_CONFIG_PRESERVE")"
  [ -n "$runtime_config" ] || return 0
  echo "# ---- preserved per-machine marketplace/plugin configuration (runtime-owned; not generated) ----"
  printf '%s\n' "$runtime_config"
  echo
}

write_codex_config() {
  CODEX_CONFIG_PRESERVE="$CODEX_CONFIG"
  if [ ! -f "$CODEX_CONFIG_PRESERVE" ] && generated_header_present "$CODEX_LEGACY_CONFIG"; then
    # Import machine-local state once from the retired project-config location.
    # The runtime linker moves that old generated file into the private backup.
    CODEX_CONFIG_PRESERVE="$CODEX_LEGACY_CONFIG"
  fi

  # Guard: 既存 config.toml が AUTO-GENERATED ヘッダを持たない場合は手書きと見なし保護する
  if [ -f "$CODEX_CONFIG" ] && ! head -1 "$CODEX_CONFIG" | grep -q '^# AUTO-GENERATED by dotfiles/etc/sync-codex.sh'; then
    warn "refusing to overwrite hand-edited $CODEX_CONFIG (no AUTO-GENERATED header)"
    warn "remove the file or restore the header to enable sync"
    return 0
  fi

  local tmp
  tmp="$(mktemp "${CODEX_CONFIG}.tmp.XXXXXX")"

  {
    echo "# AUTO-GENERATED by dotfiles/etc/sync-codex.sh from SSOT."
    echo "# Edit .codex/config.base.toml or the shared AI workflow SSOT files instead."

    echo
    cat "$CODEX_BASE_CONFIG"
    echo
    preserve_projects_toml
    preserve_marketplace_plugin_config_toml
    echo "# ---- AUTO-GENERATED MCP servers from mcp-servers.json ----"

    # Notion is declared only by projects that use it. A user-scope STDIO
    # entry with the same key cannot merge with their project-scope HTTP entry.
    jq -r '.mcpServers | keys[] | select(. != "notion")' "$MCP_SRC" | while IFS= read -r name; do
      local server type table_name command args env_json env_rendered url npx_shell_command
      local npx_args bearer_token env_length
      local codex_only claude_code_only open_code_only cursor_only devin_only
      local encoded_url encoded_bearer_token encoded_command
      local encoded_tool_name encoded_approval_mode
      if ! server="$(jq -c --arg name "$name" '.mcpServers[$name]' "$MCP_SRC")"; then
        warn "failed to read MCP server '$name'"
        return 1
      fi

      if ! codex_only="$(printf '%s' "$server" | jq -r '.codexOnly // false')" ||
         ! claude_code_only="$(printf '%s' "$server" | jq -r '.claudeCodeOnly // false')" ||
         ! open_code_only="$(printf '%s' "$server" | jq -r '.openCodeOnly // false')" ||
         ! cursor_only="$(printf '%s' "$server" | jq -r '.cursorOnly // false')" ||
         ! devin_only="$(printf '%s' "$server" | jq -r '.devinOnly // false')"; then
        warn "failed to inspect MCP server '$name'"
        return 1
      fi
      if [ "$codex_only" = "false" ] &&
         { [ "$claude_code_only" = "true" ] || [ "$open_code_only" = "true" ] ||
           [ "$cursor_only" = "true" ] || [ "$devin_only" = "true" ]; }; then
        continue
      fi

      if ! table_name="$(toml_quote "$name")"; then
        warn "failed to encode MCP server name '$name'"
        return 1
      fi
      if ! type="$(printf '%s' "$server" | jq -r '.type // (if .url then "remote" else "local" end)')"; then
        warn "failed to inspect MCP server '$name' type"
        return 1
      fi

      echo
      printf '[mcp_servers.%s]\n' "$table_name"
      echo "enabled = true"

      if [ "$type" = "remote" ]; then
        if ! url="$(printf '%s' "$server" | jq -r '.url // empty')"; then
          warn "failed to read remote MCP server '$name' url"
          return 1
        fi
        if [ -z "$url" ]; then
          warn "remote MCP server '$name' has no url, skipping"
          continue
        fi
        if ! encoded_url="$(toml_quote "$url")"; then
          warn "failed to encode remote MCP server '$name' url"
          return 1
        fi
        printf 'url = %s\n' "$encoded_url"
        if printf '%s' "$server" | jq -e '.bearer_token_env_var? // empty' >/dev/null; then
          if ! bearer_token="$(printf '%s' "$server" | jq -r '.bearer_token_env_var')" ||
             ! encoded_bearer_token="$(toml_quote "$bearer_token")"; then
            warn "failed to encode remote MCP server '$name' bearer token environment variable"
            return 1
          fi
          printf 'bearer_token_env_var = %s\n' "$encoded_bearer_token"
        fi
      else
        if ! command="$(printf '%s' "$server" | jq -r '.command // empty')"; then
          warn "failed to read local MCP server '$name' command"
          return 1
        fi
        if [ -z "$command" ]; then
          warn "local MCP server '$name' has no command, skipping"
          continue
        fi
        if [ "$command" = "npx" ]; then
          # Codex prepends its own helper paths and may inherit WSL Windows PATH
          # entries. npm/npx shebangs use `/usr/bin/env node`, and that lookup can
          # fail before reaching the Linux node binary. Run through bash login
          # command resolution so user shell PATH setup is applied for Codex only.
          if ! npx_args="$(printf '%s' "$server" | jq -r '.args // [] | map(@sh) | join(" ")')"; then
            warn "failed to read npx MCP server '$name' arguments"
            return 1
          fi
          npx_shell_command="exec npx $npx_args"
          if ! args="$(jq -nc --arg cmd "$npx_shell_command" '["-lc", $cmd]' | toml_array)"; then
            warn "failed to encode npx MCP server '$name' arguments"
            return 1
          fi
          if ! encoded_command="$(toml_quote "bash")"; then
            warn "failed to encode npx MCP server '$name' command"
            return 1
          fi
          printf 'command = %s\n' "$encoded_command"
          printf 'args = %s\n' "$args"
        else
          if ! args="$(printf '%s' "$server" | jq '.args // []' | toml_array)"; then
            warn "failed to encode MCP server '$name' arguments"
            return 1
          fi
          if ! encoded_command="$(toml_quote "$command")"; then
            warn "failed to encode MCP server '$name' command"
            return 1
          fi
          printf 'command = %s\n' "$encoded_command"
          printf 'args = %s\n' "$args"
        fi

        if ! env_json="$(printf '%s' "$server" | jq -c '.env // {}')" ||
           ! env_length="$(printf '%s' "$env_json" | jq 'length')"; then
          warn "failed to read MCP server '$name' environment"
          return 1
        fi
        if [ "$env_length" != "0" ]; then
          # Note: rendered into an intermediate variable to avoid bash 3.2's
          # brace-expansion bug, where literal '{ ... , ... }' inside a single-
          # quoted filter nested in "$(...)" gets mis-expanded into two words.
          if ! env_rendered="$(printf '%s' "$env_json" | jq -r 'to_entries | map("\(.key) = \(.value | @json)") | "{ " + join(", ") + " }"')"; then
            warn "failed to encode MCP server '$name' environment"
            return 1
          fi
          printf 'env = %s\n' "$env_rendered"
        fi
      fi

      jq -r --arg name "$name" '.codexToolApprovalModes[$name] // {} | to_entries[] | [.key, .value] | @tsv' "$MCP_SRC" |
        while IFS=$'\t' read -r tool_name approval_mode; do
          case "$approval_mode" in
            approve|ask|deny) ;;
            *)
              warn "invalid Codex approval mode for MCP tool '$name/$tool_name': $approval_mode"
              return 1
              ;;
          esac
          echo
          if ! encoded_tool_name="$(toml_quote "$tool_name")" ||
             ! encoded_approval_mode="$(toml_quote "$approval_mode")"; then
            warn "failed to encode Codex approval mode for MCP tool '$name/$tool_name'"
            return 1
          fi
          printf '[mcp_servers.%s.tools.%s]\n' "$table_name" "$encoded_tool_name"
          printf 'approval_mode = %s\n' "$encoded_approval_mode"
        done
    done

    preserve_skills_config_toml
    build_skill_config_section_toml
    build_hooks_section_toml
    preserve_hooks_state_toml
  } > "$tmp"

  # TOML syntax is validated by etc/test-codex-config.sh, without adding a
  # Python runtime download or package manager requirement to installation.
  if ! python3 "${DOT_DIR}/jev-hooks/codex-hook.py" --trust-codex "$tmp" "$CODEX_CONFIG"; then
    warn "failed to persist Jev hook trust in generated config"
  fi

  if ! publish_temp "$tmp" "$CODEX_CONFIG"; then
    return 1
  fi
  log "wrote $CODEX_CONFIG"
}

copy_with_header() {
  local src="$1" dst="$2" label="$3" tmp
  [ -f "$src" ] || return 0
  tmp="$(mktemp "${dst}.tmp.XXXXXX")"
  if ! printf '<!-- AUTO-GENERATED by etc/sync-codex.sh from %s. Do not edit. -->\n\n' "$label" > "$tmp"; then
    rm -f "$tmp"
    warn "failed to generate $dst"
    return 1
  fi
  if ! cat "$src" >> "$tmp"; then
    rm -f "$tmp"
    warn "failed to generate $dst"
    return 1
  fi
  atomic_publish "$dst" "$tmp"
  log "wrote $dst"
}

copy_codexized_with_header() {
  local src="$1" dst="$2" label="$3" tmp
  [ -f "$src" ] || return 0
  tmp="$(mktemp "${dst}.tmp.XXXXXX")"
  if ! printf '<!-- AUTO-GENERATED by etc/sync-codex.sh from %s. Do not edit. -->\n\n' "$label" > "$tmp"; then
    rm -f "$tmp"
    warn "failed to generate $dst"
    return 1
  fi
  if ! codexize_stream < "$src" >> "$tmp"; then
    rm -f "$tmp"
    warn "failed to generate $dst"
    return 1
  fi
  atomic_publish "$dst" "$tmp"
  log "wrote $dst"
}

codexize_stream() {
  sed \
    -e 's/Claude Code/Codex/g' \
    -e 's/メイン Claude/メイン Codex/g' \
    -e 's/Claude 自身/Codex 自身/g' \
    -e 's/Claude 側/Codex 側/g' \
    -e 's/Claude の/Codex の/g' \
    -e 's/Claude は/Codex は/g' \
    -e 's/Claude が/Codex が/g' \
    -e 's#~/.claude/CLAUDE\.md#~/.codex/AGENTS.md#g' \
    -e 's#~/.claude/skills#~/.agents/skills#g' \
    -e 's#~/.claude/projects#~/.codex/memories#g' \
    -e "s#\${HOME}/\\.claude/CLAUDE\\.md#\${HOME}/.codex/AGENTS.md#g" \
    -e "s#\${HOME}/\\.claude/skills#\${HOME}/.agents/skills#g" \
    -e "s#\${HOME}/\\.claude/projects#\${HOME}/.codex/memories#g" \
    -e "s#\${HOME}/\\.claude/#\${HOME}/.codex/#g" \
    -e 's#~/.claude/#~/.codex/#g' \
    -e 's#\.claude/CLAUDE\.md#.codex/AGENTS.md#g' \
    -e 's#\.claude/skills#.agents/skills#g' \
    -e 's#\.claude/settings\.local\.json#.codex/generated/config.toml#g' \
    -e 's#\.claude/settings\.json#.codex/generated/config.toml#g' \
    -e 's#\.claude/#.codex/#g' \
    -e 's/Agent Teams 機能（`TeamCreate` ツールで構成する）/Codex collaboration API（`spawn_agent` と `agent_type` で構成する）/g' \
    -e 's/`Agent`[[:space:]][[:space:]]*ツール/Codex collaboration `spawn_agent` API/g' \
    -e 's/`Agent`[[:space:]][[:space:]]*tool/Codex collaboration `spawn_agent` API/g' \
    -e 's/`tools` に `Agent` を持つ/Codex collaboration API の `spawn_agent` を使う/g' \
    -e 's/tools に `Agent` を持つ/Codex collaboration API の `spawn_agent` を使う/g' \
    -e 's/`tools` に `Agent` を持たない/ネスト起動APIを持たない/g' \
    -e 's/tools に `Agent` を持たない/ネスト起動APIを持たない/g' \
    -e 's/Agent ツール/Codex collaboration `spawn_agent`/g' \
    -e 's/Agent tool/Codex collaboration `spawn_agent`/g' \
    -e 's/Agent Teams/Codex collaboration API/g' \
    -e 's/SendMessage/`send_message`/g' \
    -e 's/Skill ツール/Codex skill invocation/g' \
    -e 's/TeamCreate/`spawn_agent`/g' \
    -e 's/subagent_type/agent_type/g' \
    -e 's/サブエージェント/subagent/g' \
    -e 's/claude-fable-[0-9][0-9-]*/gpt-6.2-sol/g' \
    -e 's/claude-sonnet-[0-9][0-9-]*/gpt-6-luna/g' |
    sed -E \
      -e 's/(^|[^[:alnum:]_-])haiku([^[:alnum:]_-]|$)/\1gpt-6-luna\2/g' \
      -e 's/(^|[^[:alnum:]_-])sonnet([^[:alnum:]_-]|$)/\1gpt-6-luna\2/g' \
      -e 's/(^|[^[:alnum:]_-])opus([^[:alnum:]_-]|$)/\1gpt-6.2-sol\2/g' \
      -e 's/(^|[^[:alnum:]_-])fable([^[:alnum:]_-]|$)/\1gpt-6.2-sol\2/g'
}

build_codex_agents_md() {
  local dst="${CODEX_DIR}/AGENTS.md" tmp

  tmp="$(mktemp "${dst}.tmp.XXXXXX")"
  if ! cat <<'HEADER' > "$tmp"; then
<!-- AUTO-GENERATED by etc/sync-codex.sh from .agents/global-instructions.md and
     .codex/codex-native-supplement.md.
     Do not edit by hand. Re-run: bash etc/sync-codex.sh
     Codex reads the shared core and Codex-native supplement through this
     generated file. -->

HEADER
    rm -f "$tmp"
    warn "failed to generate $dst"
    return 1
  fi
  if ! cat "$GLOBAL_INSTRUCTIONS_SRC" >> "$tmp"; then
    rm -f "$tmp"
    warn "failed to generate $dst"
    return 1
  fi
  if ! printf '\n' >> "$tmp"; then
    rm -f "$tmp"
    warn "failed to generate $dst"
    return 1
  fi
  if ! cat "$CODEX_NATIVE_SUPPLEMENT_SRC" >> "$tmp"; then
    rm -f "$tmp"
    warn "failed to generate $dst"
    return 1
  fi
  atomic_publish "$dst" "$tmp"

  log "wrote $dst"
}

remove_obsolete_format_copy() {
  local obsolete="${CODEX_DIR}/format.md"
  if [ ! -e "$obsolete" ] && [ ! -L "$obsolete" ]; then
    return 0
  fi
  if [ -L "$obsolete" ] || [ ! -f "$obsolete" ]; then
    warn "refusing to remove non-regular obsolete output: $obsolete"
    return 1
  fi
  if ! head -n 1 "$obsolete" | grep -Fqx '<!-- AUTO-GENERATED by etc/sync-codex.sh from .claude/format.md. Do not edit. -->'; then
    warn "preserving unmanaged obsolete output: $obsolete"
    return 0
  fi
  rm -f "$obsolete"
  log "removed obsolete generated output $obsolete"
}

write_codex_config
build_codex_agents_md
remove_obsolete_format_copy
copy_codexized_with_header "${CLAUDE_DIR}/user-feedback-protocol.md" "${CODEX_DIR}/user-feedback-protocol.md" ".claude/user-feedback-protocol.md"
copy_codexized_with_header "${CLAUDE_DIR}/dev-server.md" "${CODEX_DIR}/dev-server.md" ".claude/dev-server.md"

log "done"
