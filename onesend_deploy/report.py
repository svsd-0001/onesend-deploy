"""Offline and GitHub reports. Only closed vocabularies, counts and commit IDs leave here."""

import re
from collections import Counter

_PATHS = {
    "base/base": ("Base", "Base → Base"),
    "head/head": ("Head", "Head → Head"),
    "base/head": ("Deploy", "Base → Head"),
    "head/base": ("Rollback", "Head → Base"),
}
_ISSUES = {
    "duplicate": "duplicate",
    "conflict": "conflict",
    "key_changed": "key changed",
    "body_changed": "body changed",
    "collision": "key collision",
    "wrong_receipt": "wrong receipt",
    "lost": "lost",
    "missing_control": "missing control",
}
_COLUMNS = ("Case", "Start → Retry", "Timeout", "Writes", "Control", "Status", "Result")
_LIMIT = 12


def _sha(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-f0-9]{40}(?:[a-f0-9]{24})?", value):
        raise ValueError("Expected a full commit ID")
    return value


def _count(number):
    if type(number) is not int or number < 0:
        raise ValueError("Expected a nonnegative integer")
    return str(number)


def _paths(rows):
    totals = Counter(row["path"] for row in rows)
    failed = Counter(row["path"] for row in rows if row["issues"])
    for path, (name, transition) in _PATHS.items():
        yield name, transition, failed[path], totals[path]


def _cells(row):
    # Unknown issue codes must neither leak into the report nor count as a pass.
    labels = dict.fromkeys(_ISSUES.get(code, "other failure") for code in row["issues"])
    return (
        _count(row["case"]),
        _PATHS[row["path"]][1],
        {"before": "Before", "after": "After"}[row["fault"]],
        _count(row["accepted"]),
        _count(row["control"]),
        _count(row["status"]),
        ", ".join(labels) or "pass",
    )


def markdown(report: dict) -> str:
    """Bound the Actions summary even for a run with many failing examples."""
    base, head = (_sha(report[key])[:12] for key in ("base", "head"))
    verdict = {"fail": "FAIL", "pass": "PASS"}[report["verdict"]]
    failed, total = _count(report["failed"]), _count(report["total"])
    lines = [
        f"## OneSend Deploy · {verdict} · {failed}/{total} failed",
        "",
        f"Base `{base}` · Head `{head}`",
        "",
        "| Path | Start → Retry | Failed | Total |",
        "| --- | --- | ---: | ---: |",
    ]
    rows = report["rows"]
    for name, transition, failures, count in _paths(rows):
        lines.append(f"| {name} | {transition} | {failures} | {count} |")
    if report["failed"]:
        lines += [
            "",
            "### Failures",
            "",
            "| " + " | ".join(_COLUMNS) + " |",
            "| ---: | --- | --- | ---: | ---: | ---: | --- |",
        ]
        shown = 0
        for row in rows:
            if row["issues"]:
                lines.append("| " + " | ".join(_cells(row)) + " |")
                shown += 1
                if shown == _LIMIT:
                    break
        if report["failed"] > shown:
            lines += ["", f"Showing {shown} of {failed} failures."]
    lines += [
        "",
        "Timeout is relative to the first write. Each operation and its independent "
        "control must commit once. The receiver is simulated.",
    ]
    return "\n".join(lines) + "\n"


