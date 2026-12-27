---
status: current
---

# Development workflow

This page records this project's own commands and integrations. Shared rules
are in the [foundation pages](foundation/README.md).

News uses Python, Flask, and SQLite. See [server operations](server-operations.md)
for application setup and [automatic deployment](deployment.md) for releases.
Use [GitHub Issues](https://github.com/jubishop/news/issues) for actionable work.

## Setup

```sh
bin/setup
bin/doctor
bin/check --full
```

Setup needs Git, Python 3, and QMD, plus direnv when the project has an
`.envrc`, and checks also need ShellCheck; see
[required tools](foundation/knowledge-search.md#required-tools).
Create `.envrc` only when the project needs environment settings, and review
it before running `direnv allow`; search does not need it.

`bin/setup`, and the `post-checkout` hook in a new worktree, run
`bin/setup-application`, which creates the `.venv` that application checks
use, as described in [local setup](server-operations.md#runtime-and-local-setup).

## Checks

Follow the [check schedule](foundation/engineering-policy.md#checks).
`bin/check-application` imports the `news` package, runs the application tests
in `tests/app`, runs the browser test, and lints the deployment and worker
shell scripts with ShellCheck, using the checkout-local `.venv`. Application
setup, supported Python versions, and test requirements are in the
[operations guide](server-operations.md).

The [GitHub Actions workflow](../.github/workflows/check.yml) runs
`bin/check --full` on the latest Ubuntu image for pull requests and pushes to
`main`. It installs ShellCheck, Restic, locked Python dependencies, and
Chromium; it checks Python 3.14 and the latest stable Python, uses read-only
repository permissions, and does not
persist checkout credentials. This initial setup does not enforce branch
protection, so full local validation is required before delivering any code
change, including tests and CI. Verify the workflow result for the exact pushed
commit. Text-only changes need neither.

## Runtime and toolchain versions

The application and the worker require Python 3.14 or later, declared in
`pyproject.toml` and checked by `bin/setup-application`, `ops/install-server`, and the
`news` package. `.python-version` requests the newest available Python that
meets that minimum. Production runs the shared VPS Python, which updates to the
newest final release once its minor series is 14 days old; CI tests 3.14 and the
latest stable Python. Foundation commands keep their Python 3.9 or later
requirement. Restic 0.16 or later is supported for backups. See the
[runtime decision](server-operations.md#runtime-and-local-setup) and the
[version policy](foundation/engineering-policy.md#runtime-and-toolchain-versions).

## Deployment

A push to `main` deploys after full validation unless every commit that
production lacks records a reviewed skip decision with `News-Deploy` trailers
or changes only Markdown. Use **Run workflow** on `main` to deploy
explicitly. See [automatic deployment](deployment.md) and its
[deployment decisions](deployment.md#deployment-decisions), following the
[deployment policy](foundation/engineering-policy.md#deployment-decisions).

## Project Starter

`.project-starter.json` records the installed Project Starter release and the
hashes of its managed files. Update them with Project Starter's `bin/sync`,
and record any intentional local change as an override with its reason.
