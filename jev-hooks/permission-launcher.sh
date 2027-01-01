#!/usr/bin/env bash
# Run a native permission adapter with the runtime's fallback decision.
# This script never evaluates or executes the proposed tool command.
set -u
RUNTIME="${1:-}"
case "$RUNTIME" in
  codex|claude) fallback='{"hookSpecificOutput":{"hookEventName":"PermissionRequest","decision":{"behavior":"deny","message":"Jev permission hook failed; skip this operation and report it."}}}' ;;
  cursor) fallback='{"permission":"deny","user_message":"Jev permission hook failed; skip this operation and report it.","agent_message":"Jev permission hook failed; skip this operation and report it."}' ;;
  devin) fallback='{"decision":"block","reason":"Jev permission hook failed; skip this operation and report it."}' ;;
  opencode) fallback='{"effect":"deny","message":"Jev permission hook failed; skip this operation and report it."}' ;;
  antigravity) fallback='{"decision":"ask"}' ;;
  grok) fallback='{"decision":"deny","reason":"Jev permission hook failed; skip this operation and report it."}' ;;
  *) exit 2 ;;
esac
SCRIPT_DIR="$(CDPATH= cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)" || {
  printf '%s' "$fallback"
  exit 0
}
. "${SCRIPT_DIR}/api-key-env.sh"
out=""
if command -v python3 >/dev/null 2>&1 && [ -f "${SCRIPT_DIR}/permission-adapter.py" ]; then
  out=$(python3 "${SCRIPT_DIR}/permission-adapter.py" "$RUNTIME") || out=""
fi
case "$RUNTIME:$out" in
  antigravity:'{"decision":"allow"}'|antigravity:'{"decision":"deny","reason":'*'}'|antigravity:'{"decision":"ask"}') printf '%s' "$out" ;;
  codex:'{}'|claude:'{}') printf '%s' "$out" ;;
  codex:*'"behavior"'*|claude:*'"behavior"'*|cursor:*'"permission"'*|devin:*'"decision"'*|opencode:*'"effect"'*|grok:*'"decision"'*) printf '%s' "$out" ;;
  *) printf '%s' "$fallback" ;;
esac
exit 0
