# Notefix: how it works

*For somebody who wants to change the code and has to understand the whole
thing, not only the part they are touching. To install and use Notefix, read
the guides at https://docs.notefix.app instead. Every diagram is ASCII so it
survives being pasted anywhere.*

---

## 1. What it is

Notefix is a **review layer**. It draws notes on top of a web page that is
already running, and each note stays stuck to the exact element it was made
about, so anybody who opens that page later sees the remark where the remark
belongs.

Three sentences that matter more than any feature list:

1. **The page is never touched.** Notefix never edits, submits, wraps or
   messages the page it sits on. It draws on top, and it reads where things
   are. A page you *cannot* modify works exactly as well as one you own.
2. **A note is not a comment.** It carries the element it points at, the screen,
   and the build it was said about. That is what lets something act on it later.
3. **The loop closes where it opened.** When the work is done, the note goes
   green on the page, in the same spot, so the person who complained can check
   the thing itself rather than taking somebody's word for it.

### What it is not

- Not a chat tool. There is no thread and no inbox. Slack and email say that
  something changed, and link to the note.
- Not a design tool. It reviews running pages, not design files.
- Not a bug tracker. It *feeds* your tracker; it does not replace it.

---

## 2. The pieces

```
  packages/
    layer/       notefix.js + notefix.css    THE PRODUCT
                 pins, ink, cards, the panel, settings, export.
                 No dependencies, no build step. ~6,700 lines.

    embed/       notefix-embed.js + .css     HOW IT GETS ONTO A REAL SITE
                 One <script> tag. Mounts the layer ON a page.

    harness/     shells/ + frames/            THE DEMO RIG
                 Phone, tablet and browser shells for reviewing a
                 prototype in a frame. Not the product.

    store/       server.py + db.py            THE SERVER
                 Stdlib Python. One SQLite file. Notes, and on top of them
                 accounts.py, dashboard.py   sign-in, projects, people
                 projectapi.py               notes for a project's own sites
                 connections.py, oauth.py    trackers and Slack, from the dashboard
                 mail.py, vault.py           email; saved keys, encrypted

    connectors/  runner.py + notify.py        WHERE NOTES BECOME WORK
                 GitHub, Jira, Trello, an AI agent, Slack, email. The server
                 runs these itself for projects; they are separate programs
                 for boards.

  examples/      two demo apps to review
  test/          drive.mjs, about 200 checks in a real browser, and a suite
                 in Python for each part of the server
```

**The layer is the only thing that must stay dependency-free and buildless.** It
is the file people vendor into a page they do not control; the moment it needs a
toolchain it stops being droppable.

---

## 3. Architecture

```
 ┌─────────────────────────── THE BROWSER (public) ────────────────────────────┐
 │                                                                             │
 │   the page being reviewed            the layer, drawn on top                 │
 │   ┌──────────────────────┐           ┌───────────────────────┐               │
 │   │  your app, untouched │  ◀──reads─│  pins · ink · cards   │               │
 │   │  (DOM, scroll, route)│           │  panel · toolbar      │               │
 │   └──────────────────────┘           └───────────┬───────────┘               │
 │                                                  │                           │
 │                                        localStorage (this browser's copy)    │
 │                                                  │                           │
 └──────────────────────────────────────────────────┼───────────────────────────┘
                                                    │  HTTPS, same origin
                                                    ▼
 ┌──────────────────────── YOUR SERVER (private) ──────────────────────────────┐
 │                                                                             │
 │   the store                              the relay / worker                 │
 │   ┌────────────────────────┐             ┌──────────────────────────┐        │
 │   │ GET  /<board>          │  ◀──polls── │ reads the issue queue    │        │
 │   │ POST /<board>          │             │ holds the credentials    │        │
 │   │ GET  /<board>/issues   │  ──────────▶│ files the ticket         │        │
 │   │ POST /<board>/notes/   │  ◀──closes──│ receives the webhook     │        │
 │   │        <id>/done       │             └────────────┬─────────────┘        │
 │   └────────────────────────┘                          │                      │
 └───────────────────────────────────────────────────────┼──────────────────────┘
                                                         │
                                                         ▼
                                          ┌──────────────────────────┐
                                          │  Jira · Trello · GitHub  │
                                          └──────────────────────────┘
```

