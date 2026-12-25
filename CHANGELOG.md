# Changelog

All notable changes to this project are documented in this file.

## 2026.12.006-b4 - 2026-12-25

Beta pre-release. The stable 2026.12.006 will ship the same code once this beta has been
validated in game.

### Fixed

- The "Tonight / To do" card now reads the in-game calendar imported by the add-on. Guilds that
  only plan their raids in game were told "No raid planned". The card shows the nearest raid and
  your answer in game (or that you are not on the invite list). For you: the next raid finally
  shows up; since the site cannot answer an in-game invite, the button opens the calendar.
- A failed update can no longer hide the loot history. The new realm-aware identity is stored
  next to the old one instead of replacing it, so an automatic rollback to 2026.12.005 still
  reads every line. For you: nothing to do, databases that went through an earlier beta are
  repaired at startup.
- The host updater handles installations whose `docker-compose.yml` still says `:latest` (created
  before 2026.12.001). Pinning a version had no effect there: a beta never installed, and a
  rollback restarted the broken image. The two image lines are switched to
  `${COHORS_TAG:-latest}`, after a dated copy of the file. For you: nothing to do; if you froze an
  image version yourself, the update stops before touching anything and says what to change.
- Changing the update channel checks for a new version right away instead of waiting for the next
  scheduled check. For you: pick Beta or Stable and the result shows immediately.
- The one-time command shown when the host updater is too old now targets the installed version.

### Added

- The first start of a new version copies the database to `DATA_DIR/db-backups` before changing
  it; the two most recent copies are kept. For you: a safety net at each update, on top of your own
  backups. Plan for up to twice the size of your database.

### Security

- `cryptography`, `certifi` and `opentelemetry-api` updated to versions without known
  vulnerabilities; the locked dependencies are now audited every week. For you: your saved API keys
  and tokens keep working.

## 2026.12.006-b3 - 2026-12-20

Beta pre-release. The stable 2026.12.006 will ship the same code once this beta has been
validated in game.

### Added

- A personal "Tonight / To do" card now sits at the top of the dashboard, fed by a single
  request: it shows the next raid with its countdown in days and your answer, then what to
  do, in order — answer the next raid (the button signs you up as available), prepare the
  characters with missing enchants or empty sockets (one line per character, at most two,
  then "+N more"), refresh a SimC profile older than 7 days (or missing), and order a
  wishlist item a guild crafter can make. When nothing needs doing it says so in one line
  ("Everything is ready" or "No raid planned"), and an account without a linked character is
  invited to link one. All texts are translated in French and English. For you: on a raid
  evening, one glance at the dashboard tells you whether you are signed up, whether your
  character is ready and what to do next, without reading every card.
- The card refreshes on its own through the shared polling helper (paused while the tab is
  hidden), and its buttons are full-width on mobile, at least 40 px high. For you: the same
  check works on a phone between two pulls.

### Changed

- Every query behind the personal card is index-backed (latest profile or simulation per
  account, wishlist items a crafter can make), so it answers in milliseconds even with
  several linked characters. For you: the dashboard stays fast as your roster of alts grows.

## 2026.12.006-b2 - 2026-12-20

Beta pre-release. The stable 2026.12.006 will ship the same code once this beta has been
validated in game.

### Added

- The host updater updates itself after every successful update: once the new version runs,
  is healthy and verified, it fetches `deploy/apply-update.py` frozen on the tag it just
  applied (HTTPS, same GitHub source as the image), checks that it compiles and carries a
  compatible `UPDATER_VERSION` mark, then replaces itself atomically (old script kept as
  `apply-update.py.bak`). For you: updater fixes (beta channel, health wait, rollback,
  update-hold…) now reach image-based installations automatically with each update instead of
  staying frozen at the version originally installed; source-based installations already got
  them through the update's rsync.
- Host updater version in the Updates panel: the updater writes `updater_version` in its
  status, and when it is missing or older than 2026.12.006-b2 the panel shows a banner with
  ONE command to run once on the server. For you: if your instance still runs the 2026.12.005
  updater (it refuses `-bN` versions), run that command once, then pick Beta and Apply in
  Settings → Administration → Updates — everything else, including the way back to Stable,
  happens in the page. Nothing else is ever needed by hand.

### Changed

- Updates page: the channel selector now explains what Stable means after a beta — the
  instance waits for the next stable (2026.12.006 for this beta) and never downgrades;
  returning to an older stable is not automatic because the beta migrated the database, so a
  backup restore is required (a link to Backup & restore sits right there). For you: no more
  guessing what the radio button does before clicking it.
- README: joining the beta is now the one-time host updater command, then Beta + Apply in the
  page; going back to Stable is described the same way.

### Notes

- Updater self-update trust model: the script is fetched over HTTPS from GitHub at the tag of
  the version that was just verified as running and healthy — same source and same trust as
  the image that was just pulled. It is checked (compiles, version mark compatible with the
  tag) before an atomic replace that keeps the previous script as `.bak`. This does not
  protect against a compromised GitHub account or tag (which would also compromise the
  image); it protects against a truncated/corrupted download or a script that does not match
  the tag.
- `cohors-update.service` and `cohors-update.timer` are unchanged: nothing in them needed to
  change, and rewriting them from the updater would require root and a systemd daemon-reload —
  the updater runs unprivileged.

## 2026.12.006-b1 - 2026-12-20

Beta pre-release: everything shipped since 2026.12.005. The stable 2026.12.006 will carry
exactly the same code once this beta has been validated in game.

### Added

- Characters are now identified by their realm and name everywhere (loot export, loot history,
  wishlist). The add-on export is now `CohorsLC2` and carries each character's realm: two
  characters with the same name on two realms no longer overwrite each other or receive each
  other's wishlist or loot history. For you: nothing changes in how you use it — import the new
  export as before; add-on 1.17.0 still reads old `CohorsLC1` exports.
- Old loot history lines without a realm are migrated automatically: a name matching a single
  known character is attached to that realm; ambiguous names are kept and flagged, never
  attributed to the wrong character. For you: no loot line is lost.
- During the transition the Calendar page also offers a clearly labelled old-add-on export
  (`CohorsLC1`) for officers still on add-on 1.16.1; characters whose name exists on several
  realms are left out of it (the old add-on cannot tell them apart) and the page says how many
  were omitted and why. For you: if you have not updated the add-on yet, you can still paste a
  loot export today, and you are told which characters were skipped instead of getting
  someone else's wishlist.
- Beta update channel: the Updates panel now has a channel selector — Stable (production)
  (default) or Beta — saved as a setting. On Beta an instance also sees pre-releases
  (`2026.12.006-b1`, …) and is offered the newest version by version order, pre-releases,
  stable and corrections alike; on Stable nothing changes. Switching from Beta back to
  Stable never downgrades: the instance simply waits for a newer stable. For you: the test
  instance can follow the beta from the panel while every other guild stays on Stable and
  never sees a beta.
- README: joining the beta from 2026.12.005 or older is now documented as a one-time manual
  step, for image and source deployments (backup first), with the way back to stable. The
  channel selector and an updater that accepts `-bN` versions only exist once the beta is
  installed, so an instance still on 2026.12.005 cannot reach the beta from the Updates panel
  alone. For you: the first move to the beta is two commands instead of a guessing game, and the
  way back is written down too — downgrading to 2026.12.005 starts but shows an empty
  per-character loot history, so restore the database backup taken before the beta (or wait for
  the stable 2026.12.006).
- A safe manual restore tool (`deploy/restore-update.py`) for source-based installations:
  it previews the backup first, refuses unsafe or incomplete paths, and only removes the
  `update-hold` block with `--unhold` after a successful restore. For you: restoring the
  previous version by hand is a checked command instead of a bare rsync.

### Changed

- Add-on 1.17.0: realm-aware identities (`UnitFullName`/`GetNormalizedRealmName`), realm shown
  for same-name party members, history lines carry `Name-realm`, SavedVariables migration is
  idempotent.
- The Calendar page now states the add-on version required for the default export (1.17.0) and
  links to the add-on download (`/api/addon`). For you: re-download the add-on from the Guild
  page to get 1.17.0; if you paste a new-format export into an old add-on it answers « en-tête
  CohorsLC1 introuvable », which only means the add-on is out of date — do not copy the text
  again: either download 1.17.0 (Guild page → download the add-on) and import the default
  export, or use « Export ancien addon (1.16.1, LC1) » on the Calendar page until you update.
- Pages that poll the server now refresh adaptively: the next request waits for the previous
  one, polling pauses while the browser tab is hidden and resumes immediately when you come
  back, and it backs off (up to 60 s) on errors instead of retrying in a tight loop. For you:
  a background tab no longer hammers the server, and the page catches up as soon as you open it.
- The simulation list and notifications are backed by indexes on the columns they are queried
  by (`sims.created`, `notifs(email, created)`): the pages stay fast as history grows. For you:
  nothing to do, lists simply stop slowing down over time.

### Fixed

- The add-on CI step now fails when a Lua scenario fails (the pipeline's exit code was that of
  its last command, so a broken export could pass green). For you: a broken add-on is caught
  before release instead of reaching the Guild page.

## 2026.12.005 - 2026-12-20

### Fixed

- Source-based installations (`build:` in `docker-compose.yml`): when an update fails and the
  automatic rollback cannot restore the previous version, the copy of the previous source tree
  is now kept in a persistent folder under `DATA_DIR`
  (`<DATA_DIR>/update-backups/<timestamp>-<previous version>`) instead of a temporary directory
  that may be wiped at reboot. The exact path of that copy is shown in the update panel and
  written into the `<DATA_DIR>/update-hold` file, and the README gives the manual restore
  procedure from that copy. For you: if a bad update cannot roll itself back, the previous
  version can still be put back by hand, even after a reboot — the path to use is displayed
  with the message — and your `.env` and data are left untouched. This point does not concern
  Docker installations running the published images.
- If `DATA_DIR` is placed inside the application folder anywhere other than `data/` (for
  example `<app>/storage`), a source-based update is now refused before any download or write,
  because the update's `rsync --delete` would erase the backup stored there. For you: nothing
  is modified and the message says what to change (move `DATA_DIR` outside the application
  folder or under `data/`), instead of an update silently deleting its own backup.

### Changed

- Documentation: the installation commands in the README are now frozen on the current version
  (the `2026.12.005` tag, no longer `main`) and each installation block checks first and
  refuses to run when a Cohors installation is already present; the `git clone` block uses
  `cp -n` so an existing `.env` is never overwritten. For you: pasting the README commands on a
  server that already runs Cohors can no longer overwrite your `.env` or your
  `docker-compose.yml`.

## 2026.12.004 - 2026-12-20

### Fixed

- An update is now only declared successful when its services are healthy, not merely running
  the right version. During an update Cohors waits for the services' declared healthchecks
  (the app's health endpoint and the worker's socket) to pass; a service that stays unhealthy
  until the timeout fails the update and triggers the automatic rollback. For you: a release
  that starts but does not actually serve the site can no longer be reported as successful —
  Cohors goes back to the version that worked.
- Source-based installations (`build:` in `docker-compose.yml`) now get the same health wait
  and a real rollback: the current source tree is backed up (without `.env`, `data/` or
  `.git`), the new release is built and waited on, and if it does not become healthy the
  previous tree is restored, rebuilt and waited on in turn. For you: guilds that build from
  source are protected like image-based ones — a bad release puts the working version back,
  and your `.env` and data are left untouched.
- Docker Compose v2.1.1 or newer is required for updates: on an older Compose the updater
  refuses before pulling or starting anything and says what to upgrade. For you: no
  half-applied update on an old host — you get a clear message telling you to update Docker
  Compose instead.
- Healthchecks now probe every 5 seconds instead of 30 and work on older Docker Engines
  (tested on 20.10 and 24.0). The environment variable `UPDATE_WAIT_TIMEOUT` (180 seconds by
  default) sets how long the updater waits for the services to become healthy. For you: a
  healthy update is noticed quickly, and the wait can be raised if your server needs more
  time.

### Changed

- Image-based guilds already installed: the updater does not modify your `docker-compose.yml`,
  only `.env`. Your services keep the old `interval: 30s` probes, so an update may wait about
  30 seconds longer before being declared successful. This is harmless. If you want the new
  5-second probes, the simplest option is to edit your own `docker-compose.yml` and change
  `interval: 30s` to `interval: 5s` in both healthchecks (the `app` and `worker` services),
  then run `docker compose up -d`. To take the compose file shipped with this version instead,
  do this in the folder that holds your `docker-compose.yml` — it saves a copy first, downloads
  to a separate file and points at this version (`2026.12.004`), not at whatever `main` holds
  later: `cp docker-compose.yml docker-compose.yml.bak`
  `curl -fsSL -o docker-compose.yml.new https://raw.githubusercontent.com/LostInTheBugs/cohors/2026.12.005/deploy/docker-compose.yml`
  `diff docker-compose.yml.bak docker-compose.yml.new` — report your own settings (port, paths,
  network, Traefik labels…) into `docker-compose.yml.new`, then
  `mv docker-compose.yml.new docker-compose.yml` and `docker compose up -d`.
  Your `.env` and data stay as they are.
- Maintenance: the CI now has an update integration test running against a real Docker daemon
  and the GitHub Actions used by the workflows were updated. For you: nothing to do — future
  updates are tested on real Docker before shipping.

## 2026.12.003 - 2026-12-19

### Fixed

- When an update fails, the rollback now explicitly restarts the previous version instead of
  assuming it is still around: the previous version is pinned in `.env` and Cohors checks that
  it is really the one running. For you: a guild that followed `latest` discovers it is now
  pinned on the version it was actually running, the panel says "rollback succeeded, pinned
  on X", and you finally know which version is live.
- A failed update is no longer retried on its own every five minutes, nor by automatic
  updates: the failed request is set aside, the panel stops showing a pending update, and
  nothing is tried again until an administrator submits a new request from the panel. For
  you: a broken release can no longer keep retrying over the guild site by itself — you
  decide when to try again, and automatic updates leave a version alone once it has failed.
- If the rollback itself fails, all updates are blocked until an administrator deletes the
  file `data/update-hold` (the exact path is shown in the update panel), then submits a new
  request. For you: no update can be started while the site is in a known-bad state, and the
  panel tells you exactly which file to remove to unblock it.

## 2026.12.002 - 2026-12-19

### Fixed

