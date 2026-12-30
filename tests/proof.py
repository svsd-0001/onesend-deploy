"""Verify the historical two-commit examples on a real Actions checkout."""

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile


def require(condition, reason):
    if not condition:
        raise SystemExit(reason)


def read(folder):
    for name in ("summary.md", "report.json", "report.html"):
        require((folder / name).is_file(), f"Missing {name}")
    report = json.loads((folder / "report.json").read_text())
    require(report["base"] != report["head"], "Identical commits")
    require(report["total"] == len(report["rows"]) == 16, "Expected 16 checks")
    cells = {(r["case"], r["path"], r["fault"]) for r in report["rows"]}
    expected = {(i, p, f) for i in [1, 2]
                for p in ["base/base", "head/head", "base/head", "head/base"]
                for f in ["before", "after"]}
    require(cells == expected, "Incomplete replay matrix")
    return report


def main():
    env = os.environ
    for name in ("PY_REPORT", "NODE_REPORT"):
        report = read(Path(env[name]))
        require(report["failed"] == 0 and report["verdict"] == "pass", "Stable adapter failed")
        for r in report["rows"]:
            require((r["accepted"], r["control"], r["status"], r["issues"]) == (1, 1, 200, []),
                    "Expected one write for each operation")
        if name == "NODE_REPORT":
            require((report["base"], report["head"]) == (env["BASE"], env["HEAD_SHA"]),
                    "Expected the original and current commits")

    for name, drift, finding in [("key_change", "key_changed", "duplicate"),
                                 ("copy_change", "body_changed", "conflict")]:
        out = Path(tempfile.mkdtemp(prefix=f"onesend-{name}-", dir=env["RUNNER_TEMP"]))
        run = subprocess.run([
            sys.executable, "-B", "-m", "onesend_deploy", "--base", env["BASE"],
            "--head", env["HEAD_SHA"], "--scope", "examples", "--adapter", name + ".py",
            "--payloads", "examples/payloads.json", "--out", str(out),
        ])
        require(run.returncode == 1, f"{name} must return 1, got {run.returncode}")
        report = read(out)
        require((report["base"], report["head"]) == (env["BASE"], env["HEAD_SHA"]),
                "Unexpected commits")
        require(report["failed"] == 8 and report["verdict"] == "fail", "Expected 8 violations")
        for row in report["rows"]:
            cross = row["path"] in ("base/head", "head/base")
            after = cross and row["fault"] == "after"
            expected = ([drift] if cross else []) + ([finding] if after else [])
            require(sorted(row["issues"]) == sorted(expected),
                    f"{name} missed {row['path']} {row['fault']}")
            require(row["control"] == 1, "Independent request lost")
            require(row["accepted"] == (2 if finding == "duplicate" and after else 1),
                    "Wrong write count")
            require(row["status"] == (409 if finding == "conflict" and after else 200),
                    "Wrong retry status")
    with open(env["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as file:
        file.write("## Negative controls · PASS\n\n"
                   "Both examples returned exit 1. Both same-version paths stayed clean.\n\n"
                   "| Change | Before write | After write |\n"
                   "| --- | --- | --- |\n"
                   "| Key prefix | 4 key changes | 4 duplicates · 200 |\n"
                   "| Subject | 4 body changes | 4 conflicts · 409 |\n")


if __name__ == "__main__":
    main()
