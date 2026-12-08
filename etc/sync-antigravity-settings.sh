#!/usr/bin/env bash
# Merge dotfiles Antigravity permissions into the CLI settings file and the Shared config file.
#
# Usage:
#   bash etc/sync-antigravity-settings.sh [--check]

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DOT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
SSOT="${DOT_DIR}/.gemini/antigravity-cli/permissions.json"
CLI_TARGET="${ANTIGRAVITY_CLI_SETTINGS_FILE:-${HOME}/.gemini/antigravity-cli/settings.json}"
SHARED_TARGET="${ANTIGRAVITY_SHARED_CONFIG_FILE:-${HOME}/.gemini/config/config.json}"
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

CLI_VALID_FILTER='type == "object" and (.permissions == null or (.permissions | type == "object")) and (.permissions.allow == null or (.permissions.allow | type == "array"))'
SHARED_VALID_FILTER='type == "object" and (.userSettings == null or (.userSettings | type == "object")) and (.userSettings.globalPermissionGrants == null or (.userSettings.globalPermissionGrants | type == "object")) and (.userSettings.globalPermissionGrants.allow == null or (.userSettings.globalPermissionGrants.allow | type == "array"))'
MERGE_DEF='def add_rules($rules): reduce $rules[] as $rule ((. // []); if index($rule) == null then . + [$rule] else . end);'
CLI_MERGE_FILTER="${MERGE_DEF}"' .permissions = ((.permissions // {}) | .allow |= add_rules($ssot[0].allow))'
SHARED_MERGE_FILTER="${MERGE_DEF}"' .userSettings = ((.userSettings // {}) | .globalPermissionGrants = ((.globalPermissionGrants // {}) | .allow |= add_rules($ssot[0].allow)))'

# validate_target <path> <filter> <label>
validate_target() {
  local path="$1" filter="$2" label="$3"
  if [ -L "$path" ] || [ -d "$path" ]; then
    error "refusing to update symlink or directory: $path"
    exit 1
  fi
  if [ -e "$path" ]; then
    if ! jq -e 'type == "object"' "$path" >/dev/null 2>&1; then
      error "existing $label must be a valid JSON object: $path"
      exit 1
    fi
    if ! jq -e "$filter" "$path" >/dev/null 2>&1; then
      error "existing $label has an invalid permission structure: $path"
      exit 1
    fi
  fi
}

# merge_target <path> <filter>
merge_target() {
  local path="$1" filter="$2"
  if [ -e "$path" ]; then
    jq --slurpfile ssot "$SSOT" "$filter" "$path"
  else
    printf '{}\n' | jq --slurpfile ssot "$SSOT" "$filter"
  fi
}

target_matches() {
  [ "$(jq -S . "$1")" = "$(printf '%s\n' "$2" | jq -S .)" ]
}

# Validate both targets before any write.
validate_target "$CLI_TARGET" "$CLI_VALID_FILTER" "settings"
validate_target "$SHARED_TARGET" "$SHARED_VALID_FILTER" "shared config"

CLI_MERGED="$(merge_target "$CLI_TARGET" "$CLI_MERGE_FILTER")"
SHARED_MERGED="$(merge_target "$SHARED_TARGET" "$SHARED_MERGE_FILTER")"

if [ "$CHECK_ONLY" -eq 1 ]; then
  check_failed=0
  for entry in "$CLI_TARGET" "$SHARED_TARGET"; do
    if [ "$entry" = "$CLI_TARGET" ]; then merged="$CLI_MERGED"; else merged="$SHARED_MERGED"; fi
    if [ ! -e "$entry" ]; then
      error "file is missing: $entry"
      check_failed=1
    elif target_matches "$entry" "$merged"; then
      log "check ok: $entry"
    else
      error "file differs from merged permissions: $entry"
      check_failed=1
    fi
  done
  exit "$check_failed"
fi

# write_target <path> <merged>
write_target() {
  local path="$1" merged="$2"
  if [ -e "$path" ] && target_matches "$path" "$merged"; then
    if ! chmod 600 "$path"; then
      error "failed to set file mode to 600: $path"
      exit 1
    fi
    log "unchanged: $path"
    return 0
  fi
  TMP_FILE="$(mktemp "${path}.tmp.XXXXXX")"
  printf '%s\n' "$merged" >"$TMP_FILE"
  chmod 600 "$TMP_FILE"
  mv -f -- "$TMP_FILE" "$path"
  TMP_FILE=""
  log "updated: $path"
}

for dir in "$(dirname "$CLI_TARGET")" "$(dirname "$SHARED_TARGET")"; do
  if ! mkdir -p "$dir"; then
    error "failed to create directory: $dir"
    exit 1
  fi
done

write_target "$CLI_TARGET" "$CLI_MERGED"
write_target "$SHARED_TARGET" "$SHARED_MERGED"
