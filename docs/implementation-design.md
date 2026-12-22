---
status: current
---

# Implementation design

This document develops the technical approach for the accepted
[product requirements](product-design.md). Python, Flask, and SQLite are
selected. Accepted choices, deployment observations, and recommendations are
identified separately. Server v1 runs at `news.jubishop.com`, released from
`main` by the [deployment workflow](deployment.md), and the Claude Code
reporting worker runs on the owner's Mac, as
[worker operations](worker-operations.md) describes.

The implemented [server contract](server-contract.md) defines records, article
payloads, browser routes, and worker API operations for the first phase.
The [database schema](database-schema.md) is the accepted six-table baseline;
its implemented SQL and protocol are linked from the contract.

The September 28 [contractor extension](contractor-schedules.md) supports a
finite list of dates under the existing reporter category and schema. Acceptance
includes one catch-up for overdue dates plus today, recovery of exhausted older
dates through later success, and retirement only after all dates are satisfied.
The server preserves old schedules and snapshots. HTTP, browser, and worker
integration tests cover these rules; recurring scheduling remains unchanged.

## Implementation sequence

Accepted on September 25, 2026: implement and deploy the newsroom server on
the VPS first. Bring that server to a v1 the owner is happy with before
separately implementing the reporting worker on one of the owner's local
machines. The [worker design](reporting-worker.md#model-engine) now selects Claude
Code with Claude Sonnet 5.6 by default on the current Mac, starting daily at 06:00 Pacific. See
[worker operations](worker-operations.md) for implementation and commissioning.

The owner narrowed the initial implementation task: use a worktree under
`worktrees/`, open a PR, and stop before merge or deployment. This does not
change the server-before-worker product sequence.

After server v1 merged, the owner requested [automatic deployment](deployment.md)
from `main`, including migrations and required maintenance. That release work
supersedes the earlier PR-only task boundary.

The owner requested this sequence; no further reason was stated. It allowed
the reading experience, reporter management, storage, and API to be evaluated
before adding real AI reporting. The tradeoff was that server acceptance could
not establish research quality or prove the later worker integration.

The first phase included the server side of the worker API and its job
lifecycle, defined then so the later worker could use it. Model integration,
research tools, and local worker deployment belonged to the second phase and
were not prerequisites for completing the server.

### Proposed server acceptance approach

These were engineering recommendations for making server v1 reviewable without
a production worker:

- Verify the [backup policy](backups.md) with an isolated database restore,
  paginated storage measurements, threshold crossing and recovery, and failed
  notification delivery. Check that backups continue above the threshold and
  that a failed measurement cannot clear an existing warning.

- Exercise reporter creation, instruction and schedule edits, pause/resume,
  removal, and one-time assignments through the newsroom. Verify that paused
  days require no new research, an explicit pause acknowledgment satisfies the
  expected signal, and the reporter's configuration and history remain available.
- Create and change schedules before and after the daily worker check. Verify
  that the first newly scheduled date is after today, today's existing work
  stays intact, and the newsroom preview matches the saved first due date.
  Reject new one-time dates of today or earlier. Use Pacific calendar days,
  including across daylight-saving changes.
- Verify that recurring reporters can change between daily, weekly, and monthly
  schedules, while edits crossing between recurring and one-time are rejected.
  Creating a new reporter must not reassign another reporter's history.
- Verify monthly schedules for the 29th, 30th, and 31st in shorter months,
  including leap-year February. Preserve the selected day so a 31st schedule
  returns to the 31st after a short month instead of permanently changing it.
- Submit a pause acknowledgment and verify that it records worker contact
  without creating an article or claiming successful research. Withhold the
  expected signal and verify that pausing does not hide the missing communication.
- Resume a recurring reporter after a skipped occurrence and verify that it
  follows its normal schedule without creating catch-up work for that skip.
  Resume before today's pending occurrence is claimed and verify that it can
  run today. Resume a contractor after its due date and pause acknowledgment;
  verify that it can complete the original assignment through a new attempt
  while retaining the acknowledgment and original due date.
- Start a run through the API, pause its reporter through the newsroom, and
  submit its result. Verify that the valid result is accepted and its articles
  appear while the reporter remains paused.
- Repeat with deletion of a reporter whose work has started. Its incoming
  result must publish with original attribution, while the reporter stays
  removed from the active roster and receives no future assignments.
- Verify that ongoing new reporting for a deleted reporter is rejected and
  creates an alert,
  while an identical retry of a previously accepted submission creates neither
  another article nor a false alert.
- Verify that a daily work fetch with an empty assignment list still records
  worker contact, and that contact does not conceal missing individual results.
- Simulate a worker outage spanning several reporting days and reporters.
  Verify one logical outage email, no daily reminders or separate missing-run
  emails for that outage, and continued visibility of all missing work. While
  worker contact is healthy, exhaust one run's retries and verify its own alert.
- Verify that a contractor leaves the active roster after publishing or a
  successful empty result satisfies its last remaining date. Failure, lateness, and pause acknowledgments keep
  it visible with its status, and completing it preserves its articles.
- Exhaust a contractor's retry allowance, then save changed instructions in
  the newsroom. Verify that the same assignment becomes eligible for a fresh
  bounded allowance and retains its earlier attempts. Unchanged saves, name
  edits, and repeated daily checks must not replenish that allowance. A paused
  or deleted reporter must still follow its respective eligibility rules.
- Withhold worker contact past a contractor's due day. Verify that the same
  assignment remains available with its original due date when contact resumes.
  Accept a successful empty result explaining that the assignment is no longer
  useful, without adding server-side expiration or usefulness inference.
- Use a small test client and deterministic article fixtures to exercise the
  real API: obtain work and context, submit articles, report nothing to publish,
  and report failure. This client performs no AI work.
- Record a start notification, then simulate the worker disappearing before
  submission. Verify that the server has an attempt but no article. Exercise
  replacement within the retry limit and reject new results from the replaced
  attempt. Simulate losing an acknowledgment after a successful submission;
  replay the saved result and verify that it returns the original receipt
  without duplicate publication. Local result storage belonged to the later
  worker phase; server v1 tests use deterministic saved payloads.
- Verify automatic article availability, feed filtering, historical
  attribution, and recoverable article deletion through the reading UI and
  newsroom. Use varied fixtures, including a five-item roundup and multiple
  articles from one run, to test the stored content format. Include inline
  links and externally loaded images, verifying their rendering at narrow and
  wide page widths. Verify that missing images leave the article readable and
  that the server does not fetch or store image content.
- Restore an article before its 30-day Trash deadline, and reject restoration
  at and after the deadline. Run cleanup and verify removal of its content and
  search entries. Retry the original accepted worker submission after purge;
  it must return its old receipt without recreating any article. Verify that
  restore and purge cannot race into resurrecting expired content.
- Verify the job lifecycle through the public interface, including missed
  results, day-based schedules and overdue detection, retries, duplicate submissions,
  catch-up assignments, and recovery after server restart. Use controlled time in
  automated tests so these checks do not require waiting for real deadlines.
- Store, return, and filter each article's worker-supplied coverage dates.
  Include past and future spans distinct from scheduled and publication dates.
  Verify that the server never supplies missing coverage dates or derives a
  research window from cadence or run outcomes.
- Validate anonymous reading and authenticated API access, worker permissions,
  persistence and restoration, and deployment at `news.jubishop.com`. Under the
  accepted newsroom access rule, verify that anonymous visitors cannot view
  reporter instructions or perform management actions. Keep test data separate
  from the owner's real reporting history.

Automated tests must run real server logic with fakes only at external-system
boundaries, following the [testing workflow](foundation/engineering-policy.md#test-driven-development).
The deployed server and representative fixtures gave the owner a concrete v1
to assess, and worker implementation followed that server milestone. The
[server contract](server-contract.md) now specifies the
API, bounds, and recovery choices; the [operations guide](server-operations.md)
records runtime, validation, and rollout steps.

## Existing deployment context

The [hosting decision](product-design.md#hosting-constraint) puts News at
`news.jubishop.com` on a VPS shared with other applications. Current capacity
can grow; it is not a permanent product limit.

Reviewed on September 24, 2026:

- `~/projects/vps-infra` contains the shared host and Cloudflare procedures.
  The documented setup uses Ubuntu, systemd services, Caddy as the web proxy,
  and Cloudflare-proxied DNS. The root domain uses GitHub Pages; the relevant
  application hosting pattern is the VPS subdomains.
- `~/projects/kidsbank/memory/project_deployment.md` documents a Node.js and
  Express application with SQLite and Cloudflare Access.
- `~/projects/trading/docs/DEPLOYMENT.md` documents Python, Flask, gunicorn,
  SQLite, and cron jobs. Its current app instructions and deployment guide
  say it is public. The older shared infrastructure memory still describes
  Cloudflare Access for Trading; do not copy that stale access assumption.
- `~/projects/screenr/docs/application-stack.md` and `docs/deployment.md`
  describe TypeScript, Next.js, PostgreSQL, separate web and worker services,
  resource limits, and release builds outside the VPS. Screenr manages its
  own authentication. Its stack is evidence of the host's deployment options,
  not a requirement to select the same stack for News.

A read-only host check on September 24, 2026 found two logical CPUs, 1,920 MiB
of RAM, no swap, and about 37 GiB of disk capacity. This is deployment context,
not a measurement of News resource use or a capacity guarantee. The
[operations guide](server-operations.md#release-and-first-rollout) sets the
deployed service's resource limits and calls for measuring its actual use
alongside the host's other applications.

## Loose workload estimate

On September 24, 2026, the owner accepted about ten recurring reporters,
mostly weekly with some daily runs, plus occasional contractors as an early
planning estimate. They questioned the need to specify this now. Treat it
only as context for initial job concurrency and cost estimates, not as a
product limit, capacity commitment, or prerequisite for further design.

## Accepted core stack

Accepted on September 24, 2026: use Python, Flask with Jinja templates, and
SQLite, with a separate Python reporting worker. The owner accepted the
recommendation; their reason was not stated. The engineering rationale follows
the reading and newsroom requirements, not an assumed preference from
neighboring projects.

| Component | Responsibility | Reason and tradeoff |
| --- | --- | --- |
| Flask and Jinja | Render the reading feed, article pages, and newsroom forms from database records. | The agreed UI is mainly reading, filtering, and editing settings. Templates support this directly. A richer browser application remains possible but would require additional interface work. |
| SQLite through Python's `sqlite3` | Store reporters, articles, run state, and pending work. | Local structured data and short writes fit the starting application. It needs no separate database server, but concurrent writers must keep transactions short. |
| Separate Python worker | Claim reporting work, call research services, and submit results or errors. | Research continues independently of a browser request and can run on a different host. The application must own durable job state and recovery rules. |
| Existing Caddy and systemd | Route HTTPS traffic and supervise VPS application processes. | Fits the shared host's deployment model. Service settings and resource limits should track measured use. The Mac worker runs under its own LaunchAgent instead. |

Article content stays in the database using the
[selected article format](product-design.md#structured-article-storage).
Changing page templates does not regenerate or change the stored reporting.
Keep database access and reporting logic outside page handlers so UI changes
can reuse the same application logic.

Flask supplies routing and integrates Jinja; it does not supply a database
layer or form validation. Its official
[design notes](https://flask.palletsprojects.com/en/stable/design/) describe
those boundaries. Use a production application server behind Caddy under
the [deployment guidance](https://flask.palletsprojects.com/en/stable/deploying/).
Run durable research outside web handlers, consistent with Flask's
[background-task guidance](https://flask.palletsprojects.com/en/stable/async-await/#background-tasks).
Python's documented [SQLite interface](https://docs.python.org/3/library/sqlite3.html)
provides the local database connection. Sources checked on September 24, 2026.

The selected stack left concrete choices for request validation, request
protection, migrations, research tools, and job recovery; a small web framework
does not remove those responsibilities. The [server contract](server-contract.md),
[deployment workflow](deployment.md#migrations-and-other-release-work), and
[worker operations](worker-operations.md) record them. No performance comparison
or capacity benchmark has been run. Reconsider the framework if the desired
browser interactions materially change the balance.

## Newsroom and worker boundary

The accepted [worker design](reporting-worker.md) keeps the newsroom as a
data and coordination service with no AI execution. Workers poll its API for
jobs and context and submit articles or explicit run outcomes. The newsroom
can monitor overdue work without performing the reporting itself.

The [model decision](reporting-worker.md#model-engine) selects Claude Code
with Claude Sonnet 5.6 by default, high effort, built-in web search, and the worker's
[page browser](worker-operations.md#page-browser). The [worker host](reporting-worker.md#worker-location)
is the current Mac. The [operations guide](worker-operations.md) covers the
implementation. The worker API remains separate from the model interface.

## Access boundary

The accepted [audience decision](product-design.md#audience-and-ownership)
makes the reading site public, the newsroom owner-only, and the API
authenticated. Keep public page rendering independent of worker credentials;
Flask can render articles from its database without exposing an anonymous data API.

Accepted on September 25, 2026: use Cloudflare Access for owner browser sign-in
to the newsroom and a dedicated service token for the worker API. Keep reading
pages public. News still enforces the permissions of the authenticated owner
and worker; authentication alone does not authorize every application action.

The owner accepted the recommendation; no further reason was stated. It fits
the existing Cloudflare hosting setup and the KidsBank access pattern. The
tradeoff is a dependency on Cloudflare Access for protected requests and the
need to configure separate owner and worker policies and credentials.

Accepted on September 26, 2026: use Google sign-in through Cloudflare Access
for the owner, with one-month application and global login sessions. The owner
reported unreliable emailed codes and frequent login friction. This changes
the browser login method; the owner email restriction and separate worker
authentication still apply. Configure the shared Google connection through
the `vps-infra` Cloudflare procedures. Google login and the newsroom page were
verified in the owner's browser on September 26, 2026.

| Surface | Access |
| --- | --- |
| Feed, article pages, and reporter filtering | Public, under the accepted reading requirement. |
| Newsroom, reporter prompts, detailed run history, and management actions | Cloudflare Access browser sign-in restricted to the owner. |
| Worker API | Dedicated Cloudflare Access service token, limited to jobs, history, and result submission. |
| Any other API endpoints | Authentication required; permissions depend on the operation. |

Cloudflare's official
[self-hosted application guide](https://developers.cloudflare.com/cloudflare-one/access-controls/applications/http-apps/self-hosted-public-app/)
documents browser authentication and access policies. Its
[service tokens](https://developers.cloudflare.com/cloudflare-one/access-controls/service-credentials/service-tokens/)
support automated API access without interactive sign-in. Its
[application-path documentation](https://developers.cloudflare.com/cloudflare-one/access-controls/policies/app-paths/)
supports policies on selected paths. These capabilities were checked on
September 25, 2026.

Provider configuration is part of first-time provisioning. Cover protected
paths themselves and their descendants. Verify that direct origin access
cannot bypass authentication and that worker credentials cannot authorize
newsroom mutations. Derive application identity from verified authentication,
not arbitrary client-supplied identity headers. Map worker credentials to a
stable logical worker identity so credential rotation need not reset history.
Verify the live configuration during rollout; the release workflow does not
change Cloudflare policies.

## Email delivery

Accepted on September 25, 2026: use the owner's existing Resend account for
operational alerts with a separate News sender. During production provisioning
on the same date, the owner explicitly authorized reuse of the existing
sending-only key from `~/.env`. This supersedes the earlier dedicated-key
requirement. Keep the alert recipient and credentials in deployment configuration,
outside the public repository. The sender is
`News <news@jubishop.com>`.

The owner accepted the recommendation; no further reason was stated. Screenr's
`docs/deployment.md` and `.env.example`, reviewed on September 25, 2026, already
describe Resend with a `jubishop.com` sender. This reuses an existing service.
The tradeoff is that alert delivery depends on Resend and its account limits.
Since November 16, 2026, vps-infra's alert settings sync carries a key
rotation in `~/.env` to News's copies, as
[setup step 4](server-operations.md#provisioning-prerequisites) describes.
The existing key
can send email but cannot create a separate key. No further reason for the
reuse decision was stated. Production configuration contains the approved key.

Resend's [API-key documentation](https://resend.com/docs/dashboard/api-keys/introduction)
describes sending-only keys and domain restrictions. Its
[idempotency documentation](https://resend.com/docs/dashboard/emails/idempotency-keys)
supports safely retrying the same email request within a 24-hour retention
window. Sources checked on September 25, 2026. Use a stable notification key
and unchanged email payload for retries, alongside the server's durable
incident state. Provider acceptance is not proof of delivery to the inbox.
Retry handling must account for that 24-hour limit; do not assume indefinite
provider protection against duplicate sends.

The owner selected the recipient on September 25, 2026; keep the address in
private deployment configuration. Use it for the accepted
[backup storage warnings](backups.md) as well.

Email originates from the VPS monitoring service. The research worker does
not need email credentials. The
[daily newsletter](product-design.md#daily-newsletter) uses the same sender,
recipient, and delivery path: maintenance saves its HTML and plain-text
payload in a per-day `newsletters` row, then sends it outside the transaction
with the alerts' retry window. Templates escape all article text. Keep email sending outside article and run
transactions, and retain visible incidents if sending fails. The
[operations guide](server-operations.md#monitoring-and-email) defines delivery
retry rules.

Production email is commissioned. Resend accepted the first incident email on
October 1, 2026, and [issue #64](https://github.com/jubishop/news/issues/64)
confirmed the first production newsletter's inbox delivery and Resend receipt,
closing on October 29, 2026. Resend rejects sends from an unverified domain, so
those receipts also show the sender's domain is verified.

## Implemented server choices and remaining work

The [server contract](server-contract.md) records the implemented transaction,
schedule, claim, retry, search, validation, and publication rules. The
[operations guide](server-operations.md) defines supported runtimes, locked
packages, Gunicorn/systemd processes, resource limits, backups, and recovery.
These engineering choices implement the accepted product requirements; they
do not select the research worker's model or tools.

The [deployment workflow](deployment.md) automates releases after one-time
provisioning. The [production hosting reference](../memory/production-hosting.md)
records the installed infrastructure and private recovery locations. Track
remaining production work in the
[project issue tracker](https://github.com/jubishop/news/issues).

The [reporting worker](reporting-worker.md) design and
[worker operations](worker-operations.md) record the worker's model, host,
provider integration, research tools, and local result storage. Server
acceptance alone could not establish research quality or model behavior.
