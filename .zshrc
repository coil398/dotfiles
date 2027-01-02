# Add deno completions to search path
if [[ ":$FPATH:" != *":$HOME/.zsh/completions:"* ]]; then export FPATH="$HOME/.zsh/completions:$FPATH"; fi
# Load utilities
. $HOME/dotfiles/etc/load.sh
. $HOME/.zsh_alias

# 日本語を使用
export LANG=ja_JP.UTF-8

# パスを追加したい場合
export PATH="$HOME/bin:$PATH"
export XDG_CONFIG_HOME="$HOME/.config"
export XDG_CACHE_HOME="$HOME/.cache"
export XDG_LOCAL_HOME="$HOME/.local"

# for built libraries
export PATH="$HOME/opt/bin:$PATH"
export LD_LIBRARY_PATH="$HOME/opt/include:$LD_LIBRARY_PATH"

# cargo
export PATH="$HOME/.cargo/bin:$PATH"

export PATH="$HOME/.bin:$PATH"

# krew: fix env var name (KREW_ROOT)
export PATH="${KREW_ROOT:-$HOME/.krew}/bin:$PATH"

fpath=($HOME/.zsh/completion $fpath)

# mise (runtime version manager)
if command -v mise >/dev/null 2>&1; then
    eval "$(mise activate zsh)"
fi

# Windows npm reports a Windows prefix, which cannot supply a WSL bin directory.
if command -v npm >/dev/null 2>&1 && [[ -z "$WSL_DISTRO_NAME" || ! -x "${commands[npm]:h}/node.exe" ]]; then
    NPM_GLOBAL_PATH="$(npm config get prefix)/bin"
    if [[ -d "$NPM_GLOBAL_PATH" && ":$PATH:" != *":$NPM_GLOBAL_PATH:"* ]]; then
        export PATH="$NPM_GLOBAL_PATH:$PATH"
    fi
fi

# Go
export GOPATH="$HOME/go"
export PATH="$PATH:$GOPATH/bin"

# asdf (既存コマンドの優先順位を変えないよう末尾に置く)
if [[ -d "${ASDF_DATA_DIR:-$HOME/.asdf}/shims" ]]; then
    export PATH="$PATH:${ASDF_DATA_DIR:-$HOME/.asdf}/shims"
fi

# ghcup
export PATH="$HOME/.ghcup/bin:$PATH"

# snap
export PATH="/snap/bin:$PATH"

# os type
OS=`uname`

# macOS と linux の場合分け
case "${OS}" in
    Darwin*)
        # Homebrew prefix (arm64: /opt/homebrew, x86_64: /usr/local)
        BREW_PREFIX="$(brew --prefix 2>/dev/null || echo /opt/homebrew)"
        export PATH="$BREW_PREFIX/opt/llvm/bin:$PATH"
        export PATH="$BREW_PREFIX/sbin:$PATH"
        fpath=($BREW_PREFIX/share/zsh-completions $fpath)

        for gnupkg in coreutils ed findutils gnu-sed gnu-tar grep; do
            gnubin="$BREW_PREFIX/opt/$gnupkg/libexec/gnubin"
            gnuman="$BREW_PREFIX/opt/$gnupkg/libexec/gnuman"
            [[ -d "$gnubin" ]] && export PATH="$gnubin:$PATH"
            [[ -d "$gnuman" ]] && export MANPATH="$gnuman:${MANPATH:-}"
        done
    ;;
    Linux*)
        # Homebrew for Linux
        if [ -x /home/linuxbrew/.linuxbrew/bin/brew ]; then
            eval "$(/home/linuxbrew/.linuxbrew/bin/brew shellenv)"
        elif [ -x "$HOME/.linuxbrew/bin/brew" ]; then
            eval "$("$HOME/.linuxbrew/bin/brew" shellenv)"
        fi

        # for lib64
        export LD_LIBRARY_PATH="/usr/local/lib64:$LD_LIBRARY_PATH"

        # for cuda 9.0
        export PATH="/opt/cuda-9.0//bin:$PATH"
        export LD_LIBRARY_PATH="/opt/cuda-9.0//lib64:$LD_LIBRARY_PATH"

        # for cuda
        export PATH="/opt/cuda/bin:$PATH"
        export LD_LIBRARY_PATH="/opt/cuda/lib64:$LD_LIBRARY_PATH"

        # for cuda for 2 GPUs
        export TF_MIN_GPU_MULTIPROCESSOR_COUNT=6
    ;;
