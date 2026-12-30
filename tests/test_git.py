"""Git tests use two local commits. No remote, checkout or credentials required."""

import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from onesend_deploy import git


class GitTests(unittest.TestCase):
    @classmethod
    def command(cls, *args, stdin=None):
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        return subprocess.check_output(
            ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *args],
            cwd=cls.repo, env=env, text=True, input=stdin,
        ).strip()

    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.repo = Path(tmp.name)
        cls.command("init", "-q", "-b", "main")
        app = cls.repo / "app"
        app.mkdir()
        (app / ".gitattributes").write_text("adapter.py export-ignore\ninfo export-subst\n")
        (app / "adapter.py").write_text("old\n")
        (app / "info").write_bytes(b"$Format:%H$\n")
        (app / "empty").touch()
        (app / "two words").write_bytes(b"\x00\xff\r\n" * 17000)
        (cls.repo / "app-extra").write_text("unrelated\n")
        cls.command("add", ".")
        cls.command("update-index", "--chmod=+x", "app/adapter.py")
        cls.command("commit", "-qm", "base")
        cls.a = cls.command("rev-parse", "HEAD")
        cls.command("tag", "-a", "initial", "-m", "annotated")
        (app / "adapter.py").write_text("new\n")
        cls.command("add", "app/adapter.py")
        cls.command("commit", "-qm", "head")
        cls.b = cls.command("rev-parse", "HEAD")
        cls.command("branch", "clash", cls.b)
        cls.command("tag", "clash", cls.a)
        (app / "adapter.py").write_text("workspace\n")
        (app / "untracked").touch()
        # A local replace ref must not change the bytes exported for the old commit.
        cls.command("replace", cls.a, cls.b)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dest = Path(tmp.name) / "snapshot"

    def test_commit_ids(self):
        for ref, sha in [
            ("HEAD", self.b), ("HEAD~1", self.a), ("main", self.b), ("initial", self.a),
            ("refs/heads/main", self.b), (self.a, self.a), (self.b[:12], self.b),
        ]:
            with self.subTest(ref=ref):
                self.assertEqual(git.resolve(self.repo, ref), sha)

    def test_invalid_ref_hidden(self):
        blob = self.command("rev-parse", "HEAD:app/info")
        for ref in ["", "--help", "A..B", "HEAD:app/info", "x\x00y", "x\ny", "missing-token", blob]:
            with self.subTest(ref=ref), self.assertRaises(git.SnapshotError) as error:
                git.resolve(self.repo, ref)
            if ref:
                self.assertNotIn(ref, str(error.exception))

    def test_ambiguous_tag_and_branch(self):
        with self.assertRaises(git.SnapshotError):
            git.resolve(self.repo, "clash")
        self.assertEqual(git.resolve(self.repo, "refs/heads/clash"), self.b)
        self.assertEqual(git.resolve(self.repo, "refs/tags/clash"), self.a)

    def test_export_matches_committed_bytes(self):
        for sha, expected in ((self.a, b"old\n"), (self.b, b"new\n")):
            root = self.dest / sha
            git.materialize(self.repo, sha, root)
            app = root / "app"
            self.assertEqual((app / "adapter.py").read_bytes(), expected)
            self.assertEqual((app / "info").read_bytes(), b"$Format:%H$\n")
            self.assertEqual((app / "empty").read_bytes(), b"")
            self.assertEqual((app / "two words").read_bytes(), b"\x00\xff\r\n" * 17000)
            self.assertFalse((app / "untracked").exists())
            self.assertFalse((root / ".git").exists())
        self.assertTrue((self.dest / self.a / "app/adapter.py").stat().st_mode & 0o100)
        self.assertEqual((self.repo / "app/adapter.py").read_text(), "workspace\n")
        self.assertEqual(self.command("rev-parse", "HEAD"), self.b)

    def test_scope_and_existing_empty_directory(self):
        self.dest.mkdir()
        with patch.dict(os.environ, GIT_DIR=str(self.dest)):
            git.materialize(self.repo, self.b, self.dest, "app")
        self.assertEqual((self.dest / "adapter.py").read_bytes(), b"new\n")
        self.assertFalse((self.dest / "app-extra").exists())
        self.assertFalse((self.dest / "app").exists())

    def test_wrong_scope_does_not_export_other_files(self):
        for scope in ("", "app/../app", "/app", "app/info", "missing", ".git", "*", "app\\path"):
            with self.subTest(scope=scope), self.assertRaises(git.SnapshotError):
                git.materialize(self.repo, self.b, self.dest, scope)
            self.assertFalse(self.dest.exists())

    def test_reject_tree_id_and_short_commit(self):
        for value in (self.b[:10], self.command("rev-parse", "HEAD^{tree}")):
            with self.assertRaises(git.SnapshotError):
                git.materialize(self.repo, value, self.dest)

    def test_nonempty_destination_is_unchanged(self):
        self.dest.mkdir()
        (self.dest / "keep").touch()
        with self.assertRaises(git.SnapshotError):
            git.materialize(self.repo, self.a, self.dest)
        self.assertEqual(list(self.dest.iterdir()), [self.dest / "keep"])

    def test_reject_nonregular_entries_only_in_selected_scope(self):
        # Build isolated objects without changing the working tree or index.
        app = self.command("rev-parse", "HEAD:app")
        blob = self.command("rev-parse", "HEAD:app/info")
        for entry in (f"120000 blob {blob}", f"160000 commit {self.b}"):
            tree = self.command("mktree", stdin=f"040000 tree {app}\tapp\n{entry}\tspecial\n")
            sha = self.command("commit-tree", tree, "-m", "special")
            with self.assertRaisesRegex(git.SnapshotError, "Symlinks and submodules"):
                git.materialize(self.repo, sha, self.dest / sha)
            git.materialize(self.repo, sha, self.dest / sha, "app")

    def test_bounds_checked_before_writes(self):
        for name in ("_MAX_FILES", "_MAX_BYTES", "_MAX_LISTING"):
            with patch.object(git, name, 1), self.assertRaises(git.SnapshotError):
                git.materialize(self.repo, self.b, self.dest)
            self.assertFalse(self.dest.exists())


if __name__ == "__main__":
    unittest.main()
