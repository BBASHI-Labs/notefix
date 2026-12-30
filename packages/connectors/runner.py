#!/usr/bin/env python3
"""
The tracker connector: files what a board has queued, and keeps each note in
step with its ticket.

    NOTEFIX_API=http://127.0.0.1:8097 NOTEFIX_BOARD=staging \\
    NOTEFIX_SECRET=... NOTEFIX_SITE=https://staging.example.com \\
    GITHUB_TOKEN=... GITHUB_REPO=acme/web \\
    python3 runner.py github

TWO LEGS.

    raise   Create an issue on a note puts it on the queue. This claims it,
            checks the tracker does not already have it, files it, and reports
            it FILED: the note shows the ticket and stays open, because raising
            a note is not fixing it.

    return  Every filed ticket is looked at again every NOTEFIX_CHECK seconds.
            Closed in the tracker, the note goes done. Reopened there, the note
            opens again. Only notes this loop closed are reopened: one a
            reviewer marked done by hand is theirs.

WHY A RUNNER AND ADAPTERS. Every tracker does the same things, and only how it
authenticates and what one HTTP call looks like differ. So polling, claiming,
backoff, titles, bodies and the link back live here, once, and an adapter is a
small class in trackers/ that cannot get them wrong because it never sees them.

WHERE IT RUNS. On the private side of the network, next to the store, never on
the page. It holds the tracker credential; the store sits behind a page anyone
can open. The store never calls out.

Stdlib only, same as the store. Written from a friend's runner.py and github.py,
which had the raise leg, the claim, and the duplicate check already right.
"""

import importlib
import json
import logging
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

# Its neighbours (health.py, trackers/) import from here however it is started.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from health import Health, problem_of, run_until_stopped  # noqa: E402

log = logging.getLogger('notefix.runner')

TITLE_MAX = 72


# ---------------------------------------------------------------------------
# the store
# ---------------------------------------------------------------------------

class Store:
    def __init__(self, api, board, secret='', by='connector', timeout=20):
        self.api = api.rstrip('/')
        self.board = board
        self.secret = secret
        self.by = by
        self.timeout = timeout

    def _call(self, method, path, body=None):
        data = json.dumps(body).encode('utf-8') if body is not None else None
        req = urllib.request.Request(self.api + path, data=data, method=method)
        req.add_header('Accept', 'application/json')
        if data is not None:
            req.add_header('Content-Type', 'application/json')
        if self.secret:
            req.add_header('Authorization', 'Bearer ' + self.secret)
        with urllib.request.urlopen(req, timeout=self.timeout) as r:
            raw = r.read().decode('utf-8')
        return json.loads(raw) if raw else {}

    def _note(self, note_id, leg, body):
        path = '/%s/notes/%s/%s' % (urllib.parse.quote(self.board),
                                    urllib.parse.quote(note_id, safe=''), leg)
        return self._call('POST', path, dict(body, by=self.by))

    def queue(self):
        """Every note waiting to be filed. Whole notes, not summaries."""
        return self._call('GET', '/%s/issues' % urllib.parse.quote(self.board)).get('issues') or []

    def notes(self):
        return self._call('GET', '/%s' % urllib.parse.quote(self.board)).get('notes') or []

    def claim(self, note_id):
        """Take a note before doing anything that costs a tracker request. 409 is
        the ordinary answer when another runner got there first."""
        try:
            return bool(self._note(note_id, 'claim', {}).get('ok'))
        except urllib.error.HTTPError as e:
            if e.code == 409:
                return False
            raise

    def filed(self, note_id, ticket):
        return self._note(note_id, 'filed', {k: ticket[k] for k in ('ref', 'url', 'ext')
                                              if ticket.get(k)})

    def done(self, note_id, ticket):
        return self._note(note_id, 'done', {'ref': ticket.get('ref', '')})

    def reopen(self, note_id):
        return self._note(note_id, 'reopen', {})

    def report(self, body):
        """What this connector is and how it is doing, for the page's Settings."""
        return self._call('POST', '/%s/connectors' % urllib.parse.quote(self.board), body)


# ---------------------------------------------------------------------------
# turning a note into a ticket
# ---------------------------------------------------------------------------

def title_of(note):
    """Trackers want a title and a note has none: the first line, cut on a word."""
    t = (note.get('text') or '').strip().split('\n')[0].strip()
    if not t:
        t = 'Review note on ' + (note.get('screen') or 'the page')
    if len(t) > TITLE_MAX:
        cut = t[:TITLE_MAX].rsplit(' ', 1)[0]
        t = (cut or t[:TITLE_MAX]).rstrip(',.;:') + '\u2026'
    return t


