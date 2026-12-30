/*
   Drive both frames in a real browser and assert the things that have actually
   broken before. Not a unit test suite, the layer's whole job is geometry
   inside an iframe, and there is nothing to assert about that without a browser
   painting it.

       python3 dev.py &                 # must be running on :8820
       npm  install playwright
       node test/drive.mjs

   What it is really checking, in order of how much it has cost to learn:

     - a mark dropped inside the scrolling box is CONTENT-ANCHORED and travels
       with the content; a mark on a fixed header does not. Getting this wrong
       looks like "the layer doesn't support scrolling" and points nowhere near
       its cause
     - notes reach the shared store, and come back
     - a note is scoped to the width it was made at, and is in the drawer rather
       than lost when the reviewer is at another width
     - switching width remounts the layer WITHOUT leaving the old mount's
       listeners behind, the check is that a keyboard shortcut still fires once
*/
import { chromium } from 'playwright';

// NOTEFIX_BASE runs the suite against a dev server on another port, so it never
// shares an address, and so localStorage, with a browser tab somebody has open.
const BASE = process.env.NOTEFIX_BASE || 'http://127.0.0.1:8820';
const SHOT = process.env.SHOT_DIR;
let fails = 0;
const ok  = (m) => console.log('  \x1b[32m✓\x1b[0m ' + m);
const bad = (m) => { fails++; console.log('  \x1b[31m✗\x1b[0m ' + m); };
const check = (c, m) => c ? ok(m) : bad(m);


// Write the note, the way a reviewer does.
//
// Two deliberate behaviours have to be respected here or the test measures the
// wrong thing:
//
//   - a first-time reviewer is asked WHO THEY ARE before what they think, so on
//     the very first note the focus is the name field and Enter hands off to the
//     note body. Typing straight past that puts the note text in the name.
//   - a pin dropped and then abandoned is not a note: the layer buries it on
//     commit, which is exactly right for a reviewer who clicked by mistake, and
//     it means a test that never types anything asserts against nothing.
async function write(page, text) {
  // Name first, if this is the reviewer's first note.
  const name = page.locator('.rv-who input').first();
  if (await name.count() && await name.isVisible()) {
    await name.fill('Priya');
    await page.waitForTimeout(150);
  }
  // Type INTO the editor, never at the document. The layer has single-key
  // shortcuts, `n` arms a note, `1`-`4` pick a tool, so text sent at ambient
  // focus does not just go missing, it drops pins.
  const ta = page.locator('.rv-card textarea, .rv-row textarea').first();
  await ta.waitFor({ state: 'visible', timeout: 5000 });
  await ta.fill(text);
  await ta.press('Meta+Enter');
  await page.waitForTimeout(600);
}


/* The toolbar is a rail on the right edge in BOTH frames now: parked off-screen
   behind a handle until it is reached for. Every toolbar click has to reach
   first, exactly as a person would. */
/* Arm, click, and confirm this click is what produced a marker. Counting all
   the pins on the glass asserts something about the state of the shared dev
   store, which no test controls; counting the DELTA asserts what the click did.
   Also fails loudly if the layer is still armed afterwards, which is what a
   click swallowed by the toolbar looks like. */
async function dropPin(page, box, dx, dy) {
  const before = await page.locator('.rv-pin').count();
  await reachToolbar(page);
  await page.locator('#review-slot [aria-label="Add note"]').click();
  await page.waitForTimeout(300);
  await page.mouse.click(box.x + dx, box.y + dy);
  await page.waitForTimeout(700);
  return {
    added: (await page.locator('.rv-pin').count()) - before,
    stillArmed: (await page.locator('.rv-pin-layer.arming').count()) > 0
  };
}

/* Nothing may hang off the top or bottom of the window. A transform does not
   change layout size, so a stage that centres its child centres the UNSCALED
   box, get the transform-origin wrong and a tall device is cut off at the
   browser's edge, which is invisible in code and obvious on screen. */
async function checkOnScreen(page, label) {
  const m = await page.evaluate(() => {
    const r = document.querySelector('.dv').getBoundingClientRect();
    return { top: Math.round(r.top), bottom: Math.round(r.bottom), win: innerHeight };
  });
  check(m.top >= -1 && m.bottom <= m.win + 1,
        `${label} sits wholly in the window (top ${m.top}, bottom ${m.bottom} of ${m.win})`);
}

/* The toolbar button toggles, so asking for the panel twice closes it. Several
   blocks below want it open without caring what the one before them left. */
async function openPanel(page, want = true) {
  const isOpen = async () => (await page.locator('aside.rv-drawer.open').count()) === 1;
  if (await isOpen() === want) return;
  await reachToolbar(page);
  await page.locator('#review-slot [aria-label="All notes"]').click();
  await page.waitForTimeout(700);
}

async function reachToolbar(page) {
  if (await page.locator('.sn-rail.pinned').count()) return;
  // The handle sits just off the rail's own left edge, which is the screen
  // edge normally, and the DRAWER's edge when All notes is open and the rail
  // has tucked behind it. Ask where it is rather than assuming.
  const h = await page.evaluate(() => {
    const r = document.querySelector('.sn-rail').getBoundingClientRect();
    return { x: Math.round(r.left - 15), y: Math.round(r.top + r.height / 2) };
  });
  await page.mouse.move(h.x, h.y, { steps: 4 });
  await page.waitForTimeout(340);
}


/* `confirm()` and `alert()` are gone and must stay gone: they freeze the page,
   they cannot be styled, and Playwright silently dismisses them, so a test
   suite is exactly where one would hide. Anything native that opens during this
   run is recorded and asserted against at the end. */
let nativeDialogs = [];

/* Answering the screen-share picker without a person in front of it, which is
   the only way to exercise Capture the screen here. BOTH flags are needed and
   the first alone is a trap: it picks this tab, the permission prompt still
   waits, getDisplayMedia never resolves, and the test reports "no picture"
   rather than "nobody answered the dialog". */
const browser = await chromium.launch({
  args: ['--auto-accept-this-tab-capture', '--use-fake-ui-for-media-stream']
});

/* Always close the browser, including when a locator times out.

   A run that dies without closing leaves a headless Chromium alive with the
   harness still open in it, and the layer keeps syncing, pushing whatever is
   in that page's localStorage to the shared store every few seconds. The NEXT
   run then starts against a board it was told was empty and finds hundreds of
   notes in it, which surfaces as clicks landing on stale markers instead of the
   app. One leaked process, and every later run is suspect. */
for (const sig of ['uncaughtException', 'unhandledRejection']) {
  process.on(sig, async (err) => {
    try { await browser.close(); } catch (e) {}
    console.error(err);
    process.exit(1);
  });
}
const page = await browser.newPage({ viewport: { width: 1800, height: 1150 } });
page.on('dialog', async (d) => { nativeDialogs.push(d.type() + ': ' + d.message()); await d.dismiss(); });
page.on('pageerror', e => bad('PAGE ERROR: ' + e.message));
page.on('console', m => { if (m.type() === 'error') bad('CONSOLE: ' + m.text()); });

// ── Mobile ──────────────────────────────────────────────────────────────────
console.log('\nMOBILE FRAME');
await page.goto(BASE + '/mobile/', { waitUntil: 'networkidle' });
await page.waitForTimeout(900);

check(await page.locator('#review-slot .rv-btn').count() >= 3,
      'layer mounted: toolbar buttons appended to the host slot');
check(await page.locator('.dv-veil.gone').count() === 1, 'veil lifted');

const fr = page.frameLocator('.dv-view iframe');
check(await fr.locator('.tabs').isVisible(), 'prototype loaded in the frame');
await checkOnScreen(page, 'the phone frame');

// Drop a pin on the SCROLLING content (a transaction row), not the header.
const addBtn = page.locator('#review-slot [aria-label="Add note"]');
await reachToolbar(page);
await addBtn.click();
const rowBox = await fr.locator('.row').nth(4).boundingBox();
await page.mouse.click(rowBox.x + 40, rowBox.y + 12);
await page.waitForTimeout(500);
check(await page.locator('.rv-pin').count() === 1, 'a pin landed on the glass');
await write(page, 'This row is too tight against the one above it.');

// It must be CONTENT-ANCHORED, not fixed, it was dropped inside the scroller.
const pinBefore = await page.locator('.rv-pin').first().boundingBox();
await fr.locator('.scroll').evaluate(el => { el.scrollTop = 320; });
await page.waitForTimeout(600);
const pinAfter = await page.locator('.rv-pin').first().boundingBox();
const moved = Math.abs(pinAfter.y - pinBefore.y);
check(moved > 100, `pin travels with the content it was drawn over (moved ${moved.toFixed(0)}px)`);

// Drop a second pin on the FIXED header, it must not travel.
await reachToolbar(page);
await addBtn.click();
const hdrBox = await fr.locator('.hdr h1').boundingBox();
await page.mouse.click(hdrBox.x + 20, hdrBox.y + 8);
await page.waitForTimeout(500);
check(await page.locator('.rv-pin').count() === 2, 'a second pin landed on the header');
await write(page, 'The balance should be in this header when it scrolls away.');
// By its own number, not DOM order: the two pins re-sort as they move.
const hdrPin = page.locator('.rv-pin', { hasText: '2' }).first();
const hdrPinBefore = await hdrPin.boundingBox();
await fr.locator('.scroll').evaluate(el => { el.scrollTop = 0; });
await page.waitForTimeout(700);
const hdrPinAfter = await hdrPin.boundingBox();
check(Math.abs(hdrPinAfter.y - hdrPinBefore.y) < 3,
      `a pin on the fixed header stays put while the content scrolls (moved ${Math.abs(hdrPinAfter.y - hdrPinBefore.y).toFixed(1)}px)`);

// It reached the store.
await page.waitForTimeout(3000);
const board = await (await fetch(BASE + '/api/mobile')).json();
check(board.notes.length >= 2, `notes reached the shared store (${board.notes.length} on the board)`);
check(board.notes.some(n => n.fixed === false) && board.notes.some(n => n.fixed === true),
      'the store has one content-anchored note and one fixed one');

if (SHOT) await page.screenshot({ path: SHOT + '/mobile.png' });

// ── One card at a time ─────────────────────────────────────────────────────
// Turning notes on turns on the MARKERS. A card is the answer to clicking one.
// Twenty notes must not mean twenty paragraphs stacked over the prototype.
check(await page.locator('.rv-pin').count() >= 2, 'both markers are on the glass');
check(await page.locator('.rv-card').count() === 1,
      'only the note just written has a card, not one per marker');
await page.keyboard.press('Escape');
await page.waitForTimeout(400);
check(await page.locator('.rv-card').count() === 0, 'Escape puts it away');
check(await page.locator('.rv-pin').count() >= 2, 'and the markers stay');

// Click a marker to read it; click it again to put it away.
const openPin = async (i) => {
  const b = await page.locator('.rv-pin').nth(i).boundingBox();
  await page.mouse.click(b.x + b.width / 2, b.y + b.height / 2);
  await page.waitForTimeout(500);
};
await openPin(0);
check(await page.locator('.rv-card').count() === 1, 'clicking a marker opens its card');

/* Putting a card down: inside the prototype, and outside it too. The page
   around the device is not a dead zone, clicking it is as clear a "done with
   that one" as clicking the app is. Toolbar buttons are not: pressing a button
   is aiming at the button. */
await page.mouse.click(30, 500);
await page.waitForTimeout(400);
check(await page.locator('.rv-card').count() === 0,
      'and clicking the page OUTSIDE the device puts it away again');
await page.locator('.rv-pin').first().click();
await page.waitForTimeout(400);
await reachToolbar(page);
await page.locator('#review-slot [aria-label="All notes"]').click();
await page.waitForTimeout(500);
check(await page.locator('.rv-card').count() === 1,
      'pressing a toolbar button is not clicking away');
