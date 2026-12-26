#!/bin/sh
# shellcheck disable=SC1007

# Codex runtime links are owned here so every deploy path uses the same
# inventory, link validation, and non-link protection rules.
set -u

usage() {
    printf 'Usage: %s --check|--write|--check-file <name>|--write-file <name>\n' "$0" >&2
}

error() {
    printf '[link-codex-runtime] error: %s\n' "$*" >&2
}

is_windows() {
    case "$(uname -s 2>/dev/null || printf '%s' unknown)" in
        MINGW*|MSYS*|CYGWIN*) return 0 ;;
        *) return 1 ;;
    esac
}

has_windows_tools() {
    is_windows && command -v powershell.exe >/dev/null 2>&1 && command -v cygpath >/dev/null 2>&1
}

windows_path_literal() {
    local_path=$(cygpath -w "$1" 2>/dev/null) || return 1
    [ -n "$local_path" ] || return 1
    printf '%s' "$local_path" | sed "s/'/''/g"
}

windows_is_link() {
    local_path="$(windows_path_literal "$1")" || return 1
    [ -n "$local_path" ] || return 1
    powershell.exe -NoProfile -NonInteractive -Command \
        "\$i=Get-Item -LiteralPath '$local_path' -Force -EA SilentlyContinue; if(\$i -and (\$i.LinkType -eq 'SymbolicLink' -or \$i.LinkType -eq 'Junction')){exit 0}; exit 1" \
        >/dev/null 2>&1
}

is_link() {
    # Git Bash resolves ordinary native symlinks and Junctions here.  Avoid
    # launching PowerShell unless its POSIX view cannot recognise the link.
    [ -L "$1" ] && return 0
    if has_windows_tools; then
        windows_is_link "$1"
        return $?
    fi
    return 1
}

windows_link_matches() {
    target_path="$(windows_path_literal "$1")" || return 1
    source_path="$(windows_path_literal "$2")" || return 1
    [ -n "$target_path" ] && [ -n "$source_path" ] || return 1
    powershell.exe -NoProfile -NonInteractive -Command \
        "\$d=Get-Item -LiteralPath '$target_path' -Force -EA SilentlyContinue; \$s=Get-Item -LiteralPath '$source_path' -Force -EA SilentlyContinue; if(\$null -eq \$d -or \$null -eq \$s){exit 1}; if(\$d.LinkType -ne 'SymbolicLink' -and \$d.LinkType -ne 'Junction'){exit 1}; \$t=Get-Item -LiteralPath ([string]@(\$d.Target)[0]) -Force -EA SilentlyContinue; if(\$t -and \$t.FullName -eq \$s.FullName){exit 0}; exit 1" \
        >/dev/null 2>&1
}

target_exists() {
    if [ -e "$1" ] || [ -L "$1" ]; then
        return 0
    fi
    if has_windows_tools; then
        local_path=$(windows_path_literal "$1") || return 1
        powershell.exe -NoProfile -NonInteractive -Command \
            "if(Get-Item -LiteralPath '$local_path' -Force -EA SilentlyContinue){exit 0}; exit 1" \
            >/dev/null 2>&1
        return $?
    fi
    return 1
}

target_matches() {
    target="$1"
    source="$2"
    target_exists "$target" || return 1
    is_link "$target" || return 1
    # Prefer Git Bash's own inode/path resolution.  Windows-only link forms
    # that Git Bash cannot compare fall through to the PowerShell fallback.
    [ "$target" -ef "$source" ] && return 0
    if has_windows_tools; then
        windows_link_matches "$target" "$source"
        return $?
    fi
    return 1
}

check_target() {
    source="$1"
    target="$2"
    label="$3"

    if ! target_exists "$source"; then
        error "managed source is missing: $source"
        return 1
    fi
    if ! target_exists "$target"; then
        error "runtime target is missing: $target ($label)"
        return 1
    fi
    if [ "$label" = "file/AGENTS.md" ] && [ -f "$target" ] && [ ! -L "$target" ] \
        && cmp -s "$source" "$target"; then
        return 0
    fi
    if ! target_matches "$target" "$source"; then
        error "runtime target is not the managed symlink or Junction: $target -> $source ($label)"
        return 1
    fi
    return 0
}

