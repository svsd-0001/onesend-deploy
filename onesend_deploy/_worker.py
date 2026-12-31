"""Child process. One job crosses the deployment boundary as JSON."""
import contextlib
import json
from pathlib import Path
import runpy
import sys


def validate(obj):
    if isinstance(obj, dict):
        for key, val in obj.items():
            if not isinstance(key, str):
                raise TypeError("Only string JSON keys are supported")
            validate(val)
    elif isinstance(obj, list):
        for item in obj:
            validate(item)
    elif obj is not None and not isinstance(obj, (bool, str, float, int)):
        raise TypeError("Expected plain JSON values")


def main():
    adapter = Path(sys.argv[1]).resolve()
    root = Path.cwd()
    paths = [adapter.parent, root]
    # Prefer this revision's src layout over any installed copy.
    if (root / "src").is_dir():
        paths.append(root / "src")
    sys.path[:0] = [str(path) for path in dict.fromkeys(paths)]
    with contextlib.redirect_stdout(sys.stderr):
        module = runpy.run_path(str(adapter))
        prepare, request = module["prepare"], module["request"]
        rows = []
        for example in json.load(sys.stdin):
            if "resume" in example:
                rows.append(request(example["resume"]))
            else:
                job = prepare(example["intent"], example["input"])
                # Freeze exactly what can be reconstructed after a restart.
                validate(job)
                durable = json.dumps(job, allow_nan=False)
                first = request(json.loads(durable))
                rows.append({"job": json.loads(durable), "request": first})
            # A mutable object reused on the next call cannot alter an earlier result.
            validate(rows[-1])
            rows[-1] = json.loads(json.dumps(rows[-1], allow_nan=False))
    json.dump(rows, sys.stdout, allow_nan=False)


if __name__ == "__main__":
    main()