// The rail parks itself behind the open drawer, so reach for it again.
await reachToolbar(page);
await page.locator('#review-slot [aria-label="All notes"]').click();
await page.waitForTimeout(400);
await openPin(1);
check(await page.locator('.rv-card').count() === 1,
      'clicking another swaps the card rather than stacking a second');

// ── Moving and resizing a card ──────────────────────────────────────────────
// A card parked beside its pin is right until it is over the thing you are
// trying to look at.
const card = page.locator('.rv-card').first();
const head = card.locator('.rv-card-head').first();
const c0 = await card.boundingBox();

// fx/fy are fractions of the element, because the middle of the head is over
// the tool buttons, the grab area is the number and the gap beside it.
async function dragBy(loc, dx, dy, fx = 0.5, fy = 0.5) {
  const b = await loc.boundingBox();
  const x = b.x + b.width * fx, y = b.y + b.height * fy;
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + dx, y + dy, { steps: 12 });
  await page.mouse.up();
  await page.waitForTimeout(500);
}

// Grabbed by the number, at the left of the head.
await dragBy(head, -170, 190, 0.04, 0.5);
const c1 = await card.boundingBox();
check(Math.abs(c1.x - c0.x) > 120 && Math.abs(c1.y - c0.y) > 140,
      `a card drags out of the way (moved ${(c1.x-c0.x).toFixed(0)}, ${(c1.y-c0.y).toFixed(0)})`);
check(await page.locator('.rv-leaders path').count() > 0,
      'its leader line still reaches the pin after the move');

// The words must still be selectable, dragging and selecting are the same
// gesture, and a card you cannot copy out of is the worse trade.
const selected = await page.evaluate(() => {
  const t = document.querySelector('.rv-card .rv-card-text');
  const r = document.createRange();
  r.selectNodeContents(t);
  const sel = getSelection(); sel.removeAllRanges(); sel.addRange(r);
  const s = sel.toString(); sel.removeAllRanges();
  return s;
});
check(selected.length > 10, 'the note text is still selectable, so it can be copied out');

// Pull it bigger by the corner.
const w0 = c1.width, h0 = c1.height;
await dragBy(card.locator('.rv-grip'), 110, 120);
const c2 = await card.boundingBox();
check(c2.width > w0 + 80 && c2.height > h0 + 80,
      `a card resizes by its corner (${w0.toFixed(0)}×${h0.toFixed(0)} -> ${c2.width.toFixed(0)}×${c2.height.toFixed(0)})`);

// Both are on the note, so they survive a reload and reach everyone else.
await page.waitForTimeout(2500);
const movedNote = (await (await fetch(BASE + '/api/mobile')).json())
  .notes.find(n => n.pos && n.size);
check(!!movedNote, 'the move and the size are stored on the note, not just in the DOM');

await page.reload({ waitUntil: 'networkidle' });
await page.waitForTimeout(1800);
check(await page.locator('.rv-card').count() === 0,
      'a fresh page opens with markers and no cards');
// Which card is open is this session's business, not the note's, so reopen it
// to check that the move and the size, which ARE the note's, came back.
await openPin(1);
const c3 = await page.locator('.rv-card').first().boundingBox();
check(Math.abs(c3.width - c2.width) < 6 && Math.abs(c3.x - c2.x) < 12,
      `the move and the size survive a reload (${c2.width.toFixed(0)}×${c2.height.toFixed(0)} at ${c2.x.toFixed(0)} -> ${c3.width.toFixed(0)}×${c3.height.toFixed(0)} at ${c3.x.toFixed(0)})`);

// Double-click puts it back, the only way out of a card dragged somewhere odd.
await page.locator('.rv-card').first().locator('.rv-card-head').dblclick();
await page.waitForTimeout(700);
const c4 = await page.locator('.rv-card').first().boundingBox();
check(Math.abs(c4.width - c0.width) < 6, 'double-clicking the head puts it back');
if (SHOT) await page.screenshot({ path: SHOT + '/mobile-moved.png' });

// ── The marker's two sizes ──────────────────────────────────────────────────
// A pin sits ON the prototype, over the thing it is asking about, so at rest it
// is a dot. Point at it and it grows to a numbered marker; once its card has
// taken over it gets out of the way again. The PAINT changes, the target does
// not, a dot has to stay as easy to hit as the old always-big pin.
const pin = page.locator('.rv-pin').first();
const pinMetrics = () => pin.evaluate(el => {
  const scale = new DOMMatrix(getComputedStyle(el).transform).a;
  const inset = parseFloat(getComputedStyle(el, '::before').top) || 0;
  return {
    painted: +(el.getBoundingClientRect().width).toFixed(1),
    hit:     +((27 - 2 * inset) * scale).toFixed(1),
    numberShown: getComputedStyle(el).color !== 'rgba(0, 0, 0, 0)'
  };
});

// Nothing open, so nothing to hand off to.
await page.keyboard.press('Escape');
await page.mouse.move(30, 30);
await page.waitForTimeout(500);
const rest = await pinMetrics();
check(rest.painted < 15 && !rest.numberShown,
      `at rest a marker is a dot (${rest.painted}px, number hidden)`);

const pbox = await pin.boundingBox();
await page.mouse.move(pbox.x + pbox.width / 2, pbox.y + pbox.height / 2, { steps: 6 });
await page.waitForTimeout(200);
const grown = await pinMetrics();
check(grown.painted > rest.painted * 1.8 && grown.numberShown,
      `pointing at it grows it to a numbered marker (${grown.painted}px)`);
check(Math.abs(grown.hit - rest.hit) < 3,
      `the hit target is the same size either way (${rest.hit}px vs ${grown.hit}px)`);

// With no card in view it stays grown, because then it is the only handle.
await page.waitForTimeout(700);                      // past the 520ms handoff
const held = await pinMetrics();
check(held.painted > rest.painted * 1.8,
      'with no card open it stays grown, it is the only handle there is');

// Clicking it brings the card in, and the marker hands off and gets small again.
await page.mouse.click(pbox.x + pbox.width / 2, pbox.y + pbox.height / 2);
await page.waitForTimeout(600);
check(await page.locator('.rv-card').count() === 1, 'clicking it brings its card in');
const settled = await pinMetrics();
check(settled.painted < 15,
      'and the marker shrinks again, the card is carrying the note now');
check(await page.locator('.rv-card.active').count() === 1,
      'the card is the highlighted one');

// A render must not lose or strand the hover: the pins are rebuilt on a poll,
// and a pointer that has not moved sends no enter to the new node and no leave
// to the old one.
await page.mouse.move(30, 30);
await page.waitForTimeout(900);
check(await page.locator('.rv-pin.grow').count() === 0, 'no marker is left grown once the pointer has gone');
await page.keyboard.press('Escape');
await page.waitForTimeout(400);

// Cross-screen: navigate the prototype, the pin should leave the glass.
await fr.locator('.tabs a[href="cards.html"]').click();
await page.waitForTimeout(1200);
check(await page.locator('.rv-pin').count() === 0, 'pins leave the glass on another screen');


// …and goTo brings us back.
await page.evaluate(() => document.querySelector('#review-slot [aria-label="All notes"]').click());
await page.waitForTimeout(400);
const gotoBtn = page.locator('.rv-drawer [title*="Go to"], .rv-drawer [aria-label*="Go to"]').first();
if (await gotoBtn.count()) {
  await gotoBtn.click();
  await page.waitForTimeout(2200);
  check(await page.locator('.rv-pin').count() >= 1, 'goTo navigated back and the pin is on the glass');
} else {
  bad('no "go to" button found in the drawer');
}

// ── Desktop ─────────────────────────────────────────────────────────────────
console.log('\nDESKTOP FRAME');
/* Wider than the mobile leg on purpose. Cards take the gutters only when the
   window can hold the prototype at full size AND both rails, for a 1440
   canvas that is 1440 + 588 = 2028px. Below it the device keeps its size and
   the drawer takes over, which is the right trade but not what these checks
   are about. */
await page.setViewportSize({ width: 2100, height: 1300 });
await page.waitForTimeout(400);        // let the resize settle before navigating
await page.goto(BASE + '/desktop/', { waitUntil: 'networkidle' });
await page.waitForTimeout(1000);

check(await page.locator('#review-slot .rv-btn').count() >= 3, 'layer mounted');
check(await page.locator('#devices button').count() === 3, 'device switcher rendered');
check(await page.locator('.dv').getAttribute('data-kind') === 'desktop' &&
      await page.locator('.dv').getAttribute('data-fill') === '1',
      'Desktop has no frame at all, it fills the window');
check(!(await page.locator('.dv-chrome').isVisible()) && !(await page.locator('.dv-status').isVisible()),
      'no browser chrome and no status bar in full screen');
const bleed = await page.evaluate(() => {
  const v = document.querySelector('.dv-view').getBoundingClientRect();
  return Math.round(v.left) === 0 && Math.round(v.top) === 0 &&
         Math.round(v.width) === innerWidth && Math.round(v.height) === innerHeight;
});
check(bleed, 'the canvas is the window, corner to corner');
await checkOnScreen(page, 'Desktop');
check(await page.evaluate(() => document.body.scrollHeight <= innerHeight + 1),
      'and the page does not scroll');
const parked = await page.evaluate(() => {
  const m = document.querySelector('.masthead').getBoundingClientRect();
  return Math.round(m.left) >= innerWidth - 1;
});
check(parked, 'the toolbar parks off the right edge until you reach for it');
check(await page.locator('.sn-pin').count() === 1, 'and carries an auto-hide toggle');
await reachToolbar(page);
// The rail is buttons. The name used to have a row of its own up here and was
// two of the toolbar's rows spent on something typed once, and every remount
// left another copy behind, so it ended up saying "You are" four times. It is
// asked for in the first note and lives in the drawer's foot after that.
check(await page.locator('.sn-rail .rv-who input, .sn-rail .rv-name-row').count() === 0,
      'no name field in the rail, it is asked for in the note itself');
check(await page.locator('.rv-sheet .rv-name-row input').count() === 1,
      'and still has a home, behind the gear in All notes');
// The device must not be shrunk to make room for card rails the window has
// already left margin for.
const fill = await page.evaluate(() => {
  const el = document.querySelector('.dv');
  const s = new DOMMatrix(getComputedStyle(document.getElementById('scaler')).transform).a;
  return { painted: Math.round(el.offsetWidth * s), natural: el.offsetWidth };
});
check(fill.painted === fill.natural,
      `Desktop is drawn at its own size when the window allows (${fill.painted}px of ${fill.natural})`);
// Cards float; they are never charged against the prototype's width, and they
// never hang off the page either.
const onStage = await page.evaluate(() => {
  const st = document.getElementById('stage').getBoundingClientRect();
  return [...document.querySelectorAll('.rv-card')].every(c => {
    const r = c.getBoundingClientRect();
    return r.left >= st.left - 1 && r.right <= st.right + 1;
  });
});
check(onStage, 'every card sits wholly on the page, whether beside the device or over it');
// The label is a hidden span in the rail, so ask the button what it says it is.
check(await page.locator('#devices button[aria-pressed="true"]').getAttribute('data-tip')
        .then(t => /^Desktop/.test(t)), 'opens on Desktop');

const dfr = page.frameLocator('.dv-view iframe');
check(await dfr.locator('.side').isVisible(), 'on Desktop the sidebar is showing');
check(await dfr.locator('.rail').isVisible(), 'on Desktop the right rail is showing');