**Two ways in, one store.** On a server with accounts, the page talks to
`/api/p/<project>/<board>` and the server checks the site it came from, who the
person is and what they may change (`projectapi.py`). A **board** (`NOTES_BOARDS`)
is the same storage with no sign-in, reached at `/<board>`; the diagrams below
show that simpler one. For a project, "the relay / worker" is a thread inside
the server rather than a separate program.

**The single most important line on that diagram is the box boundary.** The
browser half is public: anyone with the URL can read what is in it. So
**no credential ever goes above that line**. The relay lives on the private side
and is the only thing that ever talks to a tracker.

---

## 4. Two ways it mounts

The same layer runs in two shapes. This is the thing most people find confusing,
so it is worth the two diagrams.

### 4a. In-page (the embed): this is the product

One tag on a real website. No frame anywhere.

```
   window
   ┌─────────────────────────────────────────────┐
   │  your page, at its real size                │
   │                                             │
   │   ┌── .sn-embed-stage (fixed, inset 0) ──┐  │  ← takes no clicks
   │   │   pins, ink, cards, leader lines     │  │
   │   └──────────────────────────────────────┘  │
   │                                     ▐ rail  │  ← the toolbar
   └─────────────────────────────────────────────┘

   canvas size = window.innerWidth x window.innerHeight
   what scrolls = the document itself
```

### 4b. Framed (the harness): a demo rig for prototypes

```
   window
   ┌─────────────────────────────────────────────┐
   │        ┌── device shell ──┐                 │
   │  card  │  ┌────────────┐  │  card           │
   │  ▐▐▐   │  │  <iframe>  │  │  ▐▐▐            │
   │        │  │  prototype │  │                 │
   │        │  └────────────┘  │           ▐rail │
   │        └──────────────────┘                 │
   └─────────────────────────────────────────────┘

   canvas size = the device's screen (390 / 834 / 1440)
   what scrolls = an element inside the iframe
   requires SAME ORIGIN, or scroll position cannot be read
```

**Why both exist:** a real site sends `X-Frame-Options` and refuses to be framed
at all, so the harness can never review one. The harness is for prototypes you
serve yourself, where the phone bezel genuinely matters because a reviewer
judging something *on a phone* is judging it against the thing.

**How the layer copes with both:** it touches its frame in only three places
(two reads of `contentDocument` and a `load` listener). The embed passes a shim
whose `contentDocument` is `document`, and builds the boxes itself.

---

## 5. The note

Everything else in this document is in service of this object. It is the
interface: whatever is on the other end, a tracker or an agent or a person
reading a webhook, gets this and nothing else.

```jsonc
{
  "id": "nmtyjvlouroaw",      // stable, generated in the browser

  // ---- what it says -------------------------------------------------------
  "text":   "Nobody knows what this means. Say what it actually does.",
  "tag":    "copy",           // a label, from the host's list
  "by":     "Priya",          // who wrote it
  "byId":   "Qm3x…",          // which browser wrote it. Random, kept in that browser
  "kind":   "note",           // note | decision
  "status": "open",           // open | done | archived
  "created": 1789227534990,
  "updated": 1789227580213,   // THE MERGE KEY. See section 6b.

  // ---- where it is --------------------------------------------------------
  "screen":  "/checkout",     // what the app calls this screen
  "variant": "desktop",       // which picture: dataset, locale, or device
  "build":   "0709b52",       // WHICH BUILD it was said about
  "x": 0.41, "y": 0.62,       // fractions of the canvas, not pixels
  "sy": 900,                  // the scroll position it was made at
  "fixed": false,             // true = on chrome, does not scroll with content
  "side": "left",             // which gutter its card prefers

  // ---- what it is POINTING AT ---------------------------------------------
  "target": {
    "hook": "[data-testid=\"pay-now\"]",  // best: survives a redeploy
    "path": "body > div:nth-of-type(1) > main:nth-of-type(1) > ...",
    "tag":  "button",
    "cls":  "buy faint",
    "text": "Pay now",
    "html": "<button class=\"buy faint\">Pay now</button>",
    "w": 128, "h": 46,
    "ox": 0.53, "oy": 0.79    // where WITHIN the element
  },

  // ---- extras -------------------------------------------------------------
  "strokes": [ ... ],         // freehand, arrow or circle. The stroke IS the note
  "shots":   [ "data:image/jpeg;base64,..." ],   // the automatic picture, and pasted ones
  "agreed":  [ { "by": "Ben", "id": "…", "at": 1789227590000 } ],   // who signed off
  "issue":   { "ref": "ACME-214", "url": "...", "state": "done",
               "closedBy": "the-agent", "closedAt": 1789227580213 },
  "pos":     { "dx": 40, "dy": -12 },   // card dragged out of the way
  "size":    { "w": 378, "h": 239 }     // card pulled bigger
}
```

