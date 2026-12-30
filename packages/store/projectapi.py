"""
A project's notes, for the tag on the customer's site.

    <script src="https://notefix.app/v1/notefix-embed.js" data-project="acme-website"></script>

The tag loads the layer from /v1/ on this server, and the layer keeps its
notes under /api/p/<project>/<board>. The board is the page, as before; it is
made the first time somebody leaves a note on it.

ONLY FROM THE PROJECT'S OWN SITES. Every answer names the one origin it is for
(Access-Control-Allow-Origin), and a request from any other origin is refused.
So the tag copied onto somebody else's site shows nothing and saves nothing.
This keeps other websites out; it is not a password, and the plan's roles
(milestone 4) are what decide who may change what.

GUESTS AND PEOPLE WHO SIGNED IN. Somebody who signed in (the popup, in
dashboard.py) sends a token, and a note they write carries `account`, which
only the server sets: a note can say who wrote it only if that person's token
sent it, and once said it cannot be changed by anybody else's copy.

Anybody else on the site is a guest, if the project allows guests (the owner's
choice, on by default). A guest is a browser: the layer sends its reviewer id
and key (X-Notefix-Reviewer), and the first key seen with an id keeps it. That
is what makes "their own notes" mean something:

    members    change anything, and create issues
    guests     write notes; change and delete only their own; agree or not on
               anybody's; create issues only if the owner allows it

Refused changes are not errors. The note is written back as it was, stamped
newer, so the guest's own browser takes the server's copy and puts it back.
"""

import hmac
import html
import json
import mimetypes
import os
import re
import time
import traceback

import accounts
import db
import mail

STORE = None
MERGE = None
MAX_BODY = 0
MAILER = None
PUBLIC = None
ASKS = accounts.Limiter()
ASK_EVERY_MS = 12 * 60 * 60 * 1000
SERVER_KEY = b''
GUESTS_PER_PROJECT = int(os.environ.get('NOTEFIX_GUESTS_PER_PROJECT', '20000'))
# Giving an address makes this server send an email, which is what gets a form
# abused: so many new addresses an hour per project, and one address is asked
# at most every few minutes and a few times a day.
SIGNUPS_PER_HOUR = int(os.environ.get('NOTES_SIGNUPS_PER_HOUR', '30'))
ASK_AGAIN_MS = 5 * 60 * 1000
ASKS_PER_DAY = 5
CONFIRM_TTL_MS = 7 * 24 * 60 * 60 * 1000
BOARDS_PER_PROJECT = int(os.environ.get('NOTEFIX_BOARDS_PER_PROJECT', '500'))
BOARD_RE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$')

# How fast notes may arrive, measured in bytes rather than in requests.
#
# Nothing limited this path at all. Anyone who can load a guest project's page
# can write to it -- that is the point of guests -- and the only ceilings were
# per-board note counts, which bound how much is KEPT and say nothing about how
# fast somebody can push. Every project shares one database on one volume, so a
# board being filled is not one customer's problem, it is everybody's writes
# stopping when the disk does.
#
# Counted per reviewer and per address, in 64KB units, over ten minutes. An
# ordinary review is a few kilobytes a time and will never come near it; a
# screenshot is a couple of hundred KB and a person might send a handful. Somebody
# feeding megabytes in a loop runs out in under a minute, and the honest failure
# is a 429 that says to wait, not a silent drop.
WRITES = accounts.Limiter()
WRITE_UNIT = 64 * 1024
WRITE_WINDOW_MS = 10 * 60 * 1000
WRITE_UNITS_PER_REVIEWER = int(os.environ.get('NOTEFIX_WRITE_BUDGET', '320'))    # ~20MB / 10 min
WRITE_UNITS_PER_IP = int(os.environ.get('NOTEFIX_WRITE_BUDGET_IP', '1600'))      # ~100MB / 10 min


def _writer_ip(h):
    """The address a write came from, on the same terms as everywhere else:
    believed from a header only behind a proxy the operator said to trust."""
    return accounts.client_ip(h)


HERE = os.path.dirname(os.path.abspath(__file__))
EMBED_FILES = ('notefix-embed.js', 'notefix-embed.css', 'notefix.js', 'notefix.css')


