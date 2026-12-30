/*
   Notefix as a new owner meets it, in a real browser, start to finish.

       node test/cloud.mjs

   Starts its own Notefix server (no mail server, test mode, a throwaway data
   folder) and a stand-in customer site on another origin, then:

     1. an owner signs up, names a project, gives the site, gets the tag
     2. a guest on the site leaves a note, and the dashboard ticks
     3. somebody signs in through the window the site opens, and their note
        carries their account
     4. the owner changes the project's address, and the site carries on
        as whoever each browser was
     5. the same tag on a site that is not the project's shows nothing

   Needs nothing running beforehand; `npm install playwright` once.
*/
import { chromium } from 'playwright';
import { spawn } from 'node:child_process';
import http from 'node:http';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import net from 'node:net';

const ROOT = path.dirname(path.dirname(new URL(import.meta.url).pathname));
let fails = 0;
const ok  = (m) => console.log('  \x1b[32m✓\x1b[0m ' + m);
const bad = (m) => { fails++; console.log('  \x1b[31m✗\x1b[0m ' + m); };
const check = (c, m) => c ? ok(m) : bad(m);

const sparePort = () => new Promise((res) => {
  const s = net.createServer().listen(0, '127.0.0.1', () => { const p = s.address().port; s.close(() => res(p)); });
});

const DATA = fs.mkdtempSync(path.join(os.tmpdir(), 'notefix-cloud-'));
const CLOUD_PORT = await sparePort();
const SITE_PORT = await sparePort();
const CLOUD = `http://127.0.0.1:${CLOUD_PORT}`;
const SITE = `http://localhost:${SITE_PORT}`;        // another origin than the server
const FOREIGN = `http://127.0.0.1:${SITE_PORT}`;     // the same page, not one of the project's sites

const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => !/^(NOTIFY_SMTP|NOTEFIX_SMTP|NOTEFIX_PUBLIC)/.test(k)));
const store = spawn('python3', [path.join(ROOT, 'packages/store/server.py')], {
  env: { ...env, NOTES_DATA: DATA, NOTES_PORT: String(CLOUD_PORT), NOTES_BOARDS: 'review', NOTEFIX_DEV: '1', NOTEFIX_SIGNUP: 'open' },
  stdio: ['ignore', 'pipe', 'pipe']
});
let storeLog = '';
store.stdout.on('data', (d) => { storeLog += d; });
store.stderr.on('data', (d) => { storeLog += d; });

let SLUG = 'northwind';       // the address the site's tag uses, as its owner pastes it
const PAGE = () => `<!doctype html><meta charset="utf-8"><title>Northwind</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>body{font:17px/1.6 Georgia,serif;margin:0;padding:60px 120px}p{max-width:34em}</style>
<h1>Power for eleven thousand homes</h1>
<p id="para">Three onshore wind sites and one run-of-river scheme feed a shared substation. Everything
we sell is generated within forty miles of the meter it reaches.</p>
<p style="height:900px"></p>
<script src="${CLOUD}/v1/notefix-embed.js" data-project="${SLUG}" defer></script>`;
const site = http.createServer((req, res) => {
  res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
  res.end(PAGE());
}).listen(SITE_PORT, '127.0.0.1');

for (let i = 0; i < 100; i++) {
  try { if ((await fetch(CLOUD + '/health')).ok) break; } catch (e) { /* not yet */ }
  await new Promise((r) => setTimeout(r, 100));
}

const browser = await chromium.launch();
const errors = [];
const watch = (page, who) => page.on('console', (m) => {
  if (m.type() === 'error') errors.push(`${who}: ${m.text()}`);
});