### The three fields people underrate

| field | why it matters |
| --- | --- |
| `build` | A remark is made against one state of the code and the fix lands in another. Without this, a note that comes back done cannot say whether it is about what you are looking at now, and **the loop quietly lies**. |
| `target.hook` | The only anchor that survives a rename, a reflow *and* a redeploy. Every `data-testid` already in your app is an anchor that will still resolve next year. |
| `updated` | The entire sync model is this one number. See below. |

---

## 6. Data flows

### 6a. Placing a note

```
  reviewer clicks "Add note"
        │
        ▼
  the glass arms (a wash over the page, next click is a pin)
        │
        ▼
  reviewer clicks the thing that is wrong
        │
        ├──▶ ptOf(event)      → x, y as FRACTIONS of the canvas
        ├──▶ anchorAt(x, y)   → is this inside the scroller?
        │                        yes → record sy, fixed = false
        │                        no  → fixed = true (it is on chrome)
        └──▶ targetAt(x, y)   → elementsFromPoint, walk down out of our
                                own overlay, then resolve the element
                                every way there is to find it again
        │
        ▼
  the pin is WRITTEN IMMEDIATELY, before anything is typed
        │   (a crash mid-sentence still leaves the spot)
        ▼
  the composer opens; typing live-saves to localStorage every 600ms
        │
        ▼
  Save  →  note.updated = now  →  localStorage  →  pushed to the store
```

**Why fractions and not pixels:** in the framed harness the device is
transform-scaled to fit the window, so a pixel means nothing. A fraction of the
canvas means the same thing at any zoom.

### 6b. Two people, one page

This is the part with a real invariant in it, so it is worth understanding
properly.

```
  Priya's browser                 the store                 Ben's browser
  ───────────────                 ─────────                 ─────────────
  writes note A
  updated = 100
        │  POST /desktop  { notes: [A], deleted: {} }
        └───────────────────────▶ merge
                                  A is new → keep
                                  rev 4 → 5
                                        │
                                        │  GET /desktop?rev=4
                                        └──────────────────▶ changed: true
                                                             fold A in

  edits A                                                    edits A
  updated = 200                                              updated = 300
        │  POST                                    POST  │
        └──────────────────────▶ merge  ◀─────────────────┘
                                 for each id, KEEP THE NEWER
                                 300 > 200 → Ben's wins
```

**The rule, exactly as the code has it:**

- For each note id, the copy with the **greater** `updated` wins. Strictly
  greater on the server: equal timestamps leave what is already there.
- A POST is a **merge, not a replace**. That is what makes it safe for a client
  to push its whole board without first checking what changed.
- Both ends run the identical rule, so they converge without either being
  authoritative.

**Deletes need tombstones.** Merge-only sync cannot express "this is gone": the
note simply comes back from the other side on the next pull. So a deletion is
recorded as `deleted[id] = when`, and:

> a note loses to a tombstone stamped **at or after** its own `updated`.

```
  note A          updated = 500
  tombstone A     500              →  A is buried (<=, not <)
  note A          updated = 600    →  A comes back: it was edited AFTER the delete
```

Tombstones are pruned after six months, by which time every copy has seen them.

