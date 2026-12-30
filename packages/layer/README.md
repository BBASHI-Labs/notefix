# The layer: a walkthrough layer for anything in a frame

Pins, freehand markup, cards parked in the gutters, and an "All notes" drawer,
for **any page you can put in a same-origin iframe**. A prototype is the obvious
one and it is what this was built for, but nothing in here knows what it is
looking at: a staging build, the live product, a landing page, a dashboard, a
document. The same-origin part is the only real limit. Cross-origin, the layer cannot read
how far the page has scrolled, and every mark falls back to fixed.

Two people sit in front of a screen. One drives, the other points at things.
This is the layer that catches what they say, keeps it against the exact spot on
the screen it was said about, and survives the browser being closed.

**The page is never edited and never messaged.** Nothing in here calls into
the app, and the app does not know the layer exists. That is the whole design: a
page you cannot modify (a client's, a colleague's, a build artefact) works
just as well as one you can.

> **Provenance.** This file is the reconciliation of two vendored copies that
> had diverged. One had grown server sync, reviewer identity and tombstones;
> the other custom per-note actions, deep links and a scroll-container finder
> that survives a router keeping old screens mounted. Both sets are here. If you
> are comparing against an older `review.js`, that is the difference, and the
> global is now `Notefix` (with `Review` kept as an alias so an existing
> harness can adopt this file unedited).

---

## Install

Copy this folder next to your harness page. Two files, no build step, no
dependencies.

```html
<link rel="stylesheet" href="notefix/notefix.css">   <!-- BEFORE your own CSS -->
...
<script src="notefix/notefix.js"></script>
<script>
  var review = Notefix.mount({
    frame:    document.getElementById('app'),        // the <iframe>
    viewport: document.getElementById('viewport'),   // the box the iframe fills
    stage:    document.getElementById('stage'),      // positioned; holds the phone
    toolbar:  document.getElementById('tools')       // where the buttons go
  });
</script>
```

`notefix.css` goes **before** your stylesheet so that anything you write beats
it. Every class is prefixed `rv-`, so the only thing that can collide is a
token, and every token has a fallback.

That is the whole of tier 0, and it already gives you pins, drawing, cards, the
drawer, labels, filters, decisions, sign-off, export and import. What it does
not give you is screen names or jumping between screens, because nothing has
told it there is more than one screen. See **The adapter** below.

---

## The four hooks

| Hook | What it must be |
|---|---|
| `frame` | The `<iframe>`. Same origin, or the layer cannot read the scroll position and falls back to treating every mark as fixed. |
| `viewport` | The element the iframe fills, exactly. Pins and ink are absolutely positioned inside it, so its box IS the app's canvas. Needs `position: relative` (or absolute/fixed). |
| `stage` | A positioned ancestor big enough to hold the phone and both gutters. Cards and leader lines are placed against it. |
| `toolbar` | Anything. The buttons are appended to it. Give it `display: contents` and they join your own toolbar row as if you had written them there. Four 40px icon squares and a sync dot: see below. |

Two more are worth passing if you have them:

- **`device`** is where leader lines stop. Defaults to `viewport`. Pass the
  outer phone shell so lines end at the metal rather than crossing the glass.
- **`veil`** is a loading cover. The layer shows it, with a message, while a
  cross-screen jump reloads the frame. Add `gone` to hide it in your own CSS;
  the layer removes that class and puts the class back is your job on `load`.

---

## The adapter

Everything that knows about *your* app lives here. All three are optional.

```js
adapter: {
  // Which screen is showing? Any string. Same string means same screen.
  screen: function (frame) { … },

  // Extra context to carry on the note, handed back to goTo(). Optional.
  context: function (frame) { return { tab: …, jobId: … }; },

  // Put the app on note.screen. Optional: without it, notes on other screens
  // are listed but not clickable, and the "go to" button does not render.
  goTo: function (note, h) { … },

  // Which element scrolls. Optional: the default asks what is painted at the
  // centre of the viewport and walks up to the first box that scrolls.
  scroller: function (frame) { … }
}
```

### Variants: when one screen has several datasets

A pin is anchored to a place on a screen. If your prototype can show *different
data* behind the same screens (demo scenarios, a seeded account, a locale) then
the same coordinates are a different picture, and a note written against one is
misleading over another.

`adapter.variant(frame)` returns which dataset is loaded. Notes are stamped with
it and only drawn on the glass when it matches. They are never hidden from the
drawer: they get their own group and a dashed chip, and `goTo` is handed the
note so it can switch datasets before navigating.