def link_for(template, note):
    """`{screen}` and `{id}` filled in, the same rule as the notifier's. A
    template, because where a note lives depends on the install: on an embedded
    page it is the page's own path, in the harness it is the frame's address."""
    if not template:
        return ''
    screen = note.get('screen') or '/'
    if not screen.startswith('/'):
        screen = '/' + screen
    return (template.replace('{screen}', urllib.parse.quote(screen, safe='/'))
                    .replace('{id}', urllib.parse.quote(str(note.get('id') or ''), safe='')))


def element_of(target):
    """What was pointed at, in words a person reading the ticket would use: its
    own text if it has any, else what kind of thing it is. The selector is for
    developers, and goes in `dev_facts_of`."""
    if not isinstance(target, dict):
        return ''
    tag = (target.get('tag') or '').lower()
    text = ' '.join((target.get('text') or '').split())
    kind = {'a': 'link', 'button': 'button', 'input': 'field', 'textarea': 'field',
            'select': 'menu', 'img': 'image', 'svg': 'icon', 'h1': 'heading', 'h2': 'heading',
            'h3': 'heading', 'label': 'label', 'li': 'list item', 'td': 'table cell',
            'th': 'table heading', 'tr': 'table row', 'table': 'table',
            'nav': 'navigation', 'header': 'header', 'footer': 'footer'}.get(tag, '')
    if text:
        if len(text) > 80:
            text = text[:80].rsplit(' ', 1)[0] + '\u2026'
        return '\u201c%s\u201d%s' % (text, ' ' + kind if kind else '')
    # Nothing a reader could name, a bar in a chart or a bare box: say nothing,
    # and let the link back show them.
    return 'a ' + kind if kind else ''


def facts_of(note, attaches=True):
    """What a person reading the ticket wants: who, where, on what.

    `attaches` is whether THIS tracker can hold the images. GitHub cannot:
    there is no public API for putting a picture on an issue (see
    trackers/github.py). The line used to read "2 on the note" everywhere,
    which on GitHub left a developer hunting a ticket for two screenshots that
    were never sent to it. A gap you cannot close is one to say out loud."""
    out = []
    if note.get('by'):
        out.append(('Noted by', note['by']))
    if note.get('screenName') or note.get('screen'):
        out.append(('Screen', note.get('screenName') or note['screen']))
    if note.get('variantName') or note.get('variant'):
        out.append(('Device', note.get('variantName') or note['variant']))
    element = element_of(note.get('target'))
    if element:
        out.append(('Element', element))
    if note.get('kind') == 'decision':
        out.append(('Kind', 'Decision, not a defect'))
    if note.get('shots'):
        many = len(note['shots'])
        out.append(('Screenshots',
                    ('%d, attached' % many) if attaches else
                    ('%d, on the note. This tracker cannot hold images, so open the '
                     'note to see them.' % many)))
    return out


def dev_facts_of(note):
    """What a developer finding it in the code wants, kept out of everyone
    else's way."""
    out = []
    target = note.get('target') if isinstance(note.get('target'), dict) else {}
    if target.get('hook'):
        out.append(('Hook', target['hook']))
    if target.get('path'):
        out.append(('Selector', target['path']))
    if note.get('screen'):
        out.append(('Route', note['screen']))
    if note.get('build'):
        out.append(('Build', note['build']))
    return out


def has_marker(text, note_id):
    """Whether `text` carries this note's marker, and not a longer id that
    starts with this one."""
    return re.search(r'notefix:%s(?![A-Za-z0-9_.:-])' % re.escape(str(note_id)),
                     text or '') is not None


def marker(note_id):
    """Invisible where Markdown renders, searchable everywhere. It is how an
    adapter answers "have I filed this already?" without keeping state."""
    return '<!-- notefix:%s -->' % note_id