**A trap worth writing down:** deleting the store's files does *not* clear a
board, because it deletes the tombstones too, and any browser tab still open
will push its whole localStorage copy back on the next poll. Clear boards
*through the API*. `test/fresh.sh` does it correctly.

**What does not sync:** the reviewer's own preferences (toolbar position, panel
dock, theme, backdrop, marker colours, which tools are on a note). Those are
per-browser on purpose. Your choice of a dark toolbar is not an opinion about
the thing being reviewed.

### 6c. The issue loop

The proven flow, end to end. This is the part that is different from every other
feedback tool.

```
 1  SAID      reviewer clicks the thing, types one sentence
                  │
 2  CARRIED   the note picks up target, screen and build
                  │
 3  QUEUED    "Create an issue" sets issue.state = "requested"
              and the ordinary board push carries it to the store
                  │        ┌───────────────────────────────────────┐
                  │        │ NO CREDENTIAL IS INVOLVED YET. The     │
                  │        │ page is public; it only queues.        │
                  │        └───────────────────────────────────────┘
                  ▼
 4  FILED     your worker polls  GET /api/<board>/issues
              gets WHOLE notes (not summaries: the caller has to
              find the thing in the source)
              files the ticket with its own credentials
                  │
 5  FIXED     somebody does the work. The commit references the note id
                  │
 6  CLOSED    POST /api/<board>/notes/<id>/done
              { "by": "the-agent", "ref": "0709b52" }
                  │
                  ▼
              status = done, updated = now  →  WINS the merge
                  │
                  ▼
              every open tab picks it up on its next poll and the
              note turns green ON THE PAGE, in the same spot
```

**Push mode vs pull mode.** Pull is what is built and what is drawn above: the
store only queues, and something on your side polls. Push, where Notefix calls
your endpoint the moment a note is raised, is simpler and right when your
endpoint is public and its credentials are scoped. Use pull whenever the tracker
is behind a network boundary or its credentials are identities, which is the
normal case for Jira.

**Why status is pushed and not polled.** Some trackers cannot tell you whether
something was closed. In the system this was first built against, status is
written as an event and reflected in no query at all; a poller would have waited
forever. So the contract is inverted: whoever closes the work says so.

`POST /notes/<id>/done` is:

- **idempotent** (a second call answers `{"already": true}`), so a retry cannot
  double up;
- **timestamp-bumping**, so it beats a browser still holding the note as open;
- **refusing anything URL-shaped** in `by` or `ref`, because that value lands on
  a chip on every reviewer's screen and is not somewhere to accept a stranger's
  link.

**Filing is not notifying.** Against an AI agent this was the difference between
a working pipeline and a silent one: the issue was created correctly and nothing
woke the agent, which was watching for mentions. Treat notify as a separate,
explicit step, and **never let a notify failure re-file**, or you get a duplicate
every poll interval forever.

### 6d. Deep links

```
  https://staging.acme.com/checkout?note=nmtyjvlouroaw
                                    └──────┬─────────┘
                                           │
     the layer looks the note up, switches to its screen (and its
     device, in the harness), scrolls the content to it, and opens
     its card with the markup showing
```

Every outbound integration should carry one. It is what turns "the header is too
tight" in a chat thread into something anyone can act on.

---

## 7. How a mark stays put

The hardest problem in the product, and the one that is not finished.

### What happens today

```
  at drop time                          at read time
  ────────────                          ────────────
  x, y      fractions of the canvas  →  multiply by the canvas now
  sy        scroll position          →  offset by (sy - scrollTop now)
  fixed     on chrome?               →  if true, ignore scroll entirely
  target    every way to find the    →  re-resolved on a real page, see below
            element again
```

That is the framed harness. **On a real page** a note is kept against the page
instead: the element it was dropped on is found again by `target.path`, and the
mark goes back to the same spot inside it (`ox`, `oy`). Where the path finds
nothing, it falls back to the page's own coordinates.

A **content-anchored** mark (`fixed: false`) travels with the content it was
drawn over. A mark on a header or a tab bar is `fixed` and stays put. The layer
decides which by asking whether the drop point was inside the scrolling element.

