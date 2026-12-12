# ~/.config/zsh/zshrc.d/20-completion.zsh

# Completion paths
if [[ -d /opt/homebrew/share/zsh/site-functions ]]; then
  fpath=(/opt/homebrew/share/zsh/site-functions $fpath)
fi

if [[ -d /usr/local/share/zsh/site-functions ]]; then
  fpath=(/usr/local/share/zsh/site-functions $fpath)
fi

# Linux common paths
if [[ -d /usr/share/zsh/site-functions ]]; then
  fpath=(/usr/share/zsh/site-functions $fpath)
fi

if [[ -d /usr/share/zsh/vendor-completions ]]; then
  fpath=(/usr/share/zsh/vendor-completions $fpath)
fi

# Extra completion dirs if installed
if [[ -d /opt/homebrew/share/zsh-completions ]]; then
  fpath=(/opt/homebrew/share/zsh-completions $fpath)
fi

if [[ -d /usr/local/share/zsh-completions ]]; then
  fpath=(/usr/local/share/zsh-completions $fpath)
fi

if [[ -d /usr/share/zsh-completions ]]; then
  fpath=(/usr/share/zsh-completions $fpath)
fi

# Cached lazy-autoloaded completions (uv / uvx)
_zsh_comp_cache_dir="$XDG_CACHE_HOME/zsh/completions"
_zsh_comp_dirty=0
[[ -d "$_zsh_comp_cache_dir" ]] || mkdir -p "$_zsh_comp_cache_dir"
if [[ -n "${commands[uv]:-}" ]]; then
  if [[ ! -r "$_zsh_comp_cache_dir/_uv" || "${commands[uv]}" -nt "$_zsh_comp_cache_dir/_uv" ]]; then
    uv generate-shell-completion zsh >| "$_zsh_comp_cache_dir/_uv.tmp.$$" 2>/dev/null \
      && mv -f "$_zsh_comp_cache_dir/_uv.tmp.$$" "$_zsh_comp_cache_dir/_uv" \
      && _zsh_comp_dirty=1 \
      || rm -f "$_zsh_comp_cache_dir/_uv.tmp.$$"
  fi
fi
if [[ -n "${commands[uvx]:-}" ]]; then
  if [[ ! -r "$_zsh_comp_cache_dir/_uvx" || "${commands[uvx]}" -nt "$_zsh_comp_cache_dir/_uvx" ]]; then
    uvx --generate-shell-completion zsh >| "$_zsh_comp_cache_dir/_uvx.tmp.$$" 2>/dev/null \
      && mv -f "$_zsh_comp_cache_dir/_uvx.tmp.$$" "$_zsh_comp_cache_dir/_uvx" \
      && _zsh_comp_dirty=1 \
      || rm -f "$_zsh_comp_cache_dir/_uvx.tmp.$$"
  fi
fi
fpath=("$_zsh_comp_cache_dir" $fpath)
unset _zsh_comp_cache_dir

zmodload -i zsh/complist
autoload -Uz compinit
_zcompdump="$XDG_CACHE_HOME/zsh/zcompdump-$ZSH_VERSION"
if (( ! _zsh_comp_dirty )) && [[ -r "$_zcompdump" && -n "$_zcompdump"(#qN.mh-24) ]]; then
  compinit -C -d "$_zcompdump"
else
  # (AI-assisted) A successful audit of an unchanged dump leaves its mtime
  # untouched. Renew it once so the next shell can use the 24-hour fast path.
  if compinit -d "$_zcompdump" && [[ -f "$_zcompdump" && -z "$_zcompdump"(#qN.mh-24) ]]; then
    touch -c -- "$_zcompdump"
  fi
fi
if [[ -r "$_zcompdump" && ( ! -r "${_zcompdump}.zwc" || "$_zcompdump" -nt "${_zcompdump}.zwc" ) ]]; then
  { zcompile "$_zcompdump" } &!
fi
unset _zcompdump _zsh_comp_dirty

if [[ -r "$XDG_DATA_HOME/google-cloud-sdk/completion.zsh.inc" ]]; then
  source "$XDG_DATA_HOME/google-cloud-sdk/completion.zsh.inc"
fi

# custom workaround for: uv run <python-file>
_uv_run_mod() {
  if [[ "$words[2]" == "run" && "$words[CURRENT]" != -* ]]; then
    _arguments '*:filename:_files'
  else
    (( $+functions[_uv] )) || autoload -Uz _uv
    _uv "$@"
  fi
}

(( $+commands[uv] && $+functions[compdef] )) && compdef _uv_run_mod uv

# menu behavior
zstyle ':completion:*:*:*:*:*' menu select
zstyle ':completion:*' list-colors ''
zstyle ':completion:*' group-name ''
zstyle ':completion:*' verbose yes
zstyle ':completion:*' use-cache on
zstyle ':completion:*' cache-path "$XDG_CACHE_HOME/zsh/.zcompcache"

# matching:
# - case insensitive
# - partial / substring-like matching
zstyle ':completion:*' matcher-list \
  'm:{[:lower:][:upper:]}={[:upper:][:lower:]}' \
  'r:|=*' \
  'l:|=* r:|=*'

# Nice completion for directories
zstyle ':completion:*' squeeze-slashes true
zstyle ':completion:*' special-dirs true

# Process list with ps for kill completion
zstyle ':completion:*:*:*:*:processes' command 'ps -u $USER -o pid,%cpu,tty,cputime,cmd'
