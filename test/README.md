# Tests

`store_test.py` covers the store on its own: the merge and tombstones, twenty
writers at once, importing boards kept as JSON, refusing a newer database, and
backup. It starts its own stores in throwaway folders.

```sh
python3 test/store_test.py
```

`accounts_test.py` covers signing in and the dashboard through its pages, the
way a person uses them: the emailed link (read from the outbox, since the test
store has no mail server), sessions, projects and their sites, the guards on
every form, and deleting an account.

```sh
python3 test/accounts_test.py
```

`connections_test.py` connects a tracker the way an owner does, through the
dashboard's four steps, against a fake GitHub on this machine (`fake_github.py`),
then checks the server files a member's note by itself, closes it with its
ticket, holds new ones while paused, keeps the key encrypted, and refuses a
guest's request for a ticket. It also breaks the key, to check the owner is
emailed once and again when it works, and has a member ask the owner to connect one.

```sh
python3 test/connections_test.py
```

`guests_test.py` covers guests on a project: a browser proves its reviewer id
with its key, a guest changes and deletes only their own notes, issues only when
the owner allows it, members only, the email a guest gives (confirmed, then told
when their note is finished, then removed from the link), and keeping the notes
written as a guest after signing up.

```sh
python3 test/guests_test.py
```

`oauth_test.py` connects each tool with one click, against stand-ins for GitHub,
Atlassian and Slack: the state that ties the round trip to the session that
started it, the GitHub App's JWT (checked by the fake with the app's public key,
so it needs `openssl` to make one), installing the app first, a Jira account with
two sites and a sign-in the server keeps refreshing, Add to Slack, and Trello's
return to the dashboard.

```sh
python3 test/oauth_test.py
```

`notifications_test.py` connects Slack from the dashboard against a fake webhook,
checks the first note on a new page reaches the channel, that email goes only to
members who asked for it, and that a paused or broken channel says so.

```sh
python3 test/notifications_test.py
```

`cloud.mjs` walks Notefix the way a new owner meets it, in a real browser:
an owner signs up and gets the tag, a guest leaves a note on the customer's site
(another origin), somebody signs in through the window the site opens, and the
same tag on a site that is not the project's shows nothing. It starts its own
server and site, so nothing needs to be running first.

```sh
node test/cloud.mjs
```

The docs on the site are generated from `site/docs-src/`. This fails if the
pages are out of date or any link between them goes nowhere:

```sh
python3 tools/site_docs.py --check
```

`notify_test.py` covers the notifier with no browser: it starts its own store,
steps the notifier with a fake clock, and needs nothing but Python.

```sh
python3 test/notify_test.py
```

Everything else is one file, and it drives a real browser. The layer's whole job is geometry inside
an iframe; there is nothing meaningful to assert about that without something
painting it.

```sh
python3 dev.py &          # must be running on :8820
npm install playwright    # once
node test/drive.mjs
```

**About 200 checks.** The last twelve walk the issue loop end to end: raise a note,
find it in the queue a connector polls, prove the payload is enough to act on
(the element's path resolves to exactly one element in the running app), close it
from outside through the return leg, and watch the tab that wrote it take the
answer from its own sync poll with no reload.

**The return leg runs last, on purpose.** Closing a note takes it out of the Open
list and off the glass. Run from the middle of the file, it silently pulled a row
out from under the delete flow two hundred lines later, and the failure surfaced
nowhere near the cause.

**Keep your own tabs out of it.** A browser tab open on the harness shares the
address, and therefore localStorage, with the suite, and pushes the suite's notes
into whatever store it next reaches. Run the suite on its own ports with a
throwaway data folder and nothing leaks either way:

```sh
NOTES_DATA=$(mktemp -d) NOTEFIX_STORE_PORT=8841 python3 dev.py 8840 &
NOTEFIX_BASE=http://127.0.0.1:8840 node test/drive.mjs
```

It writes notes into the dev store as it goes, the same way a reviewer would, so
it needs an empty board to start from:

```sh
./test/fresh.sh        # restarts the store and VERIFIES both boards are empty
node test/drive.mjs
```

**Use the script, and note that it no longer deletes anything by hand.** It
clears the boards *through the API*, which writes a tombstone per note.

Deleting the files is the obvious way to do it and it is a trap, twice over. The
first is a race: kill the server and restart it and the new process cannot bind
:8820 while the old one is still letting go, so the old server keeps serving and
rewrites the files you just removed on its next save. The second is worse and
outlives the first, **deleting the files deletes the tombstones**, and a
tombstone is the only thing that tells a browser still holding those notes in
`localStorage` that they are gone. Any tab left open on the harness, yours or
somebody else's, pushes its entire copy back on its next poll. An hour later the
"empty" board has two hundred notes in it and nobody can say where they came
from.

That is not a cosmetic problem. Two hundred stale notes means two hundred markers
scattered over the prototype, and a click meant for the app lands on one of them
instead, which surfaces as *"the toolbar swallowed the click"*, three layers away
from the cause. Every flake in this suite has turned out to be this.

The other half of the same problem: **a run that dies without closing the
browser leaves one alive**, harness still open, still syncing its notes into the
store every few seconds. The next run starts against a board it was told was
empty and finds hundreds of notes in it, which surfaces as clicks landing on
stale markers instead of the app. `drive.mjs` closes the browser on
`uncaughtException` too, and `fresh.sh` kills strays before it starts.

The related rule: **assert on what the test did, not on what the board holds.**
`dropPin()` returns the delta and whether the layer is still armed; counting all
the pins on the glass is an assertion about the world, which no test owns.

## What it covers

| | |
| --- | --- |
| mobile | layer mounts into the host toolbar; the veil lifts; a mark inside the scroller travels with the content; a mark on the fixed header does not; both reach the store with the right `fixed`; pins leave the glass on another screen; `goTo` brings them back |
| cards open on demand | only the note just written has a card; Escape puts it away and the markers stay; clicking a marker opens its card and clicking another swaps it; a fresh page opens with markers and no cards |
| markers | a pin is a dot at rest and a numbered marker when pointed at; the hit target is the same size either way; it shrinks once its card is in view; nothing is left grown or highlighted after the pointer leaves, across re-renders |
| cards | a card drags out of the way and its leader still reaches the pin; the note's words stay selectable; the corner resizes it; both are stored on the note and survive a reload; double-clicking the head puts it back |
| rail vs drawer | opening All notes does not pin the rail out, it still auto-hides, tucking under the drawer, while the drawer stays |
| toolbar | the rail carries an editable name; All notes stays open when you click away and closes on a second press |
| card placement | on a full-bleed canvas the card opens next to its own pin rather than at the screen edge |
| full screen | Desktop has no frame, chrome or status bar; the canvas is the window corner to corner; the page does not scroll; the toolbar parks off the right edge until reached for |
| devices | the switcher renders; each device gets its own shell (notch vs camera vs browser chrome); the app really reflows on each; a note taken on Desktop is off the glass on Tablet and in the drawer with its device; each carries its device in the store; the prototype does not reload across switches; remounting does not double-bind the keyboard |

## What it does not cover

Ink (freehand, arrows, circles), export/import, and decisions and sign-off.
The merge rule under genuine concurrency is `store_test.py`'s, and the
connectors have their own suites (`connector_test.py`, `trello_test.py`,
`jira_test.py`).