def _find_embed():
    """{file: path}. Where the four files are depends on how this was installed:
    the repository, the unzipped download, or the Docker image."""
    wanted = os.environ.get('NOTEFIX_EMBED_DIR')
    places = [wanted] if wanted else [
        os.path.join(HERE, 'embed'),                       # the Docker image
        os.path.join(HERE, '..', 'notefix'),               # the download
        os.path.join(HERE, '..', 'embed'),                 # the repository...
        os.path.join(HERE, '..', 'layer'),                 # ...which keeps the layer apart
    ]
    found = {}
    for place in places:
        for name in EMBED_FILES:
            path = os.path.join(place, name)
            if name not in found and os.path.isfile(path):
                found[name] = os.path.abspath(path)
    return found


EMBED = {}


def setup(store, merge, max_body, mailer=None, public=None, server_key=b''):
    global STORE, MERGE, MAX_BODY, MAILER, PUBLIC, SERVER_KEY
    STORE, MERGE, MAX_BODY, MAILER, PUBLIC, SERVER_KEY = store, merge, max_body, mailer, public, server_key
    EMBED.clear()
    EMBED.update(_find_embed())
    missing = [n for n in EMBED_FILES if n not in EMBED]
    return ('embed: files not found (%s); set NOTEFIX_EMBED_DIR' % ', '.join(missing)) if missing \
        else 'embed: served from %s' % os.path.dirname(EMBED['notefix-embed.js'])


def now_ms():
    return int(time.time() * 1000)


def handle(h, method):
    path = h.path.split('?')[0]
    # /v1/: the tag's own address, and the version of what it expects from
    # this server. Not /embed/, which is a board name somebody already uses.
    if path.startswith('/v1/'):
        if method == 'GET':
            _embed(h, path[len('/v1/'):])
        else:
            _take_body(h, 64 * 1024)
            _json(h, 405, {'ok': False, 'error': 'GET only'})
        return True
    if not path.startswith('/api/p/'):
        return False
    parts = [p for p in path[len('/api/p/'):].split('/') if p]
    try:
        _api(h, method, parts)
    except Exception:
        # Same reasoning as the dashboard's: without this the connection is
        # dropped mid-request, and the layer shows "Could not reach the server",
        # which is what it also shows when the server really is unreachable. The
        # note is safe either way -- it is in localStorage and will go up on the
        # next sync -- but the two failures need to be told apart from outside.
        traceback.print_exc()
        try:
            _json(h, 500, {'ok': False, 'error': 'something went wrong on the server'},
                  (h.headers.get('Origin') or '').replace('\r', '').replace('\n', '') or None)
        except Exception:
            pass
    return True


def _embed(h, name):
    src = EMBED.get(name)
    if not src:
        return _json(h, 404, {'ok': False, 'error': 'no such file'})
    with open(src, 'rb') as f:
        data = f.read()
    h.send_response(200)
    h.send_header('Content-Type', (mimetypes.guess_type(name)[0] or 'application/octet-stream')
                  + '; charset=utf-8')
    h.send_header('Content-Length', str(len(data)))
    # Short, so an update reaches every site within minutes; the tag adds the
    # version to what it loads after itself.
    h.send_header('Cache-Control', 'public, max-age=300')
    h.send_header('X-Content-Type-Options', 'nosniff')
    h.send_header('Cross-Origin-Resource-Policy', 'cross-origin')
    # The same four public files for everybody. The layer reads its own
    # stylesheet back to draw the picture on a new note, and without this the
    # marker in that picture has no style.
    h.send_header('Access-Control-Allow-Origin', '*')
    h.end_headers()
    h.wfile.write(data)


def _json(h, code, obj, origin=None):
    body = json.dumps(obj).encode('utf-8')
    h.send_response(code)
    h.send_header('Content-Type', 'application/json; charset=utf-8')
    h.send_header('Content-Length', str(len(body)))
    h.send_header('Cache-Control', 'no-store')
    h.send_header('X-Content-Type-Options', 'nosniff')
    if origin:
        # Whatever is echoed here came from a request header, and send_header
        # does no checking at all: it formats "name: value\r\n" and encodes it.
        # A header value carrying a folded line (CRLF then whitespace) survives
        # Python's own parser and is written back out verbatim, which is a
        # header somebody else chose sitting in our response. One strip closes
        # it, and no legitimate origin has a newline in it.
        origin = str(origin).replace('\r', '').replace('\n', '')
        h.send_header('Access-Control-Allow-Origin', origin)
        h.send_header('Access-Control-Allow-Headers', 'Content-Type, Authorization, X-Notefix-Reviewer')
        h.send_header('Access-Control-Allow-Methods', 'GET, POST, OPTIONS')
        h.send_header('Access-Control-Max-Age', '600')
        h.send_header('Vary', 'Origin')
    h.end_headers()
    if h.command != 'HEAD':
        h.wfile.write(body)