remove_link() {
    target="$1"
    if has_windows_tools; then
        target_path="$(windows_path_literal "$target")" || return 1
        powershell.exe -NoProfile -NonInteractive -Command \
            "Remove-Item -LiteralPath '$target_path' -Force -EA Stop" \
            >/dev/null 2>&1
    else
        rm -f "$target"
    fi
}

create_file_link() {
    source="$1"
    target="$2"
    if is_windows; then
        MSYS=winsymlinks:nativestrict ln -s "$source" "$target"
    else
        ln -s "$source" "$target"
    fi
}

write_target() {
    source="$1"
    target="$2"
    label="$3"

    if ! target_exists "$source"; then
        error "managed source is missing: $source"
        return 1
    fi

    if target_matches "$target" "$source"; then
        return 0
    fi
    if [ "$label" = "file/AGENTS.md" ] && [ -f "$target" ] && [ ! -L "$target" ] \
        && cmp -s "$source" "$target"; then
        return 0
    fi

    if target_exists "$target"; then
        if [ "$label" = "file/config.toml" ]; then
            error "refusing to replace a user-owned Codex config target: $target"
            return 1
        fi
        if ! is_link "$target"; then
            error "refusing to replace non-link runtime target: $target ($label)"
            return 1
        fi
        if ! remove_link "$target"; then
            error "failed to remove existing runtime link: $target ($label)"
            return 1
        fi
    fi

    parent="$(dirname "$target")"
    if ! mkdir -p "$parent"; then
        error "failed to create runtime parent directory: $parent"
        return 1
    fi

    if ! create_file_link "$source" "$target"; then
        error "failed to create runtime file link: $target -> $source"
        return 1
    fi

    printf 'CODEX_RUNTIME_RELINKED: %s -> %s\n' "$target" "$source"
    return 0
}

check_all() {
    status=0
    source=""
    name=""
    target=""

    for name in $CODEX_ROOT_FILE_ALLOWLIST; do
        source="$(managed_root_source "$name")"
        [ -f "$source" ] || continue
        target="$CODEX_RUNTIME_DIR/$name"
        check_target "$source" "$target" "file/$name" || status=1
    done

    check_obsolete_links || status=1
    check_managed_agents || status=1

    return "$status"
}

write_all() {
    status=0
    name=""

    if ! mkdir -p "$CODEX_RUNTIME_DIR"; then
        error "failed to create Codex runtime directory: $CODEX_RUNTIME_DIR"
        return 1
    fi

    remove_obsolete_links || status=1

    for name in $CODEX_ROOT_FILE_ALLOWLIST; do
        [ -f "$(managed_root_source "$name")" ] || continue
        write_one_file "$name" || status=1
    done
    write_managed_agents || status=1

    return "$status"
}

