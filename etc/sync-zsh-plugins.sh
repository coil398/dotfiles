#!/bin/sh
set -eu

PLUGIN_DIR="${XDG_DATA_HOME:-${HOME:-}/.local/share}/zsh/plugins"
UPDATE=0

case "${1:-}" in
    --update)
        UPDATE=1
        ;;
    "")
        ;;
    *)
        echo "Usage: $0 [--update]" >&2
        exit 1
        ;;
esac

if [ -z "${XDG_DATA_HOME:-}" ] && [ -z "${HOME:-}" ]; then
    echo "[sync-zsh-plugins] skip reason=home_unavailable"
    exit 0
fi

if ! command -v git >/dev/null 2>&1; then
    echo "[sync-zsh-plugins] skip reason=git_unavailable"
    exit 0
fi

mkdir -p "$PLUGIN_DIR"

sync_plugin() {
    name="$1"
    url="$2"
    dest="${PLUGIN_DIR}/${name}"

    if [ -d "$dest" ]; then
        if [ "$UPDATE" -eq 1 ]; then
            if [ -d "${dest}/.git" ]; then
                if git -C "$dest" pull --ff-only --depth 1; then
                    echo "[sync-zsh-plugins] updated name=${name} path=${dest}"
                else
                    echo "[sync-zsh-plugins] update_failed name=${name} path=${dest}" >&2
                    return 1
                fi
            else
                echo "[sync-zsh-plugins] skip reason=not_git_repo name=${name} path=${dest}"
            fi
        else
            echo "[sync-zsh-plugins] skip reason=already_installed name=${name} path=${dest}"
        fi
        return 0
    fi

    if git clone --depth 1 "$url" "$dest"; then
        echo "[sync-zsh-plugins] installed name=${name} path=${dest}"
    else
        echo "[sync-zsh-plugins] install_failed name=${name} path=${dest}" >&2
        return 1
    fi
}

status=0
sync_plugin "zsh-autosuggestions" "https://github.com/zsh-users/zsh-autosuggestions.git" || status=1
sync_plugin "zsh-syntax-highlighting" "https://github.com/zsh-users/zsh-syntax-highlighting.git" || status=1
exit "$status"
