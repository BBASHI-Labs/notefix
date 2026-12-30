/* The pictures and clips for the public front page, made by driving the two
   demo apps the way a person would: a visible pointer, typing at reading speed.

     NOTES_DATA=$(mktemp -d) python3 dev.py &      # an empty board, on :8820
     node tools/media.mjs <out-dir>

   It writes <out-dir>/*.png and <out-dir>/*.webm; tools/media.sh turns the
   clips into the GIF and MP4 files the front page shows (media/). */
import { chromium } from 'playwright';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
const ROOT = path.join(path.dirname(fileURLToPath(import.meta.url)), '..');

const BASE = process.env.NOTEFIX_BASE || 'http://127.0.0.1:8820';
const OUT = process.argv[2] || 'media-out';
fs.mkdirSync(OUT, { recursive: true });
const W = 1440, H = 900;
// ONLY=atlas,kite,team makes just those.
const want = (n) => !process.env.ONLY || process.env.ONLY.split(',').includes(n);

/* A pointer people can follow. Playwright moves an invisible mouse, so a dot is
   drawn on top of everything and glided along with it. */
const CURSOR = `
  addEventListener('DOMContentLoaded', () => {
    if (window.top !== window) return;
    const c = document.createElement('div');
    c.id = '__cursor';
    c.style.cssText = 'position:fixed;left:-50px;top:-50px;width:22px;height:22px;margin:-11px 0 0 -11px;' +
      'border-radius:50%;background:rgba(255,190,60,.55);border:2px solid #fff;box-shadow:0 1px 6px rgba(0,0,0,.45);' +
      'z-index:2147483647;pointer-events:none;transition:transform .12s';
    document.documentElement.appendChild(c);
  });
  window.__at = (x, y, down) => {
    const c = document.getElementById('__cursor'); if (!c) return;
    c.style.left = x + 'px'; c.style.top = y + 'px';
    c.style.transform = down ? 'scale(.7)' : 'scale(1)';
  };
`;

let at = { x: W / 2, y: H / 2 };
const pause = (p, ms) => p.waitForTimeout(ms);
async function glide(p, x, y, ms = 650) {
  const steps = Math.max(8, Math.round(ms / 16));
  const from = { ...at };
  for (let i = 1; i <= steps; i++) {
    const t = i / steps, e = t < .5 ? 2 * t * t : 1 - Math.pow(-2 * t + 2, 2) / 2;
    const nx = from.x + (x - from.x) * e, ny = from.y + (y - from.y) * e;
    await p.mouse.move(nx, ny);
    await p.evaluate(([a, b]) => window.__at(a, b, false), [nx, ny]);
    await pause(p, 16);
  }
  at = { x, y };
}
async function tap(p, x, y) {
  await glide(p, x, y);
  await p.evaluate(([a, b]) => window.__at(a, b, true), [x, y]);
  await p.mouse.down(); await pause(p, 90); await p.mouse.up();
  await p.evaluate(([a, b]) => window.__at(a, b, false), [x, y]);
}
async function tapOn(p, loc) {
  const b = await loc.boundingBox();
  await tap(p, b.x + b.width / 2, b.y + b.height / 2);
}
async function reachToolbar(p) {
  const add = p.locator('.rv-btn[aria-label="Add note"]').first();
  const shown = async () => {
    const b = await add.boundingBox().catch(() => null);
    return b && b.x + b.width <= p.viewportSize().width && b.x >= 0;
  };
  if (await shown()) return;
  // Parked off the right edge: point at its handle, the way a person would.
  const r = await p.evaluate(() => {
    for (const e of document.querySelectorAll('.sn-rail, .sn-tab')) {
      const b = e.getBoundingClientRect();
      if (b.width && b.height) return { x: Math.round(Math.min(b.left - 15, innerWidth - 6)), y: Math.round(b.top + b.height / 2) };
    }
    return null;
  });
  const vw = p.viewportSize().width, vh = p.viewportSize().height;
  await glide(p, r ? Math.max(vw - 40, Math.min(r.x, vw - 6)) : vw - 6, r ? r.y : vh / 2, 500);
  for (let i = 0; i < 10 && !(await shown()); i++) await pause(p, 100);
  await pause(p, 300);
}
async function say(p, text, name) {
  const who = p.locator('.rv-who input').first();
  if (await who.count() && await who.isVisible()) {
    await who.click(); await who.pressSequentially(name, { delay: 55 });
  }
  const ta = p.locator('.rv-card textarea, .rv-row textarea').first();
  await ta.waitFor({ state: 'visible', timeout: 5000 });
  await ta.click();
  await ta.pressSequentially(text, { delay: 38 });
  await pause(p, 500);
  await ta.press('Meta+Enter');
  await pause(p, 900);
}
let shot = 0;
const debug = async (p, what) => { if (process.env.DEBUG) await p.screenshot({ path: `${OUT}/debug-${++shot}-${what}.png` }); };
async function noteOn(p, loc, fx, fy, text, name) {
  await reachToolbar(p);
  await debug(p, 'reached');
  await tapOn(p, p.locator('.rv-btn[aria-label="Add note"]').first());
  await pause(p, 300);
  await debug(p, 'armed');
  const b = await loc.boundingBox();
  await tap(p, b.x + b.width * fx, b.y + b.height * fy);
  await pause(p, 500);
  await debug(p, 'placed');
  await say(p, text, name);
}

