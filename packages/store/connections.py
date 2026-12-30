"""
Trackers connected from the dashboard, run by the server itself.

Self-hosted Notefix used to run each tracker as its own process beside the
store, configured with environment variables. Set up in the dashboard, the
same adapters (packages/connectors/trackers) run here instead, in a worker
thread, with each project's settings kept sealed in the database (vault.py).
The runner's loop is reused whole: claim, check for an existing ticket, file,
report, and look at filed tickets to close and reopen notes. Only the store it
talks to is different: the database, through legs.py, rather than HTTP.

SETUP HELPERS. The dashboard's guided setup asks each tool the questions a
person should not have to answer by typing: which repositories this key can
see, which projects, which boards and lists. They are here, next to the
adapters they borrow `_call` from.
"""

import html
import importlib
import json
import logging
import os
import re
import sys
import threading
import time
import urllib.parse

import accounts
import db
import legs
import oauth
import vault

HERE = os.path.dirname(os.path.abspath(__file__))
for _place in (os.path.join(HERE, 'connectors'), os.path.join(HERE, '..', 'connectors')):
    if os.path.isfile(os.path.join(_place, 'runner.py')):
        sys.path.insert(0, os.path.abspath(_place))
        break

import health as health_mod  # noqa: E402
import notify as notify_mod  # noqa: E402
import runner as runner_mod  # noqa: E402

log = logging.getLogger('notefix.connections')

STORE = None
KEY = b''
SAFE_URL = None
LEASE_MS = 600000
EVERY = int(os.environ.get('NOTEFIX_WORK_EVERY', '15'))
CHECK_EVERY = int(os.environ.get('NOTEFIX_CHECK', '60'))
JIRA_HOSTS = tuple(h.strip().lower() for h in
                   os.environ.get('NOTEFIX_JIRA_HOSTS', 'atlassian.net').split(',') if h.strip())
TRELLO_KEY = os.environ.get('NOTEFIX_TRELLO_KEY', '').strip()

TRACKERS = {
    'github': {'name': 'GitHub Issues', 'short': 'GitHub',
               'line': 'Each note becomes an issue in a repository you pick.'},
    'jira':   {'name': 'Jira', 'short': 'Jira',
               'line': 'Each note becomes an issue in a Jira project you pick.'},
    'trello': {'name': 'Trello', 'short': 'Trello',
               'line': 'Each note becomes a card on a Trello board you pick.'},
}


MAILER = None
STATE_DIR = ''
PUBLIC = None      # a function: the server's public address, for links in emails
SETTLE = int(os.environ.get('NOTEFIX_NOTIFY_SETTLE', '30'))
SLACK_BATCH = int(os.environ.get('NOTEFIX_SLACK_BATCH', '90'))
EMAIL_BATCH = int(os.environ.get('NOTEFIX_EMAIL_BATCH', '300'))
DIGEST_HOUR = int(os.environ.get('NOTEFIX_DIGEST_HOUR', '9'))
SLACK_HOSTS = tuple(h.strip().lower() for h in
                    os.environ.get('NOTEFIX_SLACK_HOSTS', 'hooks.slack.com').split(',') if h.strip())


SERVER_KEY = b''


def setup(store, key, safe_url, lease_ms, mailer=None, data_dir='', public=None, server_key=b''):
    global STORE, KEY, SAFE_URL, LEASE_MS, MAILER, STATE_DIR, PUBLIC, SERVER_KEY
    STORE, KEY, SAFE_URL, LEASE_MS = store, key, safe_url, lease_ms
    MAILER, STATE_DIR, PUBLIC, SERVER_KEY = mailer, os.path.join(data_dir, 'notify'), public, server_key


def now_ms():
    return int(time.time() * 1000)


def adapter(kind):
    if kind not in TRACKERS:
        raise ValueError(kind)
    return importlib.import_module('trackers.' + kind).Adapter()


def link_template(c, project_id):
    sites = db.sites_of(c, project_id)
    return (sites[0] + '{screen}?note={id}') if sites else ''


def say(err):
    """An error in words for the owner: the adapters' own messages, which were
    written to be read, without Python's wrapping."""
    text = str(err)
    return re.sub(r'^\w+Error\((.*)\)$', r'\1', text).strip('\'"') or 'Something went wrong.'


# ---- the store a runner talks to ------------------------------------------------

