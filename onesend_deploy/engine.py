"""Offline receiver and cross-commit request replay."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile

from . import git, worker
from .worker import CheckError


def _request(value, step):
    if (not isinstance(value, dict) or set(value) != {"key", "body"}
            or not isinstance(value["key"], str) or not value["key"].strip()
            or len(value["key"]) > 256 or not isinstance(value["body"], dict)):
        raise CheckError(f"{step}: expected key (1–256 characters) and body (object).")
    # JSON object order is immaterial. Preserve array order, booleans and numbers.
    return value["key"], json.dumps(value["body"], sort_keys=True, allow_nan=False)


def _check(first, retry, control, fault):
    """Run a single A, B, late A history against a fresh receiver."""
    ledger = {}
    writes = {"A": 0, "B": 0}
    issues = []

    def accept(owner, envelope):
        key, body = envelope
        if key not in ledger:
            ledger[key] = (body, owner, len(ledger) + 1)
            writes[owner] += 1
        previous, creator, receipt = ledger[key]
        if creator != owner:
            issues.append("collision")
        if previous != body:
            issues.append("conflict")
            return 409, None
        if creator != owner:
            issues.append("wrong_receipt")
        return 200, receipt

    # Both timeouts are indistinguishable to the client. Only the receiver
    # knows whether A's first request committed.
    if fault == "after":
        accept("A", first)
    accept("B", control)
    status, _ = accept("A", retry)
    if first[0] != retry[0]:
        issues.append("key_changed")
    if first[1] != retry[1]:
        issues.append("body_changed")
    if first[0] == control[0]:
        issues.append("collision")
    if writes["A"] > 1:
        issues.append("duplicate")
    if not writes["A"]:
        issues.append("lost")
    if not writes["B"]:
        issues.append("missing_control")
    return {
        "fault": fault, "accepted": writes["A"], "control": writes["B"], "status": status,
        "key_changed": first[0] != retry[0], "body_changed": first[1] != retry[1],
        "issues": list(dict.fromkeys(issues)),
    }


def _prepared(value, step):
    if not isinstance(value, dict) or not isinstance(value.get("job"), dict):
        raise CheckError(f"{step}: prepare must return a JSON object.")
    return value["job"], _request(value.get("request"), step)


def _start(root, adapter, inputs, timeout, side):
    batch = [{"intent": f"op-{i:04d}-a", "input": p} for i, p in enumerate(inputs, 1)]
    step = f"Prepare {side}"
    return [_prepared(r, step) for r in worker.run(root, adapter, batch, timeout, step)]


def compare(repo: Path, base: str, head: str, adapter: str, inputs: list, *,
            scope: str = ".", timeout: int = 15) -> dict:
    """Compare two commits from a local checkout. No network fetches."""
    if not isinstance(inputs, list) or not 1 <= len(inputs) <= 32 or not all(
        isinstance(payload, dict) for payload in inputs
    ):
        raise CheckError("Supply a JSON array with 1–32 objects.")
    if type(timeout) is not int or not 1 <= timeout <= 120:
        raise CheckError("Timeout must be 1–120 seconds per process.")
    worker.decode(worker.encode(inputs))
    shas = {"base": git.resolve(repo, base), "head": git.resolve(repo, head)}
    if shas["base"] == shas["head"]:
        raise CheckError("Base and head resolve to the same commit.")
    rows = []
    with tempfile.TemporaryDirectory(prefix="onesend-") as tmp:
        roots = {side: Path(tmp) / side for side in shas}
        for side in shas:
            git.materialize(repo, shas[side], roots[side], scope)
        first = {s: _start(roots[s], adapter, inputs, timeout, s) for s in shas}
        for src, dst in (("base", "base"), ("head", "head"), ("base", "head"), ("head", "base")):
            path = f"{src}/{dst}"
            # Start B on the fresh target *before* retrying A. Using a control
            # from A's process could hide a per-process counter that resets to 1.
            jobs = []
            for i, (job, _) in enumerate(first[src]):
                jobs.append({"intent": f"op-{i+1:04d}-b", "input": inputs[i]})
                jobs.append({"resume": job})
            replies = worker.run(roots[dst], adapter, jobs, timeout, f"Resume {path}")
            for i, (_, original) in enumerate(first[src]):
                _, control = _prepared(replies[2 * i], path)
                retry = _request(replies[2 * i + 1], path)
                for fault in ("before", "after"):
                    rows.append({"case": i + 1, "path": path, **_check(original, retry, control, fault)})
    failed = sum(bool(row["issues"]) for row in rows)
    return {
        "schema": 1, **shas, "total": len(rows), "failed": failed,
        "verdict": "fail" if failed else "pass", "rows": rows,
    }
