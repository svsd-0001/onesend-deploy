"""Local command and file interface shared with GitHub Actions."""

import argparse
import json
from pathlib import Path
import sys

from . import __version__, engine, git, report, worker


def evaluate(repo, base, head, adapter, scope, payloads, timeout):
    inputs = [{"to": "buyer@example.invalid", "text": "Order 42"}]
    if payloads:
        with Path(payloads).open("rb") as stream:
            inputs = worker.decode(stream.read(worker.LIMIT + 1))
    return engine.compare(Path(repo), base, head, adapter, inputs, scope=scope, timeout=timeout)


def save(result, folder, summary):
    folder.mkdir(parents=True, exist_ok=True)
    if folder.is_symlink() or any(folder.iterdir()):
        raise worker.CheckError("Use a new or empty output directory.")
    for name, content in (
        ("report.json", json.dumps(result, indent=2) + "\n"),
        ("summary.md", summary),
        ("report.html", report.html(result)),
    ):
        with (folder / name).open("x", encoding="utf-8") as file:
            file.write(content)


def diagnostic(exc):
    if isinstance(exc, (worker.CheckError, git.SnapshotError)):
        return str(exc)
    if isinstance(exc, OSError):
        return "Cannot read fixtures or write reports. Check paths and permissions."
    return "Invalid input. Check paths, timeout and JSON values."


ERRORS = (worker.CheckError, git.SnapshotError, OSError, ValueError, RecursionError, OverflowError)


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="onesend-deploy", description="Replay a request across two committed revisions."
    )
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("--base", required=True, help="first local commit or ref")
    parser.add_argument("--head", required=True, help="second local commit or ref")
    parser.add_argument("--adapter", required=True, help="request builder inside both snapshots")
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="Git repository")
    parser.add_argument("--scope", default=".", help="tracked directory to export")
    parser.add_argument("--payloads", type=Path, help="local JSON file with 1–32 objects")
    parser.add_argument("--timeout", type=int, default=15, help="seconds per worker (1–120)")
    parser.add_argument("--out", type=Path, help="new or empty directory for JSON, HTML and Markdown")
    args = vars(parser.parse_args(argv))
    output = args.pop("out")
    try:
        result = evaluate(**args)
        summary = report.markdown(result)
        if output:
            save(result, output, summary)
        print(summary)
        return int(bool(result["failed"]))
    except ERRORS as exc:
        print("OneSend Deploy · ERROR · " + diagnostic(exc), file=sys.stderr)
        return 2