class BoardStore:
    """One project board, with the interface runner.Store has over HTTP."""

    def __init__(self, project_id, board_id, kind):
        self.project_id, self.bid, self.by = project_id, board_id, kind

    def queue(self):
        with STORE.tx() as c:
            return db.requested_notes(c, self.bid)

    def notes(self):
        with STORE.tx() as c:
            return db.notes(c, self.bid)

    def _leg(self, note_id, change, paused_too=True):
        """A leg, refused if the connection was taken away meanwhile. Paused,
        nothing new is filed, but tickets already filed still close their notes."""
        with STORE.tx(write=True) as c:
            conn = db.connection(c, self.project_id, self.by)
            if not conn or conn['state'] not in (('on', 'paused') if paused_too else ('on',)):
                return 409, {'ok': False, 'error': 'paused'}
            return legs.apply(c, self.bid, note_id, change, now_ms())

    def claim(self, note_id):
        code, _ = self._leg(note_id, legs.claim_change(self.by, now_ms(), LEASE_MS), paused_too=False)
        return code == 200

    def filed(self, note_id, ticket):
        url = SAFE_URL(ticket.get('url') or '') if SAFE_URL else ''
        code, reply = self._leg(note_id, legs.filed_change(
            self.by, str(ticket.get('ref') or '')[:60], url, str(ticket.get('ext') or '')[:64], now_ms()))
        if code != 200:
            raise RuntimeError('could not record the ticket: %s' % reply.get('error'))
        return reply

    def done(self, note_id, ticket):
        return self._leg(note_id, legs.done_change(self.by, str(ticket.get('ref') or '')[:60], '',
                                                   now_ms()))[1]

    def reopen(self, note_id):
        return self._leg(note_id, legs.reopen_change(self.by, now_ms()))[1]

    def report(self, body):
        pass


class Recorder:
    """What runner.Runner tells its health object, written to the connection's
    row: the category for the page, the words for the owner."""

    def __init__(self, project_id, kind):
        self.project_id, self.kind = project_id, kind
        self.last = None
        self.written = 0

    def _write(self, ok, err, target=None, url=None):
        state = (ok, health_mod.problem_of(err) if err is not None else '', say(err) if err is not None else '')
        if state == self.last and now_ms() - self.written < 60000 and target is None:
            return
        self.last, self.written = state, now_ms()
        with STORE.tx(write=True) as c:
            db.connection_health(c, self.project_id, self.kind, ok, state[1], state[2], now_ms(), target, url)

    def trouble(self, name, err):
        self._write(False, err)

    def fine(self, name):
        self._write(True, None)

    def target(self, name, target):
        pass

    def report(self, force=False):
        pass


# ---- the worker ---------------------------------------------------------------------

class Entry:
    def __init__(self, conn):
        self.updated = conn['updated']
        self.adapter = None
        self.runners = {}
        self.retry_at = 0
        self.oauth = False
        self.health = Recorder(conn['project_id'], conn['kind'])


