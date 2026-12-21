# chuang-alerts changelog

## 0.6.0 (2026-12-21)

- `engine.sweep` closes a stale job incident itself (`close_stale`, the one copy `others_open` now calls too). Until
  now it closed only while another alert was being told, so a failure fixed the next day stood open for a week
  (SMADPickleBot #3352, this repository's ticket #231).
- `engine.configure(passed_elsewhere=callable)`, optional: asked once a sweep for each open job incident, it answers
  when the same run last passed somewhere this engine hears nothing from (a job a host runs on its own machine first),
  or None. A pass later than the last failure sends Fixed and closes the incident. With no hook, nothing is asked.

## 0.5.2 (2026-12-07)

- `engine.debounced` decides one error of an incident at a time (SMADPickleBot #3039). Lines logged together are
  delivered together, each on its own thread of the one instance; six lines of one event each read "no incident yet"
  before any had written one, and each told it: six first messages, and six roll-ups half an hour later. The read,
  the decision, the message and the write are now one step under the incident's own lock in the process.
- `engine.same_revision` says a 404 at INFO: a source that logs as a Cloud Run revision but is no Cloud Run service
  (a VM whose lines are shipped under that resource type) has no serving revision to read, so its Fixed stands. Any
  other failed read is still a WARNING.

## 0.5.1 (2026-11-28)

- `engine.variant_of` leaves out where a run's result is told: `--reply-chat-id <chat>` (or `=<chat>`) and
  `--whatsapp-notify` (SMADPickleBot #2645). A `/pb court cancel` run carried the chat it was asked from, and the
  variant is the incident's key, subject, Slack post and issue title, so an admin's direct chat put a phone number in
  each. The same run asked from another chat is now the same incident, so its Fixed reaches it.

## 0.5.0 (2026-11-28)

- `engine`: a job's incident with no failure for a week is closed as stale where `others_open` already closes
  one-off runs (SMADPickleBot #2588). An incident is keyed by its run's arguments and closed by a later pass of the
  same arguments, so a run no later run repeats (an execution the Run Admin API could not read, "(unknown)"; a hand
  run whose step list was split) stayed open for good and was listed as "Also open" on every later alert.
  `stale_why(inc, now)` says why an incident is stale: the one-off and task rule first and unchanged ('stale: a
  one-off run' after `STALE_HOURS`), then a kind `job` incident whose last_at (else first_at) is more than the new
  setting `job_stale_days` old (`JOB_STALE_DAYS`, 7; 0 for never), 'stale: no failure in 7 days'. A job still failing
  moves its last_at at every failure and keeps its incident. `stale()` is `bool(stale_why())`; stamps are read by
  `parse_ts`. `others_open` keeps the reason as `closed_why`, says it in one INFO line, and judges each row on its
  own, so one document it cannot judge is listed as it stands and never blanks the "Also open" line.
- `catalog`: a variant key ending in `*` is matched by the arguments that start with its stem (SMADPickleBot #2601),
  for a run whose arguments carry a date or a name (a court cancel's slot and court). `variant_entry(variants,
  variant)`: the exact key first, then the longest `*` stem the arguments start with, a bare `*` the last resort;
  `job_entry` reads through it, its dev-twin path first as before.
- Suites: `tests/test-alerts-engine.py`, `tests/test-alerts-catalog.py`.

## 0.4.0 (2026-11-28)

- `engine`: a job run made outside Cloud Run can describe itself on its own lines, and is judged from that
  (SMADPickleBot #2579). A host that runs a job on a box of its own and logs as the job has no execution the Run
  Admin API can answer for: the sweep asked anyway, read nothing, and told a run that had ended as "(unknown)",
  "has not finished" and "still running". A line may now carry `RUN_LABELS` (`alerts/where`, the host's words for
  the place; `alerts/args`; `alerts/started`; `alerts/ended`; `alerts/exit`). `described_run` reads them,
  `on_job_line` keeps them with the hold, and `sweep_job` builds the run from them without the Run Admin API: exit 0
  passes as an execution does, any other exit is told with its place, its real start and its variant, and its link is
  its own lines in the Logs Explorer (`described_link`). Such a run that says it has ended is swept after
  `DESCRIBED_WAIT` (2 minutes), not `END_WAIT`. `handle_job_end` and `compose_job` take `where`. A run with no
  `alerts/where` is an execution, as before. The host gives each run an execution name of its own: one shared name
  is "already told" for `KEEP_PENDING` after its first alert. Suite: `tests/test-alerts-engine.py`.

## 0.3.2 (2026-11-21)

- `engine.decode` reads the pushed message through chuang-platform-kit's `pubsub.decode` instead of its own base64 and
  JSON (SMADPickleBot #1933). It still answers {} for anything unreadable, and now also for JSON that is not an object,
  which `handle` could not have read. Suite: `tests/test-alerts-engine.py`.

## 0.3.1 (2026-11-21)

- `engine.pt` writes its time through chuang-platform-kit's `clock.human_time` instead of a copy of its format
  (SMADPickleBot #1966, after #1932 moved SMAD's own copy onto the clock). With a `zone_label` the text is unchanged;
  without one, a US zone reads its short label ("PT") where it read the season's abbreviation ("PST").

## 0.3.0 (2026-11-20)

- `engine`: an alert watcher's engine, moved unchanged in behavior from SMAD PickleBot's alert watcher (SMADPickleBot
  #1966): incident state in a store (`FirestoreStore`), Google's reads (`Google`: Logging, Run Admin, Cloud Build,
  Scheduler, Pub/Sub's dead-letter pull), one event's world (`Context`), the job, schedule, service, build, task and
  incident handlers, the fold and debounce, the roll-ups, the Fixed and "quiet, not fixed" notes, the sweep, the
  dead-letter read, `decode` and `handle`. Everything a host names comes through one `configure(...)`, the watcher's
  own service name required so it never tells its own lines. Suite: `tests/test-alerts-engine.py`.

## 0.2.0 (2026-11-20)

- `catalog`: an alert catalog's entry shape and lookups (`job_entry`, `schedule_entry`, `task_entry`, `line_rule`,
  `service_entry`, `dead_letter_entry`, `build_entry`) over the host's own tables, moved unchanged from SMAD
  PickleBot's alert watcher (SMADPickleBot #1965); every entry stays the host's data. Suite: `tests/test-alerts-catalog.py`.

## 0.1.0 (2026-11-19)

- The distribution is made (SMADPickleBot #1964, the first step of #1684, Gene's "full").
- `digest`: the hourly WARNING digest, moved unchanged from `chuang_sdlc.warning_kinds` (chuang-sdlc 0.39.0), which
  keeps its copy one release.
- `backlog`: a Pub/Sub subscription's backlog read from Cloud Monitoring (`backlogs`, `read_series`) and sorted by
  kind (`classify`), lifted from SMAD PickleBot's watchdog with its wording left to the host.