A **drawing is not a separate kind of thing**. The stroke *is* the note and the
pin beside it is its handle, so jump-to, done, export and the leader line all
work on a drawing without knowing it is one.

### What is not finished

**Re-anchoring across a redeploy.** The note records a hook, a structural path,
the tag, the text and the outerHTML, but only the path is used to find the
element again. The path starts at the nearest `data-testid` or `id`, so it
survives a lot; a redesign without those can break it. The intended behaviour is
to try each strategy in order and, when all of them miss, say so out loud rather
than quietly drawing the note somewhere wrong.

**The target is the leaf, not the thing.** Clicking a bar in a chart records the
`<i>`. Nobody means the bar; they mean the chart. The target needs the ancestor
chain so whatever acts on the note can pick the level the sentence is about.

**A DOM pointer is not a source pointer.** Going from `i:nth-of-type(9)` to
`app.css:123` is a search. That works on four files and not on four thousand. A
build under review can afford to emit source hints (a Vite or Babel plugin
stamping `data-sn-src="Chart.tsx:41"`), which turns the first step from a search
into a lookup. Highest-value addition on the list.

---

## 8. Where data lives

| what | where | shared? | survives? |
| --- | --- | --- | --- |
| notes | `localStorage` **and** the store | yes, through the store | yes |
| the reviewer's name | `localStorage`, inside the notes record | no | yes |
| preferences (dock, theme, colours, tools) | `localStorage` | **never** | yes |
| which card is open | memory only | no | no |
| pictures on a note | inside the note itself, as data URIs | yes | yes |
| accounts, projects, people, sites | the server's database | no | yes |
| keys for trackers and Slack | the server's database, encrypted with `vault.key` | **never** | yes |

**On a real page every new note gets a picture by itself**: the page drawn again
from its own DOM and styles, with the marker on it (`pictureOf` in
`notefix.js`). It is not a screen capture, so it asks for no permission and
shows nothing but the page. Field values somebody typed are not in it, and
neither are images the page loads, because an SVG drawn as an image loads
nothing. It needs `img-src data:` in a strict policy.

**Screenshots are downscaled hard** (1200px longest edge, JPEG quality 0.72, 3
per note) because everything on a note travels: through localStorage, where the
layer stops accepting more at 3.2MB, and through a whole-board POST into
everybody else's browser.

**Boards.** One board per document under review. A prototype and its site map
are two separate rounds of notes and must not share a notebook. In the embed the
board defaults to the page's path, so two pages on one site do not collide.

---

## 9. The store API

One stdlib Python file. It should stay that cheap to run: **the store being
trivial is a feature**, because it is what lets somebody host this next to a
staging build without thinking about it.

| method and path | what it does |
| --- | --- |
| `GET /health` | `{ok, boards}` |
| `GET /<board>` | the whole board |
| `GET /<board>?rev=N` | `{changed: false}` if the client is already current |
| `POST /<board>` | **merges** the posted notes and tombstones, returns the merged board |
| `GET /<board>/issues` | the queue: every note whose `issue.state` is `requested` |
| `POST /<board>/notes/<id>/done` | the return leg: close one note from outside |

That is the heart of it. `packages/store/README.md` has every endpoint. A
project's notes are the same calls under `/api/p/<project>/`, answered only for
the project's own sites.

Boards are a **fixed list** declared up front (`NOTES_BOARDS`), not a wildcard
and not created on demand, so a typo in a tag is an error and not a new, empty
board. In a project, a page's board is made with its first note.

Clients poll `GET /<board>?rev=N` every ten seconds. That costs one small
response when nothing has changed.

---

## 10. Use cases and workflows

### A. Design review on a staging build (the main one)

```
  Mon 10:00  dev pastes the tag into the staging layout, once, forever
  Mon 14:00  designer walks the checkout flow, leaves 9 notes
  Mon 14:30  pastes the normal staging URL into Slack
  Mon 14:35  dev opens it. INSTALLS NOTHING. Sees the notes on the page.
             Marks two as decisions, sends four to Jira
  Thu 16:00  fixes ship; the notes go green on the page by themselves
  Thu 16:10  designer reloads staging and checks the five that are left
```

