"""Exercise the CI deployment decision through its command and real commits.

A fake gh reports the production deployments.
"""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
CO_AUTHOR = "Co-Authored-By: Claude <noreply@anthropic.com>"
READABLE = (
    "Clarify project instructions\n\n"
    "News-Deploy: skip\nNews-Deploy-Reason: Documentation only.\n" + CO_AUTHOR
)
# A blank line puts the co-author in a final paragraph of its own, as in #56's head commit.
SEPARATE_CO_AUTHOR = (
    "Fix worker output\n\n"
    "News-Deploy: skip\nNews-Deploy-Reason: Mac reporting worker only.\n\n" + CO_AUTHOR
)
# GitHub's default squash of several commits ends with its co-authors alone, as on e4e3689.
GITHUB_SQUASH = (
    "Fix worker images (#54)\n\n"
    "* Fix worker images\n\n"
    "News-Deploy: skip\nNews-Deploy-Reason: Mac reporting worker only.\n" + CO_AUTHOR + "\n\n"
    "* Record the review decision\n\n"
    "News-Deploy: skip\nNews-Deploy-Reason: Review ledger only.\n" + CO_AUTHOR + "\n\n"
    "---------\n\n"
    "Co-authored-by: Claude <noreply@anthropic.com>"
)
# A squash body rebuilt to end with the head commit's trailers keeps earlier commits' decisions above them.
REBUILT_SQUASH = (
    "Fix worker images (#54)\n\n"
    "* Fix worker images\n\n"
    "News-Deploy: skip\nNews-Deploy-Reason: Mac reporting worker only.\n" + CO_AUTHOR + "\n\n"
    "* Record the review decision\n\n"
    "News-Deploy: skip\nNews-Deploy-Reason: Review ledger only.\n" + CO_AUTHOR
)
# A "---" line ends a patch email's message, but a commit message has no patch to divide.
BELOW_DASHES = (
    "Clarify project instructions\n\n"
    "Before\n---\nAfter\n\n"
    "News-Deploy: skip\nNews-Deploy-Reason: Documentation only.\n" + CO_AUTHOR
)
SKIP = "\n\nNews-Deploy: skip\nNews-Deploy-Reason: Tests only."
STILL_DEPLOYS = "Deploying although the pushed commit skips"
UNREAD = "that Git doesn't read as trailers"
INVALID = "don't form a valid skip"
# Each readable but invalid decision, with the problem its error must name.
INVALID_DECISIONS = (
    ("News-Deploy: skip", "no News-Deploy-Reason"),
    ("News-Deploy: skip\nNews-Deploy-Reason:", "an empty News-Deploy-Reason"),
    ("News-Deploy: skip\nNews-Deploy-Reason: Docs.\nNews-Deploy-Reason: Tests.",
     "2 News-Deploy-Reason trailers"),
    ("News-Deploy: skip\nNews-Deploy: deploy\nNews-Deploy-Reason: Documentation.",
     "2 News-Deploy trailers (skip, deploy)"),
    ("News-Deploy: maybe\nNews-Deploy-Reason: Documentation.", 'News-Deploy is "maybe"'),
    ("News-Deploy-Reason: Documentation.", "no News-Deploy"),
)


class DeploymentDecisionTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name) / "checkout"
        self.directory.mkdir()
        fakes = Path(temporary.name) / "fakes"
        fakes.mkdir()
        gh = fakes / "gh"
        gh.write_text('#!/bin/sh\n[ -z "$GH_FAILURE" ] || { echo "$GH_FAILURE" >&2; exit 1; }\nprintf "%s" "$GH_ANSWER"\n')
        gh.chmod(0o755)
        self.path = str(fakes) + os.pathsep + os.environ["PATH"]
        self.git("init", "-q", "-b", "main")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.com")
        self.git("config", "core.hooksPath", "/dev/null")
        self.released = self.commit("First release", "news/app.py")

    def git(self, *args, cwd=None):
        return subprocess.run(
            ["git", *args], cwd=cwd or self.directory, check=True, capture_output=True, text=True
        ).stdout.strip()

    def commit(self, message, *paths):
        """Commit a change to each path, or an empty commit without one, and return its hash."""
        for path in paths:
            file = self.directory / path
            file.parent.mkdir(parents=True, exist_ok=True)
            with file.open("a") as stream:
                stream.write(message + "\n")
            self.git("add", path)
        self.git("commit", "--allow-empty", "-qm", message)
        return self.git("rev-parse", "HEAD")

    def decide_revision(self, revision, *deployments, event="push", ref="refs/heads/main", **environment):
        """Decide on a revision, given production's deployments as (revision, state) pairs, newest first."""
        nodes = [{"commitOid": commit, "latestStatus": state and {"state": state}} for commit, state in deployments]
        answer = json.dumps({"data": {"repository": {"deployments": {"nodes": nodes}}}})
        inherited = {key: value for key, value in os.environ.items() if key != "GITHUB_ACTIONS"}
        return subprocess.run(
            [sys.executable, str(ROOT / "bin/deployment-decision"), event, ref, revision],
            cwd=self.directory, env=inherited | {"PATH": self.path, "GH_ANSWER": answer, "GH_FAILURE": ""} | environment,
            capture_output=True, text=True,
        )

    def run_decision(self, message, event="push", ref="refs/heads/main", actions=False):
        """Decide on a new commit while production has every earlier one."""
        deployed = self.git("rev-parse", "HEAD")
        return self.decide_revision(self.commit(message), (deployed, "SUCCESS"), event=event, ref=ref,
                                    **({"GITHUB_ACTIONS": "true"} if actions else {}))

    def decide(self, message, event="push", ref="refs/heads/main", actions=False):
        result = self.run_decision(message, event, ref, actions)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def assert_skips(self, revision, *deployments):
        result = self.decide_revision(revision, *(deployments or [(self.released, "SUCCESS")]))
        self.assertEqual((result.returncode, result.stdout), (0, "deploy=false\n"), result.stderr)
        self.assertIn("Skipping deployment: ", result.stderr)

    def assert_still_deploys(self, revision, why, *deployments, **environment):
        """The pushed commit skips, but something else needs a deployment."""
        result = self.decide_revision(revision, *(deployments or [(self.released, "SUCCESS")]), **environment)
        self.assertEqual((result.returncode, result.stdout), (0, "deploy=true\n"), result.stderr)
        self.assertIn(STILL_DEPLOYS, result.stderr)
        self.assertIn(why, result.stderr)

    def test_push_deploys_by_default(self):
        self.assertEqual(self.decide("Change server behavior").stdout, "deploy=true\n")

    def test_reviewed_immaterial_change_skips_only_deployment(self):
        result = self.decide(
            "Clarify project instructions\n\n"
            "News-Deploy: skip\n"
            "News-Deploy-Reason: Instructions only; production already contains all material changes."
        )
        self.assertEqual(result.stdout, "deploy=false\n")
        self.assertIn("Instructions only", result.stderr)

    def test_decision_shares_the_final_paragraph_with_co_authors(self):
        result = self.decide(READABLE)
        self.assertEqual(result.stdout, "deploy=false\n")
        self.assertNotIn(UNREAD, result.stderr)

    def test_dash_line_in_the_body_keeps_the_final_trailers(self):
        for event, ref in (("push", "refs/heads/main"), ("pull_request", "refs/pull/1/merge")):
            with self.subTest(event=event):
                result = self.decide(BELOW_DASHES, event, ref)
                self.assertEqual(result.stdout, "deploy=false\n")
                self.assertNotIn(UNREAD, result.stderr)

    def test_push_warns_and_deploys_when_git_does_not_read_the_decision(self):
        for name, message in (("separate co-author", SEPARATE_CO_AUTHOR), ("GitHub squash", GITHUB_SQUASH)):
            with self.subTest(name):
                result = self.decide(message)
                self.assertEqual(result.stdout, "deploy=true\n")
                self.assertIn(UNREAD, result.stderr)

    def test_push_warning_is_a_github_annotation_in_actions(self):
        result = self.decide(SEPARATE_CO_AUTHOR, actions=True)
        self.assertEqual(result.stdout, "deploy=true\n")
        self.assertTrue(result.stderr.startswith("::warning::"), result.stderr)

    def test_push_reads_final_trailers_below_earlier_commits_decisions(self):
        result = self.decide(REBUILT_SQUASH)
        self.assertEqual(result.stdout, "deploy=false\n")
        self.assertIn("Review ledger only", result.stderr)
        self.assertNotIn(UNREAD, result.stderr)

    def test_pull_request_fails_when_git_does_not_read_the_decision(self):
        for name, message in (("separate co-author", SEPARATE_CO_AUTHOR), ("GitHub squash", GITHUB_SQUASH)):
            with self.subTest(name):
                result = self.run_decision(message, "pull_request", "refs/pull/1/merge")
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
                self.assertIn(UNREAD, result.stderr)

    def test_pull_request_accepts_unmarked_and_readable_decisions(self):
        for message in (
            "Change server behavior",
            READABLE,
            "Document the News-Deploy: skip convention\n\n"
            "Use News-Deploy-Reason: to explain an immaterial change.",
        ):
            with self.subTest(message=message):
                result = self.decide(message, "pull_request", "refs/pull/1/merge")
                self.assertEqual(result.stdout, "deploy=false\n")

    def test_push_warns_and_deploys_when_the_decision_is_invalid(self):
        for trailers, problem in INVALID_DECISIONS:
            with self.subTest(trailers=trailers):
                result = self.decide("Change\n\n" + trailers, actions=True)
                self.assertEqual(result.stdout, "deploy=true\n")
                self.assertTrue(result.stderr.startswith("::warning::"), result.stderr)
                self.assertIn(INVALID, result.stderr)
                self.assertIn(problem, result.stderr)

    def test_pull_request_fails_when_the_decision_is_invalid(self):
        for trailers, problem in INVALID_DECISIONS:
            with self.subTest(trailers=trailers):
                result = self.run_decision("Change\n\n" + trailers, "pull_request", "refs/pull/1/merge")
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
                self.assertIn(INVALID, result.stderr)
                self.assertIn(problem, result.stderr)

    def test_pull_request_names_unread_and_invalid_decisions_together(self):
        message = "Change\n\nNews-Deploy: skip\nNews-Deploy-Reason: Docs.\n\nNews-Deploy: maybe"
        result = self.run_decision(message, "pull_request", "refs/pull/1/merge")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(UNREAD, result.stderr)
        self.assertIn('News-Deploy is "maybe"', result.stderr)

    def test_skip_value_compares_case_insensitively(self):
        message = "Documentation\n\nNews-Deploy: Skip\nNews-Deploy-Reason: Documentation only."
        for event, ref, expected in (
            ("push", "refs/heads/main", "deploy=false\n"),
            ("pull_request", "refs/pull/1/merge", "deploy=false\n"),
        ):
            with self.subTest(event=event):
                result = self.decide(message, event, ref)
                self.assertEqual(result.stdout, expected)
                self.assertNotIn(INVALID, result.stderr)
        self.assertIn("Documentation only", self.decide(message).stderr)

    def test_mentioning_the_trailer_in_prose_is_not_a_decision(self):
        result = self.decide(
            "Document the News-Deploy: skip convention\n\n"
            "Use News-Deploy-Reason: to explain an immaterial change."
        )
        self.assertEqual(result.stdout, "deploy=true\n")

    def test_manual_main_run_deploys_even_when_the_commit_skips(self):
        result = self.decide(
            "Documentation\n\nNews-Deploy: skip\nNews-Deploy-Reason: Documentation only.",
            event="workflow_dispatch",
        )
        self.assertEqual(result.stdout, "deploy=true\n")

    def test_pull_requests_and_other_branches_never_deploy(self):
        for event, ref in (
            ("pull_request", "refs/heads/main"),
            ("push", "refs/heads/feature"),
            ("workflow_dispatch", "refs/heads/feature"),
        ):
            with self.subTest(event=event, ref=ref):
                self.assertEqual(self.decide("Change", event, ref).stdout, "deploy=false\n")

    def test_skip_deploys_while_production_lacks_an_earlier_change(self):
        change = self.commit("Change the server", "news/app.py")
        for message, path in (
            ("Document the server", "docs/server.md"),
            ("Sync Project Starter [skip ci]" + SKIP, "bin/check"),
            ("Test the server" + SKIP, "tests/test_app.py"),
        ):
            with self.subTest(message=message):
                self.assert_still_deploys(self.commit(message, path), change[:7])

    def test_skip_holds_once_every_commit_since_the_last_deployment_skips(self):
        change = self.commit("Change the server", "news/app.py")
        for message, path in (
            ("Document the server", "docs/server.md"),
            ("Sync Project Starter [skip ci]" + SKIP, "bin/check"),
            ("Test the server" + SKIP, "tests/test_app.py"),
        ):
            with self.subTest(message=message):
                self.assert_skips(self.commit(message, path), (change, "SUCCESS"))

    def test_failed_deployment_leaves_its_change_out_of_production(self):
        change = self.commit("Change the server", "news/app.py")
        head = self.commit("Test the server" + SKIP, "tests/test_app.py")
        for state in ("FAILURE", "INACTIVE", "IN_PROGRESS", None):
            with self.subTest(state=state):
                self.assert_still_deploys(head, change[:7], (change, state), (self.released, "SUCCESS"))

    def test_earlier_commit_without_a_valid_skip_deploys(self):
        for message, why in (
            ("Sync Project Starter [skip ci]", "has no valid skip"),
            (SEPARATE_CO_AUTHOR, UNREAD),
            ("Change\n\nNews-Deploy: skip", "no News-Deploy-Reason"),
        ):
            with self.subTest(message=message):
                production = self.git("rev-parse", "HEAD")
                earlier = self.commit(message, "bin/check")
                head = self.commit("Test the server" + SKIP, "tests/test_app.py")
                self.assert_still_deploys(head, why, (production, "SUCCESS"))
                self.assert_still_deploys(head, earlier[:7], (production, "SUCCESS"))

    def test_only_markdown_outside_the_release_skips_without_trailers(self):
        self.commit("Document the server", "docs/server.md", "README.md")
        self.assert_skips(self.commit("Test the server" + SKIP, "tests/test_app.py"))
        for name, message, paths in (
            ("another file too", "Document and test", ("docs/server.md", "tests/test_app.py")),
            ("Markdown in the application", "Add a template", ("news/templates/welcome.md",)),
            ("Markdown in the deploy kit's folder", "Explain the units", ("ops/README.md",)),
            ("an invalid decision", "Document\n\nNews-Deploy: maybe", ("docs/server.md",)),
            ("no file", "Start the checks", ()),
        ):
            with self.subTest(name):
                production = self.git("rev-parse", "HEAD")
                earlier = self.commit(message, *paths)
                result = self.decide_revision(earlier, (production, "SUCCESS"))
                self.assertEqual(result.stdout, "deploy=true\n", result.stderr)
                head = self.commit("Test the server" + SKIP, "tests/test_app.py")
                self.assert_still_deploys(head, earlier[:7], (production, "SUCCESS"))

    def test_file_renamed_to_markdown_deploys(self):
        self.git("mv", "news/app.py", "app.md")
        renamed = self.commit("Turn the application into a page")
        head = self.commit("Test the server" + SKIP, "tests/test_app.py")
        self.assert_still_deploys(head, renamed[:7])

    def test_any_doubt_about_production_deploys(self):
        head = self.commit("Test the server" + SKIP, "tests/test_app.py")
        with self.subTest("no successful deployment"):
            self.assert_still_deploys(head, "no successful production deployment", (self.released, "FAILURE"))
        with self.subTest("a failed query"):
            self.assert_still_deploys(head, "HTTP 403", GH_FAILURE="HTTP 403")
        with self.subTest("an unexpected answer"):
            self.assert_still_deploys(head, "could not be checked", GH_ANSWER='{"data": null}')
        with self.subTest("a deployed revision outside this history"):
            self.git("checkout", "-q", "-b", "side", self.released)
            side = self.commit("Change another branch", "news/app.py")
            self.assert_still_deploys(head, side, (side, "SUCCESS"))
        with self.subTest("a shallow checkout"):
            self.git("checkout", "-q", "main")
            source = self.directory
            self.directory = source.parent / "shallow"
            self.git("clone", "-q", "--depth=1", source.as_uri(), str(self.directory), cwd=source)
            self.assert_still_deploys(head, "incomplete history")

    def test_failed_file_listing_deploys(self):
        self.commit("Document the server", "docs/server.md")
        head = self.commit("Test the server" + SKIP, "tests/test_app.py")
        git = self.directory.parent / "broken/git"
        git.parent.mkdir()
        git.write_text('#!/bin/sh\n[ "$1" != diff-tree ] || { echo "fatal: unable to read tree" >&2; exit 128; }\n'
                       f'exec "{shutil.which("git")}" "$@"\n')
        git.chmod(0o755)
        self.assert_still_deploys(head, "unable to read tree", PATH=str(git.parent) + os.pathsep + self.path)

    def test_unreadable_revision_fails_without_a_deployment_decision(self):
        result = subprocess.run(
            [sys.executable, str(ROOT / "bin/deployment-decision"),
             "push", "refs/heads/main", "a" * 40],
            cwd=self.directory, capture_output=True, text=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
