# The store

Where the notes live so that two people see the same ones. `server.py` says what
happens, `db.py` keeps it in one SQLite file. Python standard library, no
dependencies.

**This page is the bottom layer: boards, which have no sign-in.** Accounts,
projects and the dashboard are in the same server, on top of it: `accounts.py`,
`dashboard.py`, `projectapi.py`, `connections.py`, `oauth.py`, `mail.py` and
`vault.py`, each with its own introduction at the top of the file. Most people
want those: `packages/release/INSTALL.md` is how to run them.

**The store being trivial is a feature.** It is what lets someone host this next
to a prototype without thinking about it.

```sh
NOTES_DATA=./data NOTES_PORT=8097 NOTES_BOARDS=staging,checkout python3 server.py
```

| env | default | |
| --- | --- | --- |
| `NOTES_DATA` | `/data` | Directory for `notefix.db`. A named volume in production, or a redeploy eats the notes. |
| `NOTES_DB` | `$NOTES_DATA/notefix.db` | The database file itself, if it should live somewhere else. |
| `NOTES_PORT` | `8097` | |
| `NOTES_BOARDS` | `staging` | Comma-separated. Made on start, never removed: see below. |
| `NOTES_ALLOW_ORIGIN` | *(none)* | Local development only. In production the harness and the store are one origin and no CORS header should be sent. |
| `NOTES_CONNECTOR_SECRET` | *(none)* | Shared with the notifier as `NOTEFIX_SECRET`. Switches on email: sign-up, confirmation and settings. Unset, those endpoints refuse everything. |
| `NOTES_SIGNUPS_PER_HOUR` | `30` | New addresses a board takes from the page in an hour. |

## Endpoints

| | |
| --- | --- |
| `GET /health` | `{ok, boards}` |
| `GET /<board>` | the whole board |
| `GET /<board>?rev=N` | `{changed: false}` if the client is already current |
| `POST /<board>` | **merges** the posted notes and tombstones, returns the merged board |
| `GET /<board>/issues` | the queue: every note whose `issue.state` is `requested`, or `claimed` with the lease run out |
| `POST /<board>/notes/<id>/claim` | a connector takes a note before filing it. `409` if another holds it, or if `issue.to` (the tracker picked on the page) is not the caller |
| `POST /<board>/notes/<id>/filed` | the ticket exists: `{by, ref, url, ext}`. The note stays open |
| `POST /<board>/notes/<id>/done` | the return leg: the ticket closed, or the work is finished. The note goes done |
| `POST /<board>/notes/<id>/reopen` | the ticket was reopened, so the note opens again |
| `GET /<board>/email?t=…` | the page an email links to: how often, about what, or stop |
| `POST /<board>/email?t=…` | saves that page, or a mail client's one-click unsubscribe |
| `GET /<board>/email-prefs` | what people chose, for the notifier. Needs `Authorization: Bearer <secret>` |
| `POST /<board>/signup` | the page asks for email: `{id, key, email}` |
| `POST /<board>/signup/status` | where this browser stands: `{enabled, state, to}`, and `every`, `about` once confirmed |
| `POST /<board>/signup/forget` | stop, from the page, and remove the address |
| `POST /<board>/signup/prefs` | how often and about what, from the page's Notifications section |
| `GET /<board>/confirm?t=…` | the page a confirmation email links to |
| `POST /<board>/confirm?t=…` | confirms, with how often and about what |
| `GET /<board>/people` | sign-ups, for the notifier. Needs the secret |
| `POST /<board>/connectors` | a connector or notifier reports in: `{every, items: [{kind, role, target, ok, problem}]}`. Needs the secret. `problem` is one of `key missing offline setup other`, never the error |
| `POST /<board>/connections/<kind>/pause` | pause or resume one connection for the board: `{paused, by}`. Open, like the board. A paused tracker's `claim` is refused with `409 paused`; the notifier drops messages to a paused destination |
| `GET /<board>/connections` | what Settings shows: each connection's kind, role, target and `state` (`working`, `problem`, or `stopped` after three silent intervals). Open, like the board |

