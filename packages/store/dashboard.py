"""
The dashboard: where somebody signs in, makes a project, and gets the tag to
put on their site. Served by the store under /app.

PLAIN PAGES. Rendered here, one form at a time, in the look of the email
settings pages. They work with scripting off; the only script is the Copy
button. One question per screen where there is a question to ask.

WHAT PROTECTS IT.
- The session is an HttpOnly, SameSite=Lax cookie scoped to /app. The layer on
  a customer's page never sees it; that gets its own token (milestone 3).
- Every signed-in form carries a key tied to the session (accounts.form_key),
  and a POST whose Origin is not this server is refused, before either.
- Links in emails are built from NOTEFIX_PUBLIC_URL, never from the Host a
  request claims, or anybody could have a real sign-in link mailed out
  pointing at their own server. Without it set, only a server reached as
  localhost can send one.
"""

import hmac
import html
import os
import re
import threading
import time
import traceback
import urllib.parse
from http.cookies import SimpleCookie

import accounts
import connections
import db
import mail
import oauth
import vault

STORE = None
MAILER = None
SERVER_KEY = b''
PORT = 0
PUBLIC_URL = os.environ.get('NOTEFIX_PUBLIC_URL', '').strip().rstrip('/')
# Shows a sign-in link on the page when there is no mail server. Only for
# trying it on your own computer: on a real server it would let anybody sign in
# as anybody.
DEV = os.environ.get('NOTEFIX_DEV', '') == '1'
# Where the help links go. The public docs describe both editions.
DOCS = (os.environ.get('NOTEFIX_DOCS_URL', '').strip() or 'https://docs.notefix.app/').rstrip('/') + '/'
# Where the Terms of Service and Privacy Policy are, for the line under every
# sign-in. BBASHI's own on notefix.app, BBASHI's own server; any other server
# sets its own, or has none and shows no line.
LEGAL = os.environ.get('NOTEFIX_LEGAL_URL', '').strip() or \
    ('https://notefix.app/' if re.search(r'(^|\.)notefix\.app$', urllib.parse.urlsplit(PUBLIC_URL).hostname or '')
     else '')
LEGAL = (LEGAL.rstrip('/') + '/') if LEGAL and LEGAL != 'off' else ''
COOKIE = 'notefix_session'


VAULT_KEY = b''


def setup(store, mailer, server_key, port, vault_key=b''):
    global STORE, MAILER, SERVER_KEY, PORT, VAULT_KEY
    STORE, MAILER, SERVER_KEY, PORT, VAULT_KEY = store, mailer, server_key, port, vault_key


def now_ms():
    return int(time.time() * 1000)


esc = html.escape


def secure_flag(h):
    """`; Secure` on the session cookie, whenever the person is really on https.

    It used to read the configured public address alone, which is right for the
    server with NOTEFIX_PUBLIC_URL set and quietly wrong for a
    server without it: terminate TLS at a proxy, leave the variable unset, and the
    base falls back to `http://` + the Host header -- so the session cookie goes
    out without Secure to somebody who reached the site over https, and one
    plaintext request to that host is enough to take it. The docs made that
    likelier by describing the variable as only affecting the links in emails.

    X-Forwarded-Proto is believed on the same terms as X-Forwarded-For above:
    only behind a proxy the operator has said to trust, because otherwise it is
    just a header anybody can send.

    Not a __Host- prefix, which would also stop a sibling subdomain setting this
    cookie: that prefix requires Path=/, and this server can be hosted under a
    sub-path, where the cookie path is deliberately scoped. The subdomain half
    of that risk is answered by not putting staging on a sibling of production.
    """
    if base().startswith('https://'):
        return '; Secure'
    if accounts.from_proxy(h) and (h.headers.get('X-Forwarded-Proto') or '').split(',')[0].strip() == 'https':
        return '; Secure'
    return ''


def same_key(typed, want):
    """The form key somebody sent us, against the one their session should
    carry. Constant time, because it is a secret being compared: `==` on
    strings stops at the first byte that differs, and every other secret
    comparison in this codebase already goes through compare_digest. Not a
    practical oracle over a network -- an attacker cannot time a victim's own
    request -- but the cost of being consistent here is nothing at all."""
    return hmac.compare_digest(str(typed or ''), str(want or ''))


# ---- the look -------------------------------------------------------------------

CSS = """
  /* THE SAME PALETTE AS THE SITE, to the value (site/site.css :root). Signing
     in used to change the weather: the site is cool and dark, and this was a
     warm near-white with warm greys under it, so the moment somebody arrived
     at the thing they had just read about, they arrived somewhere else.

     The neutrals here were warm on purpose and it read as brown. What makes
     them feel like one product is that they are not merely both dark: they are
     the same six values. */
  :root { color-scheme: dark;
          --bg:#0E1115; --fg:#F2F4F7; --mute:#A2AAB4; --line:#262C35; --card:#171B21;
          --ok:#34C88A; --warn:#FF8A80; --code:#1B2028;
          --accent:#E9A13B; --accent-soft:#F5B961; --accent-rgb:233, 161, 59;
          /* Orange is a light colour: white on it fails, so what goes on top of
             it is dark. The layer calls this --rv-accent-ink. */
          --accent-ink:#2A1B06 }
  * { box-sizing:border-box }
  /* The site's own glow, same two lights in the same two corners. It is fixed
     rather than scrolled, because a dashboard is a page you move down and a
     gradient that leaves with the content is a gradient somebody notices. */
  body { margin:0; background:var(--bg); color:var(--fg);
         font:16px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif }
  body::before { content:""; position:fixed; inset:0; z-index:-1; pointer-events:none;
                 background:
                   radial-gradient(1100px 620px at 18% -8%, rgba(var(--accent-rgb),.16), transparent 60%),
                   radial-gradient(900px 540px at 96% 4%, rgba(52,200,138,.09), transparent 62%) }
  /* width:100%, because `margin:0 auto` on a FLEX ITEM is what centres it, and
     centring a flex item turns off the stretch that was giving it the width.
     Without this the header collapses to the size of its contents and the mark
     and the icons bunch together in the middle of the screen. */
  header { display:flex; align-items:center; gap:1rem; max-width:62rem; margin:0 auto;
           width:100%; padding:18px 20px 0 }
  header .mark { font-weight:750; letter-spacing:-.01em; text-decoration:none; color:inherit;
                 display:flex; align-items:center; gap:.45rem }
  /* The mark: an orange disc, a white ring, an orange centre. site/favicon.svg
     and the emails draw the same thing. */
  header .mark i { width:.85rem; height:.85rem; border-radius:50%; background:var(--accent);
                   box-shadow:inset 0 0 0 .125rem var(--accent), inset 0 0 0 .27rem #fff }
  /* Icons, each named by its tooltip and for screen readers. */
  header nav { margin-left:auto; display:flex; align-items:center; gap:.35rem }
  header nav form { margin:0 }
  header nav .ic { all:unset; box-sizing:border-box; width:2.25rem; height:2.25rem; border-radius:9px;
                   display:grid; place-items:center; color:var(--mute); cursor:pointer }
  header nav .ic:hover, header nav .ic:focus-visible { color:var(--fg); background:var(--code) }
  header nav .ic:focus-visible { outline:2px solid var(--accent) }
  header nav .ic svg { width:1.2rem; height:1.2rem; fill:none; stroke:currentColor; stroke-width:1.7;
                       stroke-linecap:round; stroke-linejoin:round }
  header nav .me { width:1.6rem; height:1.6rem; border-radius:50%; display:grid; place-items:center;
                   background:var(--fg); color:var(--bg); font-size:.72rem; font-weight:700; letter-spacing:.02em }
  header nav .ic.on { color:var(--fg) }
  /* As wide as the site around it (site.css .top and main, 1040px): the header
     always, and pages with more than one question on them. A page that asks
     one thing, like signing in, keeps a column you read without moving your
     eyes, under the same header. */
  /* The page fills the window, so that anything told to sit at the bottom of
     the content has a bottom to sit at. <script> is display:none and never a
     flex item, so header and main are the only two. */
  body { min-height:100vh; display:flex; flex-direction:column }
  main { max-width:62rem; margin:0 auto; padding:40px 20px 64px; width:100%; flex:1 0 auto }
  main.narrow { max-width:34rem }
  main.mid { max-width:46rem }
  h1 { font-size:1.5rem; line-height:1.25; margin:0 0 .4rem; letter-spacing:-.01em }
  h2 { font-size:1rem; margin:2.2rem 0 .6rem }
  p { margin:0 0 1rem }
  .lead { color:var(--mute); margin-bottom:1.6rem }
  .crumb { font-size:.875rem; color:var(--mute); margin:0 0 .5rem }
  .crumb a { color:inherit }
  label { display:block; font-weight:600; font-size:.9rem; margin:0 0 .35rem }
  input[type=text], input[type=email] {
    display:block; width:100%; font:inherit; padding:.65rem .8rem; border-radius:9px;
    border:1.5px solid var(--line); background:var(--card); color:inherit }
  input:focus { outline:2px solid var(--accent); outline-offset:1px; border-color:transparent }
  .row { display:flex; gap:.5rem; align-items:center; flex-wrap:wrap }
  .row input { flex:1 1 14rem; width:auto }
  /* THE ACCENT, not a white slab. The layer paints its own Send button with
     --rv-accent and calls it "what THIS TOOL is, on its own controls"; this is
     the same button one level up, so it is the same colour. */
  button, .button { display:inline-block; font:inherit; font-weight:600; padding:.62rem 1.15rem;
    border-radius:9px; border:1.5px solid var(--accent); background:var(--accent);
    color:var(--accent-ink);
    cursor:pointer; text-decoration:none; white-space:nowrap }
  button:hover, .button:hover { background:var(--accent-soft); border-color:var(--accent-soft) }
  /* The quiet ones and the two sign-in buttons keep their own background on
     hover. Without saying so they inherit the accent hover above, and Continue
     with Google turns orange under the cursor. */
  button.quiet, .button.quiet { background:transparent; color:var(--fg); border-color:var(--line) }
  button.quiet:hover, .button.quiet:hover { background:var(--code); border-color:var(--mute) }
  button.danger { background:var(--warn); border-color:var(--warn); color:var(--bg) }
  button.danger:hover { background:var(--warn); border-color:var(--warn) }
  button.small, .button.small { padding:.3rem .7rem; font-size:.85rem }
  form { margin:0 }
  form + form { margin-top:.6rem }
  .go { margin-top:1rem }
  .button.with { display:flex; align-items:center; justify-content:center; gap:.6rem; width:100%;
                 background:var(--card); color:var(--fg); border-color:var(--line) }
  .button.with:hover { background:var(--card); border-color:var(--mute) }
  .button.with svg { width:18px; height:18px; flex:none }
  .withs { display:grid; gap:.55rem }
  .or { display:flex; align-items:center; gap:.8rem; color:var(--mute); font-size:.85rem; margin:1.2rem 0 }
  .or::before, .or::after { content:""; flex:1; border-top:1px solid var(--line) }
  .error { color:var(--warn); font-weight:600; margin:.6rem 0 0 }
  .ok { color:var(--ok); font-weight:600 }
  .fine { color:var(--mute); font-size:.875rem; margin-top:1.6rem }
  .fine a, .lead a { color:inherit }
  .card { background:var(--card); border:1.5px solid var(--line); border-radius:14px;
          padding:1.1rem 1.2rem; margin:0 0 1rem;
          box-shadow:0 18px 40px -28px rgba(0,0,0,.9) }
  .note { background:var(--code); border-radius:10px; padding:.8rem 1rem; font-size:.9rem;
          margin:1.2rem 0 }
  .steps { list-style:none; margin:0; padding:0 }
  .steps li { display:flex; gap:.8rem; align-items:flex-start; padding:.75rem 0;
              border-top:1px solid var(--line) }
  .steps li:first-child { border-top:0; padding-top:.2rem }
  .tick { flex:none; width:1.35rem; height:1.35rem; border-radius:50%; margin-top:.1rem;
          border:1.5px solid var(--line); display:grid; place-items:center; font-size:.8rem }
  .done .tick { background:var(--ok); border-color:var(--ok); color:var(--bg) }
  .steps .what { flex:1; min-width:0 }
  .steps .what strong { display:block }
  .steps .what span { color:var(--mute); font-size:.9rem }
  .done .what strong { color:var(--mute); text-decoration:line-through; text-decoration-thickness:1px }
  .soon { flex:none; font-size:.75rem; font-weight:650; color:var(--mute); border:1px solid var(--line);
          border-radius:99px; padding:.1rem .55rem; margin-top:.15rem }
  .cardhead { display:flex; align-items:baseline; gap:1rem; margin-bottom:.6rem }
  .cardhead h2 { margin:0 }
  .cardhead span { margin-left:auto; color:var(--mute); font-size:.875rem }
  pre { margin:0; background:var(--code); border-radius:10px; padding:.9rem 1rem; overflow-x:auto;
        font:13px/1.55 ui-monospace, SFMono-Regular, Menlo, monospace; white-space:pre }
  .taghead { justify-content:space-between; margin:2.2rem 0 .6rem }
  .taghead h2 { margin:0 }
  ul.plain { list-style:none; margin:0; padding:0 }
  ul.plain li { display:flex; align-items:center; gap:.75rem; padding:.6rem 0;
                border-top:1px solid var(--line) }
  ul.plain li:first-child { border-top:0 }
  ul.plain .grow { flex:1; min-width:0; overflow-wrap:anywhere }
  ul.plain .meta { color:var(--mute); font-size:.875rem }
  /* The projects page: a card each, then the help that fits a first visit. */
  .projects { display:grid; gap:1rem; grid-template-columns:repeat(auto-fill, minmax(19rem, 1fr)); margin-bottom:2.4rem }
  a.project { display:flex; flex-direction:column; gap:.55rem; text-decoration:none; color:inherit; margin:0 }
  a.project:hover { border-color:var(--mute) }
  /* THE PICTURE, and the card built around it. A project card is a thing you
     scan rather than read, and at fifteen client sites the picture is doing
     nearly all of the recognising, so it goes first and it goes full bleed.
     The negative margins pull it out to the card's own edges, under the
     padding that the text below needs. */
  a.project .pshot { display:block; margin:-1.1rem -1.2rem .2rem; border-radius:12px 12px 0 0;
                     overflow:hidden; background:var(--code); aspect-ratio:16/9 }
  a.project .pshot img { display:block; width:100%; height:100%; object-fit:cover }
  a.project .phead { display:flex; align-items:baseline; gap:.6rem }
  a.project .phead strong { font-size:1.1rem; flex:1; min-width:0; overflow-wrap:anywhere }
  a.project .role { font-size:.75rem; font-weight:650; color:var(--mute); border:1px solid var(--line);
                    border-radius:99px; padding:.05rem .5rem }
  a.project .where { color:var(--mute); font-size:.875rem; overflow-wrap:anywhere }
  a.project .where em { font-style:normal }
  .figures { display:grid; grid-template-columns:repeat(3, 1fr); gap:.5rem; padding:.7rem 0;
             border-top:1px solid var(--line); border-bottom:1px solid var(--line); margin:.2rem 0 }
  .figures div { display:flex; flex-direction:column; gap:.1rem; min-width:0 }
  .figures b { font-size:1.35rem; line-height:1.15; font-weight:700 }
  .figures b.small { font-size:.95rem; line-height:1.9; white-space:nowrap; overflow:hidden; text-overflow:ellipsis }
  .figures span { color:var(--mute); font-size:.8rem }
  .tools { display:flex; flex-wrap:wrap; gap:.1rem; min-height:1.5rem }
  .tools .pill { margin-top:0 }
  .tools .none { color:var(--mute); font-size:.85rem }
  /* The one in Settings, beside the button that changes it. Fixed size, so the
     row does not jump between "No picture yet" and a wide screenshot. */
  /* Out of sight without being display:none, which in some browsers takes a
     file input out of reach of a programmatic click as well as out of view. */
  .offscreen { position:absolute; width:1px; height:1px; opacity:0; pointer-events:none }
  .pickrow { align-items:center; gap:.8rem }
  .shot { display:grid; place-items:center; width:8rem; height:4.5rem; flex:none;
          border-radius:10px; overflow:hidden; background:var(--code);
          border:1.5px solid var(--line); color:var(--mute); font-size:.8rem; text-align:center }
  .shot img { width:100%; height:100%; object-fit:cover }
  .setup { display:grid; gap:.3rem; font-size:.8rem; color:var(--mute) }
  .setup i { display:block; height:4px; border-radius:4px; background:var(--accent); max-width:100% }
  .setup::before { content:""; display:block; height:4px; border-radius:4px; background:var(--line);
                   grid-area:1/1 }
  .setup i { grid-area:1/1 }
  /* THE HELP LINKS ARE A FOOTER, not the next thing to read. With one project
     on the page they sat halfway up the screen, directly under a single small
     card, with the whole lower half of the window empty beneath them - which
     reads as the page having stopped rather than having finished. margin-top
     auto puts them against the bottom of the window when the content is short,
     and leaves them where they fall when it is not. */
  main:has(.helps) { display:flex; flex-direction:column }
  /* The rule is drawn INSIDE the padding rather than as a border on the box,
     because margin-top is spoken for: `auto` is what pushes this to the bottom
     of a short page, and a margin cannot be both automatic and at least
     something. Padding can, so the gap lives there and the line sits in the
     middle of it. */
  .helps { display:grid; gap:.8rem; grid-template-columns:repeat(auto-fill, minmax(13rem, 1fr));
           position:relative; padding-top:3.6rem; margin-top:auto }
  .helps::before { content:""; position:absolute; left:0; right:0; top:1.8rem;
                   border-top:1.5px solid var(--line) }
  .helps a { text-decoration:none; color:inherit; padding:.2rem 0 }
  .helps strong { display:block; font-size:.95rem }
  .helps strong::after { content:" \\2197"; color:var(--mute); font-weight:400 }
  .helps span { display:block; color:var(--mute); font-size:.85rem }
  .helps a:hover strong { text-decoration:underline }
  nav.tabs { display:flex; gap:1.3rem; border-bottom:1.5px solid var(--line); margin:.9rem 0 1.6rem;
             overflow-x:auto }
  nav.tabs a { padding:.45rem 0; margin-bottom:-1.5px; color:var(--mute); text-decoration:none;
               font-weight:600; font-size:.95rem; border-bottom:2px solid transparent; white-space:nowrap }
  nav.tabs a:hover { color:var(--fg) }
  nav.tabs a.on { color:var(--fg); border-color:var(--accent) }
  .meta { color:var(--mute); font-size:.875rem }
  input[type=password] { display:block; width:100%; font:inherit; padding:.65rem .8rem; border-radius:9px;
    border:1.5px solid var(--line); background:var(--card); color:inherit }
  select { display:block; width:100%; font:inherit; padding:.6rem .7rem; border-radius:9px;
    border:1.5px solid var(--line); background:var(--card); color:inherit }
  ol.progress { display:flex; gap:.4rem; list-style:none; padding:0; margin:.4rem 0 1.4rem; counter-reset:step;
                flex-wrap:wrap }
  ol.progress li { counter-increment:step; font-size:.85rem; color:var(--mute); display:flex; align-items:center; gap:.35rem }
  ol.progress li::before { content:counter(step); width:1.35rem; height:1.35rem; border-radius:50%;
                           border:1.5px solid var(--line); display:grid; place-items:center; font-size:.75rem }
  ol.progress li + li::after { content:none }
  ol.progress li:not(:last-child) { padding-right:.6rem; border-right:1px solid var(--line) }
  ol.progress li.on { color:var(--fg); font-weight:650 }
  ol.progress li.on::before { background:var(--accent); border-color:var(--accent); color:var(--accent-ink) }
  ol.progress li.done::before { content:'✓'; background:var(--ok); border-color:var(--ok); color:var(--bg) }
  ul.how { margin:.2rem 0 1rem; padding-left:1.2rem }
  ul.how li { margin:.2rem 0 }
  ul.checks { list-style:none; padding:0; margin:.4rem 0 1rem }
  ul.checks li { color:var(--ok); font-weight:600; margin:.3rem 0 }
  ul.checks a { color:inherit }
  label.check { display:flex; gap:.5rem; align-items:center; font-weight:500; margin:.5rem 0 }
  label.check input { width:auto; margin:0 }
  label.check { align-items:flex-start }
  label.check input[type=radio], label.check input[type=checkbox] { margin-top:.3rem }
  .card h2 { margin-top:0 }
  .card-error { margin:0 0 1rem }
  ul.conns .acts { display:flex; gap:.4rem; flex-wrap:wrap; justify-content:flex-end }
  ul.conns li { align-items:flex-start }
  ul.conns a { color:inherit }
  /* A PILL WITH NO MODIFIER HAD NO PILL ON IT. The base set a bold weight and a
     border radius and nothing to see them against, so the commonest label of
     all - a note that is open - came out as bare bold white text with an
     invisible rounded box round it. That made the ordinary state the loudest
     thing in the row, which is backwards. */
  .pill { display:inline-block; font-size:.75rem; font-weight:700; border-radius:99px; padding:.05rem .5rem;
          margin:.25rem .3rem 0 0; background:var(--code); color:var(--mute) }
  /* And the states say here what they say on the page itself. notefix.css calls
     amber-outstanding and green-settled "the whole language of the layer"; a
     dashboard that spoke a different one would be a second thing to learn. */
  .pill.note { background:color-mix(in srgb, var(--accent) 15%, transparent); color:var(--accent) }
  .pill.ok { background:color-mix(in srgb, var(--ok) 15%, transparent); color:var(--ok) }
  .pill.bad { background:color-mix(in srgb, var(--warn) 15%, transparent); color:var(--warn) }
  .pill.paused { background:var(--code); color:var(--mute) }
  .problem { color:var(--warn); font-size:.9rem }
  /* Somebody's name gets its own line on a phone, with what can be done about them under it. */
  .folk form { margin:0 }
  @media (max-width:560px) { ul.folk li { flex-wrap:wrap } ul.folk li .grow { flex:1 0 100% } }
  .danger-zone { margin-top:3rem; padding-top:1.2rem; border-top:1.5px solid var(--line) }
  .danger-zone a { color:var(--warn) }
  .fine.agree { margin-top:1.4rem; font-size:.8rem }
  /* The notes, read away from the site. */
  .notefilters { display:grid; gap:.4rem; margin:0 0 1rem }
  .notesearch { margin:0 0 1rem }
  .notesearch input[type=search] { display:block; width:100%; font:inherit; padding:.65rem .8rem;
    border-radius:9px; border:1.5px solid var(--line); background:var(--card); color:inherit; flex:1 1 18rem }
  .sr { position:absolute; width:1px; height:1px; overflow:hidden; clip:rect(0 0 0 0); white-space:nowrap }
  .notefilters { display:grid; gap:.9rem; grid-template-columns:repeat(auto-fit, minmax(13rem, auto));
                 padding:1rem 1.1rem; border:1.5px solid var(--line); border-radius:14px; margin:0 0 1.2rem;
                 align-items:start }
  .pickgroup .pl { display:block; font-size:.72rem; letter-spacing:.07em; text-transform:uppercase;
                   color:var(--mute); font-weight:650; margin:0 0 .45rem }
  .chips { display:flex; flex-wrap:wrap; gap:.35rem }
  .chips a { font-size:.85rem; text-decoration:none; color:var(--mute); border:1.5px solid var(--line);
             border-radius:99px; padding:.25rem .75rem; white-space:nowrap }
  .chips a:hover { color:var(--fg); border-color:var(--mute) }
  .chips a.on { color:var(--accent-ink); background:var(--accent); border-color:var(--accent); font-weight:600 }
  .count { margin-bottom:.6rem }
  ul.notes li.note-row { display:block; padding:.85rem 0 }
  ul.notes .said { font-size:1rem; overflow-wrap:anywhere }
  ul.notes .said a { color:inherit; text-decoration:none }
  ul.notes .said a:hover { text-decoration:underline }
  ul.notes .about { margin-top:.3rem; display:flex; flex-wrap:wrap; align-items:center; gap:.4rem;
                    font-size:.875rem }
  ul.notes .about .meta { flex:1; min-width:8rem }
  ul.notes .about a.pill { text-decoration:none }
  .codeform { margin-top:1.6rem; padding-top:1.2rem; border-top:1px solid var(--line) }
  .codeform input { font-family:ui-monospace, SFMono-Regular, Menlo, monospace; letter-spacing:.14em;
                    text-transform:uppercase }
  /* A setting that is on or off is a switch, not a tick: it says which way it
     is from across the room, and the options it governs sit under it. */
  label.switch { display:flex; align-items:flex-start; gap:1.2rem; cursor:pointer }
  label.switch .what { flex:1; min-width:0 }
  label.switch .what strong { display:block; margin-bottom:.15rem }
  /* The switch is the checkbox itself, so it is the thing that is focused,
     clicked and read out, rather than a picture of one beside it. */
  label.switch input { appearance:none; -webkit-appearance:none; flex:none; margin:.1rem 0 0; cursor:pointer;
                       width:2.9rem; height:1.7rem; border-radius:99px; background:var(--line);
                       position:relative; transition:background .15s ease }
  label.switch input::after { content:""; position:absolute; top:.2rem; left:.2rem; width:1.3rem; height:1.3rem;
                              border-radius:50%; background:var(--card); box-shadow:0 1px 3px rgba(0,0,0,.3);
                              transition:transform .15s ease }
  label.switch input:checked { background:var(--ok) }
  label.switch input:checked::after { transform:translateX(1.2rem) }
  label.switch input:focus-visible { outline:2px solid var(--accent); outline-offset:2px }
  .under { margin:1rem 0 0; padding:.9rem 0 0; border-top:1px solid var(--line) }
  .under.off { opacity:.45 }
  .under.off label.check { cursor:not-allowed }
  .picks { display:grid; gap:.6rem }
  label.pick { display:flex; gap:.7rem; align-items:flex-start; border:1.5px solid var(--line);
               border-radius:12px; padding:.8rem .9rem; cursor:pointer; font-weight:400; margin:0 }
  label.pick:hover { border-color:var(--mute) }
  label.pick input { width:auto; margin:.25rem 0 0 }
  label.pick strong { display:block; font-size:.95rem }
  label.pick .meta { display:block; margin-top:.1rem }
  label.pick:has(input:checked) { border-color:var(--fg); background:var(--card) }
  span.label { display:block; font-weight:600; font-size:.9rem; margin:0 0 .35rem }
  .split { display:grid; grid-template-columns:minmax(0, 1.35fr) minmax(0, 1fr); gap:3rem; align-items:start }
  @media (max-width: 760px) { .split { grid-template-columns:minmax(0, 1fr); gap:1.6rem } }
  form.stack { display:grid; gap:1.3rem }
  .hint { color:var(--mute); font-size:.85rem; margin:.4rem 0 0 }
  aside.next { margin-top:.4rem }
  aside.next h2 { margin:0 0 .9rem }
  ol.nextsteps { list-style:none; counter-reset:n; margin:0; padding:0; display:grid; gap:1rem }
  ol.nextsteps li { counter-increment:n; display:grid; grid-template-columns:1.6rem 1fr; column-gap:.7rem }
  ol.nextsteps li::before { content:counter(n); grid-row:span 2; width:1.6rem; height:1.6rem; border-radius:50%;
                            display:grid; place-items:center; font-size:.8rem; font-weight:700;
                            background:var(--code); color:var(--fg) }
  ol.nextsteps strong { font-size:.95rem }
  ol.nextsteps span { color:var(--mute); font-size:.875rem }
  aside.next .fine { margin:1.2rem 0 0 }
  .card.first { border-color:color-mix(in srgb, var(--accent) 55%, var(--line)); margin-bottom:1.6rem }
  .card.first .ok { margin:0 }
  ol.how-steps { margin:.9rem 0 .4rem; padding-left:1.2rem; color:var(--fg) }
  .card.first .meta a { color:inherit }
  ol.how-steps li { margin:.25rem 0 }
  ul.plain.gone li { flex-direction:column; align-items:flex-start; gap:.15rem }
  form.confirm { margin-top:2rem; border-color:color-mix(in srgb, var(--warn) 45%, var(--line)) }
  form.confirm label { font-weight:500; margin-bottom:.5rem }
  code { font:.88em/1.4 ui-monospace, SFMono-Regular, Menlo, monospace; background:var(--code);
         border-radius:5px; padding:.05rem .35rem; overflow-wrap:anywhere }
  pre code { background:none; padding:0 }
  ul.plain.said li { display:block }
  /* Not found: the one page nobody meant to open, so it says where to go next. */
  .lost { display:grid; grid-template-columns:minmax(0, 1fr) minmax(0, 1.1fr); gap:3.5rem; align-items:center;
          min-height:58vh; padding:1rem 0 2rem }
  @media (max-width: 760px) { .lost { grid-template-columns:minmax(0, 1fr); gap:1.4rem; min-height:0 }
                              .lost-art { max-width:15rem } }
  .lost h1 { font-size:2rem; margin-bottom:.6rem }
  .lost .lead { font-size:1.05rem; margin-bottom:1rem }
  .lost .tried { color:var(--mute); font-size:.875rem; margin:0 0 1.6rem }
  .lost-art { width:100%; height:auto; display:block; justify-self:center }
  .lost-art .pg { fill:var(--card); stroke:var(--line); stroke-width:2 }
  .lost-art .ln { stroke:var(--line); stroke-width:2 }
  .lost-art .dot { fill:var(--line) }
  .lost-art .tx { fill:var(--code) }
  .lost-art .gap { fill:none; stroke:var(--mute); stroke-width:1.6; stroke-dasharray:4 4; opacity:.55 }
  .lost-art .trail { fill:none; stroke:var(--accent); stroke-width:2.2; stroke-dasharray:1 7; stroke-linecap:round }
  .lost-art .nt { fill:var(--accent) }
  .lost-art .q { fill:#1d1c1a; font:700 30px system-ui, -apple-system, sans-serif }
  .lost-art .sh { fill:#000; opacity:.08 }
  .lost .onward { margin-top:2rem; padding-top:1.2rem; border-top:1.5px solid var(--line) }
  .lost .onward h2 { margin:0 0 .5rem; font-size:.85rem; color:var(--mute); text-transform:uppercase;
                     letter-spacing:.06em }
  .lost .onward ul { list-style:none; margin:0; padding:0; display:flex; flex-wrap:wrap; gap:.4rem }
  .lost .onward a { display:inline-block; padding:.3rem .7rem; border:1.5px solid var(--line); border-radius:99px;
                    color:inherit; text-decoration:none; font-size:.9rem }
  .lost .onward a:hover { border-color:var(--mute) }

  /* The numbers, for whoever runs the server. Wider than the rest on purpose:
     it is the one page here that is a table of everything rather than one
     thing being done. */
  .stats { display:grid; gap:.8rem; grid-template-columns:repeat(auto-fit, minmax(9rem, 1fr));
           margin:0 0 1.6rem }
  .stat { background:var(--card); border:1.5px solid var(--line); border-radius:14px; padding:.9rem 1rem }
  .stat b { display:block; font-size:1.7rem; line-height:1.1; letter-spacing:-.02em;
            font-variant-numeric:tabular-nums }
  .stat span { color:var(--mute); font-size:.8rem; text-transform:uppercase; letter-spacing:.06em }
  /* The funnel. The bar is the point: six numbers in a column hide the step
     where people stop, and a row half the width of the one above it does not. */
  ul.funnel { list-style:none; margin:0; padding:0 }
  ul.funnel li { display:flex; align-items:center; gap:.9rem; padding:.55rem 0;
                 border-top:1px solid var(--line) }
  ul.funnel li:first-child { border-top:0 }
  ul.funnel .what { flex:0 0 9.5rem; font-size:.925rem }
  ul.funnel .bar { flex:1; height:.55rem; background:var(--code); border-radius:99px; overflow:hidden }
  ul.funnel .bar i { display:block; height:100%; background:var(--accent); border-radius:99px }
  ul.funnel .num { flex:0 0 4.5rem; text-align:right; font-variant-numeric:tabular-nums; font-weight:650 }
  ul.funnel .drop { flex:0 0 5rem; text-align:right; color:var(--mute); font-size:.85rem }
  .scroll { overflow-x:auto; margin:0 -.2rem }
  table.nums { border-collapse:collapse; width:100%; font-size:.925rem }
  table.nums th, table.nums td { text-align:right; padding:.5rem .7rem; border-top:1px solid var(--line);
                                 white-space:nowrap }
  table.nums thead th { border-top:0; color:var(--mute); font-size:.78rem; text-transform:uppercase;
                        letter-spacing:.06em; font-weight:600 }
  table.nums th:first-child, table.nums td:first-child { text-align:left }
  table.nums td { font-variant-numeric:tabular-nums }
  table.nums .who { color:var(--mute); font-size:.82rem; display:block; white-space:normal;
                    overflow-wrap:anywhere }
  table.nums .none { color:var(--mute) }
  .tag { display:inline-block; font-size:.75rem; border:1px solid var(--line); border-radius:99px;
         padding:.05rem .5rem; margin-right:.25rem; color:var(--mute) }
"""


