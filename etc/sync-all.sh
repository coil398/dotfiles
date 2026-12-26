#!/usr/bin/env bash

# Optional private skills and gemini-task-mcp syncs are not included.

set -u

if (($# != 0)); then
    printf '[sync-all] Usage: %s\n' "$0" >&2
    exit 2
fi

DOT_DIR=$(cd -P "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
tmp_dir=$(mktemp -d) || {
    printf '[sync-all] FAIL: could not create temporary directory\n' >&2
    exit 1
}
trap 'rm -rf "$tmp_dir"' EXIT

names=()
results=()
reasons=()

snapshot() {
    local prefix=$1
    git -C "$DOT_DIR" diff HEAD --binary >"$tmp_dir/$prefix.diff" || return 1
    git -C "$DOT_DIR" ls-files --others --exclude-standard >"$tmp_dir/$prefix.untracked" || return 1
}

record() {
    local name=$1 result=$2 reason=${3:-}
    names+=("$name")
    results+=("$result")
    reasons+=("$reason")
    printf '[sync-all] %s: %s' "$name" "$result"
    [[ -z $reason ]] || printf ' (%s)' "$reason"
    printf '\n'
}

run_step() {
    local name=$1
    shift
    printf '[sync-all] START: %s\n' "$name"
    if "$@"; then
        record "$name" OK
    else
        record "$name" FAIL
    fi
}

printf '[sync-all] START: capture-worktree\n'
if snapshot before; then
    record capture-worktree OK
else
    record capture-worktree FAIL
fi

run_step full-deployment bash "$DOT_DIR/etc/link.sh"
run_step zsh-plugins sh "$DOT_DIR/etc/sync-zsh-plugins.sh"

nvim_lazy_dir="${XDG_DATA_HOME:-$HOME/.local/share}/nvim/lazy/lazy.nvim"
if ! command -v nvim >/dev/null 2>&1; then
    printf '[sync-all] START: nvim-lazy-clean\n'
    record nvim-lazy-clean SKIP 'nvim not found'
elif [[ ! -d $nvim_lazy_dir ]]; then
    printf '[sync-all] START: nvim-lazy-clean\n'
    record nvim-lazy-clean SKIP 'lazy.nvim not installed'
else
    run_step nvim-lazy-clean nvim --headless "+Lazy! clean" +qa
fi

if ! command -v claude >/dev/null 2>&1; then
    printf '[sync-all] START: claude-mcp\n'
    record claude-mcp SKIP 'claude CLI not found'
else
    run_step claude-mcp bash "$DOT_DIR/etc/sync-mcp.sh"
fi

run_step cursor-check bash "$DOT_DIR/etc/sync-cursor.sh" --check
run_step antigravity-check bash "$DOT_DIR/etc/sync-antigravity.sh" --check
run_step opencode-check bash "$DOT_DIR/etc/sync-opencode.sh" --check
run_step devin-check bash "$DOT_DIR/etc/sync-devin.sh" --check
run_step antigravity-settings-check bash "$DOT_DIR/etc/sync-antigravity-settings.sh" --check
run_step shared-drift-check bash "$DOT_DIR/etc/check-shared-drift.sh"

printf '[sync-all] START: generated-diff-check\n'
if snapshot after && cmp -s "$tmp_dir/before.diff" "$tmp_dir/after.diff" && cmp -s "$tmp_dir/before.untracked" "$tmp_dir/after.untracked"; then
    record generated-diff-check OK
else
    record generated-diff-check FAIL 'tracked or untracked worktree state changed during deployment'
    git -C "$DOT_DIR" status --short
    printf '[sync-all] 再生成された差分を確認して commit してください\n'
fi

failed=()
skipped=()
for i in "${!names[@]}"; do
    case ${results[$i]} in
        FAIL) failed+=("${names[$i]}") ;;
        SKIP) skipped+=("${names[$i]}") ;;
    esac
done

if ((${#failed[@]})); then
    printf '[sync-all] SYNC-ALL: INCOMPLETE (failed: %s)\n' "$(IFS=,; printf '%s' "${failed[*]}")"
    exit 1
elif ((${#skipped[@]})); then
    printf '[sync-all] SYNC-ALL: PARTIAL (skipped: %s)\n' "$(IFS=,; printf '%s' "${skipped[*]}")"
    exit 3
else
    printf '[sync-all] SYNC-ALL: COMPLETE\n'
fi