_CSS = """
:root { --ink:#171717; --paper:#f5f0dc; --flag:#f0442e; --rule:#55544d }
* { box-sizing:border-box }
body { margin:0; color:var(--paper); background:var(--ink);
  font:16px/1.5 ui-monospace,"DejaVu Sans Mono",monospace }
main { width:min(94%,72rem); margin:clamp(1rem,5vw,4rem) auto }
header, .paths { display:grid; border:1px solid var(--paper) }
header { grid-template-columns:1fr auto; background:var(--paper); color:var(--ink) }
h1, .verdict { margin:0; font-size:clamp(1.25rem,4vw,2.4rem); line-height:1;
  letter-spacing:-.05em; padding:clamp(1rem,3vw,2rem) }
.verdict { color:var(--paper); background:var(--ink); letter-spacing:.04em }
.fail, .bad strong { background:var(--flag); color:var(--ink) }
h2 { font-size:1.15rem; margin:2rem 0 1rem }
dl { font-size:.875rem; display:grid; grid-template-columns:auto 1fr;
  gap:.25rem 1rem; margin:1.25rem 0 1.75rem }
dt { font-weight:bold; text-transform:uppercase }
dd { margin:0; overflow-wrap:anywhere }
.paths { grid-template-columns:repeat(4,1fr); gap:1px; background:var(--paper) }
article { background:var(--ink); padding:1rem }
article b { display:block; font-size:1.1rem }
article span { display:block; font-size:.875rem; margin:.1rem 0 1rem }
strong { display:inline-block; padding:.15rem .4rem; background:var(--paper);
  color:var(--ink); font-size:.875rem }
p { font:1rem/1.55 system-ui,sans-serif; max-width:76ch }
label { cursor:pointer; font-size:.875rem }
input { accent-color:var(--flag); margin:0 .6rem 1.2rem 0; width:1rem; height:1rem;
  vertical-align:middle }
input:checked ~ .scroll tr.ok { display:none }
:focus-visible { outline:3px solid var(--flag); outline-offset:3px }
.scroll { overflow:auto }
table { width:100%; text-align:left; font-size:.875rem; border-collapse:collapse }
th, td { padding:.75rem; border-bottom:1px solid var(--rule) }
th { background:var(--paper); color:var(--ink); white-space:nowrap }
td:nth-child(2) { white-space:nowrap }
td:last-child { min-width:11rem }
tr.bad td:first-child { box-shadow:inset 4px 0 var(--flag) }
footer { margin-top:1.5rem; font-size:.85rem }
footer b { color:var(--ink); background:var(--paper); padding:.2rem .4rem }
footer em { font-style:normal; background:var(--flag); padding:.2rem .35rem; margin:0 .2rem }
@media (max-width:45rem) {
  .paths { grid-template-columns:repeat(2,1fr) }
  article { padding:.75rem }
  article span, strong { font-size:.8rem }
  th,td { padding:.55rem }
}
@media (max-width:23rem) {
  header,.paths { grid-template-columns:1fr }
}
@media print {
  :root { --ink:white; --paper:black; --flag:black; --rule:#888 }
  main { width:100%; margin:0 }
  input,label { display:none }
  input:checked ~ .scroll tr.ok { display:table-row }
  .scroll { overflow:visible }
  th,td { padding:.25rem; font-size:9pt }
  tr { break-inside:avoid }
  th,strong,header { color:black; background:white }
  .verdict, .bad strong { color:black; background:white; border:1px solid black }
}
"""


def _render_row(row):
    cls = "bad" if row["issues"] else "ok"
    cells = "".join(f"<td>{value}</td>" for value in _cells(row))
    return f'<tr class="{cls}">{cells}</tr>'


def html(report: dict) -> str:
    """Return a self-contained, script-free report with every case."""
    base, head = (_sha(report[key]) for key in ("base", "head"))
    verdict = {"fail": "FAIL", "pass": "PASS"}[report["verdict"]]
    failed, total = _count(report["failed"]), _count(report["total"])
    rows = report["rows"]
    cards = []
    for name, transition, failures, count in _paths(rows):
        cls = "bad" if failures else "ok"
        cards.append(
            f'<article class="{cls}"><b>{name}</b><span>{transition}</span>'
            f"<strong>{failures}/{count} failed</strong></article>"
        )
    toggle = ""
    if 0 < report["failed"] < report["total"]:
        toggle = (
            '<input type="checkbox" id="filter">'
            '<label for="filter">Show failures only</label>'
        )
    headings = "".join(f'<th scope="col">{label}</th>' for label in _COLUMNS)
    body = "\n".join(map(_render_row, rows))
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">
<title>OneSend Deploy · {verdict} · {base[:12]} → {head[:12]}</title>
<style>{_CSS}</style>
</head>
<body>
<main>
<header><h1>OneSend Deploy</h1><b class="verdict {verdict.lower()}">{verdict}</b></header>
<dl><dt>Base</dt><dd>{base}</dd><dt>Head</dt><dd>{head}</dd></dl>
<div class="paths">{"".join(cards)}</div>
<h2 id="cases">{failed} of {total} checks failed</h2>
<p>The first attempt times out before or after a write. The retry must keep its key and body.
The receiver must record one write for the operation and one for a separate control
with the same input.</p>
{toggle}
<div class="scroll" role="region" aria-labelledby="cases" tabindex="0">
<table aria-label="Retry checks"><thead><tr>{headings}</tr></thead>
<tbody>{body}</tbody></table>
</div>
<footer><b>SV<em>#</em>SD</b> · Simulated receiver · Status is the retry response.</footer>
</main>
</body>
</html>
"""