def markdown_body(note, link, attaches=True):
    """The note's own words first, the facts underneath, the way back, and the
    marker. Adapters for trackers that want another format build their own from
    the same parts."""
    cell = lambda v: str(v).replace('|', '\\|').replace('<', '&lt;').replace('\n', ' ')
    out = [(note.get('text') or '').strip() or '_(No words, see the drawing on the note.)_', '']
    facts = facts_of(note, attaches)
    if facts:
        out += ['| | |', '| --- | --- |']
        out += ['| **%s** | %s |' % (k, cell(v)) for k, v in facts]
        out.append('')
    if link:
        out += ['[Open this note on the page](%s)' % link, '']
    dev = dev_facts_of(note)
    if dev:
        out += ['<details><summary>For developers</summary>', '']
        out += ['- **%s:** `%s`' % (k, str(v).replace('`', "'")) for k, v in dev]
        out += ['', '</details>', '']
    out.append(marker(note.get('id')))
    return '\n'.join(out)


# ---------------------------------------------------------------------------
# the loop
# ---------------------------------------------------------------------------

class Runner:
    def __init__(self, store, adapter, link_template='', check_every=60,
                 retry_base=60, retry_ceil=3600, give_up_at=8, clock=time.time, health=None):
        self.store = store
        self.health = health
        self.adapter = adapter
        self.link_template = link_template
        self.check_every = check_every
        self.retry_base = retry_base
        self.retry_ceil = retry_ceil
        self.give_up_at = give_up_at
        self.clock = clock
        self.failures = {}          # note id -> [attempts, not before]
        self.checked_at = None

    # -- how it is doing, for the page -------------------------------------------

    def _trouble(self, err):
        if self.health:
            self.health.trouble(self.adapter.name, err)

    def _fine(self):
        if self.health:
            self.health.fine(self.adapter.name)

    # -- backoff --------------------------------------------------------------

    def blocked(self, note_id):
        a = self.failures.get(note_id)
        return bool(a) and (a[0] >= self.give_up_at or self.clock() < a[1])

    def failed(self, note_id, why):
        a = self.failures.setdefault(note_id, [0, 0])
        a[0] += 1
        a[1] = self.clock() + min(self.retry_base * (2 ** (a[0] - 1)), self.retry_ceil)
        if a[0] >= self.give_up_at:
            log.error('%s: giving up after %d attempts (%s). Fix the cause and restart.',
                      note_id, a[0], why)
        else:
            log.warning('%s: attempt %d failed (%s), trying again later', note_id, a[0], why)

    # -- raise ----------------------------------------------------------------

    def file(self, note):
        note_id = str(note.get('id') or '')
        if not note_id or self.blocked(note_id):
            return None
        # Somebody picked another tracker for this one. Not ours to file.
        to = (note.get('issue') or {}).get('to') if isinstance(note.get('issue'), dict) else None
        if to and to != self.adapter.name:
            return None
        if not self.store.claim(note_id):
            return None

        # Claim first, find second, create third: a crash anywhere costs a
        # retry, never a second ticket.
        ticket = None
        if hasattr(self.adapter, 'find'):
            try:
                ticket = self.adapter.find(note_id)
            except Exception as e:
                log.warning('%s: could not check for an existing ticket (%s), filing anyway',
                            note_id, e)
        if ticket is None:
            link = link_for(self.link_template, note)
            try:
                holds = hasattr(self.adapter, 'attach')
                ticket = self.adapter.create(note, {
                    'title': title_of(note), 'link': link,
                    'body': markdown_body(note, link, holds),
                    'facts': facts_of(note, holds),
                    'dev_facts': dev_facts_of(note),
                    'marker': marker(note_id)})
            except Exception as e:
                self.failed(note_id, repr(e))
                self._trouble(e)
                return None
            self._fine()
            log.info('%s filed as %s', note_id, ticket.get('ref'))
        else:
            log.info('%s was already filed as %s, reporting it', note_id, ticket.get('ref'))

        if note.get('shots') and hasattr(self.adapter, 'attach'):
            try:
                self.adapter.attach(ticket, note['shots'])
            except Exception as e:
                log.warning('%s: %s was filed but the screenshots did not attach (%s)',
                            note_id, ticket.get('ref'), e)

        try:
            self.store.filed(note_id, ticket)
        except Exception as e:
            # The ticket exists. The claim lease runs out, the note comes back on
            # the queue, and `find` reports this ticket instead of making another.
            self.failed(note_id, 'filed but could not report back: %r' % (e,))
            return None
        self.failures.pop(note_id, None)
        return ticket

    # -- return ---------------------------------------------------------------

    def check(self):
        """Look at every ticket this connector filed, and move the note to match."""
        # First, whether the key and the target still work, so a key that has
        # expired shows in Settings before anybody's note fails on it, and a
        # fixed one clears there without waiting for the next note.
        if hasattr(self.adapter, 'ping'):
            try:
                self.adapter.ping()
                self._fine()
                if self.health and getattr(self.adapter, 'target', None):
                    self.health.target(self.adapter.name, self.adapter.target)
            except Exception as e:
                log.warning('%s is not working (%s)', self.adapter.name, e)
                self._trouble(e)
        moved = 0
        for note in self.store.notes():
            iss = note.get('issue') if isinstance(note.get('issue'), dict) else {}
            if iss.get('tracker') != self.store.by or not iss.get('ext'):
                continue
            if iss.get('state') not in ('filed', 'done'):
                continue
            try:
                now = self.adapter.status(iss['ext'])
            except Exception as e:
                log.warning('%s: could not check %s (%s)', note.get('id'), iss.get('ref'), e)
                self._trouble(e)
                continue
            self._fine()
            if now == 'closed' and iss.get('state') == 'filed':
                self.store.done(note['id'], iss)
                log.info('%s: %s was closed, the note is done', note['id'], iss.get('ref'))
                moved += 1
            elif now == 'open' and iss.get('state') == 'done' \
                    and iss.get('closedBy') == self.store.by:
                self.store.reopen(note['id'])
                log.info('%s: %s was reopened, so is the note', note['id'], iss.get('ref'))
                moved += 1
        return moved

    def step(self):
        try:
            waiting = self.store.queue()
        except Exception as e:
            log.warning('could not read the queue (%s), will try again', e)
            waiting = []
        for note in waiting:
            try:
                self.file(note)
            except Exception as e:
                log.exception('unhandled error on note %s: %s', note.get('id'), e)

        if self.checked_at is None or self.clock() - self.checked_at >= self.check_every:
            self.checked_at = self.clock()
            try:
                self.check()
            except Exception as e:
                log.warning('could not check filed tickets (%s), will try again', e)

        if self.health:
            self.health.report()