# The mark again, small enough to sit in the page itself: a tab needs no
# second request, and a self-hosted server has no site beside it to serve one.
MARK_PNG = b''
try:
    with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'mark.png'), 'rb') as _f:
        MARK_PNG = _f.read()
except OSError:
    # Shipped beside this file; without it letters draw the mark instead.
    pass

FAVICON = ("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E"
           "%3Ccircle cx='16' cy='16' r='16' fill='%23e9a13b'/%3E%3Ccircle cx='16' cy='16' r='8.5' "
           "fill='none' stroke='%23fff' stroke-width='5.5'/%3E%3C/svg%3E")


def page(title, body, who=None, narrow=False):
    nav = ''
    if who:
        # Sign out is a form, like every change here: a link anybody could put
        # on another page would sign people out just by being loaded.
        me = who.get('name') or who['email']
        initials = ''.join(w[0] for w in re.split(r'[\s@._-]+', me) if w)[:2].upper() or '?'
        # The way in to /app/admin, shown only to somebody who could open it
        # anyway. Not a secret being kept: the page refuses everybody else and
        # says it is not here, so the link costs nothing, and without it the
        # only route to the page is remembering an address.
        numbers = ('<a class="ic" href="%s" title="The numbers" aria-label="The numbers">'
                   '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M3.5 16.5v-5M8 16.5V6"/>'
                   '<path d="M12.5 16.5v-8M17 16.5v-13"/></svg></a>'
                   % esc(url('/app/admin'))) if accounts.is_admin(who.get('email')) else ''
        nav = ('<nav>%(numbers)s'
               '<a class="ic" href="%(docs)s" target="_blank" rel="noopener" title="Help and docs" aria-label="Help and docs">'
               '<svg viewBox="0 0 20 20" aria-hidden="true"><circle cx="10" cy="10" r="7.2"/>'
               '<path d="M7.9 7.8a2.2 2.2 0 1 1 3.1 2c-.6.3-1 .8-1 1.5v.3"/><path d="M10 14.3h.01"/></svg></a>'
               '<a class="ic" href="%(projects)s" title="Projects" aria-label="Projects">'
               '<svg viewBox="0 0 20 20" aria-hidden="true"><rect x="3" y="3" width="5.5" height="5.5" rx="1.3"/>'
               '<rect x="11.5" y="3" width="5.5" height="5.5" rx="1.3"/><rect x="3" y="11.5" width="5.5" height="5.5" rx="1.3"/>'
               '<rect x="11.5" y="11.5" width="5.5" height="5.5" rx="1.3"/></svg></a>'
               '<a class="ic" href="%(account)s" title="Your account: %(me)s" aria-label="Your account">'
               '<span class="me" aria-hidden="true">%(initials)s</span></a>'
               '<form method="post" action="%(signout)s"><input type="hidden" name="k" value="%(k)s">'
               '<button class="ic" type="submit" title="Sign out" aria-label="Sign out">'
               '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M8 3.5H5a1.5 1.5 0 0 0-1.5 1.5v10A1.5 1.5 0 0 0 5 16.5h3"/>'
               '<path d="M12.5 6.5 16 10l-3.5 3.5M16 10H8"/></svg></button></form></nav>'
               % {'docs': esc(DOCS), 'projects': esc(url('/app')), 'account': esc(url('/app/account')), 'me': esc(me),
                  'initials': esc(initials), 'signout': esc(url('/app/signout')),
                  'numbers': numbers, 'k': esc(getattr(_BASE, 'k', ''))})
    return ('<!doctype html><html lang="en"><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<link rel="icon" href="' + FAVICON + '">'
            '<title>%s · Notefix</title><style>%s</style>'
            '<header%s><a class="mark" href="%s"><i></i>Notefix</a>%s</header>'
            '<main%s>%s</main><script src="%s"></script>'
            % (esc(title), CSS, '', url('/app'), nav,
               (' class="mid"' if narrow == 'mid' else ' class="narrow"') if narrow else '', body,
               url('/app/app.js')))


APP_JS = """
/* Guests: the options under the switch follow it, without a save first. */
var guestsForm = document.getElementById('guests-form');
if (guestsForm) {
  var toggle = guestsForm.querySelector('input[name=guests]');
  var under = guestsForm.querySelector('.under');
  toggle.addEventListener('change', function () {
    under.classList.toggle('off', !toggle.checked);
    under.querySelectorAll('input').forEach(function (i) { i.disabled = !toggle.checked; });
  });
}

/* The sign-in window a site opened: hand the token to that site, and only to
   it, then close. */
var hand = document.getElementById('handoff');
if (hand && window.opener) {
  var d = hand.dataset;
  window.opener.postMessage({ type: 'notefix-signin', project: d.project, token: d.token,
                              id: Number(d.id), name: d.name, email: d.email,
                              member: d.member === '1', owner: d.owner === '1' }, d.origin);
  setTimeout(function () { window.close(); }, 400);
}
/* Back from Trello, which puts the token after the # where only this page can
   read it: into the form, off the address bar, and on to step one. */
var trello = document.getElementById('trello-return');
if (trello) {
  var got = /[#&]token=([A-Za-z0-9]+)/.exec(location.hash);
  history.replaceState(null, '', location.pathname + location.search);
  if (got) {
    trello.querySelector('[name=token]').value = got[1];
    trello.submit();
  } else {
    document.getElementById('trello-missing').hidden = false;
  }
}
/* Waiting for the link in the email to be used, in another tab. */
var wait = document.getElementById('waiting');
if (wait) {
  setInterval(function () {
    fetch(wait.getAttribute('data-status'), { cache: 'no-store', credentials: 'same-origin' })
      .then(function (r) { return r.json(); })
      .then(function (d) { if (d.signedIn) location.reload(); })
      .catch(function () {});
  }, 2000);
}
/* THE PROJECT'S PICTURE, shrunk here rather than on the server.
   The same shape the layer uses for the screenshots on a note: read the file,
   draw it into a canvas at a sane size, and post the data URI as an ordinary
   form field. No upload route, no multipart, nothing to store but a string.
   JPEG on white, because a PNG with transparency in it goes black otherwise. */
var pick = document.getElementById('preview-pick');
if (pick) {
  /* A BUDGET, NOT A GUESS. One size and one quality is a guess about how busy
     the picture is, and a busy one at 900px came out at 295KB - over the
     server's cap, which then stored nothing and said nothing, so choosing a
     photo looked like the button was broken. Shrink until it actually fits,
     quality first because that costs less to look at than size does. The card
     shows this about 300px wide, so 640 is already twice what it needs. */
  var EDGE = 640, BUDGET = 120 * 1024;

  function shrink(img) {
    var edge = EDGE, q = .78, data = '';
    for (var i = 0; i < 9; i++) {
      var scale = Math.min(1, edge / Math.max(img.width, img.height));
      var cv = document.createElement('canvas');
      cv.width = Math.max(1, Math.round(img.width * scale));
      cv.height = Math.max(1, Math.round(img.height * scale));
      var cx = cv.getContext('2d');
      /* On white: a PNG with transparency in it goes black as a JPEG. */
      cx.fillStyle = '#fff';
      cx.fillRect(0, 0, cv.width, cv.height);
      cx.drawImage(img, 0, 0, cv.width, cv.height);
      try { data = cv.toDataURL('image/jpeg', q); } catch (e) { return ''; }
      if (data.length <= BUDGET) return data;
      if (q > .46) q -= .11; else edge = Math.round(edge * .78);
    }
    return data;
  }

  /* NOTHING HERE FAILS QUIETLY. Every one of these was a bare `return` once,
     and between them they are every way a picture does not arrive: a file the
     browser cannot decode (an iPhone's HEIC is the common one), a canvas that
     will not encode, a shrink that cannot get under the budget. Each of them
     looked from the outside like a button that did nothing. */
  var file = document.getElementById('preview-file');
  var said = document.getElementById('preview-said');
  function say(what) {
    said.textContent = what || '';
    said.hidden = !what;
  }

  pick.addEventListener('click', function () {
    say('');
    file.click();
  });

  file.addEventListener('change', function () {
    var one = file.files && file.files[0];
    if (!one) return;                       // the picker was cancelled
    say('Shrinking\u2026');
    var reader = new FileReader();
    reader.onerror = function () { say('That file could not be read.'); };
    reader.onload = function () {
      var img = new Image();
      img.onerror = function () {
        say('That file is not a picture this browser can open. PNG, JPEG or WebP.');
      };
      img.onload = function () {
        var data = shrink(img);
        if (!data) { say('That picture could not be shrunk. Try a smaller one.'); return; }
        document.getElementById('preview-data').value = data;
        /* The input is cleared so that choosing the SAME file again still
           fires a change, which it does not if the value is still set. */
        file.value = '';
        document.getElementById('preview-form').submit();
      };
      img.src = reader.result;
    };
    reader.readAsDataURL(one);
  });
}
document.addEventListener('click', function (e) {
  var b = e.target.closest('[data-copy]');
  if (!b) return;
  var text = document.getElementById(b.getAttribute('data-copy')).textContent;
  navigator.clipboard.writeText(text).then(function () {
    b.textContent = 'Copied';
    setTimeout(function () { b.textContent = 'Copy'; }, 1600);
  });
});
"""