### Email

The notifier sends email. Three parts of it have to be reachable from a
browser, so they live here: signing up from the page, the link that confirms an
address, and the link in every email that says how often, or stop.

**Links are signed.** Each carries a token signed with the shared secret: the
board, a hash of the address, and a masked copy for the page to show. A valid
settings link changes the settings for that one address, which is exactly what
an unsubscribe link is; nobody can make one for an address that was not sent
mail. Confirmation links are a different kind, carry the browser that asked,
and expire after a week.

**What is kept.** Addresses somebody typed into the page are in the board's
`people` document in the database, because the notifier has to write to them.
Addresses on the operator's own list never reach the store. Choices made from a
link are in its `email` document. Neither is ever on the board, since `GET /<board>` hands
the whole board to every browser, and neither can be read without the secret.

**Confirmed before anything is sent.** A board has no sign-in, so anybody can
type anybody's address. One email goes out asking; nothing follows unless the
link in it is used. A board takes `NOTES_SIGNUPS_PER_HOUR` new addresses an
hour, one address is asked at most every five minutes and five times a day, and
an unanswered request lapses after a week.

**A reviewer id, and a key.** The layer keeps two random strings per browser.
The id goes on every note and sign-off (`byId`, `agreed[].id`) so "only my
notes" does not depend on a first name two people might share. The key never
goes on a note; the first key to use an id keeps it, so an id copied off a note
cannot sign anybody up or stop anybody's email.

**Only offered when it will work.** `signup/status` says `enabled: false` unless
a notifier has read `/people` in the last fifteen minutes, and the layer hides
the field. A box that takes an address and never sends anything is worse than
no box.

**Opening the page changes nothing.** Corporate mail scanners follow every link
in a message, and a link that unsubscribed on sight would unsubscribe people who
never clicked. The page saves on a POST, and so does the `List-Unsubscribe=One-Click`
request Gmail and Apple Mail send from their own Unsubscribe button (RFC 8058).

### The queue and the return leg

These two are the connector's half of the store, and they are deliberately the
only two. Nothing here calls out to a tracker.

`GET /<board>/issues` returns **whole notes**, not summaries, because the caller
is usually something that has to find the thing in the source and the fields
that let it do that (`target`, `build`, `screen`) are exactly the ones a summary
would drop. It is polled from the private side of the network by whatever files
the work, which is what keeps every credential over there: this store sits
behind a public, unauthenticated page, and a key that page could reach is a key
anybody can take.

### Tickets

A raised note carries `issue`, and `issue.state` walks
`requested → claimed → filed → done`, and back to `filed` if the ticket reopens.
**Filed is not done**: the note shows the ticket's reference and link and stays
open until the ticket is closed. `packages/connectors/runner.py` drives all of
it for GitHub; see its README.

With `NOTES_CONNECTOR_SECRET` set, `claim`, `filed`, `done` and `reopen` all
need `Authorization: Bearer <secret>`. A ticket link (`url`) must be `https` on
one of `NOTES_ISSUE_HOSTS` (default `github.com,trello.com,atlassian.net`,
subdomains included), and the same check strips a bad one arriving through
ordinary sync. `ext` is the tracker's own id, what the connector looks the
ticket up by. `NOTES_CLAIM_LEASE` (seconds, default 600) is how long a claim
holds before the queue offers the note again.

`POST /<board>/notes/<id>/done` is how the work reports back. It is idempotent
(`{already: true}` on the second call), and it bumps `updated` so it **wins the
merge** against a browser still holding that note as open. Body is optional:

```json
{ "by": "the-agent", "ref": "0709b52",
  "reply": "The pay button is darker now, and passes contrast" }
```

