"""Local integration checks: no network access, credentials, or real builds."""

import contextlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

CI = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("sync_upstream", CI / "sync-upstream.py")
sync_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sync_module)


def command(directory, *args):
    result = subprocess.run(args, cwd=directory, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if result.returncode:
        print(result.stderr, file=sys.stderr)
        result.check_returncode()
    return result.stdout.strip()


def git(directory, *args):
    return command(directory, "git", *args)


def init(directory):
    directory.mkdir()
    git(directory, "init", "-b", "main")
    git(directory, "config", "user.name", "Pipeline test")
    git(directory, "config", "user.email", "test@example.invalid")


def commit(directory, message):
    git(directory, "add", ".")
    git(directory, "commit", "--allow-empty", "-m", message)
    return git(directory, "rev-parse", "HEAD")


@contextlib.contextmanager
def working_directory(path):
    previous = Path.cwd()
    try:
        os.chdir(path)
        yield
    finally:
        os.chdir(previous)


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="subtle-ci-test-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.source = self.root / "upstream"
        init(self.source)
        (self.source / "package.json").write_text('{"version":"1.0.0"}')
        self.baseline = commit(self.source, "initial release")
        self.state = self.root / "state"
        self.state.mkdir()
        (self.state / "last-successful-build-key").write_text(self.baseline + " " + "a" * 40)
        self.controller = "b" * 40

    def plan(self, size=64):
        output = command(
            self.root, "powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
            "-File", str(CI / "get-pending-builds.ps1"), "-SourceRoot", str(self.source),
            "-StateRoot", str(self.state), "-ControllerSha", self.controller,
            "-BatchSize", str(size),
        )
        return json.loads(output.splitlines()[-1])

    def uploaded(self, sha, controller=None):
        directory = self.state / "successful-builds"
        directory.mkdir(exist_ok=True)
        (directory / (sha + ".json")).write_text(json.dumps({
            "upstream_sha": sha, "controller_sha": controller or self.controller,
        }))

    def test_same_version_merge_commits_and_failed_commit_retry(self):
        first = commit(self.source, "fix without version bump")
        git(self.source, "checkout", "-b", "feature")
        feature = commit(self.source, "feature without version bump")
        git(self.source, "checkout", "main")
        second = commit(self.source, "second fix without version bump")
        git(self.source, "merge", "--no-ff", "feature", "-m", "merge feature")
        tip = git(self.source, "rev-parse", "HEAD")
        self.assertEqual(set(self.plan()), {first, feature, second, tip})
        # Even if the newest build finishes first, an earlier failed SHA stays pending.
        for sha in (feature, second, tip):
            self.uploaded(sha)
        self.assertEqual(self.plan(), [first])
        self.uploaded(first)
        self.assertEqual(self.plan(), [])
        self.assertEqual(json.loads((self.source / "package.json").read_text())["version"], "1.0.0")
        # A controller fix rebuilds the tip, without rebuilding historical successes.
        self.controller = "c" * 40
        self.assertEqual(self.plan(), [tip])

    def test_batch_limit_does_not_discard_remaining_commits(self):
        revisions = [commit(self.source, f"fix {n}") for n in range(3)]
        self.assertEqual(self.plan(1), revisions[:1])
        self.uploaded(revisions[0])
        self.assertEqual(self.plan(1), revisions[1:2])
        self.assertEqual(self.plan(), revisions[1:])

    def test_current_tip_is_built_on_migration_and_history_rewrite_fails(self):
        self.assertEqual(self.plan(), [self.baseline])
        self.uploaded(self.baseline)
        self.assertEqual(self.plan(), [])
        git(self.source, "checkout", "--orphan", "rewritten")
        commit(self.source, "rewritten history")
        with self.assertRaises(subprocess.CalledProcessError):
            self.plan()

    def test_sync_push_heartbeat_and_controller_isolation(self):
        remote = self.root / "fork.git"
        git(self.root, "init", "--bare", str(remote))
        controller = self.root / "controller"
        init(controller)
        (controller / "controller.txt").write_text("trusted CI")
        controller_sha = commit(controller, "CI controller")
        git(controller, "remote", "add", "origin", str(remote))
        git(controller, "push", "origin", "main")
        with working_directory(controller):
            self.assertEqual(sync_module.sync(str(self.source)), (self.baseline, True))
            mirrored = git(remote, "rev-parse", "upstream-sync")
            self.assertEqual(git(remote, "rev-parse", "upstream-sync^{tree}"),
                             git(self.source, "rev-parse", "HEAD^{tree}"))
            self.assertEqual(sync_module.sync(str(self.source)), (self.baseline, False))
            self.assertEqual(sync_module.sync(str(self.source), heartbeat_days=0), (self.baseline, True))
            self.assertNotEqual(git(remote, "rev-parse", "upstream-sync"), mirrored)
            new_sha = commit(self.source, "new upstream SHA, unchanged version and tree")
            self.assertEqual(sync_module.sync(str(self.source)), (new_sha, True))
            git(remote, "merge-base", "--is-ancestor", new_sha, "upstream-sync")
        self.assertEqual(git(remote, "rev-parse", "main"), controller_sha)


if __name__ == "__main__":
    unittest.main(verbosity=2)
