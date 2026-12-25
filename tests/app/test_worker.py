"""The real supervisor between a mock HTTP newsroom and a fake Claude Code executable."""

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from email.message import Message
import fcntl
import io
import json
import os
from pathlib import Path
import re
import signal
import sys
import subprocess
import time
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import urlsplit
from urllib.request import HTTPHandler, HTTPSHandler
from urllib.response import addinfourl

from news import worker_claude
from news.errors import Problem
from news.worker import run
from news.worker_claude import validate_result
from worker_support import ARTICLE, RESULT, STOP_LIMIT, WAIT_LIMIT, WorkerFixture


class WorkerTests(WorkerFixture):
    def test_claimed_instructions_and_dates_reach_claude_and_articles_reach_server(self):
        reporter = self.server.add()
        self.assertEqual(self.execute(), 0)
        capture, = self.captures()
        assignment = json.loads(capture["prompt"].split("Assignment JSON:\n", 1)[1])
        self.assertEqual(assignment["reporter"]["prompt"], reporter["prompt"] + "\nClaim snapshot.")
        self.assertEqual(assignment["expected_date"], "2026-09-27")
        self.assertEqual(assignment["reporting_date"], "2026-09-27")
        self.assertEqual(assignment["recent_articles"][0]["summary"], ARTICLE["summary"])
        delivered, = self.server.results
        self.assertEqual(delivered["articles"], [ARTICLE])
        self.assertEqual(delivered["outcome"], "published")
        claim, = self.server.claims.values()
        self.assertEqual(delivered["attempt_id"], claim["attempt_id"])
        self.assertEqual(delivered["ownership_token"], claim["ownership_token"])
        self.assertNotIn("test-secret", json.dumps(capture))
        argv = capture["argv"]
        option = lambda name: argv[argv.index(name) + 1]
        self.assertEqual(option("--model"), "claude-sonnet-5-6")
        self.assertEqual(option("--effort"), "high")
        invocation = json.loads((Path(capture["cwd"]) / "invocation.json").read_text())
        self.assertEqual(invocation["model"], "claude-sonnet-5-6")
        self.assertEqual(invocation["auth"], "subscription")
        self.assertNotIn("ANTHROPIC_API_KEY", capture["env"])
        for flag in ("--print", "--restricted", "--strict-mcp-config", "--no-session-persistence", "--disable-slash-commands"):
            self.assertIn(flag, argv)
        self.assertEqual(option("--tools"), "Read,Glob,Grep,WebSearch")
        self.assertEqual(option("--permission-mode"), "dontAsk")
        self.assertEqual(option("--allowedTools"), "Read,Glob,Grep,WebSearch,mcp__news_history__query,mcp__news_history__get,"
                                                   "mcp__news_fetch__fetch_page")
        self.assertEqual(option("--disallowedTools"), "mcp__news_history__multi_get,mcp__news_history__status,mcp__news_history__metadata")
        servers = json.loads(Path(option("--mcp-config")).read_text())["mcpServers"]
        self.assertEqual(list(servers), ["news_history", "news_fetch"])
        self.assertEqual(servers["news_history"]["type"], "http")
        fetch = servers["news_fetch"]
        self.assertEqual((fetch["type"], fetch["command"]), ("stdio", "/usr/bin/env"))
        self.assertEqual(fetch["args"][:4], ["-u", "ANTHROPIC_API_KEY", sys.executable, "-B"])
        self.assertEqual(Path(fetch["args"][4]).resolve(), Path(__file__).resolve().parents[2] / "news" / "worker_fetch.py")
        # The configured page browser starts in the environment Claude Code received.
        handshake = "".join(json.dumps({"jsonrpc": "2.0", "id": n, "method": method, "params": {}}) + "\n"
                            for n, method in ((1, "initialize"), (2, "tools/list")))
        started = subprocess.run([fetch["command"], *fetch["args"]], input=handshake, capture_output=True, text=True,
                                 env=capture["env"], cwd=capture["cwd"], timeout=120)
        replies = {reply["id"]: reply for reply in map(json.loads, started.stdout.splitlines())}
        self.assertEqual([tool["name"] for tool in replies[2]["result"]["tools"]], ["fetch_page"], started.stderr)
        environment = capture["env"]
        for name in ("CLAUDE_CODE_DISABLE_CLAUDE_MDS", "CLAUDE_CODE_DISABLE_AUTO_MEMORY", "CLAUDE_CODE_DISABLE_GIT_INSTRUCTIONS"):
            self.assertEqual(environment[name], "1")
        self.assertIn("Search the News history", capture["prompt"])
        self.assertIn("YYYY-MM-DD", capture["prompt"])
        schema = json.loads(option("--json-schema"))
        self.assertEqual(schema, json.loads((Path(capture["cwd"]) / "schema.json").read_text()))
        fields = schema["properties"]["articles"]["items"]["properties"]
        for name in ("article_date", "coverage_start", "coverage_end"):
            self.assertEqual(fields[name]["format"], "date")
        self.assertIn("lead_image", schema["properties"]["articles"]["items"]["required"])
        photo, empty = fields["lead_image"]["anyOf"]
        self.assertEqual(photo["required"], ["url", "alt", "credit", "credit_url"])
        self.assertEqual(empty, {"type": "null"})
        instructions = " ".join(capture["prompt"].split("Assignment JSON:\n", 1)[0].split())
        for requirement in (
            "intelligent, curious reader who may be unfamiliar with the subject",
            "Make titles and summaries clear on their own",
            "Use plain language and explain necessary jargon",
            "Let the assignment and your editorial judgment guide the coverage, structure, emphasis, and length",
            "Verify material claims, including background explanations, against reliable sources and link to them",
            "Distinguish facts, attributed claims, and uncertainty",
            "Many stories are better with photos",
            "Set lead_image to the article's main photo",
            "beside the summary on the front page and at the top of the article",
            "Leave lead_image null when a photo would not help the reader",
            "![descriptive alt text](https://...) in body_markdown",
            "do not repeat the lead image in the body",
            "Use only direct HTTPS image URLs that you found on a page; never invent or guess image URLs",
            "Credit and link the image source nearby",
            "The supervisor removes images that do not load",
            "fetch_page lists the images a page shows with their alt text and captions",
            "Write about the story, not your research",
            "Do not write in the first person or mention pages, fetches, or tools",
            "Do not add sections about what you could not find or confirm",
            "attribute it to the outlet that reported it, or leave it out",
            "Mention a gap only when the reader needs it, once, as a fact about the story",
            "Read web pages and PDFs with fetch_page",
            "follows redirects, and waits out bot checks",
            "continue a long result from the start offset it gives",
            "find another copy of the material instead of reporting the failure",
            "NCBI E-utilities efetch",
            "If News history search or retrieval fails, return a retryable failed outcome",
            # Reporters chose 20-30 results or whole articles, which Claude Code rejected as over its MCP budget.
            "query with limit 5, at most 10, and get with maxLines 40, continuing from fromLine",
            "An oversized result is rejected",
            "repeat the call with a smaller limit or maxLines",
        ):
            with self.subTest(editorial_requirement=requirement):
                self.assertIn(requirement, instructions)
        # Readers saw "I could not open..." in most articles when the prompt asked to explain gaps.
        self.assertNotIn("explain material gaps", instructions)
        self.assertNotIn("WebFetch", instructions)
        self.assertNotIn("archive.jsonl", capture["prompt"])
        self.assertIn("id: old", capture["article"]["content"][0]["resource"]["text"])
        self.assertIn("https://example.com/story", capture["article"]["content"][0]["resource"]["text"])

    def test_explicit_model_and_effort_override_defaults(self):
        self.settings.update(model="claude-haiku-5-5", effort="medium")
        self.server.add()
        self.assertEqual(self.execute(), 0)
        capture, = self.captures()
        self.assertEqual(capture["argv"][capture["argv"].index("--model") + 1], "claude-haiku-5-5")
        self.assertEqual(capture["argv"][capture["argv"].index("--effort") + 1], "medium")
        invocation = json.loads((Path(capture["cwd"]) / "invocation.json").read_text())
        self.assertEqual(invocation["model"], "claude-haiku-5-5")

    def test_paused_job_is_acknowledged_without_claude(self):
        self.server.add(paused=True)
        self.assertEqual(self.execute(), 0)
        self.assertEqual(self.captures(), [])
        self.assertEqual(self.server.results[0]["outcome"], "skipped_paused")

    def test_empty_day_still_checks_in_without_claude(self):
        self.assertEqual(self.execute(), 0)
        self.assertEqual(self.captures(), [])
        self.assertTrue(any(path.endswith("/check-ins") for _, path, _ in self.server.requests))

    def test_parallel_pool_runs_eight_jobs_and_keeps_context_separate(self):
        for number in range(10):
            self.server.add(number)
        self.fake_config["delay"] = .05
        self.fake_config["wait_for_peak"] = 8
        status = self.execute()
        self.assertFalse((self.root / "peak-missed").exists(), "Eight jobs never researched at the same time")
        self.assertEqual(status, 0)
        self.assertEqual(json.loads((self.root / "counts.json").read_text())["peak"], 8)
        self.assertEqual(len(self.server.results), 10)
        assignments = [json.loads(c["prompt"].split("Assignment JSON:\n", 1)[1]) for c in self.captures()]
        self.assertEqual({a["reporter"]["id"] for a in assignments}, {f"reporter{i}" for i in range(10)})
        self.assertEqual(len({c["cwd"] for c in self.captures()}), 10)
        downloads = [path for _, path, _ in self.server.requests if "/articles/manifest?" in path and "version=" not in path]
        self.assertEqual(len(downloads), 1)
        self.assertEqual(list((self.root / "state/attempts").rglob("archive.jsonl")), [])

    def test_lost_claim_response_reuses_saved_request_and_token_after_restart(self):
        self.server.add()
        self.server.lose_claim_responses = 1
        self.assertEqual(self.execute(), 1)
        self.assertEqual(self.captures(), [])
        self.assertEqual(self.execute(), 0)
        requests = [body for _, path, body in self.server.requests if path.endswith("/claim")]
        self.assertEqual(requests[0], requests[1])
        self.assertEqual(len(self.server.claims), 1)

    def test_lost_result_receipt_recovers_before_discovery_without_new_research(self):
        self.server.add()
        self.server.lose_result_responses = 1
        self.assertEqual(self.execute(), 1)
        pending = list((self.root / "state/pending").glob("*.json"))
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0].stat().st_mode & 0o777, 0o600)
        self.server.requests.clear()
        self.assertEqual(self.execute(), 0)
        self.assertTrue(self.server.requests[0][1].endswith("/result"))
        self.assertEqual(len(self.captures()), 1)
        self.assertEqual(self.server.results[0], self.server.results[1])
        self.assertEqual(len(self.server.receipts), 1)

    def test_unstructured_output_does_not_publish_and_stops_at_three_attempts(self):
        self.server.add()
        self.fake_config["raw"] = "not JSON"
        self.execute()
        self.assertEqual(len(self.captures()), 3)
        self.assertEqual(len(self.server.results), 3)
        self.assertTrue(all(r["outcome"] == "failed" and r["articles"] == [] for r in self.server.results))

    def test_timestamp_dates_publish_without_repeating_research(self):
        self.server.add()
        self.fake_config["result"] = deepcopy(RESULT)
        article = self.fake_config["result"]["articles"][0]
        article.update(coverage_start="2026-09-26T07:17:31-07:00",
                       coverage_end="2026-09-28T01:17:31Z")
        self.assertEqual(self.execute(), 0)
        capture, = self.captures()
        delivered, = self.server.results
        self.assertEqual(delivered["articles"], [ARTICLE])
        saved = json.loads((Path(capture["cwd"]) / "result.json").read_text())
        self.assertEqual(saved, self.fake_config["result"])

    def test_blank_error_placeholder_publishes_without_repeating_research(self):
        self.server.add()
        self.fake_config["result"] = dict(RESULT, error={"code": "", "message": "", "retryable": False})
        self.assertEqual(self.execute(), 0)
        capture, = self.captures()
        delivered, = self.server.results
        self.assertEqual((delivered["outcome"], delivered["articles"]), ("published", [ARTICLE]))
        self.assertNotIn("error", delivered)
        saved = json.loads((Path(capture["cwd"]) / "result.json").read_text())
        self.assertEqual(saved, self.fake_config["result"])
        nothing = dict(RESULT, outcome="nothing_to_publish", articles=[], reason="Nothing new",
                       error={"code": " ", "message": "", "retryable": True})
        self.assertEqual(validate_result(nothing), {
            "outcome": "nothing_to_publish", "articles": [], "reason": "Nothing new"})

    def test_successful_results_with_a_real_error_still_fail_validation(self):
        nothing = dict(RESULT, outcome="nothing_to_publish", articles=[], reason="Nothing new")
        for result in (RESULT, nothing):
            for code, message in (("research_failed", ""), ("", "History search failed."),
                                  ("research_failed", "History search failed.")):
                with self.subTest(outcome=result["outcome"], code=code, message=message):
                    error = {"code": code, "message": message, "retryable": False}
                    with self.assertRaisesRegex(Problem, "Successful results cannot contain an error."):
                        validate_result(dict(result, error=error))

    def test_images_that_do_not_load_are_removed_before_publication(self):
        self.server.add()
        good, missing, page, limited, moved, downgraded, guarded, signed = ("https://images.example.com/" + name for name in (
            "good.jpg", "missing.jpg", "page", "busy.jpg", "moved.jpg", "downgraded.jpg", "guarded.jpg", "signed.jpg?w=1&s=x"))
        sniffed, cleartext = "https://cdn.example.com/photo?id=1", "http://images.example.com/good.jpg"
        photo = {"url": good, "alt": "A verified photo", "credit": "Example", "credit_url": "https://example.com/gallery"}
        kept = ["![Good photo](" + good + ")", "![Untyped photo](" + sniffed + ")", "![Moved photo](" + moved + ")",
                "![Guarded photo](" + guarded + ")", "![Signed photo](" + signed.replace("&", "&amp;") + ")"]
        removed = ["![Missing photo](" + missing + ' "Title")', "![A web page](<" + page + ">)",
                   "![Downgraded photo](" + downgraded + ")", "![Local file](file:///etc/hosts)",
                   "![Cleartext photo](" + cleartext + ")"]
        first = dict(ARTICLE, lead_image=photo, body_markdown="\n\n".join(["Intro.", *kept[:1], *removed, *kept[1:], "End."]))
        second = dict(ARTICLE, title="Second story", lead_image=dict(photo, url=missing))
        rate_limited = dict(ARTICLE, title="Busy host", lead_image=dict(photo, url=limited))
        # An unusable optional photo must not discard the story with it.
        unusable = dict(ARTICLE, title="Unusable photo", lead_image=dict(photo, url=cleartext, credit=""))
        self.fake_config["result"] = dict(RESULT, articles=[
            first, second, dict(ARTICLE, title="Text only", lead_image=None), rate_limited, unusable])
        image = (200, {"Content-Type": "image/jpeg"}, b"\xff\xd8\xff")
        responses = {
            page: (200, {"Content-Type": "text/html"}, b"<html>"),
            sniffed: (200, {"Content-Type": "application/octet-stream"}, b"\x89PNG\r\n\x1a\n"),
            missing: (404, {}, b""),
            # Rate limits and bot blocking say nothing about whether the image exists.
            limited: (429, {}, b""),
            guarded: (403, {}, b""),
            moved: (302, {"Location": good}, b""),
            downgraded: (302, {"Location": cleartext}, b""),
        }
        requested = []

        def respond(request):
            requested.append(request.full_url)
            self.assertIsNone(request.get_header("Referer"))
            self.assertLessEqual(request.timeout, 10)
            self.assertNotIn("&amp;", request.full_url)
            status, fields, data = responses.get(request.full_url, image)
            headers = Message()
            for name, value in fields.items():
                headers[name] = value
            response = addinfourl(io.BytesIO(data), headers, request.full_url, status)
            response.msg = "Fixture"
            return response

        real_http_open = HTTPHandler.http_open

        def http_open(handler, request):
            if urlsplit(request.full_url).hostname in ("127.0.0.1", "localhost"):
                return real_http_open(handler, request)
            return respond(request)

        with (patch.object(HTTPSHandler, "https_open", autospec=True, side_effect=lambda handler, request: respond(request)),
              patch.object(HTTPHandler, "http_open", autospec=True, side_effect=http_open)):
            self.assertEqual(self.execute(), 0)
        self.assertEqual(sorted(requested), sorted([good, missing, page, sniffed, limited, moved, good, downgraded,
                                                    guarded, signed]))
        delivered, = self.server.results
        first, second, third, fourth, fifth = delivered["articles"]
        self.assertEqual(fifth["title"], "Unusable photo")
        self.assertNotIn("lead_image", fifth)
        self.assertEqual(first["lead_image"], photo)
        for markdown in ["Intro.", "End.", *kept]:
            self.assertIn(markdown, first["body_markdown"])
        for markdown in removed:
            self.assertNotIn(markdown, first["body_markdown"])
        self.assertNotIn("lead_image", second)
        self.assertNotIn("lead_image", third)
        self.assertEqual(third["body_markdown"], ARTICLE["body_markdown"])
        self.assertEqual(fourth["lead_image"]["url"], limited)

    def test_invalid_dates_report_the_validation_error_to_later_attempts(self):
        self.server.add()
        self.fake_config["result"] = deepcopy(RESULT)
        self.fake_config["result"]["articles"][0]["coverage_end"] = "2026-09-27T06:00:00"
        self.assertEqual(self.execute(), 1)
        self.assertEqual(len(self.server.results), 3)
        for result in self.server.results:
            self.assertEqual(result["articles"], [])
            self.assertEqual(result["error"], {
                "code": "invalid_result",
                "message": "coverage_end must be a YYYY-MM-DD date.",
                "retryable": True,
            })

    def test_invalid_article_and_agent_process_failure_become_explicit_failures(self):
        for mode in ("invalid_article", "nonzero"):
            with self.subTest(mode=mode):
                self.server.add(len(self.server.claims))
                if mode == "invalid_article":
                    self.fake_config["result"] = deepcopy(RESULT)
                    self.fake_config["result"]["articles"][0]["sources"][0]["url"] = "javascript:alert(1)"
                else:
                    self.fake_config["exit"] = 1
                self.execute()
        self.assertEqual(len(self.server.results), 6)
        self.assertTrue(all(r["outcome"] == "failed" for r in self.server.results))

    def test_timeout_kills_claude_and_reports_failure(self):
        self.server.add()
        timeout = self.settings["attempt_timeout_seconds"] = 1
        self.fake_config.update(delay=30, release_deadline=True)
        started = time.monotonic()
        with patch.object(worker_claude, "sys", SimpleNamespace(executable=self.held_python())):
            self.assertEqual(self.execute(), 1)
        self.assertGreaterEqual(time.monotonic() - started, 3 * timeout)
        # Every attempt stopped during the fake's delay, not after it.
        self.assertEqual(json.loads((self.root / "counts.json").read_text())["active"], 3)
        self.assertEqual(len(self.server.results), 3)
        self.assertTrue(all(r["error"]["code"] == "research_timeout" for r in self.server.results))
        launches = self.launches()
        self.assertEqual(len(launches), 3)
        for pid in launches:
            with self.assertRaises(ProcessLookupError):
                os.kill(pid, 0)

    def test_nothing_to_publish_and_explicit_failure_are_forwarded(self):
        for outcome in ("nothing_to_publish", "failed"):
            self.server.add(len(self.server.claims))
            self.fake_config["result"] = {
                "outcome": outcome, "articles": [], "reason": "No useful new material.",
                "error": {"code": "source_unavailable", "message": "Cannot access required source.", "retryable": False} if outcome == "failed" else None,
            }
            self.execute()
        self.assertEqual([r["outcome"] for r in self.server.results], ["nothing_to_publish", "failed"])
        self.assertEqual(self.server.results[0]["reason"], "No useful new material.")
        self.assertFalse(self.server.results[1]["error"]["retryable"])

    def test_old_logs_expire_without_losing_an_unacknowledged_result(self):
        self.server.add()
        self.server.lose_result_responses = 1
        self.execute()
        for directory in (self.root / "state/attempts").iterdir():
            os.utime(directory, (0, 0))
        self.assertEqual(self.execute(), 0)
        self.assertEqual(len(self.captures()), 1)
        self.assertEqual(self.server.results[0], self.server.results[1])
        self.assertEqual(list((self.root / "state").rglob("prompt.txt")), [])

    def test_expired_attempts_take_claude_code_saved_files_with_them(self):
        home = self.root / "home"
        self.server.add(0)
        self.server.add(1)
        self.fake_config["claude_stores"] = True
        with patch.dict(os.environ, {"HOME": str(home)}):
            os.environ.pop("CLAUDE_CONFIG_DIR", None)
            self.assertEqual(self.execute(), 0)
            logs = (self.root / "state/attempts").resolve()
            expired, current = sorted(logs.iterdir())
            stores = (home / ".claude/projects", home / "Library/Caches/claude-cli-nodejs")

            def saved(path):
                return [store / re.sub("[^a-zA-Z0-9]", "-", str(path)) for store in stores]

            for directory in saved(current) + saved(expired):
                self.assertTrue(directory.is_dir())
            stale = saved(logs / ("0" * 32))
            unrelated = [store / name for store in stores for name in (
                "-Users-owner-project", saved(logs / "notes")[0].name)]
            for directory in stale + unrelated:
                directory.mkdir(parents=True)
            finished = expired / "finished.json"
            finished.write_text(json.dumps(dict(json.loads(finished.read_text()), at=0)))
            self.assertEqual(self.execute(), 0)
        self.assertFalse(expired.exists())
        for directory in saved(expired) + stale:
            self.assertFalse(directory.exists(), directory)
        for directory in [current] + saved(current) + unrelated:
            self.assertTrue(directory.is_dir(), directory)

    def test_overlapping_start_does_not_claim_twice(self):
        self.server.add()
        self.fake_config["delay"] = .3
        (self.root / "fake.json").write_text(json.dumps(self.fake_config))
        with ThreadPoolExecutor(max_workers=1) as pool:
            first = pool.submit(run, self.settings)
            deadline = time.monotonic() + 5
            while not self.captures() and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertEqual(run(self.settings), 0)
            self.assertEqual(first.result(), 0)
        self.assertEqual(len(self.server.claims), 1)

    def test_api_authentication_failure_stops_before_claiming(self):
        self.server.add()
        self.server.failures["/check-ins"] = [1, 403]
        with self.assertRaisesRegex(Exception, "HTTP 403"):
            self.execute()
        self.assertEqual(self.server.claims, {})
        self.assertEqual(self.captures(), [])

    def test_crashed_research_gets_an_explicit_replacement_attempt(self):
        self.server.add()
        self.fake_config["kill_supervisor"] = True
        (self.root / "fake.json").write_text(json.dumps(self.fake_config))
        config = self.root / "worker.json"
        config.write_text(json.dumps(self.settings))
        config.chmod(0o600)
        crashed = subprocess.Popen(
            [sys.executable, "-B", "-m", "news.worker", "--config", str(config)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        try:
            (self.root / "supervisor.tmp").write_text(str(crashed.pid))
            (self.root / "supervisor.tmp").replace(self.root / "supervisor.pid")
            crashed.communicate(timeout=WAIT_LIMIT)
        finally:
            if crashed.poll() is None:
                crashed.kill()
            crashed.communicate(timeout=5)
        self.assertEqual(crashed.returncode, -9)
        self.assertEqual(self.server.results, [])
        self.fake_config["kill_supervisor"] = False
        # Wait for the inherited process lock to close after research exits.
        deadline = time.monotonic() + STOP_LIMIT
        with (self.root / "state/worker.lock").open("a") as lock:
            while True:
                try:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    self.assertLess(time.monotonic(), deadline)
                    time.sleep(.01)
        self.assertEqual(self.execute(), 0)
        requests = [body for _, path, body in self.server.requests if path.endswith("/claim")]
        self.assertEqual(len(requests), 2)
        self.assertEqual(requests[1]["replace_attempt_id"], "attempt0")
        self.assertNotEqual(requests[0]["ownership_token"], requests[1]["ownership_token"])
        self.assertEqual(len(self.server.results), 1)

    def test_orphaned_research_and_descendants_stop_before_restart(self):
        self.server.add()
        # The research outlasts STOP_LIMIT, so only its guardian can stop it in time.
        self.fake_config.update(delay=600, descendant=True)
        (self.root / "fake.json").write_text(json.dumps(self.fake_config))
        config = self.root / "worker.json"
        config.write_text(json.dumps(self.settings | {"attempt_timeout_seconds": 1}))
        config.chmod(0o600)
        code = '''
import sys, types
from news import worker, worker_claude
worker_claude.sys = types.SimpleNamespace(executable=sys.argv.pop(1))
sys.exit(worker.main())
'''
        supervisor = subprocess.Popen(
            [sys.executable, "-B", "-c", code, self.held_python(), "--config", str(config)],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        pids = []
        try:
            ready = self.root / "research-pids.json"
            deadline = time.monotonic() + WAIT_LIMIT
            while not ready.exists():
                self.assertIsNone(supervisor.poll())
                self.assertLess(time.monotonic(), deadline)
                time.sleep(.01)
            pids = json.loads(ready.read_text())
            supervisor.kill()
            supervisor.communicate(timeout=5)
            self.assertEqual(supervisor.returncode, -signal.SIGKILL)

            def running(pid):
                try:
                    state = subprocess.run(
                        ["ps", "-o", "stat=", "-p", str(pid)],
                        capture_output=True, text=True, timeout=WAIT_LIMIT,
                    ).stdout.strip()
                except subprocess.TimeoutExpired:
                    self.fail(f"ps timed out while checking PID {pid}")
                return bool(state) and not state.startswith("Z")

            # Give a guardian that wrongly stops with its supervisor, not at the deadline, time to do so.
            time.sleep(.5)
            self.assertTrue(all(running(pid) for pid in pids), "Orphaned research stopped before its deadline")
            pending = self.root / "state/pending/run0.json"
            original = pending.read_bytes()
            request_count = len(self.server.requests)
            self.assertEqual(run(self.settings), 0)
            self.assertEqual(len(self.server.requests), request_count)
            self.assertEqual(len(self.server.claims), 1)

            self.release_deadlines()
            deadline = time.monotonic() + STOP_LIMIT
            while any(running(pid) for pid in pids) and time.monotonic() < deadline:
                time.sleep(.02)
            self.assertFalse(any(running(pid) for pid in pids), "Orphaned research outlived its deadline")
            with (self.root / "state/worker.lock").open("a") as lock:
                while True:
                    try:
                        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        self.assertLess(time.monotonic(), deadline, "The attempt did not release its lock")
                        time.sleep(.01)
            self.assertEqual(pending.read_bytes(), original)
            self.fake_config = {"result": RESULT}
            self.assertEqual(self.execute(), 0)
            requests = [body for _, path, body in self.server.requests if path.endswith("/claim")]
            self.assertEqual(len(requests), 2)
            self.assertEqual(requests[1]["replace_attempt_id"], "attempt0")
            self.assertEqual(len(self.server.results), 1)
        finally:
            if supervisor.poll() is None:
                supervisor.kill()
            supervisor.communicate(timeout=5)
            if pids:
                try:
                    os.killpg(pids[0], signal.SIGKILL)
                except ProcessLookupError:
                    pass

    def test_every_api_request_identifies_the_worker(self):
        self.server.add()
        self.assertEqual(self.execute(), 0)
        self.assertEqual({method for method, _, _ in self.server.requests}, {"GET", "POST"})
        self.assertEqual(set(self.server.user_agents), {"News-Worker/1"})

    def test_http_retries_use_identical_claim_and_result_payloads(self):
        self.server.add()
        self.settings["http_retry_delays"] = [0, 0, 0]
        self.server.lose_claim_responses = 1
        self.server.lose_result_responses = 1
        self.assertEqual(self.execute(), 0)
        claims = [body for _, path, body in self.server.requests if path.endswith("/claim")]
        self.assertEqual(claims[0], claims[1])
        self.assertEqual(self.server.results[0], self.server.results[1])
        self.assertEqual(len(self.captures()), 1)

    def test_one_undeliverable_result_does_not_block_other_reporters(self):
        self.server.add(0)
        self.server.add(1)
        self.server.failures["/runs/run0/result"] = [20, 503]
        self.assertEqual(self.execute(), 1)
        self.assertEqual(len(self.captures()), 2)
        self.assertEqual(len(self.server.receipts), 1)
        self.assertEqual(self.server.results[0]["articles"], [ARTICLE])
        self.assertEqual(len(list((self.root / "state/pending").glob("*.json"))), 1)

    def test_truncated_claim_and_result_responses_retry_identical_payloads(self):
        self.server.add()
        self.settings["http_retry_delays"] = [0, 0, 0]
        self.server.truncated_responses = {
            "/api/v1/worker/runs/run0/claim": 1,
            "/api/v1/worker/runs/run0/result": 1,
        }
        self.assertEqual(self.execute(), 0)
        claims = [body for _, path, body in self.server.requests if path.endswith("/claim")]
        self.assertEqual(len(claims), 2)
        self.assertEqual(claims[0], claims[1])
        self.assertEqual(len(self.server.results), 2)
        self.assertEqual(self.server.results[0], self.server.results[1])
        self.assertEqual(len(self.server.receipts), 1)
        self.assertEqual(len(self.captures()), 1)

    def test_truncated_result_remains_pending_while_other_reporters_progress(self):
        self.server.add(0)
        self.server.add(1)
        self.server.truncated_responses["/api/v1/worker/runs/run0/result"] = 2
        self.assertEqual(self.execute(), 1)
        self.server.add(2)
        self.assertEqual(self.execute(), 1)
        self.assertEqual(len(self.server.receipts), 3)
        self.assertEqual(len(self.captures()), 3)
        self.assertEqual(len(list((self.root / "state/pending").glob("*.json"))), 1)
        self.assertEqual(self.execute(), 0)
        self.assertEqual(len(self.captures()), 3)
        self.assertEqual(list((self.root / "state/pending").glob("*.json")), [])

    def test_invalid_archive_pages_become_explicit_research_failures(self):
        original = self.server.respond
        for page in ({"has_more": False}, {"articles": None, "has_more": False}, {"articles": [], "has_more": 0}):
            with self.subTest(page=page):
                number = len(self.server.claims)
                self.server.add(number)
                self.server.respond = lambda method, path, body: (200, page) if "/articles/manifest" in path else original(method, path, body)
                self.assertEqual(self.execute(), 1)
                results = [body for _, path, body in self.server.requests if path == f"/api/v1/worker/runs/run{number}/result"]
                self.assertEqual(len(results), 3)
                self.assertTrue(all(body["outcome"] == "failed" for body in results))
        self.assertEqual(self.captures(), [])

    def test_damaged_pending_record_does_not_block_saved_results_or_discovery(self):
        self.server.add(0)
        self.server.lose_result_responses = 1
        self.assertEqual(self.execute(), 1)
        damaged = self.root / "state/pending/damaged.json"
        damaged.write_text("not JSON")
        self.server.add(1)
        self.assertEqual(self.execute(), 1)
        self.assertEqual(len(self.server.receipts), 2)
        self.assertEqual(len(self.captures()), 2)
        self.assertEqual(damaged.read_text(), "not JSON")
        self.assertEqual(list(damaged.parent.glob("*.json")), [damaged])

    def test_one_local_write_failure_does_not_skip_other_runs_retry_rounds(self):
        import io
        self.server.add(0)
        self.server.add(1)
        self.fake_config["result"] = {
            "outcome": "failed", "articles": [], "reason": "",
            "error": {"code": "source_unavailable", "message": "Try again.", "retryable": True},
        }
        replace = os.replace
        def replace_file(source, destination):
            if Path(destination).name == "run0.json":
                raise OSError("private-state-sentinel")
            return replace(source, destination)
        errors = io.StringIO()
        with patch("os.replace", side_effect=replace_file), patch("sys.stderr", errors):
            self.assertEqual(self.execute(), 1)
        self.assertEqual(len(self.server.results), 3)
        self.assertTrue(all(path.endswith("/runs/run1/result") for _, path, _ in self.server.requests if path.endswith("/result")))
        self.assertNotIn("private-state-sentinel", errors.getvalue())

    def test_agent_environment_excludes_api_keys_and_worker_credentials(self):
        from unittest.mock import patch
        self.server.add()
        # The worker's own key comes only from its .env file, never from a shell that loaded one.
        with patch.dict(os.environ, {
            "ANTHROPIC_API_KEY": "paid-key-fixture", "ANTHROPIC_AUTH_TOKEN": "paid-token-fixture",
            "CLAUDE_CODE_OAUTH_TOKEN": "inherited-token-fixture", "CF_ACCESS_CLIENT_SECRET": "service-secret-fixture",
            "NEWS_ANTHROPIC_API_KEY": "shell-key-fixture",
        }):
            self.assertEqual(self.execute(), 0)
        captured = json.dumps(self.captures())
        captured += (self.root / "qmd-calls.jsonl").read_text()
        for secret in ("paid-key-fixture", "paid-token-fixture", "inherited-token-fixture", "service-secret-fixture",
                       "shell-key-fixture", "test-secret"):
            self.assertNotIn(secret, captured)
        for path in (self.root / "state/attempts").rglob("*"):
            if path.is_file():
                self.assertNotIn("test-secret", path.read_text())

    def test_archive_download_follows_all_pages_and_supplies_recent_summaries(self):
        self.server.add()
        self.server.archive += [dict(ARTICLE, id=f"older{n}", reporter_id="another-reporter") for n in range(101)]
        self.assertEqual(self.execute(), 0)
        archive = self.root / "state/history/current/articles"
        self.assertEqual({p.stem for p in archive.glob("*.md")}, {a["id"] for a in self.server.archive})
        self.assertTrue(any("page=2" in path for _, path, _ in self.server.requests))

    def test_unusable_claude_login_reports_failure_but_still_acknowledges_paused_work(self):
        for number, problem in enumerate(("expired", "api_key", "codex_settings")):
            with self.subTest(problem=problem):
                self.server.add(2 * number)
                self.server.add(2 * number + 1, paused=True)
                settings = dict(self.settings)
                self.fake_config["login_failure"] = problem == "expired"
                self.fake_config["auth_method"] = "api_key" if problem == "api_key" else "claude.ai"
                if problem == "codex_settings":
                    self.settings.update(codex="/mock/codex", reasoning_effort="high")
                before = len(self.server.results)
                self.assertEqual(self.execute(), 1)
                self.settings = settings
                self.assertEqual(self.captures(), [])
                outcomes = [r["outcome"] for r in self.server.results[before:]]
                self.assertEqual(outcomes.count("skipped_paused"), 1)
                self.assertEqual(outcomes.count("failed"), 3)

    def test_unavailable_history_tools_cannot_publish(self):
        self.server.add()
        self.fake_config["history_status"] = "failed"
        self.assertEqual(self.execute(), 1)
        self.assertEqual(len(self.captures()), 3)
        self.assertEqual(len(self.server.results), 3)
        self.assertTrue(all(r["outcome"] == "failed" and r["error"]["retryable"] and not r["articles"] for r in self.server.results))

    def test_unavailable_page_browser_cannot_publish(self):
        self.server.add()
        self.fake_config["fetch_status"] = "failed"
        self.assertEqual(self.execute(), 1)
        self.assertEqual(len(self.captures()), 3)
        self.assertTrue(all(r["outcome"] == "failed" and r["error"]["retryable"] and not r["articles"] for r in self.server.results))
        failures = [json.loads(p.read_text())["message"] for p in (self.root / "state" / "attempts").glob("*/failure.json")]
        self.assertEqual(failures, ["Claude Code could not start the News page browser."] * 3)

    def test_check_starts_the_page_browser_without_claiming_work(self):
        self.server.add()
        config = self.root / "worker.json"
        config.write_text(json.dumps(self.settings))
        config.chmod(0o600)
        (self.root / "fake.json").write_text(json.dumps(self.fake_config))
        result = subprocess.run([sys.executable, "-B", "-m", "news.worker", "--config", str(config), "--check"],
                                capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("page browser", result.stdout)
        self.assertEqual(self.server.claims, {})
        self.assertEqual(self.captures(), [])

    def test_history_preparation_claims_no_work_and_calls_no_reporter(self):
        self.server.add()
        config = self.root / "worker.json"
        config.write_text(json.dumps(self.settings))
        config.chmod(0o600)
        result = subprocess.run([sys.executable, "-B", "-m", "news.worker", "--config", str(config), "--prepare-history"],
                                capture_output=True, text=True, timeout=WAIT_LIMIT)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("1 articles. No jobs claimed", result.stdout)
        self.assertEqual(self.captures(), [])
        self.assertEqual(self.server.claims, {})
        self.assertTrue(all("/articles/" in path for _, path, _ in self.server.requests))

    def retry_command(self):
        config = self.root / "worker.json"
        config.write_text(json.dumps(self.settings))
        config.chmod(0o600)
        (self.root / "fake.json").write_text(json.dumps(self.fake_config))
        return subprocess.run([sys.executable, "-B", "-m", "news.worker", "--config", str(config), "--retry-failed"],
                              capture_output=True, text=True, timeout=WAIT_LIMIT)

    def test_retry_failed_reopens_failures_then_researches_them_immediately(self):
        self.server.add(0)
        self.server.add(1)
        failed = self.server.runs.pop()
        self.server.reopenable.append(failed)
        result = self.retry_command()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("Reopened Reporter 1 (2026-09-27)", result.stdout)
        routes = [path for method, path, _ in self.server.requests if method == "POST"]
        self.assertEqual(routes[0], "/api/v1/worker/retries")
        self.assertEqual(self.server.requests[0][2], {})
        self.assertEqual(sorted(r["reporter"]["id"] for r in map(json.loads, (
            c["prompt"].split("Assignment JSON:\n", 1)[1] for c in self.captures()))), ["reporter0", "reporter1"])
        self.assertEqual([r["outcome"] for r in self.server.results], ["published", "published"])

        result = self.retry_command()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("No failed runs can be retried", result.stdout)

    def test_retry_failed_refuses_while_a_batch_holds_the_lock(self):
        self.server.reopenable.append(self.server.add())
        self.server.runs.clear()
        state = Path(self.settings["state_dir"])
        state.mkdir(mode=0o700, parents=True)
        with (state / "worker.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = self.retry_command()
        self.assertEqual(result.returncode, 1)
        self.assertIn("The worker is running", result.stderr)
        self.assertEqual(self.server.requests, [])
        self.assertEqual(len(self.server.reopenable), 1)

    def test_broken_history_is_an_explicit_failure_and_paused_work_still_finishes(self):
        self.server.add(0)
        self.server.add(1, paused=True)
        (self.root / "qmd-settings.json").write_text(json.dumps({"fail": "embed"}))
        self.assertEqual(self.execute(), 1)
        self.assertEqual(self.captures(), [])
        outcomes = [r["outcome"] for r in self.server.results]
        self.assertEqual(outcomes.count("skipped_paused"), 1)
        self.assertEqual(outcomes.count("failed"), 3)

    def test_hidden_history_model_failure_cannot_be_accepted_as_success(self):
        for index, diagnostic in enumerate((
            "Batch embedding error", "Embedding error for text", "Embedding error",
            "Structured query expansion failed",
            "Reranker unavailable — skipping reranking",
        )):
            with self.subTest(diagnostic=diagnostic):
                self.server.add(index)
                self.fake_config["result"] = RESULT if index % 2 == 0 else {
                    "outcome": "nothing_to_publish", "articles": [],
                    "reason": "No new stories after searching history.", "error": None,
                }
                (self.root / "qmd-settings.json").write_text(json.dumps({"query_failure": diagnostic}))
                before = len(self.server.results)
                attempts = len(self.captures())
                self.assertEqual(self.execute(), 1)
                results = self.server.results[before:]
                self.assertEqual(len(results), 3)
                self.assertTrue(all(r["outcome"] == "failed" and r["error"]["retryable"] and not r["articles"] for r in results))
                self.assertEqual(len(self.captures()), attempts + 1)
