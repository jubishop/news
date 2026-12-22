---
name: news-reporters
description: Create, inspect, edit, pause, resume, or delete reporters and contractor schedules in the News production newsroom. Use for reporter administration, not changes to the reporting worker or application code.
disable-model-invocation: false
---

# Manage News reporters

Make the owner's requested reporter changes, and only those, with the
[helper](scripts/reporters.py), which runs the deployed application's reporter
functions on the VPS over SSH. Run
`.agents/skills/news-reporters/scripts/reporters.py --help` for its commands,
connection defaults, reporter fields, schedule rules, and errors.

## Choose the reporter and assignment

List reporters before creating or changing one, and `show` the one you will
change. Resolve an ambiguous target with the owner, and reuse an existing
reporter when the request is an edit.

For a new reporter, turn the request into clear instructions about the topic,
coverage period, useful sources, and expected report. Research event dates
when the schedule depends on them, as Pacific calendar dates, including
daylight-saving changes. Report unknown event dates instead of inventing them.

## Coverage and reporting history

When you create a recurring news or research prompt, or edit one's coverage
rules, give it this text with a first-report window that suits the assignment:

> For the first report, cover the past seven days. After that, cover new
> developments from the end of your last successful report's stated coverage
> period through the current research time, including gaps from missed or
> failed runs. Use the researched period, not the publication or run time, as
> that boundary. When there is nothing to publish, name the period you
> researched in the reason; an earlier "nothing to publish" result sets the
> boundary only if its reason makes the period clear. Failed and paused runs
> never set it. If the boundary is uncertain or only a calendar date, search
> an overlapping period and remove repeats.
>
> Avoid repeating earlier coverage. Revisit a story only for a material new
> finding, correction, or other development, and explain what changed. A new
> article about an old finding does not make the finding new.
>
> Keep coverage windows and research cutoff timestamps out of titles,
> summaries, and bodies, and start the body with the story. Keep dates that
> are part of the story, such as event and release dates.

When a calendar or event window defines the task, such as a previous month's
book releases, activities for an upcoming weekend, or recaps of assigned
games, keep that window in place of the first paragraph. For recommendation
lists, have the reporter consult prior lists and follow the owner's rules
about repeats. When editing a prompt, preserve the owner's explicit time
windows and unrelated instructions.

The worker already searches
[article history](../../../docs/article-history-search.md) and records
coverage dates as article metadata, so a prompt needs to say only how its beat
uses history. The worker interprets the window; the server never computes one,
under the
[coverage rules](../../../docs/product-design.md#reporting-memory-and-coverage-window).

## Run the helper

Pass reporter JSON on stdin, such as from a quoted heredoc, or in a private
file, never interpolated into a shell command, and keep private requests out
of Git. Instruction changes can reopen exhausted contractor work under the
[contractor rules](../../../docs/contractor-schedules.md). Deletion cancels
unstarted work but keeps articles, history, and results from an attempt
already underway.

## Verify and recover

Report the resulting schedule and any meaningful limitations. When the helper
reports a stale version or an unknown outcome, read the reporter again before
any retry and reconcile the owner's request with what is saved. Don't restore
the helper's pre-change backup over the whole database on your own; that could
overwrite later work.

The helper doesn't retry runs. To retry a reporter's failed latest run, follow
[retrying failed runs](../../../docs/worker-operations.md#retrying-failed-runs).

Use the owner's normal administrative SSH access; the restricted deployment
key cannot run this helper. Consult the
[hosting record](../../../memory/production-hosting.md) if the helper can't
reach the VPS, and don't change authentication or deployment setup to complete
reporter administration.