```js
variant: function (f) { return loggedIn(f) ? currentScenario(f) : ''; },
variantName: function (id) { return NAMES[id] || id; }
```

**The empty string means "applies to every variant"**, and it is what you should
return when no dataset is loaded at all. A note on a sign-in screen cannot be
about data, so it should follow the reviewer everywhere. Notes written before you
added `variant` also carry the empty string, so nothing you already have changes.

Supply nothing and the layer behaves exactly as it did.

### Two worked examples

**An app that persists its UI to localStorage.** Reading the state
gives you the screen; writing it and reloading is a navigation.

```js
screen: function (f) {
  return JSON.parse(f.contentWindow.localStorage.getItem('myapp_v1')).ui.screen;
},
goTo: function (note, h) {
  var w = f.contentWindow, d = JSON.parse(w.localStorage.getItem('myapp_v1'));
  d.ui.screen = note.screen;
  w.localStorage.setItem('myapp_v1', JSON.stringify(d));
  h.veil('Going to ' + h.label(note.screen) + '…');
  f.src = 'app.html?g=' + Date.now();
}
```

**A routed SPA** (expo-router, for example). The URL already says which screen you are
on, so there is nothing to read and nothing to write.

```js
screen: function (f) {
  return f.contentWindow.location.pathname.split('/').pop().replace(/\.html$/, '') || 'index';
},
goTo: function (note, h) { f.contentWindow.location.href = note.screen + '.html'; }
```

`h` carries `frame`, `label(screenId)` and `veil(text)`. The layer closes the
drawer and waits for the app to come back on its own: if `goTo` reloads the
frame, the reveal holds until the new screen has finished painting, then scrolls
to the pin and flashes it.

---

## The toolbar is icons

Four squares and a dot: **pin** (add a note), **pencil** (draw on it), **eye**
(hide the markup), **list** (All notes, with the open count on its corner).

It was words: *Add note*, *Notes*, *All notes*, a tool strip and the reviewer's
name, in a 212px column down the side of the screen, which made the toolbar the
second largest thing on the page after the prototype it exists to annotate. That
is the wrong order, and every one of those labels was read once and thereafter
recognised by its shape. The shapes are what is left; the words are the tooltip
and the accessible name.

**The tooltips are the layer's own**, drawn from `data-tip`, not `title`. A
native tooltip belongs to the browser: it arrives a beat late, in the OS's font,
at the pointer rather than beside the thing it names, which on a rail of
unlabelled squares means the whole affordance arriving in somebody else's
handwriting.

They are **one floating element on `<body>`**, placed by script, rather than a
pseudo-element on each button. `::after` was simpler and it was wrong: a
pseudo-element is painted inside its own element's box, so every clipping or
scrolling ancestor clips the tooltip with it. All notes is `overflow: clip` (a
panel that can be shoved sideways is a panel that looks broken), the settings
sheet scrolls, and a card is 268px wide; tooltips were cut off in all three. The
tip is placed beside the thing it names when that thing is against an edge of
the window, above it otherwise, flipping and clamping so it is always wholly on
screen. Anything in the page with `data-tip` gets one, the harness's own buttons
included.

### The arming bar

The one label that genuinely changes as you work (*what the next click will
do*) is not in the toolbar at all. While a mark is armed, the four tools, the
sentence and a Cancel sit on **the stage**, over the prototype, and go when you
are done.

They have to. The toolbar takes *itself* away the moment you arm, because a
click aimed at the prototype must not be caught by a rail still sliding out. So
the tool strip used to be inside something unreachable for exactly as long as it
was the thing being used.

## Writing a note: a composer, not a form

A box to type in and a line of quiet icons under it (**emoji**, **an image**,
**a label**) each of which opens in the same tray under the text and closes
again. The composer is one row taller than a textarea until it is asked for
something.

It was a form: a labelled name field, a textarea, nine label chips and two
buttons, all on screen the instant a marker landed. Four of those five things are
about *filing* a note and none of them is the note. So the moment that matters
most, where somebody has just pointed at something and is about to say why,
opened with the paperwork.

**The name is one line, once.** It was a labelled field with a hint under it:
*YOU ARE*, a box, and "Your name, then the note". Three lines of housekeeping on
top of a sentence somebody is trying to write. Now it is a quiet
input and a `(?)`, which is where a question belongs. As soon as there is a name
the row never appears again.

### Images