// Drop a note at Desktop width, ON the right rail, the element that does not
// exist at the other two widths. That is the whole point of the stamp.
const railBox = await dfr.locator('.rail .feed .it').first().boundingBox();
const dropped = await dropPin(page, railBox, 30, 10);
// On a full-bleed canvas there is no "beside the device" to park in, so the
// card goes next to its own pin.
const near = await page.evaluate(() => {
  const c = document.querySelector('.rv-card'), pin = document.querySelector('.rv-pin');
  if (!c || !pin) return null;
  const cb = c.getBoundingClientRect(), pb = pin.getBoundingClientRect();
  return { dx: Math.round(Math.min(Math.abs(cb.left - pb.right), Math.abs(pb.left - cb.right))),
           dy: Math.round(Math.abs(cb.top - pb.top)) };
});
check(near && near.dx < 60 && near.dy < 80,
      `the card opens next to its pin, not at the edge of the screen (${near && near.dx}px away)`);

check(dropped.added === 1 && !dropped.stillArmed,
      `a pin landed on the right rail on Desktop (+${dropped.added}` +
      (dropped.stillArmed ? ', still armed, the click was swallowed' : '') + ')');
// Written BEFORE the drawer is opened below. Clicking the prototype puts an
// open card away, and an empty one is buried when it goes, so a draft left
// hanging while something else is tested is a draft that will not be there.
// That click reaches the app now: All notes has no scrim in front of it.
await write(page, 'Activity feed: relative times only, no absolute date anywhere.');

// All notes stays put until it is asked to go, and the prototype keeps working
// underneath it, the panel is a side panel, not a modal.
await reachToolbar(page);
await page.locator('#review-slot [aria-label="All notes"]').click();
await page.waitForTimeout(700);
check(await page.locator('aside.rv-drawer.open').count() === 1, 'All notes opens');
const live = await page.evaluate(() => {
  const e = document.elementFromPoint(300, 400);
  return !!e && e.tagName === 'IFRAME';
});
check(live, 'the prototype is still reachable with it open, nothing in front of it');
await page.mouse.click(300, 400);
await page.waitForTimeout(600);
check(await page.locator('aside.rv-drawer.open').count() === 1,
      'and stays open when you click away, it is a list you work FROM');
// Auto-hide still means hide: the drawer staying open must not pin the rail out.
const tucked = await page.evaluate(() => {
  const r = document.querySelector('.sn-rail'), d = document.querySelector('.rv-drawer');
  return +getComputedStyle(r).zIndex < 80 &&
         r.getBoundingClientRect().left >= d.getBoundingClientRect().left - 1;
});
check(tucked, 'the rail still auto-hides behind the drawer, two panels, two rules');
// And it survives the thing that used to shut it: clicking one of its own rows.
await page.locator('.rv-drawer [data-id]').first().click();
await page.waitForTimeout(800);
check(await page.locator('aside.rv-drawer.open').count() === 1,
      'and stays open when a note in it is clicked, the list is where you are working');
await reachToolbar(page);
await page.locator('#review-slot [aria-label="All notes"]').click();
await page.waitForTimeout(700);
check(await page.locator('aside.rv-drawer.open').count() === 0, 'pressing it again closes it');

/* ---- The toolbar is icons, and the words are tooltips -------------------- */
await reachToolbar(page);
const rail = await page.evaluate(() => {
  const r = document.querySelector('.sn-rail').getBoundingClientRect();
  const btns = [...document.querySelectorAll('#review-slot .rv-btn')];
  return {
    width: Math.round(r.width),
    buttons: btns.map(b => ({
      label: b.getAttribute('aria-label'),
      tip: b.dataset.tip,
      title: b.getAttribute('title'),
      w: Math.round(b.getBoundingClientRect().width),
      h: Math.round(b.getBoundingClientRect().height)
    }))
  };
});
check(rail.width <= 60, `the rail is a column of icons, not a panel of words (${rail.width}px)`);
check(rail.buttons.length === 4 && rail.buttons.every(b => b.w === 40 && b.h === 40),
      'four 40px squares: add, draw, hide markup, all notes');
check(rail.buttons.every(b => b.tip && b.label && !b.title),
      'each carries its own tooltip and an accessible name, and no native title');

/* Every icon in the rail is still an icon.

   `font-size: 0` used to be what hid the labels, and a browser with a minimum
   font size set, an accessibility preference, clamps that back up to 9 or
   12px. The label reappears inside a 34px square and squeezes the icon, a flex
   item with the default shrink, down to nothing. Blank buttons, on exactly the
   machines whose owner most needed the label. The words are in a hidden span
   now and every icon is `flex: none`; this is the check that says so. */
const glyphs = await page.evaluate(() => {
  const out = { squeezed: [], labelsShown: 0 };
  document.querySelectorAll('.sn-rail svg').forEach(s => {
    const r = s.getBoundingClientRect();
    if (r.width < 12 || r.height < 12) out.squeezed.push(Math.round(r.width) + '×' + Math.round(r.height));
  });
  document.querySelectorAll('.sn-rail .sn-label').forEach(l => {
    if (getComputedStyle(l).display !== 'none') out.labelsShown++;
  });
  out.devices = [...document.querySelectorAll('#devices button')]
    .map(b => Math.round(b.querySelector('svg').getBoundingClientRect().width));
  return out;
});
check(glyphs.squeezed.length === 0,
      `no icon in the rail is squeezed to nothing (${glyphs.squeezed.join(', ') || 'all full size'})`);
check(glyphs.devices.length === 3 && glyphs.devices.every(w => w >= 16),
      `mobile, tablet and desktop each keep their icon (${glyphs.devices.join(', ')}px)`);
check(glyphs.labelsShown === 0, 'the labels are hidden outright, not shrunk to nothing');
/* The tooltip is ONE element on <body>, placed by script, rather than a
   pseudo-element on each button. A pseudo-element is painted inside its own
   element's box, so All notes (`overflow: clip`) and the settings sheet (which
   scrolls) cut every tooltip in them off at the nearest edge. */
check(await page.locator('.rv-tip').count() === 1 &&
      await page.evaluate(() => document.querySelector('.rv-tip').parentElement === document.body),
      'tooltips are one floating element on <body>');
check(await page.locator('.rv-tip.on').count() === 0, 'and nothing is showing at rest');
const tipBtn = await page.locator('#review-slot [aria-label="All notes"]').boundingBox();
await page.mouse.move(tipBtn.x + tipBtn.width / 2, tipBtn.y + tipBtn.height / 2);
await page.waitForTimeout(600);
const tipShows = await page.evaluate(() => {
  const t = document.querySelector('.rv-tip');
  const r = t.getBoundingClientRect();
  return { text: t.textContent, on: t.classList.contains('on'),
           inside: r.left >= 0 && r.right <= innerWidth && r.top >= 0 && r.bottom <= innerHeight };
});
check(tipShows.on && /All notes/.test(tipShows.text) && tipShows.inside,
      'pointing at a button says what it is, wholly on screen');
await page.mouse.move(20, 20);
await page.waitForTimeout(300);

/* ---- The tools are on the glass while you are using them ----------------- */
await reachToolbar(page);
await page.locator('#review-slot [aria-label="Add note"]').click();
await page.waitForTimeout(400);
const armed = await page.evaluate(() => {
  const bar = document.querySelector('.rv-armbar');
  const st = document.getElementById('stage').getBoundingClientRect();
  const r = bar.getBoundingClientRect();
  return {
    on: bar.classList.contains('on'),
    onStage: bar.closest('#stage') !== null && r.top >= st.top && r.bottom <= st.bottom,
    tools: bar.querySelectorAll('.rv-tool').length,
    hint: bar.querySelector('.rv-arm-hint').textContent,
    railGone: Math.round(document.querySelector('.sn-rail').getBoundingClientRect().left) >= innerWidth - 1
  };
});
check(armed.on && armed.onStage && armed.tools === 4,
      'arming puts the four tools on the stage, where the click is going');
check(/Click the screen/.test(armed.hint), `and says what the next click does ("${armed.hint}")`);
check(armed.railGone, 'while the rail takes itself out of the way, as it always did');
await page.locator('.rv-arm-stop').click();
await page.waitForTimeout(300);
check(await page.locator('.rv-armbar.on').count() === 0, 'Cancel puts the tools away');

/* ---- The composer -------------------------------------------------------- */
/*
   A box to type in and a line of quiet icons under it. It used to be a form,
   a labelled name field, a textarea, nine label chips and two buttons, all on
   screen the instant a marker landed, which opens the one moment that matters
   most with the paperwork.
*/
await reachToolbar(page);
await page.locator('#review-slot [aria-label="Add note"]').click();
await page.waitForTimeout(300);
const composeBox = await page.locator('.rv-pin-layer').first().boundingBox();
await page.mouse.click(composeBox.x + composeBox.width * 0.28, composeBox.y + composeBox.height * 0.3);
await page.waitForTimeout(600);
const compose = await page.evaluate(() => {
  const c = document.querySelector('.rv-card');
  return {
    chips: c.querySelectorAll('.rv-tag-pick .rv-tag').length,
    tray: c.querySelector('.rv-tray').children.length,
    // Every tool button, named, minus the discard. Slicing the first three hid
    // a fourth appearing and made the assertion below quietly weaker.
    icons: [...c.querySelectorAll('.rv-compose-ic:not(.rv-discard-ic)')]
             .map(b => b.dataset.tip).join('|'),
    canShoot: !!(navigator.mediaDevices && navigator.mediaDevices.getDisplayMedia),
    placeholder: c.querySelector('textarea').placeholder,
    oldForm: /You are/i.test(c.textContent),
    send: !!c.querySelector('.rv-send')
  };
});
check(compose.chips === 0 && compose.tray === 0 && !compose.oldForm,
      'a fresh composer is a textarea and nothing else, no labels, no tray, no form');
/* Capture sits beside Add an image because they do the same job, and it is
   there only where the browser can actually share a screen. */
const wantIcons = compose.canShoot
  ? 'Emoji|Add an image|Capture the screen|Label this note'
  : 'Emoji|Add an image|Label this note';
check(compose.icons === wantIcons && compose.send,
      `with ${compose.canShoot ? 'emoji, image, capture and label' : 'emoji, image and label'}` +
      ' under it, and one send button');
await page.locator('.rv-compose-ic').first().click();
await page.waitForTimeout(300);
check(await page.locator('.rv-emoji-btn').count() > 20, 'emoji open in a tray under the text');
await page.locator('.rv-emoji-btn', { hasText: '👍' }).first().click();
await page.waitForTimeout(250);
check(/👍/.test(await page.locator('.rv-card textarea').inputValue()), 'and land at the caret');
await page.locator('.rv-compose-ic').first().click();
await page.waitForTimeout(250);
check(await page.locator('.rv-emoji-btn').count() === 0, 'pressing it again puts the tray away');

/* A screenshot, pasted, the way anybody actually adds one. Everything in this
   layer travels, so it is downscaled on the way in: a 4MB phone screenshot
   becomes a note with a picture in it rather than a picture with a note. */
await page.evaluate(async () => {
  const cv = document.createElement('canvas');
  cv.width = 1600; cv.height = 900;
  const cx = cv.getContext('2d');
  cx.fillStyle = '#6339E8'; cx.fillRect(0, 0, 1600, 900);
  const blob = await new Promise(r => cv.toBlob(r, 'image/png'));
  const dt = new DataTransfer();
  dt.items.add(new File([blob], 'shot.png', { type: 'image/png' }));
  document.querySelector('.rv-card textarea')
    .dispatchEvent(new ClipboardEvent('paste', { clipboardData: dt, bubbles: true, cancelable: true }));
});
await page.waitForTimeout(1200);
const shot = await page.evaluate(() => {
  const img = document.querySelector('.rv-compose .rv-shot img');
  return { thumbs: document.querySelectorAll('.rv-compose .rv-shot').length,
           jpeg: img ? /^data:image\/jpeg/.test(img.src) : false,
           kb: img ? Math.round(img.src.length / 1024) : 0 };
});
check(shot.thumbs === 1 && shot.jpeg, 'a pasted screenshot lands on the note');
check(shot.kb > 0 && shot.kb < 400, `downscaled on the way in (${shot.kb}KB of a 1600×900)`);
await write(page, 'Pasted a shot of what I mean.');
check(await page.locator('.rv-card .rv-shots-read .rv-shot').count() === 1,
      'and the saved card carries it');