resolve_link_path() {
    local target="$1" raw resolved parent suffix resolved_parent
    raw="$(readlink "$target")" || return 1
    case "$raw" in
        /*) resolved="$raw" ;;
        *) resolved="$(dirname "$target")/$raw" ;;
    esac
    parent="$(dirname "$resolved")"
    suffix="$(basename "$resolved")"
    while [ ! -d "$parent" ]; do
        [ "$parent" != "/" ] && [ "$parent" != "." ] || return 1
        suffix="$(basename "$parent")/$suffix"
        parent="$(dirname "$parent")"
    done
    resolved_parent="$(CDPATH= cd -P "$parent" 2>/dev/null && pwd -P)" || return 1
    printf '%s/%s' "${resolved_parent%/}" "$suffix"
}

is_obsolete_link() {
    local rel="$1" target expected raw resolved
    case "$rel" in
        skills/*) [ ! -L "$CODEX_RUNTIME_DIR/skills" ] || return 1 ;;
    esac
    target="$CODEX_RUNTIME_DIR/$rel"
    expected="$CODEX_SOURCE_DIR/$rel"
    [ -L "$target" ] || return 1
    raw="$(readlink "$target")" || return 1
    if [ "$raw" = "$expected" ]; then
        return 0
    fi
    resolved="$(resolve_link_path "$target")" || return 1
    [ "$resolved" = "$expected" ]
}

check_obsolete_links() {
    local rel status=0
    for rel in $CODEX_OBSOLETE_LINKS; do
        if is_obsolete_link "$rel"; then
            error "obsolete managed link remains: $CODEX_RUNTIME_DIR/$rel"
            status=1
        fi
    done
    return "$status"
}

remove_obsolete_links() {
    local rel target status=0
    for rel in $CODEX_OBSOLETE_LINKS; do
        target="$CODEX_RUNTIME_DIR/$rel"
        if is_obsolete_link "$rel"; then
            if ! remove_link "$target"; then
                error "failed to remove obsolete managed link: $target"
                status=1
                continue
            fi
            printf 'CODEX_RUNTIME_REMOVED: %s\n' "$target"
        fi
    done
    return "$status"
}

is_allowed_root_file() {
    requested="$1"
    for name in $CODEX_ROOT_FILE_ALLOWLIST; do
        [ "$name" = "$requested" ] && return 0
    done
    return 1
}

check_one_file() {
    name="$1"
    is_allowed_root_file "$name" || {
        error "root file is not allowlisted: $name"
        return 1
    }
    check_target "$(managed_root_source "$name")" "$CODEX_RUNTIME_DIR/$name" "file/$name" || return $?
    if [ "$name" = "AGENTS.md" ]; then
        check_obsolete_links
    fi
}

write_one_file() {
    local managed_source
    name="$1"
    is_allowed_root_file "$name" || {
        error "root file is not allowlisted: $name"
        return 1
    }
    managed_source="$(managed_root_source "$name")"
    if ! target_exists "$managed_source"; then
        error "managed source is missing: $managed_source"
        return 1
    fi
    if [ "$name" = "config.toml" ]; then
        migrate_generated_config || return $?
    fi
    if [ "$name" = "AGENTS.md" ]; then
        remove_obsolete_links || return $?
    fi
    write_target "$managed_source" "$CODEX_RUNTIME_DIR/$name" "file/$name"
}

first_arg="${1:-}"
case "$#:$first_arg" in
    1:--check|1:--write) mode="$1"; selected_file="" ;;
    2:--check-file|2:--write-file) mode="$1"; selected_file="$2" ;;
    *) usage; exit 2 ;;
esac

if [ -z "${HOME:-}" ]; then
    error 'HOME is not set'
    exit 1
fi

if is_windows && [ -n "${USERPROFILE:-}" ] && command -v cygpath >/dev/null 2>&1; then
    HOME="$(cygpath -u "$USERPROFILE" 2>/dev/null || printf '%s' "$HOME")"
fi
if is_windows && [ -n "${CODEX_HOME:-}" ] && command -v cygpath >/dev/null 2>&1; then
    CODEX_HOME="$(cygpath -u "$CODEX_HOME" 2>/dev/null || printf '%s' "$CODEX_HOME")"
fi

SCRIPT_DIR="$(CDPATH= cd -P "$(dirname "$0")" 2>/dev/null && pwd -P)" || {
    error "cannot resolve helper directory: $0"
    exit 1
}
DOT_DIRECTORY="$(CDPATH= cd -P "$SCRIPT_DIR/.." 2>/dev/null && pwd -P)" || {
    error "cannot resolve dotfiles directory from: $SCRIPT_DIR"
    exit 1
}
CODEX_SOURCE_DIR="$DOT_DIRECTORY/.codex"
CODEX_RUNTIME_DIR="${CODEX_HOME:-$HOME/.codex}"
CODEX_ROOT_FILE_ALLOWLIST='config.toml AGENTS.md user-feedback-protocol.md dev-server.md root-delegation.md'
CODEX_AGENT_FILE_ALLOWLIST='explorer.toml'
CODEX_OBSOLETE_LINKS='format.md skills/codex skills/worker-delegation ui-ux-principles.md pir-handoff.md pir2-protocol.md subagent-permissions.md agent-delegation.md'

backup_with_link_policy() {
    local backup_target_path="$1"
    if ! HOME="$HOME" DOTFILES_DIR="$DOT_DIRECTORY" \
        DOTFILES_BACKUP_DIR="${DOTFILES_BACKUP_DIR:-}" LINK_SH_LIB_ONLY=1 \
        sh -c '. "$DOTFILES_DIR/etc/link.sh"; backup_existing_target "$1"' sh "$backup_target_path"; then
        error "failed to preserve legacy Codex config target: $backup_target_path"
        return 1
    fi
}

is_generated_config() {
    [ -f "$1" ] && head -n 5 "$1" | grep -Eq '(AUTO-GENERATED|LEGACY-GENERATED) by (dotfiles/)?etc/sync-codex\.sh'
}

migrate_generated_config() {
    local legacy_config="$CODEX_SOURCE_DIR/config.toml"
    local runtime_config="$CODEX_RUNTIME_DIR/config.toml"

    is_generated_config "$legacy_config" || return 0

    # Replace only the old generated home link; preserve user-owned files/links.
    if target_matches "$runtime_config" "$legacy_config"; then
        backup_with_link_policy "$runtime_config" || return 1
    fi

    # Codex reads .codex/config.toml as project config, so retire the old output
    # after sync-codex.sh has carried its machine-local state into the new path.
    if target_exists "$legacy_config"; then
        backup_with_link_policy "$legacy_config" || return 1
    fi
}

managed_root_source() {
    case "$1" in
        config.toml) printf '%s' "$CODEX_SOURCE_DIR/generated/config.toml" ;;
        *) printf '%s' "$CODEX_SOURCE_DIR/$1" ;;
    esac
}

check_managed_agents() {
    local agent_dir="$CODEX_RUNTIME_DIR/agents" name status=0
    for name in $CODEX_AGENT_FILE_ALLOWLIST; do
        local source="$CODEX_SOURCE_DIR/agents/$name"
        [ -f "$source" ] || continue
        if [ ! -d "$agent_dir" ] || [ -L "$agent_dir" ]; then
            error "Codex agents target must be an existing real directory: $agent_dir"
            status=1
            continue
        fi
        check_target "$source" "$agent_dir/$name" "agent/$name" || status=1
    done
    return "$status"
}

write_managed_agents() {
    local agent_dir="$CODEX_RUNTIME_DIR/agents" name status=0
    for name in $CODEX_AGENT_FILE_ALLOWLIST; do
        local source="$CODEX_SOURCE_DIR/agents/$name"
        [ -f "$source" ] || continue
        if target_exists "$agent_dir"; then
            if [ ! -d "$agent_dir" ] || [ -L "$agent_dir" ]; then
                error "refusing to replace or follow non-directory Codex agents target: $agent_dir"
                status=1
                continue
            fi
        elif ! mkdir -p "$agent_dir"; then
            error "failed to create Codex agents directory: $agent_dir"
            status=1
            continue
        fi
        write_target "$source" "$agent_dir/$name" "agent/$name" || status=1
    done
    return "$status"
}

if [ ! -d "$CODEX_SOURCE_DIR" ]; then
    error "Codex source directory is missing: $CODEX_SOURCE_DIR"
    exit 1
fi

if [ "$mode" = --check-file ]; then
    check_one_file "$selected_file"
    exit $?
fi

if [ "$mode" = --write-file ]; then
    write_status=0
    write_one_file "$selected_file" || write_status=$?
    check_status=0
    check_one_file "$selected_file" || check_status=$?
    if [ "$write_status" -ne 0 ] || [ "$check_status" -ne 0 ]; then
        exit 1
    fi
    exit 0
fi

if [ "$mode" = --check ]; then
    if check_all; then
        exit 0
    fi
    exit 1
fi

write_all || write_status=$?
write_status="${write_status:-0}"
check_status=0
check_all || check_status=$?
if [ "$write_status" -ne 0 ] || [ "$check_status" -ne 0 ]; then
    exit 1
fi
exit 0