**On a real page every new note gets a picture of it by itself** (`pictureOf` in
`notefix.js`), with a × to take it off. The rest of this is about the ones
people add.

A screenshot is the most useful thing a reviewer can add after the sentence
(*this is what I saw*) and the reason it was not here already is that everything
in this layer travels: through `localStorage`, through a whole-board POST, into
everyone else's browser.

So an image is **downscaled on the way in** rather than stored as it arrived:
1200px on the long edge, JPEG at 0.72, on white so a transparent screenshot does
not come out black. A 4MB phone screenshot becomes about 120KB: a note with a
picture in it, rather than a picture with a note attached. Three per note, and
the layer refuses politely once the board is near what `localStorage` will take.

**Paste works**, because that is how people actually add one. So does the image
button. A thumbnail opens full size on the same modal the questions use.

The store's body cap went from 4MB to 16MB for this, because a board is posted
whole on every push.

## The leader line reaches the marker

A card's line runs to **its pin**, on every device. It used to stop at the edge
of the device whenever the cards were parked in the gutters (a phone or a
tablet) on the argument that the pin marks the spot and the line only has to
say which card belongs to it. That argument does not survive a screen with four
markers on it: a line ending at the bezel at roughly the right height points at a
*band* of the prototype, not at a dot. A desktop canvas has no bezel to stop at,
so that one always went all the way, and it is the one everybody finds obvious. Same rule for all three now.

## Glass

The panel and the toolbar are the only two things on screen that are not the
prototype, and they sit **on** it. Solid, they read as a second application that
has arrived to cover the first; at `--rv-panel` (86% and a 22px blur) they read
as something laid over the work, which is what they are. It also keeps a marker
underneath findable while you are reaching past them.

## Settings

Behind the gear in the panel's head, over the list rather than under it: what
you have written and what this notebook *is* are two different jobs.

| Section | |
| --- | --- |
| **You are** | The name that goes on every note. |
| **Where things sit** | The toolbar on any of the four edges; All notes on the left, the right or the foot. Independently: toolbar one side, notes the other. |
| **Look** | Dark or light, and one of nine backdrops for the page, including one built from a colour of your own. |
| **Markers** | What colour a marker is, and what colour a settled one is. Not what colour the *tool* is: see below. |
| **Note tools** | Which icons a note carries, and in what order. |
| **Labels** | Rename them, recolour them, add and remove. |
| **This notebook** | Export JSON, export Markdown, import. |
| **Connected tools** | What this board is connected to, read from the store: the tracker issues go to, Slack and email, each Working, Problem or Stopped. Read only: connections are changed on the server. |
| **About** | Whose this is (`opts.about`), the keyboard, and where the notes actually live. |
| **Tidying up** | Clear finished. |

They used to be a footer: the name, four buttons and a hundred and twenty words
explaining what the row icons did, under the list, every time you opened it,
forever. The icons say what they do in their own tooltips; the paragraph is gone.

**The sections fold.** Nine headings with everything under all of them at once is
a wall, and a wall is what people scroll past rather than read. So each is a
disclosure, and which ones you left open is remembered.

**Reset is per section**, and only where something has actually been changed.
Somebody who spent a minute arranging their toolbar and then made a mess of the
colours should be able to undo the colours; a row of Reset buttons against
untouched settings is a row of buttons that do nothing.

**Every section explains itself from a (?)** at the end of its own heading,
right-aligned and at 45% until you point at it. They were paragraphs under the
controls, which everybody reads once and then scrolls past forever, and only
some sections had one.

**Settings closes as well as goes back.** The arrow returns to the list; the X
closes the panel. "I am done with settings" and "I am done with this panel" are
different sentences, and the second was only sayable by going back first.

### Preferences are this browser's, and they are not synced

They live in the same record as the notes, so `localStorage` keeps them. But
`syncPayload()` sends notes and tombstones and nothing else, so they never reach
the board. That line is deliberate: **where your toolbar sits is yours**, and a
colleague opening the same URL should not find it moved because you like it on
the left.

Labels are the arguable one. They are a shared vocabulary (two people filtering
by *Copy* should mean the same thing) so renaming one renames it **only for
you**, and the ids that notes actually carry never change, which is why the
rename lands on every note at once and survives a colleague's spelling. A
board-wide label set needs the store to carry more than notes; that is a separate
job, not done yet.

### About, and the two questions worth answering properly

`opts.about = { by, url, name, line }`. The host's, because the layer is the
thing being dropped into somebody else's page and the page knows whose it is.