class Worker(threading.Thread):
    daemon = True

    def __init__(self):
        super().__init__(name='notefix-connections')
        self.cache = {}
        self.stopping = threading.Event()

    def run(self):
        while not self.stopping.is_set():
            try:
                self.tick()
            except Exception:
                log.exception('the connections worker hit an error; carrying on')
            self.stopping.wait(EVERY)

    def _fresh(self, conn):
        """The connection's settings, with a Jira sign-in refreshed and kept
        if it was about to run out."""
        settings = vault.unseal(KEY, conn['settings'])
        if conn['kind'] == 'jira' and settings.get('JIRA_REFRESH'):
            settings, changed = oauth.jira_fresh(settings)
            if changed:
                sealed = vault.seal(KEY, settings)
                with STORE.tx(write=True) as c:
                    db.set_connection_settings(c, conn['project_id'], conn['kind'], sealed)
                conn['settings'] = sealed
        return settings

    def _refresh(self, conn, entry):
        """Before a step: a one-click connection's short-lived token, renewed.
        False, with the trouble recorded, if that did not work."""
        try:
            if conn['kind'] == 'github' or (conn['kind'] == 'jira' and entry.oauth):
                s = runtime(conn['kind'], self._fresh(conn))
                if conn['kind'] == 'github' and s.get('GITHUB_TOKEN'):
                    entry.adapter.token = s['GITHUB_TOKEN']
                if conn['kind'] == 'jira':
                    entry.adapter.bearer = s.get('JIRA_ACCESS', '')
        except (oauth.Failed, vault.Unreadable) as e:
            entry.health._write(False, RuntimeError(str(e)) if isinstance(e, oauth.Failed) else
                                RuntimeError('The saved settings cannot be read with this server\'s vault key.'))
            return False
        return True

    def _build(self, conn, entry):
        a = adapter(conn['kind'])
        try:
            settings = self._fresh(conn)
            entry.oauth = bool(settings.get('JIRA_REFRESH'))
            a.configure(env=runtime(conn['kind'], settings))
        except oauth.Failed as e:
            entry.health._write(False, RuntimeError(str(e)))
            entry.retry_at = time.time() + 120
            return
        except vault.Unreadable:
            entry.health._write(False, RuntimeError(
                'The saved settings cannot be read with this server\'s vault key. Connect it again.'))
            entry.retry_at = time.time() + 3600
            return
        except SystemExit as e:
            entry.health._write(False, RuntimeError(str(e)))
            entry.retry_at = time.time() + 300
            return
        except Exception as e:
            entry.health._write(False, e)
            entry.retry_at = time.time() + 120
            return
        entry.adapter = a
        entry.health._write(True, None, target=getattr(a, 'target', None) or None,
                            url=(SAFE_URL(getattr(a, 'url', '') or '') if SAFE_URL else '') or None)

    def tick(self):
        self.trackers()
        try:
            self.messages()
        except Exception:
            log.exception('the notifications worker hit an error; carrying on')
        try:
            alerts()
        except Exception:
            log.exception('telling owners about broken connections hit an error; carrying on')

    def trackers(self):
        with STORE.tx() as c:
            live = db.live_connections(c, 'issues')
            boards = {conn['project_id']: db.board_names(c, conn['project_id']) for conn in live}
            links = {conn['project_id']: link_template(c, conn['project_id']) for conn in live}
        seen = set()
        for conn in live:
            if conn['kind'] not in TRACKERS:
                continue
            key = (conn['project_id'], conn['kind'])
            seen.add(key)
            entry = self.cache.get(key)
            if entry is None or entry.updated != conn['updated']:
                entry = self.cache[key] = Entry(conn)
            if entry.adapter is None:
                if time.time() < entry.retry_at:
                    continue
                self._build(conn, entry)
                if entry.adapter is None:
                    continue
            elif not self._refresh(conn, entry):
                continue
            for bid, name in boards[conn['project_id']]:
                r = entry.runners.get(bid)
                if r is None:
                    r = entry.runners[bid] = runner_mod.Runner(
                        BoardStore(conn['project_id'], bid, conn['kind']), entry.adapter,
                        links[conn['project_id']], check_every=CHECK_EVERY, health=entry.health)
                r.link_template = links[conn['project_id']]
                r.step()
        for key in list(self.cache):
            if key not in seen:
                del self.cache[key]


    # -- telling people ------------------------------------------------------------

    def messages(self):
        """A notify.Notifier per board of every project with somebody to tell,
        sending to the project's Slack channel and to each member who asked
        for email. Its diffing, settling, batching and wording are reused
        whole; what it reads is the database, and what it remembers is a small
        file per board under <data>/notify."""
        now = time.time()
        with STORE.tx() as c:
            wanted = {}
            for pid in db.projects_with_messages(c):
                p = db.project(c, pid)
                slack = db.connection(c, pid, 'slack')
                wanted[pid] = {'project': p, 'boards': db.board_names(c, pid),
                               'link': link_template(c, pid),
                               'slack': slack if slack and slack['state'] in ('on', 'paused') else None,
                               'people': db.email_subscribers(c, pid),
                               'guests': db.guest_subscribers(c, pid) if p['guests'] else []}
        cache = self.__dict__.setdefault('notifiers', {})
        for key in [k for k in cache if k[0] not in wanted]:
            del cache[key]
        for pid, w in wanted.items():
            slack = w['slack']
            stamp = (slack['updated'], slack['state']) if slack else None
            for bid, board in w['boards']:
                key = (pid, bid)
                entry = cache.get(key)
                if entry is None or entry['stamp'] != stamp:
                    entry = cache[key] = self._notifier(w['project'], bid, board, slack, stamp)
                people = {'email:%d' % m['id']: m for m in w['people']}
                people.update({'email:guest-%s' % g['rid']: g for g in w['guests']})
                entry['email'].people = people
                entry['notifier'].link_template = w['link']
                entry['notifier'].step(now)

    def _notifier(self, p, bid, board, slack, stamp):
        sinks = []
        recorder = MessageRecorder(p['id'])
        if slack:
            try:
                hook = vault.unseal(KEY, slack['settings']).get('NOTIFY_SLACK_WEBHOOK', '')
            except vault.Unreadable:
                hook = ''
                recorder.trouble('slack', RuntimeError(
                    'The saved webhook cannot be read with this server\'s vault key. Connect Slack again.'))
            if hook:
                sinks.append(notify_mod.SlackSink(notify_mod.slack_sender(hook, 20), batch=SLACK_BATCH))
        email = MemberEmailSink(p)
        sinks.append(email)
        os.makedirs(STATE_DIR, exist_ok=True)
        title = p['name'] if board == 'home' else '%s · %s' % (p['name'], board)
        path = os.path.join(STATE_DIR, '%d-%d.json' % (p['id'], bid))
        if not os.path.exists(path):
            # The notifier's own first run takes everything on the board as
            # already known, which is right for a board with history and wrong
            # for a page whose first note is what made the board. So the first
            # look is decided here: what was written before this project had
            # anybody to tell is history; what came after is news.
            with STORE.tx() as c:
                since = db.messages_since(c, p['id'])
                known = {str(n['id']): notify_mod.facts(n) for n in db.notes(c, bid)
                         if n.get('id') and notify_mod.has_content(n) and (n.get('updated') or 0) < since}
            tmp = path + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump({'v': 2, 'board': title, 'seen': {}, 'outbox': {}, 'announced': known}, f)
            os.replace(tmp, path)
        n = notify_mod.Notifier(
            title, fetch=board_fetcher(bid), sinks=sinks,
            state_path=path,
            settle=SETTLE, health=recorder,
            connections=lambda: [{'kind': 'slack', 'paused': bool(slack) and slack['state'] == 'paused'}],
            watch_every=0)
        return {'stamp': stamp, 'notifier': n, 'email': email}


