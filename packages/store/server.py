#!/usr/bin/env python3
"""
The Notefix store: review notes kept on the server instead of in one person's
browser.

WHY THIS EXISTS. The review layer stored its notes in localStorage. That works
until it does not: the notes live on whatever browser wrote them, they do not
follow you to a laptop, a phone or a colleague, and clearing site data takes
them for good. A round of comments on a design handover is a shared document,
so it belongs somewhere shared.

WHY IT IS THIS SMALL. Two files and the standard library: this one, which says
what happens, and db.py, which keeps it in one SQLite file. No dependencies to
patch, nothing to back up but `notefix.db` (with `python3 server.py backup`),
and nothing to install that Python does not already have. The store being
unremarkable is a feature: it is what lets someone host this next to a
prototype without thinking about it.

It began as a JSON file per board. Boards written that way are imported on the
first start, and the files are left where they were.

WHAT PROTECTS IT. Nothing here, today. This service is meant to sit behind
whatever already guards the prototype (basic auth, a private network, a link
secret) and to be reachable no other way. What IS here is a set of caps (below),
because "already authenticated" is not the same as "will never send something
stupid". Real authentication is on the gap list, and is the thing to fix before
this is put in front of a client.

THE MERGE IS THE WHOLE DESIGN. A note is a record with a stable id and an
`updated` stamp, so two people writing at once is not a conflict to resolve but
an arithmetic problem: for each id, keep the newer. A POST is therefore a merge
and not a replace, which is what makes it safe for a client to push the whole
board without first checking what changed. notefix.js runs the identical rule on
its side, so both ends independently reach the same answer.

DELETES NEED TOMBSTONES. Merge-only sync cannot express "this is gone" - the
note simply reappears from the other side on the next pull. So a deletion is
recorded as `deleted[id] = when`, and a note loses to a tombstone stamped at or
after its own `updated`. Tombstones are pruned after six months, by which time
every copy has long since seen them.
"""

import base64
import hashlib
import hmac
import html
import json
import os
import re
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import accounts
import connections
import dashboard
import db
import legs
import mail
import projectapi
import vault

# One board per document under review: a prototype and its site map are two
# separate rounds of notes and must not share a notebook.
#
# Not created on demand: a POST to a board nobody declared is refused, so a
# typo in a tag is a 404 rather than a new, empty, silently separate board.
# NOTES_BOARDS, comma-separated, makes the ones named on every start and never
# removes one; a board no longer named is still served, notes and all.
#
# None by default. A board is the old way in, from before accounts: anybody who
# can reach the server can read and change every note on it, with no sign-in.
# It is for a server that sits behind something else's lock (a VPN, basic
# auth), and is named on purpose, never there because nobody said otherwise.
BOARDS = tuple(b.strip() for b in
               os.environ.get('NOTES_BOARDS', '').split(',')
               if b.strip())
BOARD_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$')
RESERVED = ('health', 'app', 'v1', 'api')

DATA = os.environ.get('NOTES_DATA', '/data')
DB_PATH = os.environ.get('NOTES_DB') or os.path.join(DATA, 'notefix.db')
PORT = int(os.environ.get('NOTES_PORT', '8097'))

# Where it listens. This machine only, by default: the server is meant to sit
# behind a proxy that does HTTPS, and reachable directly it would take
# sign-ins over plain HTTP. In a container "this machine" is the container,
# which nothing could reach, so there it listens on every address and the
# container's published port decides who can (the Dockerfile).
IN_CONTAINER = os.path.exists('/.dockerenv') or os.path.exists('/run/.containerenv')
HOST = os.environ.get('NOTES_HOST', '').strip() or ('0.0.0.0' if IN_CONTAINER else '127.0.0.1')

# A connection that sends nothing for this long is closed, and no more than
# this many are served at once: a thread each, so without both, a few hundred
# idle connections are enough to stop the server answering anybody.
IDLE_S = int(os.environ.get('NOTES_IDLE_TIMEOUT', '60'))
MAX_CONNECTIONS = int(os.environ.get('NOTES_MAX_CONNECTIONS', '128'))

# Set to an origin (or *) only for local development, where the harness is on
# a different port from the store. In production both are one origin and no CORS
# header should be sent at all.
ALLOW_ORIGIN = os.environ.get('NOTES_ALLOW_ORIGIN', '')

# Caps. A note is a sentence and a few dozen coordinates; these are generous by
# a wide margin and exist so that one bad client cannot fill the volume.
# Notes can carry downscaled screenshots now - the layer caps them at three per
# note and about 120KB each, but a board is posted WHOLE on every push, so the
# ceiling has to be the board rather than the note. 16MB is roughly a hundred
# notes with a picture on each.
MAX_BODY    = 16 * 1024 * 1024
# A dashboard form. It was 16KB, which is generous for the fields a person
# types and far too small for the one that carries a picture: a project's
# preview is a downscaled data URI, tens of kilobytes, posted like any other
# field. Still unmistakably a form rather than an upload channel, and every
# field in it is checked for shape before it is stored.
FORM_MAX    = 256 * 1024
MAX_NOTES   = 2000
MAX_TEXT    = 20000
MAX_STROKES = 400
MAX_POINTS  = 3000
MAX_DELETED = 5000
TOMBSTONE_TTL_MS = 180 * 24 * 60 * 60 * 1000

# ---- Pictures on a note -------------------------------------------------------
#
# The layer downscales to about 120KB and sends at most three, but the layer is
# not what arrives: `curl` does, and the only cap that counts is this one. Two
# separate things go wrong without it.
#
# The board fills. MAX_NOTES stops a board GROWING past 2000, but it only gates
# ids it has not seen; replacing a note it already holds has no ceiling at all,
# so one guest posting the same id with a bigger body each time is unbounded.
# Every project shares one notefix.db on one volume, so that is not one board
# filling up, it is every customer's writes stopping at once.
#
# And a picture is an <img src> on everybody else's screen. Anyone who can write
# a note can put a URL there, and the browsers that render it are inside the
# customer's own staging environment: the fetch carries their address, and the
# Referer names the page they were reviewing. So a picture must be a PICTURE,
# carried in the note itself, and never somewhere to go and get one.
MAX_SHOTS      = 3
MAX_SHOT_BYTES = 256 * 1024
MAX_NOTE_BYTES = 1024 * 1024
SHOT_RE = re.compile(r'^data:image/(?:png|jpeg|webp|gif);base64,[A-Za-z0-9+/=]+$')

ID_RE = re.compile(r'^[A-Za-z0-9_.:-]{1,64}$')
legs.ID_OK = ID_RE

# ---- Tickets ----------------------------------------------------------------
#
# A note raised as a ticket carries `issue`, and `issue.state` walks:
#
#   requested   somebody pressed Create an issue; it is on the queue
#   claimed     a connector has taken it, for CLAIM_LEASE, and is filing it
#   filed       the ticket exists. The note shows its ref and link and is
#               still OPEN: raising a note is not fixing it
#   done        the ticket was closed, or the work reported itself finished.
#               The note goes green
#
# and back from done to filed when the ticket is reopened.

# Hosts a ticket link may point at. `issue.url` becomes an href on every
# reviewer's screen, and ordinary sync is how any browser on the board could
# put one there, so it is checked like the href it is. The three trackers there
# are connectors for, by default; a self-hosted GitHub or Jira adds its own.
ISSUE_HOSTS = tuple(h.strip().lower().lstrip('.') for h in
                    os.environ.get('NOTES_ISSUE_HOSTS',
                                   'github.com,trello.com,atlassian.net').split(',')
                    if h.strip())

# How long a connector may hold a note before the queue offers it again. Long
# enough for a slow tracker, short enough that a connector killed mid-flight
# does not strand the note until somebody notices.
CLAIM_LEASE_MS = int(os.environ.get('NOTES_CLAIM_LEASE', '600')) * 1000