Two buttons sit under it. **Keyboard** is a table of the shortcuts, in a dialog,
because a table does not fit in a line of grey text. **Where these notes live**
is the question somebody's client asks, and the honest answer is short: this
browser, the board this page is pointed at (named, not implied), and images
stored inside the note so they travel with it. No analytics, no third-party
requests, and the page in the frame never messaged or modified.

### Four words on `<html>`

Everything positional is applied by stamping the root element and letting the
stylesheets decide what it means:

```
data-sn-rail    top | right | bottom | left     where the host's toolbar lives
data-sn-panel   left | right | bottom           where All notes lives
data-sn-theme   dark | light
data-sn-bg      a backdrop name
```

`notefix.css` reads the last three; the **harness** reads `data-sn-rail` and
`data-sn-bg` and draws its own rail and its own page. A layer that positioned the
host's toolbar, or painted the host's background, would be a layer with opinions
about somebody else's product. A host that wants a fifth backdrop adds one CSS
rule and tells this file nothing.

## The tools on a note

One registry, `TOOL_SPECS`, used by the card and by the drawer row, in the order
the reviewer asked for. It was two hand-written lists that had to be kept in step
and had already drifted: the row could jump to a note and the card could flip
sides, and neither could do the other's trick.

Each tool declares **where it makes sense**. Jumping to a note from the card you
are reading it on does nothing; flipping a card to the other gutter means nothing
in a list. The settings only offer a tool where it applies, and say so on the row.

Two are **gone**, not hidden: *move to the other side* (a card drags anywhere on
the stage and the drag is remembered, so mirroring it to the other gutter is a
worse version of something better) and *show me this one* in the list (the whole
row already is that button). A preference for either would have been a setting
for a thing nobody wanted.

## Create an issue

**The point of the whole thing.** A note is worth writing because somebody is
going to fix what it is about, and the gap between those two is where review
notes go to die: a screenshot in a thread, a list nobody opens again.

The layer owns the seam and the record of it; the host owns the connector:

```js
adapter.createIssue = function (note, api) {
  // api.done({ ref: 'PK-214', url: 'https://…' })   it worked
  // api.fail('the tracker said no')                 it did not
  // api.label(screenId) → the words this layer uses for a screen
};
```

The note keeps `{ ref, url, at, by }` and **nothing else**. A reference is small,
it travels with the note through the store into everybody else's browser, and it
means the button becomes the way back to the thing it made. What the issue *says*
is the connector's business, not this file's.

With nothing wired up the button says so and offers to show you where. It does
not pretend. `packages/harness/frames/desktop` wires a **stub** that invents a
reference and announces that it filed nothing real, so the shape of the round
trip is visible end to end: the button, the wait, the reference landing on the
note, and the note carrying it to everyone else.

## The marker's colour is not the tool's colour

A marker with something outstanding on it, and one that is settled: amber and
green by default, and **both are settings**. Amber on amber is a real prototype:
a warning banner, a hazard stripe, a brand that got there first. A marker that
vanishes into the thing it is marking is not a marker.

`--rv-note` and `--rv-done` are therefore **only what a mark is**: the pin, the
ink, the leader line, the wash while you are placing one, the number on it. The
tool's own controls run on `--rv-accent` (and `--rv-ok` for a switch that is on
or a board that is saved), which hold still.

Getting this half-right is worse than not doing it: after the first pass the
send button, the armed toolbar, the chosen segment in every settings row and the
toggles were *still* reading a marker token, so choosing a marker colour
repainted the settings sheet you were choosing it in. The test now snapshots
every control in the sheet, the rail and the panel head, changes the marker
colour, and fails if a single one of them moved.

They were one token, and the moment markers became a setting that stopped being
tenable: choosing a colour for *something to look at* repainted the send button,
the armed toolbar, the toggles and every focus ring with it, as though the whole
application were a marker.

The number written on a marker computes its own contrast, because a numbered pin
in white on a yellow dot is not a numbered pin. The leader lines read the tokens
rather than carrying a copy of them, so a line always matches the marker it ends
on.

## Who said it

The layer itself knows no accounts (a Notefix server adds them around it) and
there is not going to be an avatar upload, so the face is made out of the only thing there is: the name. Initials, and a hue
picked from the letters, so the same person is the same colour on every note in
everybody's browser with nothing stored and nothing fetched.