def board_fetcher(bid):
    def fetch(rev):
        with STORE.tx() as c:
            now_rev = db.board_rev(c, bid)
            if rev is not None and rev == now_rev:
                return {'ok': True, 'rev': now_rev, 'changed': False}
            return {'ok': True, 'rev': now_rev, 'changed': True, 'notes': db.notes(c, bid)}
    return fetch


class MessageRecorder:
    """How Slack is doing, on its connection's row. Email goes through the
    server's own mail, whose trouble is the server's log's business."""

    def __init__(self, project_id):
        self.slack = Recorder(project_id, 'slack')

    def trouble(self, name, err):
        if name == 'slack':
            self.slack.trouble(name, err)

    def fine(self, name):
        if name == 'slack':
            self.slack.fine(name)

    def target(self, name, target):
        pass

    def report(self, force=False):
        pass


class MemberEmailSink:
    """Email to members who asked for it, as they chose: every few minutes or
    once a day, about every note or only the ones they wrote. Nobody hears
    about a note they have just written themselves."""
    name = 'email'

    def __init__(self, project):
        self.project = project
        self.people = {}

    def refresh(self):
        pass

    def tick(self, now, state):
        return False

    def targets(self, n, kinds):
        author = (n.get('account') or {}).get('id') if isinstance(n.get('account'), dict) else None
        out = []
        for key, m in self.people.items():
            # A guest's notes are the ones from their browser that no account
            # has taken over; a member's, the ones their account wrote.
            mine = (n.get('byId') == m['rid'] and author is None) if m.get('rid') else author == m['id']
            if m['about'] == 'mine' and not mine:
                continue
            if mine and set(kinds) <= {'new', 'decision'}:
                continue
            out.append(key)
        return out

    def relevant(self, key, entries, live):
        # Somebody who stopped, or left, since this was queued hears nothing.
        return entries if key in self.people else []

    def due(self, key, entries, now):
        oldest = min(e['at'] for e in entries)
        if self.people[key]['every'] == 'daily':
            return oldest < notify_mod.digest_boundary(now, DIGEST_HOUR)
        return now - oldest >= EMAIL_BATCH

    def deliver(self, key, board, items, now):
        m = self.people[key]
        daily = m['every'] == 'daily'
        base = PUBLIC() if PUBLIC else ''
        if m.get('rid'):
            settings = (base + '/app/guest/email?t=' + accounts.sign(SERVER_KEY, {
                'k': 'settings', 'p': self.project['id'], 'r': m['rid'],
                'h': accounts.email_hash(m['email'])})) if base and SERVER_KEY else ''
        else:
            settings = (base + '/app/p/%s/notifications' % self.project['slug']) if base else ''
        subject = 'Notefix · %s: %s' % (board, notify_mod.headline(items))
        MAILER.send(m['email'], subject, notify_mod.email_text(board, items, settings, daily),
                    notify_mod.email_html(board, items, settings, daily))


