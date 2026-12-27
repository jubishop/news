---
name: production-hosting
description: Installed News infrastructure, credential locations, and recovery constraints.
type: reference
---

# Production hosting

News runs on `knight`, the VPS it shares with the owner's other applications
except trading, with the public hostname `news.jubishop.com`. It moved there
from `bishop` on December 21, 2026; vps-infra `docs/server-split.md` has the
decision, and its `memory/vps.md` the server. The VPS answers SSH only on its
tailnet address, `100.69.244.56`; see vps-infra `docs/tailscale.md`.
Use the [deployment guide](../docs/deployment.md) for release behavior and the
[operations guide](../docs/server-operations.md) for backup and recovery commands.
Track remaining production work in GitHub Issues.

## Host and Cloudflare boundaries

- News runs as the `news` system user, which Ubuntu itself provides, on
  loopback port 3070. Caddy forwards the News hostname to that port. Preserve
  the other applications on this host.
- News runs on the shared runtime `/opt/python/current/bin/python3`, which
  updates automatically, and is registered in the host's
  `/etc/python-update.json`. Ubuntu's `/usr/bin/python3` remains 3.12.3.
  See the [runtime procedure](../docs/server-operations.md#production-python).
- The DNS A record is proxied through Cloudflare. The origin certificate and
  private key are `/etc/caddy/certs/news.pem` and `news.key`, owned by
  `root:caddy`, mode 0640. The certificate covers only `news.jubishop.com`, and
  its key exists only there: replace a lost one with a new certificate, as
  vps-infra `docs/caddy.md#origin-certificates` describes.
- Cloudflare's **News strict origin TLS** configuration rule applies strict
  certificate validation only to that hostname. The shared zone stays Full
  because it also proxies records on GitHub Pages and Squarespace; check their
  certificates before making the whole zone strict, as vps-infra
  `docs/caddy.md#origin-certificates` describes.
- Separate Access applications cover `/newsroom` plus `/newsroom/*`, and
  `/api` plus `/api/*`. The newsroom allows only the selected owner. The
  `News worker` API application has one policy, `News Mac worker service
  token`, a Service Auth rule that admits only that token; a request without
  it gets 403. The token was commissioned with the worker in
  [#4](https://github.com/jubishop/news/issues/4), closed September 27, 2026.
  Worker monitoring is enabled: `/etc/news/app.env` sets
  `NEWS_MONITOR_WORKER="true"` and `NEWS_MONITOR_START_DATE="2026-09-27"`.
  The policy, the 403, and these settings were verified October 23, 2026.
- Cloudflare's Browser Integrity Check is on for the whole zone, the worker API
  included. It blocks Python's default `User-Agent` with error 1010 before a
  request reaches Access or News. A client that sends a descriptive one, as the
  worker does with `News-Worker/1`, passes, so none needs a rule that turns the
  check off.
- The worker's service token expires September 26, 2027, at 11:59 PM PDT
  (2027-09-27 06:59:52 UTC), as `service_token_expires_at` in
  `~/.config/news/worker.json` showed on December 5, 2026. After that the
  worker's API requests fail Access with 403 and reporting stops.
  [#55](https://github.com/jubishop/news/issues/55) tracks the renewal, due
  between August 27 and September 26, 2027, and holds its steps. Refreshing
  the token keeps its client ID and secret, so the Access policy and worker
  configuration stay unchanged. Do not create a new token unless the policy
  is updated to select it.
- The worker application's `allowed_idps` list is empty, which Cloudflare
  treats as every identity provider in the account, including one-time PIN.
  That is harmless while Service Auth is its only policy. Restrict its
  providers before adding an identity policy to it.
- The Access issuer is `https://jubishop.cloudflareaccess.com`. App identifiers
  and distinct audiences are recorded privately in `~/.config/news/cloudflare.json`.
- On September 26, 2026, the owner application and shared Access organization
  login session were set to `730h` (one month) and verified through the API.
  The owner policy inherits the application duration. The worker application
  retains its separate `12h` duration.
- The owner application uses only the shared Google identity provider, with
  automatic redirect to Google. Browser sign-in was verified on September 26,
  2026. The shared provider and its private credential recovery location are
  documented in `~/projects/vps-infra/memory/cloudflare.md`.

## Private configuration and recovery copies

The VPS has root-owned mode-0600 `/etc/news/app.env` and `/etc/news/backup.env`.
They stay outside the immutable release directories. The database is
`/var/lib/news/news.sqlite3`; backup state is in `/var/lib/news-backup`.

The owner's Mac keeps mode-0600 recovery files under the mode-0700 directory
`~/.config/news/`:

| File | Purpose |
| --- | --- |
| `app.env` | Private application settings, the approved Resend key, and the alert address. |
| `backup.env` | R2 endpoint, bucket-scoped S3 credentials, and Restic password. |
| `restic-password` | Standalone copy of the stable backup encryption password. |
| `app-secret` | Stable application session secret. |
| `deploy_ed25519` | Dedicated restricted deployment SSH key. |
| `known_hosts` | Pinned VPS SSH host key for its tailnet address. |

The Mac's home repository, which is private, tracks these files; never add them
to this repository, which is public. Update the relevant copies together
when rotating credentials, except `app.env`'s `RESEND_API_KEY` and
`NEWS_ALERT_TO`: change those in `~/.env` only, and vps-infra's
[alert settings sync](https://github.com/jubishop/vps-infra/blob/main/docs/alert-env-sync.md)
carries them to both `app.env` copies and restarts `news.service`, as
[setup step 4](../docs/server-operations.md#provisioning-prerequisites)
describes. Losing every copy of the Restic password makes
the encrypted backups unusable. Temporary transfer files such as
`~/.news-backup.env` are not recovery locations; remove them after a verified
transfer.

The R2 Standard bucket is **news-backups**, with public access disabled. The
**News VPS backups** account token permits object read/write only in that
bucket, with no expiry. Store its S3 credentials on the VPS; the broad
Cloudflare administration token is not required there. The encrypted Restic
repository is initialized. Inspect existing snapshots before any recovery
operation; do not run `restic init` as a routine deployment step.

The owner approved reuse of the existing Resend sending-only key from `~/.env`.
See the authoritative [email decision](../docs/implementation-design.md#email-delivery).
The selected owner login and alert address remain in private configuration.
The sender is `News <news@jubishop.com>`.

## Deployment identity

GitHub's `production` environment permits `main` and holds the secrets and
variable that [deployment setup](../docs/deployment.md#one-time-setup) lists,
for both the tailnet join and SSH. The root SSH
authorized-key entry forces `/usr/local/sbin/news-receive-release` with SSH
restrictions. It cannot open a shell or create forwarding tunnels. Since
October 14, 2026 (Pacific), root runs only the [deploy kit](../docs/deployment.md#deploy-kit)
for it; the key can still deploy releases whose code runs as `news`, so
protect changes to `main`. Before then, the receiver ran each uploaded
release's installer as root.

Installing the receiver and kit takes the owner's SSH access, which the deploy
key lacks, and is separate from application releases. After `main` changes
them, the owner's Mac installs them automatically, as the
[deploy kit](../docs/deployment.md#deploy-kit) section describes. The selected
release is `/opt/news/current`; its `REVISION` file records the deployed
commit. The receiver uses the shared Python runtime. `ops/receive-release` and
the deploy kit in Git are the recovery source.
Keep provider credentials out of GitHub deployment logs and release archives.
