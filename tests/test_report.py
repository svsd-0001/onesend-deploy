"""Public output contains synthetic counts and findings only."""

from html.parser import HTMLParser
import unittest

from onesend_deploy.report import html, markdown


def fixture(issues=(), cases=1):
    rows = []
    for case in range(1, cases + 1):
        for path in ("base/base", "head/head", "base/head", "head/base"):
            for fault in ("before", "after"):
                flags = list(issues) if path == "head/base" and fault == "after" else []
                rows.append(dict(
                    case=case, path=path, fault=fault, issues=flags,
                    key_changed="key_changed" in flags, body_changed="body_changed" in flags,
                    accepted=2 if "duplicate" in flags else 1,
                    control=0 if "missing_control" in flags else 1,
                    status=409 if "conflict" in flags else 200,
                ))
    return dict(schema=1, base="a" * 40, head="b" * 40, rows=rows,
                failed=cases if issues else 0, total=len(rows),
                verdict="fail" if issues else "pass")


class Page(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.tags = []
        self.rows = []
        self.feed(source)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        if tag == "tr" and "class" in dict(attrs):
            self.rows.append(dict(attrs)["class"])


class ReportTest(unittest.TestCase):
    def test_pass(self):
        report = fixture()
        page = html(report)
        summary = markdown(report)
        self.assertIn("0 of 8 checks failed", page)
        self.assertIn(report["base"], page)
        self.assertIn(report["head"], page)
        self.assertIn("PASS", summary)
        self.assertNotIn("### Failures", summary)
        self.assertIn("| Deploy | Base → Head | 0 | 2 |", summary)
        parsed = Page(page)
        self.assertEqual(["ok"] * 8, parsed.rows)
        self.assertFalse(set(parsed.tags).intersection({"input", "script", "iframe", "img", "link"}))

    def test_rollback_failure_includes_direction_and_writes(self):
        report = fixture(["key_changed", "duplicate"])
        page = html(report)
        summary = markdown(report)
        self.assertIn("FAIL", summary)
        self.assertIn("| Rollback | Head → Base | 1 | 2 |", summary)
        self.assertIn("Head → Base | After | 2 | 1 | 200 | key changed, duplicate", summary)
        self.assertIn("key changed, duplicate", page)
        self.assertIn("Show failures only", page)
        self.assertEqual(Page(page).rows, ["ok"] * 7 + ["bad"])

    def test_large_matrix_keeps_all_html_rows_and_bounds_summary(self):
        report = fixture(["conflict", "body_changed"], 30)
        summary = markdown(report)
        self.assertEqual(summary.count("409 | conflict, body changed"), 12)
        self.assertIn("Showing 12 of 30 failures", summary)
        self.assertLess(len(summary.encode()), 4096)
        self.assertEqual(len(Page(html(report)).rows), 240)

    def test_control_and_before_write(self):
        report = fixture()
        report.update(verdict="fail", failed=1)
        report["rows"][0].update(control=0, issues=["missing_control", "collision"])
        self.assertIn("Before | 1 | 0 | 200 | missing control, key collision", markdown(report))

    def test_unknown_issue_and_raw_payload_are_never_rendered(self):
        raw = "</style><script>1</script>\n::warning::\n[secret](https://example.invalid)"
        report = fixture([raw])
        report["body"] = raw
        report["rows"][0].update(body=raw, key=raw, error=raw)
        for render in (html, markdown):
            result = render(report)
            self.assertNotIn(raw, result)
            self.assertNotIn("example.invalid", result)
            self.assertNotIn("<script>", result)
            self.assertIn("other failure", result)

    def test_invalid_commit_or_count_cannot_be_interpolated(self):
        for render in (html, markdown):
            for field in ("base", "head", "total", "failed"):
                report = fixture()
                report[field] = "a" * 40 + "\n::warning::"
                with self.subTest(render=render, field=field), self.assertRaises(ValueError):
                    render(report)