await page.locator('.rv-card .rv-shot').first().click();
await page.waitForTimeout(500);
check(await page.locator('.rv-lightbox img').count() === 1, 'clicking the thumbnail opens it full size');
await page.keyboard.press('Escape');
await page.waitForTimeout(300);
/* And take it away again: the rest of the suite counts what is on the glass and
   what reached the store, and a test that leaves a note behind is a test that
   breaks the next one. */
await page.locator('.rv-card [aria-label="Delete for good"]').click();
await page.waitForTimeout(400);
await page.locator('.rv-dialog .solid-danger').click();
await page.waitForTimeout(600);
check(await page.locator('.rv-card').count() === 0, 'and it can be deleted again afterwards');

/* ---- A drawing is still there when you stop drawing ---------------------- */
/*
   Finishing a stroke fires a `click` after the `pointerup`, and by then the
   drawing has become a note with its card open, so the click-away listener saw
   an open card and a target that was not one, and put it away. An empty note
   put away is BURIED. The drawing vanished the instant it was finished.
*/
await reachToolbar(page);
await page.locator('#review-slot [aria-label="Draw on it"]').click();
await page.waitForTimeout(300);
const glass = await page.locator('.rv-pin-layer').first().boundingBox();
await page.mouse.move(glass.x + glass.width * 0.55, glass.y + glass.height * 0.62);
await page.mouse.down();
for (let i = 1; i <= 10; i++) {
  await page.mouse.move(glass.x + glass.width * (0.55 + i * 0.012),
                        glass.y + glass.height * (0.62 + Math.sin(i / 2) * 0.015));
}
await page.mouse.up();
await page.waitForTimeout(600);
const drawn = await page.evaluate(() => ({
  strokes: document.querySelectorAll('.rv-ink path').length,
  pins: document.querySelectorAll('.rv-pin').length,
  editor: !!document.querySelector('.rv-card textarea, .rv-row textarea')
}));
check(drawn.strokes > 0, 'a drawing is still on the screen once you stop drawing');
check(drawn.editor, 'and it opens an editor to say what it is about');
// Abandon it: an empty note is buried, which is the rule for a pin too.
await page.keyboard.press('Escape');
await page.waitForTimeout(400);

/* ---- Settings, behind the gear ------------------------------------------- */
await openPanel(page);
check(!/Most notes are throwaway/.test(await page.locator('.rv-drawer').innerText()),
      'the paragraph that used to sit under the list is gone');
await page.locator('.rv-drawer [aria-label="Settings"]').click();
await page.waitForTimeout(500);
const sheet = await page.evaluate(() => {
  const sh = document.querySelector('.rv-sheet');
  const r = sh.getBoundingClientRect(), d = document.querySelector('.rv-drawer').getBoundingClientRect();
  return {
    open: sh.classList.contains('open'),
    covers: Math.abs(r.width - d.width) < 3 && Math.abs(r.height - d.height) < 3,
    buttons: [...sh.querySelectorAll('button')].map(b => b.textContent.trim()).filter(Boolean).join('|'),
    name: !!sh.querySelector('.rv-name-row input')
  };
});
check(sheet.open && sheet.covers, 'the gear opens a sheet over the list, head and all');
check(sheet.name && /Export JSON/.test(sheet.buttons) && /Clear finished/.test(sheet.buttons),
      'holding your name, export, import and clear finished');

/* ---- What else is in there ----------------------------------------------- */
/* Folded by default, all but one: eight headings with everything under all of
   them at once is a wall, and a wall is what people scroll past. */
const sections = await page.evaluate(() =>
  [...document.querySelectorAll('.rv-sec-title')].map(h => h.textContent));
const folded = await page.evaluate(() => ({
  all: document.querySelectorAll('.rv-sec').length,
  open: document.querySelectorAll('.rv-sec.open').length
}));
check(folded.all === 9 && folded.open === 1,
      `the sections fold away, ${folded.open} of ${folded.all} open to start with`);
/* By its TITLE, exactly. "About" is a substring of "What a note can be about"
   in Labels, and "look" of "Something to look at" in Markers, a loose match
   here opens the wrong section and everything after it clicks into the dark. */
const sectionNamed = (title) => page.locator('.rv-sec').filter({
  has: page.locator('.rv-sec-title', { hasText: new RegExp('^' + title + '$') })
}).first();
const openSec = async (title) => {
  const sec = sectionNamed(title);
  if (!(await sec.evaluate(el => el.classList.contains('open')))) {
    await sec.locator('.rv-sec-head').click();
    await page.waitForTimeout(350);
  }
};
check(sections.join('|') === 'Where things sit|Look|Markers|Note tools|Labels|This notebook|Connected tools|About|Tidying up',
      `the sheet's sections, in order (${sections.join(', ')})`);

/* Docking. Two panels, four edges and three, and they are independent, which
   is the whole point: the toolbar on one edge and the notes on another. */
await openSec('Where things sit');
await page.locator('.rv-choice').first().locator('.rv-choice-btn', { hasText: 'Left' }).click();
await page.waitForTimeout(700);
const railLeft = await page.evaluate(() => ({
  attr: document.documentElement.dataset.snRail,
  left: Math.round(document.querySelector('.sn-rail').getBoundingClientRect().left)
}));
check(railLeft.attr === 'left' && railLeft.left < 60, 'the toolbar docks to the left edge');
await page.locator('.rv-choice').nth(1).locator('.rv-choice-btn', { hasText: 'Bottom' }).click();
await page.waitForTimeout(800);
const panelBottom = await page.evaluate(() => {
  const d = document.querySelector('.rv-drawer').getBoundingClientRect();
  return { attr: document.documentElement.dataset.snPanel,
           gap: Math.round(innerHeight - d.bottom), wide: d.width > innerWidth * 0.9 };
});
check(panelBottom.attr === 'bottom' && panelBottom.gap === 0 && panelBottom.wide,
      'and the panel docks along the foot of the window, independently');

/* Theme and backdrop. The glass survives both, it is the thing the reviewer
   asked to keep. */
await openSec('Look');
await page.locator('.rv-choice-btn', { hasText: 'Light' }).click();
await page.waitForTimeout(500);
const light = await page.evaluate(() => {
  const d = getComputedStyle(document.querySelector('.rv-drawer'));
  return { theme: document.documentElement.dataset.snTheme, bg: d.backgroundColor, blur: d.backdropFilter };
});
check(light.theme === 'light' && /rgba/.test(light.bg) && /blur/.test(light.blur),
      'the light theme is still glass');
await page.locator('.rv-swatch').nth(1).click();
await page.waitForTimeout(500);
check(await page.evaluate(() => document.documentElement.dataset.snBg) !== 'default',
      'and the backdrop is the host\'s to draw, chosen from here');

// Back to where the rest of the suite expects to find things.
await page.locator('.rv-choice-btn', { hasText: 'Dark' }).click();
await page.waitForTimeout(300);
await page.locator('.rv-swatch').first().click();
await page.waitForTimeout(300);
await page.locator('.rv-choice').nth(1).locator('.rv-choice-btn', { hasText: 'Right' }).click();
await page.waitForTimeout(600);
await page.locator('.rv-choice').first().locator('.rv-choice-btn', { hasText: 'Right' }).click();
await page.waitForTimeout(800);

/* The tools a note carries. `swap` is off by default now, cards drag anywhere
   and the drag is remembered, so a button that mirrors them to the other gutter
   is a worse version of something better. */
await openSec('Note tools');
const tools = await page.evaluate(() => ({
  rows: [...document.querySelectorAll('.rv-settings .rv-list')][0].children.length,
  names: [...document.querySelectorAll('.rv-settings .rv-list')][0]
          .querySelectorAll('.rv-list-name'),
  labels: [...[...document.querySelectorAll('.rv-settings .rv-list')][0]
            .querySelectorAll('.rv-list-name')].map(n => n.textContent).join('|')
}));
check(tools.rows === 6 && /Create an issue/.test(tools.labels),
      `six tools offered, Create an issue among them (${tools.labels})`);
check(!/other side|Show me this one/.test(tools.labels),
      'and neither of the two that were pulling their weight least');
const countRowTools = () => page.evaluate(() =>
  [...document.querySelectorAll('.rv-drawer [data-id]')][0].querySelectorAll('.rv-icon').length);
const doneToggle = page.locator('.rv-settings .rv-list-row', { hasText: 'Log as a decision' })
                       .locator('.rv-toggle');
const toolsBefore = await countRowTools();
await doneToggle.click();
await page.waitForTimeout(500);
const toolsAfter = await countRowTools();
check(toolsAfter === toolsBefore - 1,
      `turning one off takes it off the note (${toolsBefore} -> ${toolsAfter})`);
await doneToggle.click();
await page.waitForTimeout(500);
check(await countRowTools() === toolsBefore, 'and putting it back puts it back');

/* Labels are renamed, not replaced: a note carries the id, so the new name
   turns up on everything that already carried the old one. */
await openSec('Labels');
const labelRow = page.locator('.rv-settings .rv-list').nth(1).locator('.rv-list-input').first();
await labelRow.fill('Wording');
await page.waitForTimeout(400);
await page.keyboard.press('Escape');
await page.waitForTimeout(400);
await page.locator('.rv-drawer [aria-label="Edit"]').first().click();
await page.waitForTimeout(400);
/* By NAME, not by position. This used to be `.nth(2)`, which meant adding a
   button to the compose bar silently retargeted this click: it pressed Capture
   the screen instead of Label, and the failure surfaced twenty lines later as a
   tray that never opened. */
await page.locator('.rv-row .rv-compose-ic[aria-label="Label this note"]').click();
await page.waitForTimeout(300);
check(await page.locator('.rv-tray .rv-tag').first().innerText().then(t => /WORDING/i.test(t)),
      'renaming a label renames it everywhere at once');
/* And only the labels actually IN USE are offered as filters. Every one of them
   used to be there, greyed out at nought, nine chips answering a question
   nobody asked, since you cannot filter to a label nothing carries. */
check(await page.locator('.rv-filters-tags .rv-tag').count() === 0,
      'with nothing labelled, the filter row is empty rather than nine dead chips');
await page.locator('.rv-tray .rv-tag').first().click();
await page.waitForTimeout(300);
await page.locator('.rv-row .rv-send').click();
await page.waitForTimeout(700);
check(await page.locator('.rv-filters-tags .rv-tag').count() === 1,
      'label one note and exactly that one label appears');
await openPanel(page);
await page.locator('.rv-drawer [aria-label="Settings"]').click();
await page.waitForTimeout(500);
await openSec('Labels');
await page.locator('.rv-settings .rv-list').nth(1).locator('.rv-list-input').first().fill('Copy');
await page.waitForTimeout(400);


await page.keyboard.press('Escape');
await page.waitForTimeout(400);
check(await page.locator('.rv-sheet.open').count() === 0 &&
      await page.locator('.rv-drawer.open').count() === 1,
      'Escape closes the sheet and leaves the panel, the innermost thing first');

/* Search narrows what the filters have already let through, rather than
   reaching past them: two controls that each ignored the other would produce a
   list nobody can explain. */