# ---- telling the owner a connection broke ----------------------------------------------
#
# Plan section 8: one email to the owners per problem, not per failed note, and
# not for a blip. A key that stopped working will not start again by itself, so
# that is said within minutes; a tool that is down usually comes back, so that
# waits a quarter of an hour. When it works again, one more line says so.

ALERT_SOON = int(os.environ.get('NOTEFIX_ALERT_AFTER', '120'))
ALERT_LATER = int(os.environ.get('NOTEFIX_ALERT_OFFLINE_AFTER', '900'))

SAID = {
    'key': 'The key Notefix uses stopped working. It may have expired, or been revoked.',
    'missing': 'Where Notefix sends notes can no longer be found. It may have been renamed or deleted.',
    'offline': 'It has not been answering for a while.',
    'other': 'Something went wrong talking to it.',
}


def kind_name(kind):
    return TRACKERS[kind]['short'] if kind in TRACKERS else ('Slack' if kind == 'slack' else kind)


def alerts(now=None):
    """Email owners about connections that broke, and that recovered."""
    if not MAILER:
        return
    now = now or now_ms()
    with STORE.tx() as c:
        rows = db.connections_to_alert(c)
        found = [(r, db.project(c, r['project_id']), db.owners_of(c, r['project_id'])) for r in rows]
    for conn, p, owners in found:
        if not p:
            continue
        broken = not conn['ok']
        if broken:
            wait = ALERT_SOON if conn['problem'] in ('key', 'missing') else ALERT_LATER
            if now - conn['failing_since'] < wait * 1000:
                continue
        # Marked first: a mail server that fails half way must not turn into
        # an email every fifteen seconds.
        with STORE.tx(write=True) as c:
            db.set_alerted(c, conn['project_id'], conn['kind'], now if broken else 0)
        for m in owners:
            try:
                subject, text, html_ = alert_email(conn, p, broken)
                MAILER.send(m['email'], subject, text, html_)
            except Exception:
                log.exception('could not email an owner about %s', conn['kind'])


def alert_email(conn, p, broken):
    esc = html.escape
    name = kind_name(conn['kind'])
    section = 'notifications' if conn['role'] == 'messages' else 'connections'
    fix = (PUBLIC() + '/app/p/%s/%s' % (p['slug'], section)) if PUBLIC and PUBLIC() else ''
    where = (' (%s)' % conn['target']) if conn['target'] else ''
    if broken:
        subject = '%s stopped working on %s' % (name, p['name'])
        lines = [SAID.get(conn['problem'], SAID['other']),
                 '%s said: %s' % (name, conn['error'] or 'no reason given')]
        kept = ('Notes are kept, and are filed as soon as it works again.' if conn['role'] == 'issues'
                else 'Messages wait, and are sent once it works again.')
        button = 'Fix it'
    else:
        subject = '%s is working again on %s' % (name, p['name'])
        lines = ['Notefix can reach %s%s again.' % (name, where)]
        kept = ('Notes that were waiting are being filed now.' if conn['role'] == 'issues'
                else 'Messages that were waiting are being sent now.')
        button = 'Open %s' % p['name']
    text = '\n\n'.join(['%s%s' % (subject, where)] + lines + [kept] +
                       (['%s: %s' % (button, fix)] if fix else []) +
                       ['--\nYou get this because you own %s on Notefix. It is sent once per problem.' % p['name']])
    html_ = ('<div style="font:15px/1.5 system-ui,-apple-system,Segoe UI,sans-serif;color:#1d1c1a;max-width:560px">'
             '<p style="margin:0;color:#6b6862">Notefix · %s</p>'
             '<h1 style="font-size:20px;margin:4px 0 12px">%s</h1>%s'
             '<p style="margin:0 0 16px">%s</p>%s'
             '<p style="margin:20px 0 0;padding-top:14px;border-top:1px solid #e4e1dc;color:#6b6862;font-size:13px">'
             'You get this because you own %s on Notefix. It is sent once per problem.</p></div>'
             % (esc(p['name']), esc(subject + where),
                ''.join('<p style="margin:0 0 8px">%s</p>' % esc(l) for l in lines), esc(kept),
                ('<p><a href="%s" style="display:inline-block;background:#1d1c1a;color:#fff;text-decoration:none;'
                 'font-weight:600;padding:10px 18px;border-radius:9px">%s</a></p>' % (esc(fix), esc(button)))
                if fix else '', esc(p['name'])))
    return subject, text + '\n', html_