The step that makes or breaks this is **14:35**. Every tool of this kind dies at
the moment the second person has to install something.

### B. Client sign-off

Notes flagged as **decisions** record a call two people made. They never count as
outstanding work and are never cleared. Half the value of a walkthrough is the
record of what was settled, and "we agreed the tab bar stays" is worth more three
months later than any of the bugs.

The `agreed` array is who signed off.

### C. Prototype walkthrough (the harness)

Serve a clickable prototype yourself, review it in a phone, tablet or browser
shell. Notes are stamped with the **device** they were taken on, and a note taken
on another device shows in the panel with a chip rather than on the glass,
because a mark at `x: 0.62` is over the sidebar at one width and over the content
at another.

### D. Note to fix, with an agent

The proven one. The agent polls the queue, reads `target` and `build`, opens the
code, proposes a diff, and closes the note through the return leg. The reviewer
lands back on the same pin and sees the change.

This works because the note carries a pointer, not a paragraph.

### E. Two people, no server

`localStorage` plus **export and import**. Import *merges*: it adds what this
browser has not seen and keeps whichever copy of a shared id was edited last. Two
people can swap files and converge without anything running.

---

## 11. Security and trust

### The one rule

> **The page is public. Anything it holds, anyone who opens it holds.**

Every design decision below falls out of that.

| concern | where it stands |
| --- | --- |
| tracker credentials | **never** in the browser. The relay holds them, on the private side |
| a project's notes | answered only for the project's own sites, and to members only unless the owner lets guests in. What each person may change is decided on the server |
| a board | **no authentication.** It sits behind whatever already guards the staging build: basic auth, a private network. Never on a public page |
| saved keys | encrypted in the database; `vault.key` unlocks them and belongs in a separate backup |
| what reaches other reviewers | note text, labels, images, and `issue.ref`. `ref` and `by` on the return leg **refuse anything URL-shaped**, so the endpoint cannot be used to inject a link into somebody's walkthrough |
| the page's own data | Notefix reads the DOM. A new note carries a picture of the page, so a project is as sensitive as the pages it is about. The writer can take the picture off |
| XSS through the tag | the embed's host config takes **functions**, never strings to evaluate. A tag that runs strings off the page is an XSS hole wearing a feature's clothes |
| body size | capped at 16MB per board POST |

### Content Security Policy

Any site worth the name sends one, and it decides the install. A real example:

```
script-src 'self' https://www.google.com https://www.gstatic.com;
connect-src 'self' blob: wss://example.com;
frame-ancestors 'self'
```

Read in order:

- `script-src 'self'` → **a tag pointing at anybody's CDN is blocked.** Silently:
  the page looks perfect and the notes never appear.
- `connect-src 'self'` → the store must be **a path on the same origin**, which
  is why the embed's `data-api` takes `/api` and not a full URL.
- `frame-ancestors 'self'` → the harness is refused outright, which is why the
  embed exists.

**For a board, self-hosting the four files satisfies all three without the site
changing a single header.** For a project, the site adds the Notefix server's
address to `script-src`, `style-src` and `connect-src`. Either way, pictures on
notes need `img-src data:`.

---

## 12. Installing it

**On a server with accounts**, the project page gives you the tag, and the server
hands out the files: see the guide at https://docs.notefix.app/server.html. The
rest of this section is the setup without accounts.

Put four files in one directory on **your own origin**:

```
notefix-embed.js      the loader, the only file the tag names
notefix-embed.css     the boxes it builds
notefix.js            the layer
notefix.css           the layer
```

Then one tag, near the bottom of the page, like any analytics snippet:

```html
<script src="/notefix/notefix-embed.js"
        data-project="Acme staging"
        data-api="/api"></script>
```

| attribute | meaning |
| --- | --- |
| `data-project` | what to call this in the UI. Defaults to the page title |
| `data-api` | where notes are shared. **A path, not an origin.** Omit it and notes stay in this browser |
| `data-board` | which notebook. Defaults to the page's path |
| `data-theme` | `light` or `dark` |
| `data-mobile-breakpoint` | below this the layer lays itself out for a phone. Default 560 |
| `data-phone` | `off` to hide it on phones instead |

