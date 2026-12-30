"""Black-box checks with real Git commits, clean processes and no provider."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from onesend_deploy import cli, engine, git, worker

HERE = Path(__file__).resolve().parents[1]
SECRET = "fixture-only-never-in-reports"
PAYLOAD = {"to": "nobody@example.invalid", "text": SECRET}
LEGACY = """
from local_keys import namespace

def prepare(intent, payload):
    return {"id": intent, "saved": {"key": namespace + intent, "body": payload}}

def request(job):
    return {"key": namespace + job["id"], "body": job["saved"]["body"]}
"""
SAFE = LEGACY[:LEGACY.index("def request")] + """
def request(job):
    return job["saved"]
"""
COUNTER = """
count = 0

def prepare(intent, payload):
    global count
    count += 1
    return {"key": str(count), "body": payload}

def request(job):
    return job
"""
BAD_SCHEMA = SAFE.replace('return job["saved"]', 'return job["renamed"]')
CHANGE = LEGACY.replace('job["saved"]["body"]', '{"template": namespace}')
STABLE_KEY = CHANGE.replace('namespace + job["id"]', 'job["id"]')


class Repo(unittest.TestCase):
    @classmethod
    def git(cls, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        return subprocess.check_output(
            ["git", "-c", "user.name=Tester", "-c", "user.email=t@example.invalid", *args],
            cwd=cls.root, env=env, text=True,
        ).strip()

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.git("init", "-q", "-b", "main")
        app = cls.root / "mail"
        app.mkdir()
        for rev in ("v1", "v2"):
            for name, code in {
                "frozen": SAFE, "drift": LEGACY, "template": STABLE_KEY,
                "partial": LEGACY if rev == "v1" else SAFE,
                "counter": COUNTER, "invalid": BAD_SCHEMA,
            }.items():
                (app / f"{name}.py").write_text(code)
            (app / "local_keys.py").write_text(f'namespace = "{rev}/"\n')
            if rev == "v2":
                (app / "new.py").write_text(SAFE)
            cls.git("add", "mail")
            cls.git("commit", "-qm", rev)
        cls.base = cls.git("rev-parse", "HEAD~1")
        cls.head = cls.git("rev-parse", "HEAD")
        # A dirty working tree must not be used, even for imported helper modules.
        (app / "local_keys.py").write_text("raise RuntimeError('not committed')\n")
        (app / "frozen.py").unlink()

    def compare(self, name, inputs=None):
        return engine.compare(self.root, self.base, "HEAD", name + ".py",
                              [PAYLOAD] if inputs is None else inputs, scope="mail")


class Replay(Repo):
    def test_symmetric_controls_and_two_cases(self):
        report = self.compare("frozen", [PAYLOAD, {"i": ["é", False, 42]}])
        self.assertEqual((self.base, self.head), (report["base"], report["head"]))
        self.assertEqual((16, 0, "pass"), (report["total"], report["failed"], report["verdict"]))
        self.assertEqual(len({(r["path"], r["case"], r["fault"]) for r in report["rows"]}), 16)
        for row in report["rows"]:
            self.assertEqual((1, 1, 200, []), (row["accepted"], row["control"], row["status"], row["issues"]))

    def test_key_drift_only_fails_across_commits(self):
        report = self.compare("drift")
        self.assertEqual(report["failed"], 4)
        for row in report["rows"]:
            mixed = row["path"] in ("base/head", "head/base")
            double = mixed and row["fault"] == "after"
            self.assertEqual(row["accepted"], 2 if double else 1)
            self.assertEqual(row["status"], 200)
            self.assertEqual(row["key_changed"], mixed)
            self.assertEqual("duplicate" in row["issues"], double)
            self.assertEqual("key_changed" in row["issues"], mixed)
            self.assertFalse(row["body_changed"])

    def test_repair_only_in_new_worker_does_not_cover_rollback(self):
        report = self.compare("partial")
        self.assertEqual([r["path"] for r in report["rows"] if r["issues"]], ["head/base"] * 2)

    def test_changed_template(self):
        report = self.compare("template")
        self.assertEqual(report["failed"], 4)
        for row in report["rows"]:
            mixed = row["path"] in ("base/head", "head/base")
            conflict = mixed and row["fault"] == "after"
            self.assertEqual(row["status"], 409 if conflict else 200)
            self.assertEqual(row["accepted"], 1)
            self.assertEqual(row["body_changed"], mixed)
            self.assertEqual("conflict" in row["issues"], conflict)
            self.assertNotIn("duplicate", row["issues"])

    def test_counter_restarts_before_the_control(self):
        report = self.compare("counter")
        self.assertEqual(report["failed"], 8)
        for row in report["rows"]:
            self.assertIn("collision", row["issues"])
            self.assertIn("wrong_receipt", row["issues"])
            self.assertIn("lost" if row["fault"] == "before" else "missing_control", row["issues"])

    def test_no_vacuous_success(self):
        for inputs in ([], 1, {}, [1], [None], [{}] * 33):
            with self.subTest(inputs=inputs), self.assertRaises(worker.CheckError):
                self.compare("frozen", inputs)
        for timeout in (0, 121, True):
            with self.assertRaises(worker.CheckError):
                engine.compare(self.root, "HEAD^", "HEAD", "a.py", [{}], timeout=timeout)
        with self.assertRaises(worker.CheckError):
            engine.compare(self.root, "HEAD", self.head, "mail/frozen.py", [{}])
        with self.assertRaises(git.SnapshotError):
            engine.compare(self.root, "no-such-ref", "HEAD", "mail/frozen.py", [{}])

    def test_missing_and_incompatible_adapter(self):
        for name in ("new", "invalid"):
            with self.subTest(name=name), self.assertRaises(worker.CheckError):
                self.compare(name)

    def test_json_is_structural_and_type_sensitive(self):
        req = lambda obj: engine._request({"key": "id", "body": obj}, "test")
        self.assertEqual(req({"a": 1, "b": "é"}), req({"b": "é", "a": 1}))
        self.assertNotEqual(req({"a": 1}), req({"a": True}))
        self.assertNotEqual(req({"a": [1, 2]}), req({"a": [2, 1]}))

    def test_invalid_requests(self):
        for key in (" ", None, 1, "x" * 257):
            with self.assertRaises(worker.CheckError):
                engine._request({"key": key, "body": {}}, "test")
        for value in (None, {}, {"key": "x", "body": []}, {"key": "y", "body": {}, "more": 1}):
            with self.assertRaises(worker.CheckError):
                engine._request(value, "test")

    def test_json_refuses_corrupt_input(self):
        for value in (b'{"n":1, "n":2}', b'NaN', b'1e9999', b'\xff', b'"\\ud800"'):
            with self.assertRaises(worker.CheckError):
                worker.decode(value)
        with self.assertRaises(worker.CheckError):
            worker.decode(b"x" * (worker.LIMIT + 1))

    def test_cli_writes_all_formats_redacted_and_preserves_existing_reports(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            source = path / "payloads"
            source.write_text(json.dumps([PAYLOAD]))
            out = path / "reports"
            args = ["--base", self.base, "--head", "HEAD", "--repo", str(self.root),
                    "--adapter", "mail/drift.py", "--payloads", str(source), "--out", str(out)]
            log = io.StringIO()
            with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
                self.assertEqual(cli.main(args), 1)
                self.assertEqual({p.name for p in out.iterdir()}, {"summary.md", "report.json", "report.html"})
                self.assertEqual(json.loads((out / "report.json").read_text())["failed"], 4)
                for f in out.iterdir():
                    self.assertNotIn(SECRET, f.read_text())
                    self.assertNotIn("op-0001", f.read_text())
                with self.assertRaises(worker.CheckError):
                    cli.save(self.compare("frozen"), out, "overwrite")
                source.write_text("[]")
                self.assertEqual(cli.main(args), 2)
            self.assertNotIn(SECRET, log.getvalue())


class Action(Repo):
    def invoke(self, directory, adapter, base):
        values = {
            "OSD_BASE": base, "OSD_HEAD": self.head, "OSD_SCOPE": "mail",
            "OSD_ADAPTER": adapter, "OSD_TIMEOUT": "15", "OSD_PAYLOADS": "",
            "RUNNER_TEMP": str(directory), "GITHUB_WORKSPACE": str(self.root),
            "GITHUB_OUTPUT": str(directory / "out"), "GITHUB_STEP_SUMMARY": str(directory / "sum"),
        }
        run = subprocess.run([sys.executable, "-IB", str(HERE / "action.py")],
                             env={**os.environ, **values}, cwd=self.root, capture_output=True, text=True)
        self.assertEqual(run.stderr, "")
        outputs = dict(line.split("=", 1) for line in (directory / "out").read_text().splitlines())
        return run.returncode, outputs, (directory / "sum").read_text()

    def test_action_success_and_failure(self):
        for adapter, code, count in (("frozen.py", 0, 0), ("drift.py", 1, 4)):
            with self.subTest(adapter=adapter), tempfile.TemporaryDirectory() as tmp:
                rc, fields, summary = self.invoke(Path(tmp), adapter, self.base)
                self.assertEqual(rc, code)
                self.assertEqual(fields["failed"], str(count))
                self.assertEqual(fields["total"], "8")
                self.assertEqual(fields["base-sha"], self.base)
                self.assertEqual(fields["head-sha"], self.head)
                self.assertEqual(fields["verdict"], "fail" if code else "pass")
                self.assertIn("OneSend Deploy", summary)
                self.assertTrue((Path(fields["report-dir"]) / "report.html").is_file())

    def test_action_bad_range_is_error(self):
        for ref in ("", "0" * 40, self.head, "missing"):
            with self.subTest(ref=ref), tempfile.TemporaryDirectory() as tmp:
                rc, fields, summary = self.invoke(Path(tmp), "frozen.py", ref)
                self.assertEqual((rc, fields), (2, {"verdict": "error"}))
                self.assertIn("ERROR", summary)