const browser = await chromium.launch();
try {
  /* ---- 1. Atlas in a browser: a note, a drawing, the list ---------------- */
  if (want('atlas')) {
    const ctx = await browser.newContext({
      viewport: { width: W, height: H }, deviceScaleFactor: 1,
      recordVideo: { dir: OUT + '/raw', size: { width: W, height: H } }
    });
    await ctx.addInitScript(CURSOR);
    const p = await ctx.newPage();
    await p.goto(BASE + '/desktop/', { waitUntil: 'networkidle' });
    await pause(p, 1200);
    const fr = p.frameLocator('.dv-view iframe');

    await noteOn(p, fr.locator('.stat').nth(1), .5, .45,
      'This number needs a label: revenue or orders?', 'Sam');
    await p.keyboard.press('Escape'); await pause(p, 600);

    // A ring around the chart, then what it is about.
    await reachToolbar(p);
    await tapOn(p, p.locator('.rv-btn[aria-label="Draw on it"]').first());
    await pause(p, 300);
    const c = await fr.locator('.chart').boundingBox();
    const cx = c.x + c.width * .5, cy = c.y + c.height * .5;
    const rx = c.width * .52, ry = c.height * .56;
    await glide(p, cx + rx, cy);
    await p.mouse.down();
    for (let i = 0; i <= 48; i++) {
      const a = i / 48 * Math.PI * 2.1;
      const x = cx + rx * Math.cos(a), y = cy + ry * Math.sin(a);
      await p.mouse.move(x, y); await p.evaluate(([a, b]) => window.__at(a, b, true), [x, y]);
      await pause(p, 14);
    }
    await p.mouse.up();
    at = { x: cx + rx * Math.cos(Math.PI * 4.2), y: cy + ry * Math.sin(Math.PI * 4.2) };
    await pause(p, 700);
    await say(p, 'The chart is hard to read in dark mode.', 'Sam');
    await p.keyboard.press('Escape'); await pause(p, 700);

    await noteOn(p, fr.locator('.side a[href="projects.html"]'), .6, .5,
      'Can "Projects" come first? It is what I open most.', 'Sam');
    await p.keyboard.press('Escape'); await pause(p, 600);

    // The list of everything said on this page.
    await reachToolbar(p);
    await tapOn(p, p.locator('.rv-btn[aria-label="All notes"]').first());
    await pause(p, 2200);
    await p.screenshot({ path: OUT + '/atlas-notes.png' });
    await glide(p, W * .35, H * .5, 900);
    await pause(p, 1500);
    await ctx.close();
    fs.renameSync(await p.video().path(), OUT + '/atlas.webm');
  }

  /* ---- 2. Atlas again, fresh: the markers and one card open -------------- */
  if (want('atlas')) {
    const ctx = await browser.newContext({ viewport: { width: W, height: H } });
    await ctx.addInitScript(CURSOR);
    const p = await ctx.newPage();
    await p.goto(BASE + '/desktop/', { waitUntil: 'networkidle' });
    await pause(p, 2000);
    const pin = p.locator('.rv-pin').first();
    if (await pin.count()) { await pin.click(); await pause(p, 800); }
    await p.evaluate(() => window.__at(-50, -50));
    await p.screenshot({ path: OUT + '/atlas-card.png' });
    await ctx.close();
  }

  /* ---- 3. Kite in a phone ------------------------------------------------- */
  if (want('kite')) {
    // Narrower, so the phone is the picture and not the space around it.
    const KW = 1060;
    const ctx = await browser.newContext({
      viewport: { width: KW, height: H },
      recordVideo: { dir: OUT + '/raw', size: { width: KW, height: H } }
    });
    await ctx.addInitScript(CURSOR);
    const p = await ctx.newPage();
    at = { x: KW / 2, y: H / 2 };
    await p.goto(BASE + '/mobile/', { waitUntil: 'networkidle' });
    await pause(p, 1200);
    const fr = p.frameLocator('.dv-view iframe');
    await noteOn(p, fr.locator('.row').nth(2), .3, .5,
      'These rows are too tight together.', 'Ana');
    await p.keyboard.press('Escape'); await pause(p, 500);
    await noteOn(p, fr.locator('.hdr h1'), .3, .5,
      'Keep the balance up here when the list scrolls.', 'Ana');
    await pause(p, 1500);
    await p.evaluate(() => window.__at(-50, -50));
    await p.screenshot({ path: OUT + '/kite.png' });
    await pause(p, 600);
    await ctx.close();
    fs.renameSync(await p.video().path(), OUT + '/kite.webm');
  }

  /* ---- 4. The team's side: the tag on a site, and the dashboard ----------
     The site and the server get stand-in addresses inside this browser only
     (staging.atlas.example, notes.example.com), so the pictures look like a
     real setup and not like this machine. */
  if (want('team')) {
    const STORE = process.env.NOTEFIX_STORE || 'http://127.0.0.1:8821';
    const SRV = 'https://notes.example.com', SITE = 'https://staging.atlas.example';
    const OUTBOX = process.env.NOTES_DATA ? path.join(process.env.NOTES_DATA, 'outbox') : null;
    if (!OUTBOX) throw new Error('set NOTES_DATA to the dev server\'s data folder (its sign-in mail is read from there)');
    const dress = (p) => p.evaluate(([a, b]) => {
      const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
      for (let n; (n = w.nextNode());) if (n.nodeValue.includes(a)) n.nodeValue = n.nodeValue.split(a).join(b);
    }, [STORE, SRV]);

    const team = await browser.newContext({ viewport: { width: W, height: H } });
    const d = await team.newPage();
    const before = new Set(fs.existsSync(OUTBOX) ? fs.readdirSync(OUTBOX) : []);
    await d.goto(STORE + '/app');
    await d.fill('input[name=email]', process.env.DEMO_EMAIL || 'sam@example.com');
    await d.locator('form button[type=submit], form button:not([type])').first().click();
    let last;
    for (let i = 0; i < 50 && !last; i++) {
      await pause(d, 100);
      last = fs.readdirSync(OUTBOX).filter((f) => !before.has(f)).sort().pop();
    }
    const mail = fs.readFileSync(path.join(OUTBOX, last), 'utf8').replace(/=\r?\n/g, '').replace(/=3D/g, '=');
    await d.goto(mail.match(/http:\/\/[^\s"<>]+\/app\/link\?t=[\w-]+/)[0]);
    await d.click('button:has-text("Sign in")');
    await pause(d, 600);
    if (d.url().includes('welcome')) {
      await d.fill('input[name=name]', 'Sam');
      await d.locator('form button[type=submit], form button:not([type])').first().click();
      await pause(d, 600);
    }
    await d.goto(STORE + '/app/new');
    await d.fill('input[name=name]', 'Atlas');
    await d.fill('input[name=site]', 'staging.atlas.example');
    await d.check('input[name=who][value=anyone]');
    await d.click('text=Create project');
    await pause(d, 700);
    const proj = d.url();
    const tag = (await d.textContent('#tag')).split(STORE).join(SRV);
    await dress(d);
    await d.screenshot({ path: OUT + '/dashboard-tag.png' });

    // A visitor on the site.
    const site = await browser.newContext({ viewport: { width: W, height: H } });
    await site.addInitScript(CURSOR);
    await site.route(SRV + '/**', async (r) => {
      const res = await r.fetch({ url: r.request().url().replace(SRV, STORE) });
      const body = (await res.body()).toString('latin1').split(STORE).join(SRV);
      await r.fulfill({ response: res, body: Buffer.from(body, 'latin1') });
    });
    const page = fs.readFileSync(path.join(ROOT, 'examples/desktop-app/index.html'), 'utf8')
      .replace('</body>', tag + '\n</body>');
    await site.route(SITE + '/**', async (r) => {
      const u = new URL(r.request().url());
      if (u.pathname === '/') return r.fulfill({ body: page, contentType: 'text/html' });
      const f = path.join(ROOT, 'examples/desktop-app', u.pathname);
      return fs.existsSync(f) ? r.fulfill({ path: f }) : r.fulfill({ status: 404, body: '' });
    });
    const v = await site.newPage();
    at = { x: W / 2, y: H / 2 };
    v.on('console', (m) => { if (m.type() === 'error') console.log('site:', m.text()); });
    await v.goto(SITE + '/', { waitUntil: 'networkidle' });
    await v.locator('.rv-btn').first().waitFor({ timeout: 15000 });
    await pause(v, 1500);
    await noteOn(v, v.locator('.stat').nth(2), .5, .45, 'Overdue should link to the list of overdue projects.', 'Lee');
    await v.keyboard.press('Escape'); await pause(v, 500);
    await noteOn(v, v.locator('text=Paused').first(), .5, .5, 'Is Lanternfish really paused? The client thinks it is on track.', 'Lee');
    await pause(v, 1500);
    await v.evaluate(() => window.__at(-50, -50));
    await v.screenshot({ path: OUT + '/site-note.png' });
    await site.close();

    // Back on the dashboard: what arrived, and where it can go.
    for (const [tab, name] of [['/notes', 'dashboard-notes'], ['/connections', 'dashboard-connections'], ['', 'dashboard-overview']]) {
      await d.goto(proj + tab);
      await pause(d, 900);
      await dress(d);
      await d.screenshot({ path: OUT + '/' + name + '.png', fullPage: tab === '/connections' ? false : true });
    }
    await team.close();
  }
} finally {
  await browser.close();
}
console.log('done:', fs.readdirSync(OUT).join(' '));
