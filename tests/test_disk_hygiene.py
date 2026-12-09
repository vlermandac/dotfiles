"""Exercise cleanup boundaries without touching the user's caches or Docker."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'disk-hygiene/.local/bin/disk-hygiene'


class HygieneTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix='disk-hygiene-test-'))
        self.bin = self.root / 'bin'
        self.bin.mkdir()
        self.cache = self.root / 'cache'
        self.cache.mkdir()
        self.calls = self.root / 'calls'
        self.env = dict(os.environ, PATH=f'{self.bin}:/usr/bin',
                        XDG_STATE_HOME=str(self.root / 'state'),
                        XDG_CACHE_HOME=str(self.cache), XDG_DATA_HOME=str(self.root),
                        TEST_CALLS=str(self.calls), TEST_UV_CACHE=str(self.cache),
                        TEST_WRITER='0', TEST_LOCKED='0')
        mocks = {
            'uv': '''if [ "$1 $2" = 'cache dir' ]; then echo "$TEST_UV_CACHE"; exit; fi
printf 'uv %s\\n' "$*" >> "$TEST_CALLS"
case " $* " in *' --force '*) echo 'Removed unused cache entries'; exit 0;; esac
[ "$TEST_LOCKED" = 0 ] || exit 1
echo 'Removed unused cache entries'
''',
            'docker': 'printf "docker %s\\n" "$*" >> "$TEST_CALLS"\necho "Total reclaimed space: 1MB"\n',
            'du': 'printf "100\\t%s/a/b\\n100\\t%s/a\\n300\\t%s\\n" "${!#}" "${!#}" "${!#}"\n',
            'df': 'echo "Size Avail"\ncase "$*" in *size,avail*) echo "100 10";; *) echo 10;; esac\n',
            'notify-send': 'echo notification >> "$TEST_CALLS"\n',
            'pgrep': '[ "$TEST_WRITER" = 0 ] || echo "$PPID"\n',
        }
        for name, body in mocks.items():
            script = self.bin / name
            script.write_text('#!/bin/bash\n' + body)
            script.chmod(0o755)

    def run_script(self, *args):
        return subprocess.run(['/usr/bin/zsh', '-f', str(SCRIPT), *args], env=self.env,
                              capture_output=True, text=True, timeout=90)

    def test_dry_run_does_not_prune_notify_or_write_state(self):
        result = self.run_script('--dry-run')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('DRY RUN: uv cache prune', result.stdout)
        self.assertIn('DRY RUN: would notify', result.stdout)
        self.assertFalse(self.calls.exists())
        self.assertFalse((self.root / 'state').exists())

    def test_real_run_has_only_allowed_prunes_and_logs_growth(self):
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        calls = self.calls.read_text().splitlines()
        self.assertEqual(calls, [
            'uv cache prune --ci --no-config',
            'docker builder prune --force --filter until=168h',
            'docker image prune --force', 'notification'])
        self.assertTrue((self.root / 'state/disk-hygiene/sizes.tsv').exists())
        sizes = (self.root / 'state/disk-hygiene/sizes.tsv').read_text()
        self.assertIn(f'100\t{self.cache}/a\n', sizes)
        self.assertIn('/Workspace/a/b\n', sizes)
        self.assertNotIn('300\t', sizes)
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('Growth since previous successful run', result.stdout)
        self.assertIn('Total reclaimed space: 1MB', (self.root / 'state/disk-hygiene/runs.log').read_text())

    def test_locked_cache_without_writers_can_force(self):
        self.env['TEST_LOCKED'] = '1'
        result = self.run_script()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('uv cache prune --ci --force --no-config', self.calls.read_text())

    def test_unrecognized_process_prevents_force_but_docker_continues(self):
        self.env.update(TEST_LOCKED='1', TEST_WRITER='1')
        result = self.run_script()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertNotIn('uv cache prune --ci --force', self.calls.read_text())
        self.assertIn('uv prune deferred', result.stdout)
        self.assertIn('docker image prune --force', self.calls.read_text())

    def test_unknown_argument_has_no_side_effects(self):
        result = self.run_script('--everything')
        self.assertEqual(result.returncode, 2)
        self.assertFalse(self.calls.exists())


if __name__ == '__main__':
    unittest.main(verbosity=2)
