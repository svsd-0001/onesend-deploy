"""Run trusted request builders out of process. This is not a sandbox."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile


class CheckError(Exception):
    """No verdict. A check that did not run must never pass."""


LIMIT = 4 * 1024 * 1024


def encode(value) -> bytes:
    return json.dumps(value, allow_nan=False, ensure_ascii=False, separators=(",", ":")).encode()


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON field")
    return obj


def decode(raw: bytes):
    if len(raw) > LIMIT:
        raise CheckError("JSON exceeds the 4 MiB limit. Reduce the fixture batch.")
    try:
        value = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
        encode(value)  # Reject lone surrogates, infinities and NaN.
        return value
    except (ValueError, RecursionError, OverflowError):
        raise CheckError("Expected finite UTF-8 JSON with unique field names.") from None


def _command(adapter: str) -> list[str]:
    path = Path(adapter)
    if not adapter or path.is_absolute() or ".." in path.parts or "\\" in adapter or "\x00" in adapter:
        raise CheckError("Adapter must be a relative file inside the selected scope.")
    if path.suffix == ".py":
        return [sys.executable, "-IB", str(Path(__file__).with_name("_worker.py")), adapter]
    if path.suffix in {".js", ".cjs", ".mjs"}:
        return ["node", "--max-old-space-size=96", "--v8-pool-size=1",
                str(Path(__file__).with_name("_worker.mjs")), adapter]
    raise CheckError("Choose a .py, .js, .cjs or .mjs adapter.")


def run(root: Path, adapter: str, batch: list, timeout: int, step: str) -> list:
    cmd = _command(adapter)
    if not (root / adapter).is_file():
        raise CheckError(f"{step}: adapter missing. Commit the file in both revisions.")
    raw = encode(batch)
    if len(raw) > LIMIT:
        raise CheckError(f"{step}: worker input exceeds 4 MiB. Reduce the fixture batch.")
    env = {"PATH": os.environ.get("PATH", os.defpath), "LANG": "C.UTF-8",
           "TZ": "UTC", "ONESEND_TEST": "1"}
    # Discard user logs, never copy them to CI commands or the step summary.
    # A temporary file keeps accidental output out of the parent process heap.
    try:
        with tempfile.TemporaryFile() as output, tempfile.TemporaryDirectory() as fresh:
            # Keep source-local caches and files from leaking between calls.
            shutil.copytree(root, fresh, dirs_exist_ok=True)
            with subprocess.Popen(cmd, cwd=fresh, env=env, stdin=subprocess.PIPE, stdout=output,
                                  stderr=subprocess.DEVNULL, start_new_session=True) as process:
                try:
                    process.communicate(input=raw, timeout=timeout)
                except subprocess.TimeoutExpired:
                    if os.name == "posix":
                        try:
                            os.killpg(process.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                    else:
                        process.kill()
                    process.wait()
                    raise CheckError(f"{step}: adapter timed out.") from None
                if process.returncode:
                    raise CheckError(f"{step}: adapter failed. Check imports, prepare and request.")
            output.seek(0)
            rows = decode(output.read(LIMIT + 1))
    except OSError:
        raise CheckError(f"{step}: cannot start worker. Check runtime and adapter path.") from None
    if not isinstance(rows, list) or len(rows) != len(batch):
        raise CheckError(f"{step}: adapter did not produce every requested result.")
    return rows