def ago(ms):
    s = max(0, (now_ms() - ms) // 1000)
    if s < 90:
        return 'just now'
    if s < 3600:
        return '%d minutes ago' % (s // 60)
    if s < 7200:
        return 'an hour ago'
    if s < 86400:
        return '%d hours ago' % (s // 3600)
    if s < 2 * 86400:
        return 'yesterday'
    return '%d days ago' % (s // 86400)


def device(agent):
    a = agent or ''
    browser = next((n for k, n in (('Edg/', 'Edge'), ('Firefox/', 'Firefox'), ('Chrome/', 'Chrome'),
                                   ('Safari/', 'Safari')) if k in a), 'A browser')
    system = next((n for k, n in (('iPhone', 'iPhone'), ('iPad', 'iPad'), ('Android', 'Android'),
                                  ('Mac OS X', 'Mac'), ('Windows', 'Windows'), ('Linux', 'Linux'))
                   if k in a), '')
    return browser + (' on ' + system if system else '')


# ---- addresses ------------------------------------------------------------------------

# The public address this server is reached at, per request: requests are served
# on threads, and two may arrive by different names (localhost, 127.0.0.1).
_BASE = threading.local()


def base():
    return getattr(_BASE, 'v', '')


def url(path):
    return base() + path


def local_host(host):
    return bool(re.match(r'^(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$', host or ''))


def public_address():
    """For links written when there is no request to go by (emails the server
    sends on its own): the public address, or this machine for a test server."""
    return PUBLIC_URL or ('http://127.0.0.1:%d' % PORT if PORT else '')


def base_for(h):
    """The public address, or None when it cannot be trusted for an email."""
    if PUBLIC_URL:
        return PUBLIC_URL
    host = h.headers.get('Host') or ''
    return ('http://' + host) if local_host(host) else None


def origin_of(u):
    p = urllib.parse.urlsplit(u)
    return '%s://%s' % (p.scheme, p.netloc)


def tag_for(slug):
    return ('<script src="%s/v1/notefix-embed.js"\n        data-project="%s" defer></script>'
            % (base(), slug))


# ---- the request ------------------------------------------------------------------------

class Req:
    def __init__(self, h, method):
        self.h = h
        self.method = method
        self.path = h.path.split('?')[0].rstrip('/') or '/'
        q = h.path.split('?', 1)[1] if '?' in h.path else ''
        self.query = {k: v[0] for k, v in urllib.parse.parse_qs(q).items()}
        self.form = h._form() if method == 'POST' else {}
        jar = SimpleCookie()
        try:
            jar.load(h.headers.get('Cookie') or '')
        except Exception:
            pass
        self.jar = jar
        self.session = jar[COOKIE].value if COOKIE in jar else ''
        self.who = accounts.signed_in(STORE, self.session, now_ms()) if self.session else None
        self.set_cookie = None
        self.cookies = []          # (name, value, max-age seconds), besides the session

    def ip(self):
        # Only believed from a proxy the operator said to trust; otherwise
        # anybody could claim a new address with every request and never be
        # slowed down. See accounts.client_ip.
        return accounts.client_ip(self.h)

    def key(self):
        return accounts.form_key(SERVER_KEY, self.session)

    def hidden_key(self):
        return '<input type="hidden" name="k" value="%s">' % self.key()


def send_bytes(r, code, data, ctype, cache=''):
    h = r.h
    h.send_response(code)
    h.send_header('Content-Type', ctype)
    h.send_header('Content-Length', str(len(data)))
    if cache:
        h.send_header('Cache-Control', cache)
    h.end_headers()
    if r.method != 'HEAD':
        h.wfile.write(data)


def send(r, code, body, ctype='text/html; charset=utf-8', location=None):
    h = r.h
    data = body.encode('utf-8')
    h.send_response(code)
    h.send_header('Content-Type', ctype)
    h.send_header('Content-Length', str(len(data)))
    h.send_header('Cache-Control', 'no-store')
    # same-origin, not no-referrer: under no-referrer a browser sends a form's
    # Origin as "null", and the check in handle() could not tell this server's
    # own forms from anybody else's. Nothing leaves for another site either way.
    h.send_header('Referrer-Policy', 'same-origin')
    h.send_header('X-Frame-Options', 'DENY')
    h.send_header('X-Content-Type-Options', 'nosniff')
    h.send_header('Content-Security-Policy',
                  "default-src 'none'; style-src 'unsafe-inline'; script-src 'self'; connect-src 'self'; "
                  "img-src 'self' data:; form-action 'self'; frame-ancestors 'none'; base-uri 'none'")
    if location:
        h.send_header('Location', location)
    if r.set_cookie is not None:
        secure = secure_flag(h)
        cookie_path = urllib.parse.urlsplit(base()).path.rstrip('/') + '/app'
        if r.set_cookie:
            h.send_header('Set-Cookie', '%s=%s; Path=%s; Max-Age=%d; HttpOnly; SameSite=Lax%s'
                          % (COOKIE, r.set_cookie, cookie_path, accounts.SESSION_IDLE_MS // 1000, secure))
        else:
            h.send_header('Set-Cookie', '%s=; Path=%s; Max-Age=0; HttpOnly; SameSite=Lax%s'
                          % (COOKIE, cookie_path, secure))
    if r.cookies:
        secure = secure_flag(h)
        cookie_path = urllib.parse.urlsplit(base()).path.rstrip('/') + '/app'
        for name, value, age in r.cookies:
            h.send_header('Set-Cookie', '%s=%s; Path=%s; Max-Age=%d; HttpOnly; SameSite=Lax%s'
                          % (name, value, cookie_path, age, secure))
    h.end_headers()
    h.wfile.write(data)


def redirect(r, path):
    send(r, 303, '', location=url(path))


def notice(r, code, title, text, link=None):
    body = '<h1>%s</h1><p class="lead">%s</p>' % (esc(title), esc(text))
    if link:
        body += '<p><a class="button quiet" href="%s">%s</a></p>' % (esc(url(link[0])), esc(link[1]))
    send(r, code, page(title, body, who=r.who, narrow=True))


LOST_ART = """<svg class="lost-art" viewBox="0 0 260 200" role="img" aria-label="A page whose note has wandered off">
  <rect class="sh" x="30" y="36" width="178" height="142" rx="14"/>
  <rect class="pg" x="22" y="26" width="178" height="142" rx="14"/>
  <path class="ln" d="M22 52h178"/>
  <circle class="dot" cx="39" cy="39" r="4"/><circle class="dot" cx="52" cy="39" r="4"/><circle class="dot" cx="65" cy="39" r="4"/>
  <rect class="tx" x="42" y="70" width="96" height="10" rx="5"/>
  <rect class="tx" x="42" y="90" width="130" height="7" rx="3.5"/>
  <rect class="tx" x="42" y="105" width="112" height="7" rx="3.5"/>
  <rect class="gap" x="42" y="124" width="70" height="28" rx="7"/>
  <path class="trail" d="M114 136 C 160 142, 186 112, 200 88"/>
  <g transform="translate(192 26) rotate(13)">
    <rect class="sh" x="4" y="5" width="56" height="54" rx="8"/>
    <rect class="nt" width="56" height="54" rx="8"/>
    <text class="q" x="28" y="38" text-anchor="middle">?</text>
  </g>
</svg>"""


def not_found(r, title='This page is not here',
              text='The address may have a typo, or the link is older than the page it pointed to.',
              back=None):
    """A 404 somebody can do something with: what happened, where they were
    trying to go, and the places they most likely meant."""
    onward = []
    if r.who:
        with STORE.tx() as c:
            mine = db.projects_of(c, r.who['id'])[:5]
        onward = [('/app/p/' + x['slug'], x['name']) for x in mine]
        onward.append(('/app/account', 'Your account'))
    back = back or (('/app', 'Go to your projects') if r.who else ('/app/signin', 'Sign in'))
    links = ''.join('<li><a href="%s">%s</a></li>' % (esc(url(u)), esc(label)) for u, label in onward
                    if u != back[0])
    body = """
  <div class="lost">
    %(art)s
    <div>
      <h1>%(title)s</h1>
      <p class="lead">%(text)s</p>
      <p class="tried">You asked for <code>%(path)s</code></p>
      <div class="row"><a class="button" href="%(back)s">%(back_label)s</a>
        <a class="button quiet" href="%(docs)s" target="_blank" rel="noopener">Help and docs</a></div>
      %(onward)s
    </div>
  </div>""" % {'art': LOST_ART, 'title': esc(title), 'text': esc(text), 'path': esc(r.path[:120]),
               'back': esc(url(back[0])), 'back_label': esc(back[1]), 'docs': esc(DOCS),
               'onward': ('<div class="onward"><h2>%s</h2><ul>%s</ul></div>'
                          % ('Your projects' if len(onward) > 1 else 'Or go to', links)) if links else ''}
    send(r, 404, page(title, body, who=r.who))


# Addresses people type by habit from other dashboards, sent where they meant.
GUESSES = {'projects': '/app', 'dashboard': '/app', 'home': '/app', 'settings': '/app/account',
           'profile': '/app/account', 'me': '/app/account', 'login': '/app/signin', 'signup': '/app/signin',
           'register': '/app/signin', 'logout': '/app', 'signout': '/app', 'project': '/app/new'}


def handle(h, method):
    """Serve /app and everything under it. True if it was ours."""
    path = h.path.split('?')[0].rstrip('/')
    if not (path == '/app' or path.startswith('/app/')):
        return False
    r = Req(h, method)
    _BASE.v = base_for(h) or ('http://' + (h.headers.get('Host') or 'localhost'))
    _BASE.k = r.key() if r.session else ''       # for the Sign out form in every page's header

    if r.path == '/app/app.js':
        send(r, 200, APP_JS, ctype='text/javascript; charset=utf-8')
        return True

    if method == 'POST':
        # A form posted from anywhere but here is refused before anything else.
        #
        # It used to read `if origin and ...`, so a POST arriving with no Origin
        # header at all walked past. Every browser sends Origin on a cross-site
        # form post, which is why that never mattered in practice -- but "no
        # header" is the one case an attacker chooses freely and a browser never
        # produces, so treating it as trustworthy is exactly backwards.
        origin = h.headers.get('Origin')
        if origin != origin_of(base()):
            notice(r, 403, 'That did not come from Notefix',
                   'The form was sent from another website, so nothing was changed.')
            return True

    parts = [p for p in r.path.split('/') if p][1:]   # after 'app'
    route = ROUTES.get((method, parts[0] if parts else ''))
    if route is None:
        if method == 'GET' and len(parts) == 1 and parts[0] in GUESSES:
            # Signing out is a button, never a link: /app/signout only goes home.
            redirect(r, GUESSES[parts[0]])
        else:
            not_found(r)
        return True
    if route.signed_in and not r.who:
        redirect(r, '/app/signin')
        return True
    if route.signed_in and method == 'POST' and not same_key(r.form.get('k'), r.key()):
        notice(r, 403, 'That form had expired',
               'Nothing was changed. Go back, reload the page, and try again.', ('/app', 'Your projects'))
        return True
    try:
        route.fn(r, parts[1:])
    except Exception:
        # Nothing caught these. An exception anywhere in a page went up to
        # socketserver, which printed it and DROPPED THE CONNECTION without
        # writing a response at all -- so a bug in one page was indistinguishable
        # from the server being down, both to the person looking at it and to
        # anything watching. The two need different answers from whoever is on
        # call, so they have to look different.
        #
        # The traceback goes to the log and nothing of it goes to the browser:
        # the person gets a page that says what to do, and an operator gets the
        # detail. If the response has already begun there is nothing left to
        # say, and re-raising here would only bury the original.
        traceback.print_exc()
        try:
            notice(r, 500, 'Something went wrong on our side',
                   'Nothing you did caused this, and nothing was lost. Try again in a moment; '
                   'if it keeps happening, tell us.', ('/app', 'Your projects'))
        except Exception:
            pass
    return True


class Route:
    def __init__(self, fn, signed_in):
        self.fn, self.signed_in = fn, signed_in


ROUTES = {}


def route(method, first, signed_in=True):
    def wrap(fn):
        ROUTES[(method, first)] = Route(fn, signed_in)
        return fn
    return wrap


# ---- signing in ----------------------------------------------------------------------------

GOOGLE_G = ('<svg viewBox="0 0 18 18" aria-hidden="true">'
            '<path fill="#4285F4" d="M17.64 9.2c0-.64-.06-1.25-.16-1.84H9v3.48h4.84a4.14 4.14 0 0 1-1.8 2.72v2.26h2.92c1.7-1.57 2.68-3.88 2.68-6.62Z"/>'
            '<path fill="#34A853" d="M9 18c2.43 0 4.47-.8 5.96-2.18l-2.92-2.26c-.8.54-1.83.86-3.04.86-2.34 0-4.32-1.58-5.03-3.7H.96v2.33A9 9 0 0 0 9 18Z"/>'
            '<path fill="#FBBC05" d="M3.97 10.72A5.4 5.4 0 0 1 3.68 9c0-.6.1-1.18.29-1.72V4.95H.96A9 9 0 0 0 0 9c0 1.45.35 2.83.96 4.05l3.01-2.33Z"/>'
            '<path fill="#EA4335" d="M9 3.58c1.32 0 2.5.45 3.44 1.35l2.58-2.58A9 9 0 0 0 .96 4.95l3.01 2.33C4.68 5.16 6.66 3.58 9 3.58Z"/>'
            '</svg>')


GITHUB_MARK = ('<svg viewBox="0 0 16 16" aria-hidden="true"><path fill="currentColor" d="M8 0C3.58 0 0 3.58 0 8c0 '
               '3.54 2.29 6.53 5.47 7.59.4.07.55-.17.55-.38 0-.19-.01-.82-.01-1.49-2.01.37-2.53-.49-2.69-.94-.09-.23-.48-'
               '.94-.82-1.13-.28-.15-.68-.52-.01-.53.63-.01 1.08.58 1.23.82.72 1.21 1.87.87 2.33.66.07-.52.28-.87.51-1.07'
               '-1.78-.2-3.64-.89-3.64-3.95 0-.87.31-1.59.82-2.15-.08-.2-.36-1.02.08-2.12 0 0 .67-.21 2.2.82.64-.18 1.32-'
               '.27 2-.27.68 0 1.36.09 2 .27 1.53-1.04 2.2-.82 2.2-.82.44 1.1.16 1.92.08 2.12.51.56.82 1.27.82 2.15 0 '
               '3.07-1.87 3.75-3.65 3.95.29.25.54.73.54 1.48 0 1.07-.01 1.93-.01 2.2 0 .21.15.46.55.38A8.01 8.01 0 0 0 '
               '16 8c0-4.42-3.58-8-8-8Z"/></svg>')

SIGNIN_WITH = (('google', 'Google', GOOGLE_G), ('github', 'GitHub', GITHUB_MARK))


def google_button(r, next_path=''):
    """Continue with Google and with GitHub, whichever this server has set up,
    and the line under them."""
    if not base_for(r.h):
        return ''
    q = '?next=' + urllib.parse.quote(next_path, safe='') if next_path else ''
    buttons = ''.join('<a class="button with" href="%s">%sContinue with %s</a>'
                      % (esc(url('/app/signin/%s%s' % (kind, q))), mark, name)
                      for kind, name, mark in SIGNIN_WITH if oauth.enabled(kind))
    return '<div class="withs">%s</div><p class="or">or use your email</p>' % buttons if buttons else ''


def mark_url():
    """Where a letter fetches the mark from, when this server has an address
    worth putting in an email."""
    base_url = public_address() if not PUBLIC_URL else PUBLIC_URL
    return (base_url + '/app/mark.png') if base_url and MARK_PNG else ''


def agree_line():
    """Under a sign-in: signing in is agreeing, so it says so, with both links."""
    if not LEGAL:
        return ''
    return ('<p class="fine agree">By continuing, you agree to the <a href="%sterms.html" target="_blank" '
            'rel="noopener">Terms of Service</a> and the <a href="%sprivacy.html" target="_blank" rel="noopener">'
            'Privacy Policy</a>.</p>' % (esc(LEGAL), esc(LEGAL)))


def signin_form(r, email='', error=''):
    body = """
  <h1>Sign in to Notefix</h1>
  <p class="lead">New here? This creates your account. No password to remember.</p>
  %(google)s
  <form method="post" action="%(action)s">
    <label for="email">Your email</label>
    <input id="email" type="email" name="email" value="%(email)s" autocomplete="email"
           placeholder="you@company.com" required autofocus>
    %(error)s
    <button class="go" type="submit">Email me a link</button>
  </form>
  %(agree)s""" % {'action': esc(url('/app/signin')), 'email': esc(email), 'google': google_button(r),
                  'agree': agree_line(),
                'error': '<p class="error">%s</p>' % esc(error) if error else ''}
    send(r, 400 if error else 200, page('Sign in', body, narrow=True))


@route('GET', '', signed_in=False)
def home(r, rest):
    if not r.who:
        return redirect(r, '/app/signin')
    if not r.who['name']:
        return redirect(r, '/app/welcome')
    with STORE.tx() as c:
        mine = db.projects_of(c, r.who['id'])
        seen = {}
        for p in mine:
            conns = db.connections_of(c, p['id'])
            seen[p['id']] = {
                'boards': db.project_boards(c, p['id']), 'sites': db.sites_of(c, p['id']),
                'people': db.members_of(c, p['id']), 'conns': conns,
                'invites': db.invites_of(c, p['id'], now_ms() - accounts.INVITE_TTL_MS),
                'told': any(x['role'] == 'messages' and x['state'] in ('on', 'paused') for x in conns)
                or bool(db.email_subscribers(c, p['id']))}
    if not mine:
        return redirect(r, '/app/new')
    items = ''.join(project_card(p, seen[p['id']]) for p in mine)
    body = """
  <div class="row" style="margin-bottom:1.4rem"><h1 style="margin:0;flex:1">Projects</h1>
  <a class="button quiet" href="%(new)s">New project</a></div>
  <div class="projects">%(items)s</div>
  <div class="helps">
    <a href="%(docs)sstart.html" target="_blank" rel="noopener"><strong>Put Notefix on your site</strong>
      <span>The tag, where it goes, and what to check.</span></a>
    <a href="%(docs)speople.html" target="_blank" rel="noopener"><strong>Members and guests</strong>
      <span>Who can see notes, leave them, and create issues.</span></a>
    <a href="%(docs)sconnect.html" target="_blank" rel="noopener"><strong>Connect your tools</strong>
      <span>GitHub, Jira, Trello, Slack and email.</span></a>
    <a href="%(docs)sagents.html" target="_blank" rel="noopener"><strong>Hand notes to an agent</strong>
      <span>An AI agent fixes it, you say yes.</span></a>
  </div>""" % {'new': esc(url('/app/new')), 'items': items, 'docs': esc(DOCS)}
    send(r, 200, page('Projects', body, who=r.who))


def project_card(p, d):
    """One project at a glance: what is waiting, who is in it, what it is connected to,
    and what is left to set up."""
    boards, conns = d['boards'], d['conns']
    open_notes = sum(b['open'] for b in boards)
    last = max((b['updated'] for b in boards if b['notes']), default=0)
    live = [x for x in conns if x['state'] in ('on', 'paused')]
    broken = [x for x in live if x['state'] == 'on' and x['failing_since']]
    trackers = [x for x in live if x['role'] == 'issues']
    done = sum(1 for x in (any(b['notes'] for b in boards), len(d['people']) > 1 or bool(d['invites']),
                           bool(trackers), d['told']) if x)

    def tool(x):
        name = connections.kind_name(x['kind'])
        cls = 'bad' if x in broken else ('paused' if x['state'] == 'paused' else 'ok')
        said = {'bad': ' · not working', 'paused': ' · paused', 'ok': ''}[cls]
        return '<span class="pill %s">%s%s</span>' % (cls, esc(name), said)

    sites = ', '.join(urllib.parse.urlsplit(s).netloc or s for s in d['sites'])
    # Decoration, and named as such: the project's name is right under it, so a
    # screen reader reading "picture of" here would be reading the name twice.
    shot = ('<span class="pshot"><img src="%s" alt="" loading="lazy"></span>'
            % esc(p['preview'])) if p.get('preview') else ''
    return """
  <a class="card project" href="%(href)s">
    %(shot)s
    <div class="phead"><strong>%(name)s</strong><span class="role">%(role)s</span></div>
    <span class="where">%(sites)s</span>
    <div class="figures">
      <div><b>%(open)d</b><span>open %(notes)s</span></div>
      <div><b>%(people)d</b><span>%(ppl)s</span></div>
      <div><b class="small">%(last)s</b><span>last note</span></div>
    </div>
    %(tools)s
    %(setup)s
  </a>""" % {
        'href': esc(url('/app/p/' + p['slug'])), 'name': esc(p['name']), 'shot': shot,
        'role': 'Owner' if p['role'] == 'owner' else 'Member',
        'sites': esc(sites) if sites else '<em>No site yet</em>',
        'open': open_notes, 'notes': 'note' if open_notes == 1 else 'notes',
        'people': len(d['people']), 'ppl': 'person' if len(d['people']) == 1 else 'people',
        'last': esc(ago(last)) if last else '&ndash;',
        # What is connected, and what is left to set up, is the owner's work.
        'tools': ('<div class="tools">%s</div>'
                  % (''.join(tool(x) for x in live) or '<span class="none">No tools connected</span>'))
                 if p['role'] == 'owner' else '',
        'setup': ('<div class="setup"><i style="width:%d%%"></i><span>%d of 4 set up</span></div>' % (done * 25, done))
                 if done < 4 and p['role'] == 'owner' else ''}


def signin_get(r, rest):
    if r.who:
        return redirect(r, '/app')
    signin_form(r)


@route('POST', 'signin', signed_in=False)
def signin_post(r, rest):
    if r.form.get('step') == 'code':
        got = accounts.use_code(STORE, r.form.get('code', ''), r.h.headers.get('User-Agent', ''),
                                r.ip(), now_ms())
        if not got:
            return signin_sent(r, rest, 'That code does not fit, or it has been used. Check the email, '
                                        'or send another.')
        acct, session_tok, new, next_path = got
        r.set_cookie = session_tok
        return redirect(r, next_path or ('/app/welcome' if not acct['name'] else '/app'))
    typed = (r.form.get('email') or '').strip()
    email = accounts.clean_email(typed)
    if not email:
        return signin_form(r, typed, 'That does not look like an email address.')
    base = base_for(r.h)
    if not base:
        return notice(r, 503, 'Sign-in is not set up on this server',
                      'Whoever runs it needs to set NOTEFIX_PUBLIC_URL to the address people '
                      'reach it at, so the links it emails go to the right place.')
    try:
        tok, code = accounts.ask_for_link(STORE, email, r.ip(), now_ms())
    except accounts.TooMany:
        return signin_form(r, typed, 'Too many links asked for just now. Wait a few minutes '
                                     'and try again.')
    except accounts.Closed:
        return signin_form(r, typed, CLOSED_TEXT)
    link = base + '/app/link?t=' + tok
    MAILER.send(email, 'Your Notefix sign-in link', SIGNIN_TEXT % {'link': link, 'code': accounts.show_code(code)},
                signin_html(esc(link), code))
    sent = '/app/signin/sent?to=' + urllib.parse.quote(accounts.mask(email))
    if DEV and not MAILER.real:
        sent += '&dev=' + urllib.parse.quote(tok)
    redirect(r, sent)


# Says why, unlike TooMany: on a server only invited people can use, somebody
# turned away needs to know there is a person to ask, not to keep retrying.
CLOSED_TEXT = ('This Notefix server is for invited people. Ask whoever runs it to invite '
               'this address, then sign in again.')


SIGNIN_TEXT = """Sign in to Notefix with this link:

%(link)s

Or type this code where you asked to sign in: %(code)s

Either works once, in the next 15 minutes. If you did not ask for it, ignore
this email and nothing will happen.
"""


def signin_html(link, code):
    return mail.letter(
        'Your sign-in link',
        '<p style="margin:0">Press the button and you are in. There is no password to remember.</p>',
        ('Sign in to Notefix', link),
        'The link and the code each work once, in the next 15 minutes. If you did not ask to sign in, '
        'ignore this email: nothing happens, and nobody gets in.',
        preheader='One press, and you are signed in. The link lasts 15 minutes.', legal=LEGAL,
        mark_url=mark_url(),
        extra=('<p style="margin:0 0 6px;font:400 14px/1.5 %(font)s;color:#6b6862">Reading this somewhere '
               'else? Type this code in the window that asked:</p>'
               '<div style="font:700 26px/1.2 ui-monospace,SFMono-Regular,Menlo,monospace;letter-spacing:.12em;'
               'color:#1d1c1a;background:#f7f6f4;border:1px solid #e4e1dc;border-radius:10px;padding:14px 18px;'
               'text-align:center">%(code)s</div>') % {'code': esc(accounts.show_code(code)), 'font': mail.FONT})


def code_form(action, hidden='', error='', sent=''):
    """Where somebody types the code from the email, for when the link opened
    in another browser, or the email is on a phone and this is a laptop."""
    return """
  <form method="post" action="%(action)s" class="codeform">%(hidden)s%(sent)s
    <input type="hidden" name="step" value="code">
    <label for="code">Or type the code from the email</label>
    <div class="row"><input id="code" type="text" name="code" placeholder="ABC-123" autocomplete="one-time-code"
      autocapitalize="characters" spellcheck="false" maxlength="9" required>
    <button class="quiet" type="submit">Sign in</button></div>%(error)s
  </form>""" % {'action': esc(action), 'hidden': hidden, 'error': err_html(error),
                'sent': ('<input type="hidden" name="sent" value="%s">' % esc(sent)) if sent else ''}


def signin_sent(r, rest, error=''):
    to = r.query.get('to', '')
    extra = ''
    if not MAILER.real:
        extra = ('<p class="note">This server has no mail server set up yet, so the email was '
                 'saved on the server instead, in the <code>outbox</code> folder of its data '
                 'folder. Open the newest file there to find the link.</p>')
        dev = r.query.get('dev', '')
        if DEV and dev:
            extra += ('<p><a class="button" href="%s">Open the link (test server)</a></p>'
                      % esc(url('/app/link?t=' + urllib.parse.quote(dev))))
    body = """
  <h1>Check your email</h1>
  <p class="lead">We sent a sign-in link to <strong>%(to)s</strong>. It works once, in the
  next 15 minutes.</p>%(extra)s
  %(code)s
  <p class="fine">Nothing arrived? Look in spam, or <a href="%(again)s">send another</a>.</p>
  """ % {'to': esc(to or 'your address'), 'extra': extra, 'again': esc(url('/app/signin')),
         'code': code_form(url('/app/signin'), error=error)}
    send(r, 400 if error else 200, page('Check your email', body, narrow=True))


@route('GET', 'link', signed_in=False)
def link_get(r, rest):
    tok = r.query.get('t', '')
    email = accounts.link_address(STORE, tok, now_ms())
    if not email:
        return notice(r, 404, 'This link has expired',
                      'Sign-in links work once, for 15 minutes. Ask for a new one and use the '
                      'newest email.', ('/app/signin', 'Send a new link'))
    body = """
  <h1>Sign in to Notefix</h1>
  <p class="lead">as <strong>%(email)s</strong></p>
  <form method="post" action="%(action)s">
    <input type="hidden" name="t" value="%(tok)s">
    <button type="submit" autofocus>Sign in</button>
  </form>
  <p class="fine">Not you, or did not ask for this? Close this page and nothing happens.</p>
  """ % {'email': esc(email), 'action': esc(url('/app/link')), 'tok': esc(tok)}
    send(r, 200, page('Sign in', body, narrow=True))


@route('POST', 'link', signed_in=False)
def link_post(r, rest):
    got = accounts.use_link(STORE, r.form.get('t', ''), r.h.headers.get('User-Agent'), now_ms())
    if not got:
        return notice(r, 404, 'This link has expired',
                      'Sign-in links work once, for 15 minutes. Ask for a new one and use the '
                      'newest email.', ('/app/signin', 'Send a new link'))
    acct, session_tok, new, next_path = got
    if r.session:
        accounts.sign_out(STORE, r.session)
    r.set_cookie = session_tok
    if next_path.startswith('/app/connect'):
        # Signing in for a site: the window that site opened is waiting and
        # carries on by itself. This tab, from the email, has nothing more to do.
        r.who = acct
        return notice(r, 200, 'You are signed in',
                      'Go back to the window you were signing in from. You can close this tab.')
    redirect(r, next_path or ('/app/welcome' if not acct['name'] else '/app'))


@route('POST', 'signout')
def signout(r, rest):
    accounts.sign_out(STORE, r.session)
    r.set_cookie = ''
    r.who = None
    notice(r, 200, 'Signed out', 'You are signed out of Notefix on this browser.',
           ('/app/signin', 'Sign in again'))


# ---- first steps --------------------------------------------------------------------------

@route('GET', 'mark.png', signed_in=False)
def mark_png(r, rest):
    """The Notefix mark, for the letters this server sends. Cached hard: mail
    clients and their image proxies keep it, and it never changes."""
    if rest or not MARK_PNG:
        return not_found(r)
    send_bytes(r, 200, MARK_PNG, 'image/png', 'public, max-age=31536000, immutable')


@route('GET', 'welcome')
def welcome_get(r, rest, error='', typed=''):
    body = """
  <h1>Welcome to Notefix</h1>
  <p class="lead">What should we call you? It goes on the notes you write.</p>
  <form method="post" action="%(action)s">%(key)s
    <input type="hidden" name="next" value="%(next)s">
    <label for="name">Your name</label>
    <input id="name" type="text" name="name" value="%(name)s" maxlength="60"
           autocomplete="name" placeholder="Alex Morgan" required autofocus>
    %(error)s
    <button class="go" type="submit">Continue</button>
  </form>""" % {'action': esc(url('/app/welcome')), 'key': r.hidden_key(),
                'next': esc(accounts.safe_next(r.query.get('next') or r.form.get('next', ''))),
                'name': esc(typed or r.who['name']),
                'error': '<p class="error">%s</p>' % esc(error) if error else ''}
    send(r, 400 if error else 200, page('Welcome', body, narrow=True))


@route('POST', 'welcome')
def welcome_post(r, rest):
    name = accounts.clean_name(r.form.get('name'))
    if not name:
        return welcome_get(r, rest, 'Type the name you want on your notes.')
    with STORE.tx(write=True) as c:
        db.set_account_name(c, r.who['id'], name)
        has = bool(db.projects_of(c, r.who['id']))
    nxt = accounts.safe_next(r.form.get('next', ''))
    redirect(r, nxt or ('/app' if has else '/app/new'))


@route('GET', 'new')
def new_get(r, rest, error='', typed='', site='', site_error='', guests=False):
    """Both questions on one page, and beside them what happens after."""
    body = """
  <p class="crumb"><a href="%(projects)s">Projects</a></p>
  <div class="split">
    <div>
      <h1>Create a project</h1>
      <p class="lead">A project holds the notes for one site or product, and the people who work on it.</p>
      <form method="post" action="%(action)s" class="stack">%(key)s
        <input type="hidden" name="step" value="site">
        <div>
          <label for="name">Project name</label>
          <input id="name" type="text" name="name" value="%(name)s" maxlength="60" placeholder="Acme website"
                 required %(focus_name)s>
          <p class="hint">You can change it later.</p>%(error)s
        </div>
        <div>
          <label for="site">Site address</label>
          <input id="site" type="text" name="site" value="%(site)s" placeholder="staging.acme.com"
                 autocomplete="off" %(focus_site)s>
          <p class="hint">Where people will leave notes. Notefix only works on the sites you list, so a copied
          tag does nothing anywhere else. Add more later, like production beside staging: addresses in one
          project share their notes, page by page.</p>%(site_error)s
        </div>
        <div>
          <span class="label">Who can see the notes?</span>
          <div class="picks">
            <label class="pick"><input type="radio" name="who" value="team"%(team)s>
              <span><strong>Only people you invite</strong><span class="meta">Your team signs in. Everybody else
              sees only a button to sign in: no notes, and no way to leave one. Right for a site that is
              already live.</span></span></label>
            <label class="pick"><input type="radio" name="who" value="anyone"%(anyone)s>
              <span><strong>Anyone who opens the site</strong><span class="meta">Visitors leave notes as guests,
              with a name they type. Right for a staging site you are gathering feedback on.</span></span></label>
          </div>
          <p class="hint">You can change this at any time, on the project's People tab.</p>
        </div>
        <div class="row"><button type="submit">Create project</button>
          <button class="quiet" type="submit" name="skip" value="1" formnovalidate>No site yet</button></div>
      </form>
    </div>
    <aside class="card next">
      <h2>What happens next</h2>
      <ol class="nextsteps">
        <li><strong>Paste one line into your site.</strong><span>The next page gives you the tag, with a Copy
        button. Notefix appears on the right edge of your pages.</span></li>
        <li><strong>People leave notes on the page itself.</strong><span>Your team signs in, and their notes
        carry their name. Guests only if you let them.</span></li>
        <li><strong>Notes go where the work is.</strong><span>Invite your team, connect GitHub, Jira or
        Trello, and hear about new notes in Slack or by email.</span></li>
      </ol>
      <p class="fine"><a href="%(docs)sstart.html" target="_blank" rel="noopener">How it works, step by step</a></p>
    </aside>
  </div>""" % {'projects': esc(url('/app')), 'action': esc(url('/app/new')), 'key': r.hidden_key(),
               'name': esc(typed), 'site': esc(site), 'docs': esc(DOCS),
               'team': '' if guests else ' checked', 'anyone': ' checked' if guests else '',
               'focus_name': '' if typed and site_error else 'autofocus',
               'focus_site': 'autofocus' if typed and site_error else '',
               'error': '<p class="error">%s</p>' % esc(error) if error else '',
               'site_error': '<p class="error">%s</p>' % esc(site_error) if site_error else ''}
    send(r, 400 if (error or site_error) else 200, page('New project', body, who=r.who))


@route('POST', 'new')
def new_post(r, rest):
    name = accounts.clean_name(r.form.get('name'), accounts.PROJECT_NAME_MAX)
    guests = r.form.get('who') == 'anyone'
    if not name:
        return new_get(r, rest, 'Give the project a name. You can change it later.',
                       site=r.form.get('site', ''), guests=guests)
    if r.form.get('step') == 'name':
        # From before both questions were on one page.
        return new_get(r, rest, typed=name, guests=guests)
    origin = None
    if not r.form.get('skip'):
        if not (r.form.get('site') or '').strip():
            return new_get(r, rest, typed=name, guests=guests,
                           site_error='Type the address of your site, or press No site yet.')
        origin, problem = accounts.clean_site(r.form.get('site'))
        if problem:
            return new_get(r, rest, typed=name, site=r.form.get('site', ''), site_error=problem, guests=guests)
    try:
        slug = accounts.create_project(STORE, r.who['id'], name, now_ms(), guests)
    except accounts.TooMany:
        return notice(r, 429, 'That is a lot of projects',
                      'This account already owns as many projects as one account can. Nothing was '
                      'created. If you really need more, ask whoever runs this Notefix server.',
                      ('/app', 'Your projects'))
    if origin:
        with STORE.tx(write=True) as c:
            db.add_site(c, db.project_by_slug(c, slug)['id'], origin, now_ms())
    redirect(r, '/app/p/' + slug)


# ---- a project ---------------------------------------------------------------------------------

def project_for(r, slug):
    """(project, role), or None after saying so."""
    with STORE.tx() as c:
        p = db.project_by_slug(c, slug or '')
        role = p and db.role_in(c, p['id'], r.who['id'])
        moved = None if p else db.project_by_old_slug(c, slug or '')
        if moved and not db.role_in(c, moved['id'], r.who['id']):
            moved = None
    if moved and r.method == 'GET':
        # A link from before the owner changed the address: in a ticket, an
        # email, a bookmark. Only members learn where it went.
        q = r.h.path.split('?', 1)[1] if '?' in r.h.path else ''
        redirect(r, '/app/p/' + moved['slug'] + r.path[len('/app/p/' + slug):] + ('?' + q if q else ''))
        return None
    if not p or not role:
        # The same answer for "no such project" and "not yours".
        not_found(r, 'Project not found', 'It does not exist, or you are not a member of it. If somebody '
                  'sent you this link, ask them to invite you.')
        return None
    return p, role


SECTIONS = [('', 'Overview'), ('notes', 'Notes'), ('people', 'People'), ('connections', 'Connections'),
            ('notifications', 'Notifications'), ('settings', 'Settings')]
# What a member is here for: the notes, and how they hear about them. The tag,
# the sites, the people and the connections are the owner's to set up, and a
# member can change none of them, so they are not their business either.
MEMBER_SECTIONS = [('', 'Overview'), ('notes', 'Notes'), ('notifications', 'Notifications')]


def helps_for(section, p):
    """What to read next, chosen by the page you are on.

    In one place rather than in six templates, so that a page added later
    cannot quietly ship without one, and so that changing where a link points
    is one edit. The last row of every project page is the same shape as the
    last row of the projects page, which is where the shape comes from."""
    here = '/app/p/' + p['slug']
    rows = {
        '': ((DOCS + 'start.html', 'Put Notefix on your site',
              'The tag, where it goes, and what to check.'),
             (DOCS + 'notes.html', 'Leaving notes',
              'Pinning, drawing, and what a note carries with it.'),
             (DOCS + 'connect.html', 'Connect your tools',
              'GitHub, Jira, Trello, Slack and email.')),
        'notes': ((DOCS + 'notes.html', 'Leaving notes',
                   'Pinning, drawing, and what a note carries with it.'),
                  (DOCS + 'agents.html', 'Hand notes to an agent',
                   'An AI agent fixes it, you say yes.'),
                  (url(here + '/connections'), 'Connect your tools',
                   'Turn a note into a ticket, and close it from there.')),
        'people': ((DOCS + 'people.html', 'Members and guests',
                    'Who can see notes, leave them, and create issues.'),
                   (DOCS + 'account.html', 'Accounts and signing in',
                    'Email links, Google and GitHub. No passwords.'),
                   (DOCS + 'security.html', 'Security and privacy',
                    'Where the notes live, and who can reach them.')),
        # Not a link to the Notifications tab any more: the Slack card on this
        # page already offers that, and a footer that repeats what is directly
        # above it is a footer people stop reading.
        'connections': ((DOCS + 'notifications.html', 'Being told about notes',
                         'Slack for the team, email for each person.'),
                        (DOCS + 'connect.html', 'How connections work',
                         'What Notefix sends to a tracker, and what it does not.'),
                        (DOCS + 'security.html', 'How keys are kept',
                         'Encrypted on this server, and never shown again.')),
        'notifications': ((DOCS + 'notifications.html', 'Being told about notes',
                           'Slack for the team, email for each person.'),
                          (url(here + '/connections'), 'Connect your tools',
                           'Turn a note into a ticket, and close it from there.'),
                          (DOCS + 'account.html', 'Your account',
                           'Your name, your address, and what reaches you.')),
        'settings': ((DOCS + 'start.html#your-project-s-address', "Your project's address",
                      'What the tag looks for, and what moves when you change it.'),
                     (DOCS + 'start.html', 'Put Notefix on your site',
                      'The tag, where it goes, and what to check.'),
                     (DOCS + 'people.html', 'Members and guests',
                      'Who can see notes, leave them, and create issues.')),
    }
    return helps(*rows.get(section, rows['']))


def project_page(r, p, role, section, title, inner, code=200):
    tabs = ''.join(
        '<a href="%s"%s>%s</a>' % (esc(url('/app/p/%s%s' % (p['slug'], '/' + key if key else ''))),
                                   ' class="on" aria-current="page"' if key == section else '', esc(label))
        for key, label in (SECTIONS if role == 'owner' else MEMBER_SECTIONS))
    body = """
  <p class="crumb"><a href="%(projects)s">Projects</a></p>
  <h1>%(name)s</h1>
  <nav class="tabs">%(tabs)s</nav>
  %(inner)s
  %(helps)s""" % {'projects': esc(url('/app')), 'name': esc(p['name']), 'tabs': tabs, 'inner': inner,
                  'helps': helps_for(section, p)}
    send(r, code, page(title if section else p['name'], body, who=r.who))


def helps(*rows):
    """The footer a page ends on: a titled link and one line under it, the same
    shape the projects page uses.

    What these replace is a loose sentence at the bottom of the page, and that
    was the problem with them. "Nothing changes until you confirm, on the next
    page. About addresses" sat under Name, Picture, Address, Tag and Sites, so
    it read as a remark about all five - when it is true of exactly one of them,
    and belongs beside the button it is about.

    (href, title, one line). A link that leaves for the docs opens away from the
    dashboard; a link to another page of it does not."""
    out = []
    for href, title, line in rows:
        # "Leaves here" is not the same as "is absolute": url() returns the
        # dashboard's own absolute addresses, so testing for a scheme marked
        # every internal tab as a trip away and gave it an arrow and a new
        # window. Ask whether it is this dashboard, which is what is meant.
        here = base() or ''
        gone = not (href.startswith('/') or (here and href.startswith(here)))
        # Every one of them carries the arrow: it is read as "go and read this",
        # and a row where one is missing looks like the odd one out rather than
        # like a distinction. What still differs is the window - a link to
        # another tab of this dashboard is not a trip away, so it stays here.
        out.append('<a href="%s"%s%s><strong>%s</strong><span>%s</span></a>'
                   % (esc(href), ' target="_blank" rel="noopener"' if gone else '',
                      '' if gone else ' class="here"', esc(title), esc(line)))
    return '<div class="helps">%s</div>' % ''.join(out)


def err_html(error):
    return '<p class="error">%s</p>' % esc(error) if error else ''


def checklist(r, p, boards, people, invites, conns, told=False):
    noted = any(b['notes'] for b in boards)
    team = len(people) > 1 or bool(invites)
    tracker = [x for x in conns if x['role'] == 'issues' and x['state'] in ('on', 'paused')]
    base = '/app/p/' + p['slug']

    def step(done, title, said, action=None, soon=False):
        go = ''
        if soon:
            go = '<span class="soon">Soon</span>'
        elif action and not done:
            go = '<a class="button quiet small" href="%s">%s</a>' % (esc(url(action[0])), esc(action[1]))
        return ('<li class="%s"><span class="tick">%s</span><span class="what"><strong>%s</strong>'
                '<span>%s</span></span>%s</li>'
                % ('done' if done else '', '✓' if done else '', esc(title), esc(said), go))

    steps = [
        step(noted, 'Put Notefix on your site',
             'A note has arrived, so the tag is working.' if noted else
             'Paste the tag above into your site. This ticks itself when the first note arrives.'),
        step(team, 'Invite your team',
             ('%d people are in it.' % len(people) if len(people) > 1 else 'Invitation sent.') if team
             else 'So they can see the notes and act on them.', (base + '/people', 'Invite')),
        step(bool(tracker), 'Send notes to where you track work',
             ('Create issue sends notes to %s.' % ' and '.join(
                 connections.TRACKERS[x['kind']]['name'] for x in tracker)) if tracker else
             'GitHub, Jira or Trello: Create issue turns a note into a ticket.',
             (base + '/connections', 'Connect')),
        step(told, 'Get told when notes arrive',
             'Notes reach people in Slack or by email.' if told else 'In Slack, or by email.',
             (base + '/notifications', 'Set up')),
    ]
    got = sum(1 for x in (noted, team, bool(tracker), told) if x)
    return """
  <div class="card">
    <div class="cardhead"><h2>Get %(name)s going</h2><span>%(got)d of 4</span></div>
    <ul class="steps">%(steps)s</ul>
  </div>""" % {'name': esc(p['name']), 'got': got, 'steps': ''.join(steps)}


@route('GET', 'p')
def project_get(r, rest, error='', typed=''):
    found = project_for(r, rest[0] if rest else '')
    if not found:
        return
    p, role = found
    section = rest[1] if len(rest) > 1 else ''
    if role != 'owner' and section in ('people', 'connections', 'settings'):
        # Not hidden and then served anyway: a member has nothing to do there.
        return redirect(r, '/app/p/' + p['slug'])
    if section == 'people':
        return people_get(r, p, role, error, typed)
    if section == 'connections':
        if len(rest) == 4 and rest[3] == 'start':
            return oauth_start(r, p, role, rest[2])
        if len(rest) > 2:
            return setup_get(r, p, role, rest[2])
        return connections_get(r, p, role)
    if section == 'notifications':
        if rest[2:] == ['slack', 'start']:
            return oauth_start(r, p, role, 'slack')
        if rest[2:] == ['slack']:
            return slack_get(r, p, role)
        return notifications_get(r, p, role)
    if section == 'notes' and len(rest) == 2:
        return notes_get(r, p, role)
    if section == 'settings' and len(rest) == 2:
        return settings_get(r, p, role, changed=bool(r.query.get('changed')))
    if section:
        return not_found(r, back=('/app/p/' + p['slug'], 'Back to ' + p['name']))
    with STORE.tx() as c:
        boards = db.project_boards(c, p['id'])
        sites = db.sites_of(c, p['id'])
        people = db.members_of(c, p['id'])
        invites = db.invites_of(c, p['id'], now_ms() - accounts.INVITE_TTL_MS)
        conns = db.connections_of(c, p['id'])
        told = any(x['role'] == 'messages' and x['state'] in ('on', 'paused') for x in conns) or \
            bool(db.email_subscribers(c, p['id']))
    owner = role == 'owner'
    if not owner:
        return member_overview(r, p, role, boards, sites, people)

    if sites:
        where = ('It works on %s.' % ', '.join('<strong>%s</strong>' % esc(urllib.parse.urlsplit(s).netloc)
                                              for s in sites))
    else:
        where = ('<span class="error" style="display:inline">It will not work anywhere yet: '
                 'add your site\'s address below.</span>')

    site_rows = ''.join(
        '<li><span class="grow">%s</span>%s</li>'
        % (esc(s), ('<form method="post" action="%s">%s<input type="hidden" name="remove" value="%s">'
                    '<button class="quiet small" type="submit">Remove</button></form>'
                    % (esc(url('/app/p/%s/sites' % p['slug'])), r.hidden_key(), esc(s))) if owner else '')
        for s in sites) or '<li><span class="grow meta">No sites yet.</span></li>'
    add_site = ''
    if owner:
        add_site = """
    <form method="post" action="%(action)s" style="margin-top:.8rem">%(key)s
      <label for="site">Add a site</label>
      <div class="row"><input id="site" type="text" name="site" value="%(typed)s"
        placeholder="staging.acme.com" autocomplete="off" required>
      <button class="quiet" type="submit">Add</button></div>%(error)s
    </form>""" % {'action': esc(url('/app/p/%s/sites' % p['slug'])), 'key': r.hidden_key(),
                  'typed': esc(typed), 'error': err_html(error)}

    if boards:
        board_rows = ''.join(
            '<li><span class="grow"><strong>%s</strong></span><span class="meta">%s · %s</span></li>'
            % (esc(b['name']), ('%d open' % b['open']), ('changed ' + ago(b['updated'])) if b['updated'] else 'no changes')
            for b in boards)
    else:
        board_rows = ('<li><span class="grow meta">No notes yet. Each page people leave notes on '
                      'gets a board here.</span></li>')

    broken = ''.join(
        '<li><span class="grow"><span class="pill bad">Not working</span> <strong>%s</strong><br>'
        '<span class="problem">%s</span></span>%s</li>'
        % (esc(connections.kind_name(x['kind'])), esc(x['error'] or 'Something went wrong.'),
           ('<a class="button quiet small" href="%s">Fix</a>' % esc(url('/app/p/%s/%s' % (
               p['slug'], 'notifications' if x['role'] == 'messages' else 'connections')))) if owner else '')
        for x in conns if x['state'] == 'on' and not x['ok'] and x['checked'])
    if broken:
        broken = ('<div class="card"><ul class="plain conns">%s</ul><p class="meta" style="margin:.6rem 0 0">'
                  'Nothing is lost: notes wait, and go through once it works again.%s</p></div>'
                  % (broken, " The project's owner is emailed about it." if not owner else ''))
    noted = any(b['notes'] for b in boards)
    tag_block = """
  <div class="row taghead"><h2>Your tag</h2>
    <button class="quiet small" type="button" data-copy="tag">Copy</button></div>
  <p>Paste this into your site's HTML, just before <code>&lt;/body&gt;</code>. %(where)s</p>
  <pre id="tag">%(tag)s</pre>""" % {'where': where, 'tag': esc(tag_for(p['slug']))}
    if not noted:
        # A project nobody has left a note on yet: the tag is the one thing left
        # to do, so it comes first, with what to expect once it is pasted.
        tag_block = """
  <div class="card first">
    <p class="ok">%(name)s is ready. One step left: put Notefix on your site.</p>
    <div class="row taghead" style="margin-top:.6rem"><h2>Your tag</h2>
      <button class="quiet small" type="button" data-copy="tag">Copy</button></div>
    <pre id="tag">%(tag)s</pre>
    <ol class="how-steps">
      <li>Copy it, and paste it into your site's HTML, just before <code>&lt;/body&gt;</code>.</li>
      <li>Publish, and open your site. A thin orange handle appears on the right edge: that is Notefix.</li>
      <li>Leave a note. This page notices, and ticks the first step off.</li>
    </ol>
    <p class="meta" style="margin:.8rem 0 0">%(where)s %(who)s
    <a href="%(docs)sstart.html#3-paste-the-tag" target="_blank" rel="noopener">If the handle does not appear</a></p>
  </div>""" % {'name': esc(p['name']), 'tag': esc(tag_for(p['slug'])), 'where': where, 'docs': esc(DOCS),
               'who': ('Anybody who opens the site can leave notes as a guest.' if p['guests'] else
                       'Only people you invite see the notes; everybody else sees a button to sign in.')
               + ' <a href="%s">Change</a>.' % esc(url('/app/p/%s/people' % p['slug']))}
    done = checklist(r, p, boards, people, invites, conns, told) if not (noted and people and told) else ''
    inner = """
  %(broken)s
  %(first)s
  %(latest)s
  %(checklist)s
  %(boards)s
  """ % {'broken': broken, 'checklist': done, 'first': '' if noted else tag_block,
           'latest': latest_notes(r, p) if noted else '',
           'boards': ("""
  <h2>Boards</h2>
  <div class="card"><ul class="plain">%s</ul></div>""" % board_rows) if noted else ''}
    project_page(r, p, role, '', p['name'], inner, 400 if error else 200)


# ---- reading the notes away from the site ------------------------------------------
#
# The dashboard used to say "3 open on /checkout" and leave it there. This is
# the list: what was written, by whom, on which page, and a link that opens the
# note where it is pinned, which the tag already understands (?note=<id>).
#
# Reading only, on purpose. A note belongs on the page it is about, and a
# dashboard that grew a reply box would slowly become a worse comment tool.

# A picture is only ever three shapes, and one of them is deliberately absent.
#
# NOT SVG. An SVG carries script, and while a data: URI in an <img> does not run
# it, this string is stored and could later be put somewhere that does - an
# <object>, a download, a new tab. The canvas that makes these emits JPEG, so
# excluding it costs nothing and removes the question.
#
# The cap is on the TEXT, which is what is stored and served, rather than on the
# decoded bytes: base64 is a third bigger, and the number that matters is the
# one that goes into the row and down the wire.
PREVIEW_MAX = 192 * 1024
PREVIEW_RE = re.compile(r'^data:image/(?:png|jpeg|webp);base64,[A-Za-z0-9+/]+={0,2}$')


def clean_preview(said):
    """(data URI to store, problem to say). Empty and empty means "take it off".

    It used to answer '' for everything it did not like, on the reasoning that
    nothing but the picker could reach it. That was wrong, and it is the whole
    of why choosing a photo looked like a broken button: a busy picture came
    back over the cap, was quietly turned into "no picture", and the page then
    said "No picture yet" as though nothing had been chosen. A thing that
    refuses has to say it refused."""
    said = (said or '').strip()
    if not said:
        return '', ''
    if len(said) > PREVIEW_MAX:
        return '', 'That picture is too big, even shrunk. Try a smaller one.'
    if not PREVIEW_RE.match(said):
        return '', 'That did not arrive as a picture. Try a PNG, JPEG or WebP.'
    return said, ''


NOTE_STATE = {'open': ('open', 'note'), 'done': ('done', 'ok'), 'answered': ('answered', ''),
              'rejected': ('not doing', 'paused')}


def note_link(note, board, sites):
    """Where this note lives, on the site it was left on: the first address the
    project has, the page's own path, and the note's id for the tag to jump to."""
    if not sites:
        return ''
    screen = note.get('screen') or ''
    path = screen if screen.startswith('/') else ('/' + screen.strip('/') if screen not in ('', 'home') else '/')
    return '%s%s?note=%s' % (sites[0].rstrip('/'), path, urllib.parse.quote(str(note.get('id', ''))))


def note_row(note, board, sites):
    who = (note.get('account') or {}).get('name') or note.get('by') or 'Somebody'
    guest = '' if note.get('account') else ' <span class="pill paused">guest</span>'
    state, pill = NOTE_STATE.get(note.get('status') or 'open', ('open', ''))
    issue = note.get('issue') or {}
    filed = ''
    if issue.get('ref') and issue.get('state') == 'filed':
        where = connections.kind_name(issue.get('tracker', '')) if issue.get('tracker') else 'the tracker'
        filed = ('<a class="pill ok" href="%s" target="_blank" rel="noopener">%s %s</a>'
                 % (esc(issue.get('url') or '#'), esc(where), esc(str(issue['ref'])))) if issue.get('url') else                 ('<span class="pill ok">%s %s</span>' % (esc(where), esc(str(issue['ref']))))
    carries = []
    if note.get('shots'):
        carries.append('%d screenshot%s' % (len(note['shots']), '' if len(note['shots']) == 1 else 's'))
    if note.get('strokes'):
        carries.append('a drawing')
    if note.get('kind') == 'decision':
        carries.append('a decision')
    link = note_link(note, board, sites)
    text = (note.get('text') or '').strip() or '(no words, just a mark on the page)'
    return """
  <li class="note-row">
    <div class="said">%(open)s%(text)s%(close)s</div>
    <div class="about"><strong>%(who)s</strong>%(guest)s <span class="meta">on %(board)s · %(when)s%(carries)s</span>
      <span class="pill %(pill)s">%(state)s</span>%(filed)s</div>
  </li>""" % {
        'open': ('<a href="%s" target="_blank" rel="noopener">' % esc(link)) if link else '',
        'close': '</a>' if link else '', 'text': esc(text[:400]),
        'who': esc(who), 'guest': guest, 'board': esc(board),
        'when': esc(ago(note.get('updated') or note.get('created') or 0)),
        'carries': (' · ' + ', '.join(carries)) if carries else '',
        'pill': pill, 'state': state, 'filed': filed}


PER_PAGE = 50


def notes_get(r, p, role):
    board = (r.query.get('board') or '').strip()
    mine = r.query.get('who') == 'mine'
    open_only = r.query.get('show') != 'all'
    look = (r.query.get('q') or '').strip()[:80]
    try:
        page_no = max(0, int(r.query.get('from', '0')))
    except ValueError:
        page_no = 0
    with STORE.tx() as c:
        names = [n for _, n in db.board_names(c, p['id'])]
        if board not in names:
            board = ''
        who = r.who['id'] if mine else None
        total = db.project_note_count(c, p['id'], board or None, who, open_only, look)
        notes = db.project_notes(c, p['id'], PER_PAGE, page_no * PER_PAGE, board or None, who, open_only, look)
        sites = db.sites_of(c, p['id'])

    def here(**changed):
        q = {'board': board, 'who': 'mine' if mine else '', 'show': '' if open_only else 'all', 'q': look}
        q.update(changed)
        q = {k: v for k, v in q.items() if v}
        return url('/app/p/%s/notes%s' % (p['slug'], ('?' + urllib.parse.urlencode(q)) if q else ''))

    def pick(label, on, **changed):
        return '<a%s href="%s">%s</a>' % (' class="on"' if on else '', esc(here(**changed)), esc(label))

    def group(label, chips):
        return '<div class="pickgroup"><span class="pl">%s</span><div class="chips">%s</div></div>' % (label, chips)

    picks = group('Show', pick('Open', open_only, show='') + pick('Everything', not open_only, show='all'))
    picks += group('Who', pick('Everybody', not mine, who='') + pick('Only mine', mine, who='mine'))
    if names:
        pages = pick('Every page', not board, board='') + ''.join(pick(n, n == board, board=n) for n in names[:14])
        picks += group('Page', pages)

    rows = ''.join(note_row(n, b, sites) for b, n in notes)
    if not rows:
        rows = ('<li class="note-row"><div class="said meta">%s</div></li>'
                % ('Nothing matches “%s”. Try Everything, or a different word.' % esc(look) if look else
                   ('Nothing open here. Try Everything.' if open_only else 'No notes yet.')))
    more = ''
    if total > (page_no + 1) * PER_PAGE:
        more = ('<p style="margin-top:1rem"><a class="button quiet" href="%s">Show older</a></p>'
                % esc(here(**{'from': str(page_no + 1)})))
    inner = """
  <form method="get" action="%(action)s" class="notesearch">%(keep)s
    <label class="sr" for="q">Search the notes</label>
    <div class="row"><input id="q" type="search" name="q" value="%(look)s" autocomplete="off"
      placeholder="Search what people wrote, or who wrote it"><button class="quiet" type="submit">Search</button>%(clear)s</div>
  </form>
  <div class="notefilters">%(picks)s</div>
  <p class="meta count">%(count)s%(where)s%(found)s. Press one to open it on the page, where it is pinned.</p>
  <div class="card"><ul class="plain notes">%(rows)s</ul></div>
  %(more)s""" % {
        'action': esc(url('/app/p/%s/notes' % p['slug'])), 'look': esc(look),
        'keep': ''.join('<input type="hidden" name="%s" value="%s">' % (k, esc(v)) for k, v in
                        (('board', board), ('who', 'mine' if mine else ''), ('show', '' if open_only else 'all'))
                        if v),
        'clear': ('<a class="button quiet" href="%s">Clear</a>' % esc(here(q=''))) if look else '',
        'picks': picks, 'rows': rows, 'more': more,
        'count': '%d note%s' % (total, '' if total == 1 else 's'),
        'where': (' on %s' % esc(board)) if board else '',
        'found': (' matching “%s”' % esc(look)) if look else ''}
    project_page(r, p, role, 'notes', 'Notes · ' + p['name'], inner)


def latest_notes(r, p, how_many=5):
    """What is waiting, on the page somebody lands on. The dashboard's job is
    to answer "anything new?" without a second click."""
    with STORE.tx() as c:
        open_count = db.project_note_count(c, p['id'], open_only=True)
        notes = db.project_notes(c, p['id'], how_many, 0, open_only=True)
        if not notes:                                  # nothing open: show the last said anyway
            notes = db.project_notes(c, p['id'], how_many, 0)
        sites = db.sites_of(c, p['id'])
    all_notes = esc(url('/app/p/%s/notes' % p['slug']))
    rows = ''.join(note_row(n, b, sites) for b, n in notes)
    return """
  <div class="row taghead" style="margin-top:0"><h2>%(head)s</h2>
    <a class="button quiet small" href="%(all)s">All notes</a></div>
  <div class="card"><ul class="plain notes">%(rows)s</ul>%(more)s</div>""" % {
        'head': ('%d note%s open' % (open_count, '' if open_count == 1 else 's')) if open_count
                else 'Nothing open',
        'all': all_notes, 'rows': rows,
        'more': ('<p class="meta" style="margin:.8rem 0 0"><a href="%s">The other %d</a>, and everything '
                 'that is done.</p>' % (all_notes, open_count - how_many)) if open_count > how_many else ''}


def member_overview(r, p, role, boards, sites, people):
    """What somebody who was invited came for: where the notes are, how many
    are waiting, and who else is in it. The tag, the sites and the connections
    belong to whoever owns the project."""
    owners = [m['name'] or m['email'] for m in people if m['role'] == 'owner']
    open_notes = sum(b['open'] for b in boards)
    where = ''.join(
        '<li><span class="grow"><a href="%s" target="_blank" rel="noopener">%s</a></span>'
        '<span class="meta">open the site</span></li>'
        % (esc(s), esc(urllib.parse.urlsplit(s).netloc or s)) for s in sites)
    if boards:
        rows = ''.join(
            '<li><span class="grow"><strong>%s</strong></span><span class="meta">%s · %s</span></li>'
            % (esc(b['name']), '%d open' % b['open'],
               ('changed ' + ago(b['updated'])) if b['updated'] else 'no changes')
            for b in boards)
    else:
        rows = ('<li><span class="grow meta">No notes yet. Open the site, press the handle on the right edge, '
                'and leave one.</span></li>')
    inner = """
  <p class="lead">%(open)s. You are a member of this project: leave notes on the site, and act on
  everybody else's. %(owner)s looks after its settings.</p>

  %(latest)s

  %(sites)s

  <h2>Boards</h2>
  <p class="meta" style="margin:-.2rem 0 .6rem">One for each page people have left notes on.</p>
  <div class="card"><ul class="plain">%(rows)s</ul></div>

  <p class="fine"><a href="%(notes)s">Read every note</a> ·
  Want to hear when they arrive? <a href="%(notifications)s">Choose your emails</a>.
  <a href="%(docs)snotes.html" target="_blank" rel="noopener">How notes work</a></p>""" % {
        'open': ('%d note%s waiting' % (open_notes, '' if open_notes == 1 else 's')) if open_notes
                else 'Nothing waiting',
        'owner': esc(' and '.join(owners)) if owners else 'Its owner',
        'sites': ('<h2>Where the notes are</h2><div class="card"><ul class="plain">%s</ul></div>' % where)
                 if where else '',
        'rows': rows, 'notifications': esc(url('/app/p/%s/notifications' % p['slug'])), 'docs': esc(DOCS),
        'notes': esc(url('/app/p/%s/notes' % p['slug'])),
        'latest': latest_notes(r, p) if any(b['notes'] for b in boards) else ''}
    project_page(r, p, role, '', p['name'], inner)


def people_get(r, p, role, error='', typed='', sent='', saved=False):
    owner = role == 'owner'
    with STORE.tx() as c:
        people = db.members_of(c, p['id'])
        invites = db.invites_of(c, p['id'], now_ms() - accounts.INVITE_TTL_MS)
        owners = db.owner_count(c, p['id'])
    action = esc(url('/app/p/%s/people' % p['slug']))

    def remove_button(who):
        me = who['id'] == r.who['id']
        if me and not (who['role'] == 'owner' and owners < 2):
            return ('<form method="post" action="%s">%s<input type="hidden" name="leave" value="1">'
                    '<button class="quiet small" type="submit">Leave</button></form>' % (action, r.hidden_key()))
        if owner and not me:
            hand = ('<form method="post" action="%s">%s<input type="hidden" name="owner" value="%d">'
                    '<button class="quiet small" type="submit">Make owner</button></form>'
                    % (action, r.hidden_key(), who['id'])) if who['role'] == 'member' else ''
            return hand + ('<form method="post" action="%s">%s<input type="hidden" name="remove" value="%d">'
                    '<button class="quiet small" type="submit">Remove</button></form>'
                    % (action, r.hidden_key(), who['id']))
        return ''

    rows = ''.join(
        '<li><span class="grow"><strong>%s</strong>%s<br><span class="meta">%s</span></span>'
        '<span class="meta">%s</span>%s</li>'
        % (esc(m['name'] or m['email']), ' <span class="meta">· you</span>' if m['id'] == r.who['id'] else '',
           esc(m['email']), 'Owner' if m['role'] == 'owner' else 'Member', remove_button(m))
        for m in people)
    pending = ''.join(
        '<li><span class="grow">%s<br><span class="meta">invited %s</span></span>%s</li>'
        % (esc(i['email']), ago(i['created']),
           ('<form method="post" action="%s">%s<input type="hidden" name="cancel" value="%s">'
            '<button class="quiet small" type="submit">Cancel</button></form>'
            % (action, r.hidden_key(), esc(i['email']))) if owner else '')
        for i in invites)

    invite_form = ''
    if owner:
        invite_form = """
  <div class="card">
    <form method="post" action="%(action)s">%(key)s
      <label for="invite">Invite by email</label>
      <p class="meta" style="margin:-.1rem 0 .6rem">They get a link to join %(name)s. Members see
      every note and the tag; only owners change sites and people.</p>
      <div class="row"><input id="invite" type="email" name="invite" value="%(typed)s"
        placeholder="colleague@company.com" autocomplete="off" required>
      <button type="submit">Send invite</button></div>%(error)s%(sent)s
    </form>
  </div>""" % {'action': action, 'key': r.hidden_key(), 'name': esc(p['name']), 'typed': esc(typed),
               'error': err_html(error),
               'sent': '<p class="ok" style="margin:.6rem 0 0">Invitation sent to %s.</p>' % esc(sent) if sent else ''}

    if owner:
        guests = """
  <h2>Guests</h2>
  <div class="card">
    <form method="post" action="%(action)s" id="guests-form">%(key)s<input type="hidden" name="guests_form" value="1">
      <label class="switch">
        <span class="what"><strong>Let guests leave notes</strong>
          <span class="meta">%(state)s</span></span>
        <input type="checkbox" name="guests" value="1" role="switch"%(on)s>
      </label>
      <div class="under%(dim)s">
        <label class="check"><input type="checkbox" name="guest_issues" value="1"%(issues)s%(off)s>
          <span><strong>Guests may create issues</strong><br><span class="meta">Their notes can go straight to
          your tracker, without a member looking first.</span></span></label>
      </div>
      <div class="go"><button class="quiet" type="submit">Save</button>%(saved)s</div>
    </form>
  </div>""" % {'action': action, 'key': r.hidden_key(), 'on': ' checked' if p['guests'] else '',
                'issues': ' checked' if p['guest_issues'] else '',
                'dim': '' if p['guests'] else ' off', 'off': '' if p['guests'] else ' disabled',
                'state': ('Anybody on your site can leave a note with a name they type, and an email if they '
                          'want to hear back. They change and delete only their own notes.') if p['guests'] else
                         ('Off. Only members see the notes, or leave them: everybody else sees nothing but a '
                          'button to sign in.'),
                'saved': ' <span class="ok">Saved.</span>' if saved else ''}
    else:
        guests = ('<p class="fine">%s</p>' % (
            'People who are not members can leave notes on the site as guests.' if p['guests'] else
            'Only members can see and leave notes on the site.'))
    inner = """
  %(form)s
  <h2>In this project</h2>
  <div class="card"><ul class="plain folk">%(rows)s</ul></div>
  %(pending)s
  %(guests)s
  """ % {'form': invite_form, 'rows': rows, 'guests': guests,
         'pending': ('<h2>Invited</h2><div class="card"><ul class="plain">%s</ul></div>' % pending) if pending else ''}
    project_page(r, p, role, 'people', 'People · ' + p['name'], inner, 400 if error else 200)


@route('POST', 'p')
def project_post(r, rest):
    if len(rest) < 2 or rest[1] not in ('sites', 'people', 'connections', 'notifications', 'settings') or \
            (rest[1] not in ('connections', 'notifications') and len(rest) != 2) or len(rest) > 3:
        return not_found(r)
    found = project_for(r, rest[0])
    if not found:
        return
    p, role = found
    here = '/app/p/%s' % p['slug']

    if rest[1] == 'notifications':
        if len(rest) == 2:
            return notifications_post(r, p, role)
        if role != 'owner':
            return notice(r, 403, 'Only the owner can do that',
                          'Ask whoever owns %s to connect Slack.' % p['name'], (here + '/notifications', 'Back'))
        return slack_post(r, p)

    if rest[1] == 'connections':
        if role != 'owner':
            return notice(r, 403, 'Only the owner can do that',
                          'Ask whoever owns %s to change its connections.' % p['name'], (here + '/connections', 'Back'))
        if len(rest) != 3:
            return redirect(r, here + '/connections')
        return setup_post(r, p, rest[2])

    if rest[1] == 'people' and r.form.get('leave'):
        with STORE.tx(write=True) as c:
            mine = db.role_in(c, p['id'], r.who['id'])
            if mine == 'owner' and db.owner_count(c, p['id']) < 2:
                return notice(r, 409, 'A project needs an owner',
                              'You are its only owner. Make somebody else the owner first, or delete the '
                              'project on its Settings tab.', (here + '/people', 'Back'))
            db.remove_member(c, p['id'], r.who['id'])
        return notice(r, 200, 'You left %s' % p['name'], 'It is no longer in your projects.',
                      ('/app', 'Your projects'))

    if role != 'owner':
        return notice(r, 403, 'Only the owner can do that',
                      'Ask whoever owns %s to make that change.' % p['name'], (here, 'Back'))

    if rest[1] == 'settings':
        return settings_post(r, p, role)

    if rest[1] == 'sites':
        if r.form.get('remove'):
            with STORE.tx(write=True) as c:
                db.remove_site(c, p['id'], r.form['remove'])
            return redirect(r, here + '/settings')
        origin, problem = accounts.clean_site(r.form.get('site'))
        if problem:
            return settings_get(r, p, role, site_error=problem, typed_site=r.form.get('site', ''))
        with STORE.tx(write=True) as c:
            db.add_site(c, p['id'], origin, now_ms())
        return redirect(r, here + '/settings')

    # people
    if r.form.get('guests_form'):
        with STORE.tx(write=True) as c:
            db.set_guest_rules(c, p['id'], bool(r.form.get('guests')), bool(r.form.get('guest_issues')))
            p = db.project(c, p['id'])
        return people_get(r, p, role, saved=True)
    if r.form.get('cancel'):
        with STORE.tx(write=True) as c:
            db.cancel_invite(c, p['id'], r.form['cancel'])
        return redirect(r, here + '/people')
    if r.form.get('owner'):
        return hand_over_post(r, p, role)
    if r.form.get('remove'):
        try:
            gone = int(r.form['remove'])
        except ValueError:
            return redirect(r, here + '/people')
        with STORE.tx(write=True) as c:
            if gone != r.who['id']:
                db.remove_member(c, p['id'], gone)
        return redirect(r, here + '/people')

    typed = (r.form.get('invite') or '').strip()
    address = accounts.clean_email(typed)
    if not address:
        return people_get(r, p, role, 'That does not look like an email address.', typed)
    with STORE.tx() as c:
        already = [m for m in db.members_of(c, p['id']) if m['email'] == address]
    if already:
        return people_get(r, p, role, '%s is already in this project.' % address, typed)
    base_url = base_for(r.h)
    if not base_url:
        return notice(r, 503, 'Email is not set up on this server',
                      'Whoever runs it needs to set NOTEFIX_PUBLIC_URL.')
    try:
        tok = accounts.invite(STORE, p['id'], address, r.who['id'], now_ms())
    except accounts.TooMany:
        return people_get(r, p, role, 'That is a lot of invitations for one day. Try again tomorrow.', typed)
    link = base_url + '/app/invite?t=' + tok
    who = r.who['name'] or r.who['email']
    MAILER.send(address, '%s invited you to %s on Notefix' % (who, p['name']),
                INVITE_TEXT % {'who': who, 'project': p['name'], 'link': link},
                invite_html(esc(who), esc(p['name']), esc(link)))
    people_get(r, p, role, sent=address)


def hand_over_post(r, p, role):
    """Make a member the owner: what it means first, then the swap."""
    people_url = '/app/p/%s/people' % p['slug']
    try:
        to = int(r.form['owner'])
    except ValueError:
        return redirect(r, people_url)
    with STORE.tx() as c:
        them = next((m for m in db.members_of(c, p['id']) if m['id'] == to and m['role'] == 'member'), None)
        full = db.project_count(c, to) >= accounts.PROJECTS_PER_ACCOUNT
        connected = bool(db.connections_of(c, p['id']))
    if not them:
        return redirect(r, people_url)
    name = them['name'] or them['email']
    if full:
        return notice(r, 409, '%s owns too many projects' % name,
                      'They already own as many as one account may on this server.', (people_url, 'Back'))
    if not r.form.get('confirm'):
        inner = """
  <h2 style="margin-top:0">Make %(name)s the owner of %(project)s?</h2>
  <p>A project has one owner. <strong>%(name)s</strong>%(email)s takes over from you.</p>
  <h2>What happens</h2>
  <ul class="plain said">
    <li>%(name)s decides about the project from now on: its people, guests, sites, settings and connections,
    and whether it is deleted.</li>
    <li>You stay in it as a member. You can leave notes and act on them, and leave the project if you want.</li>
    <li>Notes, sites and the tag stay exactly as they are.</li>%(keys)s
    <li>You cannot take it back. Only %(name)s can make you the owner again.</li>
  </ul>
  <form method="post" action="%(action)s" class="card confirm">%(key)s
    <input type="hidden" name="owner" value="%(id)d"><input type="hidden" name="confirm" value="1">
    <div class="row"><button type="submit">Make %(name)s the owner</button>
      <a class="button quiet" href="%(action)s">Cancel</a></div>
  </form>""" % {'name': esc(name), 'email': ' (%s)' % esc(them['email']) if them['name'] else '', 'project': esc(p['name']), 'id': to,
                'keys': ('\n    <li>Connections keep working, with the keys you gave them. If a key is from your own '
                         'account, ask %s to connect again with theirs.</li>' % esc(name)) if connected else '',
                'action': esc(url(people_url)), 'key': r.hidden_key()}
        return project_page(r, p, role, 'people', 'Change the owner · ' + p['name'], inner)
    with STORE.tx(write=True) as c:
        done = db.project_count(c, to) < accounts.PROJECTS_PER_ACCOUNT and \
            db.hand_over(c, p['id'], r.who['id'], to)
    if not done:
        return redirect(r, people_url)
    base_url = base_for(r.h)
    if base_url:
        who = r.who['name'] or r.who['email']
        link = base_url + '/app/p/' + p['slug']
        MAILER.send(them['email'], '%s made you the owner of %s' % (who, p['name']),
                    OWNER_TEXT % {'who': who, 'project': p['name'], 'link': link},
                    mail.letter('You are now the owner of %s' % esc(p['name']),
                                '<p style="margin:0">%s handed it to you. You decide who is in it, which sites it is '
                                'on and what it is connected to.</p>' % esc(who),
                                ('Open %s' % esc(p['name']), esc(link)), legal=LEGAL, mark_url=mark_url()))
    notice(r, 200, '%s is now the owner' % name,
           'You are still in %s, as a member. We have sent them an email.' % p['name'] if base_url else
           'You are still in %s, as a member.' % p['name'], ('/app/p/' + p['slug'], 'Back to ' + p['name']))


OWNER_TEXT = """%(who)s made you the owner of %(project)s on Notefix.

You decide who is in it, which sites it is on and what it is connected to:

%(link)s
"""


# ---- settings: the project's name and address --------------------------------------------------

def settings_get(r, p, role, name_error='', typed_name='', slug_error='', typed_slug='', saved=False,
                 changed=False, site_error='', typed_site='', preview_error=''):
    action = esc(url('/app/p/%s/settings' % p['slug']))
    with STORE.tx() as c:
        was = db.old_slugs_of(c, p['id'])
        sites = db.sites_of(c, p['id'])
    earlier = ''
    if was:
        earlier = ('<p class="hint" style="margin-top:1rem">Earlier: %s. Still this project\'s, so nobody else '
                   'can take %s, and you can go back to %s.</p>'
                   % (', '.join('<code>%s</code>' % esc(w) for w in was),
                      'it' if len(was) == 1 else 'them', 'it' if len(was) == 1 else 'one'))
    done = ''
    if changed:
        done = """
  <div class="card first">
    <p class="ok">The address is now <code>%(slug)s</code>. Paste the new tag into your sites, in place of the old one.</p>
    <div class="row taghead" style="margin-top:.6rem"><h2>Your new tag</h2>
      <button class="quiet small" type="button" data-copy="tag">Copy</button></div>
    <pre id="tag">%(tag)s</pre>
  </div>""" % {'slug': esc(p['slug']), 'tag': esc(tag_for(p['slug']))}

    inner = """
  %(done)s
  <h2>Name</h2>
  <div class="card">
    <form method="post" action="%(action)s">%(key)s
      <label for="name">Project name</label>
      <div class="row"><input id="name" type="text" name="name" value="%(name)s" maxlength="60" required>
        <button class="quiet" type="submit">Save</button></div>
      <p class="hint">What people see on your site, in emails and on tickets. The address stays as it is.</p>
      %(name_error)s%(saved)s
    </form>
  </div>

  <h2>Project picture</h2>
  <div class="card">
    <p>Shown on this project's card, so a list of them is recognisable at a glance.
    A logo or a screenshot. Nobody outside this dashboard sees it.</p>
    <form method="post" action="%(action)s" id="preview-form">%(key)s
      <input type="hidden" name="section" value="picture">
      <input type="hidden" name="preview" id="preview-data" value="">
      <!-- A REAL input, in the document, with no name so it is never posted.
           It used to be made in script and clicked while detached, which works
           in Chrome and does not in Safari: nothing holds the element, so it
           can be collected while the picker is still open and the `change`
           never arrives. The picker opens, you choose a file, and nothing
           happens - which is exactly what it did. -->
      <input type="file" id="preview-file" class="offscreen"
             accept="image/png,image/jpeg,image/webp" tabindex="-1" aria-hidden="true">
      <div class="row pickrow">
        <span class="shot %(shot_cls)s" id="preview-shot">%(shot)s</span>
        <button class="quiet" type="button" id="preview-pick">Choose a picture</button>
        %(preview_off)s
      </div>
      <p class="hint">It is shrunk in your browser before it is sent, so a big screenshot is fine.</p>
      <p class="error" id="preview-said" hidden></p>
      %(preview_error)s%(preview_saved)s
    </form>
  </div>

  <h2>Pictures on notes</h2>
  <div class="card">
    <form method="post" action="%(action)s">%(key)s<input type="hidden" name="section" value="pictures">
      <label class="switch">
        <span class="what"><strong>Add a picture of the page to each new note</strong>
          <span class="meta">%(pictures_state)s</span></span>
        <input type="checkbox" name="pictures" value="1" role="switch"%(pictures_on)s>
      </label>
      <div class="go"><button class="quiet" type="submit">Save</button>%(pictures_saved)s</div>
    </form>
  </div>

  <h2>Address</h2>
  <div class="card">
    <p>Your tag finds this project by its address, <code>%(slug)s</code>. No other project can have it.</p>
    <form method="post" action="%(action)s">%(key)s
      <label for="slug">New address</label>
      <div class="row"><input id="slug" type="text" name="slug" value="%(typed_slug)s" maxlength="60"
        placeholder="acme-staging" autocomplete="off" spellcheck="false" autocapitalize="off" required>
        <button class="quiet" type="submit">Change</button></div>
      <p class="hint">Letters, digits and dashes. With a random part, like the one Notefix gave it, nobody can
      find the project by guessing: keep one if your site is not public.
      Nothing changes until you confirm, on the next page.</p>%(slug_error)s
    </form>
    <form method="post" action="%(action)s" style="margin-top:.9rem">%(key)s
      <input type="hidden" name="random" value="1">
      <button class="quiet small" type="submit">Make a new random address</button>
    </form>
    %(earlier)s
  </div>
  <h2>Your tag</h2>
  <div class="card">
    <div class="row taghead" style="margin:0 0 .6rem"><p style="margin:0">Paste this into your site's HTML,
      just before <code>&lt;/body&gt;</code>.</p>
      <button class="quiet small" type="button" data-copy="tag">Copy</button></div>
    <pre id="tag">%(tag)s</pre>
  </div>

  <h2>Sites</h2>
  <div class="card">
    <p class="meta" style="margin:0 0 .6rem">Every address this project works on: staging beside production,
    www beside the bare domain, localhost while you build. They share everything, and notes go by the page's
    path, so a note left on <code>/checkout</code> is there on every address here that has a
    <code>/checkout</code> page.</p>
    <ul class="plain">%(sites)s</ul>
    <form method="post" action="%(siteaction)s" style="margin-top:.8rem">%(key)s
      <label for="site">Add a site</label>
      <div class="row"><input id="site" type="text" name="site" value="%(typed_site)s"
        placeholder="staging.acme.com" autocomplete="off" required>
      <button class="quiet" type="submit">Add</button></div>%(site_error)s
    </form>
  </div>

  <div class="danger-zone">
    <form method="post" action="%(action)s">%(key)s<input type="hidden" name="section" value="delete">
      <button class="quiet" type="submit">Delete this project</button>
      <p class="hint">The next page says what goes with it, before anything does.</p>
    </form>
  </div>

""" % {
        'pictures_on': ' checked' if p['pictures'] else '',
        'pictures_state': ('It shows what its writer saw, so the team can see it too, and whatever else is on the '
                           'page. Turn it off if your pages show customers\' details.') if p['pictures'] else
                          'Off. Notes carry only what people write, draw and paste.',
        'pictures_saved': ' <span class="ok">Saved.</span>' if saved == 'pictures' else '',
        'done': done, 'action': action, 'key': r.hidden_key(), 'name': esc(typed_name or p['name']),
        'slug': esc(p['slug']), 'typed_slug': esc(typed_slug), 'earlier': earlier, 'docs': esc(DOCS),
        'name_error': err_html(name_error), 'slug_error': err_html(slug_error),
        'preview_error': err_html(preview_error),
        # WHICH card was saved, not merely that something was. As a bare flag
        # this only ever rendered in the Name card, so choosing a picture
        # reported itself under the project's name, where nothing had changed.
        'saved': ('<p class="ok" style="margin:.6rem 0 0">Saved.</p>'
                  if saved in (True, 'name') else ''),
        'preview_saved': ('<p class="ok" style="margin:.6rem 0 0">Saved.</p>'
                          if saved == 'picture' else ''),
        'tag': esc(tag_for(p['slug'])), 'siteaction': esc(url('/app/p/%s/sites' % p['slug'])),
        'typed_site': esc(typed_site), 'site_error': err_html(site_error),
        'shot': ('<img src="%s" alt="">' % esc(p['preview'])) if p.get('preview') else 'No picture yet',
        'shot_cls': 'has' if p.get('preview') else 'none',
        'preview_off': ('<button class="quiet small" type="submit" name="preview_off" value="1">Remove</button>'
                        if p.get('preview') else ''),
        'sites': ''.join(
            '<li><span class="grow">%s</span>'
            '<form method="post" action="%s">%s<input type="hidden" name="remove" value="%s">'
            '<button class="quiet small" type="submit">Remove</button></form></li>'
            % (esc(x), esc(url('/app/p/%s/sites' % p['slug'])), r.hidden_key(), esc(x)) for x in sites)
            or '<li><span class="grow meta">No sites yet, so the tag works nowhere.</span></li>'}
    project_page(r, p, role, 'settings', 'Settings · ' + p['name'], inner,
                 400 if (name_error or slug_error or site_error or preview_error) else 200)


def settings_post(r, p, role):
    # Both come from the Picture card: `preview` carries one, `preview_off`
    # takes it away. Checked first, because everything below reads `name`.
    # Branched on the form's own marker, not on whether `preview` is there:
    # parse_qs drops blank values, so an empty one vanishes from the dict
    # entirely and the request falls through to the address form below, which
    # then complains about a slug nobody typed.
    if r.form.get('section') == 'picture':
        off = bool(r.form.get('preview_off'))
        data, problem = ('', '') if off else clean_preview(r.form.get('preview'))
        # A picture that was refused leaves the one already there alone. Saying
        # "that did not work" and wiping what they had would be two surprises.
        if problem:
            return settings_get(r, p, role, preview_error=problem)
        with STORE.tx(write=True) as c:
            db.set_preview(c, p['id'], data)
            p = db.project(c, p['id'])
        return settings_get(r, p, role, saved='picture')

    if r.form.get('section') == 'pictures':
        with STORE.tx(write=True) as c:
            db.set_pictures(c, p['id'], bool(r.form.get('pictures')))
            p = db.project(c, p['id'])
        return settings_get(r, p, role, saved='pictures')

    if r.form.get('section') == 'delete':
        return project_delete(r, p, role)

    if 'name' in r.form:
        name = accounts.clean_name(r.form.get('name'), accounts.PROJECT_NAME_MAX)
        if not name:
            return settings_get(r, p, role, name_error='Give the project a name.')
        with STORE.tx(write=True) as c:
            db.rename_project(c, p['id'], name)
            p = db.project(c, p['id'])
        return settings_get(r, p, role, saved='name')

    if r.form.get('random'):
        with STORE.tx() as c:
            slug = accounts.random_slug(p['name'])
            while db.slug_taken(c, slug):
                slug = accounts.random_slug(p['name'])
    else:
        typed = r.form.get('slug', '')
        slug, problem = accounts.clean_slug(typed)
        if problem:
            return settings_get(r, p, role, slug_error=problem, typed_slug=typed)
        if slug == p['slug']:
            return settings_get(r, p, role, slug_error='That is already its address.', typed_slug=typed)
        with STORE.tx() as c:
            holder = db.slug_holder(c, slug)
        if holder is not None and holder != p['id']:
            return settings_get(r, p, role, slug_error='%s is taken. Try another, or keep a random part in it.'
                                % slug, typed_slug=typed)

    if not r.form.get('confirm'):
        return address_confirm(r, p, role, slug)
    problem = accounts.change_slug(STORE, p['id'], slug, now_ms())
    if problem:
        return settings_get(r, p, role, slug_error=problem, typed_slug=slug)
    redirect(r, '/app/p/%s/settings?changed=1' % slug)


def project_delete(r, p, role):
    """What goes, then the project's name typed out, then it goes."""
    typed = r.form.get('confirm')
    same = ' '.join((typed or '').split()).casefold() == ' '.join(p['name'].split()).casefold()
    if typed is not None and same:
        with STORE.tx(write=True) as c:
            # Asked again inside the write: they may have handed it over meanwhile.
            if db.role_in(c, p['id'], r.who['id']) == 'owner':
                db.delete_project(c, p['id'])
        return notice(r, 200, '%s is deleted' % p['name'],
                      'Its notes, people and connections are gone. The tag on its sites shows nothing now: '
                      'take it off when you next change them.', ('/app', 'Your projects'))
    with STORE.tx() as c:
        boards = db.project_boards(c, p['id'])
        sites = db.sites_of(c, p['id'])
        others = len(db.members_of(c, p['id'])) - 1
        kinds = list(dict.fromkeys(x['kind'] for x in db.connections_of(c, p['id'])))
    notes = sum(b['notes'] for b in boards)
    names = {'github': 'GitHub', 'jira': 'Jira', 'trello': 'Trello', 'slack': 'Slack', 'email': 'email'}
    gone = ['<li>%s.</li>' % ('Every note in it, with drawings and pictures: ' + plural(notes, 'note') if notes
                              else 'Its notes. There are none yet')]
    if others:
        gone.append('<li>Access for %s.</li>' % plural(others, 'other person', 'other people'))
    if kinds:
        gone.append('<li>The saved connection to %s.</li>' % ' and '.join(names.get(k, k) for k in kinds))
    if sites:
        gone.append('<li>Notefix on %s: the tag there stops showing anything.</li>' % ', '.join(
            '<strong>%s</strong>' % esc(urllib.parse.urlsplit(x).netloc or x) for x in sites))
    inner = """
  <h2 style="margin-top:0">Delete %(name)s?</h2>
  <p>This cannot be undone.%(instead)s</p>
  <h2>Deleted</h2>
  <ul class="plain said">%(gone)s</ul>
  <h2>Not deleted</h2>
  <ul class="plain said">
    <li>Issues already made in GitHub, Jira or Trello, and messages already sent to Slack or by email.</li>
    <li>Copies of the notes in the browsers of people who opened the site, until they clear that site's data.</li>
  </ul>
  <form method="post" action="%(action)s" class="card confirm">%(key)s
    <input type="hidden" name="section" value="delete">
    <label for="confirm">To delete it, type its name: <strong>%(name)s</strong></label>
    <input id="confirm" type="text" name="confirm" value="%(typed)s" autocomplete="off" spellcheck="false"
           required>%(error)s
    <div class="row go"><button class="danger" type="submit">Delete the project</button>
      <a class="button quiet" href="%(action)s">Keep it</a></div>
  </form>""" % {'name': esc(p['name']), 'gone': ''.join(gone), 'typed': esc(typed or ''),
                'instead': (' If the team still needs it, <a href="%s">make somebody else the owner</a> instead.'
                            % esc(url('/app/p/%s/people' % p['slug']))) if others else '',
                'error': '<p class="error">Type the name exactly as shown.</p>' if typed is not None else '',
                'action': esc(url('/app/p/%s/settings' % p['slug'])), 'key': r.hidden_key()}
    project_page(r, p, role, 'settings', 'Delete the project · ' + p['name'], inner,
                 400 if typed is not None else 200)


def address_confirm(r, p, role, slug):
    """What changing the address does, with the new tag, before it does it."""
    with STORE.tx() as c:
        sites = db.sites_of(c, p['id'])
    where = ', '.join('<strong>%s</strong>' % esc(urllib.parse.urlsplit(x).netloc or x) for x in sites)
    guessable = ''
    if not re.search(r'\d', slug):
        # Words only: somebody trying names could land on it. Theirs to choose.
        guessable = ('<p class="note"><strong>%s is easy to guess.</strong> On a public site that is fine. For one '
                     'that is not, such as staging behind a login, keep a random part in the address, or turn '
                     'guests off on the People tab.</p>' % esc(slug))
    inner = """
  <h2 style="margin-top:0">Change the address to <code>%(slug)s</code>?</h2>
  <p>Your tag uses the address, so the tag changes too:</p>
  <pre>%(tag)s</pre>

  %(guessable)s
  <h2>What happens</h2>
  <ul class="plain said">
    <li>The tag already on %(where)s stops working at once. Notes stop showing there until you paste the new one.</li>
    <li>Once it is there, everything carries on: notes, people, sites and connections stay as they are, and
    people signed in on your site, and guests, stay who they were.</li>
    <li>Old links to the dashboard, in tickets and emails, still find the project.</li>
    <li><code>%(old)s</code> stays this project's. Nobody else can take it, and you can change back.</li>
  </ul>

  <form method="post" action="%(action)s" class="card confirm">%(key)s
    <input type="hidden" name="slug" value="%(slug)s"><input type="hidden" name="confirm" value="1">
    <div class="row"><button type="submit">Change the address</button>
      <a class="button quiet" href="%(back)s">Cancel</a></div>
  </form>""" % {'slug': esc(slug), 'tag': esc(tag_for(slug)), 'old': esc(p['slug']), 'guessable': guessable,
                'where': where or 'your sites', 'action': esc(url('/app/p/%s/settings' % p['slug'])),
                'key': r.hidden_key(), 'back': esc(url('/app/p/%s/settings' % p['slug']))}
    project_page(r, p, role, 'settings', 'Change the address · ' + p['name'], inner)


INVITE_TEXT = """%(who)s invited you to %(project)s on Notefix.

Notefix is how your team leaves notes on the website itself, pinned to the
thing they are about. Join to see them:

%(link)s

The link works for 14 days. If you were not expecting this, ignore it.
"""

def invite_html(who, project, link):
    return mail.letter(
        '%s invited you to %s' % (who, project),
        '<p style="margin:0">Notefix is how a team leaves notes on the website itself, pinned to the thing '
        'they are about. Join to see them, and to leave your own.</p>',
        ('Join %s' % project, link),
        'The link works for 14 days. If you were not expecting this, ignore it.',
        preheader='See the notes on %s, and leave your own.' % project, legal=LEGAL,
        mark_url=mark_url())


# ---- connections ---------------------------------------------------------------------------------
#
# Set up the way plan section 8 says: pick a tool, then four steps, one screen
# each (the key, checked on the spot; where, picked from what the tool lists;
# options, with the likely answer chosen; a real test ticket), then a screen
# that says what happens now. Nothing is saved until Finish: each step carries
# the settings so far in the form, sealed with the vault key, so a half-done
# setup costs the database nothing and a page reload loses nothing.

DRAFT_TTL_MS = 60 * 60 * 1000
STEPS = [('key', 'Connect'), ('where', 'Where'), ('options', 'Options'), ('test', 'Try it')]

GUIDE = {
    'github': """
  <h2>Make a key for Notefix</h2>
  <p><a class="button quiet small" href="https://github.com/settings/personal-access-tokens/new"
     target="_blank" rel="noopener">Open GitHub ↗</a> It opens the page for a new fine-grained token. Then:</p>
  <ul class="how">
    <li><strong>Repository access</strong>: Only select repositories, and pick yours</li>
    <li><strong>Permissions</strong>: Issues, Read and write</li>
    <li><strong>Generate token</strong>, and copy it</li>
  </ul>
  <label for="token">Paste it</label>
  <input id="token" type="password" name="token" autocomplete="off" placeholder="github_pat_…" required autofocus>""",
    'jira': """
  <h2>Make a key for Notefix</h2>
  <label for="site">Your Jira address</label>
  <input id="site" type="text" name="site" value="%(site)s" placeholder="acme.atlassian.net" autocomplete="off" required autofocus>
  <label for="email" style="margin-top:1rem">The email you sign in to Jira with</label>
  <input id="email" type="email" name="email" value="%(email)s" autocomplete="off" required>
  <p style="margin-top:1rem"><a class="button quiet small" href="https://id.atlassian.com/manage-profile/security/api-tokens"
     target="_blank" rel="noopener">Open Atlassian ↗</a> Create API token (the plain kind), name it
     Notefix, and copy it.</p>
  <label for="token">Paste it</label>
  <input id="token" type="password" name="token" autocomplete="off" required>""",
}


def trello_guide(key):
    if key:
        link = ('https://trello.com/1/authorize?expiration=never&name=Notefix&scope=read,write'
                '&response_type=token&key=' + urllib.parse.quote(key))
        return """
  <h2>Let Notefix make cards</h2>
  <input type="hidden" name="key" value="%(key)s">
  <p><a class="button quiet small" href="%(link)s" target="_blank" rel="noopener">Open Trello ↗</a>
  Press Allow, and Trello shows a token. Copy it.</p>
  <label for="token">Paste it</label>
  <input id="token" type="password" name="token" autocomplete="off" required autofocus>""" % {
            'key': esc(key), 'link': esc(link)}
    return """
  <h2>Make a key for Notefix</h2>
  <p><a class="button quiet small" href="https://trello.com/power-ups/admin" target="_blank" rel="noopener">Open
  Trello ↗</a> Make a Power-Up called Notefix (any workspace), open its API key page, and copy the key.</p>
  <label for="key">Paste the API key</label>
  <input id="key" type="text" name="key" autocomplete="off" required autofocus>
  <p class="meta" style="margin-top:.5rem">Next, Trello asks you to allow it, and gives a token.</p>"""


def seal_draft(p, kind, settings, said=''):
    return vault.seal(VAULT_KEY, {'p': p['id'], 'k': kind, 'x': now_ms() + DRAFT_TTL_MS,
                                  's': settings, 'said': said})


def open_draft(r, p, kind):
    try:
        d = vault.unseal(VAULT_KEY, r.form.get('draft', ''))
    except (vault.Unreadable, ValueError):
        return None
    if d.get('p') != p['id'] or d.get('k') != kind or d.get('x', 0) < now_ms():
        return None
    return d


def steps_bar(at):
    names = [k for k, _ in STEPS]
    return '<ol class="progress">%s</ol>' % ''.join(
        '<li class="%s">%s</li>' % ('on' if k == at else ('done' if names.index(k) < names.index(at) else ''),
                                    esc(label)) for k, label in STEPS)


def setup_page(r, p, kind, at, inner, error='', code=200):
    info = connections.TRACKERS[kind]
    body = """
  <p class="crumb"><a href="%(projects)s">Projects</a> / <a href="%(project)s">%(pname)s</a> /
  <a href="%(conns)s">Connections</a></p>
  <h1>Connect %(name)s</h1>
  %(bar)s
  %(error)s
  <div class="card">%(inner)s</div>
  """ % {'projects': esc(url('/app')), 'project': esc(url('/app/p/' + p['slug'])), 'pname': esc(p['name']),
         'conns': esc(url('/app/p/%s/connections' % p['slug'])), 'name': esc(info['name']),
         'bar': steps_bar(at), 'error': '<p class="error card-error">%s</p>' % esc(error) if error else '',
         'inner': inner}
    send(r, code, page('Connect %s · %s' % (info['name'], p['name']), body, who=r.who, narrow='mid'))


def setup_form(r, p, kind, step, fields, draft='', button='Continue', extra=''):
    return """
  <form method="post" action="%(action)s">%(key)s
    <input type="hidden" name="step" value="%(step)s">
    <input type="hidden" name="draft" value="%(draft)s">
    %(fields)s
    <div class="row go"><button type="submit">%(button)s</button>%(extra)s</div>
  </form>""" % {'action': esc(url('/app/p/%s/connections/%s' % (p['slug'], kind))), 'key': r.hidden_key(),
                'step': step, 'draft': esc(draft), 'fields': fields, 'button': esc(button), 'extra': extra}


def connections_get(r, p, role, said=''):
    owner = role == 'owner'
    with STORE.tx() as c:
        rows = {x['kind']: x for x in db.connections_of(c, p['id'])}
    items = []
    for kind, info in connections.TRACKERS.items():
        conn = rows.get(kind)
        live = conn and conn['state'] in ('on', 'paused')
        base_action = esc(url('/app/p/%s/connections/%s' % (p['slug'], kind)))
        if not live:
            state = '<span class="meta">%s</span>' % esc(info['line'])
            buttons = ('<a class="button quiet small" href="%s">Connect</a>' % base_action) if owner else ''
        else:
            where = esc(conn['target'] or '')
            if conn['url']:
                where = '<a href="%s" target="_blank" rel="noopener">%s ↗</a>' % (esc(conn['url']), where)
            if conn['state'] == 'paused':
                state = ('<span class="pill paused">Paused</span> %s <span class="meta">· by %s, %s</span>'
                         % (where, esc(conn['paused_by'] or 'someone'), ago(conn['paused_at'])))
            elif conn['ok']:
                state = ('<span class="pill ok">Working</span> %s <span class="meta">· checked %s</span>'
                         % (where, ago(conn['checked']) if conn['checked'] else 'soon'))
            else:
                state = ('<span class="pill bad">Not working</span> %s<br><span class="problem">%s</span>'
                         % (where, esc(conn['error'] or 'Something went wrong.')))
            buttons = ''
            if owner:
                def form(step, label, cls='quiet small'):
                    return ('<form method="post" action="%s">%s<input type="hidden" name="step" value="%s">'
                            '<button class="%s" type="submit">%s</button></form>'
                            % (base_action, r.hidden_key(), step, cls, esc(label)))
                buttons = (form('resume' if conn['state'] == 'paused' else 'pause',
                                'Resume' if conn['state'] == 'paused' else 'Pause') +
                           '<a class="button quiet small" href="%s">%s</a>'
                           % (base_action, 'Reconnect' if not conn['ok'] else 'Change') +
                           form('disconnect', 'Disconnect'))
        items.append('<li><span class="grow"><strong>%s</strong><br>%s</span><span class="acts">%s</span></li>'
                     % (esc(info['name']), state, buttons))
    inner = """
  %(said)s
  <h2>Issues go to</h2>
  <div class="card"><ul class="plain conns">%(items)s</ul>
    <p class="hint" style="margin:.9rem 0 0">Connect more than one and each note asks where to
    go.%(members)s</p>
    <p class="hint" style="margin:.35rem 0 0">This page is where the work goes. Slack and email are
    how people hear about it, and they are together under <a href="%(notify)s">Notifications</a>.</p>
  </div>
  """ % {'said': '<p class="ok">%s</p>' % esc(said) if said else '', 'items': ''.join(items),
         'members': '' if owner else ' Only the owner changes connections.',
         'notify': esc(url('/app/p/%s/notifications' % p['slug'])),
         }
    project_page(r, p, role, 'connections', 'Connections · ' + p['name'], inner)


def setup_get(r, p, role, kind):
    if kind not in connections.TRACKERS:
        return not_found(r, 'Notefix does not connect to that', 'It connects to GitHub, Jira, Trello and Slack.',
                         ('/app/p/%s/connections' % p['slug'], 'Back to connections'))
    if role != 'owner':
        return notice(r, 403, 'Only the owner can do that',
                      'Ask whoever owns %s to connect it.' % p['name'], ('/app/p/%s/connections' % p['slug'], 'Back'))
    key_step(r, p, kind)


def key_step(r, p, kind, error='', typed=None, code=200):
    typed = typed or {}
    if kind == 'trello':
        fields = trello_guide(connections.TRELLO_KEY or typed.get('key', ''))
    elif kind == 'jira':
        fields = GUIDE['jira'] % {'site': esc(typed.get('site', '')), 'email': esc(typed.get('email', r.who['email']))}
    else:
        fields = GUIDE[kind]
    fields += '<p class="meta" style="margin-top:.8rem">%s</p>' % esc(
        'Kept encrypted on this server and never shown again. Notefix only uses it to open, read and '
        'close the tickets your notes become.')
    form = setup_form(r, p, kind, 'key', fields)
    if oauth.enabled(kind) and not typed.get('paste'):
        name = connections.TRACKERS[kind]['short']
        form = """
  <h2>%(title)s</h2>
  <p><a class="button" href="%(start)s">Continue with %(name)s</a></p>
  <p class="meta">%(said)s</p>
  <details style="margin-top:1.4rem"><summary class="meta">Use a key instead</summary>
  <div style="margin-top:1rem">%(form)s</div></details>""" % {
            'title': ONE_CLICK[kind][0], 'start': esc(url('/app/p/%s/connections/%s/start' % (p['slug'], kind))),
            'name': esc(name), 'said': esc(ONE_CLICK[kind][1]), 'form': form}
    setup_page(r, p, kind, 'key', form, error, code)


ONE_CLICK = {
    'github': ('Let Notefix open issues', 'GitHub asks which repositories Notefix may use. Pick only the ones '
               'you want notes to go to; you can change this later on GitHub.'),
    'jira': ('Let Notefix open issues', 'Atlassian asks you to allow Notefix to read and create issues, then you '
             'pick the project.'),
    'trello': ('Let Notefix make cards', 'Trello asks you to allow Notefix, then brings you back here to pick the '
               'board.'),
}


def oauth_start(r, p, role, kind):
    """Off to the tool's own page, carrying a state made for this session."""
    back = '/app/p/%s/%s' % (p['slug'], 'notifications' if kind == 'slack' else 'connections')
    if role != 'owner':
        return notice(r, 403, 'Only the owner can do that', 'Ask whoever owns %s to connect it.' % p['name'],
                      (back, 'Back'))
    public = connections.PUBLIC() if connections.PUBLIC else ''
    if not oauth.enabled(kind) or kind not in ('github', 'jira', 'trello', 'slack') or not public:
        return redirect(r, back)
    state = oauth.make_state(VAULT_KEY, p['id'], kind, r.session)
    there = {'github': oauth.github_authorize, 'jira': oauth.jira_authorize, 'trello': oauth.trello_authorize,
             'slack': oauth.slack_authorize}[kind](public, state)
    send(r, 303, '', location=there)


@route('GET', 'oauth', signed_in=False)
def oauth_back(r, rest):
    """Back from the tool's page, or from signing in with Google."""
    kind = rest[0] if len(rest) == 1 else ''
    if kind == 'google' or (kind == 'github' and oauth.is_signin_state(VAULT_KEY, r.query.get('state', ''))):
        return signin_back(r, kind)
    if not r.who:
        return redirect(r, '/app/signin')
    if kind not in ('github', 'jira', 'trello', 'slack'):
        return not_found(r)
    pid = oauth.read_state(VAULT_KEY, r.query.get('state', ''), kind, r.session)
    with STORE.tx() as c:
        p = db.project(c, pid) if pid else None
        role = p and db.role_in(c, p['id'], r.who['id'])
    if not p or role != 'owner':
        return notice(r, 400, 'That did not come back right',
                      'The connection was started from another browser, or too long ago. Start it again from '
                      'the project\'s Connections.', ('/app', 'Your projects'))
    public = connections.PUBLIC() if connections.PUBLIC else ''
    if r.query.get('error'):
        if kind == 'slack':
            return slack_get(r, p, role, 'Slack was not allowed, so nothing was connected.', code=400)
        return key_step(r, p, kind, '%s was not allowed, so nothing was connected. You can try again, or use a key.'
                        % connections.TRACKERS[kind]['short'], code=400)
    try:
        if kind == 'trello':
            return trello_return(r, p)
        code = r.query.get('code', '')
        if kind == 'github':
            if not code:
                # Installed without being asked who is installing: ask now, which
                # GitHub answers straight away for somebody who already allowed it.
                return send(r, 303, '', location=oauth.github_authorize(
                    public, oauth.make_state(VAULT_KEY, p['id'], kind, r.session)))
            user_token, login, installs = oauth.github_user(code, public)
            if not installs:
                body = """
  <h2>Install Notefix on GitHub</h2>
  <p>You are signed in to GitHub as <strong>%(login)s</strong>. Next, install the Notefix app on the
  repositories notes should go to. GitHub brings you back here.</p>
  <p><a class="button" href="%(install)s">Install on GitHub</a></p>""" % {
                    'login': esc(login), 'install': esc(oauth.github_install(
                        oauth.make_state(VAULT_KEY, p['id'], kind, r.session)))}
                return setup_page(r, p, kind, 'key', body)
            return where_step(r, p, kind, {'s': {'_GITHUB_USER': user_token, '_GITHUB_INSTALLS': installs},
                                           'said': 'Signed in to GitHub as %s' % login}, oauth_ok=True)
        if kind == 'jira':
            tokens, sites = oauth.jira_signed_in(code, public)
            settings = dict(tokens, _JIRA_SITES=sites)
            if len(sites) == 1:
                settings = connections.place_setting('jira', 'site:' + sites[0][0], settings)
            return where_step(r, p, kind, {'s': settings, 'said': 'Signed in to Atlassian'}, oauth_ok=True)
        hook, channel, team = oauth.slack_webhook(code, public)
        return slack_finish(r, p, hook, channel or 'a channel')
    except (oauth.Failed, connections.SetupError) as e:
        if kind == 'slack':
            return slack_get(r, p, role, str(e), code=400)
        return key_step(r, p, kind, str(e), code=400)


def trello_return(r, p):
    """Trello puts the token after # in the address, which only the browser
    sees: app.js moves it into this form and sends it on, to step one."""
    body = """
  <form id="trello-return" method="post" action="%(action)s">%(key)s
    <input type="hidden" name="step" value="key">
    <input type="hidden" name="token" value="">
    <p class="meta">Carrying on from Trello…</p>
    <noscript><p class="error">This step needs JavaScript. Use a key instead.</p></noscript>
  </form>
  <p class="error" id="trello-missing" hidden>Trello did not hand over a token. Try again, or use a key.</p>""" % {
        'action': esc(url('/app/p/%s/connections/trello' % p['slug'])), 'key': r.hidden_key()}
    setup_page(r, p, 'trello', 'key', body)


def where_step(r, p, kind, d, error='', code=200, oauth_ok=False):
    try:
        choices, note = connections.places(kind, d['s'])
    except connections.SetupError as e:
        return key_step(r, p, kind, str(e), code=400)
    noun = {'github': 'repository', 'jira': 'project', 'trello': 'board'}[kind]
    if kind == 'jira' and d['s'].get('_JIRA_SITES') and not d['s'].get('JIRA_CLOUD_ID'):
        noun = 'Jira site'
    said = '<p class="ok">✓ %s</p>' % esc(d.get('said') or 'The key works')
    if not choices:
        help_ = {'github': 'On GitHub, give the Notefix app access to the repository (Settings, Applications), '
                           'then start again.' if d['s'].get('_GITHUB_USER') else
                           'On GitHub, edit the token and give it access to the repository, then paste it again.',
                 'jira': 'Ask a Jira admin to give that account access to the project.',
                 'trello': 'Add that Trello account to the board first.'}[kind]
        inner = said + '<h2>This key cannot see any %s</h2><p>%s</p>' % (noun, esc(help_))
        inner += setup_form(r, p, kind, 'back', '', '', 'Paste another key')
        return setup_page(r, p, kind, 'where', inner, error, code)
    chosen = {'github': 'GITHUB_REPO', 'jira': 'JIRA_PROJECT', 'trello': 'TRELLO_BOARD'}[kind]
    options_html = ''.join('<option value="%s"%s>%s</option>' % (esc(v), ' selected' if d['s'].get(chosen) == v else '', esc(l))
                           for v, l in choices)
    fields = """%(said)s
  <h2>Where should %(what)s go?</h2>
  <label for="place">The %(noun)s</label>
  <select id="place" name="place" autofocus>%(options)s</select>
  %(note)s""" % {'said': said, 'what': 'issues' if kind != 'trello' else 'cards', 'noun': noun,
                 'options': options_html, 'note': '<p class="note">%s</p>' % esc(note) if note else ''}
    setup_page(r, p, kind, 'where', setup_form(r, p, kind, 'where', fields, seal_draft(p, kind, d['s'], d.get('said'))),
               error, code)


def options_step(r, p, kind, d, error='', code=200):
    try:
        o = connections.options(kind, d['s'])
    except connections.SetupError as e:
        return where_step(r, p, kind, d, str(e), 400)
    if kind == 'github':
        fields = """
  <h2>Options</h2>
  <label for="labels">Label new issues <span class="meta">(optional)</span></label>
  <input id="labels" type="text" name="labels" value="%s" placeholder="notefix, design review" autocomplete="off">
  <p class="meta" style="margin-top:.4rem">Comma between labels. Labels GitHub does not have yet are made.</p>""" % esc(o['labels'])
    elif kind == 'jira':
        types = ''.join('<option%s>%s</option>' % (' selected' if t == o['type'] else '', esc(t)) for t in o['types'])
        sprint = ('<label class="check"><input type="checkbox" name="sprint" value="1"%s> Put new issues in the '
                  'current sprint, so they show on the board</label>' % (' checked' if o['sprint'] else '')) \
            if o['scrum'] else ''
        fields = """
  <h2>Options</h2>
  <label for="type">New issues are a</label>
  <select id="type" name="type">%s</select>
  %s
  <p class="meta" style="margin-top:.6rem">Every issue is also labelled notefix.</p>""" % (types, sprint)
    else:
        lists = ''.join('<option%s>%s</option>' % (' selected' if n == o['list'] else '', esc(n)) for n in o['lists'])
        done = ''.join('<label class="check"><input type="checkbox" name="done_lists" value="%s"%s> %s</label>'
                       % (esc(n), ' checked' if n in o['done'] else '', esc(n)) for n in o['lists'])
        fields = """
  <h2>Options</h2>
  <label for="list">New cards go in</label>
  <select id="list" name="list">%s</select>
  <p style="margin:1.2rem 0 .3rem"><strong>Lists that mean done</strong></p>
  <p class="meta" style="margin:0 0 .4rem">A card moved into one of these closes its note.</p>
  %s""" % (lists, done)
    setup_page(r, p, kind, 'options',
               setup_form(r, p, kind, 'options', fields, seal_draft(p, kind, d['s'], d.get('said'))), error, code)


def test_step(r, p, kind, d, result=None, error='', code=200):
    draft = seal_draft(p, kind, d['s'], d.get('said'))
    if result:
        ticket, status, target = result
        link = safe_link(ticket.get('url'))
        inner = """
  <h2>Try it</h2>
  <ul class="checks">
    <li>✓ Filed as %(ref)s</li>
    <li>✓ Notefix can read it back: %(status)s</li>
  </ul>
  <p class="meta">It is a real %(thing)s in %(target)s. Close or delete it whenever you like.</p>
  """ % {'ref': ('<a href="%s" target="_blank" rel="noopener">%s ↗</a>' % (esc(link), esc(ticket.get('ref'))))
                if link else esc(ticket.get('ref')),
         'status': esc(status), 'thing': 'card' if kind == 'trello' else 'issue', 'target': esc(target)}
        inner += setup_form(r, p, kind, 'finish', '', draft, 'Finish')
    else:
        inner = """
  <h2>Try it</h2>
  <p>Send one test note, and see it arrive as a real %(thing)s. It checks everything a real note
  will need.</p>""" % {'thing': 'card' if kind == 'trello' else 'issue'}
        inner += setup_form(r, p, kind, 'test', '', draft, 'Send a test note',
                            extra='<button class="quiet" type="submit" name="skip" value="1">Skip, and finish</button>')
    setup_page(r, p, kind, 'test', inner, error, code)


def safe_link(u):
    return u if isinstance(u, str) and re.match(r'^https://[^\s"<>]+$', u) else ''


def setup_post(r, p, kind):
    if kind not in connections.TRACKERS:
        return not_found(r, 'Notefix does not connect to that', 'It connects to GitHub, Jira, Trello and Slack.',
                         ('/app/p/%s/connections' % p['slug'], 'Back to connections'))
    step = r.form.get('step')
    here = '/app/p/%s/connections' % p['slug']
    info = connections.TRACKERS[kind]

    if step in ('pause', 'resume'):
        with STORE.tx(write=True) as c:
            if db.connection(c, p['id'], kind):
                db.set_connection_state(c, p['id'], kind, 'paused' if step == 'pause' else 'on',
                                        r.who['name'] or r.who['email'], now_ms())
        return redirect(r, here)
    if step == 'disconnect':
        with STORE.tx() as c:
            filed = 0
            for bid, _ in db.board_names(c, p['id']):
                for n in db.notes(c, bid):
                    iss = n.get('issue') if isinstance(n.get('issue'), dict) else {}
                    if iss.get('tracker') == kind and iss.get('state') == 'filed' and n.get('status') == 'open':
                        filed += 1
        body = """
  <p class="crumb"><a href="%(conns)s">Connections</a></p>
  <h1>Disconnect %(name)s?</h1>
  <p class="lead">Create issue stops sending notes there, and the key is deleted from Notefix.%(filed)s</p>
  <form method="post" action="%(action)s">%(key)s<input type="hidden" name="step" value="disconnect-yes">
    <div class="row go"><button class="danger" type="submit">Disconnect</button>
    <a class="button quiet" href="%(conns)s">Keep it</a></div>
  </form>""" % {'conns': esc(url(here)), 'name': esc(info['name']), 'key': r.hidden_key(),
                'action': esc(url(here + '/' + kind)),
                'filed': (' %d open notes have tickets there; they keep their links, but will no longer '
                          'close by themselves when the ticket closes.' % filed) if filed else ''}
        return send(r, 200, page('Disconnect ' + info['name'], body, who=r.who, narrow=True))
    if step == 'disconnect-yes':
        with STORE.tx(write=True) as c:
            db.delete_connection(c, p['id'], kind)
        return connections_get(r, p, 'owner', '%s is disconnected.' % info['name'])

    if step == 'key':
        try:
            settings, said = connections.check_key(kind, r.form)
        except connections.SetupError as e:
            typed = {k: r.form.get(k, '') for k in ('site', 'email', 'key')}
            typed['paste'] = '1'
            if kind == 'trello' and r.form.get('key') and not r.form.get('token') and not connections.TRELLO_KEY:
                return key_step(r, p, kind, '', typed)    # the key is in; now the token
            return key_step(r, p, kind, str(e), typed, 400)
        return where_step(r, p, kind, {'s': settings, 'said': said})

    if step == 'back':
        return key_step(r, p, kind, typed={'paste': '1'})

    d = open_draft(r, p, kind)
    if d is None:
        return key_step(r, p, kind, 'That took a while, so the setup started again. Nothing was saved.', code=400)
    if kind == 'jira' and d['s'].get('JIRA_REFRESH'):
        # Signed in to Atlassian for an hour at a time; a slow setup carries on.
        try:
            d['s'], _ = oauth.jira_fresh(d['s'])
        except oauth.Failed as e:
            return key_step(r, p, kind, str(e), code=400)

    if step == 'where':
        place = (r.form.get('place') or '').strip()
        if not place:
            return where_step(r, p, kind, d, 'Pick one.', 400)
        try:
            d['s'] = connections.place_setting(kind, place, d['s'])
        except connections.SetupError as e:
            return where_step(r, p, kind, d, str(e), 400)
        if kind == 'jira' and place.startswith('site:'):
            return where_step(r, p, kind, d)
        return options_step(r, p, kind, d)

    if step == 'options':
        form = dict(r.form)
        form['done_lists'] = getattr(r.h, 'form_lists', {}).get('done_lists', [])
        try:
            d['s'] = connections.apply_options(kind, d['s'], form)
        except connections.SetupError as e:
            return options_step(r, p, kind, d, str(e), 400)
        return test_step(r, p, kind, d)

    if step == 'test' and not r.form.get('skip'):
        with STORE.tx() as c:
            link = connections.link_template(c, p['id']).replace('{screen}', '/').replace('{id}', 'test')
        try:
            ticket, status, target, _ = connections.send_test(kind, d['s'], link)
        except connections.SetupError as e:
            return test_step(r, p, kind, d, error='The test did not work: %s' % e, code=400)
        return test_step(r, p, kind, d, (ticket, status, target))

    if step in ('test', 'finish'):
        try:
            a = connections.configured(kind, d['s'])
        except connections.SetupError as e:
            return test_step(r, p, kind, d, error=str(e), code=400)
        with STORE.tx(write=True) as c:
            db.save_connection(c, p['id'], kind, 'issues', 'on', vault.seal(VAULT_KEY, connections.kept(d['s'])), now_ms(),
                               getattr(a, 'target', '') or '', safe_link(getattr(a, 'url', '')))
        return done_page(r, p, kind, getattr(a, 'target', ''))
    redirect(r, here)


def done_page(r, p, kind, target):
    info = connections.TRACKERS[kind]
    thing = 'a card on' if kind == 'trello' else 'an issue in'
    closed = 'moved to a list that means done' if kind == 'trello' else 'closed'
    body = """
  <p class="crumb"><a href="%(project)s">%(pname)s</a></p>
  <h1>%(name)s is connected</h1>
  <p class="lead">When someone on the team presses <strong>Create issue</strong> on a note, it becomes
  %(thing)s <strong>%(target)s</strong> within a few seconds, with the note's words, where it was left,
  and a link back to it. When that is %(closed)s, the note turns done on the page, for everyone.</p>
  <div class="row go"><a class="button" href="%(project)s">Back to %(pname)s</a>
  <a class="button quiet" href="%(conns)s">Connections</a></div>
  """ % {'project': esc(url('/app/p/' + p['slug'])), 'pname': esc(p['name']), 'name': esc(info['name']),
         'thing': thing, 'target': esc(target), 'closed': closed,
         'conns': esc(url('/app/p/%s/connections' % p['slug']))}
    send(r, 200, page('%s is connected' % info['name'], body, who=r.who, narrow=True))


# ---- notifications ---------------------------------------------------------------------------------

EVERY_CHOICES = [('batch', 'As they happen', 'a few minutes after something changes, gathered into one email'),
                 ('daily', 'Once a day', 'one summary in the morning'),
                 ('off', 'Off', '')]
ABOUT_CHOICES = [('all', 'Every note'), ('mine', 'Only notes I wrote')]


def notifications_get(r, p, role, said='', error=''):
    owner = role == 'owner'
    with STORE.tx() as c:
        slack = db.connection(c, p['id'], 'slack')
        mine = db.notify_pref(c, p['id'], r.who['id'])
        subscribers = db.email_subscribers(c, p['id'])
    if slack and slack['state'] not in ('on', 'paused'):
        slack = None
    here = url('/app/p/%s/notifications' % p['slug'])

    if not slack:
        slack_html = """
    <p class="meta">A channel hears about new notes, decisions and finished ones, a minute or two after
    they happen, with a link to each.</p>%s""" % (
            ('<a class="button quiet small" href="%s">Connect Slack</a>' % esc(here + '/slack')) if owner else
            '<p class="meta">Not connected. The project\'s owner can connect it.</p>')
    else:
        channel = esc(slack['target'] or 'a channel')
        if slack['state'] == 'paused':
            state = '<span class="pill paused">Paused</span> %s <span class="meta">· by %s, %s</span>' % (
                channel, esc(slack['paused_by'] or 'someone'), ago(slack['paused_at']))
        elif slack['ok']:
            state = '<span class="pill ok">Working</span> %s' % channel
        else:
            state = '<span class="pill bad">Not working</span> %s<br><span class="problem">%s</span>' % (
                channel, esc(slack['error'] or 'Something went wrong.'))
        acts = ''
        if owner:
            def form(step, label):
                return ('<form method="post" action="%s">%s<input type="hidden" name="step" value="%s">'
                        '<button class="quiet small" type="submit">%s</button></form>'
                        % (esc(here + '/slack'), r.hidden_key(), step, esc(label)))
            acts = ('<span class="acts">%s<a class="button quiet small" href="%s">Change</a>%s</span>'
                    % (form('resume' if slack['state'] == 'paused' else 'pause',
                            'Resume' if slack['state'] == 'paused' else 'Pause'),
                       esc(here + '/slack'), form('disconnect', 'Disconnect')))
        slack_html = '<ul class="plain conns"><li><span class="grow">%s</span>%s</li></ul>' % (state, acts)

    every = ''.join(
        '<label class="check"><input type="radio" name="every" value="%s"%s> <span><strong>%s</strong>%s</span></label>'
        % (k, ' checked' if mine['every'] == k else '', esc(label), (' <span class="meta">· %s</span>' % esc(said_)) if said_ else '')
        for k, label, said_ in EVERY_CHOICES)
    about = ''.join('<label class="check"><input type="radio" name="about" value="%s"%s> %s</label>'
                    % (k, ' checked' if mine['about'] == k else '', esc(label)) for k, label in ABOUT_CHOICES)
    who = len(subscribers)
    inner = """
  %(said)s%(error)s
  <h2>Slack</h2>
  <div class="card">%(slack)s</div>

  <h2>Email to you</h2>
  <div class="card">
    <form method="post" action="%(action)s">%(key)s
      <p class="meta" style="margin:0 0 .6rem">To %(email)s. Only you choose this; nobody else can sign
      you up.</p>
      %(every)s
      <p style="margin:1rem 0 .2rem"><strong>About</strong></p>
      %(about)s
      <div class="go"><button type="submit">Save</button></div>
    </form>
  </div>
  <p class="fine">%(count)s</p>
  """ % {'said': '<p class="ok">%s</p>' % esc(said) if said else '', 'error': err_html(error),
         'slack': slack_html, 'action': esc(here), 'key': r.hidden_key(), 'email': esc(r.who['email']),
         'every': every, 'about': about,
         'count': ('Nobody in this project gets email about it yet.' if not who else
                   '%d %s in this project %s email about it.' % (who, 'person' if who == 1 else 'people',
                                                                 'gets' if who == 1 else 'get'))}
    project_page(r, p, role, 'notifications', 'Notifications · ' + p['name'], inner, 400 if error else 200)


def notifications_post(r, p, role):
    every = r.form.get('every')
    about = r.form.get('about') or 'all'
    if every not in dict((k, 1) for k, _, _ in EVERY_CHOICES) or about not in dict(ABOUT_CHOICES):
        return notifications_get(r, p, role, error='Pick how often, and about what.')
    with STORE.tx(write=True) as c:
        db.set_notify_pref(c, p['id'], r.who['id'], every, about, now_ms())
    notifications_get(r, p, role, {'batch': 'Saved. You will get an email a few minutes after notes change.',
                                   'daily': 'Saved. You will get one summary each morning.',
                                   'off': 'Saved. No more email about %s.' % p['name']}[every])


SLACK_GUIDE = """
  <h2>Make a webhook for Notefix</h2>
  <p><a class="button quiet small" href="https://api.slack.com/apps?new_app=1" target="_blank" rel="noopener">Open
  Slack ↗</a> Then:</p>
  <ul class="how">
    <li><strong>Create New App</strong>, From scratch, name it Notefix, pick your workspace</li>
    <li><strong>Incoming Webhooks</strong>: turn it on</li>
    <li><strong>Add New Webhook to Workspace</strong>, pick the channel, Allow</li>
    <li>Copy the webhook URL</li>
  </ul>
  <label for="webhook">Paste it</label>
  <input id="webhook" type="password" name="webhook" autocomplete="off" placeholder="https://hooks.slack.com/services/…" required autofocus>
  <label for="channel" style="margin-top:1rem">Which channel did you pick? <span class="meta">(so this page can say)</span></label>
  <input id="channel" type="text" name="channel" value="%(channel)s" placeholder="#design-review" autocomplete="off">
  <p class="meta" style="margin-top:.8rem">Kept encrypted on this server and never shown again.</p>"""


def slack_get(r, p, role, error='', typed_channel='', code=200):
    if role != 'owner':
        return notice(r, 403, 'Only the owner can do that',
                      'Ask whoever owns %s to connect Slack.' % p['name'], ('/app/p/%s/notifications' % p['slug'], 'Back'))
    body = """
  <p class="crumb"><a href="%(projects)s">Projects</a> / <a href="%(project)s">%(pname)s</a> /
  <a href="%(notify)s">Notifications</a></p>
  <h1>Connect Slack</h1>
  %(error)s
  <div class="card">
  %(one_click)s
  <form method="post" action="%(action)s">%(key)s
    <input type="hidden" name="step" value="test">
    %(guide)s
    <div class="row go"><button type="submit">Send a test message</button></div>
  </form>
  %(one_click_end)s
  </div>
  %(fine)s
  """ % {'fine': '' if oauth.enabled('slack') else
         '<p class="fine">The test message goes to the channel straight away; once it arrives, Slack is connected.</p>','projects': esc(url('/app')), 'project': esc(url('/app/p/' + p['slug'])), 'pname': esc(p['name']),
         'notify': esc(url('/app/p/%s/notifications' % p['slug'])), 'error': err_html(error),
         'action': esc(url('/app/p/%s/notifications/slack' % p['slug'])), 'key': r.hidden_key(),
         'guide': SLACK_GUIDE % {'channel': esc(typed_channel)},
         'one_click': ('<h2>Pick the channel</h2><p><a class="button" href="%s">Add to Slack</a></p>'
                       '<p class="meta">Slack asks which channel Notefix posts to. A test message goes there '
                       'straight away.</p><details style="margin-top:1.4rem"><summary class="meta">Paste a '
                       'webhook instead</summary><div style="margin-top:1rem">'
                       % esc(url('/app/p/%s/notifications/slack/start' % p['slug']))) if oauth.enabled('slack') else '',
         'one_click_end': '</div></details>' if oauth.enabled('slack') else ''}
    send(r, code, page('Connect Slack · ' + p['name'], body, who=r.who, narrow=True))


def slack_post(r, p):
    step = r.form.get('step')
    here = '/app/p/%s/notifications' % p['slug']
    if step in ('pause', 'resume'):
        with STORE.tx(write=True) as c:
            if db.connection(c, p['id'], 'slack'):
                db.set_connection_state(c, p['id'], 'slack', 'paused' if step == 'pause' else 'on',
                                        r.who['name'] or r.who['email'], now_ms())
        return redirect(r, here)
    if step == 'disconnect':
        with STORE.tx(write=True) as c:
            db.delete_connection(c, p['id'], 'slack')
        return notifications_get(r, p, 'owner', 'Slack is disconnected, and its webhook deleted.')
    channel = accounts.clean_name(r.form.get('channel'), 80)
    if channel and not channel.startswith('#'):
        channel = '#' + channel
    try:
        hook = connections.slack_webhook(r.form.get('webhook'))
    except connections.SetupError as e:
        return slack_get(r, p, 'owner', str(e), channel, 400)
    slack_finish(r, p, hook, channel)


def slack_finish(r, p, hook, channel):
    """A test message, and once it went, Slack is connected."""
    here = '/app/p/%s/notifications' % p['slug']
    try:
        connections.slack_webhook(hook)
        connections.send_slack_test(hook, p['name'])
    except connections.SetupError as e:
        return slack_get(r, p, 'owner', str(e), channel, 400)
    with STORE.tx(write=True) as c:
        db.save_connection(c, p['id'], 'slack', 'messages', 'on',
                           vault.seal(VAULT_KEY, {'NOTIFY_SLACK_WEBHOOK': hook}), now_ms(),
                           channel or 'a channel', '')
    body = """
  <p class="crumb"><a href="%(project)s">%(pname)s</a></p>
  <h1>Slack is connected</h1>
  <p class="lead">A test message went to %(channel)s just now. From here on, new notes, decisions and
  finished ones on %(pname)s show up there a minute or two after they happen, gathered into one
  message, each with a link back to the note.</p>
  <div class="row go"><a class="button" href="%(project)s">Back to %(pname)s</a>
  <a class="button quiet" href="%(notify)s">Notifications</a></div>
  """ % {'project': esc(url('/app/p/' + p['slug'])), 'pname': esc(p['name']),
         'channel': esc(channel or 'the channel'), 'notify': esc(url(here))}
    send(r, 200, page('Slack is connected', body, who=r.who, narrow=True))


# ---- joining from an invitation -----------------------------------------------------------------

def invite_gone(r, tok):
    """A link that no longer works, answered by what actually happened to it:
    most of the time the person is already in the project and the invitation
    was taken up on their way in."""
    old = accounts.invite_spent(STORE, tok)
    if not old:
        return notice(r, 404, 'This invitation has expired',
                      'Invitations work once, for 14 days. Ask whoever invited you to send another.')
    mine = None
    if r.who:
        with STORE.tx() as c:
            mine = db.role_in(c, old['project_id'], r.who['id'])
    if mine:
        return redirect(r, '/app/p/' + old['slug'])
    if old['used']:
        return notice(r, 200, 'This invitation has been used',
                      'It was taken up by %s. Sign in as that address and %s is in your projects.'
                      % (old['email'], old['project']), ('/app/signin', 'Sign in'))
    return notice(r, 404, 'This invitation has expired',
                  'Invitations work once, for 14 days. Ask whoever owns %s to send another.' % old['project'],
                  ('/app', 'Your projects') if r.who else None)


@route('GET', 'invite', signed_in=False)
def invite_get(r, rest):
    tok = r.query.get('t', '')
    inv = accounts.invite_for(STORE, tok, now_ms())
    if not inv:
        return invite_gone(r, tok)
    action = esc(url('/app/invite'))
    hidden = '<input type="hidden" name="t" value="%s">' % esc(tok)
    if r.who:
        with STORE.tx() as c:
            member = db.role_in(c, inv['project_id'], r.who['id'])
        if member:
            return redirect(r, '/app/p/' + inv['slug'])
        same = r.who['email'] == inv['email']
        other = '' if same else """
  <p class="note">The invitation was sent to <strong>%(to)s</strong>, and you are signed in as
  <strong>%(me)s</strong>.</p>
  <form method="post" action="%(action)s">%(hidden)s%(key)s<input type="hidden" name="as" value="invited">
    <p class="fine">Or <button class="quiet small" type="submit">join as %(to)s instead</button></p>
  </form>""" % {'to': esc(inv['email']), 'me': esc(r.who['email']), 'action': action, 'hidden': hidden,
                'key': r.hidden_key()}
        body = """
  <h1>Join %(project)s</h1>
  <p class="lead">%(by)s invited you to this project on Notefix.</p>
  <form method="post" action="%(action)s">%(hidden)s%(key)s
    <button type="submit" autofocus>Join as %(me)s</button>
  </form>%(other)s""" % {'project': esc(inv['project']), 'by': esc(inv['by'] or 'Somebody'),
                         'action': action, 'hidden': hidden, 'key': r.hidden_key(),
                         'me': esc(r.who['name'] or r.who['email']), 'other': other}
        return send(r, 200, page('Join ' + inv['project'], body, who=r.who, narrow=True))
    if accounts.has_account(STORE, inv['email']):
        return invite_sign_in_first(r, inv)
    body = """
  <h1>Join %(project)s</h1>
  <p class="lead">%(by)s invited <strong>%(to)s</strong> to this project on Notefix. Notefix is
  how your team leaves notes on the website itself.</p>
  <form method="post" action="%(action)s">%(hidden)s
    <button type="submit" autofocus>Join %(project)s</button>
  </form>
  <p class="fine">No password: this link is how you sign in, and next time we email you another.</p>
  """ % {'project': esc(inv['project']), 'by': esc(inv['by'] or 'Somebody'), 'to': esc(inv['email']),
         'action': action, 'hidden': hidden}
    send(r, 200, page('Join ' + inv['project'], body, narrow=True))


def invite_sign_in_first(r, inv):
    """An invitation for an address that already has an account. Signing in
    takes up every invitation waiting for that address, so this is one step,
    not a detour."""
    if r.session:
        accounts.sign_out(STORE, r.session)
        r.set_cookie = ''
    body = """
  <h1>Join %(project)s</h1>
  <p class="lead">%(by)s invited <strong>%(to)s</strong> to this project, and that address already
  has a Notefix account. Sign in with it, and the project is there.</p>
  <p><a class="button" href="%(signin)s">Sign in</a></p>""" % {
        'project': esc(inv['project']), 'by': esc(inv['by'] or 'Somebody'), 'to': esc(inv['email']),
        'signin': esc(url('/app/signin'))}
    send(r, 200, page('Join ' + inv['project'], body, narrow=True))


@route('POST', 'invite', signed_in=False)
def invite_post(r, rest):
    tok = r.form.get('t', '')
    signed = r.who and same_key(r.form.get('k'), r.key())
    if r.who and not signed:
        return redirect(r, '/app/invite?t=' + urllib.parse.quote(tok))
    as_invited = r.form.get('as') == 'invited'
    try:
        got = accounts.accept_invite(STORE, tok, None if (not r.who or as_invited) else r.who,
                                     r.h.headers.get('User-Agent'), now_ms())
    except accounts.SignInFirst:
        return invite_sign_in_first(r, accounts.invite_for(STORE, tok, now_ms()))
    if not got:
        return invite_gone(r, tok)
    inv, acct, session_tok = got
    if session_tok:
        if r.session:
            accounts.sign_out(STORE, r.session)
        r.set_cookie = session_tok
    redirect(r, ('/app/welcome?next=' + urllib.parse.quote('/app/p/' + inv['slug'])) if not acct['name']
             else '/app/p/' + inv['slug'])


# ---- the account -------------------------------------------------------------------------------

# ---- the numbers, for whoever runs the server ------------------------------------------------

ADMIN_WINDOWS = (('24 hours', 1), ('7 days', 7), ('30 days', 30), ('90 days', 90))


def _n(x):
    return '{:,}'.format(x or 0)


@route('GET', 'admin')
def admin_get(r, rest):
    """How many, and are they using it. Counts, never contents: the queries are
    in db.py under a note saying why that line lives there and not here.

    READ ONLY, deliberately. A page that can also act on a customer's project
    is a different thing to secure and a different thing to explain to somebody
    whose data moved; this one can be wrong without being dangerous."""
    # A 404, not a 403. A refusal that names the page confirms there is a page
    # worth coming back for. To everybody who is not an operator, /app/admin is
    # simply not an address here, which is also true.
    if not accounts.is_admin((r.who or {}).get('email')):
        return not_found(r)

    now = now_ms()
    cuts = [now - days * 86400 * 1000 for _, days in ADMIN_WINDOWS]
    with STORE.tx() as c:
        total = db.totals(c)
        steps = db.funnel(c)
        since = db.since_counts(c, cuts)
        live = db.active_sessions(c, cuts)
        links = db.signin_use(c, now - 30 * 86400 * 1000)
        kinds = db.connector_kinds(c)
        rows = db.project_rollup(c)

    tiles = ''.join('<div class="stat"><b>%s</b><span>%s</span></div>' % (_n(v), esc(label))
                    for label, v in (('Accounts', total['accounts']), ('Projects', total['projects']),
                                     ('Notes', total['notes']), ('Trackers', total['connections']),
                                     ('Members', total['members']), ('Guests', total['guests'])))

    # Each bar against the first step, so the width IS the share that got there.
    top = (steps[0][1] if steps else 0) or 1
    funnel = ''
    for i, (label, v) in enumerate(steps):
        before = steps[i - 1][1] if i else 0
        lost = ('-%s' % _n(before - v)) if i and before > v else ''
        funnel += ('<li><span class="what">%s</span><span class="bar"><i style="width:%.1f%%"></i></span>'
                   '<span class="num">%s</span><span class="drop">%s</span></li>'
                   % (esc(label), 100.0 * v / top, _n(v), esc(lost)))

    windows = ''.join('<tr><th>%s</th><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>'
                      % (esc(name), _n(s['accounts']), _n(s['projects']), _n(s['notes']), _n(a))
                      for (name, _), s, a in zip(ADMIN_WINDOWS, since, live))

    trackers = ''.join('<tr><th>%s</th><td>%s</td><td>%s</td></tr>' % (esc(k), _n(n), _n(ok))
                       for k, n, ok in kinds) or \
        '<tr><td colspan="3" class="none">No tracker is connected on this server yet.</td></tr>'

    projects = ''
    for p in rows:
        marks = ''.join('<span class="tag">%s</span>' % esc(k) for k in p['connectors']) or \
            '<span class="none">none</span>'
        projects += ('<tr><td>%s<span class="who">%s · %s</span></td><td>%s</td><td>%s</td><td>%s</td>'
                     '<td>%s</td><td style="text-align:left">%s</td><td>%s</td></tr>'
                     % (esc(p['name']), esc(p['slug']), esc(p['owner'] or 'no owner'),
                        _n(p['notes']), _n(p['members']), _n(p['guests']), _n(p['sites']), marks,
                        esc(ago(p['last']) if p['last'] else 'never')))
    if not projects:
        projects = '<tr><td colspan="7" class="none">No projects yet.</td></tr>'

    # Said out loud rather than quietly left out. A page that narrows what it
    # counts without saying so is a page you cannot check.
    unowned = ('<p class="fine" style="margin-top:-.8rem">Projects means projects somebody owns. '
               '%s here belongs to nobody: a self-hosted install keeps its boards on a '
               '<code>default</code> project made at every start, and counting it would report '
               'a customer who does not exist.</p>'
               % ('One more project' if total['unowned'] == 1
                  else '%s more projects' % _n(total['unowned']))) if total['unowned'] else ''

    body = """
  <h1>The numbers</h1>
  <p class="lead">Everything here is counted from rows the product already writes. There is no
  tracking on the site and none in the tag, so this is all there is, and it is enough to see
  whether anybody is getting to the point where Notefix does something for them.</p>

  <div class="stats">%(tiles)s</div>
  %(unowned)s

  <div class="card">
    <div class="cardhead"><h2>Where people stop</h2><span>all time</span></div>
    <ul class="funnel">%(funnel)s</ul>
    <p class="fine">The step worth watching is <strong>Tag on the page</strong>. A project with a
    site named and no note on it is somebody who signed up, filled the form, and never got the tag
    onto their page. Nothing else on this server tells you that is happening.</p>
  </div>

  <div class="card">
    <div class="cardhead"><h2>Lately</h2><span>new in each window</span></div>
    <div class="scroll"><table class="nums">
      <thead><tr><th>Window</th><th>Accounts</th><th>Projects</th><th>Notes</th><th>Active</th></tr></thead>
      <tbody>%(windows)s</tbody>
    </table></div>
    <p class="fine">Active counts accounts whose session was used in that window. Sign-in links in
    the last 30 days: <strong>%(sent)s sent, %(used)s used</strong>. A gap there is mail not
    arriving, which looks exactly like nobody wanting to sign up.</p>
  </div>

  <div class="card">
    <div class="cardhead"><h2>Trackers</h2><span>connected</span></div>
    <div class="scroll"><table class="nums">
      <thead><tr><th>Kind</th><th>Connected</th><th>Working</th></tr></thead>
      <tbody>%(trackers)s</tbody>
    </table></div>
  </div>

  <div class="card">
    <div class="cardhead"><h2>Projects</h2><span>newest first</span></div>
    <div class="scroll"><table class="nums">
      <thead><tr><th>Project</th><th>Notes</th><th>Members</th><th>Guests</th><th>Sites</th>
        <th style="text-align:left">Trackers</th><th>Last note</th></tr></thead>
      <tbody>%(projects)s</tbody>
    </table></div>
  </div>""" % {'tiles': tiles, 'funnel': funnel, 'windows': windows, 'trackers': trackers,
               'projects': projects, 'unowned': unowned,
               'sent': _n(links['sent']), 'used': _n(links['used'])}
    send(r, 200, page('The numbers', body, who=r.who))


@route('GET', 'account')
def account_get(r, rest, saved=False, error=''):
    if rest == ['delete']:
        return delete_get(r)
    with STORE.tx() as c:
        sessions = db.sessions_of(c, r.who['id'])
        on_sites = db.site_tokens_of(c, r.who['id'])
    mine = accounts.digest(r.session)
    rows = ''.join(
        '<li><span class="grow">%s%s</span><span class="meta">%s</span></li>'
        % (esc(device(s['agent'])), ' <span class="ok">· this browser</span>' if s['hash'] == mine else '',
           'active ' + ago(s['seen']))
        for s in sessions)
    rows += ''.join(
        '<li><span class="grow">%s <span class="meta">· %s</span></span><span class="meta">%s</span></li>'
        % (esc(urllib.parse.urlsplit(t['origin']).netloc), esc(t['project']), 'active ' + ago(t['seen']))
        for t in on_sites)
    others = len(sessions) - 1 + len(on_sites)
    body = """
  <h1>Your account</h1>
  <p class="lead">Signed in as <strong>%(email)s</strong></p>
  %(saved)s
  <form method="post" action="%(action)s">%(key)s
    <label for="name">Your name</label>
    <div class="row"><input id="name" type="text" name="name" value="%(name)s" maxlength="60" required>
    <button class="quiet" type="submit">Save</button></div>%(error)s
  </form>

  <h2>Where you are signed in</h2>
  <div class="card"><ul class="plain">%(rows)s</ul></div>
  <div class="row">
    %(elsewhere)s
    <form method="post" action="%(signout)s">%(key)s<button class="quiet" type="submit">Sign out</button></form>
  </div>

  <div class="danger-zone">
    <p><a href="%(delete)s">Delete your account</a></p>
    <p class="fine" style="margin-top:.4rem">The next page says exactly what is deleted and what is not, and asks
    you to confirm. <a href="%(docs)saccount.html#delete-your-account" target="_blank" rel="noopener">Read it in the docs</a>.</p>
  </div>
  %(legal)s""" % {'docs': esc(DOCS), 'legal': ('<p class="fine">%s</p>' % ' · '.join(
        '<a href="%s%s" target="_blank" rel="noopener">%s</a>' % (esc(LEGAL), f, t)
        for f, t in (('terms.html', 'Terms of Service'), ('privacy.html', 'Privacy Policy'), ('imprint.html', 'Imprint')))
        ) if LEGAL else '',
        'email': esc(r.who['email']), 'saved': '<p class="ok">Saved.</p>' if saved else '',
        'action': esc(url('/app/account')), 'key': r.hidden_key(), 'name': esc(r.who['name']),
        'error': '<p class="error">%s</p>' % esc(error) if error else '', 'rows': rows,
        'elsewhere': ('<form method="post" action="%s">%s<input type="hidden" name="action" '
                      'value="elsewhere"><button class="quiet" type="submit">Sign out everywhere '
                      'else (%d)</button></form>' % (esc(url('/app/account')), r.hidden_key(), others))
                     if others > 0 else '',
        'signout': esc(url('/app/signout')), 'delete': esc(url('/app/account/delete'))}
    send(r, 400 if error else 200, page('Your account', body, who=r.who, narrow=True))


@route('POST', 'account')
def account_post(r, rest):
    if rest == ['delete']:
        # Typed, not ticked: a box is pressed out of habit, an address is not.
        if accounts.clean_email(r.form.get('confirm', '')) != r.who['email']:
            return delete_get(r, 'Type your email address exactly as shown to delete your account.',
                              r.form.get('confirm', ''))
        with STORE.tx(write=True) as c:
            going, _ = db.leaving(c, r.who['id'])
            db.delete_account(c, r.who['id'])
        r.set_cookie = ''
        r.who = None
        said = 'Your account is gone from Notefix, and you are signed out everywhere.'
        if going:
            said += ' %s deleted with it: %s.' % ('One project was' if len(going) == 1 else '%d projects were' % len(going),
                                                 ', '.join(g['name'] for g in going))
        return notice(r, 200, 'Your account is deleted', said)
    if r.form.get('action') == 'elsewhere':
        accounts.sign_out_elsewhere(STORE, r.who['id'], r.session)
        return redirect(r, '/app/account')
    name = accounts.clean_name(r.form.get('name'))
    if not name:
        return account_get(r, [], error='Type the name you want on your notes.')
    with STORE.tx(write=True) as c:
        db.set_account_name(c, r.who['id'], name)
    r.who['name'] = name
    account_get(r, [], saved=True)


def plural(n, one, many=None):
    return '%d %s' % (n, one if n == 1 else (many or one + 's'))


def delete_get(r, error='', typed=''):
    """Everything that happens, said before it happens, and a typed confirmation."""
    with STORE.tx() as c:
        going, staying = db.leaving(c, r.who['id'])
    names = {'github': 'GitHub', 'jira': 'Jira', 'trello': 'Trello', 'slack': 'Slack', 'email': 'email'}

    def project_card(g):
        facts = [plural(g['notes'], 'note') + ' on ' + plural(g['boards'], 'board') if g['notes'] else 'no notes yet']
        if g['others']:
            facts.append('%s lose%s access' % (plural(g['others'], 'other person', 'other people'),
                                               's' if g['others'] == 1 else ''))
        if g['sites']:
            facts.append('the Notefix tag stops working on ' +
                         ', '.join(urllib.parse.urlsplit(s).netloc or s for s in g['sites']))
        if g['connections']:
            facts.append('the saved connection to %s is deleted' %
                         ' and '.join(names.get(k, k) for k in dict.fromkeys(g['connections'])))
        return '<li><strong>%s</strong><span class="meta">%s</span></li>' % (
            esc(g['name']), esc('; '.join(facts)))

    gone = ''
    if going:
        gone = """
  <h2>Projects deleted with it</h2>
  <p>You are the only owner of %(these)s, so %(it)s cannot stay without you.
  To keep one, make somebody else its owner first, on its People tab. Everything in %(it)s goes:
  notes, drawings and screenshots, sites, people, and saved connections.</p>
  <ul class="plain gone">%(cards)s</ul>""" % {'these': 'this project' if len(going) == 1 else 'these projects',
                                                'it': 'it' if len(going) == 1 else 'they',
                                                'cards': ''.join(project_card(g) for g in going)}
    kept = ''
    if staying:
        kept = ('<li>You leave %s. %s</li>' % (
            ', '.join('<strong>%s</strong>' % esc(s['name']) for s in staying),
            'They stay, with their other owners.' if len(staying) > 1 else 'It stays, with its other owners.'))
    body = """
  <p class="crumb"><a href="%(account)s">Your account</a></p>
  <h1>Delete your account?</h1>
  <p class="lead">This deletes <strong>%(email)s</strong> from Notefix for good. It cannot be undone, and
  nobody can bring it back.</p>

  <h2>Deleted</h2>
  <ul class="plain">
    <li>Your account: your name, your email address, and any sign-in links not yet used.</li>
    <li>Every sign-in: this browser and any other, and every site where you signed in with Notefix.</li>
    <li>Your email settings, on every project.</li>
  </ul>
  %(gone)s

  <h2>Not deleted</h2>
  <ul class="plain">
    %(kept)s
    <li>Notes you left on projects that stay. They keep your name, so the team keeps its feedback. Delete
    them there first if you want them gone.</li>
    <li>Issues already made in GitHub, Jira or Trello, and messages already sent to Slack or by email. Those
    live in those tools.</li>
  </ul>

  <form method="post" action="%(action)s" class="card confirm">%(key)s
    <label for="confirm">To delete it, type your email address: <strong>%(email)s</strong></label>
    <input id="confirm" type="email" name="confirm" value="%(typed)s" autocomplete="off" spellcheck="false"
           required>%(error)s
    <div class="row go"><button class="danger" type="submit">%(button)s</button>
    <a class="button quiet" href="%(account)s">Keep my account</a></div>
  </form>""" % {'account': esc(url('/app/account')), 'email': esc(r.who['email']), 'gone': gone,
                 'kept': kept, 'action': esc(url('/app/account/delete')), 'key': r.hidden_key(),
                 'typed': esc(typed), 'error': '<p class="error">%s</p>' % esc(error) if error else '',
                 'button': 'Delete my account' + (' and %s' % plural(len(going), 'project') if going else '')}
    send(r, 400 if error else 200, page('Delete your account', body, who=r.who, narrow='mid'))


# ---- a guest's email --------------------------------------------------------------------
#
# The links in the emails a guest gets. The confirmation link opens a page with
# a button, because mail scanners open every link; so does the settings link,
# for the same reason: opening it changes nothing.

def guest_link(r, kind):
    """(payload, project, the row) for an intact link whose address is still
    this guest's, or None after saying so."""
    tok = r.form.get('t') or r.query.get('t', '')
    d = accounts.unsign(SERVER_KEY, tok, kind, now_ms())
    row = p = None
    if d:
        with STORE.tx() as c:
            p = db.project(c, d.get('p'))
            row = p and db.guest_email(c, p['id'], str(d.get('r')))
    if not d or not row or accounts.email_hash(row['email']) != d.get('h'):
        notice(r, 404, 'This link does not work',
               'It may have expired, or the address was changed or removed since. Ask for email again from '
               'the page, under Notifications.')
        return None
    return d, p, row, tok


def guest_choices(row, every_default='batch'):
    every = row['every'] if row['confirmed'] else every_default
    out = ''.join('<label class="check"><input type="radio" name="every" value="%s"%s> <span><strong>%s</strong>%s</span></label>'
                  % (k, ' checked' if every == k else '', esc(label), (' <span class="meta">· %s</span>' % esc(said)) if said else '')
                  for k, label, said in EVERY_CHOICES if row['confirmed'] or k != 'off')
    out += '<p style="margin:1rem 0 .2rem"><strong>About</strong></p>'
    out += ''.join('<label class="check"><input type="radio" name="about" value="%s"%s> %s</label>'
                   % (k, ' checked' if row['about'] == k else '', esc(label)) for k, label in ABOUT_CHOICES)
    return out


@route('GET', 'guest', signed_in=False)
def guest_get(r, rest, saved=''):
    kind = 'settings' if rest == ['email'] else 'confirm'
    got = guest_link(r, kind)
    if not got:
        return
    d, p, row, tok = got
    action = esc(url('/app/guest' + ('/email' if kind == 'settings' else '')))
    if kind == 'confirm' and row['confirmed']:
        return guest_settings(r, p, row, 'That address is already confirmed.')
    if kind == 'confirm':
        body = """
  <h1>Email about your notes</h1>
  <p class="lead">on <strong>%(project)s</strong>, to %(email)s</p>
  <form method="post" action="%(action)s"><input type="hidden" name="t" value="%(tok)s">
    %(choices)s
    <button class="go" type="submit">Confirm</button>
  </form>
  <p class="fine">Every email has a link to change this, or stop.</p>""" % {
            'project': esc(p['name']), 'email': esc(row['email']), 'action': action, 'tok': esc(tok),
            'choices': guest_choices(row)}
        return send(r, 200, page('Confirm your email', body, narrow=True))
    guest_settings(r, p, row, saved, tok)


def guest_settings(r, p, row, said='', tok=None):
    tok = tok or accounts.sign(SERVER_KEY, {'k': 'settings', 'p': p['id'], 'r': guest_rid(r),
                                            'h': accounts.email_hash(row['email'])})
    body = """
  <h1>Email about %(project)s</h1>
  <p class="lead">to %(email)s</p>%(said)s
  <form method="post" action="%(action)s"><input type="hidden" name="t" value="%(tok)s">
    %(choices)s
    <button class="go" type="submit">Save</button>
  </form>
  <form method="post" action="%(action)s"><input type="hidden" name="t" value="%(tok)s">
    <input type="hidden" name="forget" value="1">
    <p class="fine">Or <button class="quiet small" type="submit">stop, and remove my address</button></p>
  </form>""" % {'project': esc(p['name']), 'email': esc(row['email']), 'said': '<p class="ok">%s</p>' % esc(said) if said else '',
                  'action': esc(url('/app/guest/email')), 'tok': esc(tok), 'choices': guest_choices(row)}
    send(r, 200, page('Email about ' + p['name'], body, narrow=True))


def guest_rid(r):
    tok = r.form.get('t') or r.query.get('t', '')
    for kind in ('confirm', 'settings'):
        d = accounts.unsign(SERVER_KEY, tok, kind, now_ms())
        if d:
            return d.get('r')
    return ''


@route('POST', 'guest', signed_in=False)
def guest_post(r, rest):
    kind = 'settings' if rest == ['email'] else 'confirm'
    got = guest_link(r, kind)
    if not got:
        return
    d, p, row, tok = got
    every = r.form.get('every')
    about = r.form.get('about') if r.form.get('about') in dict(ABOUT_CHOICES) else row['about']
    if kind == 'settings' and r.form.get('forget'):
        with STORE.tx(write=True) as c:
            db.forget_guest_email(c, p['id'], d['r'])
        return notice(r, 200, 'Your address is removed',
                      'Nothing more is sent to it about %s, and it is no longer kept.' % p['name'])
    if every not in ('batch', 'daily', 'off') or (kind == 'confirm' and every == 'off'):
        every = row['every'] if row['confirmed'] else 'batch'
    with STORE.tx(write=True) as c:
        if kind == 'confirm':
            db.confirm_guest_email(c, p['id'], d['r'], row['email'], every, about)
        else:
            db.set_guest_email_prefs(c, p['id'], d['r'], every, about)
        row = db.guest_email(c, p['id'], d['r'])
    guest_settings(r, p, row, 'You are in. ' if kind == 'confirm' else 'Saved.',
                   tok if kind == 'settings' else None)


SIGNIN_COOKIE = 'notefix_signin'


def signin_start(r, kind):
    """Off to Google or GitHub, with a state made for this browser (see oauth.py)."""
    public = base_for(r.h)
    if not oauth.enabled(kind) or not public:
        return redirect(r, '/app/signin')
    browser = accounts.token()
    r.cookies.append((SIGNIN_COOKIE, browser, oauth.STATE_TTL_MS // 1000))
    state = oauth.signin_state(VAULT_KEY, kind, browser, accounts.safe_next(r.query.get('next', '')))
    send(r, 303, '', location=oauth.signin_authorize(kind, public, state))


def signin_back(r, kind):
    name_of = {'google': 'Google', 'github': 'GitHub'}[kind]
    browser = r.jar[SIGNIN_COOKIE].value if SIGNIN_COOKIE in r.jar else ''
    next_path = oauth.read_signin_state(VAULT_KEY, r.query.get('state', ''), kind, browser)
    r.cookies.append((SIGNIN_COOKIE, '', 0))       # one round trip per start
    if next_path is None:
        return notice(r, 400, 'That did not come back right',
                      'Signing in with %s was started in another browser, or too long ago. Try again.' % name_of,
                      ('/app/signin', 'Sign in'))
    if r.query.get('error') or not r.query.get('code'):
        if next_path.startswith('/app/connect'):
            return redirect(r, next_path)
        return signin_form(r, '', 'Signing in with %s did not finish. Try again, or use your email.' % name_of)
    try:
        email, name = oauth.signin_identity(kind, r.query['code'], base_for(r.h))
    except oauth.Failed as e:
        return notice(r, 400, '%s did not sign you in' % name_of, str(e),
                      (next_path if next_path.startswith('/app/connect') else '/app/signin', 'Try again'))
    try:
        acct, session_tok, _ = accounts.sign_in_confirmed(STORE, email, name, r.h.headers.get('User-Agent'),
                                                          now_ms())
    except accounts.Closed:
        return signin_form(r, '', CLOSED_TEXT)
    if r.session:
        accounts.sign_out(STORE, r.session)
    r.set_cookie = session_tok
    redirect(r, next_path or ('/app/welcome' if not acct['name'] else '/app'))


ROUTES[('GET', 'signin')] = Route(lambda r, rest: signin_sent(r, rest) if rest == ['sent']
                                  else signin_start(r, rest[0]) if rest in (['google'], ['github'])
                                  else signin_get(r, rest), False)


# ---- signing in on a customer's site --------------------------------------------------------
#
# The layer on staging.acme.com opens /app/connect in a small window. Here the
# person signs in (or already is), says yes once, and the window hands a token
# to that one site with postMessage, addressed to its origin so no other page
# can read it, and closes. The site keeps the token; this server's cookie never
# leaves this server.

def connect_target(r):
    """(project, origin) the window was opened for, or None after saying why."""
    slug = r.form.get('project') or r.query.get('project', '')
    origin = r.form.get('origin') or r.query.get('origin', '')
    with STORE.tx() as c:
        p = db.project_by_slug(c, slug)
        ok = bool(p) and db.site_allowed(c, p['id'], origin)
    if not ok:
        notice(r, 403, 'This site is not set up for Notefix',
               'Whoever runs it needs to add its address to their project in the Notefix dashboard.')
        return None
    return p, origin


def connect_page(r, p, origin, inner, title='Sign in'):
    host = urllib.parse.urlsplit(origin).netloc
    body = '<p class="crumb">%s · %s</p>%s' % (esc(p['name']), esc(host), inner)
    send(r, 200, page(title, body, narrow=True))


def connect_here(p, origin):
    return '/app/connect?' + urllib.parse.urlencode({'project': p['slug'], 'origin': origin})


def connect_hidden(p, origin):
    return ('<input type="hidden" name="project" value="%s"><input type="hidden" name="origin" value="%s">'
            % (esc(p['slug']), esc(origin)))


@route('GET', 'connect', signed_in=False)
def connect_get(r, rest, error='', typed=''):
    if rest == ['status']:
        return send(r, 200, '{"signedIn": %s}' % ('true' if r.who else 'false'),
                    ctype='application/json; charset=utf-8')
    got = connect_target(r)
    if not got:
        return
    p, origin = got
    host = urllib.parse.urlsplit(origin).netloc
    action = esc(url('/app/connect'))
    err = '<p class="error">%s</p>' % esc(error) if error else ''
    if not r.who and r.query.get('sent'):
        dev = ''
        if DEV and not MAILER.real and r.query.get('dev'):
            dev = ('<p><a class="button" href="%s" target="_blank" rel="noopener">Open the link '
                   '(test server)</a></p>' % esc(url('/app/link?t=' + urllib.parse.quote(r.query['dev']))))
        elif not MAILER.real:
            dev = ('<p class="note">This server has no mail server set up yet, so the email was saved '
                   'in the <code>outbox</code> folder of its data folder.</p>')
        inner = """
  <h1>Check your email</h1>
  <p class="lead">We sent a link to <strong>%(to)s</strong>. Open it on this computer, and this
  window carries on by itself.</p>%(dev)s
  %(code)s
  <p id="waiting" class="fine" data-status="%(status)s">Waiting for the link… or
  <a href="%(again)s">use a different email</a>.</p>
  """ % {'to': esc(r.query['sent']), 'dev': dev, 'status': esc(url('/app/connect/status')),
         'again': esc(url(connect_here(p, origin))),
         'code': code_form(url('/app/connect'), connect_hidden(p, origin),
                           'That code does not fit, or it has been used. Check the email, and try again.'
                           if r.query.get('bad') else '', r.query['sent'])}
        return connect_page(r, p, origin, inner, 'Check your email')
    if not r.who:
        inner = """
  <h1>Sign in with Notefix</h1>
  <p class="lead">Your name goes on the notes you leave on %(host)s, and the team knows they
  are really from you. No password.</p>
  %(google)s
  <form method="post" action="%(action)s">%(hidden)s
    <input type="hidden" name="step" value="email">
    <label for="email">Your email</label>
    <input id="email" type="email" name="email" value="%(typed)s" autocomplete="email"
           placeholder="you@company.com" required autofocus>%(err)s
    <button class="go" type="submit">Email me a link</button>
  </form>
  <p class="fine">Or close this window and keep leaving notes as a guest, with the name you type.</p>
  %(agree)s
  """ % {'host': esc(host), 'action': action, 'hidden': connect_hidden(p, origin), 'agree': agree_line(),
         'typed': esc(typed), 'err': err, 'google': google_button(r, connect_here(p, origin))}
        return connect_page(r, p, origin, inner)
    if not r.who['name']:
        inner = """
  <h1>What should we call you?</h1>
  <p class="lead">It goes on the notes you write.</p>
  <form method="post" action="%(action)s">%(hidden)s%(key)s
    <input type="hidden" name="step" value="name">
    <label for="name">Your name</label>
    <input id="name" type="text" name="name" maxlength="60" autocomplete="name" required autofocus>%(err)s
    <button class="go" type="submit">Continue</button>
  </form>""" % {'action': action, 'hidden': connect_hidden(p, origin), 'key': r.hidden_key(), 'err': err}
        return connect_page(r, p, origin, inner)
    inner = """
  <h1>Sign in to %(host)s</h1>
  <p class="lead">as <strong>%(name)s</strong> (%(email)s). Your name goes on the notes you leave
  there.</p>
  <form method="post" action="%(action)s">%(hidden)s%(key)s
    <input type="hidden" name="step" value="allow">
    <button type="submit" autofocus>Continue as %(name)s</button>
  </form>
  <form method="post" action="%(action)s">%(hidden)s%(key)s
    <input type="hidden" name="step" value="switch">
    <p class="fine">Not you? <button class="quiet small" type="submit">Use another email</button></p>
  </form>""" % {'host': esc(host), 'name': esc(r.who['name']), 'email': esc(r.who['email']),
               'action': action, 'hidden': connect_hidden(p, origin), 'key': r.hidden_key()}
    connect_page(r, p, origin, inner)


@route('POST', 'connect', signed_in=False)
def connect_post(r, rest):
    got = connect_target(r)
    if not got:
        return
    p, origin = got
    step = r.form.get('step')
    if step not in ('email', 'code') and (not r.who or not same_key(r.form.get('k'), r.key())):
        return redirect(r, connect_here(p, origin))

    if step == 'code':
        # The code from the email, typed into the window that asked for it.
        got = accounts.use_code(STORE, r.form.get('code', ''), r.h.headers.get('User-Agent', ''),
                                r.ip(), now_ms())
        if not got:
            back = connect_here(p, origin) + '&bad=1'
            if r.form.get('sent'):
                back += '&sent=' + urllib.parse.quote(r.form['sent'][:120])
            return redirect(r, back)
        acct, session_tok, new, _ = got
        r.set_cookie = session_tok
        return redirect(r, connect_here(p, origin))

    if step == 'email':
        typed = (r.form.get('email') or '').strip()
        address = accounts.clean_email(typed)
        if not address:
            return connect_get(r, [], 'That does not look like an email address.', typed)
        base_url = base_for(r.h)
        if not base_url:
            return notice(r, 503, 'Sign-in is not set up on this server',
                          'Whoever runs it needs to set NOTEFIX_PUBLIC_URL.')
        try:
            tok, code = accounts.ask_for_link(STORE, address, r.ip(), now_ms(), connect_here(p, origin))
        except accounts.TooMany:
            return connect_get(r, [], 'Too many links asked for just now. Wait a few minutes.', typed)
        except accounts.Closed:
            return connect_get(r, [], CLOSED_TEXT, typed)
        link = base_url + '/app/link?t=' + tok
        MAILER.send(address, 'Your Notefix sign-in link',
                    SIGNIN_TEXT % {'link': link, 'code': accounts.show_code(code)},
                    signin_html(esc(link), code))
        # A redirect, so the waiting page is a GET: it reloads itself once the
        # link is used, and reloading a POST would send the email again.
        there = connect_here(p, origin) + '&sent=' + urllib.parse.quote(accounts.mask(address))
        if DEV and not MAILER.real:
            there += '&dev=' + urllib.parse.quote(tok)
        return redirect(r, there)

    if step == 'switch':
        accounts.sign_out(STORE, r.session)
        r.set_cookie = ''
        return redirect(r, connect_here(p, origin))

    if step == 'name':
        name = accounts.clean_name(r.form.get('name'))
        if not name:
            return connect_get(r, [], 'Type the name you want on your notes.')
        with STORE.tx(write=True) as c:
            db.set_account_name(c, r.who['id'], name)
        return redirect(r, connect_here(p, origin))

    if step == 'allow' and r.who['name']:
        tok = accounts.issue_site_token(STORE, r.who['id'], p['id'], origin, now_ms())
        with STORE.tx() as c:
            role = db.role_in(c, p['id'], r.who['id'])
        member = bool(role)
        inner = """
  <h1>Signed in</h1>
  <p class="lead">Go back to %(host)s. This window closes by itself.</p>
  <div id="handoff" data-origin="%(origin)s" data-project="%(slug)s" data-token="%(tok)s"
       data-id="%(id)d" data-name="%(name)s" data-email="%(email)s" data-member="%(member)s"
       data-owner="%(owner)s"></div>
  """ % {'host': esc(urllib.parse.urlsplit(origin).netloc), 'origin': esc(origin), 'slug': esc(p['slug']),
         'tok': esc(tok), 'id': r.who['id'], 'name': esc(r.who['name']), 'email': esc(r.who['email']),
         'member': '1' if member else '', 'owner': '1' if role == 'owner' else ''}
        return connect_page(r, p, origin, inner, 'Signed in')
    redirect(r, connect_here(p, origin))