`reply` is optional: what was done, in a sentence, for the reviewer. It is kept
on the note as `issue.reply` (plain text, whitespace folded to single spaces,
cut at 1000 characters) and shown under the note while it is done; a reopen
removes it. Sending the same reply twice is `{already: true}`; a different one
replaces it.

**It refuses anything URL-shaped in either field.** This endpoint is reachable by
whatever closed the work, and `ref` lands on a chip on every reviewer's screen.
A field that reaches everybody's glass is not somewhere to accept a stranger's
href.

Status is pushed here rather than polled out of a tracker because the tracker
this was built against could not answer the question at all: it accepts status
as an event and reflects it in no query. A poller would have waited forever.

## One board per document under review

A prototype and its site map are two separate rounds of notes and must not share
a notebook. So is a mobile app and a desktop one.

Boards are **declared up front**, not created on demand, so a typo in a tag is a
404 rather than a new, empty, silently separate board. `NOTES_BOARDS` makes the
ones it names on every start and never removes one: a board taken off the list
keeps its notes and is still served. `health` is not a board name.

## The merge is the whole design

A note is a record with a stable id and an `updated` stamp, so two people
writing at once is not a conflict to resolve but an arithmetic problem: for each
id, keep the newer. A POST is therefore a **merge and never a replace**, which is
what makes it safe for a client to push the whole board without first checking
what changed. `notefix.js` runs the identical rule on the response, so both ends
independently reach the same answer and neither is the authority.

**Ties go to the copy that arrived last**, and that detail is load-bearing rather
than a shrug. The layer saves an open editor's text as you type but only bumps
`updated` on some paths, so a note's text routinely changes while its stamp does
not. Rejecting equal stamps (the obvious `>`) drops those edits on the floor: the
note reaches the store the instant the pin lands, empty, and every word typed
into it afterwards is refused. That is precisely the "my notes did not save" this
store exists to fix.

**Deletes need tombstones.** Merge-only sync cannot express "this is gone": the
note simply reappears from the other side on the next pull. So a deletion is
recorded as `deleted[id] = when`, and a note loses to a tombstone stamped at or
after its own `updated`. Tombstones are pruned after six months, by which time
every copy has long since seen them.

## The database

One file, `notefix.db`, in WAL mode so a poll never waits for a write. Every
SQL statement is in `db.py`; nothing else knows it is SQL.

| table | holds |
| --- | --- |
| `projects` | one row each; boards without accounts are in one called `default` |
| `boards` | name, project, `rev` |
| `notes` | one row per note: the note as JSON, plus `id` and `updated` for the merge. `seq` keeps the order they arrived in |
| `tombstones` | `id` and when it was deleted |
| `board_docs` | per board, never sent to a browser: email sign-ups (`people`) and choices (`email`) |
| `meta` | which JSON boards were imported |

The tables for accounts, members, sites, invitations, guests and connections are
in `db.py` too, in the migrations that added them.

**Schema changes are migrations** in `db.py`, numbered, append-only, applied on
start. A database from a newer Notefix than the one starting is refused rather
than written to.

**Moving in from JSON files.** A store that kept `<board>.json` is imported on the
first start, once per board and only into an empty one, and the files are left in
place. A file that is there but unreadable is reported and not skipped quietly:
starting empty would look like the notes going missing.

## Backing it up

```sh
python3 server.py backup /backups/notefix-2026-09-13.db
```

A consistent copy taken while the store runs, refusing to overwrite a file.
Not `cp`: the live database is `notefix.db` plus `-wal` and `-shm`.

## What protects it

**A project** is protected by sign-in, roles and its list of sites
(`projectapi.py`). **A board has nothing of its own.** It is meant to sit behind whatever already
guards the page under review (basic auth, a private network, a link secret) and
to be reachable no other way. What *is* here is a set of caps on body size, note count
and field lengths, because "already authenticated" is not the same as "will never
send something stupid". The body cap is 16MB rather than something tighter
because a note can carry a downscaled screenshot and a board is posted whole.

For anything a client will see, use a project, not a board.