# ---- What is connected --------------------------------------------------------
#
# Each connector and notifier says what it is, where it sends things and whether
# its last try worked (POST /<board>/connectors, with the secret), and the page's
# Settings reads it back (GET /<board>/connections, open, like the board).
#
# A problem is a CATEGORY, never the error: the page is readable by anyone who
# can open it, and a tracker's error text can name things nobody reviewing this
# page should see. Stopped is not something a process can report once it has
# crashed, so it is worked out here: three reporting intervals of silence.
CONNECTOR_KIND_RE = re.compile(r'^[a-z][a-z0-9-]{0,19}$')
CONNECTOR_ROLES = ('issues', 'messages')
CONNECTOR_PROBLEMS = ('key', 'missing', 'offline', 'setup', 'other')
CONNECTOR_FORGET_MS = 7 * 24 * 60 * 60 * 1000

# The tracker's own id for the ticket: a GitHub number, a Trello card id, a
# Jira key. What a connector looks the ticket up by when it checks on it.
EXT_RE = re.compile(r'^[A-Za-z0-9_.:#-]{1,64}$')


def safe_issue_url(u):
    """A ticket link, or '' if it is not one: https, and on ISSUE_HOSTS. That
    rules out `javascript:` and `data:` by construction rather than by pattern.
    Exact host or a subdomain of one, so `github.com.evil.net` is not
    `github.com`."""
    if not isinstance(u, str) or not u or len(u) > 500 or any(c.isspace() for c in u):
        return ''
    try:
        p = urllib.parse.urlsplit(u)
    except ValueError:
        return ''
    host = (p.hostname or '').lower()
    if p.scheme != 'https' or not host:
        return ''
    for h in ISSUE_HOSTS:
        if host == h or host.endswith('.' + h):
            return u
    return ''

# The database, opened by open_store(). Every read-modify-write happens in one
# write transaction, so two simultaneous POSTs queue rather than each
# overwriting the other's work with a copy of the state they read before it
# existed. That was a lock per board; SQLite's write lock also holds across
# processes.
STORE = None
MAILER = None

# {board name: id}. Boards are only made at start, so this is filled once and
# never goes stale.
BOARD_IDS = {}


def now_ms():
    return int(time.time() * 1000)


def board_id(board):
    return BOARD_IDS[board]


TEXT_FIELDS = ('text', 'by', 'screen', 'screenName', 'status', 'kind', 'label', 'title')


def clean_note(n):
    """Trim a note to something sane, or return None to drop it.

    Deliberately NOT a whitelist of fields. The note shape has grown twice
    already (drawings, then decisions and agreement) and a whitelist here would
    silently eat the next addition, which is a far nastier bug than a slightly
    large note. Cap the parts that can grow without bound; pass the rest."""
    if not isinstance(n, dict):
        return None
    nid = n.get('id')
    if not isinstance(nid, str) or not ID_RE.match(nid):
        return None
    if not isinstance(n.get('updated'), (int, float)):
        n['updated'] = now_ms()
    # The words every reader of a note treats as words (the dashboard, the
    # trackers, Slack, email). Anything else in their place is dropped, not
    # turned into words: one guest posting {"by": {}} used to make the owner's
    # Notes page fail on every load.
    for k in TEXT_FIELDS:
        if k in n and n[k] is not None and not isinstance(n[k], str):
            del n[k]
    if isinstance(n.get('text'), str) and len(n['text']) > MAX_TEXT:
        n['text'] = n['text'][:MAX_TEXT]
    # The same check the connector endpoints make, on the way in through sync.
    iss = n.get('issue')
    if isinstance(iss, dict) and 'url' in iss:
        iss['url'] = safe_issue_url(iss.get('url'))
    s = n.get('strokes')
    if isinstance(s, list):
        if len(s) > MAX_STROKES:
            n['strokes'] = s = s[:MAX_STROKES]
        for st in s:
            if isinstance(st, dict) and isinstance(st.get('pts'), list) \
                    and len(st['pts']) > MAX_POINTS:
                st['pts'] = st['pts'][:MAX_POINTS]
    elif s is not None:
        n['strokes'] = []
    # A picture is carried, not fetched. Anything that is not a data: URI for an
    # image is dropped rather than trimmed: there is no honest reading of an
    # http:// one here, and half of a data: URI is not a smaller picture.
    sh = n.get('shots')
    if isinstance(sh, list):
        # Filter FIRST, then count. The other way round, three beacons at the
        # front of the list push the real picture past the cap and the note
        # arrives with nothing on it -- the attacker's rubbish decides what is
        # kept. Only take the first few from what actually qualifies.
        n['shots'] = [u for u in sh
                      if isinstance(u, str) and len(u) <= MAX_SHOT_BYTES
                      and SHOT_RE.match(u)][:MAX_SHOTS]
    elif sh is not None:
        n['shots'] = []
    # The backstop for everything above that is deliberately not a whitelist. A
    # field nobody has thought of yet may still be added by the next version of
    # the layer and passed through untouched -- but it may not be unbounded,
    # because the volume is shared with every other customer.
    try:
        if len(json.dumps(n)) > MAX_NOTE_BYTES:
            return None
    except (TypeError, ValueError):
        return None
    return n


def merge(c, bid, incoming, vet=None, may_delete=None):
    """Fold a client's copy into the server's, inside the caller's write
    transaction. Returns True if anything moved.

    `vet(note, stored or None)` sees each note about to be written and may
    change it: how a project's board keeps who wrote a note (projectapi.py).
    `may_delete(stored)` says whether this client may delete a note; refused,
    the note is stamped newer than the deletion, so the client puts it back.

    This is the same rule notefix.js applies to the response, so the two ends
    converge without either being authoritative."""
    changed = False

    tomb = db.tombstones(c, bid)
    for nid, ts in (incoming.get('deleted') or {}).items():
        if not isinstance(nid, str) or not ID_RE.match(nid):
            continue
        if not isinstance(ts, (int, float)):
            continue
        if ts > tomb.get(nid, 0):
            if may_delete is not None:
                stored = db.note(c, bid, nid)
                if stored is not None and not may_delete(stored):
                    if (stored.get('updated') or 0) <= ts:
                        stored['updated'] = ts + 1
                        db.replace_note(c, bid, stored)
                        changed = True
                    continue
            tomb[nid] = ts
            db.set_tombstone(c, bid, nid, ts)
            changed = True

    stamps = db.note_stamps(c, bid)
    for raw in (incoming.get('notes') or [])[:MAX_NOTES]:
        n = clean_note(raw)
        if n is None:
            continue
        # A note that arrives older than its own tombstone was deleted after
        # this client last saw it. Dropping it here is what stops a stale tab
        # from putting back everything somebody just cleared.
        if n['updated'] <= tomb.get(n['id'], -1):
            continue
        have = stamps.get(n['id'])
        if have is None:
            if len(stamps) >= MAX_NOTES:
                continue
            if vet:
                vet(n, None)
            db.insert_note(c, bid, n)
            stamps[n['id']] = n['updated']
            changed = True
        elif n['updated'] > (have or 0):
            if vet:
                vet(n, db.note(c, bid, n['id']))
            db.replace_note(c, bid, n)
            stamps[n['id']] = n['updated']
            changed = True

    # Apply tombstones to what is already here, including ones that arrived in
    # this same request.
    if tomb and db.bury(c, bid):
        changed = True

    # Prune. A tombstone only has to outlive the last copy of the note it
    # buries; six months is well past any browser that is coming back.
    db.prune_tombstones(c, bid, now_ms() - TOMBSTONE_TTL_MS, MAX_DELETED)

    return changed


# ---------------------------------------------------------------------------
# email
# ---------------------------------------------------------------------------
#
# The notifier sends the email; this is the part of it a browser has to reach.
# Three things live here only because the store is the one piece already
# reachable from outside: signing up from the page, the link that confirms an
# address, and the link in every email that says how often, or stop.
#
# SIGNED LINKS. Every link carries a token signed with the secret the store and
# the notifier share: the board, a hash of the address, and a masked copy for
# the page to show ("a•••@acme.com"). Holding a link lets you change settings
# for that one address, which is what an unsubscribe link is. Nobody can make
# one for an address that was not sent mail.
#
# WHAT IS KEPT, AND WHERE. Addresses somebody typed into the page are kept in
# the board's `people` document, because the notifier has to be able to write
# to them. The addresses on the operator's own list never reach the store at
# all. Choices made from a link go in its `email` document. Neither is ever on
# the board, which every browser can read, and neither is readable without the
# secret.
#
# CONFIRMED BEFORE ANYTHING IS SENT. The page has no login, so anybody can type
# anybody's address. One email goes out, asking; nothing else follows until the
# link in it is used, and using it means pressing a button, because corporate
# mail scanners open every link they are given.
#
# Off unless NOTES_CONNECTOR_SECRET is set, and then the notifier must be given
# the same value as NOTEFIX_SECRET.

