#!/usr/bin/env python3
"""Apply the AUR-malware policy to aur-scan JSON output.

The upstream scanner also reports general package hygiene and provenance
warnings.  Those remain visible in the scanner output but are outside this
gate's malware scope.  Future high/critical codes that are not explicitly
classified are blocked until reviewed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import stat
import sys
import subprocess
import urllib.parse
from pathlib import Path
from typing import Any


SEVERITY_LEVEL = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}
BLOCK_LEVEL = SEVERITY_LEVEL["high"]

# These are package-quality/source-hygiene findings rather than malware
# indicators by themselves.  They are still printed as advisories.  A new
# scanner code is not added here automatically: unknown high/critical codes
# fail closed until reviewed.
ADVISORY_CODES = {
    "CHK-001",
    "CHK-002",
    "CHK-003",
    "CHK-004",
    "CHK-005",
    "CHK-006",
    "CHK-008",
    "FUNC-001",
    "META-001",
    "META-002",
    "META-004",
    "PRIV-002",
    "SRC-001",
    "SRC-005",
    "SRC-006",
    "SRC-007",
    "SRC-008",
}

# Direct malware, payload, persistence, credential-theft, exfiltration,
# command-injection, and malicious privilege behavior indicators.
BLOCK_PREFIXES = (
    "ATOMIC-",
    "BROWSER-",
    "CRED-",
    "CRYPTO-",
    "DEEP-",
    "DLE-",
    "ENV-",
    "EXEC-",
    "EXFIL-",
    "HIDDEN-",
    "INSTALL-",
    "IOC-",
    "OBF-",
    "PASTE-",
    "PERSIST-",
    "SHELL-",
    "TAMPER-",
    "TRUST-",
)
BLOCK_CODES = {
    "DEP-001",
    "DEP-003",
    "META-003",
    "PRIV-001",
    "PRIV-003",
    "PRIV-004",
    "PRIV-005",
    "PRIV-006",
    "PRIV-007",
    "PRIV-008",
    "PROV-001",
    "SRC-002",
    "SRC-003",
    "SRC-004",
    "SRC-009",
    "URL-001",
    "URL-002",
    "URL-003",
}

# Reviewed 2026-10-25: SpliX's REUSE license annotations list "*.timer" as a
# filename glob. They create no timer. Bind this exception to the complete
# reviewed data file, finding code and exact match; never exempt the package,
# all REUSE files, or persistence detections in executable code.
REVIEWED_DATA_FINDINGS = {
    ("PERSIST-002", "REUSE.toml", "d6e1dc4b69fb26484fb511b8b7da600bd0787cb1a8f08e7065251d628211889f"),
}


def is_reviewed_data_finding(finding: dict[str, Any]) -> bool:
    location = finding.get("location")
    metadata = finding.get("metadata")
    if not isinstance(location, dict) or not isinstance(metadata, dict):
        return False
    name = location.get("file")
    if not isinstance(name, str) or finding.get("id") != "PERSIST-002":
        return False
    if metadata.get("matched_text") != ".timer":
        return False
    source = Path(name)
    if source not in (Path("REUSE.toml"), Path.cwd() / "REUSE.toml"):
        return False
    try:
        fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                return False
            digest = hashlib.sha256(handle.read(65537)).hexdigest()
    except OSError:
        return False
    return (finding["id"], source.name, digest) in REVIEWED_DATA_FINDINGS


# EXFIL-001 fires on any curl in a sidecar file, including read-only header
# checks in maintainer update scripts (lib32-openal's update.sh uses curl -Is).
# Waive it only when the file is an unreferenced top-level sidecar, the
# reported line really is in that file, and that curl sends no data.
CURL_UPLOAD = re.compile(
    r"(?:^|\s)(?:-[A-Za-z0-9#:]*[dFTXK]|--(?:data|form|json|upload-file|request"
    r"|post|url-query|config)\S*)"
)


def is_read_only_sidecar_curl(finding: dict[str, Any]) -> bool:
    location = finding.get("location")
    metadata = finding.get("metadata")
    if finding.get("id") != "EXFIL-001" or not isinstance(location, dict) or not isinstance(metadata, dict):
        return False
    if metadata.get("script_kind") != "source sidecar" or metadata.get("in_install_script") is not False:
        return False
    name, line, snippet = location.get("file"), location.get("line"), location.get("snippet")
    if not isinstance(name, str) or not isinstance(line, int) or not isinstance(snippet, str):
        return False
    path = Path(name)
    if not path.is_absolute():
        path = Path.cwd() / path
    if path.parent != Path.cwd() or path.name in ("PKGBUILD", ".SRCINFO") or path.suffix == ".install":
        return False
    try:
        recipe = (Path.cwd() / "PKGBUILD").read_text(encoding="utf-8")
        if path.name in recipe:
            return False
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                return False
            lines = handle.read(1024 * 1024).decode("utf-8").splitlines()
    except (OSError, UnicodeError):
        return False
    if not 1 <= line <= len(lines) or lines[line - 1].strip() != snippet.strip():
        return False
    # Every curl invocation on the line must be free of upload/request flags.
    segments = re.split(r"\bcurl\b", snippet)[1:]
    if not segments:
        return False
    return all(not CURL_UPLOAD.search(re.split(r"[|;&]", segment, maxsplit=1)[0]) for segment in segments)


# BIN-001 claims that a binary was committed with the recipe. aur-scan 2.2.0
# actually discovers every top-level binary, including old downloaded sources.
# An untracked filename alone is NOT enough to waive that finding: require an
# exact strong-checksum match to a remote source in this repository's history.
# All other findings, including BIN-002..005, retain their existing treatment.
CACHE_HISTORY_LIMIT = 128
CACHE_SRCINFO_LIMIT = 2 * 1024 * 1024
CACHE_ARTIFACT_LIMIT = 1024 * 1024 * 1024
CACHE_HASHES = {"sha256sums": ("sha256", 64), "sha512sums": ("sha512", 128), "b2sums": ("blake2b", 128)}


def historical_download_checksums(srcinfo: str, filename: str) -> set[tuple[tuple[str, str], ...]]:
    """Read only literal .SRCINFO data; never source a PKGBUILD or run makepkg."""
    fields: dict[str, list[str]] = {}
    in_base = False
    base_seen = False
    for line in srcinfo.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition(" = ")
        if not sep:
            return set()
        if key == "pkgbase":
            if base_seen:
                return set()
            base_seen = in_base = True
        elif key == "pkgname":
            in_base = False
        elif in_base:
            fields.setdefault(key, []).append(value)
    result: set[tuple[tuple[str, str], ...]] = set()
    for key, sources in fields.items():
        if not re.fullmatch(r"source(?:_[A-Za-z0-9_]+)?", key):
            continue
        suffix = key[len("source"):]
        for index, entry in enumerate(sources):
            alias, delimiter, url = entry.partition("::")
            if not delimiter:
                url = entry
            try:
                parsed = urllib.parse.urlsplit(url)
            except ValueError:
                continue
            if parsed.scheme not in ("https", "http", "ftp") or not parsed.hostname:
                continue
            name = alias if delimiter else parsed.path.rsplit("/", 1)[-1]
            if name != filename or any(c in name for c in "/\\\x00\r\n"):
                continue
            checksums: list[tuple[str, str]] = []
            valid = True
            for field, (algorithm, length) in CACHE_HASHES.items():
                digests = fields.get(field + suffix)
                if digests is None:
                    continue
                if len(digests) != len(sources):
                    valid = False
                    break
                digest = digests[index]
                if digest == "SKIP":
                    continue
                if not re.fullmatch(rf"[a-fA-F0-9]{{{length}}}", digest):
                    valid = False
                    break
                checksums.append((algorithm, digest.lower()))
            if valid and checksums:
                result.add(tuple(checksums))
    return result


class DownloadCacheVerifier:
    """Conservative provenance check for a narrow BIN-001 false positive.

    History is bounded, only the current HEAD's ancestors are consulted, and
    missing/malformed Git or source information fails closed. A name tracked
    now, staged, or ever shipped in this history is never a cache exception.
    """

    def __init__(self) -> None:
        self.root = Path.cwd()
        self.history: list[tuple[str, str]] | None = None

    def git(self, *args: str) -> bytes:
        # Do not let inherited Git redirection variables or fsmonitor hooks
        # substitute another repository or execute repository-configured code.
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        env["GIT_NO_REPLACE_OBJECTS"] = "1"
        env["GIT_CONFIG_GLOBAL"] = os.devnull
        process = subprocess.run(
            ["/usr/bin/git", "--literal-pathspecs", "--no-optional-locks", "-c", "core.fsmonitor=false", "-c", "core.hooksPath=/dev/null", "-C", str(self.root), *args],
            env=env, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            check=True, timeout=10,
        )
        if len(process.stdout) > CACHE_SRCINFO_LIMIT:
            raise ValueError("Git output exceeded provenance limit")
        return process.stdout

    def source_history(self) -> list[tuple[str, str]]:
        if self.history is not None:
            return self.history
        history: list[tuple[str, str]] = []
        commits = self.git("log", f"--max-count={CACHE_HISTORY_LIMIT}", "--format=%H", "HEAD", "--", ".SRCINFO").decode("ascii").splitlines()
        for commit in commits:
            if not re.fullmatch(r"[0-9a-f]{40,64}", commit):
                raise ValueError("invalid commit ID")
            entry = self.git("ls-tree", "-z", commit, "--", ".SRCINFO")
            match = re.fullmatch(rb"100(?:644|755) blob ([0-9a-f]{40,64})\t\.SRCINFO\x00", entry)
            if not match:
                continue
            blob = match[1].decode("ascii")
            size = int(self.git("cat-file", "-s", blob))
            if size > CACHE_SRCINFO_LIMIT:
                continue
            content = self.git("cat-file", "blob", blob).decode("utf-8")
            history.append((commit, content))
        self.history = history
        return history

    def verify(self, finding: dict[str, Any]) -> str | None:
        if finding.get("id") != "BIN-001" or finding.get("severity") != "high":
            return None
        metadata = finding.get("metadata")
        location = finding.get("location")
        if not isinstance(metadata, dict) or not isinstance(location, dict):
            return None
        if metadata.get("installed_by_package") is not False or metadata.get("used_by_build") is not False:
            return None
        name = metadata.get("file")
        filename = location.get("file")
        if not isinstance(name, str) or not isinstance(filename, str) or not name or name in (".", ".."):
            return None
        if any(c in name for c in "/\\\x00\r\n"):
            return None
        path = Path(filename)
        if ".." in path.parts:
            return None
        if not path.is_absolute():
            path = self.root / path
        if path.parent != self.root or path.name != name:
            return None
        try:
            root = self.git("rev-parse", "--show-toplevel").decode().rstrip("\n")
            if root != str(self.root):
                return None
            if self.git("rev-parse", "--is-shallow-repository").strip() != b"false":
                return None
            grafts = self.git("rev-parse", "--git-path", "info/grafts").decode().rstrip("\n")
            if os.path.lexists(grafts):
                return None
            # Do not trust an enclosing unrelated repo or a recipe absent from
            # the current index. Unmerged/staged entries also count as tracked.
            if not self.git("ls-files", "--error-unmatch", "--", "PKGBUILD"):
                return None
            if self.git("ls-files", "--stage", "--", name):
                return None
            if self.git("log", "--full-history", "-1", "--format=%H", "HEAD", "--", name):
                return None
            candidates: dict[tuple[tuple[str, str], ...], str] = {}
            for commit, content in self.source_history():
                for checksum in historical_download_checksums(content, name):
                    # The approved exception requires SHA-256; any other strong
                    # hashes declared for that same source must agree as well.
                    if any(algorithm == "sha256" for algorithm, _ in checksum):
                        candidates.setdefault(checksum, commit)
            if not candidates:
                return None
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as handle:
                before = os.fstat(handle.fileno())
                if not stat.S_ISREG(before.st_mode) or before.st_size > CACHE_ARTIFACT_LIMIT:
                    return None
                if metadata.get("size_bytes") != before.st_size:
                    return None
                hashes = {algorithm: hashlib.new(algorithm) for checksums in candidates for algorithm, _ in checksums}
                total = 0
                while chunk := handle.read(1024 * 1024):
                    total += len(chunk)
                    if total > CACHE_ARTIFACT_LIMIT:
                        return None
                    for digest in hashes.values():
                        digest.update(chunk)
                after = os.fstat(handle.fileno())
                current = path.lstat()
                identity = lambda s: (s.st_dev, s.st_ino, s.st_mode, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
                if identity(before) != identity(after) or identity(after) != identity(current):
                    return None
                if total != before.st_size:
                    return None
                computed = {algorithm: digest.hexdigest() for algorithm, digest in hashes.items()}
                for checksums, commit in candidates.items():
                    if all(computed[algorithm] == digest for algorithm, digest in checksums):
                        algorithms = "+".join(algorithm for algorithm, _ in checksums)
                        return f"{algorithms} matched remote source in {commit[:12]}"
        except (OSError, UnicodeError, ValueError, subprocess.SubprocessError):
            return None
        return None


def load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"cannot read scanner JSON: {exc}") from exc


def print_sample_hook_hint(finding: dict[str, Any]) -> None:
    location = finding.get("location")
    if not isinstance(location, dict) or not isinstance(location.get("file"), str):
        return
    hook = Path(location["file"])
    if not hook.is_absolute():
        hook = Path.cwd() / hook
    if ".." in hook.parts or any(ord(char) < 32 or ord(char) == 127 for char in str(hook)):
        return
    try:
        hook.relative_to(Path.cwd())
    except ValueError:
        return
    mirror = hook.parent.parent
    if hook.parent.name != "hooks" or not hook.name.endswith(".sample"):
        return
    if not ((mirror / "HEAD").is_file() and (mirror / "objects").is_dir() and (mirror / "refs").is_dir()):
        return
    template = Path("/usr/share/git-core/templates/hooks") / hook.name
    print(f"[STATIC POLICY HINT] {hook}: Git never runs .sample files; this finding still blocks.", file=sys.stderr)
    print("  Compare with the current Git template (an older template may differ):", file=sys.stderr)
    print(f"    diff -u -- {shlex.quote(str(template))} {shlex.quote(str(hook))}", file=sys.stderr)
    print("  If review confirms an unused sample, remove that file explicitly and rerun Paru:", file=sys.stderr)
    print(f"    rm -i -- {shlex.quote(str(hook))}", file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("scan_json", type=Path)
    args = parser.parse_args()

    try:
        scan_doc = load_json(args.scan_json)
        findings = scan_doc["findings"]
        if not isinstance(findings, list):
            raise ValueError("scanner findings are not a list")
    except (KeyError, TypeError, ValueError) as exc:
        print(f"[STATIC POLICY BLOCKED] {exc}", file=sys.stderr)
        return 1

    severe: list[dict[str, Any]] = []
    for finding in findings:
        if not isinstance(finding, dict):
            print("[STATIC POLICY BLOCKED] malformed finding record", file=sys.stderr)
            return 1
        severity = str(finding.get("severity", "")).lower()
        if SEVERITY_LEVEL.get(severity, -1) >= BLOCK_LEVEL:
            severe.append(finding)

    if not severe:
        print("[STATIC POLICY] no high-or-critical findings")
        return 0

    blocking: list[dict[str, Any]] = []
    cache_verifier = DownloadCacheVerifier()
    for finding in severe:
        code = str(finding.get("id", ""))
        cache_provenance = cache_verifier.verify(finding)
        if cache_provenance:
            marker = f"advisory (verified untracked download cache; {cache_provenance})"
        elif is_reviewed_data_finding(finding):
            marker = "advisory (reviewed license-data false positive; content hash matched)"
        elif is_read_only_sidecar_curl(finding):
            marker = "advisory (read-only curl in unreferenced maintainer script)"
        elif code in ADVISORY_CODES:
            marker = "advisory (outside malware scope)"
        elif code in BLOCK_CODES or code.startswith(BLOCK_PREFIXES):
            marker = "blocking malware indicator"
            blocking.append(finding)
        else:
            marker = "blocking unclassified high/critical code"
            blocking.append(finding)
        print(
            f"[STATIC POLICY] {marker}: {finding.get('id')} "
            f"({finding.get('severity')}) {finding.get('title', '')}"
        )

    if blocking:
        for finding in blocking:
            print_sample_hook_hint(finding)
        print(
            f"[STATIC POLICY BLOCKED] {len(blocking)} AUR-malware indicator(s).",
            file=sys.stderr,
        )
        return 1

    print("[STATIC POLICY] all high/critical findings are outside AUR-malware scope")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