await page.locator('.rv-search input').fill('zzzznothing');
await page.waitForTimeout(400);
check(await page.locator('.rv-drawer [data-id]').count() === 0 &&
      /matches/.test(await page.locator('.rv-empty').innerText()),
      'search says so when nothing matches it');
await page.locator('.rv-search [aria-label="Clear the search"]').click();
await page.waitForTimeout(400);
check(await page.locator('.rv-drawer [data-id]').count() > 0, 'and clearing it brings the list back');

/* ---- The list is for reading --------------------------------------------- */
/*
   Six icons in a column beside the text cost 150px of a 380px panel, so every
   note wrapped at about half the width it had. They sit on the row's head now,
   beside the number, and the sentence has the whole width underneath.
*/
await openPanel(page);
await page.mouse.move(20, 300);
await page.waitForTimeout(300);
const rowShape = await page.evaluate(() => {
  const row = document.querySelector('.rv-drawer [data-id]');
  const text = row.querySelector('.rv-row-text');
  const tools = row.querySelector('.rv-card-tools');
  const node = [...text.childNodes].find(n => n.nodeType === 3 && n.textContent.trim());
  const rg = document.createRange(); rg.selectNode(node);
  const tb = tools.getBoundingClientRect();
  const id = row.querySelector('.rv-id').getBoundingClientRect();
  return {
    share: text.getBoundingClientRect().width / row.getBoundingClientRect().width,
    quiet: Number(getComputedStyle(tools).opacity) < 0.7,
    onTheWords: [...rg.getClientRects()].some(r =>
      r.right > tb.left && r.left < tb.right && r.bottom > tb.top && r.top < tb.bottom),
    onTheHead: tb.bottom <= text.getBoundingClientRect().top + 2 && Math.abs(id.top - tb.top) < 16,
    // the face tucked under the number's corner rather than beside it
    faceUnder: (() => {
      const a = row.querySelector('.rv-avatar').getBoundingClientRect();
      const n = row.querySelector('.rv-num').getBoundingClientRect();
      return a.top > n.top && a.left > n.left && a.left < n.right;
    })()
  };
});
check(rowShape.share > 0.7, `the note gets the width of the row (${Math.round(rowShape.share * 100)}%)`);
check(!rowShape.onTheWords && rowShape.onTheHead,
      'and its tools sit on the head beside the number, not on the sentence');
check(rowShape.faceUnder, 'with the face tucked under the corner of the number');
check(rowShape.quiet, 'quiet until the pointer is on that row');

/* ---- A card and a row are the same object ---------------------------------- */
/*
   The tools were in the card's HEAD and at the FOOT of a drawer row: one set of
   controls in two places, so learning where the bin is on a card taught you
   nothing about the list. Both are text first, then a line carrying who and
   when on the left and the tools on the right.
*/
/* A card has to be open to be compared with a row, and the marker it opens
   from is behind the panel while the panel is open. Card first, then the list:
   the card lays out inside what the panel leaves, so both are on screen. */
await openPanel(page, false);
await page.locator('.rv-pin').first().click();
await page.waitForTimeout(500);
await openPanel(page);
await page.mouse.move(20, 300);
await page.waitForTimeout(400);
const both = await page.evaluate(() => {
  const read = (root, textSel) => {
    const text = root.querySelector(textSel);
    const tools = root.querySelector('.rv-card-tools');
    const who = root.querySelector('.rv-stamp, .rv-row-when');
    const r = root.getBoundingClientRect(), tb = tools.getBoundingClientRect();
    const id = root.querySelector('.rv-id, .rv-num').getBoundingClientRect();
    return { aboveTheText: tb.bottom <= text.getBoundingClientRect().top + 2,
             right: (r.right - tb.right) < 16,
             besideTheNumber: Math.abs(id.top - tb.top) < 16,
             textHasTheWidth: text.getBoundingClientRect().width / r.width > 0.75,
             icons: tools.querySelectorAll('.rv-icon').length,
             quiet: Number(getComputedStyle(tools).opacity) < 0.7 };
  };
  return { card: read(document.querySelector('.rv-card'), '.rv-card-text'),
           row: read(document.querySelector('.rv-drawer [data-id]'), '.rv-row-text') };
});
// Create an issue is the one tool that is not an icon on the card: it is the
// labelled button at the bottom right, so the card has one icon fewer.
const sameExceptIssue = (a, b) => JSON.stringify({ ...a, icons: 0 }) === JSON.stringify({ ...b, icons: 0 });
check(sameExceptIssue(both.card, both.row) && both.card.icons === both.row.icons - 1,
      'a card and a row put their tools in exactly the same place');
check(both.card.aboveTheText && both.card.right && both.card.besideTheNumber &&
      both.card.textHasTheWidth && both.card.icons === 5,
      'on the head beside the number, with the note taking the width below');
check(await page.locator('.rv-card .rv-stamp .rv-issue-go').count() === 1,
      'and Create issue is a labelled button at the foot of the card');
// Put the card away again: the next block opens one from the same marker, and
// a marker toggles.
await openPanel(page, false);
await page.locator('.rv-pin').first().click();
await page.waitForTimeout(400);

/* ---- A note becomes an issue, and comes back ------------------------------ */
/*
   The point of the whole thing. A note is worth writing because somebody is
   going to fix what it is about, and the gap between the two is where review
   notes go to die.

   So this walks the WHOLE circuit rather than the button: raise it, find it in
   the queue the connector polls, check the payload is enough to act on, close
   it from outside the way the fixer would, and confirm the browser that wrote
   it takes the answer.

   Nothing here is filed anywhere. The frame queues, honestly, and says so: a
   walkthrough that quietly pretended to file tickets would be worse than one
   that filed none, because somebody would go looking for them.
*/
await openPanel(page, false);
await page.locator('.rv-pin').first().click();
await page.waitForTimeout(500);
const issueBtn = page.locator('.rv-card [aria-label="Create an issue from this note"]');
check(await issueBtn.count() === 1, 'a note carries a Create an issue button');

/* Nothing connected, which is how every install starts. It used to queue the
   note anyway and read "Sending…" for ever; now it says why it cannot, and
   the note is left alone. */
await issueBtn.click();
await page.waitForTimeout(900);
check(/No tracker is connected/.test(await page.locator('.rv-modal.open h3').textContent().catch(() => '')),
      'with nothing connected, Create issue says so instead of queueing');
await page.locator('.rv-modal.open .rv-mini', { hasText: 'Not now' }).click();
await page.waitForTimeout(300);
check(await page.evaluate(() => !JSON.parse(localStorage.getItem('atlas_notes_v1')).notes.some(n => n.issue)),
      'and the note is not marked as sent');

/* A tracker reports in, as its connector would on the server. */
const connectorSays = (body) => fetch(BASE + '/api/desktop/connectors', {
  method: 'POST',
  headers: Object.assign({ 'Content-Type': 'application/json' },
    process.env.NOTES_CONNECTOR_SECRET ? { Authorization: 'Bearer ' + process.env.NOTES_CONNECTOR_SECRET } : {}),
  body: JSON.stringify(body)
}).then(r => r.json());
const tracker = { kind: 'github', role: 'issues', target: 'atlas/app', ok: true };
check((await connectorSays({ every: 30, items: [tracker] })).ok, 'a tracker reports in on the server');
await issueBtn.click();
await page.waitForTimeout(1400);
const raised = await page.evaluate(() => ({
  // The chip SAYS where it is going while it waits; the reference is on it as data-ref.
  chip: (document.querySelector('.rv-issue-chip') || { dataset: {} }).dataset.ref,
  toast: (document.querySelector('.rv-toast') || {}).textContent,
  stored: (JSON.parse(localStorage.getItem('atlas_notes_v1')).notes
            .filter(n => n.issue && n.issue.ref)[0] || {}).issue
}));
check(raised.stored && raised.stored.state === 'requested',
      `raising one queues it rather than inventing a ticket (${raised.stored && raised.stored.state})`);
check(raised.stored && raised.stored.ref === raised.chip,
      'and the reference is ON the note, so it travels to everyone else with it');
check(/on its way to GitHub/.test(raised.toast || ''),
      `and it says where it went, not that it was filed (${raised.toast})`);

// The queue the connector polls. Give the board push a moment to land.
await page.waitForTimeout(1600);
const queue = await (await fetch(BASE + '/api/desktop/issues')).json();
const qn = (queue.issues || [])[0];
check(queue.ok && queue.issues.length >= 1,
      `the queue hands it to whatever files the work (${queue.issues.length} waiting)`);
check(qn && qn.text && qn.screen,
      'with the words and the screen, not just an id');

/* The payload is the product surface: this is everything the other end gets.
   `build` is the field people skip and then regret, because without it a note
   that comes back done cannot say whether it is about what you are looking at
   now. */
check(!!(qn && qn.build), `and the build it was said about (${qn && qn.build})`);
check(!!(qn && qn.target && qn.target.path && qn.target.html),
      'and what it is POINTING AT, not only where it sits');
check(!!(qn && qn.target && typeof qn.target.ox === 'number'),
      'including where within that element, which is what re-anchors it later');
// Stopped on purpose, so the rest of the suite sees a board with nothing connected.
await connectorSays({ every: 30, items: [tracker], bye: true });

// The element really is findable from the payload alone. This is the check
// that would have caught a selector that only ever resolved in the browser
// that wrote it.
const resolves = await page.evaluate((sel) => {
  const doc = document.querySelector('#stage iframe').contentDocument;
  try { return doc.querySelectorAll(sel).length; } catch (e) { return -1; }
}, qn.target.path);
check(resolves === 1, `the path finds exactly one element in the app (${resolves})`);

/* ---- Who said it ---------------------------------------------------------- */
const face = await page.evaluate(() => {
  const a = document.querySelector('.rv-card .rv-avatar');
  return a ? { initials: a.textContent, painted: /gradient/.test(a.style.background) } : null;
});
check(face && face.initials === 'PR' && face.painted,
      `a note carries a face built out of the name (${face && face.initials})`);
check(!/Priya/.test(await page.locator('.rv-card .rv-stamp').innerText()),
      'and the name is ON the face rather than beside it, the same thing twice');

/* ---- The colours that mean something -------------------------------------- */
await openPanel(page);
await page.locator('.rv-drawer [aria-label="Settings"]').click();
await page.waitForTimeout(500);
await openSec('Where things sit');
await openSec('Look');
await openSec('Markers');
await page.locator('.rv-choice').nth(4).locator('.rv-swatch').nth(3).click();
await page.waitForTimeout(600);
const painted = await page.evaluate(() => ({
  token: getComputedStyle(document.documentElement).getPropertyValue('--rv-note').trim().toLowerCase(),
  ink: getComputedStyle(document.documentElement).getPropertyValue('--rv-note-ink').trim(),
  pin: getComputedStyle(document.querySelector('.rv-pin')).backgroundColor,
  accent: getComputedStyle(document.documentElement).getPropertyValue('--rv-accent').trim(),
  badge: getComputedStyle(document.querySelector('.rv-count')).backgroundColor
}));
check(painted.token === '#b667f0' && painted.pin === 'rgb(182, 103, 240)',
      'choosing a marker colour repaints every marker');
check(painted.ink === '#FFFFFF',
      'and the number on it picks an ink that can be read on it');
check(painted.accent === '#E9A13B' && painted.badge === 'rgb(233, 161, 59)',
      'while the toolbar, the badge and every other control keep the tool\'s own colour');

/* Putting it back, per section. The button only exists where something has
   actually been changed, a row of resets against untouched settings is a row
   of buttons that do nothing. */
