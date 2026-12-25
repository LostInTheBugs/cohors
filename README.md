<p align="center"><img src="docs/cohors-logo.png" width="112" alt=""></p>

# Cohors

[![Release](https://img.shields.io/github/v/release/LostInTheBugs/cohors?sort=date&label=release)](https://github.com/LostInTheBugs/cohors/releases)
[![Tests](https://github.com/LostInTheBugs/cohors/actions/workflows/tests.yml/badge.svg)](https://github.com/LostInTheBugs/cohors/actions/workflows/tests.yml)
[![Docker images](https://github.com/LostInTheBugs/cohors/actions/workflows/image.yml/badge.svg)](https://github.com/LostInTheBugs?tab=packages&repo_name=cohors)
[![License: MIT](https://img.shields.io/github/license/LostInTheBugs/cohors)](LICENSE)

**Guild companion for World of Warcraft — self-hosted.** SimulationCraft simulations,
gear advice, raid preparation, Warcraft Logs reports, roster tracking, crafting, wishlist,
guild calendar and Discord announcements — one web app, one instance per guild.

**Releases:** https://github.com/LostInTheBugs/cohors/releases

> Not affiliated with Blizzard Entertainment, Inc. Game data is provided by Blizzard
> Entertainment and by Warcraft Logs. Simulations run on the official SimulationCraft
> engine (Docker image).

## Screenshots

![Dashboard — latest raid, top parses and voice status](docs/shot-dashboard.png)

![Raid reports — Warcraft Logs parses and rankings](docs/shot-raids.png)

![Guild roster — live from the Battle.net API](docs/shot-characters.png)

## Features

- **Simulator** — paste your in-game `/simc` export: DPS simulations through the official
  SimulationCraft image, stat-weights mode, sim profiles (save once, reload in one click),
  group simulations (combine members' profiles with raid buffs).
- **Gear advice** — « Top Stuff » (simulate Wowhead items on your character, ranked by DPS),
  « Stuff conseillé » (what to wear among what you already own — three modes: current pieces,
  every piece at its maximum upgrade rank, or the season's BiS list — for all 40 specs),
  member comparison.
- **Roster & characters** — Battle.net roster and character pages (gear, professions,
  progress), account ↔ character links with one main per account, daily snapshots and
  progression tracking.
- **Raids & parses** — Warcraft Logs reports, per-boss parses, guild rankings, and a raid
  calendar with signups (Present / Maybe / Absent), unavailabilities, reminders and
  in-game calendar import through the Cohors add-on.
- **Crafting & wishlist** — guild-known recipes, materials and crafters; wishlist with
  priorities (BiS marked), drop alerts on the bosses you plan to raid.
- **Mythic+** — rating tracking and score alerts for the guild.
- **Discord bot** — announces new raid reports, roster movements, character milestones and
  a weekly recap; posts raid reminders before start.
- **Optional voice portal** — browser TeamSpeak client served behind the app login.
- **Bilingual UI (FR/EN)** — language stored per account; English auto-detected for
  English browsers.
- **Admin in the app** — invitations, accounts and roles, API keys (Battle.net /
  Warcraft Logs), sync cadences, SMTP e-mails, Discord bot, guild identity (name, short
  name, logo, background) and guild server identity (realm, region, Warcraft Logs guild).
  No file editing required after installation.
- **PWA** — installable on desktop and mobile, offline fallback page.

## Why not just Raidbots + Warcraft Logs + Raid-Helper?

Those tools are excellent and Cohors does not replace their raw power — it replaces the
*glue*. One place that knows the guild's members, characters, signups and loot stops the
tools from being islands:

- Raidbots simulates yours; Cohors simulates the guild's — shared profiles, cached results per
  export, group simulations with raid buffs, and gear advice for members who never sim
  (including healers, handled stat-based) — all under the guild's own accounts.
- Warcraft Logs keeps the reports; Cohors ties them to the roster (who is in the guild, which
  character is whose main) and to the planned bosses.
- Raid-Helper collects signups on Discord; Cohors imports the in-game signups through its
  add-on and links unavailabilities, roles and wishlist drop alerts to the same calendar.
- Everything is self-hosted and configured in the admin UI after install.

## Requirements

- Docker Engine with the Compose plugin (two app containers + the SimulationCraft engine image)
- A host with enough CPU for SimulationCraft runs — a small **worker** service (the only one
  holding the Docker socket) launches sibling SimulationCraft containers
- Python 3.11+ (only to run the engine wrapper standalone)

### Sizing

- **Guild-size default (2-4 vCPU, 4-8 GB RAM):** the app, its background jobs and **one simulation at
  a time** run comfortably. Every SimulationCraft run is capped by `SIM_MEM`, `SIM_CPUS` and
  `SIM_TIMEOUT`, and the queue limits concurrent runs (`QUEUE_MAX`, `PER_IP_ACTIVE`,
  `PER_USER_ACTIVE`) — all in `.env.example`.
- **Heavier use (group sims, several users at once):** more cores help — SimulationCraft is
  multi-threaded and by default a run takes every core unless `SIM_CPUS` says otherwise.
- **Disk:** a few GB under `DATA_DIR` (SQLite database + generated reports). Only **outbound HTTPS**
  is needed (Battle.net and Warcraft Logs APIs).

## Quick start

```bash
if [ -e cohors ]; then
  echo "cohors/ already exists: already installed? Nothing was modified. See Backups & updates." >&2
  false
else
  git clone --branch 2026.12.005 --depth 1 https://github.com/LostInTheBugs/cohors.git
  cd cohors
  cp -n .env.example .env     # never overwrites an existing .env; set DATA_DIR (absolute path, same on host and container) + ADMIN_*
  docker compose up -d --build
  # the app listens on 127.0.0.1:${PORT} (default 8030) — put a reverse proxy in front for TLS
fi
```

On first start, an admin account is created from `ADMIN_EMAIL` / `ADMIN_PASSWORD`. Then set
everything else from inside the app:

1. **Settings → Administration → 🏰 Guild (realm & WCL)** — realm (slug), Battle.net region,
   guild slug and Warcraft Logs guild name. The **🔎 Check** button verifies the guild is
   found on both services.
2. **🔑 API keys** — your Battle.net and Warcraft Logs client credentials (tested on save).
3. **✉️ E-mail (SMTP)** — optional, for invitation e-mails.
4. **🤖 Discord bot** — optional, create a Discord application and paste its token.
5. **🎨 Identity** — guild name, short name, logo and background.

Invite members from **Invitations**; they register through their invite link. The same setup steps
live in the in-app **🚀 first-time setup checklist** (`/start`, also linked from the dashboard for
admins until every step is done), with their live status.

Prefer prebuilt images? Replace the app's `build: .` with
`image: ghcr.io/lostinthebugs/cohors:latest` and the worker's `build:` block with
`image: ghcr.io/lostinthebugs/cohors-simworker:latest` in `docker-compose.yml` (both are
published on every release tag by CI).

### Guild-officer quick start (no git, no build)

For a guild: download two files and run the prebuilt images — nothing is compiled on the server.

```bash
mkdir -p cohors && cd cohors
if [ -e docker-compose.yml ] || [ -e .env ]; then
  echo "docker-compose.yml or .env already exists: already installed? Nothing was modified. See Backups & updates." >&2
  false
else
  curl -fsSLO https://raw.githubusercontent.com/LostInTheBugs/cohors/2026.12.005/deploy/docker-compose.yml
  curl -fsSLo .env  https://raw.githubusercontent.com/LostInTheBugs/cohors/2026.12.005/deploy/.env.example
fi
# edit .env: DATA_DIR (absolute path, must exist and be writable by APP_UID), ADMIN_EMAIL /
# ADMIN_PASSWORD (first admin account) and PUBLIC_BASE_URL
$EDITOR .env
docker compose up -d          # pulls ghcr.io/lostinthebugs/cohors and .../cohors-simworker
```

Then sign in as the admin and follow the **🚀 first-time setup checklist** (`/start`): guild
identity, Battle.net and Warcraft Logs keys, SMTP and Discord bot (optional), first members — each
step links to the matching Settings section and turns green once it is done.

## Security

- **Docker socket, isolated in a worker** — the app container does **not** mount the Docker
  socket and does **not** run as root. A tiny worker service (`worker/simworker.py`, stdlib only)
  is the only component holding the socket; the app submits restricted jobs over a shared Unix
  socket (mode 0660, group reserved for the app, caller uid checked with `SO_PEERCRED`). Job ids
  are generated by the worker — no path coming from the app ever reaches the filesystem, and the
  worker re-validates every field before building the `docker run` itself.
- **Sandboxed simulations** — every SimulationCraft container runs with no network access, a
  read-only root filesystem (reports come out through the single mounted volume),
  memory/process caps (`SIM_MEM`, `SIM_PIDS`, optional `SIM_CPUS`), `no-new-privileges`, `--rm`
  and a `sim-<job>` name. On timeout the worker kills the container explicitly, and leftovers
  from a crashed worker are removed at startup.
- **Profile guard, applied twice** — SimulationCraft honours a few options written inside a
  profile file (`input=` reads files, `output=` writes files — verified against the official
  image), so pasted profiles containing `input=`, `output=`, `html=`, `json`/`json2=` or
  `apikey=` are rejected before the file is written (even behind `profileset_+=` prefixes). The
  rule lives in `shared/simvalidate.py`, copied into **both** images: the app checks on input,
  the worker checks again its own side. A `/simc` export never contains them.
- **Accounts** — passwords are hashed with scrypt (unique salt, constant-time comparison),
  login attempts are rate-limited per IP, sessions are HttpOnly cookies, and registration is
  invite-only.
- **Client address & proxy chain** — the address used for IP rate-limits is read from the end of
  `X-Forwarded-For`: the `TRUSTED_PROXY_HOPS`-th entry from the last one (default `1` — a single
  reverse proxy appending the real address, e.g. Apache on the same host), so client-supplied
  entries cannot be spoofed to dodge the limit. Two limits to keep in mind: if you add another
  proxy in front (Cloudflare, load balancer), raise `TRUSTED_PROXY_HOPS` accordingly or every
  visitor will share one rate-limit bucket; and keep the app bound to `127.0.0.1` behind the
  proxy — exposed directly, the header becomes client-controlled again.
- **Security headers** — every response carries a Content-Security-Policy (no external scripts or
  objects, framing restricted to the app and the configured voice host), `X-Content-Type-Options`,
  `X-Frame-Options` and `Referrer-Policy`. `script-src` does **not** allow arbitrary inline code:
  it lists the sha256 hash of each page's embedded `<script>` block, computed at startup from the
  served files (`app/core/csp.py`), so an injected script or `on…=` attribute is refused by the
  browser. Styles still allow inline. Two exceptions with their own policy: the voice portal
  (third-party HTML, legacy policy) and SimulationCraft reports (served in a CSP `sandbox`, with
  an opaque origin that cannot reach the site's cookies or API).
- **HTML escaping** — a single shared helper (`app/static/esc.js`) is loaded by every page that
  renders dynamic content.
- **Shared reports** — `/reports/<id>/report.html` links are public by design (share them in
  Discord), with random non-enumerable ids; they are sandboxed (see above).

## WoW add-on (Cohors)

Members download the packaged zip from the app's **Guild** page (`/api/addon`).

`addon/Cohors` is a small in-game add-on that collects the guild calendar (raids and
answers) and exports it for the site. Members download it as a zip from the **Calendar**
page, then in game:

- `/cohors` — open the panel and collect the guild calendar;
- `/cohors export` — export the data to paste on the Calendar page (or import the
  `Cohors.lua` SavedVariables file);
- `/cohors recettes` — export the crafting recipes you know (professions import);
- `/cohors wishlist` — paste the wishlist export (wishlist page → **📤 Add-on export**):
  entering a raid or a dungeon then pops a small window listing the bosses that drop
  something from your wishlist (gear or recipes), looked up in the game's Encounter
  Journal. `/cohors ici` re-runs the lookup in the instance you are in;
- `/cohors diag`, `/cohors reset` — diagnostics and reset.

## Configuration

Most settings can also be edited in the app by an admin — `.env` values are the fallback.

| Variable | Default | Description |
|---|---|---|
| `PORT` | `8030` | HTTP port (bound to localhost) |
| `DATA_DIR` | `./data` | SQLite database + generated reports |
| `QUEUE_MAX` | `20` | Max queued + running simulations |
| `PER_IP_ACTIVE` | `3` | Max queued/running simulations per IP |
| `PER_USER_ACTIVE` | `3` | Max queued/running simulations per account |
| `PER_IP_COOLDOWN_S` | `15` | Minimum delay between submissions per IP |
| `SIM_TIMEOUT` | `900` | Hard timeout per simulation (seconds) |
| `SIM_MEM` | `4g` | Memory cap per simulation container |
| `SIM_PIDS` | `512` | Process cap per simulation container |
| `SIM_CPUS` | all cores | CPU cap per simulation container (e.g. `4` on a shared host) |
| `SIMC_IMAGE` | `dated tag pinned per release` | SimulationCraft engine image (override the pin if needed) |
| `ADMIN_EMAIL` | — | First admin login (created at startup if no admin exists) |
| `ADMIN_PASSWORD` | — | First admin password (same condition) |
| `PUBLIC_BASE_URL` | — | Public base URL used to build invitation links |
| `SESSION_DAYS` | `30` | Session cookie lifetime (days) |
| `INVITE_TTL_DAYS` | `7` | Invitation link validity (days) |
| `COOKIE_SECURE` | `1` | Set to `0` for plain-HTTP local development only |
| `COOKIE_DOMAIN` | — | Parent cookie domain (voice subdomain, e.g. `.example.org`) |
| `BNET_CLIENT_ID` / `BNET_CLIENT_SECRET` | — | Battle.net API client (https://develop.battle.net) |
| `BNET_REGION` | `eu` | Battle.net region |
| `BNET_GUILD_REALM` | — | Guild realm slug (admin UI preferred) |
| `BNET_GUILD_SLUG` | — | Guild slug (admin UI preferred) |
| `WCL_CLIENT_ID` / `WCL_CLIENT_SECRET` | — | Warcraft Logs API client |
| `WCL_GUILD_NAME` | — | Guild name on Warcraft Logs (admin UI preferred) |
| `WCL_GUILD_REALM` / `WCL_GUILD_REGION` | — / `EU` | Warcraft Logs realm & region |
| `WCL_RAID_ZONE_ID` | `53` | Zone id used for character rankings |
| `SMTP_HOST` … `SMTP_FROM` | — | Outgoing e-mail (invitations) |
| `VOICE_BACKEND` | `http://127.0.0.1:3040` | Voice gateway (optional voice portal) |
| `VOICE_PUBLIC_HOST` | — | Voice subdomain (served to the UI by the API) |
| `VOICE_HEADER` | `X-Cohors-Voice` | Gate header set by the voice vhost |
| `BOT_POLL_S` | `300` | Discord announcement polling interval (seconds) |

See `.env.example` for the full list (quotas, snapshot cadences, retention).

## API

All endpoints require a signed-in session, except `/api/health`, `/api/invite/{token}`,
`/api/voice/config` and `/reports/*` (shareable reports). `/api/admin/*` requires an admin
account (invitation endpoints accept officers).

| Endpoint | Method | Description |
|---|---|---|
| `/api/login` / `/api/logout` | POST | Sign in / sign out (session cookie) |
| `/api/me` | GET | Current account |
| `/api/register` | POST | Register (or reset a password) from an invitation |
| `/api/invite/{token}` | GET | Invitation info (public) |
| `/api/me/settings` / `/api/me/password` | POST | Account settings / password change |
| `/api/sim` | POST | Submit a simulation (`dps`, `weights`, `gear`, `stuff` kinds) |
| `/api/sims` / `/api/sims/{id}` | GET | Simulation list / one simulation |
| `/reports/{id}/report.html` | GET | SimulationCraft HTML report (public) |
| `/api/roster` | GET | Guild roster (Battle.net, cached) |
| `/api/char/{realm}/{name}/summary` | GET | Character summary (Battle.net) |
| `/api/wcl/reports` / `/api/wcl/report/{code}` | GET | Raid reports & parses (Warcraft Logs) |
| `/api/stuff` | POST | « Stuff conseillé » (current / max-rank / BiS modes) |
| `/api/profiles` (+ `/{id}`) | GET / POST / PATCH / DELETE | Sim profiles |
| `/api/raids` (+ signup) | GET / POST / DELETE | Raid calendar & signups |
| `/api/me/chars` (+ `/{id}`) | GET / POST / DELETE | Linked characters, main |
| `/api/wishlist` | GET / POST / DELETE | Wishlist (priorities, BiS) |
| `/api/addon` | GET | The Cohors add-on as a zip |
| `/api/admin/invites` (+ send/revoke) | GET / POST / DELETE | Invitations (officer+) |
| `/api/admin/users` (+ role/active/…) | GET / POST / DELETE | Accounts (admin) |
| `/api/admin/api-keys` / `jobs` / `mail` / `bot` / `guild` | GET / POST | In-app administration |
| `/api/health` | GET | Health + version + queue state (public) |

## Project structure

```
app/main.py               FastAPI app setup: startup/migrations, middleware (security headers), router wiring
app/routers/              HTTP routes, one module per area (raids, wishlist, sims, admin_*, …)
app/services/             Business logic used by the routers (loot, wishlist, sims, bot, updates, …)
app/core/                 Shared config, SQLite helper, sessions and role guards
app/security.py           Password hashing (scrypt) + XFF handling (profile guard re-exported)
app/simclient.py          Simulation worker client (Unix socket)
app/bnet.py               Battle.net API client (roster, characters, items)
app/wcl.py                Warcraft Logs v2 client (reports, parses)
app/mailer.py             Outgoing e-mail (invitations) via SMTP
app/discord_bot.py        Discord REST client (announcements)
app/static/               29 pages (FR) + i18n.js FR/EN engine, esc.js, branding.js, PWA
app/data/bis.json         Embedded BiS lists (Wowhead guide snapshots, 40 specs)
tools/refresh-bis.md      How the embedded BiS snapshot is refreshed (procedure + script)
addon/Cohors/             In-game add-on (guild calendar + professions export)
worker/simrun.py          SimulationCraft engine wrapper (official Docker image, sandboxed,
                          containers labelled `cohors.sim=1` — only those are ever cleaned up)
worker/simworker.py       Job worker — the ONLY component holding the Docker socket
shared/simvalidate.py     Job validation, copied into both images (app + worker)
tests/                    pytest suite, run by CI: API tests (TestClient on a throwaway SQLite DB),
                          security helpers, worker, resilience and repo consistency
requirements.txt          Direct Python dependencies (version ranges)
requirements.lock         Exact versions + hashes, installed by the app image and CI
Dockerfile                App image (non-root, no Docker socket, no Docker CLI)
worker/Dockerfile         Worker image (Python + Docker CLI)
docker-compose.yml        Deployment: app + worker (Docker socket in the worker only)
CHANGELOG.md              Release history
VERSION                   Current version
```

## Development (engine wrapper)

```bash
# Simulate a profile shipped inside the image (works out of the box after a docker pull)
python3 worker/simrun.py --container-profile profiles/MID2/MID2_Mage_Arcane.simc --iterations 500

# Simulate your own in-game `/simc` export (or any .simc profile file)
python3 worker/simrun.py --profile ./my-export.simc --iterations 10000 --outdir ./out
```

## Backups & updates

- **In the app**: an administrator downloads a full backup (database + guild identity) from
  **Settings → Administration → Backup & restore**, and loads it onto a redeployed instance.
  Uploads are validated first (safe archive, decompression and upload size caps, database
  integrity check, non-destructive preview showing what is inside), and the previous database
  is kept as `wow.sqlite.pre-restore-<timestamp>` (the three most recent copies are kept —
  that file is the only way back: rename it to `wow.sqlite` to undo a restore). A restore
  replays the schema migrations, so an older backup works on a newer instance.
- At the file level: everything stateful lives in `DATA_DIR` (the SQLite database `wow.sqlite`,
  the `reports/` directory). You can also back it up with the app stopped (`docker compose stop`
  → copy the directory → `docker compose start`). The database is the only irreplaceable part;
  reports can be re-run.
- **Secret key (`DATA_DIR/secret.key`)**: API keys, the Discord bot token and the SMTP password are encrypted at rest with this key. It is not included in app backups. Back it up separately and keep it safe — losing it means you must re-enter those three secrets to restore on a new instance.
- Updating: `git pull` then `docker compose up -d --build`. Database migrations run
  automatically and idempotently at startup — no manual step, no data loss.
- **In the app (self-hosted instances)**: **Settings → Administration → Updates** compares the
  running version with the latest published release — on demand (🔎 Check now) or on a schedule
  (never / 6 h / 12 h / 24 h / 2 days / weekly; daily by default) — and applies it either
  manually (⬆️ Apply update) or automatically as soon as a version is available (never during a
  running simulation). The app has no Docker access on purpose: "Apply" only drops
  `data/update-request.json`; the host-side updater below does the actual work. The panel shows
  the updater's heartbeat and its last result.
  Install the updater on the host (a systemd timer, no extra privileges — it uses the same
  `docker compose` your deployment already uses):

  ```sh
  sudo cp deploy/cohors-update.service /etc/systemd/system/   # edit User/WorkingDirectory first
  sudo cp deploy/cohors-update.timer /etc/systemd/system/
  # ⚠️ WorkingDirectory MUST be the repository root (where deploy/ sits), not app/
  # Correct: WorkingDirectory=/opt/cohors
  # Wrong:   WorkingDirectory=/opt/cohors/app
  sudo systemctl daemon-reload && sudo systemctl enable --now cohors-update.timer
  python3 deploy/apply-update.py --dry-run   # n'applique rien : ni .env, ni Docker ; met seulement à jour le statut et le journal de l'updater
  ```

  The updater uses the **same `DATA_DIR` as your deployment** (from the environment, otherwise the
  `DATA_DIR=` line of the `.env` next to `docker-compose.yml`), so the panel can read its heartbeat.
  Image-based deployments (`deploy/docker-compose.yml`) pin `COHORS_TAG=<version>` in that same
  `.env` (the compose file reads `${COHORS_TAG:-latest}`), pull the new images, then start them
  with `docker compose up -d --remove-orphans --wait --wait-timeout <N>` and verify after the
  restart that the running containers actually carry the requested version (OCI label
  `org.opencontainers.image.version`) — a mismatch is reported as a failure, so the panel can
  never claim a version that is not running. `--wait` uses the healthchecks the services already
  declare (the app's `/api/health`, the worker's Unix socket): a service that stays `unhealthy`
  or exceeds the timeout is a failed update too, reported with its reason (a service not healthy)
  instead of a raw exit code. `<N>` defaults to 180 seconds; set `UPDATE_WAIT_TIMEOUT` in the
  updater's environment to change it. This needs Docker Compose v2.1.1 or newer (where `--wait`
  appeared); on an older Compose the updater refuses to run **before** pulling or starting
  anything, with a message telling you to upgrade Compose. The healthchecks probe every 5 seconds
  (`interval: 5s`, `start_period` kept) so `--wait` notices a healthy service quickly;
  `start_interval` is deliberately **not** used: it requires Docker Engine 25.0+ and Compose v2.20+,
  and on older engines `docker compose up` fails outright instead of ignoring it (measured:
  `can't set healthcheck.start_interval as feature require Docker Engine v25 or later` on Engine
  24.0.9 + Compose v2.29.1; `Additional property start_interval is not allowed` on Engine 20.10.24
  + Compose v2.17.3). The real minimum is therefore Docker Compose v2.1.1 (for `--wait`) with
  Docker Engine 20.10 or newer (Compose v2 supports Engine 19.03+, tested here on 20.10.24 +
  Compose v2.17.3 and on 24.0.9 + Compose v2.29.1); with an older Compose the updater refuses
  before doing anything, and with an older Engine the plain `docker compose up` is the one that
  fails. The 5-second interval costs one health probe every 5 seconds per service for the whole
  container lifetime (12 probes/minute each — local `/api/health` HTTP check and Unix socket
  connect). To roll back after a failure (bad
  version, failed healthcheck), the updater
  explicitly asks for the previous version instead of hoping it is still around: it pins
  `COHORS_TAG=<previous version>` in `.env`, runs `docker compose up -d --remove-orphans
  --wait --wait-timeout <N>` (Docker Compose's default `pull_policy` is `missing`, so a missing
  image is pulled again) and verifies that version is really running and healthy. The status reports "… réussi, épinglé sur X":
  an installation that used to follow `:latest` ends up pinned to the release that was
  actually running. When no previous version is known (first install, missing OCI label),
  `.env` is restored and no rollback is claimed. A failed update is never retried
  automatically: the request is moved to `update-request.failed.json`, the admin panel stops
  showing a pending request, and a new request from the panel is the only way to try again
  (auto-apply also stops re-requesting a version whose last attempt failed). If the rollback
  itself fails, the updater enters a blocked state and refuses every new request until an
  administrator deletes the hold file `<DATA_DIR>/update-hold` (the exact path is shown in
  the panel status message), then deposits a new request. Source-based deployments work the same
  way: they download the requested release tarball into a temporary directory, back up the
  current source tree (excluding `.env`, `data/`, `.git`, `__pycache__` and
  `docker-compose.override.yml`) into a **persistent** directory under `DATA_DIR`:
  `<DATA_DIR>/update-backups/<timestamp>-<previous version>`. If `DATA_DIR` is outside the
  repository that directory is never touched by the sync; if it is inside the repository it must
  be `data/` (or another rsync exclusion), otherwise the updater refuses **before doing
  anything**, because `rsync --delete` would erase the backup. It then rsyncs the new tree and
  runs `docker compose up -d --remove-orphans --build --wait --wait-timeout <N>`. A service that
  stays unhealthy fails the update; the previous tree is restored, rebuilt and waited on the same
  way and the backup is then deleted. If that rollback fails too the updater enters the blocked
  state (`update-hold`) and **keeps the backup**: the status and the hold file both show its exact
  path. To restore by hand from that copy (the backup also survives a reboot, unlike `/tmp`):

  Restore with the bundled tool (it refuses an empty, `/` or HOME path, any folder without a
  `docker-compose.yml`, and an incomplete backup, and it prints a preview first):

  ```sh
  # from the repository root (the folder holding docker-compose.yml)
  python3 deploy/restore-update.py --check                        # lists backups + safe preview, changes nothing
  python3 deploy/restore-update.py --check --backup <backup-name> # preview a specific backup
  python3 deploy/restore-update.py --apply <backup-name>          # restores with the updater exclusions, then up --build --wait
  python3 deploy/restore-update.py --apply <backup-name> --unhold # same, and removes update-hold after success
  ```

  `<backup-name>` is a folder name under `<DATA_DIR>/update-backups/` (or its full path). The
  updater exclusions (`.env`, `data/`, `.git`, `__pycache__`, `docker-compose.override.yml`) are
  never overwritten, and `update-hold` is only deleted after a successful restore **with
  `--unhold`**.

  Annex — the bare rsync command, only if the script is unavailable (the guard refuses empty or
  unsafe variables; an empty variable would otherwise expand to the wrong path behind `--delete`):

  ```sh
  # BACKUP = exact path shown in the status / update-hold; APP = repository root (WorkingDirectory)
  [ -n "$BACKUP" ] && [ -n "$APP" ] && [ "$APP" != "/" ] && [ -d "$BACKUP" ] && [ -f "$APP/docker-compose.yml" ] || { echo "BACKUP/APP manquant ou invalide" >&2; exit 1; }
  rsync -a --delete --exclude .env --exclude data/ --exclude .git --exclude __pycache__ --exclude docker-compose.override.yml "$BACKUP/" "$APP/"
  docker compose up -d --build
  ```

  Then delete `<DATA_DIR>/update-hold` to unblock. Old copies in `update-backups/` are removed at
  the start of the next update, but never while `update-hold` exists.
  Without the timer, the 🔎 check still works and the request simply waits (the panel says the
  updater is not installed).
  - **Beta channel**: the same panel offers a channel selector — **Stable (production)**
    (default) or **Beta** — and shows the channel next to the installed version (a beta build
    is marked as such). On Stable the app only asks GitHub for the latest full release
    (`/releases/latest`, which GitHub never points at a pre-release), so a beta is never
    offered. On Beta it lists the published releases (`/releases`, cached with an ETag, one
    conditional request per check, drafts ignored) and proposes the newest version by version
    order — pre-releases included, and therefore also a stable newer than the last beta.
    Switching from Beta back to Stable never downgrades: the instance waits for a stable newer
    than the version it runs. Automatic updates follow the selected channel. Beta builds are
    GitHub pre-releases whose images are tagged `:<version>` and `:beta`, never `:latest`.
  - **Joining the beta from 2026.12.005 or older (first time)**: a host updater already
    installed cannot be changed from the app (by design — the app has no access to the host).
    Instances still on 2026.12.005 run an updater that refuses `-bN` versions and does not
    update itself. From 2026.12.006-b3 on, the updater replaces itself after every successful
    update with the copy frozen on the tag that was just applied; that self-update is what
    fixes this for good, but it cannot reach an updater that predates it. So run this ONE
    command once, on the host, from any directory (it finds the updater folder through the
    systemd unit):

    ```sh
    d=$(systemctl show -p WorkingDirectory --value cohors-update.service); d=${d:-/opt/cohors}; cd "$d" && cp deploy/apply-update.py deploy/apply-update.py.bak && curl -fsSL -o deploy/apply-update.py.new https://raw.githubusercontent.com/LostInTheBugs/cohors/2026.12.006-b3/deploy/apply-update.py && python3 -m py_compile deploy/apply-update.py.new && mv deploy/apply-update.py.new deploy/apply-update.py
    ```

    It keeps the old script as `deploy/apply-update.py.bak`, downloads the updater frozen on
    the `2026.12.006-b3` tag, checks that it compiles and only then replaces it (the `&&`
    chain stops at the first failure, leaving the old script in place). Then open
    **Settings → Administration → Updates**: if the host updater is too old for the beta
    channel, a banner shows this same command; pick **Beta** in the channel selector and
    click **Apply update**. Everything after that is done from the page — the updater keeps
    itself up to date with each update, so this manual step happens at most once.
  - **Going back to stable after a beta**: pick **Stable** in the same panel. Nothing moves
    backwards: the instance waits for the next stable newer than the version it runs (the
    `2026.12.006` stable for the `2026.12.006-b3` beta) and offers it when published.
    Returning to an OLDER stable (2026.12.005) is never automatic. From 2026.12.006-b4 on it is
    safe for the data: the loot history stays readable by 2026.12.005. Pin the older version in
    `.env` (`COHORS_TAG=2026.12.005`), then `docker compose up -d --wait`. If you ran `-b1` to
    `-b3`, install `-b4` or later first: it repairs the loot history at startup.
  - **Database copies**: the first start of a new version copies the database to
    `<DATA_DIR>/db-backups/` before changing it (the two most recent copies are kept, readable by
    the app user only). To use one: `docker compose stop`, replace `<DATA_DIR>/wow.sqlite` with the
    copy, delete `wow.sqlite-wal` and `wow.sqlite-shm` next to it, then `docker compose up -d --wait`.

## Version

Current version: `2026.12.005` (see [releases](https://github.com/LostInTheBugs/cohors/releases)).
Versions follow CalVer `YEAR.MONTH.BUILD` — `2026.09.149` is the 149th build of September 2026;
corrections add a `-cN` suffix (`2026.09.149-c2`). Pre-releases add `-bN`
(`2026.12.006-b1`): they are published as GitHub pre-releases on the Beta channel only, and the
matching stable (`2026.12.006`) ships the same code once the beta is validated. The install
commands above always point to the latest stable, never to a beta.

## License

MIT — see [LICENSE](LICENSE).

## Credits

Simulation engine: [SimulationCraft](https://www.simulationcraft.org/). Raid data:
[Warcraft Logs](https://www.warcraftlogs.com/). Game data: Blizzard Entertainment.
Gear guides referenced in the app: Wowhead, Icy Veins and Archon (snapshots stored in
`app/data/bis.json`; refresh procedure in `tools/refresh-bis.md`).