WORKER = None


def start():
    global WORKER
    if WORKER is None and os.environ.get('NOTEFIX_WORKER', '1') != '0':
        WORKER = Worker()
        WORKER.start()


# ---- setup: asking the tool what there is ----------------------------------------------

class SetupError(Exception):
    """Said to the owner as it is."""


def _call(a, *args, **kw):
    try:
        return a._call(*args, **kw)
    except RuntimeError as e:
        raise SetupError(say(e))
    except OSError as e:
        raise SetupError('Could not reach the service (%s). Check the address, or try again.' % e)


def jira_site(text):
    t = (text or '').strip()
    if not t:
        raise SetupError('Type your Jira address, like acme.atlassian.net.')
    if '://' not in t:
        t = 'https://' + t
    host = (urllib.parse.urlsplit(t).hostname or '').lower()
    if '.' not in host:
        host += '.atlassian.net'
    if not any(host == h or host.endswith('.' + h) for h in JIRA_HOSTS):
        raise SetupError('Notefix works with Jira Cloud, at an address ending in %s.' % JIRA_HOSTS[0])
    return 'https://' + host


def check_key(kind, form):
    """Step one: the key works. (settings, what it said) or SetupError."""
    a = adapter(kind)
    if kind == 'github':
        token = (form.get('token') or '').strip()
        if not token:
            raise SetupError('Paste the token GitHub showed you.')
        a.token = token
        user = _call(a, 'GET', '/user')
        return {'GITHUB_TOKEN': token}, 'Works, signed in as %s' % user.get('login', 'you')
    if kind == 'jira':
        site = jira_site(form.get('site'))
        email = (form.get('email') or '').strip()
        token = (form.get('token') or '').strip()
        if not email or not token:
            raise SetupError('The email of the Atlassian account and its API token are both needed.')
        a.site, a.email, a.token = site, email, token
        me = _call(a, 'GET', '/rest/api/3/myself')
        return ({'JIRA_SITE': site, 'JIRA_EMAIL': email, 'JIRA_TOKEN': token},
                'Works, signed in as %s' % (me.get('displayName') or email))
    if kind == 'trello':
        key = TRELLO_KEY or (form.get('key') or '').strip()
        token = (form.get('token') or '').strip()
        if not key or not token:
            raise SetupError('The API key and the token are both needed.' if not TRELLO_KEY
                             else 'Paste the token Trello showed you.')
        a.key, a.token = key, token
        me = _call(a, 'GET', '/members/me', {'fields': 'fullName,username'})
        return ({'TRELLO_KEY': key, 'TRELLO_TOKEN': token},
                'Works, signed in as %s' % (me.get('fullName') or me.get('username') or 'you'))
    raise SetupError('Not a tool Notefix connects to.')


def runtime(kind, settings):
    """The settings as the adapter reads them, with the short-lived tokens a
    one-click connection works with made fresh. Raises oauth.Failed."""
    s = dict(settings)
    if kind == 'github' and s.get('GITHUB_INSTALLATION'):
        s['GITHUB_TOKEN'] = oauth.installation_token(s['GITHUB_INSTALLATION'])
    if kind == 'jira' and s.get('JIRA_CLOUD_ID'):
        s['JIRA_API_ROOT'] = oauth.ATLASSIAN_API
    return {k: v for k, v in s.items() if not k.startswith('_')}


def _with(kind, settings):
    a = adapter(kind)
    try:
        s = runtime(kind, settings)
    except oauth.Failed as e:
        raise SetupError(str(e))
    if kind == 'github':
        a.token = s.get('GITHUB_TOKEN', '')
    elif kind == 'jira':
        a.site, a.email, a.token = s.get('JIRA_SITE', ''), s.get('JIRA_EMAIL', ''), s.get('JIRA_TOKEN', '')
        if s.get('JIRA_CLOUD_ID'):
            a.base, a.bearer = oauth.jira_api(s['JIRA_CLOUD_ID']), s.get('JIRA_ACCESS', '')
    elif kind == 'trello':
        a.key, a.token = s.get('TRELLO_KEY', ''), s.get('TRELLO_TOKEN', '')
    return a


