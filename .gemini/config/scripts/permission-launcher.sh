#!/usr/bin/env bash
set -u
SCRIPT_DIR="$(CDPATH= cd -P "$(dirname "${BASH_SOURCE[0]}")" && pwd)" &&
DOTFILES="$(CDPATH= cd -P "${SCRIPT_DIR}/../../.." && pwd)" &&
[ -f "${DOTFILES}/jev-hooks/permission-launcher.sh" ] || {
  printf '%s' '{"decision":"ask"}'
  exit 0
}
exec bash "${DOTFILES}/jev-hooks/permission-launcher.sh" antigravity
