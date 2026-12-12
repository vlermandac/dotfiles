# ~/.config/zsh/zshrc.d/60-prompt.zsh

if [[ -n "${commands[oh-my-posh]:-}" ]]; then
  _oh_my_posh_bin="${commands[oh-my-posh]}"
  _oh_my_posh_theme="${XDG_CONFIG_HOME:-$HOME/.config}/ohmyposh/config.toml"
  _oh_my_posh_cache="$XDG_CACHE_HOME/zsh/init-omp.zsh"
  _oh_my_posh_reload_mark="${XDG_CACHE_HOME:-$HOME/.cache}/oh-my-posh/.zsh-reload-enabled"

  # Remember which theme file this shell started with. Read it before the
  # cache check, so a change in between is caught on the first prompt.
  zmodload -F zsh/stat b:zstat 2>/dev/null
  typeset -g _zsh_omp_theme_file="$_oh_my_posh_theme" _zsh_omp_theme_key=
  typeset -ga _zsh_omp_theme_stat
  # Fields 2, 8 and 10 are inode, size and modification time. The theme
  # updater replaces the file by rename, so the inode changes every time.
  zstat -A _zsh_omp_theme_stat -- "$_zsh_omp_theme_file" 2>/dev/null &&
    _zsh_omp_theme_key="$_zsh_omp_theme_stat[2]:$_zsh_omp_theme_stat[8]:$_zsh_omp_theme_stat[10]"

  # (AI-assisted) Matugen's transient arrow is constant between palette changes.
  # Let Oh My Posh render it once. Dynamic themes retain the normal per-command path.
  _zsh_omp_transient() {
    [[ -r $_zsh_omp_theme_file ]] || return 1
    local theme="$(<"$_zsh_omp_theme_file")" section
    [[ $theme == *$'\n[transient_prompt]\n'* ]] || return
    section=${theme#*$'\n[transient_prompt]\n'}
    section=${section%%$'\n['*}
    [[ $section == $'background = "transparent"\nforeground = "#'[[:xdigit:]](#c6)$'"\ntemplate = "❯ "\n' ]] || return
    POSH_CONFIG="$_zsh_omp_theme_file" "${_omp_executable:-oh-my-posh}" print transient --shell=zsh 2>/dev/null
  }

  if [[ ! -r "$_oh_my_posh_cache" || "${(%):-%x}" -nt "$_oh_my_posh_cache" || "$_oh_my_posh_bin" -nt "$_oh_my_posh_cache" || "$_oh_my_posh_theme" -nt "$_oh_my_posh_cache" ]]; then
    _omp_tmp="${_oh_my_posh_cache}.tmp.$$"
    _omp_sec="$(POSH_CONFIG="$_oh_my_posh_theme" "$_oh_my_posh_bin" print secondary --shell=zsh --eval 2>/dev/null)"
    "$_oh_my_posh_bin" init zsh --strict --print --config "$_oh_my_posh_theme" 2>/dev/null | \
      awk -v sec="$_omp_sec" '
        NR == 1 { sub(/^export POSH_SESSION_ID="[^"]*";[[:space:]]*/, ""); }
        /eval "\$\(\$_omp_executable print secondary --shell=zsh --eval\)"/ { print sec; next }
        { print }
      ' >| "$_omp_tmp"
    if [[ -s "$_omp_tmp" ]]; then
      if [[ "$(<"$_omp_tmp")" == *'PS1=$_omp_transient_prompt'* ]]; then
        _omp_arrow="$(_zsh_omp_transient)" || _omp_arrow=
        print -r -- "_omp_transient_prompt=${(qqqq)_omp_arrow}" >> "$_omp_tmp"
        print -r -- "_zsh_omp_theme_key=${(qqqq)_zsh_omp_theme_key}" >> "$_omp_tmp"
        unset _omp_arrow
      fi
      mv -f "$_omp_tmp" "$_oh_my_posh_cache"
      zcompile "$_oh_my_posh_cache" 2>/dev/null
    else
      rm -f "$_omp_tmp"
    fi
    unset _omp_tmp _omp_sec
    # An open shell re-reads a changed theme only while the oh-my-posh
    # "reload" feature is on. Without it, oh-my-posh keeps the theme it parsed
    # first for the whole session. The feature is a flag in oh-my-posh's own
    # cache. Enabling it again is a no-op, and its order with init is free.
    "$_oh_my_posh_bin" enable reload 2>/dev/null && { : >| "$_oh_my_posh_reload_mark" } 2>/dev/null
  elif [[ ! -r "${_oh_my_posh_cache}.zwc" || "$_oh_my_posh_cache" -nt "${_oh_my_posh_cache}.zwc" ]]; then
    zcompile "$_oh_my_posh_cache" 2>/dev/null
  fi

  # `oh-my-posh cache clear` deletes that cache directory, and the flag with
  # it, while the init cache above stays valid. The marker is in the same
  # directory, so one builtin file test notices the loss. oh-my-posh runs
  # here only when the marker is gone.
  if [[ ! -e "$_oh_my_posh_reload_mark" ]]; then
    "$_oh_my_posh_bin" enable reload 2>/dev/null && { : >| "$_oh_my_posh_reload_mark" } 2>/dev/null
  fi

  export POSH_SESSION_ID="$$-${RANDOM}"
  if [[ -r "$_oh_my_posh_cache" ]]; then
    source "$_oh_my_posh_cache"
  else
    eval "$(oh-my-posh init zsh --strict --config "$_oh_my_posh_theme")"
  fi
  unset _oh_my_posh_bin _oh_my_posh_theme _oh_my_posh_cache _oh_my_posh_reload_mark

  # The main prompt is rendered on every prompt, so it follows a theme change
  # by itself. The secondary (continuation) prompt is baked into the cache
  # above for start-up speed. Refresh it in an open shell when the theme file
  # is replaced. The check is one builtin stat per prompt. oh-my-posh runs
  # only after a change.
  if (( $+builtins[zstat] )); then
    _zsh_omp_refresh_secondary() {
      zstat -A _zsh_omp_theme_stat -- "$_zsh_omp_theme_file" 2>/dev/null || return 0
      local theme_key="$_zsh_omp_theme_stat[2]:$_zsh_omp_theme_stat[8]:$_zsh_omp_theme_stat[10]"
      [[ "$theme_key" == "$_zsh_omp_theme_key" ]] && return 0
      if (( ${+_omp_transient_prompt} )); then
        _omp_transient_prompt="$(_zsh_omp_transient)" || _omp_transient_prompt=
      fi
      local secondary
      secondary="$(POSH_CONFIG="$_zsh_omp_theme_file" "${_omp_executable:-oh-my-posh}" print secondary --shell=zsh --eval 2>/dev/null)"
      # Keep the old prompt when the new theme cannot be rendered.
      [[ "$secondary" == _omp_secondary_prompt=* ]] || return 0
      eval "$secondary"
      _zsh_omp_theme_key="$theme_key"
      PS2=$_omp_secondary_prompt
    }
    # Appended after _omp_precmd, which sets PS2 from the stored value.
    autoload -Uz add-zsh-hook
    add-zsh-hook precmd _zsh_omp_refresh_secondary
  fi
else
  print -P "%F{yellow}[zsh]%f oh-my-posh not found. Install it to enable prompt theming."
fi

if [[ -n "${commands[direnv]:-}" ]]; then
  _zsh_cache_source "$XDG_CACHE_HOME/zsh/init-direnv.zsh" "${commands[direnv]}" direnv hook zsh
fi