def places(kind, settings):
    """Step two's choices: [(value, label)], and a gentle word if the key can
    see far more than it needs to."""
    note = ''
    if kind == 'github' and settings.get('_GITHUB_USER'):
        try:
            return oauth.github_repos(settings['_GITHUB_USER'], settings.get('_GITHUB_INSTALLS') or []), note
        except oauth.Failed as e:
            raise SetupError(str(e))
    if kind == 'jira' and settings.get('_JIRA_SITES') and not settings.get('JIRA_CLOUD_ID'):
        return [('site:' + i, '%s (%s)' % (n or u, urllib.parse.urlsplit(u).hostname or u))
                for i, u, n in settings['_JIRA_SITES']], note
    a = _with(kind, settings)
    if kind == 'github':
        repos = []
        for page in range(1, 4):
            got = _call(a, 'GET', '/user/repos?per_page=100&sort=updated&page=%d' % page)
            repos += got
            if len(got) < 100:
                break
        out = [(r['full_name'], r['full_name'] + ('' if r.get('has_issues', True) else ' (issues are off)'))
               for r in repos]
        if len(out) > 10:
            note = ('This key can see %d repositories. A key limited to the one you pick is safer: '
                    'on GitHub, a fine-grained token with only that repository.' % len(out))
        return out, note
    if kind == 'jira':
        got = _call(a, 'GET', '/rest/api/3/project/search?maxResults=100&orderBy=name')
        return [(p['key'], '%s (%s)' % (p['name'], p['key'])) for p in got.get('values') or []], note
    if kind == 'trello':
        boards = _call(a, 'GET', '/members/me/boards', {'fields': 'name', 'filter': 'open'})
        out = [(b['id'], b['name']) for b in boards]
        if len(out) > 10:
            note = ('This token can see %d boards. Trello tokens cannot be narrowed to one, so an '
                    'account that is only on this board is safer.' % len(out))
        return out, note
    return [], note


def place_setting(kind, value, settings):
    if kind == 'github' and settings.get('_GITHUB_USER'):
        inst, _, repo = value.partition(':')
        if not inst.isdigit() or not any(str(i['id']) == inst for i in settings.get('_GITHUB_INSTALLS') or []):
            raise SetupError('Pick one of the repositories listed.')
        return dict(settings, GITHUB_INSTALLATION=inst, GITHUB_REPO=repo)
    if kind == 'jira' and value.startswith('site:'):
        site = next((x for x in settings.get('_JIRA_SITES') or [] if x[0] == value[5:]), None)
        if not site:
            raise SetupError('Pick one of the sites listed.')
        return dict(settings, JIRA_CLOUD_ID=site[0], JIRA_SITE=site[1].rstrip('/'))
    key = {'github': 'GITHUB_REPO', 'jira': 'JIRA_PROJECT', 'trello': 'TRELLO_BOARD'}[kind]
    return dict(settings, **{key: value})


def options(kind, settings):
    """Step three: what there is to choose, with the likely answer chosen."""
    a = _with(kind, settings)
    if kind == 'github':
        # Quoted, as the Jira branch below already does. The owner is poking
        # their own GitHub with their own token so there is nothing to escalate
        # to -- but a value going into a URL path unquoted is a habit rather
        # than a decision, and the next field like it may not be so harmless.
        repo = _call(a, 'GET', '/repos/%s' % urllib.parse.quote(settings.get('GITHUB_REPO', '')))
        if not repo.get('has_issues', True):
            raise SetupError('Issues are turned off on %s. Turn them on in its settings on GitHub, '
                             'or pick another repository.' % settings.get('GITHUB_REPO'))
        return {'labels': settings.get('GITHUB_LABELS', '')}
    if kind == 'jira':
        project = settings.get('JIRA_PROJECT', '')
        meta = _call(a, 'GET', '/rest/api/3/issue/createmeta/%s/issuetypes' % urllib.parse.quote(project))
        types = [t['name'] for t in meta.get('issueTypes', meta.get('values', [])) if not t.get('subtask')]
        chosen = settings.get('JIRA_ISSUE_TYPE') or next(
            (n for n in types if n.lower() == 'bug'), next((n for n in types if n.lower() == 'task'),
                                                          types[0] if types else ''))
        boards = _call(a, 'GET', '/rest/agile/1.0/board?projectKeyOrId=%s' % urllib.parse.quote(project))
        # Whether a board has sprints, asked of the board itself: a Scrum space
        # made by a team calls its board `simple`, not `scrum`, and a Kanban
        # board refuses the question.
        scrum = False
        for b in (boards.get('values') or [])[:5]:
            try:
                a._call('GET', '/rest/agile/1.0/board/%s/sprint?state=active,future&maxResults=1' % b['id'])
                scrum = True
                break
            except (RuntimeError, OSError):
                continue
        return {'types': types, 'type': chosen, 'scrum': scrum,
                'sprint': settings.get('JIRA_SPRINT', 'active' if scrum else '') == 'active'}
    if kind == 'trello':
        lists = _call(a, 'GET', '/boards/%s/lists' % urllib.parse.quote(settings.get('TRELLO_BOARD', '')),
                      {'fields': 'name', 'filter': 'open'})
        names = [l['name'] for l in lists]
        if not names:
            raise SetupError('That board has no lists to put cards in. Add one on Trello first.')
        done = [x.strip() for x in settings.get('TRELLO_DONE_LISTS', '').split(',') if x.strip()] or \
            [n for n in names if plain(n) in ('done', 'finished', 'complete', 'completed')]
        into = settings.get('TRELLO_LIST') or next((n for n in names if n not in done), names[0])
        return {'lists': names, 'list': into, 'done': done}
    return {}