const resets = await page.evaluate(() => [...document.querySelectorAll('.rv-sec')]
  .filter(s => s.querySelector('.rv-sec-reset'))
  .map(s => s.querySelector('.rv-sec-title').textContent));
check(resets.join('|') === 'Markers', `only the section changed offers a reset (${resets.join(', ') || 'none'})`);
await sectionNamed('Markers').locator('.rv-sec-reset').click();
await page.waitForTimeout(600);
const put = await page.evaluate(() => ({
  resets: document.querySelectorAll('.rv-sec-reset').length,
  inline: document.documentElement.style.getPropertyValue('--rv-note'),
  open: !![...document.querySelectorAll('.rv-sec.open')]
          .find(s => /^Markers$/.test(s.querySelector('.rv-sec-title').textContent))
}));
check(put.resets === 0 && put.inline === '', 'and pressing it puts that section back');
check(put.open, 'without folding the section it sits in');

/* The long explanations live behind a (?) beside the label they explain, not as
   four lines of grey under the control. */
/* Every section explains itself from a (?) at the end of its own heading, and
   none of them from a paragraph under the controls that everybody reads once
   and scrolls past forever. */
// Pointer off the sheet first: a heading under the pointer brightens its own
// (?), which is the point of it being quiet the rest of the time.
await page.mouse.move(20, 20);
await page.waitForTimeout(250);
const whys = await page.evaluate(() => [...document.querySelectorAll('.rv-sec')].map(s => {
  const q = s.querySelector('.rv-sec-head .rv-why');
  // The far right of every heading is the same thing: the (?), last, hard
  // against the edge. A Reset, where there is one, sits inboard of it.
  const head = s.querySelector('.rv-sec-head');
  const hr = head.getBoundingClientRect();
  const reset = s.querySelector('.rv-sec-reset');
  return { name: s.querySelector('.rv-sec-title').textContent,
           has: !!q, words: q ? (q.dataset.tip || '').split(' ').length : 0,
           right: q ? (hr.right - q.getBoundingClientRect().right) <= 4 &&
                      head.lastElementChild === q : false,
           inboard: !reset || reset.getBoundingClientRect().right < q.getBoundingClientRect().left,
           quiet: q ? Number(getComputedStyle(q).opacity) < 0.6 : false };
}));
check(whys.length === 9 && whys.every(w => w.has && w.words > 8),
      `every section carries a (?) that says why it exists (${whys.filter(w => w.has).length} of ${whys.length})`);
check(whys.every(w => w.right && w.quiet),
      'hard against the right of its heading, and quiet until you point at it');
check(whys.every(w => w.inboard),
      'with a section\'s Reset to the left of it rather than beyond it');
check(await page.locator('.rv-sheet .rv-hint').count() <= 1,
      'and the paragraphs under the controls are gone');

/* About: who made it, and the two questions worth answering properly. */
await openSec('About');
const about = await page.evaluate(() => {
  const sec = [...document.querySelectorAll('.rv-sec')]
    .find(s => /^About$/.test(s.querySelector('.rv-sec-title').textContent));
  const a = sec.querySelector('.rv-about-by a');
  return { by: a && a.textContent, href: a && a.href,
           buttons: [...sec.querySelectorAll('.rv-mini')].map(b => b.textContent).join('|') };
});
check(about.by && /^https?:/.test(about.href || ''), `About names the maker and links out (${about.by})`);
check(about.buttons === 'Keyboard shortcuts|Where these notes live',
      'and offers the keys and an honest answer about where the notes go');
await page.locator('.rv-mini', { hasText: 'Keyboard shortcuts' }).click();
await page.waitForTimeout(500);
check(await page.locator('.rv-keys kbd').count() === 6, 'the keys open as a table, not a paragraph');
await page.keyboard.press('Escape');
await page.waitForTimeout(300);
await page.locator('.rv-mini', { hasText: 'Where these notes live' }).click();
await page.waitForTimeout(500);
check(/api\/desktop/.test(await page.locator('.rv-dialog p').innerText()),
      'and the privacy answer names the board this page is actually pointed at');
await page.keyboard.press('Escape');
await page.waitForTimeout(300);
// Back to amber for the rest of the suite.
await page.locator('.rv-choice').nth(4).locator('.rv-swatch').first().click();
await page.waitForTimeout(500);
await page.keyboard.press('Escape');
await page.waitForTimeout(300);

/* ---- The panel scrolls one way -------------------------------------------- */
const sideways = await page.evaluate(() => {
  const d = document.querySelector('.rv-drawer'), b = document.querySelector('.rv-drawer-body');
  d.scrollLeft = 400; b.scrollLeft = 400;
  return { drawer: d.scrollLeft, body: b.scrollLeft };
});
check(sideways.drawer === 0 && sideways.body === 0,
      'the panel cannot be shoved sideways, a list of notes has no second axis');

/* ---- Deleting asks in the layer's own voice ------------------------------ */
await openPanel(page);
const notesBefore = await page.locator('.rv-drawer [data-id]').count();
await page.locator('.rv-drawer [data-id] [aria-label="Delete for good"]').first().click();
await page.waitForTimeout(400);
const dlg = await page.evaluate(() => {
  const m = document.querySelector('.rv-modal.open');
  if (!m) return null;
  return {
    title: m.querySelector('h3').textContent,
    body: m.querySelector('p').textContent,
    buttons: [...m.querySelectorAll('button')].map(b => b.textContent),
    focused: document.activeElement && document.activeElement.textContent
  };
});
check(dlg && /^Delete note \d+\?$/.test(dlg.title),
      `deleting asks in a styled dialog, not the browser's (${dlg && dlg.title})`);
check(dlg && /for everyone/.test(dlg.body) && dlg.buttons.join('/') === 'Cancel/Delete',
      'it says what delete means here, and offers the way out first');
check(dlg && dlg.focused === 'Delete', 'the keyboard lands on the action you came for');
await page.keyboard.press('Escape');
await page.waitForTimeout(300);
check(await page.locator('.rv-modal.open').count() === 0 &&
      await page.locator('.rv-drawer [data-id]').count() === notesBefore,
      'Escape cancels it and the note is still there');

/* ---- Marking done is seen to happen -------------------------------------- */
const doneRow = page.locator('.rv-drawer [data-id]').first();
const doneId = await doneRow.getAttribute('data-id');
await doneRow.locator('[aria-label="Mark done"]').click();
await page.waitForTimeout(200);
const midway = await page.evaluate((id) => {
  const row = document.querySelector('.rv-drawer [data-id="' + id + '"]');
  const toast = document.querySelector('.rv-toast');
  return {
    stillThere: !!row,
    reads: row && row.className,
    struck: row && getComputedStyle(row.querySelector('.rv-row-text')).textDecorationLine,
    toast: toast && toast.classList.contains('open') && toast.textContent
  };
}, doneId);
check(midway.stillThere && /done/.test(midway.reads) && midway.struck === 'line-through',
      'the row shows itself done before it goes, rather than simply vanishing');
check(/marked done/.test(midway.toast || '') && /Undo/.test(midway.toast || ''),
      `and says so at the foot of the screen, with the way back (“${midway.toast}”)`);
await page.waitForTimeout(900);
check(await page.locator('.rv-drawer [data-id="' + doneId + '"]').count() === 0,
      'and only then leaves the Open list');
await page.locator('.rv-toast-do').click();
await page.waitForTimeout(600);
check(await page.locator('.rv-drawer [data-id="' + doneId + '"]').count() === 1,
      'Undo puts it back');

/* ---- Nothing moves in a single frame ------------------------------------- */
const motion = await page.evaluate(() => {
  const ms = (v) => Math.round(parseFloat(v) * 1000);
  return {
    drawer: ms(getComputedStyle(document.querySelector('.rv-drawer')).transitionDuration),
    rail:   ms(getComputedStyle(document.querySelector('.sn-rail')).transitionDuration),
    card:   getComputedStyle(document.querySelector('.rv-card') || document.body).animationName
  };
});
check(motion.drawer >= 300 && motion.rail >= 400,
      `the panels travel rather than blink (drawer ${motion.drawer}ms, rail ${motion.rail}ms)`);
await reachToolbar(page);
await page.locator('#review-slot [aria-label="All notes"]').click();
await page.waitForTimeout(700);
if (SHOT) await page.screenshot({ path: SHOT + '/desktop-1440.png' });

// Switch to Tablet. The rail does not exist there, so the note must come off
// the glass rather than point at nothing.
await reachToolbar(page);
await page.locator('#devices button', { hasText: 'Tablet' }).click();
await page.waitForTimeout(2500);
check(await page.locator('#devices button[aria-pressed="true"]').getAttribute('data-tip')
        .then(t => /^Tablet/.test(t)), 'switched to Tablet');
check(await dfr.locator('.topnav').isVisible(), 'on Tablet the layout really did reflow (top nav, no sidebar)');
check(await page.locator('.dv').getAttribute('data-kind') === 'tablet', 'Tablet gets the tablet shell, not a wide phone');
check(await page.locator('.dv-cam').isVisible() && !(await page.locator('.dv-island').isVisible()),
      'the tablet shell has a camera on the bezel and no notch');
await checkOnScreen(page, 'Tablet');
check(await page.locator('.rv-pin').count() === 0,
      'the Desktop note is OFF the glass on Tablet, not pointing at a rail that is gone');
check(await page.locator('#review-slot .rv-btn').count() === 4 &&
      await page.locator('.rv-armbar').count() === 1,
      'the remount left exactly one set of toolbar buttons and one arming bar');
if (SHOT) await page.screenshot({ path: SHOT + '/desktop-834.png' });

// It is not lost, it is in the drawer, chipped with the width it was made at.
await page.evaluate(() => document.querySelector('#review-slot [aria-label="All notes"]').click());
await page.waitForTimeout(500);
const drawerText = await page.locator('aside.rv-drawer').innerText().catch(e => 'ERR:' + e.message);
check(/Desktop/.test(drawerText),
      'the note is in the drawer, chipped with the device it was taken on');
if (SHOT) await page.screenshot({ path: SHOT + '/desktop-drawer.png' });
await page.keyboard.press('Escape');
await page.waitForTimeout(300);

// A note made at Tablet shows here, and not at Desktop.
await reachToolbar(page);
await page.locator('#review-slot [aria-label="Add note"]').click();
await page.waitForTimeout(300);
const navBox = await dfr.locator('.topnav a').nth(1).boundingBox();
await page.mouse.click(navBox.x + 15, navBox.y + 8);
await page.waitForTimeout(2500);
await write(page, 'At this width the nav scrolls horizontally with no affordance.');
check(await page.locator('.rv-pin').count() === 1, 'a Tablet note shows on Tablet');

await reachToolbar(page);
await page.locator('#devices button', { hasText: 'Desktop' }).click();
await page.waitForTimeout(2500);
check(await page.locator('.rv-pin').count() === 1,
      'back on Desktop: the Desktop note is showing and the Tablet one is not');

// Mobile, the shell the switcher gained, and the one with a real frame.
await reachToolbar(page);
await page.locator('#devices button', { hasText: 'Mobile' }).click();
await page.waitForTimeout(2500);
check(await page.locator('.dv').getAttribute('data-kind') === 'phone', 'Mobile gets the phone shell');
check(await page.locator('.dv-island').isVisible(), 'the phone shell has its notch');
await checkOnScreen(page, 'Mobile');
check(await dfr.locator('.stats').evaluate(el => getComputedStyle(el).gridTemplateColumns.split(' ').length) === 1,
      'the prototype really is at phone width (one stat per row)');
