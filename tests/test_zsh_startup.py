"""(AI-assisted) Exercise the real completion and prompt modules in a private home."""

import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest

MODULES = Path(__file__).resolve().parents[1] / 'zsh/.config/zsh/zshrc.d'
THEME = '''version = 3
[secondary_prompt]
template = "❯❯ "

[transient_prompt]
background = "transparent"
foreground = "#123456"
template = "❯ "

[[blocks]]
type = "prompt"
alignment = "left"
[[blocks.segments]]
type = "text"
style = "plain"
template = "test"
'''


@unittest.skipUnless(shutil.which('zsh'), 'requires Zsh')
class Startup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        self.cache = self.home / 'cache/zsh'
        self.cache.mkdir(parents=True)
        self.theme = self.home / '.config/ohmyposh/config.toml'
        self.theme.parent.mkdir(parents=True)
        self.theme.write_text(THEME)

    def run_shell(self, code):
        env = dict(HOME=str(self.home), XDG_CACHE_HOME=str(self.cache.parent),
                   XDG_DATA_HOME=str(self.home / 'data'), MODULES=str(MODULES),
                   PATH='/usr/bin:/bin', LANG='C.UTF-8', TERM='xterm-kitty')
        result = subprocess.run(['zsh', '-f', '-c', 'setopt extendedglob\n' + code],
                                capture_output=True, text=True, cwd=self.home, env=env, timeout=45)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_daily_audit_can_reuse_an_unchanged_dump(self):
        check = '''
source "$MODULES/20-completion.zsh"
(( ${#_comps} > 0 )) && [[ -n ${_comps[git]} ]]
'''
        self.run_shell(check)
        dump, = [p for p in self.cache.glob('zcompdump-*') if p.suffix != '.zwc']
        content = dump.read_bytes()
        earlier = time.time() - 48 * 3600
        os.utime(dump, (earlier, earlier))
        self.run_shell(check)
        self.assertGreater(dump.stat().st_mtime, time.time() - 60)
        self.assertEqual(content, dump.read_bytes())
        mtime = dump.stat().st_mtime_ns
        self.run_shell(check)
        self.assertEqual(mtime, dump.stat().st_mtime_ns)

    @unittest.skipUnless(shutil.which('oh-my-posh'), 'requires Oh My Posh')
    def test_palette_change_and_dynamic_fallback(self):
        self.theme.with_suffix('.new').write_text(THEME.replace('#123456', '#efbf6d'))
        self.theme.with_suffix('.dynamic').write_text(THEME.replace('❯ ', '{{ .Code }} '))
        self.run_shell(r'''
_zsh_cache_source() { : }
source "$MODULES/60-prompt.zsh"
(( $+functions[_omp_precmd] )) || exit 6
[[ ${functions[_omp_zle-line-init]} == *'_omp_transient_prompt'* ]] || exit 0
original=$_omp_transient_prompt
[[ -n $original && $original == "$(oh-my-posh print transient --shell=zsh)" ]] || exit 1
mv "$POSH_CONFIG:r.new" "$POSH_CONFIG" || exit 2
_zsh_omp_refresh_secondary
[[ $_omp_transient_prompt != "$original" && $_omp_transient_prompt == "$(oh-my-posh print transient --shell=zsh)" ]] || exit 3
mv "$POSH_CONFIG:r.dynamic" "$POSH_CONFIG" || exit 4
_zsh_omp_refresh_secondary
[[ -z $_omp_transient_prompt ]]
''')


if __name__ == '__main__':
    unittest.main()