- When an update fails, Cohors now returns to the previous version by itself and verifies
  it. If the new version does not come up, the update tool restores the previous
  configuration, restarts the previous version, and checks the version actually running
  (the containers' version label, app and worker) — the rollback is confirmed on what is
  running, not on what was requested. Each outcome is reported separately: succeeded,
  failed with manual intervention required (the rollback did not come up either), nothing
  changed (the image pull failed), or no previous version to return to.
- The update panel now says clearly when a rollback failed and the guild site needs manual
  intervention, instead of reporting a generic failure.

### Changed

- Test mode (dry run) documentation clarified: a dry run only writes a status and a log
  entry; it changes neither `.env` nor the containers.
- Image updates proposed by Dependabot are limited to patch and digest updates; version
  jumps of the base image are ignored.

## 2026.12.001 - 2026-12-17

### Security

- Docker updates are now verified end to end. The update tool records the target version in
  `.env` (`COHORS_TAG`), pulls exactly that version's images, and after the restart checks
  the version actually running (the `org.opencontainers.image.version` label of the
  containers). If anything fails — pull, start, or verification — the previous configuration
  is restored, so a failed update can no longer leave the guild site on a broken or mixed
  version. Rolling back to the previous version remains a one-line change in `.env`.
- The update tool's dry-run only reports what it would do; it changes nothing on disk.
- Backup restoration and update archives are validated before extraction: every member is
  checked (regular files and directories only, no path escaping the target folder, no
  symlinks). A single suspicious member rejects the whole archive instead of being cleaned
  up member by member.
- Base images are pinned by digest: the app image builds from `python:3.12-slim` pinned to
  `sha256:5b5fe805…` and the worker additionally from `docker:cli` pinned to
  `sha256:cc8dfc33…`, so two builds of the same release always start from identical images.
  Dependabot (docker ecosystem) now watches both Dockerfiles and opens weekly PRs to keep
  the pinned digests current, so security fixes still flow in.

## 2026.10.064 - 2026-10-17

### Security

- Content-Security-Policy: `script-src` no longer allows arbitrary inline code. It lists the
  sha256 hash of every page's embedded `<script>` block, computed at startup from the served
  files (`app/core/csp.py`): a script injected into a page (for example through a missed
  escape in dynamic HTML) or an inline `on…=` handler is now refused by the browser. Hashes
  rather than nonces, so the pages the service worker keeps for offline use stay valid.
- SimulationCraft reports (`/reports/<id>/report.html`) are served in a CSP `sandbox`: their
  scripts run with an opaque origin that cannot read the site's cookies or call its API.
- The voice portal (third-party HTML relayed on its own host) keeps the previous policy.
- Styles still allow inline (`style=` attributes throughout the UI).

### Changed

- Top Stuff page: the 🎯 / ⭐ wishlist buttons use a delegated listener instead of
  inline `onclick` (same behaviour).

### Tests

- Every embedded script of every page is hashed in the served CSP, `script-src` has no
  `'unsafe-inline'`, no page produces an inline event handler, reports are sandboxed and the
  voice portal keeps its policy. Also checked in a real browser: all 30 pages load with no CSP
  violation or JS error, and an injected handler / script is blocked.

## 2026.10.063 - 2026-10-17

### Security

- Reproducible builds: new `requirements.lock` pins every Python package (direct and
  transitive) to an exact version with hashes; the app image and CI install it with
  `pip install --require-hashes`. `requirements.txt` keeps the direct dependencies and their
  ranges; the refresh procedure is in CONTRIBUTING.
- Supply chain: every GitHub Action in the workflows (tests, image, release) is pinned to a full
  commit SHA instead of a moving tag, with Dependabot proposing weekly bumps.
- Repository tests check that the lock covers `requirements.txt` within its ranges, that every
  entry is hashed, and that no workflow uses an unpinned action.

## 2026.10.062 - 2026-10-17

### Fixed

- Simulation worker: the startup clean-up of leftover simulation containers could remove an
  unrelated container on a shared Docker host, as long as its name started with `sim-`. Every
  simulation container now carries the `cohors.sim=1` label and only labelled containers are
  cleaned up (plus, for the upgrade, unlabelled ones from older releases that match both the exact
  `sim-<job id>` name and the SimulationCraft image).

### Security

- Password check: the scrypt cost parameters read back from a stored hash are now bounded
  (n between 2^10 and 2^15 and a power of two, r ≤ 8, p ≤ 4, explicit memory cap), so a corrupted
  hash can no longer make a login attempt use excessive memory or CPU.

### Docs

- README project structure and CONTRIBUTING now describe the current layout (`app/routers/`,
  `app/services/`) and the API test suite.

## 2026.10.061 - 2026-10-14

### Fixed

- Add-on **1.16.1**: a wishlist or loot export pasted in game was refused (« aucune ligne valide »):
  the game doubles every « | » of a pasted text; the add-on now reads it correctly. The site's loot
  history import accepts such text too.

## 2026.10.060 - 2026-10-14

### Changed

- Add-on **1.16.0**, easier to use:
  - the window opens on a new « Accueil » tab: one line per feature (wishlist, loot, calendar,
    recipes) shows where you stand, in green (ready), orange (to do) or grey (optional or officers
    only), with a button to the matching tab;
  - each tab starts with numbered steps (what to copy on the site, where to paste it, which button
    to click), and the empty field says what to paste;
  - buttons with explicit names (« Importer la liste », « Boss suivant », « Fin de soirée »,
    « Lire le calendrier », « Lire mes recettes », « Recommencer », « Diagnostic »); recipes have
    their own « Métiers » tab;
  - each tab keeps its own field content (the wishlist text no longer shows up in the calendar tab);
  - the active tab is highlighted instead of greyed out; the whole field area can be clicked;
  - symbols the game fonts do not draw (⭐, →, ▶, emojis) replaced by words, e.g. « (prio, BIS
    +2.5 %, visé Héros) ».
- Help and site texts use the new add-on button names.

## 2026.10.059 - 2026-10-14

### Fixed

- Stuff conseillé: a full simulation queue no longer accepts new calculations (same limit as the other
  simulations).
- The site no longer waits while maximum item levels are fetched from Wowhead (the fetch was made
  while holding the database lock).

### Changed

- Maximum item levels older than 30 days are re-read automatically (at most 40 per calculation).

## 2026.10.058 - 2026-10-14

### Added

- Stuff conseillé: « 🔎 D'où viennent ces résultats » under every result — the export used and its age,
  the mode, the method (SimulationCraft version and settings, healer stat priority or BiS guide), the
  dates of the BiS snapshot and of the maximum levels, the season; it turns orange when data is old.

## 2026.10.057 - 2026-10-14

### Fixed

- When Blizzard or Warcraft Logs cannot be reached (network down, DNS, timeout), character equipment,
  item sheets and attendance answered with a server error; they now show a clear « injoignable »
  message.

### Added

- Robustness tests: migration of a database from the oldest version in the history (fake data,
  `tools/make-old-db.py`), and every page / API checked while the external APIs are down, refuse the
  keys or rate-limit.

## 2026.10.056 - 2026-10-14

### Added

- Administration: Settings → 📈 Utilisation — how many members opened each page over 7 / 30 days, pages
  never opened, and where accounts stand (linked characters, main, wishlist, add-on). Only « this
  account opened this page that day » is stored, erased after 90 days.

## 2026.10.055 - 2026-10-14

### Added

- Dashboard: a 3-step welcome guide for members (link characters and pick a main, fill in the wishlist,
  install the add-on); the weekly Discord recap counts the accounts still to complete.
- E-mail change: by the member (Settings → 🔒 E-mail & mot de passe, password required) or by an
  administrator (👤 Comptes → ✉️ E-mail); the address is updated everywhere it is used.

### Changed

- Invitation page: new wording, and the suggested address can be corrected when creating the account.

## 2026.10.054 - 2026-10-13

### Added

- Loot history import: the new loot is posted in the bot's Discord channel (« 🎁 Butin du raid », with
  wishlist tags; « Publier sur Discord » box), and players who received an item from their wishlist get
  a notification suggesting to remove it.

## 2026.10.053 - 2026-10-13

### Added

- Attendance: « 🚫 Inscrits absents » on the Raids page — players who accepted a raid in the in-game
  calendar but are not in that evening's Warcraft Logs report (another character of the same account
  counts as present; officer overrides win). Past calendar events are now kept at each import.

## 2026.10.052 - 2026-10-13

### Changed

- Accounts: officers can now open Settings → 👤 Comptes and switch a member to officer or an officer
  back to member (administrators and the administrator role stay out of their reach; e-mail
  addresses are hidden from officers). Every role change asks for confirmation.

## 2026.10.051 - 2026-10-13

### Changed

- Calendar: the « Préparation » column of a raid card is split into titled sections with one row
  per item — missing raid buffs with the class that brings them, players to get ready (enchants /
  gems, slots), one piece away from a set bonus, goals.

## 2026.10.050 - 2026-10-13

### Changed

- Calendar: each raid is a tidy collapsible card — date, counters and warnings in the header;
  attendees grouped by role (from the spec when no officer role is set), « no answer » folded,
  raid buffs shown as n/total with only the missing ones; officer import tools folded into one
  « 🛠️ Outils officiers » block.

## 2026.10.049 - 2026-10-13

### Changed

- Dashboard: the « 🚀 Première configuration » card disappears once all steps are done (it comes
  back if a step is undone); the checklist stays available at `/start`.

## 2026.10.048 - 2026-10-12

### Added

- Loot history: after the raid, the add-on's Loot tab → « Soirée » gives a text to paste on the
  Calendar page (« 🎁 Importer le butin »). The site keeps who got what: « N en 30 j » next to names
  in the add-on (add-on **1.15.0**, per account), a « 🎁 Butin de raid » card on the character sheet,
  and « 🎁 Reçu en raid » in wishlists. Pasting the same text twice adds nothing.

## 2026.10.047 - 2026-10-12

### Added

- Loot council, add-on **1.14.0**: « Boss ▶ » in the Loot tab (or `/cohors boss`) shows a boss's
  loot with the group members who have each item on their wishlist (⭐ prio, BiS gain, target
  track, already received tonight). The boss is picked automatically when the fight starts.

### Fixed

- Add-on wishlist alert: bosses are read in the client's real order (name, then ids) — the boss
  was not selected and its description was shown; the journal's class/slot filters no longer hide
  items; an item of a boss is no longer repeated under « Autres ».

## 2026.10.046 - 2026-10-12

### Changed

- Wishlist: target track per piece — Mythe (default), Héros or Champion. A piece counts as owned
  only when worn at that level; worn lower it shows « 298 → Mythe ». The loot council export
  carries the target level and add-on **1.13.1** ignores a wish when the dropped item is below it.

## 2026.10.045 - 2026-10-12

### Added

- Loot council: officers export « who wants what » from the calendar (« 📦 Export loot (addon) »)
  and paste it into the add-on. Add-on **1.13.0**: new « Loot » tab — on an item tooltip and on
  each loot roll it shows, among the group, who has the item in their wishlist (⭐ priority, BiS
  gain), the best item-level gains (by armor type), who is one piece away from a set bonus, and
  what each player already received tonight; « Soirée » / `/cohors loot` list the evening's loot.

## 2026.10.044 - 2026-10-12

### Fixed

- Tier set: only 5-piece sets count — other item sets reported by the API (legacy or crafted
  sets of 2 or 8 pieces) no longer show in the Set column or the « one piece away » lists.

## 2026.10.043 - 2026-10-11

### Added

- Tier set: characters one piece away from a set bonus (1/5 or 3/5) — on the player readiness
  page and under each calendar raid (attendees), to hand out tier pieces.

## 2026.10.042 - 2026-10-11

### Added

