"""The release client, with real Git histories and SSH and curl replaced at their boundaries.

tests/app/test_receive_release.py covers the host side of the deploy key.
"""

import json
import os
from pathlib import Path
import subprocess
import tarfile
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
SKIP = "\n\nNews-Deploy: skip\nNews-Deploy-Reason: Tests only."


class DeployClientTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.log = self.directory / "calls"
        fakes = self.directory / "fakes"
        fakes.mkdir()
        for name, body in {
            "ssh": 'case "$*" in\n'
                   '*" status") printf "%s\\n" "$HOST_STATUS"; exit "${STATUS_RESULT:-0}" ;;\n'
                   '*) cat > "$TEST_DIRECTORY/archive"; exit "${DEPLOY_RESULT:-0}" ;;\nesac',
            "curl": 'exit "${CURL_RESULT:-0}"',
        }.items():
            executable = fakes / name
            executable.write_text('#!/bin/sh\nprintf "%s\\n" "' + name + ' $*" >> "$TEST_LOG"\n' + body + "\n")
            executable.chmod(0o755)
        self.environment = dict(
            os.environ,
            PATH=str(fakes) + os.pathsep + os.environ["PATH"],
            TEST_DIRECTORY=str(self.directory),
            TEST_LOG=str(self.log),
            NEWS_DEPLOY_HOST="fixture.example",
            NEWS_DEPLOY_KEY=str(self.directory / "key"),
            NEWS_DEPLOY_KNOWN_HOSTS=str(self.directory / "known_hosts"),
        )
        # Commits reach origin from one clone, and the deploy job runs in another that hasn't fetched the later ones.
        self.git("init", "-q", "--bare", "-b", "main", "origin", cwd=self.directory)
        self.git("clone", "-q", "origin", "work", cwd=self.directory)
        self.work = self.directory / "work"
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.com")
        self.git("config", "core.hooksPath", "/dev/null")
        self.git("checkout", "-q", "-b", "main")
        for path in ("news/app.py", "ops/install-server", "tests/test_app.py"):
            (self.work / path).parent.mkdir()
            (self.work / path).write_text("first\n")
        self.git("add", ".")
        self.older = self.commit("First release", "requirements.txt")
        self.revision = self.commit("Change the server", "news/app.py")
        self.git("clone", "-q", "origin", "checkout", cwd=self.directory)

    def git(self, *args, cwd=None):
        return subprocess.run(
            ["git", *args], cwd=cwd or self.work, check=True, capture_output=True, text=True
        ).stdout.strip()

    def commit(self, message, path, branch="main"):
        """Change a file in a commit, push it to origin, and return its hash."""
        with (self.work / path).open("a") as file:
            file.write(message + "\n")
        self.git("add", path)
        self.git("commit", "-qm", message)
        self.git("push", "-q", "origin", "HEAD:refs/heads/" + branch)
        return self.git("rev-parse", "HEAD")

    def deploy(self, revision=None, active=None, **environment):
        """Deploy a revision, by default the server change, to a host that has the active one."""
        self.log.unlink(missing_ok=True)
        status = {"HOST_STATUS": json.dumps({"active": active, "kit": "c" * 64})}
        return subprocess.run(
            ["sh", str(ROOT / "ops/deploy-main"), revision or self.revision],
            cwd=self.directory / "checkout", env=self.environment | status | environment,
            capture_output=True, text=True,
        )

    def assert_deployed(self, result, revision):
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = self.log.read_text()
        self.assertIn(f"root@fixture.example deploy {revision}\n", calls)
        self.assertIn("https://news.jubishop.com/health", calls)
        self.assertIn(f"Deployed {revision}", result.stdout)

    def assert_not_uploaded(self):
        calls = self.log.read_text() if self.log.exists() else ""
        self.assertNotIn(" deploy ", calls)
        self.assertNotIn("curl ", calls)

    def test_uploads_the_exact_main_revision_and_checks_public_health(self):
        self.commit("Change the server again", "news/app.py")
        self.assert_deployed(self.deploy(active=self.older), self.revision)
        self.assertIn("StrictHostKeyChecking=yes", self.log.read_text())
        with tarfile.open(self.directory / "archive") as archive:
            files = {member.name for member in archive if member.isfile()}
            app = archive.extractfile("news/app.py")
            assert app
            self.assertEqual(app.read(), b"first\nChange the server\n")
        self.assertEqual(files, {"news/app.py", "ops/install-server", "requirements.txt"})

    def test_deploys_a_revision_that_commits_without_a_deployment_follow(self):
        for name, message, path in (
            ("Markdown only", "Document the server", "README.md"),
            ("skip CI", "Sync Project Starter [skip ci]", "bin-check"),
            ("reviewed skip", "Test the server" + SKIP, "tests/test_app.py"),
        ):
            with self.subTest(name):
                self.commit(message, path)
                self.assert_deployed(self.deploy(active=self.older), self.revision)

    def test_first_deployment_needs_no_active_release(self):
        self.assert_deployed(self.deploy(active=None), self.revision)

    def test_production_revision_deploys_again(self):
        self.assert_deployed(self.deploy(active=self.revision), self.revision)
        self.commit("Document the server", "README.md")
        self.assert_deployed(self.deploy(active=self.revision), self.revision)

    def test_older_revision_never_replaces_a_newer_one(self):
        newer = self.commit("Change the server again", "news/app.py")
        for revision in (self.older, self.revision):
            with self.subTest(revision=revision):
                result = self.deploy(revision, active=newer)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn(f"Skipping superseded revision {revision}; production has {newer}", result.stdout)
                self.assert_not_uploaded()

    def test_revision_outside_main_is_refused(self):
        self.git("checkout", "-q", "-b", "side")
        side = self.commit("Try something", "news/app.py", branch="side")
        self.git("fetch", "-q", "origin", "side", cwd=self.directory / "checkout")
        result = self.deploy(side, active=self.older)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("is not in main", result.stderr)
        self.assert_not_uploaded()

    def test_production_revision_with_another_history_is_never_replaced(self):
        self.git("checkout", "-q", "-b", "side", self.older)
        side = self.commit("Install by hand", "news/app.py", branch="side")
        with self.subTest("a revision this clone lacks"):
            result = self.deploy(active=side)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Could not compare", result.stderr)
            self.assert_not_uploaded()
        self.git("fetch", "-q", "origin", "side", cwd=self.directory / "checkout")
        with self.subTest("a revision on another branch"):
            result = self.deploy(active=side)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(f"doesn't contain {side}", result.stderr)
            self.assert_not_uploaded()

    def test_unreadable_production_revision_stops_the_deployment(self):
        for environment in (
            {"STATUS_RESULT": "1"},
            {"HOST_STATUS": ""},
            {"HOST_STATUS": "{}"},
            {"HOST_STATUS": '{"active": "main"}'},
        ):
            with self.subTest(environment=environment):
                self.assertNotEqual(self.deploy(active=self.older, **environment).returncode, 0)
                self.assert_not_uploaded()

    def test_server_failure_prevents_success_and_public_check(self):
        result = self.deploy(active=self.older, DEPLOY_RESULT="1")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("curl ", self.log.read_text())

    def test_public_health_failure_is_a_deployment_failure(self):
        self.assertNotEqual(self.deploy(active=self.older, CURL_RESULT="22").returncode, 0)

    def test_invalid_revision_never_reaches_external_commands(self):
        self.assertNotEqual(self.deploy("main; false").returncode, 0)
        self.assertFalse(self.log.exists())


if __name__ == "__main__":
    unittest.main()