// The prototype must NOT have reloaded: the shell keeps one iframe and only
// changes the chrome around it.
check(await dfr.locator('.topnav').isVisible(), 'the prototype survived three device switches without reloading');
// The other two notes are stamped desktop and tablet, so of course they are not
// on the glass here. Take one ON the phone, then check it gets a gutter card
// rather than being pushed into the drawer: a 390px device leaves room to spare
// either side on any desk display.
await reachToolbar(page);
await page.locator('#review-slot [aria-label="Add note"]').click();
await page.waitForTimeout(300);
const phoneBox = await dfr.locator('.stat').nth(1).boundingBox();
await page.mouse.click(phoneBox.x + 40, phoneBox.y + 14);
await page.waitForTimeout(600);
await write(page, 'Four stat cards is three scrolls before anything useful.');
check(await page.locator('.rv-card').count() === 1,
      'a note taken on the phone gets a gutter card, there is room to spare either side');
/* And the line actually REACHES the pin, on a device with a bezel.

   It used to stop at the metal, on the argument that the pin marks the spot and
   the line only says which card belongs to it, which falls apart on a screen
   with four markers on it, where a line ending at the edge at roughly the right
   height points at a band of the prototype rather than at a dot. A desktop
   canvas has no bezel to stop at, so that one always went all the way; this is
   the check that the other two now do too. */
const reaches = await page.evaluate(() => {
  const path = document.querySelector('.rv-leaders path');
  const pin = document.querySelector('.rv-pin');
  const stage = document.getElementById('stage').getBoundingClientRect();
  if (!path || !pin) return null;
  // The curve's last pair of numbers is where it ends up.
  const n = path.getAttribute('d').match(/-?[\d.]+/g).map(Number);
  const p = pin.getBoundingClientRect();
  return { dx: Math.abs(n[n.length - 2] - (p.left + p.width / 2 - stage.left)),
           dy: Math.abs(n[n.length - 1] - (p.top + p.height / 2 - stage.top)) };
});
check(reaches && reaches.dx < 6 && reaches.dy < 8,
      `and its leader line ends ON the marker, not at the bezel ` +
      `(${reaches ? reaches.dx.toFixed(1) + 'px, ' + reaches.dy.toFixed(1) + 'px away' : 'no line'})`);
if (SHOT) await page.screenshot({ path: SHOT + '/device-phone.png' });

await reachToolbar(page);
await page.locator('#devices button', { hasText: 'Desktop' }).click();
await page.waitForTimeout(2500);

// The remount must not have doubled the keyboard handler. 'h' toggles hide.
const before = await page.locator('.rv-pin').count();
await page.keyboard.press('h');
await page.waitForTimeout(400);
const mid = await page.locator('.rv-pin').count();
await page.keyboard.press('h');
await page.waitForTimeout(400);
const after = await page.locator('.rv-pin').count();
check(mid !== before && after === before,
      'keyboard shortcuts fire once after three remounts (destroy() unbinds)');

await page.waitForTimeout(3000);
const dboard = await (await fetch(BASE + '/api/desktop')).json();
// Only the notes that were actually written. An abandoned pin is buried by the
// layer, and a stray keystroke that lands outside the editor is a shortcut,
// `n` arms a note, so a raw count here measures the test harness, not the app.
const written = dboard.notes.filter(n => n.text.trim());
const stamped = written.map(n => n.variant).sort();
check(written.length === 3, `all three written notes reached the store (${written.length})`);
check(stamped.includes('desktop') && stamped.includes('tablet') && stamped.includes('phone'),
      `notes carry the device they were taken on (${stamped.join(', ')})`);

/* The return leg runs LAST, deliberately. Closing a note takes it out of the
   Open list and off the glass, and every check that walks that list has to have
   had its turn first. This bit it: run from the middle, it silently pulled the
   row out from under the delete flow two hundred lines later. */
/* ---- The return leg ------------------------------------------------------- */
/*
   Status is PUSHED here, not polled out of a tracker, because the tracker this
   was built against reflects status in no query at all and a poller would have
   waited forever.
*/
/* With the connector secret when the dev server was started with one, as a
   real connector would send it. */
const closeIt = (body) => fetch(BASE + '/api/desktop/notes/' + qn.id + '/done', {
  method: 'POST',
  headers: Object.assign({ 'Content-Type': 'application/json' },
    process.env.NOTES_CONNECTOR_SECRET ? { Authorization: 'Bearer ' + process.env.NOTES_CONNECTOR_SECRET } : {}),
  body: JSON.stringify(body)
}).then(r => r.json());

const closed = await closeIt({ by: 'the-suite', ref: 'abc1234' });
check(closed.ok && closed.already === false, 'the fixer closes the note from outside');
const twice = await closeIt({ by: 'the-suite', ref: 'abc1234' });
check(twice.ok && twice.already === true,
      'and saying so twice changes nothing, so a retry cannot double up');

const injected = await closeIt({ by: 'https://evil.example/x' });
check(injected.ok === false,
      'a reference that looks like a link is refused, it would land on every reviewer glass');

const drained = await (await fetch(BASE + '/api/desktop/issues')).json();
check(!drained.issues.some(n => n.id === qn.id), 'and the queue lets it go');

/* The browser that wrote the note has to TAKE the answer. It still holds the
   note as open, so this is the merge rule doing its job: the return leg bumps
   `updated`, so the server's copy wins. */
/* No reload. The page that wrote the note is still open and still holds it as
   OPEN, and it has to take the answer on its own, from the sync poll, the way a
   reviewer's tab left open on a second monitor would. A test that reloaded
   first would prove only that the store had it right.

   Poll rather than sleep a fixed interval: the layer's own poll is ten seconds
   and a hard wait either flakes or wastes. */
let cameBack = null;
for (let i = 0; i < 30; i++) {
  cameBack = await page.evaluate((id) => {
    const n = (JSON.parse(localStorage.getItem('atlas_notes_v1') || '{}').notes || [])
                .find(x => x.id === id);
    return n ? { status: n.status, state: n.issue && n.issue.state,
                 by: n.issue && n.issue.closedBy } : null;
  }, qn.id);
  if (cameBack && cameBack.status === 'done') break;
  await page.waitForTimeout(700);
}
check(cameBack && cameBack.status === 'done' && cameBack.state === 'done',
      'the open tab that wrote it takes the answer, with no reload');
check(cameBack && cameBack.by === 'the-suite',
      `with a record of who closed it (${cameBack && cameBack.by})`);

/* What was done, in a sentence, for the reviewer: `reply` on the same leg. */
const answered = await closeIt({ by: 'the-suite', ref: 'abc1234', reply: 'The bars have room now' });
check(answered.ok && answered.already === false, 'closing again with a reply is news, not a repeat');
let heard = null;
for (let i = 0; i < 30; i++) {
  heard = await page.evaluate((id) => {
    const n = (JSON.parse(localStorage.getItem('atlas_notes_v1') || '{}').notes || [])
                .find(x => x.id === id);
    return n && n.issue ? n.issue.reply : null;
  }, qn.id);
  if (heard) break;
  await page.waitForTimeout(700);
}
check(heard === 'The bars have room now', `and the open tab has the reply too (${heard})`);

/* ---------------------------------------------------------------------------
   HELD IN A HAND, not drawn on a screen.

   The layer's coordinate space is the iframe's box, fixed at mount, and every
   mark is a fraction of it. The frame ASKED for a drawn phone, 390 × (844 - 54),
   and on a real handset its own media query overrode that to fill the window:
   390 × 604. Nobody told the layer, so it stretched a 790-tall drawing over a
   604-tall box.

   A mark therefore landed where the finger put it and then moved at 604/790 of
   the speed of the thing it was about: 47px adrift for every 200px scrolled,
   and the pin, which is positioned in CSS rather than inside the viewBox, slid
   away from its own drawing at a different rate again.

   Two checks: the invariant, and the thing the invariant is for.
--------------------------------------------------------------------------- */
console.log('\nHELD IN A HAND');
const hand = await (await browser.newContext({
  viewport: { width: 390, height: 664 }, isMobile: true, hasTouch: true
})).newPage();
await hand.goto(BASE + '/mobile/', { waitUntil: 'networkidle' });
await hand.waitForSelector('.rv-pin-layer', { timeout: 8000 });
await hand.waitForTimeout(1200);

/* The glass measured as LAYOUT, not as painted: the desktop frame scales the
   device with a transform, and a transform moves what a mark looks like without
   moving what it means. */
const space = await hand.evaluate(() => {
  const glass = document.querySelector('.rv-pin-layer');
  const vb = document.querySelector('svg.rv-ink').getAttribute('viewBox').split(/\s+/).map(Number);
  return { vw: vb[2], vh: vb[3], gw: glass.offsetWidth, gh: glass.offsetHeight };
});
check(Math.abs(space.vw - space.gw) <= 2 && Math.abs(space.vh - space.gh) <= 2,
      'the coordinate space a mark is stored in IS the glass it is drawn on' +
      (Math.abs(space.vh - space.gh) <= 2 ? '' : ': ' + JSON.stringify(space)));

await hand.locator('#review-slot [aria-label="Draw on it"]').click();
await hand.waitForTimeout(400);
const pad = await hand.evaluate(() => {
  const r = document.querySelector('.rv-pin-layer').getBoundingClientRect();
  return { x: r.x, y: r.y, w: r.width, h: r.height };
});
const my = pad.y + pad.h * 0.55;
await hand.mouse.move(pad.x + 70, my);
await hand.mouse.down();
for (let i = 1; i <= 8; i++) await hand.mouse.move(pad.x + 70 + i * 18, my);
await hand.mouse.up();
await hand.waitForTimeout(400);
/* On a phone a stroke is HELD until Done, so that a drawing can be as many
   strokes as it takes. Until then it is a draft and belongs to the finger, not
   to the page: it is the finished note that has to stay where it was put. */
await hand.locator('.rv-arm-done').click();
await hand.waitForTimeout(900);

/* Where the ink is, and where a piece of the app it was drawn over is, in the
   same coordinates. Scrolling must move the two of them by the same number. */
const where = () => hand.evaluate(() => {
  const fr = document.querySelector('iframe'), fo = fr.getBoundingClientRect();
  const sc = window.__sc || (window.__sc = (() => {
    let best = null, area = 0;
    fr.contentDocument.body.querySelectorAll('*').forEach((e) => {
      const ov = getComputedStyle(e).overflowY;
      if ((ov === 'auto' || ov === 'scroll') && e.scrollHeight - e.clientHeight > 4 && e.clientHeight > 240) {
        const a = e.clientWidth * e.clientHeight;
        if (a > area) { area = a; best = e; }
      }
    });
    return best;
  })());
  const path = document.querySelector('svg.rv-ink path, svg.rv-ink polyline');
  return { top: sc.scrollTop,
           ink: path ? path.getBoundingClientRect().y : null,
           app: fo.top + sc.querySelector('*').getBoundingClientRect().y };
});
const was = await where();
await hand.evaluate(() => {
  window.__sc.scrollTop += 200;
  window.__sc.dispatchEvent(new Event('scroll', { bubbles: true }));
});
await hand.waitForTimeout(600);
const now = await where();
const drift = Math.abs((now.ink - was.ink) - (now.app - was.app));
check(now.top - was.top === 200 && was.ink !== null && drift <= 2,
      `a mark travels with what it is about, to the pixel (${drift.toFixed(1)}px adrift over 200)`);

/* ---------------------------------------------------------------------------
   A GUEST ON SOMEBODY ELSE'S PAGE.

   The two ways this layer could hurt the site it is installed on, both found by
   reading rather than by anything going wrong, and both silent in the way that
   matters: nothing breaks, nothing is logged, and the damage is to whoever owns
   the page rather than to us.
--------------------------------------------------------------------------- */
console.log('\nA GUEST ON SOMEBODY ELSE\'S PAGE');

