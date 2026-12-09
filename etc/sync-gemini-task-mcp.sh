#!/bin/sh
set -eu

UPGRADE=0

usage() {
    echo "Usage: $0 [--upgrade]"
}

for arg in "$@"; do
    case "$arg" in
        --upgrade) UPGRADE=1 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "[sync-gemini-task-mcp] error unknown_argument=$arg" >&2; exit 2 ;;
    esac
done

if [ -z "${HOME:-}" ] || [ "$HOME" = "/" ]; then
    echo "[sync-gemini-task-mcp] skip reason=home_unavailable"
    exit 0
fi

CHECKOUT="${GEMINI_TASK_MCP_DIR:-${XDG_DATA_HOME:-$HOME/.local/share}/dotfiles/gemini-task-mcp}"
URL="${GEMINI_TASK_MCP_REPO_URL:-https://github.com/coil398/gemini-task-mcp.git}"

if ! command -v git >/dev/null 2>&1; then
    echo "[sync-gemini-task-mcp] skip reason=git_unavailable"
    exit 0
fi
run_with_timeout() {
    seconds="$1"
    shift
    if command -v timeout >/dev/null 2>&1; then
        timeout "$seconds" "$@"
    elif command -v gtimeout >/dev/null 2>&1; then
        gtimeout "$seconds" "$@"
    elif command -v perl >/dev/null 2>&1; then
        perl -e 'alarm shift; exec @ARGV' -- "$seconds" "$@"
    else
        return 127
    fi
}

if ! command -v timeout >/dev/null 2>&1 \
    && ! command -v gtimeout >/dev/null 2>&1 \
    && ! command -v perl >/dev/null 2>&1; then
    echo "[sync-gemini-task-mcp] skip reason=timeout_unavailable"
    exit 0
fi

git_quiet() {
    run_with_timeout 60 env GIT_TERMINAL_PROMPT=0 \
        GIT_SSH_COMMAND="${GIT_SSH_COMMAND:-ssh} -o BatchMode=yes -o ConnectTimeout=10" \
        git "$@"
}

checkout_ready=0
if [ -e "$CHECKOUT" ]; then
    if [ ! -d "$CHECKOUT" ] || [ "$(git -C "$CHECKOUT" rev-parse --show-toplevel 2>/dev/null || true)" != "$(cd "$CHECKOUT" && pwd -P)" ]; then
        echo "[sync-gemini-task-mcp] skip reason=existing_path_not_checkout path=$CHECKOUT"
        exit 0
    elif ! checkout_status="$(git -C "$CHECKOUT" status --porcelain)"; then
        echo "[sync-gemini-task-mcp] update_failed reason=status_unavailable path=$CHECKOUT preserved=1"
        exit 0
    elif [ -n "$checkout_status" ]; then
        echo "[sync-gemini-task-mcp] update_skipped reason=dirty_checkout path=$CHECKOUT preserved=1"
        checkout_ready=1
    elif git_quiet -C "$CHECKOUT" pull --ff-only; then
        echo "[sync-gemini-task-mcp] updated path=$CHECKOUT"
        checkout_ready=1
    else
        echo "[sync-gemini-task-mcp] update_failed reason=ff_only_failed path=$CHECKOUT preserved=1"
        checkout_ready=1
    fi
else
    checkout_parent="$(dirname "$CHECKOUT")"
    mkdir -p "$checkout_parent" || {
        echo "[sync-gemini-task-mcp] skip reason=checkout_parent_unavailable path=$checkout_parent"
        exit 0
    }
    fetch_stage="$(mktemp -d "$checkout_parent/.gemini-task-mcp-fetch.XXXXXX")" || fetch_stage=""
    if [ -z "$fetch_stage" ]; then
        echo "[sync-gemini-task-mcp] skip reason=staging_unavailable"
        exit 0
    fi
    if git_quiet clone --depth 1 "$URL" "$fetch_stage/checkout" \
        && mv "$fetch_stage/checkout" "$CHECKOUT"; then
        echo "[sync-gemini-task-mcp] acquired path=$CHECKOUT"
        checkout_ready=1
    else
        echo "[sync-gemini-task-mcp] acquire_failed path=$CHECKOUT url=$URL preserved=1"
    fi
    rm -rf "$fetch_stage"
fi

if [ "$checkout_ready" -ne 1 ]; then
    exit 0
fi
if [ ! -f "$CHECKOUT/gemini_tasks_mcp_server.py" ]; then
    echo "[sync-gemini-task-mcp] skip reason=server_script_missing path=$CHECKOUT"
    exit 0
fi

PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
export PATH
if [ "$UPGRADE" -eq 0 ] \
    && command -v gemcli >/dev/null 2>&1 \
    && command -v gemini-web-mcp >/dev/null 2>&1; then
    echo "[sync-gemini-task-mcp] tool_install_skipped reason=already_installed"
elif command -v uv >/dev/null 2>&1; then
    if run_with_timeout 120 uv tool install --upgrade gemini-web-mcp-cli; then
        echo "[sync-gemini-task-mcp] tool_installed via=uv"
    else
        echo "[sync-gemini-task-mcp] tool_install_failed via=uv"
    fi
elif command -v pipx >/dev/null 2>&1; then
    if [ "$UPGRADE" -eq 1 ]; then
        if run_with_timeout 120 pipx upgrade gemini-web-mcp-cli \
            || run_with_timeout 120 pipx install gemini-web-mcp-cli; then
            echo "[sync-gemini-task-mcp] tool_installed via=pipx"
        else
            echo "[sync-gemini-task-mcp] tool_install_failed via=pipx"
        fi
    elif run_with_timeout 120 pipx install gemini-web-mcp-cli \
        || run_with_timeout 120 pipx upgrade gemini-web-mcp-cli; then
        echo "[sync-gemini-task-mcp] tool_installed via=pipx"
    else
        echo "[sync-gemini-task-mcp] tool_install_failed via=pipx"
    fi
else
    echo "[sync-gemini-task-mcp] skip tool_install reason=uv_and_pipx_unavailable"
fi

if ! command -v uv >/dev/null 2>&1; then
    echo "[sync-gemini-task-mcp] warn reason=uv_unavailable server=gemini-task-realtime"
fi
exit 0