SECRET = os.environ.get('NOTES_CONNECTOR_SECRET', '')

EVERY = {'batch': 'As it happens, a few minutes after each change',
         'daily': 'One summary a day',
         'off':   'Never'}
ABOUT = {'all':  'Everything on the board',
         'mine': 'Only notes I wrote'}

HASH_RE = re.compile(r'^[0-9a-f]{32}$')
RID_RE = re.compile(r'^[A-Za-z0-9_-]{16,64}$')
EMAIL_RE = re.compile(r'^[^@\s<>,;:"\'()\[\]\\]{1,64}@[A-Za-z0-9.-]{1,185}\.[A-Za-z]{2,}$')

# Sign-up is a public write that makes this send an email, which is what gets a
# form abused. Generous for a review, tight for a script: a board takes so many
# new addresses an hour, one address is asked at most every few minutes and a
# few times a day, and an unanswered request lapses after a week.
SIGNUPS_PER_HOUR = int(os.environ.get('NOTES_SIGNUPS_PER_HOUR', '30'))
ASK_AGAIN_MS = 5 * 60 * 1000
ASKS_PER_DAY = 5
PENDING_TTL_MS = 7 * 24 * 60 * 60 * 1000
MAX_PEOPLE = 2000

# Sign-up is only offered while a notifier is actually reading sign-ups. A box
# on the page that takes an address and never sends anything is worse than no
# box. In memory on purpose: after a restart the notifier's next poll, a few
# seconds away, switches it back on.
NOTIFIER_SEEN = {}
NOTIFIER_FRESH_MS = 15 * 60 * 1000
SIGNUP_TIMES = {}


def load_prefs(c, board):
    return db.get_doc(c, board_id(board), 'email')


def save_prefs(c, board, prefs):
    db.put_doc(c, board_id(board), 'email', prefs)


def load_people(c, board):
    d = db.get_doc(c, board_id(board), 'people')
    if not isinstance(d.get('people'), dict):
        d['people'] = {}
    if not isinstance(d.get('ids'), dict):
        d['ids'] = {}
    return d


def save_people(c, board, d):
    db.put_doc(c, board_id(board), 'people', d)


def email_hash(address):
    """Identical to the notifier's, so both name a person the same way."""
    return hashlib.sha256(address.strip().lower().encode('utf-8')).hexdigest()[:32]


def mask(address):
    local, _, domain = address.strip().partition('@')
    return (local[:1] + '•••@' + domain) if domain else '•••'


def key_hash(key):
    return hashlib.sha256(('notefix-reviewer:' + key).encode('utf-8')).hexdigest()


def signup_enabled(board):
    return bool(SECRET) and now_ms() - NOTIFIER_SEEN.get(board, 0) < NOTIFIER_FRESH_MS


def _b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode('ascii')


def sign(payload):
    body = _b64(json.dumps(payload, separators=(',', ':'), sort_keys=True).encode('utf-8'))
    sig = _b64(hmac.new(SECRET.encode('utf-8'), body.encode('ascii'), hashlib.sha256).digest())
    return body + '.' + sig


def read_token(board, token, kind=None):
    """The payload of a link signed for this board, or None.

    `kind` keeps the two links apart: a confirmation link cannot be used as a
    settings link, or the other way round."""
    if not SECRET or not isinstance(token, str) or len(token) > 1000 or token.count('.') != 1:
        return None
    payload, sig = token.split('.')
    want = _b64(hmac.new(SECRET.encode('utf-8'), payload.encode('ascii', 'replace'),
                         hashlib.sha256).digest())
    if not hmac.compare_digest(want, sig):
        return None
    try:
        d = json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)))
    except (ValueError, TypeError):
        return None
    if not isinstance(d, dict) or d.get('b') != board or not HASH_RE.match(str(d.get('h'))):
        return None
    if d.get('k') != kind:
        return None
    if kind == 'confirm':
        if not RID_RE.match(str(d.get('r'))) or not isinstance(d.get('x'), (int, float)) \
                or d['x'] * 1000 < now_ms():
            return None
    return d


def prune_people(d):
    """Unanswered requests lapse, and a record nobody confirmed and nobody is
    waiting on goes with them."""
    cutoff = now_ms() - PENDING_TTL_MS
    for h in list(d['people']):
        p = d['people'][h]
        p['pending'] = {r: at for r, at in (p.get('pending') or {}).items()
                        if isinstance(at, (int, float)) and at >= cutoff}
        p['rids'] = [r for r in p.get('rids') or [] if isinstance(r, str)]
        if not p['rids'] and not p['pending']:
            del d['people'][h]
    # A reviewer id stays claimed only while it is on somebody's record.
    used = set()
    for p in d['people'].values():
        used.update(p['rids'])
        used.update(p['pending'])
    for r in [r for r in d['ids'] if r not in used]:
        del d['ids'][r]


def settings_link_for(board, h, masked):
    """A settings link the store makes itself, for somebody who has just
    confirmed. Everybody who signed up from the page has a reviewer id, so
    "only my notes" always means something for them."""
    return 'email?t=' + sign({'b': board, 'h': h, 'm': masked, 'e': 'batch', 'a': 'mine', 'n': 1})


PAGE_CSS = """
  :root { color-scheme: light dark; --bg:#faf9f7; --fg:#1d1c1a; --mute:#6b6862; --line:#e4e1dc; --ok:#0e8a47 }
  @media (prefers-color-scheme: dark) { :root { --bg:#161514; --fg:#eeebe6; --mute:#9a968f; --line:#2e2c29; --ok:#3fbf78 } }
  body { margin:0; padding:48px 20px; background:var(--bg); color:var(--fg);
         font:16px/1.5 system-ui, -apple-system, "Segoe UI", sans-serif }
  main { max-width:30rem; margin:0 auto }
  h1 { font-size:1.35rem; margin:0 0 .25rem }
  .to { color:var(--mute); margin:0 0 2rem }
  fieldset { border:0; border-top:1px solid var(--line); margin:0; padding:1.25rem 0 }
  legend { float:left; width:100%; font-weight:600; padding:0 0 .5rem }
  legend + label { clear:both }
  label { display:block; padding:.35rem 0; cursor:pointer }
  button { margin-top:1rem; font:inherit; padding:.6rem 1.2rem; border-radius:8px;
           border:1px solid var(--fg); background:var(--fg); color:var(--bg); cursor:pointer }
  button.quiet { background:transparent; color:var(--fg); border-color:var(--line) }
  a { color:inherit }
  .ok { color:var(--ok); font-weight:600 }
  .fine { color:var(--mute); font-size:.875rem; margin-top:2rem }
  .fine form { display:inline }
"""


def page(title, body):
    return ('<title>%s</title><meta name="viewport" content="width=device-width, '
            'initial-scale=1"><style>%s</style><main>%s</main>'
            % (html.escape(title), PAGE_CSS, body))


def radios(name, options, chosen):
    return ''.join(
        '<label><input type="radio" name="%s" value="%s"%s> %s</label>'
        % (name, k, ' checked' if k == chosen else '', html.escape(v))
        for k, v in options.items())


def choices_said(every, about, with_about):
    said = EVERY.get(every, '')
    if every != 'off' and about in ABOUT and with_about:
        said += ', about ' + ABOUT[about][0].lower() + ABOUT[about][1:]
    return said


