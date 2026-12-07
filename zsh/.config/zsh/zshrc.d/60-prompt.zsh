# ~/.config/zsh/zshrc.d/60-prompt.zsh

if [[ -n "${commands[oh-my-posh]:-}" ]]; then
  _oh_my_posh_bin="${commands[oh-my-posh]}"
  _oh_my_posh_theme="${XDG_CONFIG_HOME:-$HOME/.config}/ohmyposh/config.toml"
  _oh_my_posh_cache="$XDG_CACHE_HOME/zsh/init-omp.zsh"

  if [[ ! -r "$_oh_my_posh_cache" || "$_oh_my_posh_bin" -nt "$_oh_my_posh_cache" || "$_oh_my_posh_theme" -nt "$_oh_my_posh_cache" ]]; then
    _omp_tmp="${_oh_my_posh_cache}.tmp.$$"
    _omp_sec="$(POSH_CONFIG="$_oh_my_posh_theme" "$_oh_my_posh_bin" print secondary --shell=zsh --eval 2>/dev/null)"
    "$_oh_my_posh_bin" init zsh --strict --print --config "$_oh_my_posh_theme" 2>/dev/null | \
      awk -v sec="$_omp_sec" '
        NR == 1 { sub(/^export POSH_SESSION_ID="[^"]*";[[:space:]]*/, ""); }
        /eval "\$\(\$_omp_executable print secondary --shell=zsh --eval\)"/ { print sec; next }
        { print }
      ' >| "$_omp_tmp"
    if [[ -s "$_omp_tmp" ]]; then
      mv -f "$_omp_tmp" "$_oh_my_posh_cache"
      zcompile "$_oh_my_posh_cache" 2>/dev/null
    else
      rm -f "$_omp_tmp"
    fi
    unset _omp_tmp _omp_sec
  elif [[ ! -r "${_oh_my_posh_cache}.zwc" || "$_oh_my_posh_cache" -nt "${_oh_my_posh_cache}.zwc" ]]; then
    zcompile "$_oh_my_posh_cache" 2>/dev/null
  fi

  export POSH_SESSION_ID="$$-${RANDOM}"
  if [[ -r "$_oh_my_posh_cache" ]]; then
    source "$_oh_my_posh_cache"
  else
    eval "$(oh-my-posh init zsh --strict --config "$_oh_my_posh_theme")"
  fi
  unset _oh_my_posh_bin _oh_my_posh_theme _oh_my_posh_cache
else
  print -P "%F{yellow}[zsh]%f oh-my-posh not found. Install it to enable prompt theming."
fi

if [[ -n "${commands[direnv]:-}" ]]; then
  _zsh_cache_source "$XDG_CACHE_HOME/zsh/init-direnv.zsh" "${commands[direnv]}" direnv hook zsh
fi
