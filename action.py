"""Entry point for the composite action. Never interpolate inputs into shell commands."""
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from onesend_deploy import cli, report, worker  # noqa: E402


def append(channel, content):
    with open(os.environ[channel], "a", encoding="utf-8") as file:
        file.write(content + "\n")


def main():
    env = os.environ
    try:
        base, head = env["OSD_BASE"], env["OSD_HEAD"]
        if not base or not head or not base.strip("0") or not head.strip("0"):
            raise worker.CheckError("Set two commit IDs. A new branch has no previous push.")
        folder = Path(tempfile.mkdtemp(prefix="onesend-", dir=env["RUNNER_TEMP"]))
        result = cli.evaluate(
            env["GITHUB_WORKSPACE"], base, head, env["OSD_ADAPTER"], env["OSD_SCOPE"],
            env["OSD_PAYLOADS"], int(env["OSD_TIMEOUT"]),
        )
        summary = report.markdown(result)
        cli.save(result, folder, summary)
        append("GITHUB_STEP_SUMMARY", summary)
        fields = {"verdict": result["verdict"], "base-sha": result["base"],
                  "head-sha": result["head"], "total": result["total"],
                  "failed": result["failed"], "report-dir": folder}
        for name, value in fields.items():
            append("GITHUB_OUTPUT", f"{name}={value}")
        print(summary)
        return int(bool(result["failed"]))
    except cli.ERRORS as exc:
        reason = cli.diagnostic(exc)
        print(f"::error::OneSend Deploy · {reason}")
        append("GITHUB_STEP_SUMMARY", f"## OneSend Deploy · ERROR\n\n{reason}")
        append("GITHUB_OUTPUT", "verdict=error")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