def email_page(board, tok, current, token, saved=False, removable=False):
    """The page every email links to. Nothing on it comes from anywhere but
    the signed token and this file."""
    esc = html.escape
    every, about = current.get('every'), current.get('about')
    top = ('<p class="ok">Saved. %s.</p>' % esc(choices_said(every, about, tok.get('n')))
           if saved else '')
    # "Only notes I wrote" needs the notifier to know which notes are this
    # person's. Offered without that, it would quietly stop all their mail.
    about_block = ('<fieldset><legend>About</legend>%s</fieldset>'
                   % radios('about', ABOUT, about)) if tok.get('n') else ''
    remove = ''
    if removable:
        remove = ('<div class="fine">Signed up from the page? '
                  '<form method="post" action=""><input type="hidden" name="t" value="%s">'
                  '<input type="hidden" name="action" value="forget">'
                  '<button class="quiet" type="submit">Remove my address</button></form></div>'
                  % esc(token))
    return page('Notefix email', """
  <h1>Notefix email for %(board)s</h1>
  <p class="to">Sent to %(to)s</p>
  %(top)s
  <form method="post" action="">
    <input type="hidden" name="t" value="%(token)s">
    <fieldset><legend>How often</legend>%(every)s</fieldset>
    %(about)s
    <button type="submit">Save</button>
  </form>
  %(remove)s
  <p class="fine">This page changes settings for this address only. Anyone you
  forward the email to can use this link too.</p>""" % {
        'board': esc(board), 'to': esc(str(tok.get('m') or 'this address')), 'top': top,
        'token': esc(token), 'every': radios('every', EVERY, every), 'about': about_block,
        'remove': remove})


def confirm_page(board, tok, token):
    esc = html.escape
    return page('Confirm your Notefix email', """
  <h1>Confirm email for %(board)s</h1>
  <p class="to">%(to)s</p>
  <p>Somebody, hopefully you, asked for news about their notes on this board to
  come to this address. Nothing is sent until you confirm.</p>
  <form method="post" action="">
    <input type="hidden" name="t" value="%(token)s">
    <fieldset><legend>How often</legend>%(every)s</fieldset>
    <fieldset><legend>About</legend>%(about)s</fieldset>
    <button type="submit">Confirm</button>
  </form>
  <p class="fine">Not you? Close this page and nothing more will happen. The
  request lapses in a week.</p>""" % {
        'board': esc(board), 'to': esc(str(tok.get('m') or '')), 'token': esc(token),
        'every': radios('every', {k: v for k, v in EVERY.items() if k != 'off'}, 'batch'),
        'about': radios('about', {'mine': ABOUT['mine'], 'all': ABOUT['all']}, 'mine')})


def notice_page(title, text, link=None):
    body = '<h1>%s</h1><p>%s</p>' % (html.escape(title), html.escape(text))
    if link:
        body += '<p class="fine"><a href="%s">%s</a></p>' % (html.escape(link[0]), html.escape(link[1]))
    return page(title, body)



