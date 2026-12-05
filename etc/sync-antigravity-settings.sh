#!/usr/bin/env bash
# Merge dotfiles Antigravity CLI permissions into the machine-local settings file.
#
# Usage:
#   bash etc/sync-antigravity-settings.sh [--check]

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
SSOT="${DOT_DIR}/.gemini/antigravity-cli/permissions.json"
TARGET="${ANTIGRAVITY_CLI_SETTINGS_FILE:-${HOME}/.gemini/antigravity-cli/settings.json}"
CHECK_ONLY=0
TMP_FILE=""

log() { printf '[sync-antigravity-settings] %s\n' "$*"; }
error() { printf '[sync-antigravity-settings] error: %s\n' "$*" >&2; }
cleanup() {
  if [ -n "$TMP_FILE" ]; then
    rm -f -- "$TMP_FILE"
  fi
}
trap cleanup EXIT

for arg in "$@"; do
  case "$arg" in
    --check) CHECK_ONLY=1 ;;
    -h|--help)
      sed -n '2,6p' "$0" | sed 's/^# \{0,1\}//'
      exit 0
      ;;
    *) error "unknown argument: $arg"; exit 2 ;;
  esac
done

if ! command -v jq >/dev/null 2>&1; then
  error "jq is required"
  exit 1
fi
jq() { command jq "$@" | tr -d '\r'; }

if [ ! -f "$SSOT" ]; then
  error "permissions SSOT is missing: $SSOT"
  exit 1
fi
if ! jq -e '.allow | type == "array" and all(.[]; type == "string")' "$SSOT" >/dev/null; then
  error "permissions SSOT .allow must be an array of strings"
  exit 1
fi

if [ -L "$TARGET" ] || [ -d "$TARGET" ]; then
  error "refusing to update symlink or directory: $TARGET"
  exit 1
fi

if [ -e "$TARGET" ]; then
  if ! jq -e 'type == "object"' "$TARGET" >/dev/null 2>&1; then
    error "existing settings must be a valid JSON object: $TARGET"
    exit 1
  fi
  if ! jq -e '((.permissions? == null) or (.permissions | type == "object")) and ((.permissions.allow? == null) or (.permissions.allow | type == "array"))' "$TARGET" >/dev/null 2>&1; then
    error "existing permissions and permissions.allow must be objects and arrays when present"
    exit 1
  fi
fi

if [ -e "$TARGET" ]; then
  MERGED="$(jq --slurpfile ssot "$SSOT" '($ssot[0].allow) as $rules | ($settings.permissions // {}) as $permissions | $settings | .permissions = ($permissions | .allow = (reduce $rules[] as $rule ((.allow // []); if index($rule) == null then . + [$rule] else . end)))' --argjson settings "$(jq -c . "$TARGET")" -n)"
else
  MERGED="$(jq -n --slurpfile ssot "$SSOT" '{} as $settings | $ssot[0].allow as $rules | ($settings.permissions // {}) as $permissions | $settings | .permissions = ($permissions | .allow = (reduce $rules[] as $rule ((.allow // []); if index($rule) == null then . + [$rule] else . end)))')"
fi

settings_match() {
  [ "$(jq -S . "$TARGET")" = "$(printf '%s\n' "$MERGED" | jq -S .)" ]
}

if [ "$CHECK_ONLY" -eq 1 ]; then
  if [ ! -e "$TARGET" ]; then
    error "settings file is missing: $TARGET"
    exit 1
  fi
  if settings_match; then
    log "check ok: $TARGET"
    exit 0
  fi
  error "settings differ from merged permissions: $TARGET"
  exit 1
fi

if [ -e "$TARGET" ] && settings_match; then
  if ! chmod 600 "$TARGET"; then
    error "failed to set settings file mode to 600: $TARGET"
    exit 1
  fi
  log "unchanged: $TARGET"
  exit 0
fi

if ! mkdir -p "$(dirname "$TARGET")"; then
  error "failed to create settings directory: $(dirname "$TARGET")"
  exit 1
fi
TMP_FILE="$(mktemp "${TARGET}.tmp.XXXXXX")"
printf '%s\n' "$MERGED" >"$TMP_FILE"
chmod 600 "$TMP_FILE"
mv -f -- "$TMP_FILE" "$TARGET"
TMP_FILE=""
log "updated: $TARGET"