- Character sheet: « 🩺 Préparation » card — missing enchants (linked to the guild's crafters),
  empty sockets, tier set and progress since last week, on the Hero / Myth pieces.

## 2026.10.041 - 2026-10-11

### Added

- Player readiness: each missing enchant links to the crafting search for that slot (helm,
  shoulders, chest, boots, ring, weapon enchants; spellthread for legs) — who in the guild
  can make it.

## 2026.10.040 - 2026-10-11

### Added

- Discord raid composition: « 🩺 À préparer » field — attendees still missing enchants or gems
  on their Hero / Myth pieces.

## 2026.10.039 - 2026-10-11

### Added

- Calendar: « 🩺 À préparer » line on each raid — attendees still missing enchants or gems on
  their Hero / Myth pieces, with the slots on hover and a link to the player readiness page.

## 2026.10.038 - 2026-10-11

### Fixed

- Rankings progression and weekly recap: character names shown with the roster's casing
  instead of lower case; names in the progression table link to the character sheet.

## 2026.10.037 - 2026-10-11

### Added

- Rankings: Mythic+ rating gain in the « 📈 Progression » table, with iLvl / MM+ sort buttons.
- Discord weekly recap: « 🗝️ Cote MM+ de la semaine » — the five biggest rating gains.

## 2026.10.036 - 2026-10-11

### Added

- Player readiness: « Set » column — tier set pieces worn (4/5 = 2- and 4-piece bonuses), set
  name and active bonuses on hover. Collected by the daily snapshot from this release on.

## 2026.10.035 - 2026-10-11

### Added

- Player readiness: progress since the snapshot 7 days ago (or the oldest one with enchant
  data) — « 📈 » summary line, ↗ next to characters who added enchants or gems, and the same
  summary in the weekly recap's « 🩺 Préparation » field.

## 2026.10.034 - 2026-10-11

### Added

- Discord weekly recap: « 🩺 Préparation » field — characters still missing enchants or gems
  on their Hero / Myth pieces, the five most behind, and a link to the player readiness page.

### Changed

- Readiness logic moved to `app/services/readiness.py` (shared by the page and the bot); new
  repository test enforcing that services never import routers. Dead imports and variables
  reported by pyflakes removed.

## 2026.10.033 - 2026-10-11

### Added

- Player readiness: « 📋 Discord » button for officers — posts the characters with missing
  enchants or gems on their Hero / Myth pieces to the bot channel (mains only when « Mains
  seulement » is checked), with a link back to the page.

## 2026.10.032 - 2026-10-11

### Added

- Dashboard: « 🩺 Prépare tes personnages » card — players whose linked max-level characters
  miss enchants or gems on their Hero / Myth pieces see which slots to fix, with a link to
  the player readiness page.

## 2026.10.031 - 2026-10-11

### Added

- Player readiness: « Pièces Héros / Mythe seulement » filter, on by default — missing enchants
  and empty sockets on pieces below a minimum item level (Champion and lower) are ignored.
  Default threshold 305 (Hero 1/6, Midnight season 2); officers adjust it on the page each
  season. Hovering a slot shows its item level.

## 2026.10.030 - 2026-10-10

### Changed

- Pages: the helpers every page repeated (selection, API calls, number and date formatting,
  class colours, logout link) now come from one shared file, `/static/common.js`. No visible
  change; a repository test makes sure each page loads it.

## 2026.10.029 - 2026-10-10

### Added

- Dashboard: players who haven't linked any character get a reminder card explaining what
  linking unlocks (craft orders, main name, raid fill-in, personal pages).

## 2026.10.028 - 2026-10-10

### Added

- Craft orders: « 📨 Demander » on an item card sends an order to a guild crafter (with a
  note); new « 🧾 Mes commandes » page to accept, finish, decline or cancel orders, with a
  notification at each step.

## 2026.10.027 - 2026-10-10

### Added

- Calendar: « 🔎 Compléter » on each raid lists the active players available to fill in
  (not signed up, not unavailable, not on an account already coming), with role, spec and
  item level — those who would bring a missing raid buff first.

## 2026.10.026 - 2026-10-10

### Added

- Calendar: « 📋 Discord » button (officers) posting a raid's composition to Discord —
  attendees by role, maybes, missing raid buffs, schedule and wanted items per boss.

## 2026.10.025 - 2026-10-10

### Added

- « 🩺 Player readiness » page (Raid/MM+ menu): item level, Mythic+ rating, missing enchants
  and empty sockets for every max-level character snapshotted in the last 7 days. Enchant and
  socket data are collected by the daily snapshot from this version on.

## 2026.10.024 - 2026-10-10

### Added

- Calendar: for each upcoming raid, the raid buffs and debuffs covered and missing according
  to the classes of the players who accepted (Bloodlust and battle resurrection included).

## 2026.10.023 - 2026-10-10

### Changed

- Global search: « Did you mean » only offers corrections that actually find something.

## 2026.10.022 - 2026-10-10

### Changed

- Global search: when nothing is found, it now says what it covers (characters snapshotted
  in the last 30 days, this season's loot, recipes of the last 2 expansions, gear worn,
  wishlists) and suggests corrections for typos (« Did you mean … »).

## 2026.10.021 - 2026-10-10

### Added

- Global search: a 🔎 button in the menu, or Ctrl+K (or « / ») on any page. It finds
  characters, items (loot, gear worn, crafted items, wishlists — each opens its item card),
  recipes and pages. Accents and case are ignored.
- The crafting page accepts `?q=` to open the « Who can craft… » search pre-filled.

## 2026.10.020 - 2026-10-10

### Added

- Item card (`/item/<id>`): where an item drops (raid or dungeon boss), who has it on their
  wishlist (priority and BiS first), who already wears it and who can craft it. Item names in
  the « Who can craft… » search and in the wishlist open the card.

### Changed

- The loot table now also stores item names (French and English); it is fetched again once
  after the update to fill them in.

## 2026.10.019 - 2026-10-10

### Added

- Game recipe catalogue: Enchanting, Mining, Herbalism and Skinning are now synced too, so
  « Who can craft… », My recipes and raid prep cover every profession that has recipes. The
  new professions are fetched shortly after the update, without waiting for the daily refresh.

### Changed

- Game recipe sync: a profession that fails no longer stops the others.

## 2026.10.018 - 2026-10-10

### Added

- Crafting page (Guild menu): new « Who can craft… » search. Type an item or recipe name to
  see which guild members can craft it, from the recipes they know in game (Blizzard API, last
  two expansions) and the recipes declared in My recipes or via the add-on. Recipes nobody
  knows are listed as « Nobody in the guild ».

## 2026.10.017 - 2026-10-09

### Changed

- Internal clean-up after the `app/main.py` split: the music router builds the TeamSpeak
  channel list in one place; `app/main.py` no longer re-exports helpers that only the tests
  used, and the tests import them from their own modules. No user-visible change.

## 2026.10.016 - 2026-10-09

### Fixed

- Admin → Jobs: the "Mises à jour" row now reflects every update check, including the
  "Vérifier" button of the update panel, and shows failed checks as errors. It used to
  follow only the automatic daily check and could show a days-old version.

## 2026.10.015 - 2026-10-09

### Changed

- Internal: `app/main.py` split continues — it is now essentially the entry point (startup,
  sign-in and registration, HTML pages, middlewares, router wiring). Moved out in this release:
  guild, background-job and first-run admin (`app/routers/admin_guild.py`, `admin_jobs.py`,
  `setup.py`); branding, PWA and addon download (`app/routers/branding.py`, `pwa.py`,
  `addon.py`); music / SinusBot (`app/routers/music.py`); the voice portal
  (`app/routers/voice.py`). No user-visible change.

## 2026.10.014 - 2026-10-09

### Changed

- Internal: `app/main.py` split continues. Daily character snapshots (capture, alerts,
  WCL backfill, sync loop) now live in `app/services/snapshots.py` with their routes in
  `app/routers/snapshots.py`; the Discord bot loop and weekly recap in
  `app/services/bot_loop.py` (the on-demand recap route joins `app/routers/admin_bot.py`);
  the progression ranking in `app/services/progression.py`. No user-visible change.

## 2026.10.013 - 2026-10-09

### Changed

- Internal: `app/main.py` split continues. Battle.net and Warcraft Logs data (roster,
  character sheets, guild progress, raid reports, comparator) now live in
  `app/routers/bnet_wcl.py`; the guild pages (guild info, leaderboards, progression,
  recently seen, crafting directory, fun awards) in `app/routers/guild.py`.
  No user-visible change.

## 2026.10.012 - 2026-10-09

### Changed

- Internal: `app/main.py` split continues. The simulation engine (queue, worker, SimC
  crash fallback, per-kind runners) now lives in `app/services/sims.py`; the simulation,
  "Stuff conseillé" and report routes in `app/routers/sims.py`; saved profiles and group
  simulations in `app/routers/profiles.py`. No user-visible change.

## 2026.10.011 - 2026-10-09

### Changed

- Internal: `app/main.py` split continues. Raid attendance now lives in
  `app/routers/attendance.py` (the "Moi" overview joins `app/routers/me.py`); the
  "Stuff conseillé" helpers — SimC export parsing, embedded BIS guide, crafted gear,
  item stats and ranking — in `app/services/stuff.py`. No user-visible change.

## 2026.10.010 - 2026-10-08

### Changed

- Internal: `app/main.py` split continues. The Mythic+ board now lives in
  `app/routers/mplus.py`; the in-game calendar (addon import, officer targets, Discord
  reminders) in `app/routers/gcal.py`. No user-visible change.

## 2026.10.009 - 2026-10-08

### Changed

- Internal: `app/main.py` split continues. The raid prep workshop now lives in
  `app/routers/prep.py` with `app/services/game_recipes.py` and `app/services/crafting.py`;
  the "Moi" space (M+ alerts, notifications, my recipes, unavailability) in
  `app/routers/me.py` with `app/services/mplus.py`. No user-visible change.

## 2026.10.008 - 2026-10-07

### Changed

- Internal: `app/main.py` split continues. The update panel and its background check now live
  in `app/services/updates.py` and `app/routers/admin_updates.py`; background-job settings in
  `app/services/jobs.py`; the wishlist in `app/routers/wishlist.py` with
  `app/services/wishlist.py` and the loot-table sync in `app/services/loot.py`.
  No user-visible change.

## 2026.10.007 - 2026-10-07

### Changed

- Internal: `app/main.py` split continues. API keys and SMTP settings now live in
  `app/services/` and `app/routers/admin_api_keys.py` / `admin_mail.py`; backup and restore in
  `app/routers/admin_backup.py`; the database schema and migrations in `app/core/schema.py`;
  guild settings in `app/services/guild_settings.py`. No user-visible change.

## 2026.10.006 - 2026-10-07

### Changed

- Internal: `app/main.py` split continues. Discord bot settings now live in
  `app/services/bot.py` and `app/routers/admin_bot.py`; the admin accounts and invitations
  routes in `app/routers/admin_users.py`; the guild identity helper in `app/core/brand.py`.
  No user-visible change.

## 2026.10.005 - 2026-10-07

### Changed

- Internal: `app/main.py` split continues. The raid calendar (`/api/raids…`), the guild
  dashboard (`/api/dashboard`) and My characters (`/api/me/chars…`, `/api/mains`) now live
  in `app/routers/`. No user-visible change.

## 2026.10.004 - 2026-10-07

### Changed

- Internal: `app/main.py` split begins. Configuration, the SQLite helper, sessions and role
  guards now live in `app/core/`; the account settings routes (`/settings`, `/api/me/settings`,
  `/api/me/password`) live in `app/routers/account.py`. No user-visible change.

## 2026.10.003 - 2026-10-05

### Changed

- SimulationCraft engine pinned to a dated build (`1210-2026-10-04-2d54d82`) instead of
  `latest`, which was never refreshed once pulled. The worker pre-pulls it on start;
  `tools/bump_simc.py` updates the pin.

## 2026.10.002 - 2026-10-04

### Security

- Encrypt secrets at rest: API keys, bot token and SMTP password are now stored in the database as Fernet-encrypted values prefixed with `enc:v1:`. A new `secret.key` file (permissions `0o600`) or the `COHORS_SECRET_KEY` env var holds the symmetric key. Existing plaintext secrets are encrypted on first startup.
- Exclude `secret.key` from app backups: the key is intentionally not archived. Back it up separately — losing it means re-entering the three secrets on a new instance.
- Warn in settings UI when a secret cannot be decrypted (wrong key, corrupted data) so users know to re-enter it.
- Add `COHORS_SECRET_KEY` to `.env.example` and `deploy/.env.example` with generation instructions.
- Document the secret key in README.md.

## 2026.10.001 - 2026-10-04

### Security
- Session tokens are stored hashed (SHA-256); existing sessions are migrated in place — nobody is signed out.

## 2026.09.155-c2 - 2026-10-03

### Fixed
- Docs: corrected two stale references saying the app mounts the Docker socket — only the worker does.

## 2026.09.155-c1 - 2026-09-30

### Fixed
- Aide : deux fonctions manquaient — l'export de la wishlist vers l'addon (alerte des boss en instance, sections Top Stuff et Addon) et le bouton « ✏️ Modifier cette page » de 🛡️ Infos & liens (administrateurs).

## 2026.09.155 - 2026-09-30

### Changed
- Page 📖 Aide mise à jour et réorganisée dans l'ordre du menu : chaque section indique où trouver la page (📍 Menu › Page, lien direct). Nouveautés documentées : progression de la guilde (Rapports), colonne Raid du roster, carte Progression & talents de la fiche, talents Blizzard, filtre BIS et meilleures pièces d'artisanat du Stuff conseillé, recettes lues sur Blizzard (addon facultatif).
- Nouvelle section 🛠️ Administration (invitations, première configuration, SMTP, synchronisations, clés API, guilde, mises à jour, sauvegarde) — ces réglages étaient mélangés à la section Stuff conseillé.

### Fixed
- Aide en anglais : 8 puces n'avaient pas de traduction et une traduction du Top Stuff contenait du texte français. Un test vérifie désormais que chaque puce de l'Aide est traduite.

## 2026.09.154 - 2026-09-29

### Added
- Raids : carte « 🏰 Progression de la guilde » (API Blizzard) — pour chaque boss de l'extension en cours, nombre de membres de niveau max l'ayant tué par difficulté (noms au survol), bascule Raids / Donjons, filtre « Mains seulement ». `GET /api/guild/progress?kind=raid|dungeon` (cache 15 min).
- Roster : colonne « Raid » — meilleure difficulté de chaque membre de niveau max (ex. `9/21 H`).
- Stuff conseillé : build « Talents actuels (Blizzard) » (talents en jeu de la spé de l'export) et avertissement quand les talents en jeu diffèrent de ceux de l'export SimC.

## 2026.09.153-c1 - 2026-09-29

### Fixed
- Fiche personnage, progression : noms des raids, donjons et boss en français (l'API Blizzard des rencontres les renvoie en anglais ; ils sont repris du journal du jeu, cache 24 h).
- Donjons : une colonne sans nom apparaissait (mode sans difficulté renvoyé par Blizzard) ; ce mode est ignoré.

## 2026.09.153 - 2026-09-29

### Added
- Fiche personnage : carte « 🏰 Progression & talents » depuis l'API Blizzard — boss de raid tués et donjons terminés par difficulté pour l'extension en cours (détail des boss au clic), spé active, arbre de héros et code de talents de chaque spé (bouton Copier).
- API : `GET /api/char/{realm}/{name}/talents`, `/raids-progress`, `/dungeons-progress` (cache 30 min). L'extension en cours est prise dans le journal du jeu, pas dans l'ordre des extensions renvoyé pour le personnage.

## 2026.09.152-c30 - 2026-09-28

### Fixed
- Affichage cassé sur toutes les pages en c29 : une ligne parasite `pp/static/char.html` avait été insérée entre chaque ligne de 29 pages HTML (script de mise à jour des `?v=`). Lignes retirées, test ajouté.

## 2026.09.152-c29 - 2026-09-27

### Changed
- Recettes connues récupérées automatiquement depuis Blizzard (extension en cours + précédente) : « Mes recettes », préparation de raid et stuff conseillé. L'import de l'add-on devient facultatif.
### Added
- « Mes recettes » : bouton « 🔄 Relire depuis Blizzard » et date du dernier relevé.

## 2026.09.152-c28 - 2026-09-27

### Added
- **Artisans de la guilde d'après les recettes connues renvoyées par l'API Blizzard.** Quand une recette n'a aucun artisan signalé, le tableau affiche les membres qui ont le métier, triés par points.

## 2026.09.152-c27 - 2026-09-27

### Fixed
- **BIS : Murder Row / Allée du meurtre classés en Mythique+.** Ces sources étaient « multi-contenus » et s'affichaient sous tous les filtres (même « Artisanat » seul).

## 2026.09.152-c26 - 2026-09-27

### Added
- **Meilleures pièces d'artisanat par emplacement dans Stuff conseillé.** Quand la case
  « Artisanat » est cochée, une table séparée affiche les objets fabricables de
  l'extension en cours adaptés au personnage, avec les artisans de la guilde qui
  connaissent la recette. Les recettes du jeu sont reliées à leurs objets via la
  recherche Blizzard par nom exact (l'API « recipe » ne renvoie plus `crafted_item`).
  Synchronisation de Couture (197) et Joaillerie (755).

## 2026.09.152-c25 - 2026-09-27

### Changed
- **Crash fallback on Segfault (rc 139).** SimulationCraft's official Docker image is
 Alpine/musl-based; secondary threads get only 128 KB stack and crash on certain
 objects (e.g. *Réceptacle rituel de l'Entortillâme*, id 270162). The new
 `_sim_with_crash_fallback()` retries with `threads=1` first, keeping the object
 in the calculation (full result, just slower). The object is stripped only as a
 last resort.
- **Stuff stats readout** now uses `threads=1` (single iteration gains nothing from
 parallelism, and avoids false "crash" classifications for the same object).

## 2026.09.152-c24 - 2026-09-27

### Added
- **CI: ESLint on page JavaScript.** `tools/lint-js.mjs` runs `no-undef` and
  `no-use-before-define` on every page's inline scripts. Combined with the existing
  `check-inline-js.py` (which checks `node --check` syntax), this now catches bugs that
  were previously only found at runtime in the browser:
  - `_updRetryCount` used without being declared (caught by `no-undef`);
  - `const ap` read before its declaration in `updRender` (caught by `no-use-before-define`).
  Shared scripts (`nav.js`, `esc.js`, etc.) are linted first; their top-level declarations
  and `window.NAME = …` exports are fed as globals to the page linter, so no manual
  maintenance is needed.

### Fixed
- **Settings: `let me = null` declaration restored.** The declaration was removed in
  commit 4c9d14b (c8); `me = await jget("/api/me")` then created an implicit global,
  which works in non-strict mode but only by accident. ESLint now catches this pattern.

## 2026.09.152-c23 - 2026-09-27

### Added
- **English translations for BIS filter and update tracking.** `i18n.js` now includes
  a comprehensive set of English strings: BIS filter labels ("Filter the BiS guide on",
  "All ticked contents", "No content selected", etc.), content type labels ("World Boss",
  "Delves", "Crafting"), and update tracking messages ("updater active", "inactive for N min",
  "deploying v...", "~N min N s left", etc.). A regex rule translates full content lists
  ("Raid · Mythique+ · Gouffres") as a whole, replacing per-key translations.

## 2026.09.152-c22 - 2026-09-27

### Fixed
- **Settings: `updRender` no longer throws ReferenceError for `ap`.** The `const ap = st.applier`
  declaration was placed after first use (line 896) but declared later (line 920), causing
  `updRender` to crash in modern JS engines. Moved the declaration to the top of the function.

## 2026.09.152-c21 - 2026-09-27

### Fixed
- **Updater dry-run no longer reports a fake success.** `apply-update.py --dry-run` used to write
  `applied=<version>` / `result="ok"`, so the settings page could show the update as done before it
  ran. A dry-run now records `result="dry-run ok"` only; a real run still records `applied`, `at`
  and `result="ok"`.
- **Settings: updater heartbeat warning.** A warning is shown when the updater is installed but has
  not been seen for more than 15 minutes (`applier.seen_at`), pointing at `cohors-update.timer`.
- **Stuff: BIS labels** for `worldboss` and `craft` in the results.
- **`/stuff`: no more page-specific `no-store` headers**; static assets are cache-busted by version
  (`?v=`) and the service-worker cache name.

### Removed
- Dead code in `stuff.html` (`pollMultiple`, `renderMultiple`).

### Docs
- `cohors-update.service` / README: `WorkingDirectory` must be the repository root (where
  `deploy/` sits), not `app/`.

## 2026.09.152-c20 - 2026-09-26

### Changed
- **Stuff: simulated contents vs BIS filter.** `STUFF_CONTENTS` now only holds simulable contents
  (raid, M+, delves); `BIS_CONTENTS` (with labels) adds World Boss and Craft for the BIS filter.
  `content: "craft"` outside BIS mode is rejected with 400.
- **`bis_content` validation**: at most 10 raw values, de-duplicated, unknown values rejected (422).

### Fixed
- **BIS with only World Boss or Craft ticked** no longer silently falls back to Raid.
- **BIS filter**: a source missing from `BIS_CONTENT_MAP` is still shown but now logged, instead of
  being treated like a multi-content source.
- **Sim label** shows "· rang max" again in max-rank mode.

### Tests
- Every `src_fr` of `bis.json` must be mapped; no duplicate key in `BIS_CONTENT_MAP` (checked on the
  source); SimC export parsing regression test (`shaman="Name"`).

## 2026.09.152-c19 - 2026-09-26

### Fixed
- **Stuff: deadlock on "current" / "max rank" mode.** `POST /api/stuff` re-acquired the database
  lock it already held and froze every database request until a restart. The per-user limit check
  and the insert now share a single locked block.
- **Stuff: max-rank mode ignored.** `mode: "max"` (and legacy `max_rank: true` without `mode`) now
  actually enables max rank.
- **Updates: progress bar.** The state exposes `applier.running` / `running_at`; the updater clears
  `running` and records `at` on success and failure; the page polls with a real backoff, survives
  the app restart, and only reports "done" when the requested version is applied.
- **BIS mapping**: duplicate keys removed; `Szorak` alias added (raid); `Kings Rest & Catalyseur`
  mplus → worldboss; `Tier Set & The Coiled Altar` mplus → raid. The `Szorak` sources stay raid.

### Notes
- `app/VERSION` aligned with `VERSION`.
- Tag `2026.09.152-c18` points to the pre-fix code; use c19 or later.

## 2026.09.151-c1 - 2026-09-20

### Fixed
- **Admin settings: the *Updates* button is now actually visible.** It was wired in JavaScript but
  missing from the admin reveal list, so it stayed hidden for administrators (the panel itself was
  reachable, the button was not). Also drops the now-dead public demo link from the README.

## 2026.09.151 - 2026-09-20

### Added
- **Updates from the admin panel**: the app compares its version with the latest published release
  (on demand via *Check now*, or on a schedule: never / 6 h / 12 h / 24 h / 2 days / weekly,
  daily by default) and applies it **manually or automatically** as soon as a version is
  available. A running or queued simulation postpones the request — an update never interrupts a
  sim. The panel shows the installed version, the latest release (with a link to its notes), the
  pending request and the updater's heartbeat and last result.
- `deploy/apply-update.py` + `cohors-update.{service,timer}`: host-side updater (systemd timer,
  no extra privileges) that applies a requested update — image deployments pull the new images,
  source deployments download the release tarball and rebuild. The app itself keeps **no Docker
  access**: it only drops `data/update-request.json`; the updater writes `data/update-applier.json`
  (heartbeat + result) and `data/update.log`.

## 2026.09.150 - 2026-09-20

### Added
- **Wishlist goes in-game**: profession recipes you are missing can be wishlisted (Moi → Mes
  recettes, ☆/⭐ next to each recipe), and the whole wishlist — gear and recipes — exports as a
  compact text block (🎯 Ma wishlist → 📤 Export pour l'addon). Pasted into the add-on, it drives
  an in-game alert: entering a raid or dungeon pops a small window listing the bosses that drop
  something from your wishlist (in-game Encounter Journal lookup), with a toggle to disable it.
- Add-on **1.12.1**: single-window menu (Collecter · Wishlist · Outils) with one shared text
  field — the calendar export appears there as soon as the collection ends (no separate export
  button), and the wishlist is pasted and imported in that same window; per-instance alert,
  `/cohors wishlist` and `/cohors ici` commands.

## 2026.09.149-c3 - 2026-09-20

### Fixed
- **Settings → Administration → Accounts**: each row now uses a stable grid (name left, role and
  actions right, details on a full-width line below). Buttons and the role select no longer land
  in different places depending on the length of an email or character name. The role badge is
  replaced by the role select itself (no duplicated display), and your own row no longer offers
  self-targeted actions that the API refuses.

## 2026.09.149-c2 - 2026-09-20

### Fixed
- **Backup & restore robustness (second review pass)** — a member that cannot be read during
  archive validation now yields a clean 400 instead of a 500; rollback copies are timestamped
  (`wow.sqlite.pre-restore-<timestamp>`, the three most recent kept), so consecutive restores
  no longer overwrite the only way back.

## 2026.09.149-c1 - 2026-09-20

### Fixed
- **Backup & restore hardening (review follow-up)** — decompression bombs are rejected (member
  sizes are summed and capped before any extraction); the previous database is kept as
  `wow.sqlite.pre-restore` (WAL checkpointed first) before being overwritten; schema migrations
  are replayed right after the swap so an older backup works on a newer instance; identity files
  inside an archive are whitelisted (flat name, png/jpg/gif/webp, verified image signature);
  and the manifest is checked (`app == Cohors`, version compared — the preview warns when the
  archive is newer or older than the running instance).

## 2026.09.149 - 2026-09-20

### Added
- **Settings → Administration → Backup & restore**: download a complete backup (database +
  guild identity — what cannot be regenerated) and load it onto a redeployed instance.
  Uploads are checked first (safe archive, manifest, database integrity, non-destructive
  preview with counts) before anything is applied; the configuration is re-applied live.

### Fixed
- Sim worker: cancelled-job ids are also cleaned up when the job list is pruned
  (external review follow-up, minor).

## 2026.09.148 - 2026-09-20

### Changed
- **My recipes page**: recipes are now split into two lists — known and to learn — each with a
  count, so anyone can see at a glance what they are still missing. The lists are **read-only**:
  recipes can no longer be added or removed by hand — the in-game add-on export is the only
  source (the import button stays, with a pointer to the add-on download). The search filters
  both lists; help text updated.
- **My recipes lists are read-only** — recipes can no longer be added or removed by hand: the
  in-game add-on export is the only source; the import button sits above the lists.

### Fixed
- **Sim worker (external review follow-up)**: a simulation cancelled while still queued no longer
  runs later (cancelled ids are checked before execution, and a finished job is never
  overwritten); job directories are purged by age (`SIM_JOBS_KEEP_H`, default 168 h) at startup
  and after every run; a simulator-service interruption now yields a clear user error, and a
  stranded "running" simulation after an app service interruption no longer blocks the queue; the
  app GID is no longer hard-coded in the compose (`APP_GID` drives app + worker); the request
  size limit derives from `SIM_MAX_PROFILE_KB` (clear message instead of a truncated unreadable
  request); `SIM_MAX_PROFILE_KB`/`SIM_MAX_ITERATIONS` are forwarded to the worker.

## 2026.09.147 - 2026-09-20

### Changed
- **Add-on 1.10.0 — UI refresh.** The in-game panel is now compact (500×330, the old one was mostly
  empty space), with a readable two-line intro in a lighter font, a framed output field, and two
  aligned rows of equal buttons with hover tooltips. Every emoji/symbol the game fonts cannot draw
  (they showed as empty squares in game) has been replaced by safe text — the progress window and
  all chat messages follow the same rules.
- **Add-on 1.10.1** — the collected overview wraps its long lines (a multiline EditBox cannot wrap
  in game, so the waiting list was clipped at the right edge) and the panel grows with the content
  (330 → up to ~430 px) so nothing stays hidden at the bottom.
- **Add-on 1.10.2** — the « Ouvrir » (guided profession) button only appears during the add-on's
  recipes export: a calendar collection no longer shows a recipes-only button, and the progress
  window shrinks to fit when it is hidden.
- **Add-on 1.11.0** — the collected overview now scrolls (a game EditBox never clips its text, it
  even drew over the buttons): the panel is a fixed compact size again and the text lives in a
  scroll frame with a scrollbar + mouse wheel. New: a minimap button (Cohors crest) that toggles
  the panel on left-click and can be dragged around the minimap (position remembered).

## 2026.09.146-c1 - 2026-09-20

### Fixed
- **First-time setup page (`/start`)** — the Help tab fell back to the browser-default blue link (the
  page was missing the shared tab styles); the step markers are now a uniform rail (green disc / empty
  ring), and the checklist rows align with the card content.
- Simulator page — the « Itérations : » label was never translated to English.
- Setup checklist — singular « 1 membre » (was « 1 membres »).

## 2026.09.146 - 2026-09-20

### Added
- **First-time setup checklist** (`/start`, administrator) — the eight steps to get a guild running
  (administrator account, guild identity, Battle.net and Warcraft Logs API keys, site identity, SMTP
  and Discord bot as optional steps, first members) with their live status and a direct link into
  each matching Settings section. Admins also get a dashboard card while steps remain.
- **`deploy/` — guild-officer quick start**: a standalone `docker-compose.yml` running the prebuilt
  GHCR images (no git clone, no build) plus a minimal `.env.example` (data dir, admin account, public
  URL — everything else is configured from the app). README section added.

## 2026.09.145-c8 - 2026-09-20

### Fixed
- Recipe import (Prep page): an add-on export with one « profession » entry per expansion tier
  (older exports, up to ~22 entries with every recipe duplicated) was truncated to its first
  10 entries — whole professions (e.g. Cooking: 53 recipes) were silently dropped while the import
  still reported success. Entries are now merged per profession with per-recipe deduplication
  (keeping the most complete material list), the cap is gone, and the page shows the real number
  of imported recipes.
- « Mes recettes » page: a stray `loadStats()` call (a function from « Mes statistiques ») crashed
  right after a successful import and replaced the success message with « loadStats is not
  defined ».
- This release also ships the whole in-game add-on **1.9.x** line from today's iterations
  (c2–c7): recipes export on the current client APIs, guided collection with the « ▶ Ouvrir »
  button, archaeology skip, incremental saves (see the sections below).

## 2026.09.145-c7 - 2026-09-20

### Fixed
- In-game add-on **1.9.2** — recipes are now saved **incrementally**: after every profession read (or
  skipped) and again on `/reload` or logout (`PLAYER_LOGOUT`). Previously the export file was only
  written when the whole run finished, so stopping mid-way (a stuck profession, a reload) lost
  everything already read — the web import then reported no usable recipe even after a large
  session. An empty run can also no longer overwrite an existing export.
- One read pass per profession: `GetAllRecipeIDs` returns the **whole profession** (every expansion
  tier at once — confirmed in a live trace: identical id counts per tier), so switching tiers read
  nothing extra and **duplicated every recipe** (Cuisine: 53 recipes counted 3× = 159). Each recipe
  is now listed once.
- Offline harness: new « logout » scenario (reload mid-export keeps what was read) — 11 scenarios
  in CI.

## 2026.09.145-c6 - 2026-09-20

### Fixed
- In-game add-on **1.9.1** — professions that have no standard trade-skill window (archaeology:
  the dig-site UI, not the crafting UI) no longer block the export: when an open was requested and
  nothing readable appears within 8 seconds, the add-on marks the profession as skipped with a
  clear message (« « Archéologie » ne s'ouvre pas comme un métier standard — ignoré »), moves on,
  and records it in the report. Clicking the « ▶ Ouvrir » button a second time skips a stuck
  profession immediately. If that profession ever opens as a real trade-skill window, it will
  still be read.
- Offline harness: new « unreadable » scenario (client accepts the open but no window appears) —
  10 scenarios in CI.

## 2026.09.145-c5 - 2026-09-20

### Changed
- In-game add-on **1.9.0** — the guided recipes export gains a clickable **« ▶ Ouvrir »** button on
  the progress window: **one click opens the next profession**. This works because `OpenTradeSkill`
  is only accepted by the client from a hardware event — a click *is* one (the add-on cannot open
  windows from its own timers, which is why the bar could sit at « 1/5 » waiting). The progress
  window now states the next action explicitly (« recettes — 1/5 lu(s) · clique « ▶ » (« Minage ») ·
  … »), reminds you every 45 s while waiting, and says when the client refused an open so you can
  open the profession by hand. Opening professions yourself still works exactly as before.

### Fixed
- Waiting state no longer looks frozen at N/5: the label names the next profession, lists the
  remaining ones, and the button updates to the profession it will open.
- Offline harness: new « openbtn » scenario where the client refuses every non-click open — the
  export only completes through the button. 9 scenarios in CI.

## 2026.09.145-c4 - 2026-09-20

### Fixed
- In-game add-on **1.8.1 — critical load fix**: v1.8.0 registered `TRADE_SKILL_UPDATE`, an event
  that no longer exists in the current client. Registering an unknown event raises an error that
  aborts the whole file load, leaving the add-on half-loaded (spamming
  « attempt to call a nil value » every frame). The bogus registration is removed; all event
  registrations now go through a safe wrapper that records refused events (shown in
  `/cohors diag`), and login now warns if the file did not load completely.
- Offline harness is now as strict as the client about event names (unknown name = hard error at
  load) — this class of abort can no longer pass CI. All 8 scenarios rerun.

## 2026.09.145-c3 - 2026-09-20

### Fixed
- In-game add-on **1.8.0** — the recipes export now understands the live client:
  `C_TradeSkillUI.OpenTradeSkill` is **restricted to hardware events** (the client silently refuses
  add-on calls made from timers — which is why every profession came back empty). The add-on no
  longer tries to open profession windows itself: it reads the windows the player opens
  (`TRADE_SKILL_SHOW` plus a periodic check), walks **every expansion tier** of each profession,
  and reports along the way (« ✔ Cuisine : 42 recette(s) », « métier(s) restant(s) : … »).
  Closing a window early ends that profession's remaining tiers cleanly. A best-effort auto-open
  is still attempted from the click/slash command (the client accepts it from hardware input).
- Gathering and dummy recipes are excluded from the export (they are not crafts), and the add-on
  never closes the player's profession window.
- Offline harness: « closemid » scenario (window closed mid-read) and reworked « apifail »
  (client refusing to open) — 8 scenarios now run in CI.

## 2026.09.145-c2 - 2026-09-20

### Fixed
- In-game add-on 1.7.2 — the recipes export reads recipes through the **current client API**:
  `C_TradeSkillUI.GetAllRecipeIDs()` (the client replaced `GetFilteredRecipeIDs` with it; the
  removed function failed silently, hence « 0 recette(s) exportée(s) » even on characters with
  professions). Non-learned recipes are filtered out through `recipeInfo.learned`.
- Every failed recipes API call is now recorded and reported: a chat warning plus a
  `Cohors_DB.rec_diag` report with per-profession/tier counts, data source, unlearned/disabled
  skips and material counts — a silent `pcall` can no longer produce an unexplained empty export.
  Longer waits for the profession window, and a clear in-chat reason when a profession yields
  nothing; the start message now lists the detected professions by name.
- Offline harness: two new scenarios (legacy-client fallback, no recipes API at all) — 7 scenarios
  now run in CI.

## 2026.09.145-c1 - 2026-09-20

### Fixed
- In-game add-on 1.7.1: `/cohors` with no argument no longer starts a calendar collection by
  itself — it only opens the panel. Typing `/cohors` to reach the recipes button could silently
  launch a raid-data collection first, which looked like the recipes export was collecting
  calendar data. Collections are now always explicit (« Collecter » / « 📚 Recettes » buttons or
  `/cohors collect`).
- The two engines are now mutually exclusive: starting the recipes export while a calendar
  collection runs (or the reverse) answers with a clear message instead of running both at once.
- Offline harness: two new regression scenarios (mutual exclusion both ways, `/cohors` starts
  nothing) — 5 scenarios run in CI.

## 2026.09.145 - 2026-09-20

### Security
- **The app no longer sees the Docker socket.** A new tiny `worker` service (stdlib only, its own
  image) is the only component mounting `/var/run/docker.sock`; the app submits restricted jobs
  over a shared Unix socket (mode 0660, group reserved for the app, caller uid verified with
  `SO_PEERCRED`) and now runs **non-root** (`user: ${APP_UID}:10001`), with no Docker CLI shipped
  in its image. This closes the "Docker socket / root" finding of the first external review.
- The worker re-validates **every** job itself (`shared/simvalidate.py`, copied into both images):
  profile size cap, iterations bounds, allowlisted `key=value` options and forbidden SimulationCraft
  directives (`input=`, `output=`, `html=`, `json`/`json2=`, `apikey=`) — now also detected behind
  `profileset_+=` prefixes, which the 2026.09.141 guard could miss.
- Job paths come from worker-generated job ids only: no path from the app ever reaches the
  filesystem. SimC containers run with `--rm` and `sim-<job>` names, are killed explicitly
  (`docker kill`) on timeout, and leftovers from a crashed worker are removed at startup.
- New regression tests: the compose app service must not mount the Docker socket, must run
  non-root, and the app image must not contain the Docker CLI.

### Changed
- README security section rewritten around the worker architecture; `.env.example` gains
  `APP_UID` (uid the app runs as — must own `DATA_DIR`) and the worker tuning variables
  (`SIM_MAX_PROFILE_KB`, `SIM_MAX_ITERATIONS`).

## 2026.09.144 - 2026-09-20

### Added
- In-game add-on 1.7.0 — the recipes export now shows its progress live: a small draggable
  window with a bar and percentage, the current profession and expansion tier, the recipe count
  and elapsed time. It appears even when the panel is closed (e.g. `/cohors recettes`) and fades
  out a few seconds after finishing; the calendar collection drives the same window (months
  scanned, then raids opened) instead of the old cryptic "… recettes phase" status line.
- `tools/addon-harness.lua`: the offline add-on harness now ships with the repository (lua5.1 +
  Blizzard API stubs, `os`/`io` removed like the game client). Scenarios: full recipes export,
  calendar collection, API failures, no professions; it checks the exported JSON, the progress
  bar (monotonic, reaches 100%) and the window closing. Runs in CI.

### Fixed
- Add-on version was drifting: the TOC said 1.6.0 while the Lua constant still said 1.5.1
  (left over from the rename) — both now read 1.7.0, and a repository test keeps them in sync.
- Recipes progress could briefly fall back to 0% when the last expansion tier of a profession
  was read; profession switches now reset the per-tier state cleanly.

## 2026.09.143-c1 - 2026-09-20

### Fixed
- The add-on download link on the Guild page now uses the same button style as the page's other
  actions — it referenced CSS classes that only existed on the Calendar page, so it fell back to
  the browser's default button look.

## 2026.09.143 - 2026-09-20

### Added
- Cohors gets its own identity mark: a new default logo (crimson roundel, gold laurel and « C »,
  drawn in the app's Cinzel typeface) replaces the guild crest as the shipped default — used as
  favicon, PWA icons and header logo when a guild has not uploaded its own logo. Source of truth:
  `app/static/logo.svg`; social-preview art lives in `docs/cohors-social.png`.
- The add-on download now has its own card on the **Guild** page, next to the Discord/TeamSpeak
  links — the in-game add-on does more than the calendar (raid signups *and* professions export),
  so the Guild page is its natural home. The Calendar page keeps the import box and points there.

## 2026.09.142 - 2026-09-20

### Security
- Login rate-limiting can no longer be bypassed with a spoofed `X-Forwarded-For` header: the client
  address is now read from the **last** entry — the one appended by the reverse proxy — instead of
  the first (client-supplied, forgeable) one. Reproduced live before the fix (16 attempts, 16 forged
  values, never throttled) and re-tested after (throttled on the 16th attempt).
- Every response now carries baseline security headers: Content-Security-Policy (external scripts and
  objects blocked, framing limited to the app and the configured voice host, `base-uri` locked),
  `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`. `script-src` still allows inline
  code because the UI is built from per-page scripts — nonce-based tightening is planned together
  with the front-end refactor.
- The HTML escape helper (`esc`) is now one shared module (`app/static/esc.js`) instead of a
  copy-pasted `const` in 23 pages — one place to audit, and a test now asserts that every page
  calling it loads the shared file.

### Added
- API tests (`tests/test_api.py`): health, security headers, failed login, rate-limit enforcement,
  and a regression test proving a spoofed `X-Forwarded-For` cannot dodge the throttle. CI now
  installs the app requirements to run them.

## 2026.09.141 - 2026-09-20

### Security
- SimulationCraft containers are now sandboxed: no network, read-only root filesystem (reports
  come out through the single mounted volume), memory/process caps (`SIM_MEM`, `SIM_PIDS`,
  optional `SIM_CPUS`) and `no-new-privileges`. A malformed profile can no longer reach the
  network or push the host past its caps.
- SimulationCraft honours a few options written inside a profile file (`input=` reads files,
  `output=` writes files — verified against the official image): profiles containing `input=`,
  `output=`, `html=`, `json=`/`json2=` or `apikey=` lines are now rejected up front with a clear
  message. A `/simc` export never contains them.
- Report share-links use longer random ids (80 bits instead of 48) — existing links keep working.

### Added
- Test suite (pytest) and CI (`tests/`, `.github/workflows/tests.yml`): password hashing
  (scrypt — now in `app/security.py`), the profile guard, and repository consistency
  (VERSION/CHANGELOG/i18n/add-on).
- `CONTRIBUTING.md` and GitHub issue templates.
- `tools/refresh-bis.md` + `tools/bis-merge.py`: the (previously internal) procedure and
  script used to refresh the embedded BiS snapshot — `app/data/bis.json` now points there.
- Container image published to GHCR on release tags (`.github/workflows/image.yml`).
- Healthcheck on the app container in `docker-compose.yml` (uses `/api/health`).

### Changed
- README: simulation sandbox and security notes, backups & updates, a « Why not just
  Raidbots + Warcraft Logs + Raid-Helper? » section, CalVer explained, published image.
- `.env.example`: documents the simulation sandbox knobs, a pinned `SIMC_IMAGE` example and the
  `ADMIN_PASSWORD` hygiene (change it in the app, then remove the variable).

## 2026.09.140 - 2026-09-20

### Fixed
- English mode: the "Refresh" buttons (roster, reports) and the role filter "All" now
  translate like the rest of the UI.

### Notes
- First public release: the app is open-sourced under the name **Cohors** — see the
  2026.09.137 entry for the rename details (generic branding, `Cohors` add-on, guild
  identity configured in the app) and the entries below for the pre-release history.

## 2026.09.139 - 2026-09-20

### Fixed
- English mode: several page names in the header stayed French — Characters, Raid reports,
  Compare, Fun achievements, Mythic+ and Voice now translate.

## 2026.09.138 - 2026-09-20

### Changed
- The app presents itself as simply **Cohors**: the sign-in and registration screens no
  longer append "Simulateur" — the app does much more than simulations (roster, raids,
  calendar, crafting, wishlist, suivi...).

## 2026.09.137 - 2026-09-20

### Added
- The app has a name: **Cohors** — guild companion for World of Warcraft. Branding is now
  generic (page titles, PWA manifest, e-mails, Discord embeds, User-Agents); the guild
  identity (name, short name, logo, background) stays configurable in Settings -> Identity.
- Public demo instance at https://cohors.cloudfr.net.
- `GET /api/voice/config` (public): the voice portal host for the Voice page — no longer
  hardcoded in the browser.

### Changed
- WoW add-on renamed to **Cohors**: folder `addon/Cohors`, title "Cohors - Guild calendar",
  SavedVariables `Cohors_DB`, slash command `/cohors` (professions export: `/cohors recettes`),
  download `Cohors-addon.zip`. Reinstall the add-on — the old folder and its saved variables
  are ignored.
- The guild identity (realm, guild slug, Warcraft Logs guild name) has no hardcoded default
  anymore: values come from Settings -> Administration -> Guild (or the server file), and the
  roster/reports pages show a clear message until the guild is configured.
- Discord announcements and invitation e-mails display the guild's configured name instead of
  fixed text.
- Voice portal: gate header configurable via `VOICE_HEADER` (default `X-Cohors-Voice`), voice
  host via `VOICE_PUBLIC_HOST` (served to the UI by the API), portable client zip renamed.
- Session cookie renamed to `cohors_session` and browser storage keys to `cohors_*` — existing
  sessions sign in once again; local UI drafts (simulator input, comparison selection) reset.

## 2026.09.136 - 2026-09-20

### Added
- Administration: guild identity is now configurable (Settings -> Administration -> Guild (realm & WCL)), covering both service sides: Battle.net region, realm (slug), guild slug and default data language, plus Warcraft Logs region and guild name. A "Check" button verifies the guild is found on Battle.net and on Warcraft Logs before/after saving. Values saved here override the server file (.env), so the site can be pointed at another guild without editing files.

### Changed
- Guild identity (realm, region, Warcraft Logs guild name) is now read from the administration when set, falling back to the server file otherwise; changing it immediately refreshes the cached data.

### Fixed
- English mode: help-page list items declared as HTML blocks in the i18n dictionary (API keys, sync jobs, e-mail/SMTP bullets) are now actually translated — whole-item blocks are compared against the rendered HTML instead of single text nodes.

## 2026.09.135 - 2026-09-19

### Added
- Administration: SMTP is now configurable (Settings -> Administration -> E-mail (SMTP)): server, port, security (STARTTLS/SSL/none), username, password, sender, HELO. Connection checked on save, test e-mail button.

### Changed
- Invitation e-mails now use the guild identity (name, short name, site URL) instead of hardcoded text.

## 2026.09.134 - 2026-09-19

### Fixed
- Sync jobs: job status lines are fully translated in English mode.

## 2026.09.133 - 2026-09-19

### Fixed
- Sync jobs: the "task enabled" checkbox reads and saves its state correctly.

## 2026.09.132 - 2026-09-19

### Added
- Administration: sync jobs are now configurable (Settings -> Administration -> Sync jobs): snapshot cadence and re-snapshot delays, characters per run, history retention, professions refresh, Discord bot interval. Shows the last run time, errors, and a "Run now" button for the snapshot pass.

## 2026.09.131 - 2026-09-19

### Fixed
- API keys: the Warcraft Logs quota test message is fully translated in English mode.

## 2026.09.130 - 2026-09-19

### Fixed
- API keys (administration): English wording for the status badge and the connection test messages.

## 2026.09.129 - 2026-09-19

### Added
- Administration: API keys (Battle.net, Warcraft Logs) can now be set from Settings → Administration → API keys, tested on save, and override the server environment values (.env) without a redeploy.

## 2026.09.128 - 2026-09-19

### Added
- Gear advice (BiS mode): BiS lists now cover all 40 specializations (every class, hero specs included), each snapshot dated and sourced from the Wowhead guides. Every item id verified against the Blizzard API (469 entries, slot/type check, 0 anomalies).

## 2026.09.127 - 2026-09-19

### Fixed
- Gear advice: item names and slot labels now follow the active language (browser or saved preference) instead of the saved preference only.

## 2026.09.126 - 2026-09-19

### Fixed
- English mode: slot labels (Head, Neck, Waist, Ring 1…) are now translated everywhere, including gear advice tables.

## 2026.09.125 - 2026-09-19

### Added
- Gear advice (BiS mode): bundled BiS lists for 9 more specializations (all seven healer specs, Elemental and Enhancement Shaman, Arcane Mage) — every item id verified against the Blizzard API (slot/type check, 144 entries).

## 2026.09.124 - 2026-09-19

### Fixed
- Gear advice (BiS mode): remaining French fragments translated in English mode.

## 2026.09.123 - 2026-09-19

### Added
- Gear advice: BiS mode — the guide's best-in-slot list per spec (bundled dated snapshot in app/data/bis.json, Wowhead), slot by slot with source, max item level and ownership status (equipped / in bags / missing), compared against what you wear.

## 2026.09.122 - 2026-09-19

### Added
- Gear advice: new mode "all items at max upgrade rank" (each item modelled at the highest version published by Wowhead, cached in item_max_ilvl), a "Mode" selector, a note that the selected build's talents are applied, and reference links (Wowhead, Icy Veins, Archon).

## 2026.09.121 - 2026-09-19

### Added
- Gear advice: healing stat priorities are now per content (Raid / Mythic+ / Delves) and cover all healing specs (Shaman, Druid, Paladin, Holy & Discipline Priest, Mistweaver, Preservation Evoker), each with its Wowhead source and a short note; Delves use the Mythic+ order (no delve-specific priority is published) — the page states this. Sims show their settings per content (Delves: short 90 s solo fight, no raid buffs).

## 2026.09.120 - 2026-09-19

### Fixed
- English wording on the Gear advice page for counters split by markup (e.g. "15 item(s) equipped").

## 2026.09.119 - 2026-09-19

### Added
- New "Gear advice" page (Simulation menu): pick a /simc export, a saved build and a content (Mythic+, Raid, Delves) and see which items you already own you should wear. Healing specs are ranked by item level then stat priority (sourced guide — SimulationCraft cannot sim healers); DPS specs get real per-item simulations. Items your character cannot wear are filtered out automatically.

## 2026.09.118 - 2026-09-19

### Fixed
- Upcoming raids: player names in the "no answer yet" line now render with their class colour instead of showing raw span markup.

## 2026.09.117 - 2026-09-19

### Changed
- Characters page: the "Available to play" section is now titled "Seen recently" (FR: « Vu dernièrement »), help text updated.

## 2026.09.116 - 2026-09-19

### Fixed
- Infinite refresh loop for officers/admins: pages tried to reveal a nav entry (#admin-link) that no longer exists and bounced to /login on any init error. The stale calls are removed and pages now redirect to /login only on a real auth error (401).

## 2026.09.115 - 2026-09-19

### Changed
- After logging in (or registering), the app now lands on the Dashboard instead of the Simulator page; opening /login while already signed in also redirects to the Dashboard. Custom ?next= destinations keep working.

## 2026.09.114 - 2026-09-19

### Fixed
- Settings: in-page hash links (e.g. /settings#identite) now open the matching section too (hashchange listener).

## 2026.09.113 - 2026-09-19

### Changed
- Settings now use a left-hand menu (Profil, Vocal, Mot de passe, then Administration for staff: Invitations, Accounts, Discord bot, Identity) instead of stacked cards and top tabs; deep links like /settings#identite open the matching section. Help unchanged.

## 2026.09.112 - 2026-09-19

### Changed
- The administration area (invitations, accounts, Discord bot, guild identity) now lives inside ⚙️ Settings for officers and admins; the separate "Administration" entry and page are gone (the /admin URL redirects to /settings). Help updated.

## 2026.09.111 - 2026-09-19

### Added
- Guild identity (white-labeling): admins can change the logo, the guild name (full + short) and the background (color and/or image) from Administration → 🎨 Identity. The logo (favicon, header, mobile drawer, PWA manifest) and the names apply everywhere, including the login page. Help updated.

## 2026.09.110 - 2026-09-19

### Changed
- Dashboard is now reached by clicking the logo (top left, and the crest in the mobile drawer) instead of a menu entry; the "🏠 Tableau de bord" entry was removed from the menu. Help updated.

## 2026.09.109 - 2026-09-19

### Added
- Wishlist: priority pieces (⭐) — mark an item as priority from the wishlist or straight from a Top Stuff result (⭐ button next to 🎯); items that come out as the best upgrade per slot in a Top Stuff sim are flagged "⭐ BIS for <character>" automatically, priority pieces sort first, and the raid calendar flags them ⭐ in the wanted-loot lines. Help updated.

## 2026.09.108 - 2026-09-19

### Added
- Calendar: each raid date lists the guild wishlist pieces that drop from its targeted bosses/raids (🎁, with who wants them, class colours). Help updated.

## 2026.09.107 - 2026-09-19

### Added
- Wishlist: personal craft check — if you have the profession, the page tells you whether you can craft the piece (declared recipe) or that you are missing the recipe; game recipes are now also matched by item name (Blizzard omits crafted-item ids for many recipes). Help updated.

## 2026.09.106 - 2026-09-19

### Added
- Wishlist: crafted items now also list who in the guild has the profession (from the characters' professions, top by skill) and who declared the recipe (or that nobody did yet); declared materials are used when the game catalogue has no recipe. Help updated.

## 2026.09.105 - 2026-09-19

### Added
- Calendar: player names now use the in-game class colours (tank/heal/dps lists, unavailability lines and the officer player panel), from the character snapshots (localized FR/EN). Help updated.

## 2026.09.104 - 2026-09-19

### Added
- Wishlist: each wanted piece now shows how to get it (raid instance + bosses, or dungeon/MM+ from the in-game journal loot tables, synced to `item_loot`) and, when it is crafted, its materials plus who in the guild can craft it (game recipes + declared crafters). Help updated.

## 2026.09.103 - 2026-09-19

### Added
- Calendar "Upcoming raids", officer editor ✏️: set each attendee's role (🛡️ tank / 💚 heal / ⚔️ dps — shown with the names and counted in the badge) and force answers (✅ force attending / ❌ force not attending / ↺ back to the in-game answer), for the players who never reply in-game. Forced members are skipped by the Discord reminder. Stored per event (same gcal_meta row).

## 2026.09.102 - 2026-09-19

### Changed
- Raid preparation: the "🎯 Objective" card is gone (title/date/raid-boss chips removed; the ♻️ Reset button moved next to the recipe tooling).
- Calendar "Upcoming raids": officers can now set, for each in-game date, the targeted raid(s), the bosses, and the starting raid 🚩 (✏️ editor per event, stored per calendar event id; visible to all members).

## 2026.09.101 - 2026-09-19

### Changed
- Calendar page: now keeps only the in-game calendar card, renamed "🗓️ Upcoming raids" (raid creation/invites happen in-game only — the in-app create/signup cards are gone). Player unavailabilities moved here: each upcoming raid flags invitees who declared an unavailability, plus a 14-day list of declared periods (⚠️ accepted but unavailable).
- Raid preparation: the 🚫 unavailability card is gone (now on the calendar page).

## 2026.09.100 - 2026-09-19

### Changed
- Menu: new "⚔️ Raid/MM+" section right after Guild, gathering raid reports, calendar, raid preparation and Mythic+ (moved out of the Guild section).

## 2026.09.099 - 2026-09-19

### Removed
- Raid preparation: the officer "⚙️ House recipes & catalogue" section is gone — the recipe search field (jump to any of the ~1000 in-game recipes, guild-filter and materials preview) covers browsing, and guild imports live in 🙋 Moi → 📖 Mes recettes. House recipes already saved keep working (resolution priority unchanged); the ⚠️ hint now points to the addon export path.

## 2026.09.098 - 2026-09-19

### Added
- Raid preparation: a "Only recipes known by guild players" checkbox next to the recipe search field, filtering the list down to recipes some guild member can craft (declared in 🙋 Moi → 📖 Mes recettes). The recipe preview and ⚠️ marker now use the effective materials (first non-empty source, same rule as the server) and list all guild crafters.

## 2026.09.097 - 2026-09-19

### Changed
- Raid preparation: recipe sync is now fully automatic (at startup, then at most once a day — was every 6 days) and the "🔄 Sync" button is gone; the in-game recipe count and last sync time stay visible ("1001 recettes du jeu · maj il y a 3 h"). The artisan export import button was removed from this page too: exports are imported in 🙋 Moi → 📖 Mes recettes.

## 2026.09.095 - 2026-09-19

### Changed
- Raid preparation: the recipe picker is now a search field — type to filter among house recipes, the in-game catalogue and crafter exports (accent-insensitive, prefix matches first, keyboard navigation, ⚠️ on recipes without known materials), instead of scrolling a long dropdown list.

## 2026.09.094 - 2026-09-19

### Fixed
- Raid preparation materials: recipes whose materials are missing from Blizzard's static API (164 in-game recipes, mostly recent Midnight content: leatherworking, engineering, inscription, alchemy…) no longer silently produce an empty materials list. When several sources describe the same item, the first non-empty one wins (house recipe > in-game catalogue > crafter exports) — previously an empty in-game entry could override a crafter export that had the materials.
- Such recipes are now flagged ⚠️ in the recipe dropdown and listed as "sans compos connues" under the plan, with a hint to add a house recipe (its materials then take precedence).

## 2026.09.093 - 2026-09-19

### Changed
- Raid preparation simplified: the three cards (to craft / materials / recipes) are now a single flow. Officers pick recipes from a dropdown (grouped: house recipes, in-game catalogue, guild crafters — with materials preview), click "＋ Add", set the quantity (also editable inline afterwards). Materials now resolve from the in-game catalogue (FR/EN) and guild imports, not only from manually registered recipes. The old recipes card is folded into a collapsed "house recipes & catalogue" section for officers.
- New guild bank stock per material (officers): enter what is already in the bank 🏦; the materials list shows needed / bank / contributions / remaining ("reste"), with the progress bar counting bank + contributions.

## 2026.09.092 - 2026-09-19

### Changed
- Raid preparation: the objective date is now set directly with a date & time picker — the "calendar raid" dropdown was redundant now that raids and bosses are picked from the journal (v091). The unavailability block still finds the matching in-game calendar event: exact timestamp first, otherwise by day (Paris).

## 2026.09.091 - 2026-09-19

### Added
- Raid preparation: the objective can now specify the raid(s) and boss(es) targeted for the evening — pickers built from the in-game journal (Blizzard API, localized, current season: 7 raids and their bosses). Stored on the plan (`prep_plan.raids` / `prep_plan.bosses`), shown under the objective for everyone, cleared by the plan reset. Handy below the objective: the unavailability block uses the same evening date.

## 2026.09.090 - 2026-09-19

### Added
- 🙋 Me → new "🚫 My time off" page (`/mesindispos`): declare unavailability periods (dates + optional note). API: `GET/POST /api/me/unavail`, `DELETE /api/me/unavail/{id}`.
- Raid preparation (`/prep`): new "🚫 Unavailability" block under the objective — lists members unavailable on that raid's date, cross-checked with their in-game calendar answers (✅ accepted / ❓ maybe / ❌ declined / ⏳ no answer); contradictions (⚠️ "unavailable but accepted the raid") are highlighted. Members are matched through their linked characters.

## 2026.09.089 - 2026-09-19

### Changed
- Characters page: the "🪪 Your characters" info card is removed — the roster card keeps a discreet status line for the inline link button; character management lives in the 🙋 Me section (`/mespersos`).

## 2026.09.088 - 2026-09-19

### Changed
- The "🙋 Me" section is split into dedicated pages (one topic per page) instead of a single hub: `/mespersos` (characters), `/mesrecettes` (recipes), `/messtats` (statistics), `/alertes` (Mythic+ alerts + notifications); `/moi` now redirects to `/mespersos`. The Crafting and Characters pages point to the matching page, and the unread-notification badge also marks the 🔔 Alerts menu entry.

## 2026.09.087 - 2026-09-19

### Added
- New "🙋 Me" menu section and page (`/moi`): everything personal in one place — your linked characters (linking, ⭐ main), your known recipes, your statistics (item level, raid attendance, declared recipes, last login per character) and your Mythic+ alerts. 🎯 My wishlist moved into this section.
- Mythic+ key alerts: pick a dungeon (or any) and a minimum level; when someone announces a matching key on the ⚔️ Mythic+ page, you get an in-app notification (page 🙋 Me, with an unread badge in the menu). Dungeon names match across FR/EN (canonical English key). Alerts API: `GET/POST /api/me/alerts`, `DELETE /api/me/alerts/{id}`; notifications: `GET /api/me/notifs`, `POST /api/me/notifs/read`; hub data: `GET /api/me/overview`.

### Changed
- The "Known recipes" editor moved from the Crafting page to the 🙋 Me page (Crafting keeps a pointer); the character-linking field moved from the Characters page to the 🙋 Me page (roster keeps its inline quick-link button).
- Help page: new "🙋 Me" section; Characters/Crafting bullets updated to the new locations.

### Removed
- Dashboard: the "Weekly reset" countdown card (little value) — the roster/report counters it contained moved to the "Guild movements" card.

## 2026.09.086 - 2026-09-19

### Added
- Crafting: players can now declare the recipes their characters know, themselves — from the Crafting page, new "My known recipes" card. Two ways: tick recipes from the in-game catalog fetched from the Blizzard API (per character and trade, with materials shown), or import their own addon export (`/lotp recettes`). Declarations feed "Who can craft what" and the raid prep materials. Members can only declare for their own linked characters (officers keep the ability to import for anyone); API: `GET/POST /api/my/recipes`, self-service addon import on `POST /api/prep/import-recipes`.

### Changed
- Characters page: the linking field now suggests guild roster names as you type (substring match — type "sala" to find Arssalag); click a suggestion to fill it.
- Help page: Crafting and Raid-prep sections document the new self-service declarations (addon import and catalog ticking); the First-steps bullet now states the chosen language applies to game data too (fetched as-is from Blizzard).

## 2026.09.085 - 2026-09-19

### Added
- Localized game data: Blizzard API data is now fetched in the account's language — "en" accounts get the English data (en_US) straight from the API, everyone else French (fr_FR). Live pages follow the account language (character sheet, equipment, roster summaries, comparator, items / Top Stuff, wishlist, professions, M+ dungeons, game recipe catalog), and the daily snapshots now store class/spec/item/slot names in FR **and** EN so the history views (evolution, gear comparison, attendance, progression, availability) are readable in both languages. Warcraft Logs data was already English (no locale on their side); user-entered content (raids, prep plan, MM+ posts, guild info) stays as typed.
- Class colors on character views now use the API class key (`class_key`), working with English and French data alike.

### Changed
- Professions and the game recipe catalog now carry both FR and EN names (`name_en`, `item_en`, `mats_en`, `tier_en`); stored FR fields are pinned to `fr_FR` explicitly.
- One-shot migration (`meta.loc_en_profs_v1` / `loc_en_recipes_v1`) forces a re-fetch of already-stored professions and recipes so English names appear without waiting for the weekly refresh.
- Prep catalog expansion chips handle both "Cuisine de Midnight" (FR) and "Midnight Cooking" (EN).

### Fixed
- Gear comparison (snapdiff) slot labels now use the English slot name when the stored snapshot has one.

## 2026.09.084 - 2026-09-19

### Added
- Help page brought up to date with everything shipped since v052: new sections « ⭐ Mains & alts », « 🔨 Artisanat », « 🧪 Préparation de raid », « ⚔️ MM+ » and « 🧩 The in-game addon » (guild calendar + recipe exports), plus new notes in the existing sections (character-sheet selector, Evolution curve / gear comparison / weak slots, « Dispo pour jouer », attendance, progression, dashboard « Prochain raid » tile, in-game calendar import + « Relancer », character alerts and weekly recap, mobile install tip).

### Changed
- i18n: 32 new EN entries (all the new help content; `MM+` now reads « Mythic+ » in English), and the dead dictionary key containing inline `<b>` tags was replaced by the real DOM fragments so the wishlist bullet now translates.

### Fixed
- Help page: « Succès fun » bullets and the wishlist note were not translated to English.

## 2026.09.083 - 2026-09-19

### Added
- New "MM+" page (guild menu): members post their Mythic+ availability over the next 2 weeks — roles (tank/heal/dps), day slots with hour ranges, and the keys they hold (character + dungeon + level, several characters allowed). The board shows who is available on each day, and a key list summarizes every announced key. The season's dungeon list is fetched automatically (Raider.IO + Blizzard journal API, FR names). API: `GET/POST /api/mplus`, table `mplus_posts`.

## 2026.09.082 - 2026-09-19

### Added
- Raid prep / recipe catalog sources: a built-in game recipe base (Blizzard Game Data API — `/data/wow/profession/*` + `/data/wow/recipe/*`) covering the last 2 expansion tiers (Midnight + Khaz Algar) of Cooking, Alchemy, Inscription, Blacksmithing, Leatherworking and Engineering (~1000 recipes, background sync at startup, weekly refresh, manual « Sync » button for officers). The prep catalog now has a source filter: « Game · last 2 expansions » (default, works without any player export — each recipe shows its materials and, when known, which guild crafters can craft it) or « Guild crafters » (imported exports only).

## 2026.09.081 - 2026-09-19

### Added
- Known recipes: expansion filter. The addon (v1.5.1, `/lotp recettes`) now walks every expansion tier of each profession (`GetChildProfessionInfos`, newest first, `SetProfessionChildSkillLineID`) and tags every recipe with its expansion and tier rank. The site stores the expansion per recipe and the prep catalog gains a filter (default: last 2 expansions, option: all) with expansion badges, plus a clearer split between the known-recipe catalog and your prep recipes.

## 2026.09.080 - 2026-09-18

### Added
- Raid prep / known recipes: crafters export their professions from the game with the LOTP addon (v1.5.0, `/lotp recettes` — reads the profession UI like the game does, writes every known recipe with its materials into SavedVariables); officers import the file on the prep page (`POST /api/prep/import-recipes`, raw JSON or SavedVariables) — the site keeps a catalog of the guild's known recipes (item, materials, who can craft it) and the recipe picker searches it and pre-fills the materials.

## 2026.09.079 - 2026-09-18

### Added
- New "Raid prep" page (`/prep`, guild menu): officers pick what the guild crafts for the upcoming raid (items chosen from the recipes catalog), the page aggregates the required materials (items x quantities x recipes), and every member can claim how much of each material they bring (progress per material, list of contributors). Officers manage the recipes (crafted item -> materials) and can reset the plan. API: `GET /api/prep`, `POST /api/prep/plan|recipes|claim|reset`, `DELETE /api/prep/recipes/{id}`.

## 2026.09.078 - 2026-09-18

### Added
- Dashboard: new "Next raid" tile — shows the next upcoming guild raid from the in-game calendar import (date, attendance counters, import freshness); `/api/dashboard` now returns a `next_raid` object (raid-type events preferred over world events).

## 2026.09.077 - 2026-09-18

### Fixed
- Calendar import: the site now accepts the WoW client's hexadecimal event ids (64-bit world events, e.g. `0x1F45...`) — they are quoted before JSON parsing and converted to integers on import; the import is also tolerant of an export string pasted together with other text, error messages now show what was received, and the Discord reminder endpoint handles all id forms.
- Addon 1.4.6: exports always emit valid JSON (non-decimal ids are emitted as strings).

## 2026.09.076 - 2026-09-18

### Fixed
- Addon 1.4.5: root cause found — the WoW client's Lua sandbox has no `os` library; the addon used `os.date`/`os.time`, so every slash command and collection crashed at the first date call (invisible: BugGrabber was swallowing the errors). All date handling now uses the client's native `date()` plus a pure-Lua civil-to-epoch conversion. The offline test harness now removes `os` to simulate the sandbox, so this class of bug can no longer slip through.

## 2026.09.075 - 2026-09-18

### Fixed
- Addon 1.4.4: bisect fix — the only code executed during loading that was new versus the working 1.4.0 (a backup timer and per-frame counters) has been removed; nothing runs at load anymore beyond what 1.4.0 already did (lazy panel, click-driven steps and version display are all kept, none executed at load); a startup handshake message now proves whether the file executes to its end on the client.

## 2026.09.074 - 2026-09-18

### Fixed
- Addon 1.4.3: the panel is now built on demand (never during loading) — a failing UI can no longer break the addon: `/lotp collect`, `export`, `diag` and `reset` keep working without a window, a frame-name collision (leftover duplicate) automatically falls back to an unnamed frame instead of crashing the load, the load line and `/lotp` show the addon version + folder + TOC version, and any panel error is saved in the report.

## 2026.09.073 - 2026-09-18

### Fixed
- Addon 1.4.2: the version is now visible everywhere (window title, status line, `/lotp` message) and each load records `loaded_ver` / `loaded_at` / `loaded_dossier` into SavedVariables — so a simple reload + file check proves exactly which version the game actually executes; every click of "Collecter" now advances the collection one step synchronously (works even if the game blocks timers and frame updates), and `/reload` after any collection leaves a report with heartbeat counters.

## 2026.09.072 - 2026-09-18

### Fixed
- Addon 1.4.1: every click and slash command is now failure-proof and gives visible feedback (errors shown in chat, click logged in the report); second collection driver as a fallback (frame update + backup timer, whichever runs drives the collection); clicking "Collecter" during a collection advances it manually one step; heartbeat counters saved in the report (proof of which mechanisms actually run on the client).

## 2026.09.071 - 2026-09-18

### Fixed
- Addon 1.4.0: collection engine rebuilt to run frame-by-frame from OnUpdate instead of timer chains (a lost timer froze the collection forever, leaving "collecte déjà en cours…" even after a reload). Hard 90-second cap, per-step chat progress ("mois +0 : N événement(s)", "ouverture 1/2…"), live status line in the panel, new « Réinitialiser » button and `/lotp reset` command; duplicate LOTP addon folders are detected and reported (chat warning + report); the startup line now shows the folder the addon was loaded from.

## 2026.09.070 - 2026-09-18

### Fixed
- Addon 1.3.2: hardened calendar collection — every step is error-guarded (errors are surfaced in chat, saved to the report, and end the collection cleanly instead of leaving it stuck), a 75-second watchdog aborts a stuck collection, a blocked collection older than 60 seconds can be relaunched, and a progressive trace is saved (`LOTP_DB.trace`) showing exactly which step stopped. Fixes the permanent "collecte déjà en cours…" lock.

## 2026.09.069 - 2026-09-18

### Fixed
- Addon 1.3.1: `/lotp` always starts a fresh collection (it previously skipped when the last export was under an hour old — that is why no new collection ran after the update); the diagnostic report is now written automatically into SavedVariables on every collection (start marker + full report + result), so any LOTP.lua file sent back contains the debug info.

## 2026.09.068 - 2026-09-18

### Fixed
- Addon 1.3.0: calendar collection now uses Blizzard's own UI method — set the displayed month (`SetAbsMonth`/`SetMonth`), then read day events (`GetNumDayEvents`/`GetDayEvent`) and open each event with the correct `OpenEvent(0, day, index)`; the addon opens the calendar frame while collecting and restores the previous view afterwards.
- Addon 1.3.0: `/lotp diag` now writes the report into SavedVariables (send the LOTP.lua file instead of screenshots).

## 2026.09.067 - 2026-09-18

### Fixed
- Addon 1.2.0: guild calendar reading reworked — primary source is now `C_Calendar.GetClubCalendarEvents` (guild club events over the next 21 days), with the guild invitation list as fallback; events are now opened with the correct `OpenEvent(offsetMonths, monthDay, index)` signature (the previous call passed the event ID, which fails silently, so answers could never be read); richer `/lotp diag` (guild club id, both sources, displayed month).

## 2026.09.066 - 2026-09-18

### Fixed
- Addon 1.1.0: the calendar collection no longer gives up after 1.5 s when the server's answer is slow — it retries for up to ~30 s (this caused "0 raids" reports). Events are kept even when the date can't be parsed, invites get a retry, and a new `/lotp diag` command dumps what the client actually sees (raw fields) for troubleshooting.

## 2026.09.065 - 2026-09-18

### Fixed
- Addon: TOC interface corrected from `120105` (PTR) to `120100` (live 12.1.0) — the addon appeared as "incompatible" in the in-game addon list and `/lotp` was unavailable.
- Addon: prints the client's interface version in the login message (debug aid); safer `GetBuildInfo` handling.

## 2026.09.064 - 2026-09-18

### Added
- In-game calendar bridge: World of Warcraft addon "LOTP" (download from the Calendar page) that collects guild calendar events (raids, invites, answers) in game and exports them as a string or SavedVariables file.
- Calendar page: "In-game calendar" card — import from officers (file or pasted string), per-event answer summary (available / tentative / declined / **no answer yet**), and a "Remind" button posting the non-responders to Discord.
- APIs: `GET /api/addon` (zip), `GET /api/gcal`, `POST /api/gcal/import` (officers), `POST /api/gcal/relance/{event_id}` (officers).

## 2026.09.063 - 2026-09-18

### Added
- Character page: interactive iLvl curve — hovering a point on the Évolution chart shows a tooltip (date, item level, change vs previous snapshot) and highlights the point.
- Character page: weak gear slots — slots at least 5 iLvl below the character's average are highlighted (amber marker + "upgrade first" line under the equipment).

## 2026.09.062 - 2026-09-18

### Added
- Discord bot: milestone alerts for linked characters (iLvl milestone every 5 levels, new mounts / pets) — toggle "Paliers des personnages liés" in the admin bot card.
- Discord bot: weekly recap (Mondays from 9:00, Paris time) — top iLvl progressions of the week, raid activity, guild movements; admin button "Tester le récap" (POST /api/admin/bot/recap).
- Admin bot config: `notify_chars` / `notify_weekly` toggles (columns migrated automatically).

## 2026.09.061 - 2026-09-18

### Added
- Characters page: "Dispo pour jouer" card — max-level members seen within 24 h / 48 h / 7 days, grouped by role (tanks / healers / DPS) with spec, item level and last seen (links to profiles). API: `GET /api/avail`.
- Snapshots now record `last_login` (used by the finder); past rows are enriched on next capture.

## 2026.09.060 - 2026-09-18

### Added
- "Artisanat" page (/craft): who can craft what in the guild — professions of every roster character grouped by trade (skill of the latest tier), search by profession or character, links to profiles. Professions are refreshed weekly alongside the daily snapshots (table `char_professions`). API: `GET /api/craft`.
- Nav: new "🔨 Artisanat" entry in the Guilde menu.

## 2026.09.059 - 2026-09-18

### Added
- Raids page: "Assiduité" card — real attendance per player over the last 30 days from Warcraft Logs (nights attended, percentage, last raid), plus evening chips that open the matching report. API: `GET /api/attendance`.

## 2026.09.058 - 2026-09-18

### Added
- Classements page: new "Progression" card — gains over 7 / 30 days per character (iLvl, achievements, mounts, pets) from the daily snapshots, plus a guild average-iLvl curve (constant population). API: `GET /api/progression?days=7|30`.

## 2026.09.057 - 2026-09-18

### Changed
- Daily snapshots and the Warcraft Logs backfill now cover the entire guild roster (all members), not only linked characters. Linked characters are refreshed more often (6 h vs 20 h); roster sweep is capped per pass.
- Roster page: every character row now links to its profile page (/char).

### Added
- `GET /api/char/{realm}/{name}/history|snapdiff` now serves any guild member.

## 2026.09.056 - 2026-09-18

### Added
- Character snapshots backfilled from Warcraft Logs raid nights (last 30 days): gear per combat comes from CombatantInfo events; only days without a Blizzard snapshot are filled. Runs once automatically at startup; re-run via `POST /api/admin/snap-backfill`. Backfilled days are marked with ° in the Evolution table.

## 2026.09.055 - 2026-09-18

### Changed
- Character page "Evolution": the date comparison now shows the full gear side by side (slot, item at date A, item at date B, iLvl delta), with changed rows highlighted — replaces the changed-items-only list.

## 2026.09.054 - 2026-09-18

### Added
- Daily character snapshots (linked characters): gear, level, ilvl, achievements, mounts/pets and M+ rating.
- Character page: "📈 Evolution" section — day-by-day table with deltas, iLvl sparkline and any-to-any date comparison including gear changes. History kept for a rolling 30 days (Blizzard API ToU 30-day retention rule).

### Changed
- Restored the original dark texture background (bg-texture.png); the stone-wall wallpaper is no longer used.

## 2026.09.053 - 2026-09-18

### Added
- Character profile page (`/char/<realm>/<name>`): full sheet (level, ilvl, achievements, mounts/pets, M+ rating, equipped gear) with a switcher to jump between the linked characters of the same account.
- "Mains & alts": clicking an account frame opens its main's profile; clicking a character chip opens that character's profile.

### Changed
- i18n dictionary extended (new strings; "Niveau max (90) uniquement" translated).

## 2026.09.052 - 2026-09-17
- New page "⭐ Mains & alts" (Guild menu): all linked characters grouped per account under their main, with search.

## 2026.09.051 - 2026-09-17
- Cache: static assets (js/css) now served with Cache-Control no-cache + versioned URLs in pages (?v=) so phones/PWA always pick up new versions; service worker cache bumped.

## 2026.09.050 - 2026-09-17
- Mobile drawer polish: brighter section labels, darker scrim, safe-area bottom padding.

## 2026.09.049 - 2026-09-17
- Mobile menu redesign: hamburger button opens a full side drawer (all sections visible, grouped, app-like) instead of the horizontally scrolling pill row; desktop unchanged.

## 2026.09.048 - 2026-09-17
- Mobile: right-edge fade on the scrollable nav (scroll affordance).

## 2026.09.047 - 2026-09-17
- Mobile polish: more compact nav pills, full-width form controls in cards, consistent list action alignment.

## 2026.09.046 - 2026-09-17
- Mobile: global responsive layer (nav as one scrollable row, full-width form fields, scrollable compact tables, touch-friendly buttons, darker background veil, no fixed backgrounds on iOS).
- PWA hygiene: service worker cache bumped + background asset pre-cached, viewport-fit=cover on all pages.

## 2026.09.045 - 2026-09-17
- Invitations: a used code is now deleted (no more "Used" rows cluttering the list); consumed codes are purged.

## 2026.09.044 - 2026-09-17
- Theme: new WoW-style background (dark fortress stone, AI-generated locally) applied to logged-in pages only; login/register stay plain.

## 2026.09.043 - 2026-09-17
- Music player: play now verifies the track actually starts (deleted file => clear message instead of silent nothing).
- Music player: status badge shows Paused / Stopped states (feedback on pause/stop clicks).

## 2026.09.042 - 2026-09-17
- Music: deleting a track now also removes the local mp3 file (no leftover on disk).

## 2026.09.041 - 2026-09-17
- Music: the Stop button no longer doubles as "end of track" for the auto-advance engine (SinusBot freezes the position on stop, which made the v037 engine restart the track - especially with loop mode on).
- Music: watcher diagnostics - /api/music/watch (ticks, last event, last error) + log line on each detected track end.

## 2026.09.040 - 2026-09-17
- Sim engine: safety net for SimC segfaults - items known to crash the engine (Réceptacle rituel de l'Entortillâme, id 270162) are auto-stripped and the sim is retried with a visible warning.
- Clearer failure hint when the engine segfaults.

## 2026.09.039 - 2026-09-17
- Dashboard: TeamSpeak users grouped by channel (one line per channel, live).

## 2026.09.038 - 2026-09-17
- Nav: Music page moved into the Voice menu (voice panel + Music).
- Dashboard: live TeamSpeak user count (music bot excluded).

## 2026.09.037 - 2026-09-17
- Music: shuffle mode (random playback of the library) and loop mode (repeat the current track) - toggles on the Music page.
- Auto-chaining engine runs app-side (background watcher) while modes are on.

## 2026.09.036 - 2026-09-17
- Music: rename the bot and change its channel from the page (officers/admins) - the bot restarts itself (~10 s).
- Bot renamed "DJ Fosse Septique" and moved to "La taverne".

## [2026.09.035] — 2026-09-17

### Added

- 🎵 **Music bot**: SinusBot (Docker) connected to the guild TeamSpeak server
  (client « 🎵 Musique LOTP », server password — no TS restart needed).
- **Music page** (`/music`, officers & admins only): player controls
  (play / pause / stop / volume), music library, add-by-URL and mp3 upload
  (files stored in `data/music/`, served to the bot over the internal network).
  Backend proxies the SinusBot HTTP API server-side.

## [2026.09.034] — 2026-09-17

### Added

- Voice auto-join: opening the 🎧 voice panel now connects to the guild server
  automatically (nickname pre-filled + the client's join button clicked by the
  injected helper script — `#autojoin=1` fragment set by the shell only).
  No more manual « Enter voice space » click; the browser may still ask for
  microphone permission the first time.

## [2026.09.033] — 2026-09-17

### Fixed

- Voice access now self-repairs old/host-only session cookies: the gate sends
  visitors to `GET /api/voice/handoff`, which re-issues the session cookie with
  the site's parent cookie domain, and forwards straight to the client — no login detour
  (and no stray landing on the simulator page).
- Service worker: static assets are now network-first (cache only as offline
  fallback) and the cache name is versioned, so updated JS/CSS can no longer be
  served stale after a deploy.
- HTML pages are served with `Cache-Control: no-cache, must-revalidate`.
- Login page accepts relative `?next=` targets (same-origin paths only).

### Fixed (post-deploy follow-up)

- Login page script repaired: a stray escape sequence from the v033 edit had
  broken the inline script, leaving the « Se connecter » button inert.

## [2026.09.032] — 2026-09-17

### Added

- 🎧 **Persistent voice panel**: the Voice page is now a shell — the TeamSpeak
  web client sits in a left panel while the app keeps working on the right, and
  navigating never reloads the voice client. The 🎧 « Vocal » menu item
  toggles the panel; a floating 🎧 button reopens it when hidden.
- Settings: « 🎧 Vocal (TeamSpeak) » — voice nickname, defaulting to the
  linked main character's name. The app pre-fills it in the web client
  (`#nickname=` fragment + a small injected script → `webspeak:nickname`).

### Removed

- Voice popup / « open in a window » buttons (superseded by the panel).

## [2026.09.031] — 2026-09-17

### Changed

- Voice access is now **members-only**: the voice subdomain sits behind the app
  login (anonymous visitors are redirected to the sign-in page). The web
  client is proxied by the app itself (HTTP + WebSocket) after session
  validation — no more open access.
- Session cookie is shared on the site's parent domain (production) so the voice
  subdomain is covered by the same login.

### Added

- 🎧 Voice page: « 📦 Portable client (Windows) » download — a preconfigured
  TeamSpeak client (address + password + bookmark, one-click launcher) served
  to signed-in members only (`GET /api/voice/client`).

### Fixed

- Voice proxy now forwards the original `Host`/`Origin` headers to WebSpeak
  (its `/api/join-ticket` same-origin check compares both — 403 ORIGIN_REJECTED
  otherwise), and the app container reaches the host gateway via
  `host.docker.internal` (`extra_hosts: host-gateway` + ufw rule for the
  Docker subnet, since 127.0.0.1 is not the host inside the container).

## [2026.09.030] — 2026-09-17

### Added

- « 🎧 Vocal » page: embedded TeamSpeak web client (WebSpeak) with a
  persistent-window button (and a 🎧 quick button in the menu) so voice keeps
  running while you browse the app.

### Changed

- World-of-Warcraft-flavoured theme applied site-wide via `/static/theme.css`:
  self-hosted Cinzel font for headings/brand, textured dark background with
  subtle gold accents, gold card underlines and table headers.

## [2026.09.029] — 2026-09-17

### Added

- PWA: web app manifest + icons (192/512/apple-touch), service worker
  (static asset cache, offline fallback page), installable from mobile
  browsers; theme colour set on every page.

### Fixed

- i18n engine: never rewrite a text node with an identical value (an
  identity dictionary entry plus surrounding whitespace could loop the
  MutationObserver endlessly and freeze the page in English). Removed
  12 no-op dictionary entries.

## [2026.09.028] — 2026-09-17

### Added

- Fun achievements page (« 🎉 Succès fun », Guild menu): graveyard (most
  deaths), bloodiest fight, first-blood leader, n°1 cause of death,
  untouchables (0 deaths), mad scientists (most sims), raid pillars
  (attendance), collectors (mounts) and golden hearts (shared profiles).
  New API `GET /api/fun` (30-min cache) + WCL deaths table integration.

## [2026.09.027] — 2026-09-17

### Added

- Wishlist (« 🎯 Ma wishlist », in the Simulation menu): save items you are
  after (from Top Stuff 🎯 or by pasting a Wowhead ref), see which of your
  linked characters already own them, and sim the DPS gain of the whole
  wishlist against a saved /simc profile. New API: GET/POST /api/wishlist,
  DELETE /api/wishlist/{item_id}.

## [2026.09.026] — 2026-09-17

### Added

- Guild page: new « Web client » card (editable link + note) pointing to the
  self-hosted WebSpeak instance that runs TeamSpeak voice
  directly in the browser.

### Added (infrastructure)

- WebSpeak (browser TeamSpeak client + gateway) deployed as a self-hosted
  Docker service (host network, firewall-restricted; Apache reverse proxy +
  Let's Encrypt, WebSocket upgrade enabled). Target locked to the guild
  TeamSpeak server (127.0.0.1:9987).

## [2026.09.025] — 2026-09-17

### Added

- Rankings page (`/rankings`, inside the Guild menu): best recent parses
  (role filter: all / DPS / tanks / healers), top-3 by boss and current Mythic+
  key ratings of linked mains. New API `GET /api/leaderboard` (30-min cache).

### Changed

- Sticky header + menu (`#topwrap`) that stays visible while scrolling; every
  page now uses the same column width (1060 px) so the menu no longer shifts
  between pages.

## [2026.09.024] — 2026-09-17

### Changed

- Structured navigation: every page now shares one rendered menu (`nav.js`)
  with direct links (Dashboard, Help) and drop-down sub-menus (Simulation →
  Simulator / Top Stuff / Comparison; Guild → Characters / Reports / Calendar /
  Info & links). Active section and page are highlighted; the admin link is
  rendered too, so the menu stays in sync everywhere.

## [2026.09.023] — 2026-09-17

### Added

- Enriched character profile: the roster « Détails » panel now shows mounts and
  pets collected and the current Mythic+ rating (Battle.net profile API,
  30-minute cache), alongside the existing equipment list.
- New API: `GET /api/char/{realm}/{name}/extras`.

## [2026.09.022] — 2026-09-17

### Added

- Guild page (`/guild`): presentation, Discord invite link and TeamSpeak
  details (address, password, copy buttons, `ts3server://` one-click join).
  Editable in place by administrators.
- Help page (`/help`): full documentation of every app feature with a table
  of contents (bilingual FR/EN).
- New API: `GET/POST /api/guild/info` (write: administrator only).

## [2026.09.021] — 2026-09-17

### Added

- Group simulation (simulator page, new card): pick saved `/simc` profiles and
  the app combines them into **one multi-actor SimulationCraft run** (raid buffs
  included) and ranks every character by DPS with class colors. Duplicate
  characters are skipped with a warning; results link to the full report.
- New API: `POST /api/group/sim` (launches a `group` kind sim).

## [2026.09.020] — 2026-09-17

### Added

- Raid calendar (`/calendar` tab): officers create raids (date/time, duration,
  note); every member answers **Présent / Peut-être / Absent** in one click and
  sees who answered what. Past raids are listed below.
- Discord bot (when active): new raids are announced automatically and a reminder
  is posted one hour before the start (with signup counts).
- New API: `GET/POST /api/raids`, `DELETE /api/raids/{id}`,
  `POST /api/raids/{id}/signup`.

## [2026.09.019] — 2026-09-17

### Added

- Guild dashboard (`/dashboard`, first tab): weekly reset countdown (EU —
  Wednesday 05:00 Paris time), latest raid summary from Warcraft Logs
  (kills/pulls + top parses with class colors) and recent guild roster moves
  (joins/leaves) plus roster size.
- Roster moves are now tracked continuously (new `guild_events` table, fed by
  the background tick) whether or not the Discord bot is enabled.
- New API: `GET /api/dashboard`.

## [2026.09.018] — 2026-09-17

### Fixed

- **One main per account, enforced**: a partial unique index now makes multiple
  mains impossible (legacy duplicates are auto-normalised at startup, keeping the
  most recent). The first character linked to an account automatically becomes its
  main. The character chip action is now clearly labelled « ⭐ définir main » /
  « ⭐ set main » (it used to read « ⭐ main », which looked like a status).

### Changed

- The language switcher was removed from page headers: the language is now
  chosen in exactly two places — **before signing in** (login and sign-up pages)
  or **in the account settings**.

## [2026.09.017] — 2026-09-17

### Added

- Account settings page (`/settings`): interface language stored **on the
  account** (follows you across devices; also applied right after login and
  at sign-up), display name, and self-service password change (other sessions
  are signed out). Header link « ⚙️ Paramètres / Settings » on every page.
- New API: `POST /api/me/settings`, `POST /api/me/password`; login and
  `/api/me` now return the account language.

## [2026.09.016] — 2026-09-17

### Added

- Bilingual UI (FR/EN): a FR/EN switcher in the header of every page,
  remembered in the browser (automatic English for English-language browsers,
  French otherwise). The whole site is translated client-side — pages stay
  French in the source and `app/static/i18n.js` translates the rendered DOM
  (exact dictionary + rules for dynamic strings, MutationObserver for
  JS-rendered content). Dates and numbers switch to English formatting.

## [2026.09.015] — 2026-09-17

### Added

- Account roles: **membre** (default), **officier**, **administrateur**.
  Officers can manage invitations (create / send / revoke); administrators keep
  accounts, roles and the Discord bot. Roles are changed from the Comptes tab
  (dropdown per account — never your own). API: `POST /api/admin/users/{id}/role`.

## [2026.09.014] — 2026-09-17

### Fixed

- `POST /api/admin/bot` now performs **partial** updates: fields omitted from
  the request are left untouched (installing a token no longer clears the
  previously saved Application ID, and vice-versa).

## [2026.09.013] — 2026-09-17

### Changed

- Discord bot admin tab: the invite link is generated and shown
  automatically as soon as the Application ID is set (copy / open buttons),
  with a note that the « Manage Server » permission is required to add the bot.

## [2026.09.012] — 2026-09-17

### Added

- Discord bot (admin tab « 🤖 Bot Discord »): ready-made OAuth2 invite
  link, token activation, live channel picker, and automatic announcements —
  new Warcraft Logs raid reports and guild roster changes (joins/leaves).
  First pass sets a baseline (no retroactive posts); test-message button;
  the token is validated against Discord before being saved.
- Account ↔ character links: link your account to your guild characters
  from the Personnages page (⭐ main + alts), star markers and row highlight
  in the roster, one-click link/unlink from a character's detail, and the
  admin account list now shows each account's main character.
- New API: `/api/me/chars` (GET/POST), `/api/me/chars/{id}` (DELETE),
  `/api/me/chars/{id}/main` (POST), `/api/admin/bot*` (status, config,
  guilds, channels, test).
- `BOT_POLL_S` env var — Discord announcement polling interval (default 300 s).

## [2026.09.011] — 2026-09-17

### Added

- « Top Stuff » — gear comparison: paste Wowhead item links or IDs (max 15);
  each item is simulated on the character (SimulationCraft profilesets) and
  ranked by DPS. Rings and trinkets are tested on both slots. Item names,
  quality and icons come from the Blizzard item API.
- New page `/gear` (🧰 Top Stuff); `POST /api/sim` accepts `kind=gear` with an
  `items` field (item references) and returns `warnings` when pieces are
  skipped.

## [2026.09.010] — 2026-09-17

### Added

- Invitation e-mails: when creating an invitation with an address, the link can
  be sent automatically by e-mail (from a no-reply address, styled
  French template). Pending invitations with an address get a « ✉️ Renvoyer »
  action, and the admin panel shows the SMTP status.
- `POST /api/admin/invites` accepts `send_email`; new
  `POST /api/admin/invites/{token}/send` endpoint.
- Configuration: `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`,
  `SMTP_FROM`.

## [2026.09.009] — 2026-09-17

### Added

- Sim profiles (« Profils »): save a `/simc` export as a named profile, reload it in
  one click on the simulator page, update or delete it, and optionally share it with
  the whole guild (shared profiles appear under « Partagés par la guilde »).
- REST API: `GET/POST /api/profiles`, `GET/PATCH/DELETE /api/profiles/{id}` —
  max 20 profiles per account; only the owner (or an admin) can edit or delete.

## [2026.09.008] — 2026-09-17

### Added

- « Comparateur » page: put guild characters side by side (2–6) — equipped item
  level and last seen (Battle.net), plus best Warcraft Logs parses for the
  current raid: per-boss best percentile and the best/median performance
  averages (30-min server cache). Selection is kept in the browser.
- `GET /api/compare?chars=realm:name,…` endpoint.
- Configuration: `WCL_RAID_ZONE_ID` (default `53`).

## [2026.09.007] — 2026-09-17

### Changed

- New navigation: pill tabs (Simulateur / Personnages / Rapports) with a highlighted
  active page, shared across the app.
- The admin area is now clearly separated from the app: gold banner, its own header,
  sub-tabs (Invitations / Comptes) and an explicit « Retour à l'application » link.
  App pages only keep a discreet gold admin entry (visible to admins).

## [2026.09.006] — 2026-09-17

### Added

- « Rapports de raid » page: recent guild reports from the Warcraft Logs v2 API,
  per-report boss pulls (kill/wipe progress, difficulty, average item level,
  duration, raid size) and per-fight parses (tanks/healers/DPS tables with
  class colors and percentile scores).
- Warcraft Logs integration (GraphQL, client credentials) with server cache
  (report list 15 min, reports + parses 30 min).
- Configuration: `WCL_CLIENT_ID` / `WCL_CLIENT_SECRET` (plus optional
  `WCL_GUILD_NAME`, `WCL_GUILD_REALM`, `WCL_GUILD_REGION`).

## [2026.09.005] — 2026-09-17

### Added

- « Personnages » page: full guild roster from the official Battle.net API
  (ranks, levels, item level, last seen), search + level filter, and a detail
  view with the character's equipped items (per-item Wowhead links).
- Battle.net integration (OAuth client credentials) with a 30-minute server
  cache; manual refresh available (max once per minute).
- Configuration: `BNET_CLIENT_ID` / `BNET_CLIENT_SECRET` (plus optional
  `BNET_REGION`, `BNET_GUILD_REALM`, `BNET_GUILD_SLUG`, `BNET_LOCALE`).

## [2026.09.004] — 2026-09-17

### Added

- Stat-weights mode ("optimiseur", Mr Robot-style): runs SimulationCraft with
  `calculate_scale_factors=1`, parses the resulting weights (values, error
  margins, normalized), stores them with the simulation and renders them as a
  bar table in the web UI.
- Guild crest (in-game emblem) as page logo and favicon, with a crimson/gold
  color theme across all pages.

### Changed

- Sim submissions now carry a `kind` (`dps` or `weights`); the result cache is
  keyed on it.

## [2026.09.003] — 2026-09-17

### Added

- Accounts: invitation-only registration (`/invite/<token>` links with expiry,
  optional e-mail binding), login with sessions (scrypt password hashing,
  HttpOnly session cookie), logout.
- Admin panel (`/admin`): create and revoke invitations, list accounts,
  activate/deactivate, generate password-reset links, delete accounts.
- Auth guards: the simulator and its API now require a session; simulation
  reports stay shareable via link; `/api/health` stays public.
- Simulations are attributed to the member who submitted them; per-user
  concurrent-sim quota added on top of the per-IP one.

### Changed

- The app creates its first admin account at startup from the `ADMIN_EMAIL` /
  `ADMIN_PASSWORD` environment variables when no admin exists yet.

## [2026.09.002] — 2026-09-17

### Added

- Web app (FastAPI + SQLite): submit a `/simc` addon export, FIFO simulation
  queue (one simulation at a time — a sim saturates every core), shared result
  cache keyed on SHA-256(input + iterations), per-IP anti-abuse quotas.
- French dark UI: submission form, live queue/results list, links to the
  SimulationCraft HTML/JSON reports.
- REST API: `POST /api/sim`, `GET /api/sims`, `GET /api/sims/{id}`,
  `GET /reports/{id}/report.html|json`, `GET /api/health`.
- Docker deployment: app container (Docker CLI + mounted socket) launching the
  officially maintained `simulationcraftorg/simc` image; compose + `.env`.
- Self-hosted deployment documented: reverse proxy + TLS termination on the
  host, DNS record for the app hostname.
- In-app help panel (collapsible): installing the SimulationCraft addon and
  getting the `/simc` export.

## [2026.09.001] — 2026-09-16

### Added

- SimulationCraft engine wrapper (`worker/simrun.py`): runs a simulation in the
  official `simulationcraftorg/simc` Docker image (embedded profile or a
  `/simc` export file), parses DPS/DPS-Error, produces HTML + JSON reports.