**The face or the name, not both.** They sat side by side at first, which is the
same information twice in a byline with ten words of room. The initials *are* the
name; the whole name is on the avatar's tooltip for the times two people in a
review share them.

## A note looks the same wherever it is

A card on the stage and a row in the list are **one layout**:

```
[3] [copy]                       ✓ ✎ ⚑ ▣ ▤ 🗑     what it is, and what you can do to it
The stat row wraps awkwardly at this width.       the note, with the whole width
HA · 12 Sept                                      who and when
```

The head carries the number and the tools; the note has the width underneath;
the byline says who wrote it and when. In the list the face is tucked under the
corner of the number rather than set beside it, one mark rather than two circles
in a row.

They were not one layout. The tools were in the card's head and at the foot of a
row, which is one set of controls in two places: a reviewer who learns where the
bin is on a card has learned nothing about the list.

**The note gets the width.** Six icons in a column beside the text cost 150px of
a 380px panel, so every note wrapped at about half the width it had: three
ragged lines beside six buttons nobody was reaching for. It now gets 94% of the
row.

Two arrangements that did not work, on the way:

- **An overlay on hover.** Gives the text the full width and then covers the end
  of the sentence on exactly the rows short enough to read at a glance.
- **Hiding them until hover.** A list you scan should not have to be poked to
  show what it can do.

So they are always there, at half strength at rest and full strength on the card
or row the pointer is on.

## Search

In the panel, under the filters. It matches the note's words, its author, its
label and the screen it is on. Not ids and not dates, because nobody searches
for those and matching them turns a search for "1" into every note written in
January.

It **narrows what the filters have already let through** rather than reaching
past them. Two controls that each ignored the other would produce a list nobody
can explain: *Open* selected, and an archived note in it because its text
matched.

## Asking, and saying