class Handler(BaseHTTPRequestHandler):
    server_version = 'pk-notes/1.0'
    protocol_version = 'HTTP/1.1'
    timeout = IDLE_S

    def log_message(self, fmt, *a):
        # One line per write, nothing per read. The polling clients would
        # otherwise produce a log entry every ten seconds each, forever.
        # Query strings are dropped: an email settings link carries its token
        # there, and a log is not somewhere to keep one.
        #
        # And NOT through super(), which prefixes address_string(). The privacy
        # policy says "we keep no access logs of visitors' IP addresses", and it
        # was not true: the board name is the path of the customer's own page,
        # so every line read as one visitor's address next to the project and
        # the page they were reviewing. Nobody chose that; it came free with the
        # base class, which is how a promise ends up broken by a default.
        #
        # What is left is what an operator actually needs -- when, and what was
        # asked for -- and none of whom. An address belongs in the rate limiter,
        # which holds it in memory and forgets it, and nowhere else.
        # No request read at all (an idle connection timing out) is not news.
        if getattr(self, 'command', None) not in (None, 'GET'):
            said = fmt % tuple(x.split('?')[0] if isinstance(x, str) else x for x in a)
            sys.stderr.write('[%s] %s\n' % (self.log_date_time_string(), said))

    def _send(self, code, obj):
        body = json.dumps(obj).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        # Notes are the one thing on this domain that must never come from a
        # cache. Cloudflare is in front and the site sets max-age=14400 on
        # plenty else; being explicit here costs nothing and removes the whole
        # class of "my note came back".
        self.send_header('Cache-Control', 'no-store, no-cache, must-revalidate')
        # A note body is somebody else's text and reaches this response whole. If
        # a browser is ever talked into sniffing it as HTML rather than reading
        # the Content-Type it was given, that text becomes markup. One header
        # closes it, and the dashboard already sends it on every page.
        self.send_header('X-Content-Type-Options', 'nosniff')
        if ALLOW_ORIGIN:
            self.send_header('Access-Control-Allow-Origin', ALLOW_ORIGIN)
            self.send_header('Access-Control-Allow-Headers', 'Content-Type')
            self.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, code, page):
        body = ('<!doctype html><meta charset="utf-8">' + page).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'text/html; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        # The token is in the address bar. Keep it out of Referer headers and
        # out of anyone else's frame, and let the page run nothing at all.
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('X-Frame-Options', 'DENY')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Content-Security-Policy',
                         "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'")
        self.end_headers()
        self.wfile.write(body)

    def _query(self):
        q = self.path.split('?', 1)[1] if '?' in self.path else ''
        return {k: v[0] for k, v in urllib.parse.parse_qs(q).items()}

    def _form(self):
        try:
            length = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            length = 0
        if length > FORM_MAX:
            # Not a form anybody fills in. Unread, it would stay in the
            # connection as the start of the next request.
            self.close_connection = True
            return {}
        raw = self.rfile.read(length).decode('utf-8', 'replace') if length > 0 else ''
        # Every value of a field that repeats (a list of checkboxes), beside
        # the first-of-each dict everything else uses.
        self.form_lists = urllib.parse.parse_qs(raw)
        return {k: v[0] for k, v in self.form_lists.items()}

    def _bad_link(self):
        self._send_html(404, notice_page(
            'This link does not work',
            'It may have expired, been copied incompletely, or email may not be '
            'switched on for this board.'))

    def _secret_ok(self):
        got = self.headers.get('Authorization') or ''
        if not SECRET or not hmac.compare_digest(got, 'Bearer ' + SECRET):
            self._send(403, {'ok': False, 'error': 'needs the connector secret'})
            return False
        return True

    # -- the page every email links to ------------------------------------

    def _email_get(self, board):
        """The settings page. A GET changes nothing, on purpose: mail scanners
        follow every link in a message, and one that unsubscribed on sight
        would unsubscribe people who never clicked."""
        token = self._query().get('t', '')
        tok = read_token(board, token)
        if not tok:
            return self._bad_link()
        with STORE.tx() as c:
            cur = load_prefs(c, board).get(tok['h']) or {}
            removable = tok['h'] in load_people(c, board)['people']
        if not cur:
            cur = {'every': tok.get('e'), 'about': tok.get('a')}
        self._send_html(200, email_page(board, tok, cur, token, removable=removable))

    def _email_post(self, board):
        form = self._form()
        token = self._query().get('t') or form.get('t', '')
        tok = read_token(board, token)
        if not tok:
            return self._bad_link()

        # RFC 8058: a mail client's own Unsubscribe button POSTs exactly this,
        # with no other fields, and expects it to take effect.
        one_click = form.get('List-Unsubscribe') == 'One-Click'

        if form.get('action') == 'forget':
            with STORE.tx(write=True) as c:
                d = load_people(c, board)
                had = d['people'].pop(tok['h'], None)
                if had:
                    for r in (had.get('rids') or []) + list((had.get('pending') or {})):
                        d['ids'].pop(r, None)
                    save_people(c, board, d)
                prefs = load_prefs(c, board)
                if prefs.pop(tok['h'], None) is not None:
                    save_prefs(c, board, prefs)
            self._send_html(200, notice_page(
                'Your address is removed',
                'Nothing more will be sent to it from this board, and it is no longer '
                'kept here. If your team also added you to their own list, they will '
                'need to take you off it.'))
            return

        with STORE.tx(write=True) as c:
            prefs = load_prefs(c, board)
            cur = dict(prefs.get(tok['h']) or {'every': tok.get('e'), 'about': tok.get('a')})
            if one_click:
                cur['every'] = 'off'
            else:
                if form.get('every') in EVERY:
                    cur['every'] = form['every']
                if form.get('about') in ABOUT:
                    cur['about'] = form['about']
            cur = {k: v for k, v in cur.items() if k in ('every', 'about') and v}
            cur['at'] = now_ms()
            prefs[tok['h']] = cur
            save_prefs(c, board, prefs)
            removable = tok['h'] in load_people(c, board)['people']

        if one_click:
            self._send(200, {'ok': True})
        else:
            self._send_html(200, email_page(board, tok, cur, token, saved=True,
                                            removable=removable))

    # -- confirming an address typed into the page ----------------------------

    def _confirm_get(self, board):
        token = self._query().get('t', '')
        tok = read_token(board, token, 'confirm')
        if not tok:
            return self._bad_link()
        with STORE.tx() as c:
            p = load_people(c, board)['people'].get(tok['h'])
        if not p:
            return self._send_html(404, notice_page(
                'This sign-up was withdrawn',
                'The address was removed before it was confirmed, so there is nothing '
                'to confirm. Sign up again from the page if you still want email.'))
        if tok['r'] in (p.get('rids') or []):
            return self._send_html(200, notice_page(
                'Already confirmed', 'Email about your notes on %s is on.' % board,
                (settings_link_for(board, tok['h'], tok.get('m') or ''), 'Change how often, or stop')))
        self._send_html(200, confirm_page(board, tok, token))

    def _confirm_post(self, board):
        form = self._form()
        token = self._query().get('t') or form.get('t', '')
        tok = read_token(board, token, 'confirm')
        if not tok:
            return self._bad_link()
        rid = tok['r']
        every = form.get('every') if form.get('every') in ('batch', 'daily') else 'batch'
        about = form.get('about') if form.get('about') in ABOUT else 'mine'
        with STORE.tx(write=True) as c:
            d = load_people(c, board)
            p = d['people'].get(tok['h'])
            if p:
                (p.get('pending') or {}).pop(rid, None)
                if rid not in p.setdefault('rids', []):
                    p['rids'].append(rid)
                p['confirmedAt'] = now_ms()
                save_people(c, board, d)
                prefs = load_prefs(c, board)
                prefs[tok['h']] = {'every': every, 'about': about, 'at': now_ms()}
                save_prefs(c, board, prefs)
        if not p:
            return self._send_html(404, notice_page(
                'This sign-up was withdrawn',
                'The address was removed before it was confirmed, so there is '
                'nothing to confirm.'))

        self._send_html(200, notice_page(
            'You are in',
            '%s. Every email has a link to change that, or stop.'
            % choices_said(every, about, True),
            (settings_link_for(board, tok['h'], tok.get('m') or ''), 'Change it now')))

    # -- the page's side: sign up, ask where it stands, stop ---------------------

    def _reviewer(self, body, d):
        """The browser's reviewer id, if this browser holds its key.

        The id goes on every note, where anyone can read it. The key never
        leaves the browser except to here, and the first key to claim an id
        keeps it, so copying an id off a note gets nobody anywhere."""
        rid, key = body.get('id'), body.get('key')
        if not isinstance(rid, str) or not RID_RE.match(rid) \
                or not isinstance(key, str) or not RID_RE.match(key):
            return None, 'bad reviewer id'
        held = d['ids'].get(rid)
        if held and not hmac.compare_digest(held, key_hash(key)):
            return None, 'that reviewer id belongs to another browser'
        return rid, None

    def _signup(self, board):
        body = _read_json(self, cap=4096)
        if body is None:
            return self._send(400, {'ok': False, 'error': 'not json'})
        if not signup_enabled(board):
            return self._send(503, {'ok': False, 'error': 'email is not set up for this board'})
        address = body.get('email')
        if not isinstance(address, str) or len(address) > 254 or not EMAIL_RE.match(address.strip()):
            return self._send(400, {'ok': False, 'error': 'that does not look like an email address'})
        address = address.strip()
        h = email_hash(address)

        with STORE.tx(write=True) as c:
            reply = self._signup_in(c, board, body, address, h)
        self._send(*reply)

    def _signup_in(self, c, board, body, address, h):
        """The sign-up itself, inside the write transaction. (status, answer)."""
        d = load_people(c, board)
        rid, why = self._reviewer(body, d)
        if not rid:
            return 403, {'ok': False, 'error': why}
        prune_people(d)
        p = d['people'].get(h)
        if p and rid in p.get('rids', []):
            return 200, {'ok': True, 'state': 'confirmed', 'to': mask(address)}

        if not p:
            now = now_ms()
            recent = [t for t in SIGNUP_TIMES.get(board, []) if now - t < 3600 * 1000]
            if len(recent) >= SIGNUPS_PER_HOUR or len(d['people']) >= MAX_PEOPLE:
                SIGNUP_TIMES[board] = recent
                return 429, {'ok': False, 'error':
                             'too many sign-ups on this board just now, '
                             'try again in a while'}
            recent.append(now)
            SIGNUP_TIMES[board] = recent
            p = d['people'][h] = {'email': address, 'rids': [], 'pending': {}}

        # A browser has one address waiting at a time: asking for a new
        # one withdraws the last, so a typo is fixed by typing it again.
        for other_h, other in d['people'].items():
            if other_h != h:
                (other.get('pending') or {}).pop(rid, None)
        prune_people(d)
        d['people'][h] = p

        # Asked again: the notifier resends when this stamp moves, so it
        # moves only when a resend is reasonable. Too soon, or too often
        # today, and the answer is the same but nothing new goes out.
        now = now_ms()
        day = time.strftime('%Y-%m-%d')
        if p.get('day') != day:
            p['day'], p['asks'] = day, 0
        last = p['pending'].get(rid)
        if (last is None or now - last >= ASK_AGAIN_MS) and p['asks'] < ASKS_PER_DAY:
            p['pending'][rid] = now
            p['asks'] += 1
            d['ids'][rid] = key_hash(body['key'])
        prune_people(d)
        save_people(c, board, d)
        return 200, {'ok': True, 'state': 'pending', 'to': mask(address)}

    def _signup_status(self, board):
        body = _read_json(self, cap=4096)
        if body is None:
            return self._send(400, {'ok': False, 'error': 'not json'})
        if not signup_enabled(board):
            return self._send(200, {'ok': True, 'enabled': False})
        with STORE.tx() as c:
            d = load_people(c, board)
            rid, _ = self._reviewer(body, d)
            state, to, h = 'none', '', None
            if rid:
                for ph, p in d['people'].items():
                    if rid in (p.get('rids') or []):
                        state, to, h = 'confirmed', mask(p['email']), ph
                        break
                    if rid in (p.get('pending') or {}) and state == 'none':
                        state, to = 'pending', mask(p['email'])
            out = {'ok': True, 'enabled': True, 'state': state, 'to': to}
            if h:
                # What the page's Notifications section shows. The same choices
                # the link in every email changes, so the two always agree.
                chosen = load_prefs(c, board).get(h) or {}
                out['every'] = chosen.get('every') if chosen.get('every') in EVERY else 'batch'
                out['about'] = chosen.get('about') if chosen.get('about') in ABOUT else 'mine'
        self._send(200, out)

    def _signup_prefs(self, board):
        """How often and about what, from the page. Only for an address this
        browser has confirmed: holding the key is the page's equivalent of
        holding the link in an email."""
        body = _read_json(self, cap=4096)
        if body is None:
            return self._send(400, {'ok': False, 'error': 'not json'})
        every, about = body.get('every'), body.get('about')
        if every not in EVERY or about not in ABOUT:
            return self._send(400, {'ok': False, 'error': 'every is batch, daily or off; '
                                                          'about is all or mine'})
        with STORE.tx(write=True) as c:
            d = load_people(c, board)
            rid, why = self._reviewer(body, d)
            h = rid and next((ph for ph, p in d['people'].items()
                              if rid in (p.get('rids') or [])), None)
            if h:
                prefs = load_prefs(c, board)
                prefs[h] = {'every': every, 'about': about, 'at': now_ms()}
                save_prefs(c, board, prefs)
        if not rid:
            return self._send(403, {'ok': False, 'error': why})
        if not h:
            return self._send(404, {'ok': False, 'error': 'no confirmed address for this browser'})
        self._send(200, {'ok': True, 'every': every, 'about': about})

    def _signup_forget(self, board):
        """Stop, from the page. Takes this browser off every address it is on,
        and an address nobody else is on goes entirely, preferences and all."""
        body = _read_json(self, cap=4096)
        if body is None:
            return self._send(400, {'ok': False, 'error': 'not json'})
        with STORE.tx(write=True) as c:
            d = load_people(c, board)
            rid, why = self._reviewer(body, d)
            if rid:
                gone = []
                for h, p in list(d['people'].items()):
                    p['rids'] = [r for r in p.get('rids') or [] if r != rid]
                    (p.get('pending') or {}).pop(rid, None)
                    if not p['rids'] and not p.get('pending'):
                        del d['people'][h]
                        gone.append(h)
                save_people(c, board, d)
                if gone:
                    prefs = load_prefs(c, board)
                    for h in gone:
                        prefs.pop(h, None)
                    save_prefs(c, board, prefs)
        if not rid:
            return self._send(403, {'ok': False, 'error': why})
        self._send(200, {'ok': True})

    # -- the notifier's side ------------------------------------------------

    def _email_prefs(self, board):
        if not self._secret_ok():
            return
        with STORE.tx() as c:
            prefs = load_prefs(c, board)
        self._send(200, {'ok': True, 'prefs': prefs})

    def _people(self, board):
        """Who signed up from the page, confirmed or waiting. Reading it is
        also what tells the page a notifier is there to send."""
        if not self._secret_ok():
            return
        NOTIFIER_SEEN[board] = now_ms()
        with STORE.tx() as c:
            d = load_people(c, board)
        prune_people(d)
        self._send(200, {'ok': True, 'people': {
            h: {'email': p['email'], 'rids': p.get('rids') or [], 'pending': p.get('pending') or {}}
            for h, p in d['people'].items()}})

    def _route(self):
        """(board, [rest]) for /<board>/<rest...>, or (None, []).

        Sub-paths under a board, rather than top-level endpoints, because the
        queue and the return leg are both about ONE board's notes and a
        connector wired to the wrong board is a silent, confusing failure."""
        parts = [x for x in self.path.split('?')[0].strip('/').split('/') if x]
        if not parts or parts[0] not in BOARD_IDS:
            return None, []
        return parts[0], parts[1:]

    def do_OPTIONS(self):
        if projectapi.handle(self, 'OPTIONS'):
            return
        self._send(200, {'ok': True})

    # -- what is connected ----------------------------------------------------

    def _connectors_post(self, board):
        if SECRET and not self._secret_ok():
            return
        body = _read_json(self, cap=16 * 1024)
        if body is None or not isinstance(body.get('items'), list):
            return self._send(400, {'ok': False, 'error': 'expected {every, items: [...]}'})
        try:
            every = min(max(int(body.get('every') or 30), 1), 3600)
        except (TypeError, ValueError):
            every = 30
        clean = []
        for it in body['items'][:10]:
            if not isinstance(it, dict):
                continue
            kind, role = str(it.get('kind') or ''), it.get('role')
            target = str(it.get('target') or '')[:80]
            if not CONNECTOR_KIND_RE.match(kind) or role not in CONNECTOR_ROLES:
                return self._send(400, {'ok': False, 'error': 'kind is a short name, role is '
                                                              'issues or messages'})
            # A name somebody recognises, not a link: it is shown to everyone.
            if re.search(r'(?i)\b(?:https?:|javascript:|data:)|//', target):
                return self._send(400, {'ok': False, 'error': 'no links in target'})
            ok = it.get('ok') is not False
            problem = '' if ok else (it.get('problem') if it.get('problem') in CONNECTOR_PROBLEMS
                                     else 'other')
            # Where the connection's own board or repository is, for a link in
            # Settings. Checked like a ticket link: https, on a known tracker.
            url = safe_issue_url(it.get('url') or '')
            clean.append({'kind': kind, 'role': role, 'target': target, 'ok': ok,
                          'problem': problem, 'url': url})
        now = now_ms()
        bid = board_id(board)
        with STORE.tx(write=True) as c:
            known = db.get_doc(c, bid, 'connectors')
            for it in clean:
                if body.get('bye') is True:
                    # Stopped on purpose: off, not a problem.
                    known.pop(it['kind'], None)
                else:
                    known[it['kind']] = dict(it, every=every, seen=now)
            known = {k: v for k, v in known.items()
                     if isinstance(v, dict) and now - (v.get('seen') or 0) < CONNECTOR_FORGET_MS}
            db.put_doc(c, bid, 'connectors', known)
        self._send(200, {'ok': True, 'kinds': [it['kind'] for it in clean]})

    def _connections_get(self, board):
        now = now_ms()
        with STORE.tx() as c:
            known = db.get_doc(c, board_id(board), 'connectors')
            paused = db.get_doc(c, board_id(board), 'paused')
        out = []
        for rec in known.values():
            if not isinstance(rec, dict):
                continue
            age = now - (rec.get('seen') or 0)
            if age >= CONNECTOR_FORGET_MS:
                continue
            # Three intervals of silence, and a few seconds for a slow step.
            every_ms = int(rec.get('every') or 30) * 1000
            quiet = 3 * every_ms + min(5000, every_ms)
            hold = paused.get(rec.get('kind'))
            if age > quiet:
                state = 'stopped'
            elif isinstance(hold, dict):
                state = 'paused'
            else:
                state = 'working' if rec.get('ok') else 'problem'
            row = {'kind': rec.get('kind'), 'role': rec.get('role'),
                   'target': rec.get('target') or '', 'state': state,
                   'problem': rec.get('problem') or '', 'seenAgo': age // 1000,
                   'url': rec.get('url') or '', 'paused': isinstance(hold, dict)}
            if isinstance(hold, dict):
                row['pausedBy'] = hold.get('by') or ''
                row['pausedAgo'] = max(0, now - (hold.get('at') or now)) // 1000
            out.append(row)
        out.sort(key=lambda r: (CONNECTOR_ROLES.index(r['role']) if r['role'] in CONNECTOR_ROLES else 9,
                                r['kind']))
        self._send(200, {'ok': True, 'connections': out})

    def _pause(self, board, kind):
        """Pause or resume one connection for the whole board. Open, like
        everything else a reviewer can do here today, and a far smaller thing
        than Clear finished: nothing is lost, and the other button undoes it.
        Owner-only once there are accounts."""
        body = _read_json(self, cap=4096)
        if body is None or not isinstance(body.get('paused'), bool):
            return self._send(400, {'ok': False, 'error': 'expected {paused: true or false}'})
        by = str(body.get('by') or '')[:60]
        if re.search(r'(?i)\b(?:https?:|javascript:|data:)|//', by):
            return self._send(400, {'ok': False, 'error': 'no links here'})
        bid = board_id(board)
        with STORE.tx(write=True) as c:
            if kind not in db.get_doc(c, bid, 'connectors'):
                reply = 404, {'ok': False, 'error': 'nothing called %s is connected' % kind}
            else:
                paused = db.get_doc(c, bid, 'paused')
                if body['paused']:
                    paused.setdefault(kind, {'at': now_ms(), 'by': by})
                else:
                    paused.pop(kind, None)
                db.put_doc(c, bid, 'paused', paused)
                reply = 200, {'ok': True, 'kind': kind, 'paused': body['paused']}
        self._send(*reply)

    def _is_paused(self, board, kind):
        with STORE.tx() as c:
            return kind in db.get_doc(c, board_id(board), 'paused')

    # -- connectors: claim, filed, done, reopen --------------------------------
    #
    # What files the work reports back here. With NOTES_CONNECTOR_SECRET set,
    # every one of these needs it, because each changes what every reviewer
    # sees; without it they are open, as they were before there was a secret,
    # and the store is only as private as whatever is in front of it.

    def _connector_call(self, board, note_id):
        """The common half: the secret, the body, the caller's name and ref.
        Returns (body, by, ref) or None, having already answered."""
        if SECRET and not self._secret_ok():
            return None
        body = _read_json(self)
        if body is None:
            self._send(400, {'ok': False, 'error': 'not json'})
            return None
        # A name and a reference, not links. Links go in `url`, checked there.
        by = str(body.get('by') or 'connector')[:60]
        ref = str(body.get('ref') or '')[:60]
        if re.search(r'(?i)\b(?:https?:|javascript:|data:)|//', by + ' ' + ref):
            self._send(400, {'ok': False, 'error': 'no links here'})
            return None
        return body, by, ref

    def _ticket_url(self, body):
        """`url` checked, or False having answered 400. '' when none was sent."""
        url = body.get('url') or ''
        if url and not safe_issue_url(url):
            self._send(400, {'ok': False, 'error': 'url must be https and on NOTES_ISSUE_HOSTS'})
            return False
        return url

    def _change_note(self, board, note_id, change):
        """Load, find, change, save, answer: legs.apply, over HTTP."""
        with STORE.tx(write=True) as c:
            reply = legs.apply(c, board_id(board), note_id, change, now_ms())
        self._send(*reply)

    def _claim(self, board, note_id):
        """Take a note off the queue for CLAIM_LEASE, before filing it. A lease,
        not a lock: a connector that dies mid-flight releases it by not
        finishing, and its own check for an existing ticket stops a second."""
        got = self._connector_call(board, note_id)
        if not got:
            return
        _, by, _ = got
        if self._is_paused(board, by):
            # Paused from Settings: the note waits on the board for it.
            return self._send(409, {'ok': False, 'error': 'paused'})
        self._change_note(board, note_id, legs.claim_change(by, now_ms(), CLAIM_LEASE_MS))

    def _filed(self, board, note_id):
        """The ticket exists. The note keeps its status: raised is not fixed."""
        got = self._connector_call(board, note_id)
        if not got:
            return
        body, by, ref = got
        url = self._ticket_url(body)
        if url is False:
            return
        ext = str(body.get('ext') or '')
        if ext and not EXT_RE.match(ext):
            self._send(400, {'ok': False, 'error': 'ext is the tracker id, letters and digits'})
            return
        if not ref:
            self._send(400, {'ok': False, 'error': 'ref is required'})
            return
        self._change_note(board, note_id, legs.filed_change(by, ref, url, ext, now_ms()))

    def _close(self, board, note_id):
        """Mark one note done, from the outside: the ticket was closed, or the
        work reported itself finished. The other half of the loop."""
        got = self._connector_call(board, note_id)
        if not got:
            return
        body, by, ref = got
        url = self._ticket_url(body)
        if url is False:
            return
        # `reply`: optional, what was done, in a sentence, for the reviewer
        # to read on the note. Plain text; links are fine here, as words.
        reply = body.get('reply')
        if reply is not None and not isinstance(reply, str):
            self._send(400, {'ok': False, 'error': 'reply is text'})
            return
        self._change_note(board, note_id, legs.done_change(by, ref, url, now_ms(),
                                                           legs.clean_reply(reply)))

    def _reopen(self, board, note_id):
        """The ticket was reopened, so the note is open again. Only a note this
        loop closed: one a reviewer marked done by hand is theirs to reopen."""
        got = self._connector_call(board, note_id)
        if not got:
            return
        _, by, _ = got
        self._change_note(board, note_id, legs.reopen_change(by, now_ms()))

    def do_GET(self):
        if dashboard.handle(self, 'GET') or projectapi.handle(self, 'GET'):
            return
        p = self.path.split('?')[0].strip('/')
        if p == 'health':
            # It used to answer out of a dict filled once at startup, which made
            # it a liveness check wearing a health check's name: a store whose
            # database had become unreadable still said ok, and both the deploy
            # gate and the uptime monitor believed it. Touch the thing that can
            # actually be broken, and cheaply -- one indexed count, no scan.
            try:
                with STORE.tx() as c:
                    c.execute('SELECT COUNT(*) FROM boards').fetchone()
            except Exception as e:
                self._send(503, {'ok': False, 'error': 'store unreadable',
                                 'kind': e.__class__.__name__})
                return
            # The names only to a request from this machine (the deploy's
            # check, a test): to anybody else they are a list of what to try.
            here = self.client_address[0] in ('127.0.0.1', '::1')
            self._send(200, {'ok': True, 'boards': list(BOARD_IDS)} if here else {'ok': True})
            return

        board, rest = self._route()
        if not board:
            self._send(404, {'ok': False, 'error': 'no such board'})
            return

        # THE QUEUE. Pull mode, per the connector contract: this service never
        # calls out, and whatever files the work polls here and keeps its own
        # credentials on its own side of the network. See the README.
        #
        # It returns the WHOLE note rather than a summary, because the caller is
        # usually an agent that has to find the thing in the source, and the
        # fields that let it do that (`target`, `build`, `screen`) are exactly
        # the ones a summary would drop.
        if rest == ['issues']:
            bid = board_id(board)
            with STORE.tx() as c:
                rev, notes = db.board_rev(c, bid), db.notes(c, bid)
            want = []
            for n in notes:
                iss = n.get('issue')
                if not isinstance(iss, dict):
                    continue
                if iss.get('state') == 'requested':
                    want.append(n)
                elif iss.get('state') == 'claimed' and \
                        now_ms() - (iss.get('claimedAt') or 0) >= CLAIM_LEASE_MS:
                    # Offered again: the connector that took it never came back.
                    want.append(n)
            self._send(200, {'ok': True, 'rev': rev, 'issues': want})
            return

        if rest == ['email']:
            self._email_get(board)
            return

        if rest == ['confirm']:
            self._confirm_get(board)
            return

        if rest == ['email-prefs']:
            self._email_prefs(board)
            return

        if rest == ['people']:
            self._people(board)
            return

        if rest == ['connections']:
            self._connections_get(board)
            return

        if rest:
            self._send(404, {'ok': False, 'error': 'no such endpoint'})
            return

        # ?rev=N lets the ten-second poll cost one small response instead of
        # the whole board. The client already has everything up to N.
        want = None
        if '?' in self.path:
            for part in self.path.split('?', 1)[1].split('&'):
                if part.startswith('rev='):
                    try:
                        want = int(part[4:])
                    except ValueError:
                        pass

        bid = board_id(board)
        with STORE.tx() as c:
            rev = db.board_rev(c, bid)
            if want is not None and want == rev:
                reply = {'ok': True, 'rev': rev, 'changed': False}
            else:
                reply = {'ok': True, 'rev': rev, 'changed': True,
                         'notes': db.notes(c, bid), 'deleted': db.tombstones(c, bid)}
        self._send(200, reply)

    def do_POST(self):
        if dashboard.handle(self, 'POST') or projectapi.handle(self, 'POST'):
            return
        board, rest = self._route()
        if not board:
            self._send(404, {'ok': False, 'error': 'no such board'})
            return

        # THE RETURN LEG. Whoever closed the work says so; nothing here polls a
        # tracker to find out, because the tracker this was built against could
        # not answer. Idempotent, and it bumps `updated` so it WINS the merge
        # against a browser still holding the note as open.
        if len(rest) == 3 and rest[0] == 'notes':
            leg = {'claim': self._claim, 'filed': self._filed,
                   'done': self._close, 'reopen': self._reopen}.get(rest[2])
            if leg:
                leg(board, rest[1])
                return

        if rest == ['email']:
            self._email_post(board)
            return

        if rest == ['confirm']:
            self._confirm_post(board)
            return

        if rest == ['signup']:
            self._signup(board)
            return

        if rest == ['signup', 'status']:
            self._signup_status(board)
            return

        if rest == ['signup', 'forget']:
            self._signup_forget(board)
            return

        if rest == ['signup', 'prefs']:
            self._signup_prefs(board)
            return

        if rest == ['connectors']:
            self._connectors_post(board)
            return

        if len(rest) == 3 and rest[0] == 'connections' and rest[2] == 'pause' \
                and CONNECTOR_KIND_RE.match(rest[1]):
            self._pause(board, rest[1])
            return

        if rest:
            self._send(404, {'ok': False, 'error': 'no such endpoint'})
            return

        try:
            length = int(self.headers.get('Content-Length') or 0)
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_BODY:
            self._send(413, {'ok': False, 'error': 'body missing or too large'})
            return
        try:
            incoming = json.loads(self.rfile.read(length).decode('utf-8'))
        except (ValueError, UnicodeDecodeError):
            self._send(400, {'ok': False, 'error': 'not json'})
            return
        if not isinstance(incoming, dict):
            self._send(400, {'ok': False, 'error': 'expected an object'})
            return

        bid = board_id(board)
        with STORE.tx(write=True) as c:
            rev = db.bump(c, bid, now_ms()) if merge(c, bid, incoming) else db.board_rev(c, bid)
            # The full merged board goes back in the same round trip, so a
            # client that has just pushed is immediately correct rather than
            # waiting for its next poll to find out what everyone else said.
            reply = {'ok': True, 'rev': rev, 'changed': True,
                     'notes': db.notes(c, bid), 'deleted': db.tombstones(c, bid)}
        self._send(200, reply)