def _take_body(h, cap):
    """Read the whole body, always, before anything is answered. A body left
    unread stays in the connection and becomes the start of the next request
    on it, which a browser then retries: that is how one refused POST once sent
    the same sign-in email five times. (raw bytes, or None if too large.)"""
    try:
        length = max(0, int(h.headers.get('Content-Length') or 0))
    except ValueError:
        length = 0
    if length > cap:
        h.close_connection = True
        return None
    return h.rfile.read(length) if length else b''


def _parse(raw):
    if not raw:
        return None
    try:
        obj = json.loads(raw.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return None
    return obj if isinstance(obj, dict) else None


def _api(h, method, parts):
    origin = h.headers.get('Origin') or ''
    project, allowed, raw = None, False, b''
    if parts:
        with STORE.tx() as c:
            project = db.project_by_slug(c, parts[0])
            allowed = bool(project) and bool(origin) and db.site_allowed(c, project['id'], origin)
    if not project or not allowed:
        # Refused BEFORE the body is read: up to MAX_BODY per request, from
        # anybody, held in memory only to be thrown away, is how a stranger
        # fills the server. The connection is closed instead, so the unread
        # body cannot become the start of the next request on it.
        if method == 'POST':
            h.close_connection = True
    elif method == 'POST':
        raw = _take_body(h, MAX_BODY)
    if not parts:
        return _json(h, 404, {'ok': False, 'error': 'no project'})
    if not allowed:
        # One answer for "no such project" and "not this site", so it tells a
        # stranger nothing. Readable by the page (Allow-Origin), so the tag can
        # say in the console exactly what to fix rather than "failed to fetch".
        return _json(h, 403, {'ok': False, 'error': 'this site is not one of the project\'s sites'},
                     origin or None)
    if method == 'OPTIONS':
        return _json(h, 200, {'ok': True}, origin)

    auth = h.headers.get('Authorization') or ''
    tok = auth[7:] if auth.startswith('Bearer ') else ''
    who = accounts.site_account(STORE, tok, project['id'], origin, now_ms()) if tok else None
    role = None
    if who:
        with STORE.tx() as c:
            role = db.role_in(c, project['id'], who['id'])
    member = bool(role)
    rest = parts[1:]

    if not rest:
        if method != 'GET':
            return _json(h, 405, {'ok': False, 'error': 'GET only'}, origin)
        you = None
        if who:
            you = {'id': who['id'], 'name': who['name'], 'email': who['email'], 'member': member,
                   'owner': role == 'owner'}
            if member:
                # Who to ask, for somebody on the team: never shown to a guest.
                with STORE.tx() as c:
                    you['owners'] = [m['name'] or m['email'] for m in db.owners_of(c, project['id'])]
        with STORE.tx() as c:
            # So a browser that signed in, or left notes, under an address the
            # owner has since changed carries on under the new one.
            was = db.old_slugs_of(c, project['id'])[:10]
        return _json(h, 200, {'ok': True, 'project': project['name'], 'slug': project['slug'], 'you': you,
                              'guests': project['guests'], 'guestIssues': project['guest_issues'],
                              'pictures': project['pictures'],
                              'was': was}, origin)

    if rest == ['signout'] and method == 'POST':
        accounts.drop_site_token(STORE, tok)
        return _json(h, 200, {'ok': True}, origin)

    board = rest[0]
    if not BOARD_RE.match(board):
        return _json(h, 404, {'ok': False, 'error': 'no such board'}, origin)

    if rest[1:] == ['claim'] and method == 'POST':
        return _claim(h, project, who, raw, origin)
    if not member and not project['guests']:
        # Members only. Said plainly, so the tag can offer to sign in.
        if rest[1:2] == ['signup']:
            return _json(h, 200, {'ok': True, 'enabled': False}, origin)
        return _json(h, 401, {'ok': False, 'error': 'only members of this project can see its notes',
                              'membersOnly': True}, origin)
    if rest[1:2] == ['signup'] and method == 'POST':
        return _signup(h, project, member, rest[2:], raw, origin)
    if rest[1:] == ['ask'] and method == 'POST':
        return _ask(h, project, who, role, board, origin)
    if rest[1:] == ['connections'] and method == 'GET':
        return _json(h, 200, {'ok': True, 'connections': connections_for(project['id'])}, origin)
    if len(rest) == 4 and rest[1] == 'connections' and rest[3] == 'pause' and method == 'POST':
        # Members only: a guest on the site does not stop the team's tracker.
        if not member:
            return _json(h, 403, {'ok': False, 'error': 'only members of the project can pause it'}, origin)
        body = _parse(raw) or {}
        if not isinstance(body.get('paused'), bool):
            return _json(h, 400, {'ok': False, 'error': 'expected {paused: true or false}'}, origin)
        with STORE.tx(write=True) as c:
            conn = db.connection(c, project['id'], rest[2])
            if not conn or conn['state'] not in ('on', 'paused'):
                return _json(h, 404, {'ok': False, 'error': 'nothing called %s is connected' % rest[2]}, origin)
            db.set_connection_state(c, project['id'], rest[2], 'paused' if body['paused'] else 'on',
                                    who['name'] or who['email'], now_ms())
        return _json(h, 200, {'ok': True, 'kind': rest[2], 'paused': body['paused']}, origin)
    if rest[1:]:
        return _json(h, 404, {'ok': False, 'error': 'no such endpoint'}, origin)

    if method == 'GET':
        want = h.path.split('rev=', 1)[1].split('&')[0] if 'rev=' in h.path else None
        with STORE.tx() as c:
            bid = db.board_of(c, project['id'], board)
            if bid is None:
                return _json(h, 200, {'ok': True, 'rev': 0, 'changed': True, 'notes': [], 'deleted': {}},
                             origin)
            rev = db.board_rev(c, bid)
            if want is not None and want == str(rev):
                reply = {'ok': True, 'rev': rev, 'changed': False}
            else:
                reply = {'ok': True, 'rev': rev, 'changed': True,
                         'notes': db.notes(c, bid), 'deleted': db.tombstones(c, bid)}
        return _json(h, 200, reply, origin)

    if method != 'POST':
        return _json(h, 405, {'ok': False, 'error': 'GET or POST'}, origin)
    incoming = _parse(raw)
    if incoming is None:
        return _json(h, 400, {'ok': False, 'error': 'expected a JSON object, not too large'}, origin)

    now = now_ms()
    rid, key = reviewer(h)

    # Members are people who signed in and whom an owner let in; guests are
    # anyone who can open the page. The budget is for the second kind, and it is
    # charged before the write transaction so that a refusal costs no lock.
    if not member:
        units = (len(raw) + WRITE_UNIT - 1) // WRITE_UNIT
        who_pays = 'w:%s:%s' % (project['id'], rid or _writer_ip(h))
        if not WRITES.spend(who_pays, units, WRITE_UNITS_PER_REVIEWER, WRITE_WINDOW_MS, now) or \
           not WRITES.spend('wip:' + _writer_ip(h), units, WRITE_UNITS_PER_IP, WRITE_WINDOW_MS, now):
            return _json(h, 429, {'ok': False, 'error': 'that is a lot of notes at once. '
                                  'Wait a few minutes and this will go through.'}, origin)

    with STORE.tx(write=True) as c:
        # A guest proves which browser it is before it writes anything. The
        # layer always sends it; only something else would not.
        mine_id = proven(c, project['id'], rid, key, now, bind=True) if not member else rid
        if not member and not mine_id:
            return _json(h, 403, {'ok': False, 'error': 'this browser\'s reviewer id belongs to another browser, '
                                  'or none was sent', 'reviewer': False}, origin)
        bid = db.board_of(c, project['id'], board)
        if bid is None:
            if db.board_count(c, project['id']) >= BOARDS_PER_PROJECT:
                return _json(h, 409, {'ok': False, 'error': 'this project has as many boards as it can'},
                             origin)
            bid, _ = db.ensure_board(c, project['id'], board, now)

        def owns(stored):
            said = stored.get('account')
            if isinstance(said, dict):
                return bool(who) and said.get('id') == who['id']
            return bool(mine_id) and stored.get('byId') == mine_id

        def vet(n, old):
            """Who wrote it, as only the server may say; and for a guest, only
            what a guest may change."""
            if not member:
                if old is not None and not owns(old):
                    # Somebody else's note: nothing but their own agreement.
                    theirs = [a for a in (n.get('agreed') or []) if isinstance(a, dict) and a.get('id') == mine_id]
                    kept = [a for a in (old.get('agreed') or []) if not (isinstance(a, dict) and a.get('id') == mine_id)]
                    stamp = n['updated']
                    n.clear()
                    n.update(old)
                    n['agreed'] = kept + theirs[:1]
                    n['updated'] = stamp + 1
                    return
                if old is None:
                    n['byId'] = mine_id
                before = old.get('issue') if old else None
                wants = n.get('issue')
                if isinstance(before, dict):
                    n['issue'] = before
                elif project['guest_issues'] and isinstance(wants, dict) and wants.get('state') == 'requested':
                    # Allowed to ask for one, and nothing else: the tracker
                    # says filed and done, not the guest.
                    n['issue'] = {'ref': 'QUEUED', 'state': 'requested', 'at': now,
                                  'to': str(wants.get('to') or '')[:20]}
                    if not n['issue']['to']:
                        del n['issue']['to']
                else:
                    n.pop('issue', None)
            said = old.get('account') if old else None
            if isinstance(said, dict):
                n['account'] = said
            elif who and isinstance(n.get('account'), dict) and n['account'].get('id') == who['id']:
                n['account'] = {'id': who['id'], 'name': who['name']}
            else:
                n.pop('account', None)

        may_delete = None if member else owns
        rev = db.bump(c, bid, now) if MERGE(c, bid, incoming, vet, may_delete) else db.board_rev(c, bid)
        reply = {'ok': True, 'rev': rev, 'changed': True,
                 'notes': db.notes(c, bid), 'deleted': db.tombstones(c, bid)}
    return _json(h, 200, reply, origin)


def reviewer(h, body=None):
    """(id, key) this browser says it is, from the header or a JSON body."""
    raw = h.headers.get('X-Notefix-Reviewer') or ''
    rid, _, key = raw.partition('.')
    if not raw and isinstance(body, dict):
        rid, key = body.get('id'), body.get('key')
    ok = isinstance(rid, str) and isinstance(key, str) and \
        accounts.REVIEWER_RE.match(rid) and accounts.REVIEWER_RE.match(key)
    return (rid, key) if ok else (None, None)


def proven(c, project_id, rid, key, now, bind=False):
    """The reviewer id, if this browser holds its key. With `bind`, an id
    never seen before becomes this key's."""
    if not rid:
        return None
    g = db.guest(c, project_id, rid)
    if g is None:
        if not bind or db.guest_count(c, project_id) >= GUESTS_PER_PROJECT:
            return None
        db.add_guest(c, project_id, rid, accounts.reviewer_key_hash(key), now)
        return rid
    return rid if hmac.compare_digest(g['key_hash'], accounts.reviewer_key_hash(key)) else None


def _claim(h, project, who, raw, origin):
    """Notes a guest wrote in this browser, kept under the account that just
    signed in here. `dry` counts them, for the question; without it, they move."""
    if not who:
        return _json(h, 401, {'ok': False, 'error': 'sign in first'}, origin)
    body = _parse(raw) or {}
    rid, key = reviewer(h, body)
    now = now_ms()
    with STORE.tx(write=not body.get('dry')) as c:
        mine = proven(c, project['id'], rid, key, now)
        g = mine and db.guest(c, project['id'], mine)
        if not g or (g['account_id'] and g['account_id'] != who['id']):
            return _json(h, 200, {'ok': True, 'count': 0, 'claimed': False}, origin)
        skip = set(x for x in (body.get('skip') or [])[:20] if isinstance(x, str))
        found = [(bid, n) for bid, n in db.guest_notes(c, project['id'], mine) if n.get('id') not in skip]
        if body.get('dry') or not found:
            return _json(h, 200, {'ok': True, 'count': len(found), 'claimed': False}, origin)
        boards = set()
        for bid, n in found:
            n['account'] = {'id': who['id'], 'name': who['name']}
            if who['name']:
                n['by'] = who['name'][:24]
            n['updated'] = max(now, (n.get('updated') or 0) + 1)
            db.replace_note(c, bid, n)
            boards.add(bid)
        for bid in boards:
            db.bump(c, bid, now)
        db.set_guest_account(c, project['id'], mine, who['id'])
    return _json(h, 200, {'ok': True, 'count': len(found), 'claimed': True}, origin)


def _signup(h, project, member, rest, raw, origin):
    """A guest's email, from the layer's Notifications section: give an
    address (confirmed from the inbox before anything else is sent), ask where
    it stands, change how often, or stop. Members choose theirs in the dashboard."""
    body = _parse(raw)
    if body is None:
        return _json(h, 400, {'ok': False, 'error': 'not json'}, origin)
    if member or not MAILER or not SERVER_KEY:
        return _json(h, 200, {'ok': True, 'enabled': False}, origin)
    what = rest[0] if rest else ''
    rid, key = reviewer(h, body)
    now = now_ms()
    with STORE.tx(write=what != 'status') as c:
        mine = proven(c, project['id'], rid, key, now, bind=what == '')
        if not mine:
            if what == 'status':
                return _json(h, 200, {'ok': True, 'enabled': True, 'state': 'none', 'to': ''}, origin)
            return _json(h, 403, {'ok': False, 'error': 'that reviewer id belongs to another browser'}, origin)
        have = db.guest_email(c, project['id'], mine)

        if what == 'status':
            if not have:
                return _json(h, 200, {'ok': True, 'enabled': True, 'state': 'none', 'to': ''}, origin)
            return _json(h, 200, {'ok': True, 'enabled': True, 'state': 'confirmed' if have['confirmed'] else 'pending',
                                  'to': accounts.mask(have['email']), 'every': have['every'],
                                  'about': have['about']}, origin)
        if what == 'prefs':
            every, about = body.get('every'), body.get('about')
            if every not in ('batch', 'daily', 'off') or about not in ('all', 'mine'):
                return _json(h, 400, {'ok': False, 'error': 'every is batch, daily or off; about is all or mine'},
                             origin)
            if not have or not have['confirmed']:
                return _json(h, 404, {'ok': False, 'error': 'no confirmed address for this browser'}, origin)
            db.set_guest_email_prefs(c, project['id'], mine, every, about)
            return _json(h, 200, {'ok': True, 'every': every, 'about': about}, origin)
        if what == 'forget':
            db.forget_guest_email(c, project['id'], mine)
            return _json(h, 200, {'ok': True}, origin)
        if what:
            return _json(h, 404, {'ok': False, 'error': 'no such endpoint'}, origin)

        address = accounts.clean_email(body.get('email') if isinstance(body.get('email'), str) else '')
        if not address:
            return _json(h, 400, {'ok': False, 'error': 'that does not look like an email address'}, origin)
        if have and have['email'] == address and have['confirmed']:
            return _json(h, 200, {'ok': True, 'state': 'confirmed', 'to': accounts.mask(address)}, origin)
        if not (have and have['email'] == address) and \
                db.guest_emails_since(c, project['id'], now - 3600 * 1000) >= SIGNUPS_PER_HOUR:
            return _json(h, 429, {'ok': False, 'error': 'too many sign-ups on this project just now, '
                                                        'try again in a while'}, origin)
        db.set_guest_email(c, project['id'], mine, address, now)
        have = db.guest_email(c, project['id'], mine)
        asks = have['asks'] if now - have['asked'] < 24 * 3600 * 1000 else 0
        send = now - have['asked'] >= ASK_AGAIN_MS and asks < ASKS_PER_DAY
        if send:
            db.guest_email_asked(c, project['id'], mine, now, asks + 1)
    if send:
        base = PUBLIC() if PUBLIC else ''
        link = '%s/app/guest?t=%s' % (base, accounts.sign(SERVER_KEY, {
            'k': 'confirm', 'p': project['id'], 'r': mine, 'h': accounts.email_hash(address),
            'x': now + CONFIRM_TTL_MS}))
        esc = html.escape
        MAILER.send(address, 'Confirm email about your notes on %s' % project['name'],
                    'Somebody, hopefully you, asked for email when their notes on %s are answered.\n\n'
                    'Confirm it here:\n%s\n\nNothing is sent until you do. If it was not you, ignore '
                    'this email.\n' % (project['name'], link),
                    mail.letter(
                        'Hear about your notes on %s' % esc(project['name']),
                        '<p style="margin:0">Somebody, hopefully you, asked to hear by email when their notes '
                        'on <strong>%s</strong> are answered, filed or finished.</p>' % esc(project['name']),
                        ('Confirm this address', esc(link)),
                        'Nothing is sent until you confirm, and every email after that has a link to stop. '
                        'If it was not you, ignore this one.',
                        preheader='Confirm your address to hear when your notes are answered.',
                        mark_url=(base + '/app/mark.png') if base else ''))
    return _json(h, 200, {'ok': True, 'state': 'pending', 'to': accounts.mask(address)}, origin)


def _ask(h, project, who, role, board, origin):
    """A member pressed Create issue with nothing connected, and asks the owner
    to connect a tracker. One email to the owners, at most twice a day per
    member, with the link that does it."""
    if not role:
        return _json(h, 403, {'ok': False, 'error': 'only members of the project can ask'}, origin)
    if role == 'owner':
        return _json(h, 400, {'ok': False, 'error': 'you are an owner: connect it yourself'}, origin)
    if not MAILER:
        return _json(h, 503, {'ok': False, 'error': 'this server cannot send email'}, origin)
    if not ASKS.allow('%d:%d' % (project['id'], who['id']), 1, ASK_EVERY_MS, now_ms()):
        return _json(h, 200, {'ok': True, 'already': True}, origin)
    with STORE.tx() as c:
        owners = db.owners_of(c, project['id'])
    base = PUBLIC() if PUBLIC else ''
    link = '%s/app/p/%s/connections' % (base, project['slug']) if base else ''
    who_said = who['name'] or who['email']
    subject = '%s asks you to connect a tracker to %s' % (who_said, project['name'])
    text = ('%s pressed Create issue on a note on %s, but no tracker is connected to %s, so there\n'
            'is nowhere to send it.\n\nConnect GitHub, Jira or Trello, in about two minutes:\n%s\n\n'
            'The note is kept, and %s can create the issue once it is connected.\n'
            % (who_said, origin, project['name'], link, who_said))
    esc = html.escape
    body = ('<div style="font:15px/1.5 system-ui,-apple-system,Segoe UI,sans-serif;color:#1d1c1a;max-width:560px">'
            '<p style="margin:0;color:#6b6862">Notefix · %s</p>'
            '<h1 style="font-size:20px;margin:4px 0 12px">%s</h1>'
            '<p><strong>%s</strong> pressed Create issue on a note on %s, but no tracker is connected, so there '
            'is nowhere to send it.</p>%s'
            '<p style="color:#6b6862;font-size:14px">The note is kept, and they can create the issue once it '
            'is connected.</p></div>'
            % (esc(project['name']), esc(subject), esc(who_said), esc(origin),
               ('<p><a href="%s" style="display:inline-block;background:#1d1c1a;color:#fff;text-decoration:none;'
                'font-weight:600;padding:10px 18px;border-radius:9px">Connect a tracker</a></p>' % esc(link))
               if link else ''))
    for m in owners:
        MAILER.send(m['email'], subject, text, body)
    return _json(h, 200, {'ok': True, 'already': False, 'to': [m['name'] or m['email'] for m in owners]}, origin)


def connections_for(project_id):
    """What the page's Settings shows: the category of a problem, never the
    words, which are for the owner in the dashboard."""
    now = now_ms()
    with STORE.tx() as c:
        rows = db.connections_of(c, project_id)
        people = len(db.email_subscribers(c, project_id))
    out = []
    if people:
        # Sent by the server's own mail, so there is nothing to go wrong that
        # the page could help with: it is on for as many people as asked.
        out.append({'kind': 'email', 'role': 'messages', 'target': '1 person' if people == 1 else '%d people' % people,
                    'url': '', 'state': 'working', 'problem': '', 'paused': False, 'every': 60, 'seenAgo': 0})
    for r in rows:
        if r['state'] not in ('on', 'paused'):
            continue
        row = {'kind': r['kind'], 'role': r['role'], 'target': r['target'], 'url': r['url'],
               'state': 'paused' if r['state'] == 'paused' else ('working' if r['ok'] else 'problem'),
               'problem': '' if r['ok'] else (r['problem'] or 'other'),
               'paused': r['state'] == 'paused', 'every': 60,
               'seenAgo': max(0, now - (r['checked'] or now)) // 1000}
        if r['state'] == 'paused':
            row['pausedBy'] = r['paused_by']
            row['pausedAgo'] = max(0, now - (r['paused_at'] or now)) // 1000
        out.append(row)
    return out