For anything a `data-` attribute cannot carry, set `window.NotefixConfig`
*before* the tag:

```html
<script>
  window.NotefixConfig = {
    createIssue: function (note, api) { /* ... */ },
    screen: function () { return myRouter.currentRouteName(); }
  };
</script>
```

**Put it on staging only.** It is one tag, so it is on the builds you choose and
absent everywhere else. There is nothing to turn off in production because it was
never shipped there.

---

## 13. Connectors

A tracker is a module in `packages/connectors/trackers/` with an `Adapter`:

```py
configure()             # read settings, check the key, say what is wrong
create(note, ctx)       # file it; returns {ref, url, ext}
status(ext)             # 'open' or 'closed'
find(note_id)           # optional: a ticket already made for this note
attach(ticket, shots)   # optional: the note's pictures
```

`runner.py` does everything else: claiming, retrying, never filing twice, and
closing the note when the ticket closes. It **polls** the tracker, so nothing on
your side has to be reachable from the internet. The same adapters serve
projects, where the server runs them.

### Jira

- Create: `POST /rest/api/3/issue`. Auth is Basic with an email plus API token,
  or OAuth for per-user attribution.
- **The description is not a string** in API v3. It is Atlassian Document
  Format, a JSON tree. Sending markdown gets you literal asterisks.
- Attachments need the `X-Atlassian-Token: no-check` header.
- **Coming back:** Jira has a real status field, and every status belongs to a
  category. Done is the *done* category, whatever the column is called.

### Trello

- Create: `POST /1/cards` with `idList`, `name`, `desc`, plus key and token. The
  whole API is query parameters and you will have a card in an afternoon.
- **Trello has no status.** A card is not open or done; a card is *in a list*.
  So the return leg watches for a card moving into whichever lists that team
  decided mean finished, and **which lists those are has to be configured**. Get
  it wrong and notes either never close or close the moment somebody drags a
  card to In Progress.

| | Jira | Trello |
| --- | --- | --- |
| creating the ticket | fiddlier | easy |
| knowing it is done | a real status field | you watch lists, and lists are opinions |
| configuration | project key, issue type | board, list, **and which lists mean done** |

For anything else, the **agent** adapter hands each note to a program or an
address of your own: `packages/connectors/agents/` has ready-made ones.

---

## 14. Where this honestly is

**Proven, in production:** the layer; the shared store; the adapter model; deep
links; device-scoped notes; one pull-mode connector end to end, including an
agent that read a note, opened the code, proposed a diff and closed the note.

**Built and tested since:** the embed, so it runs on an ordinary website with one
tag and no frame; accounts, projects, invitations and guests; GitHub, Jira,
Trello, Slack and email from the dashboard; notes handed to an AI agent.

**Not built:**

- finding a note's element again after a redesign that breaks its path (the
  biggest one)
- photos and other images in the automatic picture
- style isolation. The layer survives a hostile page because its CSS is entirely
  `.rv-` prefixed, not because it is isolated. A closed shadow root is the real
  answer

---

## 15. Glossary

| term | meaning |
| --- | --- |
| **the layer** | `notefix.js` + `notefix.css`. The product |
| **the embed** | the one-tag loader that mounts the layer on a real page |
| **the harness** | the demo rig: device shells around an iframe |
| **the store** | the small service holding notes, one board per document |
| **project** | one site or product on a server with accounts: its notes, people, sites and connections |
| **board** | one notebook, one document under review. In a project, one page |
| **canvas** | the coordinate space marks are measured against |
| **screen** | what the app calls the page you are on |
| **variant** | same screen, different picture: a dataset, a locale, a device |
| **content-anchored** | a mark that travels with the content when the page scrolls |
| **fixed** | a mark on chrome, which does not move when the page scrolls |
| **decision** | a note recording a call two people made. Never counts as outstanding |
| **tombstone** | a record that a note was deleted on purpose, so it cannot come back |
| **the return leg** | the call that closes a note from outside when the work is done |