def plain(name):
    return re.sub(r'[^a-z0-9]', '', (name or '').lower())


def apply_options(kind, settings, form):
    s = dict(settings)
    if kind == 'github':
        labels = [x.strip() for x in (form.get('labels') or '').split(',') if x.strip()]
        s['GITHUB_LABELS'] = ','.join(labels)
    elif kind == 'jira':
        s['JIRA_ISSUE_TYPE'] = (form.get('type') or '').strip()
        s['JIRA_SPRINT'] = 'active' if form.get('sprint') else ''
    elif kind == 'trello':
        s['TRELLO_LIST'] = (form.get('list') or '').strip()
        s['TRELLO_DONE_LISTS'] = ','.join(form.get('done_lists') or [])
        if not s['TRELLO_DONE_LISTS']:
            raise SetupError('Tick at least one list that means done, or no card could ever close '
                             'its note.')
        if s['TRELLO_LIST'] in form.get('done_lists'):
            raise SetupError('New cards would go straight into a list that means done. Pick another '
                             'list for them.')
    return s


def configured(kind, settings):
    """The adapter, set up exactly as the worker will set it up. SetupError
    with the adapter's own words if it would not start."""
    a = adapter(kind)
    try:
        a.configure(env=runtime(kind, settings))
    except SystemExit as e:
        raise SetupError(say(e))
    except (RuntimeError, OSError, oauth.Failed) as e:
        raise SetupError(say(e))
    return a


def kept(settings):
    """What is saved: not what only the setup needed (the person's own GitHub
    token, the list of Jira sites), which starts with an underscore."""
    return {k: v for k, v in settings.items() if not k.startswith('_')}


def send_test(kind, settings, link):
    """File one real test ticket and read its status back."""
    a = configured(kind, settings)
    note = {'id': 'notefix-test-%d' % now_ms(), 'by': 'Notefix', 'screen': '/',
            'text': 'This is a test note from Notefix, checking the connection works. You can close '
                    'or delete it.'}
    ctx = {'title': 'Notefix test note (you can close this)', 'link': link,
           'body': runner_mod.markdown_body(note, link), 'facts': runner_mod.facts_of(note),
           'dev_facts': [], 'marker': runner_mod.marker(note['id'])}
    try:
        ticket = a.create(note, ctx)
        status = a.status(ticket['ext'])
    except (RuntimeError, OSError) as e:
        raise SetupError(say(e))
    return ticket, status, getattr(a, 'target', ''), getattr(a, 'url', '')


# ---- Slack -------------------------------------------------------------------------------

def slack_webhook(text):
    """A Slack incoming webhook, or SetupError in words."""
    u = (text or '').strip()
    try:
        parts = urllib.parse.urlsplit(u)
    except ValueError:
        parts = None
    host = (parts.hostname or '').lower() if parts else ''
    local = host in ('127.0.0.1', 'localhost') and 'localhost' in SLACK_HOSTS
    if not parts or not (parts.scheme == 'https' or local) or host not in SLACK_HOSTS or len(u) > 300:
        raise SetupError('That is not a Slack webhook. It starts with https://hooks.slack.com/services/')
    return u


def send_slack_test(hook, project_name):
    try:
        notify_mod.slack_sender(hook, 20)(
            '*Notefix · %s* is connected. New notes, decisions and finished ones will show up here.'
            % notify_mod.slack_esc(project_name))
    except Exception as e:
        code = getattr(e, 'code', None)
        if code in (403, 404, 410):
            raise SetupError('Slack refused the webhook (%s): it may have been removed, or the app '
                             'uninstalled. Make a new one.' % code)
        raise SetupError('Could not reach Slack (%s). Try again.' % say(e))