/* One: a keystroke belongs to whatever is focused. `a` opens All notes, and the
   guard read `e.target.tagName` -- but a listener on `document` sees the shadow
   HOST, not the field, so on any site built out of web components the customer's
   own search box lost every letter that happened to be a shortcut. */
await hand.evaluate(() => {
  class SnTestField extends HTMLElement {
    constructor() {
      super();
      this.attachShadow({ mode: 'open' }).innerHTML = '<input id="inner">';
    }
  }
  if (!customElements.get('sn-test-field')) customElements.define('sn-test-field', SnTestField);
  const host = document.createElement('sn-test-field');
  host.id = 'shadowhost';
  document.body.appendChild(host);
  const native = document.createElement('select');
  native.id = 'nativepick';
  native.innerHTML = '<option>apple</option><option>apricot</option>';
  document.body.appendChild(native);
});
await hand.waitForTimeout(150);

await hand.evaluate(() => document.getElementById('shadowhost').shadowRoot.getElementById('inner').focus());
await hand.keyboard.type('nah');
const shadowGot = await hand.evaluate(
  () => document.getElementById('shadowhost').shadowRoot.getElementById('inner').value);
check(shadowGot === 'nah',
      `a letter typed into a web component reaches it (got "${shadowGot}")`);

await hand.evaluate(() => document.getElementById('nativepick').focus());
const beforeSelect = await hand.evaluate(() => !!document.querySelector('.rv-drawer.open'));
await hand.keyboard.press('a');
await hand.waitForTimeout(250);
const afterSelect = await hand.evaluate(() => !!document.querySelector('.rv-drawer.open'));
check(beforeSelect === afterSelect,
      'and type-ahead in a native select is not stolen to open All notes');

/* Two: what a note carries away. `outerHTML` went into the note whole, so a pin
   dropped on a signed-in admin screen put hidden inputs and data attributes into
   the ticket. The shape is what re-anchoring needs; the values are what names a
   person. */
/* On the embed page, where the layer sits directly on an ordinary document
   rather than beside a framed prototype -- which is the shape a customer's own
   site has, and the only place an element of the page is something a pin can
   actually be dropped on. */
const host = await (await browser.newContext({ viewport: { width: 1200, height: 900 } })).newPage();
await host.goto(BASE + '/embed/demo.html', { waitUntil: 'networkidle' });
await host.waitForSelector('.rv-pin-layer', { timeout: 8000 });
await host.waitForTimeout(800);

const spot = await host.evaluate(() => {
  const box = document.createElement('div');
  box.className = 'row money';
  box.setAttribute('data-testid', 'order-row');
  box.setAttribute('data-user-id', 'usr_8842199');
  box.style.cssText = 'position:fixed;left:20px;top:300px;width:200px;height:60px;background:#fff;z-index:5';
  box.innerHTML = '<input type="hidden" name="csrf_token" value="s3cr3t-tok3n-value">' +
                  '<span>Ada Lovelace</span>';
  document.body.appendChild(box);
  const r = box.getBoundingClientRect();
  return { x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2) };
});
// No reaching here: the embed's rail (.sn-embed-rail) is its own, not the
// harness shell's, and it starts on screen.
await host.locator('[aria-label="Add note"]').first().click();
await host.mouse.click(spot.x, spot.y);
await host.waitForTimeout(600);

const target = await host.evaluate(() => {
  // Whichever key this build keeps its notes under: the layer takes it from
  // opts, so hard-coding one makes the test pass or fail for the wrong reason.
  for (let i = 0; i < localStorage.length; i++) {
    let db;
    try { db = JSON.parse(localStorage.getItem(localStorage.key(i))); } catch (e) { continue; }
    if (!db || !Array.isArray(db.notes) || !db.notes.length) continue;
    const withTarget = db.notes.filter(n => n && n.target);
    if (withTarget.length) return withTarget[withTarget.length - 1].target;
  }
  return null;
});
check(target && typeof target.html === 'string',
      'a dropped pin records what it was about');
check(!!target && !/s3cr3t-tok3n-value/.test(target.html) && !/usr_8842199/.test(target.html),
      'and carries no attribute value the reviewer was never shown');
check(!!target && /data-testid="order-row"/.test(target.html) && /input/.test(target.html),
      'while keeping the shape that finds the element again');

/* ---------------------------------------------------------------------------
   TAKING THE PICTURE, NOT BEING HANDED ONE

   A note could always carry an image somebody pasted or picked. Nothing ever
   took one, which meant the developer reading the ticket usually had words and
   a link and no sight of the problem.

   The thing worth testing is not that a JPEG appears. It is that the layer
   steps out of its own photograph and then comes back: a capture that leaves
   the composer in the shot is useless, and one that leaves the page with no
   toolbar is broken. */
console.log('\n\x1b[1mTAKING THE PICTURE\x1b[0m');

await page.goto(BASE + '/mobile/', { waitUntil: 'networkidle' });
await page.waitForTimeout(900);
{
  /* Opened the same way the composer section above opens it: arm, then click
     the GLASS at a fraction of itself. Aiming at a row inside the prototype
     looked more realistic and was not: by this point in the run the board
     carries markers, and a click meant for the app lands on one of them
     instead, which is the failure the README warns about. */
  await reachToolbar(page);
  await page.locator('#review-slot [aria-label="Add note"]').click();
  await page.waitForTimeout(300);
  const glass = await page.locator('.rv-pin-layer').first().boundingBox();
  await page.mouse.click(glass.x + glass.width * 0.28, glass.y + glass.height * 0.3);
  await page.waitForTimeout(700);
  const who = page.locator('.rv-who input').first();
  if (await who.count() && await who.isVisible()) { await who.fill('Priya'); await page.waitForTimeout(150); }
  check(await page.locator('.rv-card').count() > 0,
        'a composer is open to take the picture from');

  const canShoot = await page.evaluate(
    () => !!(navigator.mediaDevices && navigator.mediaDevices.getDisplayMedia));
  const shootBtn = page.locator('.rv-compose-ic[aria-label="Capture the screen"], ' +
                                '.rv-compose-ic[title="Capture the screen"]');
  const shown = await shootBtn.count() > 0;
  check(canShoot === shown,
        `Capture is offered exactly where the browser can do it (api ${canShoot}, button ${shown})`);

  /* The mechanism, asserted directly rather than by eye: with the capture class
     on, the composer is invisible and the MARK is not. Getting this backwards
     produces a photograph of the tool instead of the problem. */
  const seen = await page.evaluate(() => {
    const root = document.documentElement;
    root.classList.add('rv-shooting');
    const vis = s => { const e = document.querySelector(s);
                       return e ? getComputedStyle(e).visibility : 'absent'; };
    const out = { compose: vis('.rv-compose'), pin: vis('.rv-pin') };
    root.classList.remove('rv-shooting');
    out.after = vis('.rv-compose');
    return out;
  });
  check(seen.compose === 'hidden', 'the composer steps out of the picture');
  check(seen.pin !== 'hidden', 'and the mark stays in it, so the shot says where to look');
  check(seen.after === 'visible', 'and the composer comes back afterwards');

  if (shown) {
    const thumbs = () => page.locator('.rv-compose img').count();
    const before = await thumbs();
    await shootBtn.first().click();
    await page.waitForTimeout(3000);
    const after = await thumbs();
    check(after === before + 1, `pressing Capture puts a picture on the note (${before} -> ${after})`);
    const src = await page.evaluate(() => {
      const i = document.querySelector('.rv-compose img');
      return i ? i.src.slice(0, 22) : '';
    });
    check(src === 'data:image/jpeg;base64',
          'and it is a real jpeg the note carries, not a link to somewhere');
    check(!(await page.evaluate(() => document.documentElement.classList.contains('rv-shooting'))),
          'and the layer is visible again when it is over');
  }
}

/* THE PICTURE GOES THROUGH A FRAME. A review site can show its app inside a
   phone: a page that is a frame, with the app in a same-origin iframe, and the
   tag on both. A note's picture used to show the phone with nothing on its
   screen (an SVG drawn as an image loads no frames), and a comment holding
   "--", ordinary in HTML and illegal in XML, lost the picture altogether.
   And in the picture every animation starts again, so a screen that fades in
   was drawn at its first frame: invisible. */
{
  const ctx = await browser.newContext({ viewport: { width: 1100, height: 900 } });
  const fp = await ctx.newPage();
  const tag = '<script src="/embed/notefix-embed.js" data-project="Framed"></script>';
  await fp.route('**/embed/__framed.html', r => r.fulfill({ contentType: 'text/html', body:
    '<!doctype html><html><head><meta charset="utf-8"><title>Framed</title>' +
    '<!-- served for review.py setup --frame phone -->' +
    '<style>html,body{margin:0;height:100%;background:#111}' +
    '.app{position:absolute;left:300px;top:100px;width:400px;height:700px;border:0}</style></head>' +
    '<body><iframe class="app" src="/embed/__inner.html"></iframe>' + tag + '</body></html>' }));
  await fp.route('**/embed/__inner.html', r => r.fulfill({ contentType: 'text/html', body:
    '<!doctype html><html><head><meta charset="utf-8"><title>Inner</title>' +
    // The app's screen comes in the way real apps' do: an animation from invisible, with its
    // delay. A picture drew it at the first frame, which is nothing at all.
    '<style>body{margin:0;background:#fff}h1{margin:0;padding:30px}' +
    '@keyframes scrb{from{opacity:0;transform:translateY(16px)}to{opacity:1;transform:none}}</style></head>' +
    '<body><div style="position:absolute;inset:0;background:rgb(255,0,170);animation:scrb .5s ease .08s both">' +
    '<h1 id="hi">Evening, Graham</h1></div>' + tag + '</body></html>' }));
  await fp.goto(BASE + '/embed/__framed.html', { waitUntil: 'networkidle' });
  await fp.waitForTimeout(800);
  await fp.locator('[aria-label="Add note"]').first().click();
  await fp.mouse.click(500, 500);                       // inside the app's frame
  let shot = null;
  for (let i = 0; i < 20 && !shot; i++) {
    await fp.waitForTimeout(400);
    shot = await fp.evaluate(() => {
      for (let i = 0; i < localStorage.length; i++) {
        let db; try { db = JSON.parse(localStorage.getItem(localStorage.key(i))); } catch (e) { continue; }
        const n = db && Array.isArray(db.notes) && db.notes.find(x => x.shots && x.shots.length);
        if (n) return n.shots[0];
      }
      return null;
    });
  }
  check(!!shot, 'a note on a page with its app in a frame gets a picture');
  const px = shot && await fp.evaluate(src => new Promise(ok => {
    const im = new Image();
    im.onload = () => {
      const c = document.createElement('canvas'); c.width = im.width; c.height = im.height;
      const x = c.getContext('2d'); x.drawImage(im, 0, 0);
      // The middle of the frame, scaled to the picture: the app's own colour, not an empty box.
      const s = im.width / innerWidth;
      ok(Array.from(x.getImageData(Math.round(500 * s), Math.round(650 * s), 1, 1).data));
    };
    im.onerror = () => ok(null);
    im.src = src;
  }), shot);
  check(px && px[0] > 200 && px[1] < 60 && px[2] > 120,
        `and the app inside the frame is in it (pixel ${px && px.slice(0, 3)})`);
  await ctx.close();
}

check(nativeDialogs.length === 0,
      'not one native confirm() or alert() in the whole run' +
      (nativeDialogs.length ? ', ' + nativeDialogs.join('; ') : ''));

await browser.close();
console.log(fails ? `\n\x1b[31m${fails} FAILED\x1b[0m\n` : '\n\x1b[32mall checks passed\x1b[0m\n');
process.exit(fails ? 1 : 0);