esac

# A shell running a command with -c can have a TTY but no one to answer tmux.
if [[ "$TERM_PROGRAM" != "vscode" && ! -v ZSH_EXECUTION_STRING ]]; then
    # Check if inside tmux (Robust check)
    inside_tmux=false
    
    # 1. Check env var
    [[ -n "$TMUX" ]] && inside_tmux=true

    # 2. Check parent process name if env var is missing
    if [[ "$inside_tmux" == false ]]; then
        parent_comm=$(ps -o comm= -p $PPID 2>/dev/null)
        if [[ "$parent_comm" =~ "tmux" ]]; then
            inside_tmux=true
        fi
    fi

    # Only launch if NOT inside tmux
    if [[ "$inside_tmux" == false ]]; then
        $HOME/dotfiles/bin/tmuxx
        export TMUX_PLUGIN_MANAGER_PATH=$HOME/.tmux/plugins
    fi
fi

# 色を使用
autoload -Uz colors
colors
zstyle ':completion:*' list-colors "${LS_COLORS}"

# ctrl-s で新しいコマンド履歴に移動
# stty stop undef

# 補完
if type brew &>/dev/null; then
    FPATH=$(brew --prefix)/share/zsh-completions:$FPATH
fi

fpath=(~/.grok/completions/zsh $fpath)
autoload -Uz compinit && compinit -i

# 他のターミナルとヒストリーを共有
setopt share_history

# ヒストリーに重複を表示しない
setopt histignorealldups

HISTFILE=~/.zsh_history
HISTSIZE=10000
SAVEHIST=10000

# cdコマンドを省略して、ディレクトリ名のみの入力で移動
setopt auto_cd

# 自動でpushdを実行
setopt auto_pushd

# pushdから重複を削除
setopt pushd_ignore_dups

# コマンドミスを修正
setopt correct

# Ctrl+sのロック, Ctrl+qのロック解除を無効にする
setopt no_flow_control

# no beep
setopt no_beep

# backspace,deleteキーを使えるように
stty erase "^?"

# cdの後にlsを実行。端末以外ではezaがstdinからpath一覧を読み続けるため実行しない
chpwd() { if [[ -t 0 && -t 1 ]]; then ls; fi }
# chpwd() { ls -tr -G }

# どこからでも参照できるディレクトリパス
cdpath=(~)

# 区切り文字の設定
autoload -Uz select-word-style
select-word-style default
zstyle ':zle:*' word-chars "_-./;@"
zstyle ':zle:*' word-style unspecified

# プロンプトを2行で表示、時刻を表示
# PROMPT="%(?.%{${fg[green]}%}.%{${fg[red]}%})%n${reset_color}@${fg[blue]}%m${reset_color}(%*%) %~
# %# "
PROMPT='%(?.%F{green}.%F{red})%n%f@%F{blue}%m%f(%* ) %~'$'\n''%# '

# 補完後、メニュー選択モードになり左右キーで移動が出来る
zstyle ':completion:*:default' menu select=2

# 補完で大文字にもマッチ
zstyle ':completion:*' matcher-list 'm:{a-z}={A-Z}'

# Ctrl+rでヒストリーのインクリメンタルサーチ、Ctrl+sで逆順
bindkey '^r' history-incremental-pattern-search-backward
bindkey '^s' history-incremental-pattern-search-forward

# コマンドを途中まで入力後、historyから絞り込み
# 例 ls まで打ってCtrl+pでlsコマンドをさかのぼる、Ctrl+bで逆順
autoload -Uz history-search-end
zle -N history-beginning-search-backward-end history-search-end
zle -N history-beginning-search-forward-end history-search-end
bindkey "^p" history-beginning-search-backward-end
bindkey "^b" history-beginning-search-forward-end

# vim keybind
# bindkey -v

# cdrコマンドを有効 ログアウトしても有効なディレクトリ履歴
# cdr タブでリストを表示
autoload -Uz add-zsh-hook
autoload -Uz chpwd_recent_dirs cdr
add-zsh-hook chpwd chpwd_recent_dirs
# cdrコマンドで履歴にないディレクトリにも移動可能に
zstyle ":chpwd:*" recent-dirs-default true

# 複数ファイルのmv 例　zmv *.txt *.txt.bk
autoload -Uz zmv
alias zmv='noglob zmv -W'

