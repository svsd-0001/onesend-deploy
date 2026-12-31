"""Exercise the actual Python and Node adapter processes with small local fixtures."""

import os
from pathlib import Path
import shutil
import tempfile
import textwrap
import unittest
from unittest.mock import patch

from onesend_deploy import worker


class WorkerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def write(self, name, source):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(source), encoding="utf-8")

    def invoke(self, name, batch=None, timeout=15):
        if batch is None:
            batch = [{"intent": "A", "input": {}}]
        with patch.dict(os.environ, {"OSD_TEST_PARENT": "fixture", "GITHUB_OUTPUT": "fixture"}):
            return worker.run(self.root, name, batch, timeout, "Check")

    def test_isolated_import_environment_logs_and_files(self):
        self.write("app/helper.py", "PREFIX = 'receipt/'")
        self.write("app/my adapter.py", """
            import os
            from pathlib import Path
            import sys
            from helper import PREFIX

            print("::error::adapter output")
            print("adapter diagnostics", file=sys.stderr)
            assert os.environ["ONESEND_TEST"] == "1"
            assert "OSD_TEST_PARENT" not in os.environ and "GITHUB_OUTPUT" not in os.environ
            with Path("seen").open("x") as stream:
                stream.write("created in the worker")

            def prepare(intent, payload):
                return {"id": intent, "input": payload}

            def request(job):
                return {"key": PREFIX + job["id"], "body": job["input"]}
        """)
        payload = {"title": "Заказ 42", "items": [None, False, 2]}
        expected = {"key": "receipt/A", "body": payload}
        name = "app/my adapter.py"
        result, = self.invoke(name, [{"intent": "A", "input": payload}])
        self.assertEqual(result["request"], expected)
        self.assertEqual(self.invoke(name, [{"resume": result["job"]}]), [expected])
        self.assertFalse((self.root / "seen").exists())

    def test_src_import_uses_the_current_snapshot(self):
        self.write("checks/adapter.py", """
            from onesend_fixture import PREFIX
            def prepare(intent, payload):
                return {"id": intent}
            def request(job):
                return {"key": PREFIX + job["id"], "body": {}}
        """)
        for prefix in ("old/", "new/"):
            self.write("src/onesend_fixture/__init__.py", f"PREFIX = {prefix!r}")
            row, = self.invoke("checks/adapter.py", [{"resume": {"id": "42"}}])
            self.assertEqual(row["key"], prefix + "42")

    def test_mutable_requests_cannot_rewrite_jobs_or_earlier_results(self):
        self.write("adapter.py", """
            response = {}
            def prepare(intent, payload):
                return {"id": intent}
            def request(job):
                response.update(key=job.pop("id"), body={})
                return response
        """)
        rows = self.invoke("adapter.py", [
            {"intent": "B", "input": {}}, {"resume": {"id": "A"}}
        ])
        self.assertEqual(rows, [
            {"job": {"id": "B"}, "request": {"key": "B", "body": {}}},
            {"key": "A", "body": {}},
        ])

    def test_python_non_string_keys_rejected_before_json_coercion(self):
        for stage in ("job", "request", "resume"):
            with self.subTest(stage=stage):
                self.write("bad.py", f"""
                    bad = {{"rows": [{{1: "first", "1": "second"}}]}}
                    def prepare(intent, payload):
                        return bad if {stage!r} == "job" else {{}}
                    def request(job):
                        return {{"key": "key", "body": bad if {stage!r} != "job" else {{}}}}
                """)
                batch = [{"resume": {}}] if stage == "resume" else None
                with self.assertRaisesRegex(worker.CheckError, "adapter failed"):
                    self.invoke("bad.py", batch)

    def test_failure_does_not_expose_adapter_output(self):
        self.write("bad.py", """
            print("::warning::private fixture")
            raise RuntimeError("private exception")
        """)
        with self.assertRaisesRegex(worker.CheckError, "Check: adapter failed") as failure:
            self.invoke("bad.py")
        self.assertNotIn("private", str(failure.exception))

    def test_successful_process_with_missing_result_is_an_error(self):
        self.write("partial.py", """
            import sys
            print("[]", file=sys.__stdout__)
            raise SystemExit(0)
        """)
        with self.assertRaisesRegex(worker.CheckError, "every requested result"):
            self.invoke("partial.py")

    def test_timeout(self):
        self.write("slow.py", "import time\ntime.sleep(30)")
        with self.assertRaisesRegex(worker.CheckError, "timed out"):
            self.invoke("slow.py", timeout=1)

    def test_invalid_or_missing_adapter(self):
        for name in ("", "missing.py", "wrong.txt", "../test.py", "a\\test.py",
                     "bad\x00.py", str(self.root / "absolute.py")):
            with self.subTest(name=name), self.assertRaises(worker.CheckError):
                self.invoke(name)

    @unittest.skipUnless(shutil.which("node"), "Node unavailable")
    def test_async_node_logs_and_frozen_job(self):
        self.write("agent.mjs", """
            console.log("::warning::adapter output");
            if (process.env.ONESEND_TEST !== "1" || process.env.OSD_TEST_PARENT ||
                process.env.GITHUB_OUTPUT) throw Error("unexpected environment");
            export async function prepare(intent, input) { return { intent, input }; }
            export async function request(job) {
                const key = job.intent;
                delete job.intent;
                return { key, body: job.input };
            }
        """)
        body = {"id": "9007199254740993", "n": 2**53 - 1}
        rows = self.invoke("agent.mjs", [
            {"intent": "B", "input": body}, {"resume": {"intent": "A", "input": body}}
        ])
        self.assertEqual(rows, [
            {"job": {"intent": "B", "input": body}, "request": {"key": "B", "body": body}},
            {"key": "A", "body": body},
        ])

    @unittest.skipUnless(shutil.which("node"), "Node unavailable")
    def test_node_unsafe_integers_fail_even_if_input_would_be_ignored(self):
        self.write("adapter.cjs", """
            module.exports = {
                prepare: (intent, input) => ({ intent }),
                request: job => ({ key: job.intent, body: job.large ? {n: 2 ** 53} : {} })
            };
        """)
        for row in ({"intent": "A", "input": {"numbers": [2**53 + 1]}},
                    {"resume": {"intent": "A", "large": True}}):
            with self.subTest(row=row), self.assertRaisesRegex(worker.CheckError, "adapter failed"):
                self.invoke("adapter.cjs", [row])