`confirm()` and `alert()` are gone. They are the browser's, not this thing's: a
grey slab pinned to the top of the window, in a typeface from somewhere else,
that freezes the page (this layer's sync timer included) until it is
dismissed. Deleting a note for everyone deserves a better sentence than that, and
the sentence deserves to be in the same room as the note.

| | |
| --- | --- |
| **A dialog** | For questions. Deliberately modal, unlike All notes: there is nothing else to do until it is answered. Escape cancels, Enter confirms, the keyboard lands on the action you came for, and the irreversible button is the red one. |
| **A toast** | For what just happened, and for the one action worth taking back. |

The toast exists because of a specific hole. Marking a note **done** in an Open
list removes the row, so the one thing the reviewer just did was the one thing
with nothing left on screen to show for it. The only evidence was a number in a
badge going down. Now the row shows it first and leaves afterwards: the tick fills in,
the text strikes through, the row collapses out of the list, and the toast
carries the undo, because by then the row it would belong to has gone.

## Motion

Two curves and no long ones. `--rv-ease` decelerates hard into its resting place,
the way something being put down does; `--rv-spring` overshoots by a hair for
things that *arrive*: a card, a tooltip, the badge. Everything used to be
`.15s ease`, which is the default in every sense: fast enough to read as a jump
and shaped so it starts and stops at the speed it travelled.

Nothing here is long enough to wait for. The difference between 150ms and 240ms
is not a delay. It is whether the eye saw the thing move or found it already
moved.

Override `--rv-ease`, `--rv-spring` or any duration on `:root`.
`prefers-reduced-motion` turns the lot off.

## One card at a time

**Turning notes on turns on the MARKERS.** A card is the answer to clicking one.

Every note on the screen used to get a card, stacked down both gutters. That
turns a walkthrough carrying twenty notes into twenty paragraphs of somebody
else's opinion parked around the prototype, and the prototype is the thing you
came to look at. The markers say where the remarks are; you ask for the ones you
want.

| | |
| --- | --- |
| **Open** | Click a marker. Clicking another swaps the card rather than stacking a second. |
| **Close** | Click the same marker again, press `Esc`, or go back to clicking the prototype. |
| **Where it opens** | `cards: 'gutter'` parks it beside the device, right when the device sits in the middle of the page with margin either side. `cards: 'anchor'` puts it next to its own pin, which is what a full-bleed canvas needs: there is no *beside*, and a card flung to the screen edge is pointing at something a thousand pixels away. |
| **Opens by itself** | A note you have just dropped (you are about to write it) and a note arrived at by `jumpTo`, since a deep link that lands on a dot has not answered "which one?". |

Which card is open is **this session's business, not the note's**. It is not
stored and it is not synced: a fresh page opens with markers and no cards.

Clicking the prototype closes the open card. The app is still never messaged: that
listener only observes, exactly as the scroll listener already did. But a card
left open over a screen the reviewer has moved on from is precisely the clutter
this is for.

**All notes does not close when you touch something else**, and it is a side
panel rather than a modal. There is no scrim, so the page in the frame keeps
scrolling and clicking beside it. It is a list you work *from*: read a note, look at the
thing it is about, come back to the next one. That includes **clicking a note in
it**, which used to shut the panel you were working in; the cards lay out inside
what the panel leaves rather than underneath it. The toolbar button, the X and
`Esc` close it; nothing else does.

**A marker you have just dropped can be taken back.** Its editor carries a
*Discard* beside Save, with no confirm behind it: a click that landed two rows
too low is not somebody's work yet, and a dialog asking whether you meant to undo
a mistake is the second mistake in a row. Everything older is deleted from its
own tools, where the confirm says *for everyone*. Saved notes do not offer it.

**The reviewer's name is asked for in the note itself** the first time, and lives
at the foot of the drawer after that. It had a row in the toolbar too, which in a
212px rail is two rows spent on something typed once. Every remount left another
copy of it behind.

## The marker's two sizes

A pin sits **on** the prototype, over the very thing it is asking about. So at
rest it is a dot: enough to say *something is here*, little enough to leave the
screen readable. Point at it and it grows into a numbered marker you can read
and aim at.

Then it **hands off**. Once its card is on the stage (which now means once you
have clicked it) the card is carrying the note: the number, the text, the tools.
So the pin gets out of the way again while you read it. While nothing is open it
stays big under the pointer, because then it is the only handle there is.

**The paint changes; the target does not.** `.rv-pin::before` is inset by exactly
enough that the hit area is **36px at either size**, so a 12px dot is no harder to
hit than a 27px marker, and the pointer is still inside the pin when it grows
or shrinks under it. It was 27px, which is the painted size of a grown marker and
left a resting dot with about three pixels of margin: you had to land nearly on
its centre for it to grow. 36px is past the ~24px a pointing device needs and
forgiving of a hand that is still moving.

Two things this ran into, both worth knowing before touching pins:

- **There is only one `transform`.** It is already spoken for by the
  counter-scale that keeps a pin legible when the host draws the device small.
  The pin's own size therefore multiplies into it:
  `scale(calc(var(--rv-pin-scale) * var(--rv-pin-grow)))`.
- **A render cannot ask an event.** `renderPins` and `renderCards` build fresh
  nodes, and a pointer that has not moved sends no `mouseenter` to the
  replacement and no `mouseleave` to the node that has gone, so hover state is
  both lost when it should persist and kept when it should have cleared. No
  number of listeners fixes that; the events genuinely do not happen. Every
  render therefore ends by asking `elementFromPoint` what is actually under the
  pointer. A highlight that came from *hovering* is settled against that answer;
  one that came from a click, the drawer or a deep link is left alone.

## Moving and resizing a card

A card is parked beside its pin automatically, which is right up until it is
sitting over the one thing the reviewer is trying to look at.

| | |
| --- | --- |
| **Move** | Press and hold anywhere on the card that is not a control or the note's own words, and drag. The head wears `cursor: grab` and is the advertised grip. |
| **Resize** | Drag the corner. Width and height both. |
| **Put it back** | Double-click the head. |

Both are stored **on the note** (`pos`, `size`) and therefore shared, exactly as
`side` already is: a reviewer who drags a card off the thing it obscures is
saying something about the note, not about their own window.

What is stored is a **nudge, not a position**. The offset is measured from the
device edge on the card's own side and from the pin's own height, so a moved
card still follows its pin as the app scrolls, and still lands correctly when the
phone is drawn at another scale or opened on a narrower window. An absolute
position would be right once and wrong everywhere else.

Three decisions worth keeping:

- **The note's text is not part of the drag surface.** Dragging and selecting
  are the same gesture, and a card whose words cannot be selected is a card whose
  words cannot be copied into the thing you are about to go and fix.
- **A moved card leaves the automatic column entirely**, neither pushed down by
  the cards above it nor pushing the ones below. Moving one card must not shuffle
  the rest.
- **A card stays wholly on the stage**, dragged or resized, and so does one
  placed automatically. Letting it hang off the edge buys nothing and costs a
  card you cannot read and a head you cannot reach to double-click back.

### `railWidth()` is advice, not a bill

It reports what the gutters would like. A host is free to ignore it, and the
device frame does: the prototype is sized against the whole window and the cards
land wherever there is room: beside the device on a phone or a tablet, where the
margins are hundreds of pixels wide, and **over the edges of the canvas** on
desktop, where they are not.

Subtracting it unconditionally is the obvious reading and it is wrong for a wide
canvas: a 1440 prototype plus two 268px rails needs a 2060px window before the
prototype can be seen at its own size, and on a laptop it gets squeezed to 39%
of the screen so that two columns of cards can exist beside it. Nobody reviews a
desktop layout at 39%.

Floating over the canvas is affordable here in a way it would not be in most
tools, and for reasons this layer already has: an untouched marker is a small dot
until you point at it, and the whole markup turns off from the toolbar with one
button.

A resized card drops the five-line clamp on its text and gives the height to the
body, so the editor grows too. "Make it bigger" is mostly asked for while
*writing* a long note, not while reading one back.

## Sharing: `sync`

`localStorage` is per-browser **and** per-origin, so two reviewers see nothing of
each other's work. That is the thing people assume works and do not check until
it matters.

```js
sync: { url: '/api/mobile' }        // poll: 10000, debounce: 1200
```

With a url, localStorage becomes the **offline copy** rather than the record:
lose the network and everything still works, and the notes go up by themselves
when it comes back. The first contact is a *push*, not a pull, which is the
whole migration story: whatever this browser has been holding goes up and
whatever everyone else wrote comes back, in one round trip, with nobody
exporting and re-importing anything.

The store's merge rule and this file's are deliberately identical. For each id
the newer `updated` wins, and a note loses to a tombstone stamped at or after
its own `updated`, so both ends reach the same answer independently and neither
is the authority. Two rules worth not rediscovering:

- **Merge on `>=`, not `>`.** The layer live-saves an open note's text without
  bumping `updated`, and a strict `>` silently refuses every edit.
- **Deletes need tombstones.** Merge-only sync cannot express "this is gone":
  the note simply comes back from the other side on the next pull.

Setting `sync` turns `seedUrl` off unless you ask for it by name: a `notes.json`
baked into a deploy would quietly re-add notes somebody deleted on the server.

## Host buttons: `actions`

A note is worth more when it becomes work, but this file must not know what a
tracker is. So the host supplies the button:

```js
actions: [{
  icon: '<circle cx="10" cy="10" r="6.5"/>',   // an ICON key, or a raw path
  title: function (n) { return raised(n) ? 'Raised' : 'Raise as an issue'; },
  on:       function (n) { return raised(n); },   // drawn as "on"
  disabled: function (n) { return raised(n); },
  onClick:  function (n) { fileIssue(n); }
}]
```

Rendered in **both** the gutter card and the drawer row, so the button is where
the note is, whichever way the reviewer is reading. Every field but `icon` may
be a function of the note.

## Everything else

| Option | Default | |
|---|---|---|
| `size` | `{w:430, h:920}` | The app's own coordinate space. Marks are stored as fractions of this, so they survive any zoom. |
| `key` | `'review_notes_v1'` | localStorage key. One per project, or two prototypes on one origin share a notebook. |
| `project` | `'Prototype'` | Titles the Markdown export and names the downloaded files. |
| `screens` | `null` | `{id: 'Human name'}`. Without it, ids show raw. |
| `tags` | five defaults | `[{id, name, dot}]`. Keep it short: free-text tags drift and stop being groupable, which is the only reason to have them. |
| `buttonClass` | `''` | Added to the layer's buttons alongside `rv-btn`, so they wear your own button style. |
| `seedUrl` | `'notes.json'` | Fetched on load and merged. Drop an export next to the harness and a round of notes travels with the deploy. `null` turns it off. |
| `onLayout` | no-op | Called when the gutters appear or disappear. Re-run your fit here. |
| `mobileBreakpoint` | `560` | Below this the layer lays itself out for a phone: `rv-phone` on `<html>`, both docks forced to the bottom, the panel a sheet. |
| `phone` | `true` | `false` restores the old behaviour: below the breakpoint the layer stands down entirely (`rv-off`) and the app takes the viewport. A host that does this must hide its own toolbar too; the layer does not know what that is called. |
| `minAppWidth` | `480` | Cards need `2 × (card + gap) + this` before they are allowed in the gutters. Narrower and they live in the drawer. |
| `keys` | `true` | Keyboard shortcuts: `n` arm, `1-4` tool, `h` hide, `a` all notes, `Esc` out. |
| `pollMs` | `220` | How often the layer asks the adapter what is showing. |

### What you get back

```js
review.railWidth()     // subtract from the width you give the phone
review.storageKeys()   // a "reset the demo" button MUST skip these
review.notes()         // a copy, for a custom export
review.jumpTo(id)      // land on a note, what ?note=<id> needs. false if unknown
review.sync()          // force a round trip. No-op without a sync url
review.open() / .close() / .render() / .destroy()
```

`destroy()` takes its `document`, `window` and media-query listeners with it, not
just its nodes. That matters as soon as a host mounts more than once in one page
life, as the desktop frame does, because the app's coordinate space is fixed at
mount and changing width is a different canvas. Without it the second mount
leaves the first still listening, and every keyboard shortcut fires twice.

`storageKeys()` matters more than it looks. The notes live in the same
localStorage bucket as the app, so a reset button that calls `localStorage.clear()`
eats the walkthrough:

```js
var mine = review.storageKeys();
var ls = frame.contentWindow.localStorage;
for (var i = ls.length - 1; i >= 0; i--) {
  var k = ls.key(i);
  if (k && mine.indexOf(k) < 0) ls.removeItem(k);
}
```

### Theming

Override any `--rv-*` on `:root`. The surface tokens fall back through
`--shell-*` (what a host harness may already call them) to a dark default,
so the layer looks deliberate in a page that defines neither.

```css
:root {
  --rv-note: #E9A13B;   /* open */
  --rv-done: #0E8A47;   /* settled */
  --rv-decision: #1F5FBF;
  --rv-card-w: 268px;   /* notefix.js reads this back, so JS and CSS agree */
  --rv-font: Inter, system-ui, sans-serif;
}
```

---

## How a note stays put

A mark is stored as `(screen, x, y, scrollTop, fixed)` where `x` and `y` are
fractions of the app's canvas. The device is transform-scaled to fit the window,
so fractions mean a mark does not care what the zoom was when it was made.

### Which box is "the scroller"

The default finder asks the document what is **painted** at the centre of the
viewport and walks up from there to the first vertically scrolling ancestor.
Whatever the reviewer is looking at is, by definition, the thing that scrolls
when they scroll.

It ranks by size only as a fallback, and then skips anything inside
`[aria-hidden="true"]`, `[inert]` or `[hidden]`.

That is not over-engineering. **A router that keeps more than one screen
mounted will defeat a size-based finder.** expo-router does: navigate with the
app's own tab bar and the screen you left stays in the DOM, same class, same
dimensions, with a `scrollTop` frozen where you abandoned it. Ranked by area the
two tie exactly, the first in DOM order wins, and the layer reads a box that will
never move again. Every pin then sits perfectly still while the screen
scrolls underneath it, which looks like the layer not supporting scroll at all.

If your app defeats even this, pass your own `scroller`.

`scrollTop` is the interesting one. When a mark is dropped, the layer asks the
adapter for the scroll container and checks whether the point is inside it. If it
is, the mark records the scroll position at that moment and is **content-anchored**:
scroll the app and the mark travels with the content it was drawn over. If the
point is on a header or a tab bar, the mark is `fixed` and stays where it is.

A drawing is not a separate kind of thing from a note: the stroke *is* the note,
and the pin that lands beside it is its handle. So jump-to, done, the drawer,
export and the leader line all work on a drawing without knowing it is one.

## Caching

The layer is two `<script src>`/`<link href>` tags, which means a CDN can serve
you a stale `notefix.js` against a fresh page. That is not a cosmetic problem: a
half-updated layer looks like a bug in the prototype. Give both tags a
content-hashed query string (`notefix.js?v=2c1144586e`) so every change gets a
URL the edge has never seen; a small stamping script is the usual way.

## What is kept, and what is not

Nothing here deletes a note. The bin is `status: 'archived'`, which hides the pin
and keeps the text.

Most notes are throwaway: once a typo is fixed, the note has done its job.
**Clear done** exists for those, and removes them for good. It will never touch a
**decision** (a note flagged with the flag icon) which records a call the two of
you made. Decisions never show as outstanding work, never count towards the
badge, and never get cleared. That is the whole point of flagging one.

Export writes the copy that outlives the browser. Import merges rather than
replaces: it adds what this browser has not seen and keeps whichever copy of a
shared id was edited last, so two people can each export and swap.
