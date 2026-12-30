"""Read exact, committed blobs from a local Git repository."""

from __future__ import annotations

import os
import re
import subprocess
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import Timer
from typing import BinaryIO


class SnapshotError(Exception):
    """The selected Git input could not be exported completely."""


_MAX_FILES = 10_000
_MAX_BYTES = 128 * 1024 * 1024
_MAX_LISTING = 8 * 1024 * 1024
_TIMEOUT = 30
_OID = re.compile(r"[a-f0-9]{40}(?:[a-f0-9]{24})?")


@contextmanager
def _git(
    repo: Path, args: list[str], failure: str, request: bytes = b"", *, strict: bool = False
) -> Iterator[BinaryIO]:
    # Pin all reads to the given repository. No replacement objects or lazy network fetches.
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_ALLOW_PROTOCOL="", GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0")
    command = ["git", "--no-replace-objects", "--literal-pathspecs", *args]
    # The batch request is small. A seekable input avoids deadlocking on two full pipes.
    try:
        with tempfile.TemporaryFile() as source:
            source.write(request)
            source.seek(0)
            with subprocess.Popen(
                command, cwd=repo, env=env, stdin=source, stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT if strict else subprocess.DEVNULL,
            ) as child:
                assert child.stdout is not None
                timer = Timer(_TIMEOUT, child.kill)
                timer.start()
                try:
                    yield child.stdout
                    if child.wait():
                        raise SnapshotError(failure)
                finally:
                    timer.cancel()
                    if child.poll() is None:
                        child.kill()
                    timer.join()
    except OSError:
        raise SnapshotError("Check Git, the repository directory and snapshot write access.") from None


def resolve(repo: Path, ref: str) -> str:
    """Resolve a local branch, tag or revision to a full commit ID."""
    if (
        not isinstance(ref, str) or not ref or ref.startswith("-") or ".." in ref
        or any(c.isspace() or c in "\x00:{}\\*?[" for c in ref)
    ):
        raise SnapshotError("Expected one local Git revision.")
    failure = "Missing or ambiguous commit. Fetch both revisions and use exact SHAs."
    # Git can exit successfully while warning that a short name refers to both a
    # branch and a tag. Accept only the bare object ID, without such a warning.
    args = ["-c", "core.warnAmbiguousRefs=true", "rev-parse", "--verify",
            "--end-of-options", ref + "^{commit}"]
    with _git(repo, args, failure, strict=True) as stream:
        result = stream.read(66).rstrip(b"\n").decode("ascii", "replace")
        if not _OID.fullmatch(result):
            raise SnapshotError(failure)
    return result


def _relative(path: str) -> bool:
    return (
        isinstance(path, str)
        and not any(c in path for c in ":\x00\\")
        and all(part.lower() not in ("", ".", "..", ".git") for part in path.split("/"))
    )


def _manifest(repo: Path, sha: str, scope: str) -> list[tuple[str, bytes, int, bool]]:
    args = ["ls-tree", "-rlz", "--full-tree", sha, "--"]
    if scope != ".":
        args.append(scope)
    with _git(repo, args, "Cannot read the committed tree.") as stream:
        raw = stream.read(_MAX_LISTING + 1)
        if len(raw) > _MAX_LISTING or raw.count(b"\0") > _MAX_FILES:
            raise SnapshotError("Snapshot has too many paths. Select a smaller scope.")
    if not raw:
        raise SnapshotError("No tracked files in scope. Check the directory in both commits.")

    prefix = "" if scope == "." else scope + "/"
    entries = []
    total = 0
    for line in raw.removesuffix(b"\0").split(b"\0"):
        meta, name = line.split(b"\t", 1)
        mode, kind, oid, size = meta.split()
        if mode not in (b"100644", b"100755") or kind != b"blob":
            raise SnapshotError("Symlinks and submodules are unsupported. Narrow the scope.")
        name = os.fsdecode(name)
        if not name.startswith(prefix):
            raise SnapshotError("Scope must name a tracked directory.")
        path = name.removeprefix(prefix)
        if not _relative(path):
            raise SnapshotError("Unsupported snapshot path. Narrow the scope.")
        if not size.isdigit():
            raise SnapshotError("Blob missing. Use a complete local checkout.")
        total += int(size)
        if total > _MAX_BYTES:
            raise SnapshotError("Snapshot exceeds the byte limit. Select a smaller scope.")
        entries.append((path, oid, int(size), mode == b"100755"))
    return entries


def materialize(repo: Path, sha: str, dest: Path, scope: str = ".") -> None:
    """Export a commit or subdirectory into an absent or empty directory."""
    if not isinstance(sha, str) or not _OID.fullmatch(sha) or resolve(repo, sha) != sha:
        raise SnapshotError("Expected a complete commit ID.")
    if scope != "." and not _relative(scope):
        raise SnapshotError("Use a repository-relative directory as scope.")
    entries = _manifest(repo, sha, scope)
    try:
        if dest.is_symlink() or (dest.exists() and (not dest.is_dir() or any(dest.iterdir()))):
            raise SnapshotError("Snapshot directory must be empty.")
        dest.mkdir(parents=True, exist_ok=True)
    except OSError:
        raise SnapshotError("Cannot create the snapshot directory.") from None

    # cat-file bypasses export-ignore, export-subst, smudge filters and line-ending conversion.
    request = b"".join(oid + b"\n" for _, oid, _, _ in entries)
    failure = "Incomplete blob data. Use a complete local checkout."
    with _git(repo, ["cat-file", "--batch"], failure, request) as stream:
        for path, oid, size, executable in entries:
            if stream.readline(100) != oid + b" blob " + str(size).encode() + b"\n":
                raise SnapshotError(failure)
            target = dest / path
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as file:
                remaining = size
                while remaining:
                    data = stream.read(min(remaining, 64 * 1024))
                    if not data:
                        raise SnapshotError(failure)
                    file.write(data)
                    remaining -= len(data)
            if executable:
                target.chmod(0o755)
            if stream.read(1) != b"\n":
                raise SnapshotError(failure)
        if stream.read(1):
            raise SnapshotError(failure)