try {
  /* ---- 1. The owner ------------------------------------------------------ */
  console.log('\nTHE OWNER');
  const owner = await (await browser.newContext()).newPage();
  watch(owner, 'owner');
  await owner.goto(CLOUD + '/app');
  check(/Sign in to Notefix/.test(await owner.textContent('h1')), 'signed out, /app asks for an email');
  await owner.fill('input[name=email]', 'olive@northwind.test');
  await owner.click('main button[type=submit]');
  check(/Check your email/.test(await owner.textContent('h1')), 'and says to check email');
  await owner.click('text=Open the link');
  await owner.click('main button[type=submit]');
  await owner.fill('input[name=name]', 'Olive');
  await owner.click('main button[type=submit]');
  await owner.waitForSelector('input[name=site]', { timeout: 8000 }).catch(() => {});
  check(await owner.isVisible('input[name=site]'), 'a project is named and placed on one page');
  await owner.fill('input[name=name]', 'Northwind');
  await owner.fill('input[name=site]', `localhost:${SITE_PORT}`);
  check(await owner.isChecked('input[name=who][value=team]'),
        'a new project keeps to its members until asked otherwise');
  await owner.check('input[name=who][value=anyone]');
  await owner.click('text=Create project');
  const tag = await owner.textContent('#tag');
  check(tag.includes(`${CLOUD}/v1/notefix-embed.js`) && /data-project="northwind-[a-z2-9]{6}"/.test(tag),
        'the project page gives the tag to paste, with an address nobody can guess');
  check(/0 of 4/.test(await owner.textContent('.cardhead')), 'with a checklist at nothing done');
  await owner.click('nav.tabs >> text=Settings');
  await owner.fill('input[name=slug]', 'northwind');
  await owner.click('button:text-is("Change")');
  check(/Change the address to northwind\?/.test(await owner.textContent('main')), 'an owner picks their own address, and is asked first');
  await owner.click('button:text-is("Change the address")');
  check((await owner.textContent('#tag')).includes('data-project="northwind"'), 'and gets the new tag');
  await owner.goto(CLOUD + '/app/p/northwind');

  /* ---- 2. A guest ------------------------------------------------------------ */
  console.log('\nA GUEST ON THE SITE');
  const guest = await (await browser.newContext({ viewport: { width: 1280, height: 800 } })).newPage();
  watch(guest, 'guest');
  await guest.goto(SITE + '/');
  await guest.waitForSelector('.sn-embed-rail .rv-btn', { timeout: 8000 });
  check(true, 'the tag loads the toolbar from the server');
  const para = await guest.locator('#para').boundingBox();
  await guest.mouse.click(5, 5);
  await guest.keyboard.press('n');
  await guest.mouse.click(para.x + 120, para.y + 12);
  await guest.waitForSelector('.rv-compose textarea');
  check(await guest.locator('.rv-who-signin').count() === 1, 'the note box offers Sign in beside the name');
  await guest.fill('.rv-who-inline input', 'Gus');
  await guest.click('.rv-compose textarea');
  await guest.keyboard.type('This paragraph is too long');
  await guest.keyboard.press('Meta+Enter');
  await guest.waitForTimeout(2500);
  const board1 = await (await fetch(CLOUD + '/api/p/northwind/home', { headers: { Origin: SITE } })).json();
  check(board1.notes.length === 1 && board1.notes[0].by === 'Gus' && !board1.notes[0].account,
        'the note reaches the server, as a guest\'s');
  await owner.reload();
  check(/1 of 4/.test(await owner.textContent('.cardhead')) && /home/.test(await owner.textContent('body')),
        'the dashboard ticks "Put Notefix on your site" and lists the board');

  /* ---- 3. Signing in on the site ------------------------------------------------ */
  console.log('\nSIGNING IN ON THE SITE');
  const mctx = await browser.newContext({ viewport: { width: 1280, height: 800 } });
  const mia = await mctx.newPage();
  watch(mia, 'mia');
  await mia.goto(SITE + '/');
  await mia.waitForSelector('.sn-embed-rail .rv-btn', { timeout: 8000 });
  await mia.mouse.click(5, 5);
  await mia.keyboard.press('n');
  await mia.mouse.click(para.x + 300, para.y + 40);
  await mia.waitForSelector('.rv-who-signin');
  const [pop] = await Promise.all([mia.waitForEvent('popup'), mia.click('.rv-who-signin')]);
  watch(pop, 'popup');
  await pop.waitForLoadState();
  check(/Sign in with Notefix/.test(await pop.textContent('h1')), 'Sign in opens the server\'s window');
  await pop.fill('input[name=email]', 'mia@northwind.test');
  await pop.click('main button[type=submit]');
  await pop.waitForSelector('#waiting');
  const [tab] = await Promise.all([mctx.waitForEvent('page'), pop.click('text=Open the link')]);
  await tab.waitForLoadState();
  await tab.click('main button[type=submit]');
  check(/You are signed in/.test(await tab.textContent('h1')), 'the email\'s link, in its own tab, says to go back');
  await pop.waitForSelector('input[name=name]', { timeout: 8000 });
  check(true, 'the waiting window carries on by itself');
  await pop.fill('input[name=name]', 'Mia');
  await pop.click('main button[type=submit]');
  await pop.click('text=Continue as Mia');
  await pop.waitForEvent('close', { timeout: 5000 }).catch(() => {});
  check(pop.isClosed(), 'and closes once it has handed over');
  await mia.waitForTimeout(1500);
  const saved = await mia.evaluate(() => JSON.parse(localStorage.getItem('notefix_auth_northwind') || 'null'));
  check(saved && saved.name === 'Mia' && typeof saved.token === 'string', 'the site keeps the sign-in for this project');
  check(await mia.locator('.rv-compose textarea').count() === 1,
        'the note she was starting is still open');
  check(await mia.locator('.rv-who-inline').count() === 0, 'and no longer asks her to type a name');
  await mia.click('.rv-compose textarea');
  await mia.keyboard.type('Which four sites?');
  await mia.keyboard.press('Meta+Enter');
  await mia.waitForTimeout(2500);
  const board2 = await (await fetch(CLOUD + '/api/p/northwind/home', { headers: { Origin: SITE } })).json();
  const hers = board2.notes.find((n) => n.text === 'Which four sites?');
  check(hers && hers.by === 'Mia' && hers.account && hers.account.name === 'Mia',
        'and the note carries her account, set by the server');
  await mia.keyboard.press('a');
  await mia.locator('.rv-drawer [aria-label="Settings"]').click();
  await mia.waitForSelector('.rv-account button');
  check(/Signed in as mia@northwind.test/.test(await mia.textContent('.rv-account')) &&
        await mia.locator('.rv-name-row input').evaluate((i) => i.readOnly),
        'Settings says who is signed in, and the name is the account\'s');
  await mia.click('.rv-account button');
  await mia.waitForTimeout(1500);
  check(await mia.evaluate(() => localStorage.getItem('notefix_auth_northwind')) === null,
        'Sign out forgets it on the site');
  /* Done with Mia, and she has to GO rather than sit there: the project's
     address changes further down, and a page left open on the old tag keeps
     polling an address that now refuses it, which is correct behaviour and a
     console error every ten seconds. It is her poll, not the product, that the
     final sweep was catching. */
  await mctx.close();

  /* ---- 3b. The guest signs up, and keeps the note --------------------------------- */
  console.log('\nA GUEST WHO SIGNS UP');
  await guest.reload();
  await guest.waitForSelector('.sn-embed-rail .rv-btn', { timeout: 8000 });
  await guest.mouse.click(5, 5);
  await guest.keyboard.press('a');
  await guest.waitForSelector('.rv-drawer .rv-row');
  check(/Gus \(guest\)/.test(await guest.textContent('.rv-drawer .rv-row')),
        'a note from somebody not signed in is marked guest');
  await guest.locator('.rv-drawer [aria-label="Settings"]').click();
  await guest.waitForSelector('.rv-account button');
  const [gpop] = await Promise.all([guest.waitForEvent('popup'), guest.click('.rv-account button')]);
  await gpop.waitForLoadState();
  await gpop.fill('input[name=email]', 'gus@northwind.test');
  await gpop.click('main button[type=submit]');
  await gpop.waitForSelector('#waiting');
  const [gtab] = await Promise.all([gpop.context().waitForEvent('page'), gpop.click('text=Open the link')]);
  await gtab.waitForLoadState();
  await gtab.click('main button[type=submit]');
  await gpop.waitForSelector('input[name=name]', { timeout: 8000 });
  await gpop.fill('input[name=name]', 'Gus Grant');
  await gpop.click('main button[type=submit]');
  await gpop.click('text=Continue as Gus Grant');
  await guest.waitForSelector('text=Keep your notes?', { timeout: 8000 });
  check(/You left a note on Northwind as a guest/.test(await guest.textContent('.rv-modal')),
        'signed in, the browser that wrote a note as a guest is asked to keep it');
  await guest.click('.rv-modal button:text-is("Keep it")');
  await guest.waitForTimeout(1500);
  const board3 = await (await fetch(CLOUD + '/api/p/northwind/home', { headers: { Origin: SITE } })).json();
  const gus = board3.notes.find((n) => n.text === 'This paragraph is too long');
  check(gus && gus.account && gus.account.name === 'Gus Grant' && gus.by === 'Gus Grant',
        'kept: the note is under the account now, with its name');

  /* ---- 3c. Members only ----------------------------------------------------------- */
  console.log('\nMEMBERS ONLY');
  /* Park the guest's page for the length of this section. She is signed out
     and hers is a real browser left open on the site, so every poll she makes
     while guests are off is a 401 — correct, and exactly what the console
     sweep at the end is there to notice. She comes back at the bottom. */
  await guest.goto('about:blank');
  await owner.goto(CLOUD + '/app/p/northwind/people');
  await owner.uncheck('input[name=guests]');
  check(await owner.locator('.under.off').count() === 1, 'the options under the switch dim with it');
  await owner.click('text=Save');
  const visitor = await (await browser.newContext({ viewport: { width: 1280, height: 800 } })).newPage();
  watch(visitor, 'visitor');
  await visitor.goto(SITE + '/');
  await visitor.waitForSelector('.sn-embed-gate-button', { state: 'attached', timeout: 8000 });
  check(await visitor.locator('.sn-embed-rail .rv-btn').count() === 0 && await visitor.locator('.rv-pin').count() === 0,
        'with guests off, a visitor sees no notes');
  check(/Sign in to Northwind/.test(await visitor.textContent('.sn-embed-gate-tip')),
        'only a way to sign in, and why');
  check(!/Leave a note on this page/.test(await visitor.textContent('.sn-embed-rail')),
        'and is not also invited to leave a note they cannot leave');
  /* The same page on a phone. Nothing mounts the layer here, so nothing stamps
     a dock and nothing sets the layer's own phone class: the embed has to know
     it is on a phone by itself, or the only control a visitor has is a 54px
     column of one button floating against the right edge. */
  const gated = await (await browser.newContext({
    viewport: { width: 390, height: 664 }, isMobile: true, hasTouch: true
  })).newPage();
  watch(gated, 'gated');
  await gated.goto(SITE + '/');
  await gated.waitForSelector('.sn-embed-gate-button', { timeout: 8000 });
  await gated.waitForTimeout(6000);          // past the first-visit hello
  // The bar starts put away on a phone, so the page is seen first: Notes brings it up.
  await gated.locator('.sn-tab').tap();
  await gated.waitForTimeout(700);
  const gateBar = await gated.evaluate(() => {
    const r = document.querySelector('.sn-embed-rail').getBoundingClientRect();
    return { phone: document.documentElement.classList.contains('sn-phone'),
             x: Math.round(r.left), w: Math.round(r.width), bottom: Math.round(r.bottom) };
  });
  check(gateBar.phone && gateBar.x === 0 && gateBar.w === 390 && gateBar.bottom <= 664,
        'on a phone, Sign in is a bar along the bottom, with no layer to say so');
  await gated.locator('.sn-embed-gate-button').tap();   // it is reachable, and it works
  await gated.waitForTimeout(600);
  await gated.context().close();
  await owner.check('input[name=guests]');
  await owner.click('text=Save');
  await guest.goto(SITE + '/');                       // she is back
  await guest.waitForSelector('.sn-embed-rail .rv-btn', { timeout: 8000 });

  /* ---- 4. A new address ---------------------------------------------------------- */
  console.log('\nA NEW ADDRESS');
  await owner.goto(CLOUD + '/app/p/northwind/settings');
  await owner.fill('input[name=slug]', 'northwind-live');
  await owner.click('button:text-is("Change")');
  await owner.click('button:text-is("Change the address")');
  const reviewerBefore = await guest.evaluate(() => localStorage.getItem('sn_reviewer_northwind'));
  SLUG = 'northwind-live';
  await guest.reload();
  await guest.waitForSelector('.sn-embed-rail .rv-btn', { timeout: 8000 });
  await guest.waitForTimeout(800);
  const carried = await guest.evaluate(() => JSON.parse(localStorage.getItem('notefix_auth_northwind-live') || 'null'));
  check(carried && carried.name === 'Gus Grant', 'with the new tag, a browser signed in under the old address still is');
  check(await guest.evaluate(() => localStorage.getItem('sn_reviewer_northwind-live')) === reviewerBefore,
        'and keeps the key that makes its guest notes its own');
  await guest.mouse.click(5, 5);
  await guest.keyboard.press('a');
  await guest.waitForSelector('.rv-drawer .rv-row');
  check(/This paragraph is too long/.test(await guest.textContent('.rv-drawer')), 'the notes are all there');
  check((await (await fetch(CLOUD + '/api/p/northwind', { headers: { Origin: SITE } })).status) === 403,
        'and the old address answers nothing');
  await owner.goto(CLOUD + '/app/p/northwind/people');
  check(owner.url().endsWith('/app/p/northwind-live/people'), 'an old dashboard link finds the project');

  /* ---- 4b. On a phone -------------------------------------------------------------
     Half the people who are ever shown a staging site are shown it on a phone,
     and for a while what they got was the toolbar with nothing behind it: the
     layer stood down below 560px and hid its own pins, ink and drawer, while
     the buttons, which belong to the embed and not to the layer, stayed. Every
     check here is one that failed then. */
  console.log('\nON A PHONE');
  const phone = await (await browser.newContext({
    viewport: { width: 390, height: 664 }, isMobile: true, hasTouch: true,
    userAgent: 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 ' +
               '(KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1'
  })).newPage();
  watch(phone, 'phone');
  await phone.goto(SITE + '/');
  await phone.waitForSelector('.sn-embed-rail .rv-btn', { timeout: 8000 });
  await phone.waitForTimeout(900);
  check(await phone.evaluate(() => document.documentElement.classList.contains('rv-phone')),
        'the layer lays itself out for a phone rather than switching off');
  check(await phone.locator('.sn-tab').isVisible(), 'the bar starts put away, with a Notes button to bring it up');
  await phone.locator('.sn-tab').tap();
  await phone.waitForTimeout(6000);          // past the first-tap hello
  const bar = await phone.evaluate(() => {
    const r = document.querySelector('.sn-embed-rail').getBoundingClientRect();
    return { w: Math.round(r.width), x: Math.round(r.left), bottom: Math.round(r.bottom) };
  });
  check(bar.x === 0 && bar.w === 390 && bar.bottom <= 664,
        'the toolbar is on screen along the bottom, not parked off the edge');
  check(await phone.locator('.rv-pin').count() > 0, 'the notes already on the page are visible');
  /* Every mark is a fraction of the coordinate space, and the whole drawing is
     one SVG whose viewBox is that space stretched over the glass. So if the two
     ever disagree, a mark lands where the finger put it and then travels at the
     wrong SPEED: it comes adrift a little further with every pixel scrolled.
     The framed demo had exactly this, by nearly 200px of height. */
  const space = await phone.evaluate(() => {
    const glass = document.querySelector('.rv-pin-layer');
    const vb = document.querySelector('svg.rv-ink').getAttribute('viewBox').split(/\s+/).map(Number);
    return { vw: vb[2], vh: vb[3], gw: glass.offsetWidth, gh: glass.offsetHeight };
  });
  check(Math.abs(space.vw - space.gw) <= 2 && Math.abs(space.vh - space.gh) <= 2,
        'the coordinate space a mark is stored in IS the glass it is drawn on' +
        (Math.abs(space.vh - space.gh) <= 2 ? '' : ': ' + JSON.stringify(space)));

  // Leave one with a thumb: arm, tap the page, type, send.
  await phone.locator('.sn-embed-rail .rv-btn').first().tap();
  await phone.waitForTimeout(400);
  check(await phone.locator('.rv-pin-layer.arming').count() === 1, 'Add note arms something a tap can reach');
  await phone.touchscreen.tap(190, 300);
  await phone.waitForTimeout(900);
  const sheet = await phone.evaluate(() => {
    const d = document.querySelector('.rv-drawer');
    const r = d.getBoundingClientRect();
    return { open: d.classList.contains('open'), x: Math.round(r.left), w: Math.round(r.width), top: Math.round(r.top) };
  });
  check(sheet.open && sheet.x === 0 && sheet.w === 390 && sheet.top > 0,
        'the note opens in a sheet up from the bottom, not a panel in from the side');
  /* And the sheet is THE NOTE, not the filing cabinet: no filters, no search,
     nobody else's notes, and short enough to leave the thing being written
     about on screen. The toolbar is gone with them; those are tools for the
     page, and this is a sentence. */
  const alone = await phone.evaluate(() => {
    const d = document.querySelector('.rv-drawer');
    const seen = (q) => [...d.querySelectorAll(q)].filter((e) => e.offsetParent).length;
    return { one: d.classList.contains('rv-one'),
             rows: seen('.rv-row'), furniture: seen('.rv-filters, .rv-search'),
             height: Math.round(d.getBoundingClientRect().height),
             /* GONE. Asked as what gone MEANS - nothing to see and nothing to
                hit - rather than as where it went, because where it went has
                changed once already: it used to slide off the bottom, which
                from the top of a full-height sheet meant travelling the whole
                screen to get there, and it now fades where it stands. A check
                written against the mechanism would have had to be rewritten
                for that, which is a check that was measuring the wrong thing. */
             barGone: (function () {
               var b = document.querySelector('.sn-embed-rail');
               var c = getComputedStyle(b);
               return (+c.opacity === 0 || b.getBoundingClientRect().top >= innerHeight) &&
                      c.pointerEvents === 'none';
             })() };
  });
  const onlyIt = alone.one && alone.rows === 1 && alone.furniture === 0 &&
                 alone.height < 400 && alone.barGone;
  check(onlyIt,
        'and the sheet is that one note, not the whole list' +
        (onlyIt
          ? '' : ': ' + JSON.stringify(alone)));
  /* iOS zooms the whole page in, and does not zoom back out, when a field
     under 16px takes focus. Every field the layer owns is 16px on a phone. */
  const small = await phone.evaluate(() => [...document.querySelectorAll(
      '.rv-drawer input, .rv-drawer textarea, .rv-drawer select')]
    .filter((f) => f.offsetParent && parseFloat(getComputedStyle(f).fontSize) < 16)
    .map((f) => f.className || f.tagName));
  check(small.length === 0,
        'no field is small enough for iOS to zoom into' + (small.length ? ': ' + small.join(', ') : ''));
  await phone.fill('.rv-row.editing textarea', 'The total is wrong on my phone.');
  const who = phone.locator('.rv-row.editing .rv-who-inline input, .rv-row.editing .rv-who input').first();
  if (await who.count()) await who.fill('Pam Phone');
  await phone.waitForTimeout(200);
  await phone.locator('.rv-row.editing .rv-send').tap();
  await phone.waitForTimeout(900);
  check(/The total is wrong on my phone/.test(await phone.textContent('.rv-drawer')),
        'and it is saved, from the phone');
  /* Sent, so the sheet has done its job and gets off the page. It came up to
     hold this note; it is not the list, and it was never asked to be. */
  check(await phone.evaluate(() => !document.querySelector('.rv-drawer').classList.contains('open')),
        'and then gets out of the way instead of sitting there as the whole list');

  /* MARKING UP takes as many strokes as it takes. Each one used to become a
     note the moment the finger came up, which on a phone meant the panel rose
     over the half of the page the next stroke was going in. */
  const pinsBefore = await phone.locator('.rv-pin').count();
  await phone.locator('.sn-embed-rail button[aria-label*="Draw" i]').first().tap();
  await phone.waitForTimeout(400);
  /* A touch browser decides what a drag is for before anyone gets a say, and
     its default answer is "a scroll": it then takes the gesture and sends
     pointercancel, which ended a stroke a few pixels in while the page slid
     under the finger. Only a stroke says otherwise — a drag with the PIN armed
     is somebody scrolling to what they want to point at. */
  const grip = await phone.evaluate(() => ({
    drawing: getComputedStyle(document.querySelector('.rv-pin-layer')).touchAction,
    page: getComputedStyle(document.documentElement).overscrollBehavior
  }));
  check(grip.drawing === 'none' && grip.page === 'none',
        'the drag belongs to the drawing, not to the page it is on' +
        (grip.drawing === 'none' && grip.page === 'none' ? '' : ': ' + JSON.stringify(grip)));
  const stroke = async (x, y, dx, dy) => {
    await phone.mouse.move(x, y);
    await phone.mouse.down();
    for (let i = 1; i <= 6; i++) await phone.mouse.move(x + (dx * i) / 6, y + (dy * i) / 6);
    await phone.mouse.up();
    await phone.waitForTimeout(350);
  };
  await stroke(90, 180, 140, 40);
  const mid = await phone.evaluate(() => ({
    sheet: document.querySelector('.rv-drawer').classList.contains('open'),
    done: !document.querySelector('.rv-arm-done').hidden
  }));
  check(!mid.sheet && mid.done,
        'one stroke leaves the page alone and offers Done, instead of opening the panel');
  await stroke(110, 250, 120, 30);
  check(!(await phone.evaluate(() => document.querySelector('.rv-drawer').classList.contains('open'))),
        'and a second stroke goes on the same drawing, with the page still clear');
  await phone.locator('.rv-arm-done').tap();
  await phone.waitForTimeout(900);
  const drawn = await phone.evaluate(() => ({
    sheet: document.querySelector('.rv-drawer').classList.contains('open'),
    one: document.querySelector('.rv-drawer').classList.contains('rv-one'),
    pins: document.querySelectorAll('.rv-pin').length
  }));
  check(drawn.sheet && drawn.one && drawn.pins === pinsBefore + 1,
        'and Done makes the two of them one note' +
        (drawn.pins === pinsBefore + 1 ? '' : ': ' + JSON.stringify(drawn)));
  await phone.touchscreen.tap(40, 120);        // put the empty note back
  await phone.waitForTimeout(700);
  check(await phone.evaluate(() =>
          getComputedStyle(document.querySelector('.rv-pin-layer')).touchAction === 'auto'),
        'and the page has its own gestures back the moment the drawing ends');

  /* All notes, asked for by name, IS the list, and then the toolbar is the top
     of it: one panel in one glass, the bar being the half with the corners. */
  await phone.locator('.sn-embed-rail button[aria-label*="All notes" i]').first().tap();
  await phone.waitForTimeout(700);
  const joined = await phone.evaluate(() => {
    const bar = document.querySelector('.sn-embed-rail'), sh = document.querySelector('.rv-drawer');
    const b = bar.getBoundingClientRect(), s = sh.getBoundingClientRect();
    const cb = getComputedStyle(bar), cs = getComputedStyle(sh);
    return { open: sh.classList.contains('open'), one: sh.classList.contains('rv-one'),
             gap: s.top - b.bottom, sameGlass: cb.backgroundColor === cs.backgroundColor,
             barRounded: parseFloat(cb.borderTopLeftRadius) > 0,
             sheetSquare: parseFloat(cs.borderTopLeftRadius) === 0 };
  });
  // Flush to the pixel grid: a sheet height in vh lands on a fraction.
  const asOne = joined.open && !joined.one && Math.abs(joined.gap) <= 1 &&
                joined.sameGlass && joined.barRounded && joined.sheetSquare;
  check(asOne, 'the toolbar is the top of that list rather than a second panel on it' +
               (asOne ? '' : ': ' + JSON.stringify(joined)));
  /* The list was asked for by name, so a tap on the page is a tap on the page,
     not a dismissal. */
  await phone.touchscreen.tap(40, 120);
  await phone.waitForTimeout(500);
  check(await phone.evaluate(() => document.querySelector('.rv-drawer').classList.contains('open')),
        'and a tap on the page leaves the list where it is');
  /* Settings, on a phone, is who you are and what reaches you. The workshop,
     marker colours, which tools are in the toolbar, what the labels are
     called, exporting a file, is for a desk. */
  await phone.locator('.rv-drawer [aria-label="Settings"]').tap();
  await phone.waitForTimeout(800);
  const setup = await phone.evaluate(() => ({
    name: !!document.querySelector('.rv-sheet .rv-name-row input'),
    sections: [...document.querySelectorAll('.rv-sheet .rv-sec-title')].map((e) => e.textContent),
    panel: Math.round(document.querySelector('.rv-drawer').getBoundingClientRect().height),
    gap: Math.round(document.querySelector('.rv-drawer').getBoundingClientRect().top -
                    document.querySelector('.sn-embed-rail').getBoundingClientRect().bottom)
  }));
  const workshop = setup.sections.filter((t) => !/^(About|Notifications)$/.test(t));
  check(setup.name && workshop.length === 0,
        'Settings on a phone is the name and what reaches you, not the workshop' +
        (workshop.length ? ': ' + workshop.join(', ') : ''));
  check(setup.panel < 340 && Math.abs(setup.gap) <= 1,
        'and the panel is the size of it, with the toolbar still on top' +
        (setup.panel < 340 && Math.abs(setup.gap) <= 1 ? '' : ': ' + JSON.stringify(setup)));
  await phone.locator('.sn-embed-rail button[aria-label*="All notes" i]').first().tap();
  await phone.waitForTimeout(600);

  /* A pin is a question about one note, and the answer is that note. */
  await phone.locator('.rv-pin').first().tap();
  await phone.waitForTimeout(800);
  const asked = await phone.evaluate(() => {
    const d = document.querySelector('.rv-drawer');
    return { open: d.classList.contains('open'), one: d.classList.contains('rv-one'),
             title: (d.querySelector('h2') || {}).textContent,
             rows: [...d.querySelectorAll('.rv-row')].filter((e) => e.offsetParent).length };
  });
  const justIt = asked.open && asked.one && asked.rows === 1 && /^Note /.test(asked.title || '');
  check(justIt, 'tapping a pin opens that note, not the whole list' +
                (justIt ? '' : ': ' + JSON.stringify(asked)));
  /* ONE tap, not two. A pin reacts to hover, and a touch browser delivers the
     first tap on anything that does as the hover and swallows it, so this used
     to take two. The check above is the first tap; if hover handlers come back
     it fails there. Here: the marker stays lit while its note is being read,
     so the question is still on screen beside the answer. */
  const lit = await phone.evaluate(() => ({
    grown: document.querySelectorAll('.rv-pin.grow').length,
    active: document.querySelectorAll('.rv-pin.active').length
  }));
  check(lit.grown === 1 && lit.active === 1,
        'and its marker stays lit on the page, showing which note this is');
  /* A tap INSIDE the sheet is not a tap away from it. Mounted on a real page
     the layer's "back to the app" listener is on this same document, so it
     sees the panel's own taps too; and opening a fold in Settings rebuilds the
     sheet, which leaves the tapped row detached and unable to say what it was
     part of. Both read as a tap on the page and put the panel away. */
  await phone.locator('.rv-drawer > .rv-drawer-head h2').tap();
  await phone.waitForTimeout(500);
  check(await phone.evaluate(() => document.querySelector('.rv-drawer').classList.contains('open')),
        'and a tap inside the sheet is not a tap away from it');
  await phone.locator('.rv-drawer [aria-label="Settings"]').tap();
  await phone.waitForTimeout(700);
  // About, by name: Notifications is open to start with, so tapping whichever
  // head comes first would be a test that closes one rather than opening one.
  await phone.locator('.rv-sheet .rv-sec-head', { hasText: 'About' }).tap();
  await phone.waitForTimeout(700);
  const fold = await phone.evaluate(() => ({
    open: document.querySelector('.rv-drawer').classList.contains('open'),
    folds: [...document.querySelectorAll('.rv-sec.open .rv-sec-title')].map((e) => e.textContent)
  }));
  const folded = fold.open && fold.folds.indexOf('About') >= 0;
  check(folded, 'and opening a fold in Settings opens the fold, not the exit' +
                (folded ? '' : ': ' + JSON.stringify(fold)));
  await phone.locator('.rv-sheet [aria-label="Back to the notes"]').tap();
  await phone.waitForTimeout(600);
  await phone.touchscreen.tap(40, 120);
  await phone.waitForTimeout(600);
  check(await phone.evaluate(() => !document.querySelector('.rv-drawer').classList.contains('open')),
        'and tapping the page puts it away again');
  await phone.waitForTimeout(2000);        // the push to the server is debounced
  await owner.goto(CLOUD + `/app/p/${SLUG}/notes`);
  check(/The total is wrong on my phone/.test(await owner.textContent('body')),
        'and the dashboard has it');
  /* A pill with no modifier used to have no pill on it: the base rule set a
     bold weight and a border radius and nothing to see them against, so `open`
     - the state nearly every note is in - came out as bare bold white text.
     Asked as "it has a background of its own and it is not shouting", which is
     what was actually wrong, rather than by naming a colour. */
  const chip = await owner.evaluate(() => {
    const e = [...document.querySelectorAll('.pill')].find((x) => x.textContent.trim() === 'open');
    if (!e) return null;
    const c = getComputedStyle(e);
    const body = getComputedStyle(document.body);
    return { bg: c.backgroundColor, fg: c.color, plain: body.color };
  });
  const dressed = chip && chip.bg !== 'rgba(0, 0, 0, 0)' && chip.fg !== chip.plain;
  check(dressed, 'and "open" is dressed as a label rather than left as bold text' +
                 (dressed ? '' : ': ' + JSON.stringify(chip)));

  /* ---- Nothing moves that does not have to ----------------------------------
     Three complaints with one shape: the panel and the bar that is its top edge
     were not travelling together, and a marker was being covered by the note
     written about it. */

  /* Sampled through the WHOLE journey, not at the ends of it. "Welded" is a
     claim about every frame, and the two ends were exactly what the old way got
     right: the bar was positioned from the sheet's height, so it arrived at its
     destination on the first frame and hung in the air for the 380ms the panel
     took to climb up to it. */
  const roll = async (act, ms = 950) => {
    await phone.evaluate(() => {
      window.__f = [];
      const t0 = performance.now();
      (function tick() {
        const r = document.querySelector('.sn-embed-rail'), d = document.querySelector('.rv-drawer');
        const rr = r.getBoundingClientRect(), dr = d.getBoundingClientRect();
        window.__f.push({ rail: rr.bottom, sheet: dr.top, seen: +getComputedStyle(r).opacity });
        if (performance.now() - t0 < 820) requestAnimationFrame(tick);
      })();
    });
    await act();
    await phone.waitForTimeout(ms);
    return phone.evaluate(() => window.__f);
  };

  const up = await roll(() =>
    phone.locator('.sn-embed-rail button[aria-label*="All notes" i]').first().tap());
  const moving = up.filter((f) => f.sheet < 660);
  const adrift = moving.length ? Math.max(...moving.map((f) => Math.abs(f.sheet - f.rail))) : 999;
  /* A few pixels is a frame of rounding on two elements animating separately.
     The bug this guards was the bar sitting 460px from the sheet's edge for the
     whole of the journey. */
  check(moving.length > 4 && adrift <= 8,
        `the toolbar rides the sheet up rather than jumping to where it will be` +
        ` (worst ${adrift.toFixed(0)}px apart over ${moving.length} frames)`);

  /* Now one note, and put it away: the bar must not be back on the bottom of
     the screen while the note is still sliding down over it. Two stacked panels
     for a fifth of a second is the whole of that complaint.

     The list goes first, and it goes BY NAME: a list asked for by name stays
     put when the page is tapped, which is its own check further up. And a pin
     under an open sheet is a pin nothing can tap. */
  await phone.locator('.sn-embed-rail button[aria-label*="All notes" i]').first().tap();
  await phone.waitForTimeout(700);
  await phone.locator('.rv-pin').first().tap();
  await phone.waitForTimeout(900);
  const down = await roll(() => phone.touchscreen.tap(40, 110));
  const peeked = down.filter((f) => f.sheet < 600 && f.seen > 0.05).length;
  check(down.length > 4 && peeked === 0,
        'and waits for the note to be gone before coming back, instead of ' +
        'showing through underneath it' + (peeked ? ` (seen in ${peeked} frames)` : ''));

  /* AND THE MARK STAYS IN SIGHT. The sheet takes the bottom third of the
     screen, so a marker placed down there was behind the note being written
     about it, at the one moment it has to be visible. */
  await phone.waitForTimeout(600);
  await phone.locator('.sn-embed-rail .rv-btn').first().tap();
  await phone.waitForTimeout(400);
  await phone.touchscreen.tap(190, 560);            // low, where the sheet lands
  await phone.waitForTimeout(1400);
  const insight = await phone.evaluate(() => {
    const d = document.querySelector('.rv-drawer').getBoundingClientRect();
    const pin = document.querySelector('.rv-pin.active') || document.querySelector('.rv-pin.grow');
    return { sheetTop: Math.round(d.top), marker: pin ? Math.round(pin.getBoundingClientRect().top) : null };
  });
  check(insight.marker !== null && insight.marker < insight.sheetTop,
        'and a marker placed where the sheet lands is moved into what is left of ' +
        'the screen, not buried under the note about it' +
        (insight.marker !== null && insight.marker < insight.sheetTop ? '' : ': ' + JSON.stringify(insight)));
  await phone.touchscreen.tap(40, 110);             // bury the empty note
  await phone.waitForTimeout(800);
  /* And put the page back where it was found. That check moved it on purpose,
     and a marker whose pin is above the fold is a marker nothing below can
     tap: the driver scrolls to reach it, which moves it again. */
  await phone.evaluate(() => window.scrollTo(0, 0));
  await phone.waitForTimeout(700);

  /* A sheet IS its note, so deleting the note has to take the sheet with it.
     It used to stay up over the page: no body, no marker anywhere on the
     screen to match it, and the dead note's name still on the front. */
  await phone.locator('.rv-pin').first().tap();
  await phone.waitForTimeout(700);
  const doomed = (await phone.textContent('.rv-drawer .rv-drawer-head h2') || '').trim();
  await phone.locator('.rv-drawer [aria-label="Delete for good"]').first().tap();
  await phone.waitForTimeout(500);
  await phone.locator('.rv-dialog-actions .solid-danger').tap();
  await phone.waitForTimeout(1000);
  const buried = await phone.evaluate(() => {
    const d = document.querySelector('.rv-drawer');
    return { open: d.classList.contains('open'), one: d.classList.contains('rv-one'),
             title: ((d.querySelector('.rv-drawer-head h2') || {}).textContent || '').trim() };
  });
  check(!buried.open && !buried.one && buried.title !== doomed,
        `deleting a note from its own sheet takes the sheet with it (${doomed})` +
        (!buried.open && !buried.one ? '' : ': ' + JSON.stringify(buried)));

  /* ---- 4c. The picture on a note, and its off switch ------------------------------- */
  console.log('\nPICTURES');
  const shotsOf = async () => {
    const p = await (await browser.newContext({ viewport: { width: 1200, height: 800 } })).newPage();
    watch(p, 'pictures');
    await p.goto(SITE + '/');
    await p.waitForSelector('.sn-embed-rail .rv-btn', { timeout: 8000 });
    await p.mouse.click(5, 5);
    await p.keyboard.press('n');
    await p.mouse.click(600, 500);
    await p.waitForTimeout(2500);
    const n = await p.locator('.rv-shot-x').count();
    await p.context().close();
    return n;
  };
  check(await shotsOf() === 1, 'a new note gets a picture of the page by itself');
  await owner.goto(CLOUD + `/app/p/${SLUG}/settings`);
  await owner.uncheck('input[name=pictures]');
  await owner.click('form:has(input[name=pictures]) button[type=submit]');
  check(await shotsOf() === 0, 'and none once the owner turns that off');

  /* ---- 5. Somewhere else ------------------------------------------------------------ */
  console.log('\nTHE TAG ON ANOTHER SITE');
  const other = await (await browser.newContext()).newPage();
  const said = [];
  other.on('console', (m) => said.push(m.text()));
  await other.goto(FOREIGN + '/');
  await other.waitForTimeout(2500);
  check(await other.locator('.sn-embed-rail .rv-btn').count() === 0, 'shows nothing');
  check(said.some((t) => /is not one of the sites of the project "northwind-live"/.test(t)),
        'and the console says exactly what to fix');

  const unexpected = errors.filter((e) => !/403|Forbidden/.test(e));
  check(unexpected.length === 0, 'no errors in any console' + (unexpected.length ? ': ' + unexpected.join(' | ') : ''));
} catch (e) {
  bad('stopped: ' + e.message.split('\n')[0]);
  console.log(storeLog.split('\n').slice(-15).join('\n'));
} finally {
  await browser.close();
  site.close();
  store.kill();
  fs.rmSync(DATA, { recursive: true, force: true });
}

console.log(fails ? `\n\x1b[31m${fails} failed\x1b[0m` : '\n\x1b[32mall checks passed\x1b[0m');
process.exit(fails ? 1 : 0);