def _read_json(handler, cap=64 * 1024):
    try:
        length = int(handler.headers.get('Content-Length') or 0)
    except ValueError:
        return None
    if length <= 0:
        return {}
    if length > cap:
        return None
    try:
        obj = json.loads(handler.rfile.read(length).decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return None
    return obj if isinstance(obj, dict) else None


# ---- starting up ---------------------------------------------------------------

def _read_file(path):
    """(exists, dict or None). None for a file that is there but unreadable."""
    try:
        with open(path, 'r', encoding='utf-8') as f:
            d = json.load(f)
    except FileNotFoundError:
        return False, None
    except (OSError, ValueError):
        return True, None
    return True, (d if isinstance(d, dict) else None)


def import_json_board(c, board, bid):
    """Bring in a board the store kept as `<board>.json` before it had a
    database, with its `.email.json` and `.people.json`. Once per board, and only
    into a board that is still empty, so nothing already in the database is ever
    overwritten. The files stay where they are.

    A file that is there but cannot be read is NOT skipped quietly, and the
    board is not marked imported: starting empty would look exactly like the
    notes going missing. It says so, and the next start tries again."""
    if db.meta_get(c, 'imported:' + board):
        return None
    base = os.path.join(DATA, board)
    found = {k: _read_file(base + k) for k in ('.json', '.email.json', '.people.json')}
    if not any(exists for exists, _ in found.values()):
        return None
    bad = [board + k for k, (exists, d) in found.items() if exists and d is None]
    if bad:
        return 'NOT imported %s: %s could not be read. Fix or remove it, and restart.' \
               % (board, ', '.join(bad))
    if db.board_rev(c, bid) or db.note_stamps(c, bid):
        return 'NOT imported %s.json: the board already has notes in the database.' % board

    state = found['.json'][1] or {}
    count = 0
    seen = set()
    for raw in state.get('notes') if isinstance(state.get('notes'), list) else []:
        n = clean_note(raw)
        if n is None or n['id'] in seen:
            continue
        seen.add(n['id'])
        db.insert_note(c, bid, n)
        count += 1
    deleted = state.get('deleted') if isinstance(state.get('deleted'), dict) else {}
    for nid, at in deleted.items():
        if isinstance(nid, str) and ID_RE.match(nid) and isinstance(at, (int, float)):
            db.set_tombstone(c, bid, nid, at)
    rev = state.get('rev') if isinstance(state.get('rev'), int) else 0
    stamp = state.get('updated') if isinstance(state.get('updated'), (int, float)) else 0
    # One past the old rev, so every open tab that polled the old store with
    # ?rev=N takes the board once more rather than trusting a copy from before
    # the move, and no tab ever sees the rev go backwards.
    db.set_board_stamp(c, bid, rev + 1 if count or deleted else rev, int(stamp))
    for suffix, name in (('.email.json', 'email'), ('.people.json', 'people')):
        if found[suffix][1]:
            db.put_doc(c, bid, name, found[suffix][1])
    db.meta_set(c, 'imported:' + board, now_ms())
    return 'imported %s.json: %d notes, %d deleted. The file is left in place.' \
           % (board, count, len(deleted))


def open_store():
    """Open the database, make the boards NOTES_BOARDS names, bring in any
    boards written before there was a database. Returns what it did, in words."""
    global STORE, MAILER
    said = []
    for name in BOARDS:
        if not BOARD_RE.match(name) or name in RESERVED:
            raise SystemExit('NOTES_BOARDS: %r is not a board name. Letters, digits, '
                             '- and _, up to 64, and not %s.' % (name, ', '.join(RESERVED)))
    STORE = db.Database(DB_PATH)
    with STORE.tx(write=True) as c:
        # What signs this server's forms. Made once and kept with the data, so
        # a restart does not expire every open page.
        key = db.meta_get(c, 'server_key')
        if not key:
            key = os.urandom(32).hex()
            db.meta_set(c, 'server_key', key)
        project = db.ensure_project(c, 'default', 'Default', now_ms())
        for name in BOARDS:
            db.ensure_board(c, project, name, now_ms())
        ids = db.boards(c)
        for name, bid in ids.items():
            line = import_json_board(c, name, bid)
            if line:
                said.append(line)
    BOARD_IDS.clear()
    BOARD_IDS.update(ids)
    MAILER = mail.Mailer(DATA)
    vault_key = vault.load_key(os.path.dirname(os.path.abspath(DB_PATH)))
    connections.setup(STORE, vault_key, safe_issue_url, CLAIM_LEASE_MS, MAILER,
                      os.path.dirname(os.path.abspath(DB_PATH)), dashboard.public_address, bytes.fromhex(key))
    dashboard.setup(STORE, MAILER, bytes.fromhex(key), PORT, vault_key)
    said.append('accounts: %s' % MAILER.describe())
    said.append(projectapi.setup(STORE, merge, MAX_BODY, MAILER, dashboard.public_address, bytes.fromhex(key)))
    return said


class Server(ThreadingHTTPServer):
    """A thread per connection, up to MAX_CONNECTIONS. One past that is closed
    at once rather than queued, so a flood costs the server nothing but the
    refusals, and the people already connected are still answered."""
    daemon_threads = True

    def __init__(self, *a, **kw):
        self.slots = threading.BoundedSemaphore(MAX_CONNECTIONS)
        super().__init__(*a, **kw)

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


def main():
    if sys.argv[1:2] == ['backup']:
        if len(sys.argv) != 3:
            raise SystemExit('usage: python3 server.py backup <file to write>')
        if not os.path.exists(DB_PATH):
            raise SystemExit('There is no database at %s to back up. Set NOTES_DATA to the '
                             'folder the store runs with.' % DB_PATH)
        try:
            db.Database(DB_PATH).backup(sys.argv[2])
        except (FileExistsError, db.NewerDatabase) as e:
            raise SystemExit(str(e))
        print('backed up %s to %s' % (DB_PATH, sys.argv[2]))
        return
    try:
        said = open_store()
    except db.NewerDatabase as e:
        raise SystemExit(str(e))
    for line in said:
        print(line, flush=True)
    print('sign-up: %s' % accounts.describe_signup(), flush=True)
    if BOARDS and not SECRET:
        print('warning: boards %s are open to anybody who can reach this server, '
              'with no sign-in, and so are their connector endpoints (NOTES_CONNECTOR_SECRET '
              'is not set). Keep it behind a lock of its own, or leave NOTES_BOARDS unset.'
              % ', '.join(BOARDS), flush=True)
    srv = Server((HOST, PORT), Handler)
    print('listening on %s:%d' % (HOST, PORT), flush=True)
    if HOST not in ('127.0.0.1', '::1', 'localhost') and not IN_CONTAINER:
        print('warning: listening on %s, so other machines can reach this server '
              'directly, without HTTPS. Put a proxy with HTTPS in front and set NOTES_HOST=127.0.0.1.'
              % HOST, flush=True)
    connections.start()
    print('notefix store on :%d, database %s, boards: %s'
          % (PORT, DB_PATH, ', '.join(BOARD_IDS)), flush=True)
    srv.serve_forever()


if __name__ == '__main__':
    main()