def main():
    logging.basicConfig(level=os.environ.get('NOTEFIX_LOG', 'INFO').upper(),
                        format='%(asctime)s %(levelname)s %(message)s')
    if len(sys.argv) < 2:
        sys.exit('usage: runner.py <tracker>   (e.g. runner.py github)')

    here = os.path.dirname(os.path.abspath(__file__))
    sys.path.insert(0, here)
    try:
        adapter = importlib.import_module('trackers.' + sys.argv[1]).Adapter()
    except ImportError as e:
        sys.exit('no tracker called %r in trackers/ (%s)' % (sys.argv[1], e))

    env = os.environ.get
    api = env('NOTEFIX_API', 'http://127.0.0.1:8097')
    board = env('NOTEFIX_BOARD', 'staging')
    site = env('NOTEFIX_SITE', '').rstrip('/')
    link = env('NOTEFIX_LINK', '') or (site + '{screen}?note={id}' if site else '')

    store = Store(api, board, env('NOTEFIX_SECRET', ''), by=adapter.name,
                  timeout=int(env('NOTEFIX_TIMEOUT', '20')))
    poll = int(env('NOTEFIX_POLL', '15'))
    health = Health(store.report, every=max(30, poll))

    # Fail at startup, loudly, rather than on the first note somebody waits for.
    # And say so to the store too, so Settings shows a problem rather than
    # nothing at all, which looks like it was never set up.
    try:
        adapter.configure()
    except SystemExit as e:
        health.add(adapter.name, 'issues', getattr(adapter, 'target', ''))
        problem = problem_of(str(e))
        health.trouble(adapter.name, 'setup' if problem == 'other' else problem)
        health.report(force=True)
        raise
    health.add(adapter.name, 'issues', getattr(adapter, 'target', ''), getattr(adapter, 'url', ''))
    if not link:
        log.warning('NOTEFIX_SITE is not set, so tickets will have no link back to the note.')
    if not env('NOTEFIX_SECRET'):
        log.warning('NOTEFIX_SECRET is not set. A store with NOTES_CONNECTOR_SECRET will refuse this.')

    runner = Runner(store, adapter, link,
                    check_every=int(env('NOTEFIX_CHECK', '60')),
                    give_up_at=int(env('NOTEFIX_GIVE_UP', '8')),
                    health=health)
    log.info('%s connector on board %r via %s', adapter.name, board, api)

    if env('NOTEFIX_ONCE') == '1':
        runner.checked_at = None
        runner.step()
        return
    run_until_stopped(runner.step, poll, health)


if __name__ == '__main__':
    main()