# mkdirとcdを同時実行
function mkcd() {
      if [[ -d $1 ]]; then
          echo "$1 already exists!"
          cd $1
      else
          mkdir -p $1 && cd $1
      fi
}

## PROMPT
CURRENT_DIR="%{${fg[blue]}%}[%~]%{${reset_color}%}"

autoload -Uz vcs_info
setopt PROMPT_SUBST
zstyle ':vcs_info:git:*' check-for-changes true
zstyle ':vcs_info:git:*' stagedstr "%F{yellow}!"
zstyle ':vcs_info:git:*' unstagedstr "%F{red}+"
zstyle ':vcs_info:*' formats "%F{green}%c%u[%b]%f"
zstyle ':vcs_info:*' actionformats '[%b|%a]'

function _update_vcs_info_msg() {
    LANG=en_US.UTF-8 vcs_info
    VCS_INFO=" ${vcs_info_msg_0_}"
    RPROMPT=$CURRENT_DIR$VCS_INFO
}

add-zsh-hook precmd _update_vcs_info_msg

# RPROMPT=$RPROMPT"${vcs_info_msg_0_}"

export DOT_REPO="https://github.com/coil_msp123/dotfiles.git"
export DOT_DIR="$HOME/dotfiles"

# Path for haskell stack
export PATH="$PATH:$XDG_LOCAL_HOME/bin"

[ -f ~/.fzf.zsh ] && source ~/.fzf.zsh

bindkey "^[[3~" delete-char

export DOCKER_BUILDKIT=1
export COMPOSE_DOCKER_CLI_BUILD=1
export RUNEWIDTH_EASTASIAN=0

[ -f ~/.optional.zsh ] && source ~/.optional.zsh

move() {
    cd "$(ghq root)/$(ghq list | fzf)"
}

gopen() {
    cat ~/repos.txt | fzf | xargs -I URL open URL
}

if command -v direnv >/dev/null 2>&1; then
    eval "$(direnv hook zsh)"
fi

### MANAGED BY RANCHER DESKTOP START (DO NOT EDIT)
export PATH="$HOME/.rd/bin:$PATH"
### MANAGED BY RANCHER DESKTOP END (DO NOT EDIT)

# The next line updates PATH for the Google Cloud SDK.
if [ -f "$HOME/google-cloud-sdk/path.zsh.inc" ]; then . "$HOME/google-cloud-sdk/path.zsh.inc"; fi

# The next line enables shell command completion for gcloud.
if [ -f "$HOME/google-cloud-sdk/completion.zsh.inc" ]; then . "$HOME/google-cloud-sdk/completion.zsh.inc"; fi

if [ -f ~/.zsh_secret ]; then
    source ~/.zsh_secret
fi

# Codex desktop hooks read exported keys from the user launchd environment.
if [[ "$OS" == Darwin* && ${(t)TYPESAFE_API_KEY} == *export* ]]; then
    case "${TYPESAFE_API_KEY:-}" in
        *[![:space:]]*)
            if ! command launchctl setenv TYPESAFE_API_KEY "$TYPESAFE_API_KEY" 2>/dev/null; then
                print -u2 "Warning: could not publish TYPESAFE_API_KEY to the user launchd environment"
            fi
            ;;
    esac
fi

# Hooks started outside a login shell on Linux (e.g. the Claude desktop app's
# WSL CLI) read exported keys from the systemd user manager environment.
if [[ "$OS" != Darwin* && ${(t)TYPESAFE_API_KEY} == *export* ]] && (( $+commands[systemctl] )); then
    case "${TYPESAFE_API_KEY:-}" in
        *[![:space:]]*)
            command systemctl --user set-environment TYPESAFE_API_KEY="$TYPESAFE_API_KEY" 2>/dev/null ||
                print -u2 "Warning: could not publish TYPESAFE_API_KEY to the systemd user environment"
            ;;
    esac
fi

[ -f "$HOME/.deno/env" ] && . "$HOME/.deno/env"

export PATH="$PATH:$HOME/.local/share/coursier/bin"

# bun completions
[ -s "$HOME/.bun/_bun" ] && source "$HOME/.bun/_bun"

# bun
export BUN_INSTALL="$HOME/.bun"
export PATH="$BUN_INSTALL/bin:$PATH"

# Claude Code
export PATH="$HOME/.local/bin/claude:$PATH"

