# The embed

*This page is about the setup without accounts, where the files are copied onto
the site. A Notefix server hands out the same files under `/v1/`, and the
project page gives you the tag.*

**Notefix on a page, rather than around one.** One tag, no frame, no harness.

```html
<script src="/notefix/notefix-embed.js"
        data-project="Acme staging"
        data-api="/api"></script>
```

Try it: `python3 dev.py`, then **http://127.0.0.1:8820/embed/demo.html**

`demo.html` is a plain website that has never heard of Notefix. It is
deliberately hostile in the ordinary ways: a global reset that resets buttons
too, a sticky header at `z-index: 1000`, its own serif font on everything, and
**the document itself scrolls** rather than a box inside it.

---

## Why this exists

The harness frames somebody's prototype and draws on the glass in front of it.
That is a demo rig, and it cannot review a real site: a real site sends
`X-Frame-Options` and refuses to be framed at all.

So the same layer runs **in** the page instead. That turned out to be a small
change, because the layer barely touches its iframe: two reads of
`contentDocument` and a `load` listener. Everything else is geometry inside boxes
this file can build just as well.

---

## The tag

| | |
| --- | --- |
| `data-project` | what to call this in the UI. Defaults to the page title |
| `data-api` | where the notes are kept for everyone. **A path, not an origin.** Omit it and notes stay in this browser |
| `data-board` | which notebook. Defaults to the page's path, so two pages do not share one |
| `data-pictures` | `off` stops a new note getting a picture of the page by itself |
| `data-theme` | `light` or `dark` |
| `data-mobile-breakpoint` | below this the layer lays itself out for a phone: toolbar along the bottom, All notes as a sheet up from it. Default 560 |
| `data-phone` | `off` to hide Notefix on phones altogether instead |
| `data-issues` | `queue` to send **Create an issue** to the store's queue, where `packages/connectors/runner.py` files it in GitHub, Jira or Trello and keeps the note in step with the ticket. Needs `data-api`. A `createIssue` in `window.NotefixConfig` wins over it |
| `data-docs` | Where Settings and the "nothing connected" messages send people to set up a connection. Unset means https://docs.notefix.app/; `off` removes the links |
| `data-rail` | `pinned` to start with the toolbar on screen. By default it tucks off the right edge until reached for. Either way the pin at its top is the reviewer's to change, and their choice is remembered. `fixed` keeps it on screen with no pin |

## Self-host it. This is not a preference

Put all four files in one directory on **your own origin** and point the tag
there:

```
notefix-embed.js     the loader, the only file the tag names
notefix-embed.css    the boxes it builds
notefix.js           the layer
notefix.css          the layer
```

Any site that takes itself seriously sends a Content Security Policy.
sensebuilding.com, picked at random as a real example, sends this:

```
script-src 'self' https://www.google.com https://www.gstatic.com;
connect-src 'self' blob: wss://sensebuilding.com …;
frame-ancestors 'self'
```

Read it in order:

- `script-src 'self'` means **a tag pointing at anybody's CDN is blocked**. Not
  broken visibly, just blocked: the page looks perfect and the notes never
  appear, which reads as "this product does not work" rather than "this needs
  one header changed".
- `connect-src 'self'` means the note store must be **a path on the same
  origin**, which is why `data-api` takes `/api` and not `https://notes.…`.
  Put the store behind a path on the site's own server.
- `frame-ancestors 'self'` is the harness being refused outright, which is the
  whole reason this package exists.

Self-hosting satisfies all three without the site changing a single header.
(Pictures on notes also need `img-src data:`.) It
is also the version that leaks nothing to a third party, so it is the one to
recommend even where the CSP would have allowed the other.

The loader says all of this in the console if the files fail to load, because a
silent CSP block is the single most misleading failure this thing has.

---

## Two bugs this found immediately

Both were invisible in the framed version and both would have been fatal on a
real site. They are the reason to build the plain demo page rather than trust
that it would work.

**Clicking the note you were writing closed it.** The layer puts a listener on
the app's document so that going back to driving the app puts the open card
away. Around an iframe that document contains nothing but the app. On a page,
that document is *this* one, so the listener saw every click the layer's own UI
received. Fixed by asking the stage and the toolbar whether the click was
theirs, rather than matching class names the layer does not own.

**Every note recorded the overlay instead of the thing under it.** Resolving
what a mark points at used `elementFromPoint`, and in-page the layer's own glass
is between the pointer and the page. Every note came back pointing at
`.rv-pin-layer`. Fixed with `elementsFromPoint` and a walk down out of our own
furniture. In a framed host the first hit is already the app, so the loop ends
immediately and nothing changed there.

---

## What it does to your page

Nothing. It never edits, submits, messages or wraps anything. It adds one
`position: fixed` box that takes no clicks, and four files' worth of `.rv-`
prefixed CSS.

The one thing it does touch is `<html>`, which gets `data-sn-*` attributes for
the reviewer's own display preferences, and an `.rv-phone` class below the
mobile breakpoint, where the toolbar moves to the bottom of the screen and
All notes becomes a sheet. `data-phone="off"` on the tag hides Notefix on
phones instead, and then the class is `.rv-off`.

---

## Not done yet

- **Shadow DOM.** The layer's CSS is fully `.rv-` prefixed with two
  `!important`s in 1,700 lines, which is why it survives a hostile reset at all.
  It is still not isolation. A host rule specific enough will get in, and a
  closed shadow root is the real answer.
- **Anchoring across a redesign.** A note finds its element again by its path,
  which starts at the nearest `data-testid` or `id`. When that misses it falls
  back to the spot on the page; the other ways it records are not tried yet.
- **The target is the leaf.** Clicking a table cell records the `<td>`. Often
  the person meant the row, or the table.
- **Authentication on a board.** None: anyone who can load the page can write a
  note. A project on a Notefix server has sign-in.
- **Single-page apps.** `screen` is the path, read fresh each tick, so a router
  that changes the URL works. One that does not will put every note on one
  screen.
