"""Exercise the installed wheel outside the checkout, including both exit codes for failures."""

from importlib.metadata import version
from importlib.resources import files
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib


BASE = "b48338f66ec8cfc0fbe1f676036f8465e586881d"


def main():
    repo = Path(sys.argv[1]).resolve()
    head = sys.argv[2]
    version_text = tomllib.loads((repo / "pyproject.toml").read_text())["project"]["version"]
    cli = Path(sys.executable).parent / "onesend-deploy"
    assert version("onesend-deploy") == version_text
    assert subprocess.check_output([cli, "--version"], text=True).strip() == version_text
    assert files("onesend_deploy").joinpath("_worker.mjs").is_file()
    print(f"Installed OneSend Deploy {version_text}")
    cmd = [cli, "--repo", repo, "--base", BASE, "--scope", "examples",
           "--payloads", repo / "examples/payloads.json"]
    with tempfile.TemporaryDirectory() as work:
        for adapter, finding in (("receipt.py", None), ("receipt.mjs", None),
                                 ("key_change.py", "duplicate"), ("copy_change.py", "conflict")):
            out = Path(work) / adapter
            run = subprocess.run([*cmd, "--head", head, "--adapter", adapter, "--out", out],
                                 cwd=work, stdout=subprocess.DEVNULL, timeout=60)
            assert run.returncode == int(finding is not None), adapter
            data = json.loads((out / "report.json").read_text())
            assert (data["base"], data["head"]) == (BASE, head)
            assert data["total"] == len(data["rows"]) == 16
            assert data["failed"] == (8 if finding else 0)
            if finding:
                assert sum(finding in row["issues"] for row in data["rows"]) == 4
            for name in ("summary.md", "report.html"):
                assert (out / name).stat().st_size > 0
            print(f"{adapter} · {data['failed']}/16 failed · expected exit {run.returncode}")

        invalid = subprocess.run([*cmd, "--head", BASE, "--adapter", "receipt.py"],
                                 cwd=work, capture_output=True, timeout=15)
        assert invalid.returncode == 2, "Identical commits must produce an error"
        print("Identical commits · expected exit 2")


if __name__ == "__main__":
    main()
