# Disk hygiene reference

The `disk-hygiene` Stow package installs `~/.local/bin/disk-hygiene`, a user
service, and a weekly timer. Installation links the units but does not enable
the timer. Enable it once with `systemctl --user enable --now disk-hygiene.timer`. The timer runs on Sunday at noon in local time, with up to 30 minutes
of random delay. `Persistent=true` catches a missed run after the user manager
starts. No root service or sudo is involved.

## Cleanup scope

The script runs these steps sequentially:

- `uv cache prune --ci --no-config` removes unused entries, cached script
  environments, and downloaded wheels. Wheels built from source remain cached.
  Project virtual environments keep working because their files are links or
  copies outside the cache. The cost is that the next `uv sync` downloads its
  wheels again. Plain `uv cache prune` keeps every downloaded wheel that has an
  index entry, so the cache would keep growing. The script respects
  `UV_CACHE_DIR` and the XDG cache directory.
- `docker builder prune --force --filter until=168h` removes old build cache
  from the selected builder.
- `docker image prune --force` removes dangling images. Docker retains images
  referenced by running or stopped containers.

The script never requests container, volume, network, project, or build-output
deletion. System package caches remain the separate system `paccache.timer`'s
responsibility. A remote Docker context changes which daemon these Docker
commands affect. Keep the user service on the intended local Docker context.

## uv lock policy

Every running uv command holds a shared lock on the cache, and pruning needs
the lock alone. A long-running `uv run` service therefore blocks pruning for
as long as it runs. The script first tries a normal prune and waits at most
five seconds for the lock. It retries with `--force` only when every visible
uv process passes all of these checks:

- The process is `uv run`. Any other command, such as `uv sync`, `uv add`,
  `uv pip`, `uv tool`, or `uvx`, defers pruning, because it may be writing to
  the cache.
- The process is at least two minutes old, so its install step has finished.
- Each program it started has a virtual environment outside the cache, or a
  cached environment that passes the check below.
- The process has no open cache file other than `.lock`.

A program started with `uv run --script` has its environment inside the
cache, under `environments-v2`. A forced prune deletes every directory there,
including the one a running program uses. This was tested with uv 0.13.13 in a
throwaway cache: a program with an installed dependency failed its next import
with `ModuleNotFoundError`. The script handles a cached environment in one of
two ways:

- The environment has installed packages, or the script that owns it is not
  the first argument after `uv run --script`. Pruning is deferred, and the log
  names the environment. To let pruning run, give that service a project
  virtual environment or its own `UV_CACHE_DIR`.
- The environment has no installed package. Deleting it removes nothing that
  the program imports. The script prunes, then at once runs
  `uv sync --script` on the same script from the same working directory. It
  then checks that the environment directory exists and logs the result. A
  missing directory is logged as a warning and the run exits nonzero.

An environment that an earlier prune already deleted is recreated and checked
the same way.

The process check repeats immediately before the forced prune. It cannot
serialize a new uv command that starts after the check. Schedule dependency
installs away from the maintenance window. A deferred prune is logged with its
reason, and the service exits with a nonzero status, so
`systemctl --user --failed` shows it. Services are never stopped.

uv documents the cache lock and force option in its
[cache safety reference](https://docs.astral.sh/uv/concepts/cache/#clearing-the-cache).
The `--ci` behavior is described in its
[cache pruning reference](https://docs.astral.sh/uv/concepts/cache/#caching-in-continuous-integration).

## Resource limits and output

Both manual and timer runs use niceness 19 and idle I/O scheduling. Before
each heavy step, the script waits while memory PSI `some avg10` exceeds 15.
After ten minutes of pressure it defers that step. Commands run one at a time
with time limits: 30 minutes for the uv prune, 10 minutes for each Docker
command, and 15 minutes for each directory measurement. The service also has
a 25% CPU quota, a 512 MiB memory high limit, a 1 GiB memory maximum, and a
90-minute timeout. These client limits do not constrain the separately
running Docker daemon.

`--dry-run` prints the proposed commands and performs only size measurements.
It does not prune, notify, create a log, or update a baseline.

Real runs append to `$XDG_STATE_HOME/disk-hygiene/runs.log`, or
`~/.local/state/disk-hygiene/runs.log` by default. Tool-reported reclamation and
the filesystem available-space delta are logged separately. Hardlinks, btrfs
snapshots, and concurrent writes prevent treating that delta as an exact
cleanup total.

Directory measurements cover the first level of the XDG cache and data
directories and of `/var/cache/pacman`, and the second level of `~/Workspace`,
so that a single project is named. They do not follow symlinks or cross
filesystems. An unreadable subdirectory is logged and the other totals are
kept. When `/` has less than 15% available space, the script sends a desktop
notification with up to five growing directories. On the first run it uses
the largest measured directories as a baseline. Notification failures remain
visible in the log.

## Verification

`tests/test_disk_hygiene.py` substitutes uv, Docker, disk measurements, and the
notification command. It tests dry-run side effects, exact prune commands,
growth output, the force guard, and error propagation. The Paru fake-mirror
regression tests are in `tests/test_paru_sample_hook_hint.py`. The `tests`
directory is outside every Stow package, so it is never linked into `$HOME`.
Run each file through `uv` with niceness 19 and idle I/O scheduling:

```sh
nice -n 19 ionice -c3 uv run --no-config --no-project python tests/test_disk_hygiene.py
nice -n 19 ionice -c3 uv run --no-config --no-project python tests/test_paru_sample_hook_hint.py
```
