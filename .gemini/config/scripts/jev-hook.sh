#!/usr/bin/env bash
# Antigravity Stop hook entry for optional Jev judgments.

set -eu

SCRIPT_DIR="$(CDPATH= cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DOT_DIR="$(CDPATH= cd -P "${SCRIPT_DIR}/../../.." && pwd)"

exec sh "${DOT_DIR}/jev-hooks/hook.sh" antigravity