# OpenCode
_opencode_yargs_completions()
{
  local reply
  local si=$IFS
  IFS=$'
' reply=($(COMP_CWORD="$((CURRENT-1))" COMP_LINE="$BUFFER" COMP_POINT="$CURSOR" opencode --get-yargs-completions "${words[@]}"))
  IFS=$si
  if [[ ${#reply} -gt 0 ]]; then
    _describe 'values' reply
  else
    _default
  fi
}
if [[ "'${zsh_eval_context[-1]}" == "loadautofunc" ]]; then
  _opencode_yargs_completions "$@"
elif (( $+functions[compdef] )); then
  compdef _opencode_yargs_completions opencode
fi

# .NET SDK
export PATH="/usr/local/share/dotnet:$PATH"
export PATH="/opt/homebrew/opt/mysql-client/bin:$PATH"

# Zsh plugins (installed via etc/sync-zsh-plugins.sh)
ZSH_AUTOSUGGEST_HIGHLIGHT_STYLE='fg=4'
_zsh_plugins_dir="${XDG_DATA_HOME:-$HOME/.local/share}/zsh/plugins"
_zsh_plugins_missing=0
if [ -f "$_zsh_plugins_dir/zsh-autosuggestions/zsh-autosuggestions.zsh" ]; then
    source "$_zsh_plugins_dir/zsh-autosuggestions/zsh-autosuggestions.zsh"
else
    _zsh_plugins_missing=1
fi
if [ -f "$_zsh_plugins_dir/zsh-syntax-highlighting/zsh-syntax-highlighting.zsh" ]; then
    source "$_zsh_plugins_dir/zsh-syntax-highlighting/zsh-syntax-highlighting.zsh"
else
    _zsh_plugins_missing=1
fi
if [[ -o interactive && "$_zsh_plugins_missing" -eq 1 ]]; then
    echo "[dotfiles] Zsh plugins missing. Run: sh ~/dotfiles/etc/sync-zsh-plugins.sh" >&2
fi
unset _zsh_plugins_dir _zsh_plugins_missing

# zoxide — 必ず .zshrc の末尾で初期化する。後続にコードがあると zoxide が
# "detected a possible configuration issue" 警告を出すため（zoxide 公式指示）。
# 新しい設定を足すときは、この zoxide ブロックより前に追加すること。
if ! command -v zoxide >/dev/null 2>&1; then
    echo "Warning: zoxide is not installed" >&2
else
    eval "$(zoxide init zsh --cmd cd)"
    # zoxide の "no match found" / "you are already in the only match" を抑制し、
    # 未マッチ時は builtin cd にフォールバック（標準的な "no such file or directory" を出す）
    function __zoxide_z() {
        if (( $# == 0 )); then
            \builtin cd ~
        elif (( $# == 1 )) && { [[ -d "$1" ]] || [[ "$1" = '-' ]] || [[ "$1" =~ ^[-+][0-9]+$ ]]; }; then
            \builtin cd "$1"
        elif (( $# == 2 )) && [[ "$1" = "--" ]]; then
            \builtin cd "$2"
        else
            \builtin local result
            if result="$(\command zoxide query --exclude "$(\builtin pwd -L)" -- "$@" 2>/dev/null)" && [[ -n "$result" ]]; then
                \builtin cd "$result"
            elif \builtin cd -- "$@" 2>/dev/null; then
                :
            else
                \builtin print -u2 "cd: no such file or directory: $*"
                return 1
            fi
        fi
    }
fi


# Unity CLI
[ -f "$HOME/.unity/env" ] && . "$HOME/.unity/env"

# Lean / elan (AlphaInsiders formal spike)
export PATH="$HOME/.elan/bin:$PATH"

# opencode
export PATH="$HOME/.opencode/bin:$PATH"

# >>> grok installer >>>
export PATH="$HOME/.grok/bin:$PATH"
# <<< grok installer <<<

# Added by Antigravity CLI installer
export PATH="$HOME/.local/bin:$PATH"

# Unity CLI: インストーラは次の行と完全に一致する行がないと無条件の読込を追記するため、行を残して直前で存在を確かめる
[ -f "/Users/kawasetakumi/.unity/env" ] && \
. "/Users/kawasetakumi/.unity/env"

export PATH=/Users/kawasetakumi/.tiup/bin:$PATH


# Added by Antigravity CLI installer
export PATH="/home/coil398/.local/bin:$PATH"
