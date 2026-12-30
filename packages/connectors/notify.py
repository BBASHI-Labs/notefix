#!/usr/bin/env python3
"""
The notifier: watches one board and tells people what changed, in a Slack
channel, by email, or both.

    NOTEFIX_API=http://127.0.0.1:8097 \
    NOTEFIX_BOARD=staging \
    NOTEFIX_SITE=https://staging.example.com \
    NOTIFY_SLACK_WEBHOOK=https://hooks.slack.com/services/... \
    python3 notify.py

WHY THIS EXISTS. Filing is not notifying. A walkthrough can leave thirty notes
on a staging build and nobody finds out until they happen to open the page.
Notefix is still not a chat tool and grows no inbox; this pushes a short
summary to where people already look, with a link back to each pin. Slack
reaches the team. Email reaches everyone else, and the people reviewing a
staging build are very often a client who is in nobody's Slack.

WHY IT DIFFS AND DOES NOT USE THE QUEUE. The issue queue is for work somebody
takes. A notification takes nothing, so this reads the board the way a browser
does (`GET /<board>?rev=N`) and compares it with what it last announced. It can
never claim, close or file anything.

WHY IT WAITS. The layer writes a pin the moment it is dropped, before a word is
typed, so a note with nothing in it is never news. And a saved note is often
touched again straight away: a typo fixed, a screenshot pasted, the note turned
into a decision. Announcing on first sight would post the draft and then a
correction. So a note has to stop changing for NOTIFY_SETTLE seconds before it
counts.

TWO HALVES. Noticing a change and telling somebody about it happen at
different speeds: Slack wants a burst gathered for a minute or two, an email
reader may want one summary a day. So a settled change goes into an outbox per
destination (the channel, or one person), and each outbox is emptied on its
own schedule. What is sent is read from the board at the moment of sending, so
a note edited in the meantime goes out as it now reads, and one deleted in the
meantime does not go out at all.

WHAT IT REMEMBERS. What it has announced and what is waiting in each outbox,
in one small JSON file. The first run records the board as it stands and sends
nothing, so a restart, or pointing it at a board with history, never replays
the past. An outbox is only emptied after the send succeeds, so a channel or a
mail server that is down delays a message, it does not lose one.

Stdlib only, same as the store and the runner.
"""

import base64
import hashlib
import hmac
import html
import json
import logging
import os
import smtplib
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from health import Health, run_until_stopped  # noqa: E402

log = logging.getLogger('notefix.notify')

SNIPPET_MAX = 120
MAX_LINES = 15

# The order things are listed in, in a header and on each line.
EVENTS = ('new', 'decision', 'done', 'reopened', 'agreed')
LABEL = {'new': 'New', 'decision': 'Decision', 'done': 'Done',
         'reopened': 'Reopened', 'agreed': 'Signed off'}
COUNTED = {'new': ('new', 'new'), 'decision': ('decision', 'decisions'),
           'done': ('done', 'done'), 'reopened': ('reopened', 'reopened'),
           'agreed': ('sign-off', 'sign-offs')}

EVERY = ('batch', 'daily', 'off')
ABOUT = ('all', 'mine')


# ---------------------------------------------------------------------------
# reading a note
# ---------------------------------------------------------------------------

def has_content(n):
    """A pin nobody has written on yet is not news. It may never be: the
    layer throws away a mark that was dropped and abandoned."""
    return bool((n.get('text') or '').strip() or n.get('strokes') or n.get('shots'))


def names(n):
    """Who signed off. Objects now, bare strings in boards from before that."""
    out = []
    for a in n.get('agreed') or []:
        who = a.get('by') if isinstance(a, dict) else a
        if isinstance(who, str) and who and who not in out:
            out.append(who)
    return out


def facts(n):
    """The part of a note worth announcing a change in. Everything else, the
    text being tidied, a card dragged aside, moves silently."""
    iss = n.get('issue') if isinstance(n.get('issue'), dict) else {}
    return {
        'status': n.get('status') or 'open',
        'kind': n.get('kind') or 'note',
        'agreed': sorted(names(n)),
        'ref': (iss.get('ref') or '') if iss.get('state') == 'done' else '',
    }


def changes(before, now):
    if before is None:
        return ['decision' if now['kind'] == 'decision' else 'new']
    out = []
    if now['kind'] == 'decision' and before['kind'] != 'decision':
        out.append('decision')
    if now['status'] == 'done' and before['status'] != 'done':
        out.append('done')
    elif before['status'] == 'done' and now['status'] == 'open':
        out.append('reopened')
    if [a for a in now['agreed'] if a not in before['agreed']]:
        out.append('agreed')
    return out


def first_line(n):
    """The note's first line, cut on a word, or None for a drawing or a
    screenshot with nothing written under it."""
    line = next((x.strip() for x in (n.get('text') or '').split('\n') if x.strip()), '')
    if not line:
        return None
    if len(line) > SNIPPET_MAX:
        cut = line[:SNIPPET_MAX].rsplit(' ', 1)[0]
        line = (cut or line[:SNIPPET_MAX]).rstrip(',.;:') + '…'
    return line


def wordless(n):
    return 'a drawing' if n.get('strokes') else 'a screenshot'


def link_for(template, n):
    """`{screen}` and `{id}` filled in. A template rather than site + path,
    because where a note lives depends on the install: on an embedded page it
    is the page's own path, in the harness it is the frame's address."""
    if not template:
        return ''
    screen = n.get('screen') or '/'
    if not screen.startswith('/'):
        screen = '/' + screen
    return (template.replace('{screen}', urllib.parse.quote(screen, safe='/'))
                    .replace('{id}', urllib.parse.quote(str(n.get('id') or ''), safe='')))


def safe_href(u):
    """Same rule as the layer's: a ticket link came from whatever closed the
    work, so it is only a link if it is https."""
    return u if isinstance(u, str) and u.startswith('https://') and ' ' not in u else ''


# ---------------------------------------------------------------------------
# outboxes
# ---------------------------------------------------------------------------
#
# An outbox is a list of entries, at most one per note:
#   {"id": "n1", "kinds": ["new", "done"], "agreed": ["Ana"], "at": <seen>}
# `at` is when the first change in it was noticed, which is what every
# schedule counts from.

def enqueue(box, nid, kinds, agreed, now):
    for e in box:
        if e['id'] == nid:
            break
    else:
        e = {'id': nid, 'kinds': [], 'agreed': [], 'at': now}
        box.append(e)
    for k in kinds:
        # Done and then reopened before anyone was told is no news at all.
        undo = {'done': 'reopened', 'reopened': 'done'}.get(k)
        if undo in e['kinds']:
            e['kinds'].remove(undo)
        elif k not in e['kinds']:
            e['kinds'].append(k)
    for a in agreed:
        if a not in e['agreed']:
            e['agreed'].append(a)
    if not e['kinds']:
        box.remove(e)


def describe(n, e, link_template):
    """One line of news, as plain data. Rendering it is the destination's
    business. Read from the note as it is NOW, not as it was noticed."""
    iss = n.get('issue') if isinstance(n.get('issue'), dict) else {}
    ref = facts(n)['ref']
    return {
        'kinds': [k for k in EVENTS if k in e['kinds']],
        'by': n.get('by') or '',
        'screen': str(n.get('screen') or ''),
        'text': first_line(n),
        'wordless': wordless(n),
        'agreed': e.get('agreed') or [],
        'ref': ref if ref != 'raised' else '',
        'ref_url': safe_href(iss.get('url')),
        'link': link_for(link_template, n),
        'at': n.get('created') or n.get('updated') or 0,
    }


def headline(items):
    counts = {}
    for it in items:
        for k in it['kinds']:
            counts[k] = counts.get(k, 0) + 1
    return ', '.join('%d %s' % (counts[k], COUNTED[k][0 if counts[k] == 1 else 1])
                     for k in EVENTS if k in counts)


# ---------------------------------------------------------------------------
# Slack
# ---------------------------------------------------------------------------

def slack_esc(s):
    """Slack's three. Escaping `<` is also what stops a note that says
    `<!channel>` from paging everyone."""
    return str(s).replace('&', '&amp;').replace('<', '&lt;').replace('>', '&gt;')


def slack_message(board, items):
    out = ['*Notefix · %s*: %s' % (slack_esc(board), headline(items))]
    for it in items[:MAX_LINES]:
        bits = ['• *%s*' % ', '.join(LABEL[k] for k in it['kinds'])]
        if ('new' in it['kinds'] or 'decision' in it['kinds']) and it['by']:
            bits.append(' from *%s*' % slack_esc(it['by']))
        if it['screen']:
            bits.append(' on `%s`' % slack_esc(it['screen'].replace('`', '')))
        bits.append(': ' + ('“%s”' % slack_esc(it['text']) if it['text']
                            else '_%s_' % it['wordless']))
        if 'agreed' in it['kinds'] and it['agreed']:
            bits.append(' — %s' % slack_esc(' and '.join(it['agreed'])))
        if 'done' in it['kinds'] and it['ref']:
            ref = slack_esc(it['ref'])
            bits.append(' — filed as ' + ('<%s|%s>' % (slack_esc(it['ref_url']), ref)
                                          if it['ref_url'] else ref))
        if it['link']:
            bits.append(' · <%s|Open>' % slack_esc(it['link']))
        out.append(''.join(bits))
    if len(items) > MAX_LINES:
        out.append('_…and %d more on the board_' % (len(items) - MAX_LINES))
    return '\n'.join(out)


class SlackSink:
    """Everything, to one channel, gathered for `batch` seconds."""
    name = 'slack'

    def __init__(self, send, batch=90):
        self.send = send
        self.batch = batch

    def refresh(self):
        pass

    def tick(self, now, state):
        return False

    def targets(self, n, kinds):
        return ['slack']

    def relevant(self, key, entries, live):
        return entries

    def due(self, key, entries, now):
        return now - min(e['at'] for e in entries) >= self.batch

    def deliver(self, key, board, items, now):
        self.send(slack_message(board, items))


# ---------------------------------------------------------------------------
# email
# ---------------------------------------------------------------------------

def email_hash(address):
    return hashlib.sha256(address.strip().lower().encode('utf-8')).hexdigest()[:32]


def mask(address):
    local, _, domain = address.strip().partition('@')
    return (local[:1] + '•••@' + domain) if domain else '•••'


def _b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode('ascii')


def _sign(secret, payload):
    body = _b64(json.dumps(payload, separators=(',', ':'), sort_keys=True).encode('utf-8'))
    sig = _b64(hmac.new(secret.encode('utf-8'), body.encode('ascii'), hashlib.sha256).digest())
    return body + '.' + sig


def settings_token(secret, board, address, every, about, has_names=False):
    """What the store's /<board>/email page reads. Signed, so it cannot be made
    for an address nobody sent mail to, and carrying only a hash and a masked
    copy of the address. `e` and `a` are what the page shows before the person
    has chosen anything, and `n` says whether "only my notes" can mean anything
    for them."""
    return _sign(secret, {'b': board, 'h': email_hash(address), 'm': mask(address),
                          'e': every, 'a': about, 'n': 1 if has_names else 0})


CONFIRM_DAYS = 7


def confirm_token(secret, board, address, rid, asked_ms):
    """What the store's /<board>/confirm page reads: this address, this
    browser, and a week from when it was asked."""
    return _sign(secret, {'b': board, 'h': email_hash(address), 'm': mask(address),
                          'k': 'confirm', 'r': rid,
                          'x': int(asked_ms / 1000) + CONFIRM_DAYS * 86400})


def plausible_address(addr):
    return isinstance(addr, str) and '@' in addr and len(addr) <= 254 \
        and not any(c in addr for c in '\r\n,;<> ')


def load_people(path):
    """The list the operator keeps. One entry per person:

        {"email": "ana@acme.com", "names": ["Ana"], "every": "batch", "about": "all"}

    `names` is how "mine" finds a person's notes: a note carries the name its
    author typed, not an address. `every` and `about` are defaults; what the
    person picks from the link in an email wins."""
    with open(path, encoding='utf-8') as f:
        d = json.load(f)
    if isinstance(d, dict):
        d = d.get('people')
    if not isinstance(d, list):
        raise SystemExit('%s should be a list of people, each with an "email".' % path)
    out = {}
    for p in d:
        addr = (p.get('email') or '').strip() if isinstance(p, dict) else ''
        if not plausible_address(addr):
            raise SystemExit('%s: %r is not an email address.' % (path, p))
        every = p.get('every') or 'batch'
        about = p.get('about') or 'all'
        if every not in EVERY or about not in ABOUT:
            raise SystemExit('%s: %s has every=%r about=%r. every is one of %s, about '
                             'one of %s.' % (path, addr, every, about,
                                             '/'.join(EVERY), '/'.join(ABOUT)))
        out['email:' + email_hash(addr)] = {
            'email': addr, 'every': every, 'about': about,
            'names': [x.strip().lower() for x in p.get('names') or []
                      if isinstance(x, str) and x.strip()],
            'rids': [],
        }
    return out


def digest_boundary(now, hour):
    """The most recent moment a daily summary was due, in local time."""
    t = time.localtime(now)
    at = time.mktime((t.tm_year, t.tm_mon, t.tm_mday, hour, 0, 0, 0, 0, -1))
    return at if at <= now else at - 86400


class EmailSink:
    """One outbox per person, each on that person's own schedule.

    People come from two places: the operator's file, and whoever signed up
    from the page and confirmed. The second kind is identified on notes by a
    reviewer id rather than a name, which is what lets "only my notes" work
    for somebody the operator has never heard of."""
    name = 'email'

    def __init__(self, people, mailer, board, from_addr,
                 batch=600, digest_hour=9,
                 secret='', public_api='', prefs_fetch=None, people_fetch=None):
        self.file_people = people
        self.people = dict(people)
        self.signups = {}
        self.signups_fresh = False
        self.people_fetch = people_fetch
        self.confirm_retry = {}
        self.mailer = mailer
        self.board = board
        self.from_addr = from_addr
        self.batch = batch
        self.digest_hour = digest_hour
        self.secret = secret
        self.public_api = public_api.rstrip('/')
        self.prefs_fetch = prefs_fetch
        self.chosen = {}

    def refresh(self):
        """What people picked from the link in their email, and who signed up.
        If the store cannot be asked, the last answer stands: sending to
        somebody who just said stop is the one mistake here that cannot be
        taken back, so a failure never falls back to the defaults once an
        answer has been seen."""
        if self.prefs_fetch:
            try:
                self.chosen = self.prefs_fetch() or {}
            except Exception as e:
                log.warning('could not read email settings from the store (%s), '
                            'using the last known ones', e)
        self.signups_fresh = False
        if self.people_fetch:
            try:
                self.signups = self.people_fetch() or {}
                self.signups_fresh = True
            except Exception as e:
                log.warning('could not read sign-ups from the store (%s), '
                            'using the last known ones', e)

        people = {k: dict(v, rids=[]) for k, v in self.file_people.items()}
        for h, rec in self.signups.items():
            rids = [r for r in (rec.get('rids') or []) if isinstance(r, str)]
            if not rids or not plausible_address(rec.get('email')):
                continue
            key = 'email:' + h
            if key in people:
                people[key]['rids'] = rids
            else:
                # Somebody who asked for news about their own notes. What they
                # chose when confirming is in `chosen` and wins over this.
                people[key] = {'email': rec['email'], 'every': 'batch', 'about': 'mine',
                               'names': [], 'rids': rids}
        self.people = people

    def tick(self, now, state):
        """Ask each new sign-up to confirm, once per request. Returns whether
        the state moved."""
        sent = state.setdefault('confirmations', {})
        want = {}
        for h, rec in self.signups.items():
            if not plausible_address(rec.get('email')):
                continue
            for rid, at in (rec.get('pending') or {}).items():
                want['%s:%s' % (h, rid)] = (rec['email'], rid, at)
        dirty = False
        if self.signups_fresh:
            # Only forgotten on a fresh answer. On a stale one, forgetting would
            # mean asking everybody again the moment the store came back.
            for k in [k for k in sent if k not in want]:
                del sent[k]
                dirty = True
        for k, (addr, rid, at) in want.items():
            if sent.get(k) == at or now < self.confirm_retry.get(k, 0):
                continue
            if not (self.secret and self.public_api):
                continue
            try:
                self.mailer([self.confirmation(addr, rid, at)])
            except Exception as e:
                self.confirm_retry[k] = now + 60
                log.warning('%s: could not send the confirmation (%s), trying again shortly',
                            mask(addr), e)
                continue
            self.confirm_retry.pop(k, None)
            sent[k] = at
            dirty = True
            log.info('%s: asked to confirm', mask(addr))
        return dirty

    def confirmation(self, addr, rid, at):
        link = '%s/%s/confirm?t=%s' % (self.public_api, urllib.parse.quote(self.board),
                                       confirm_token(self.secret, self.board, addr, rid, at))
        m = EmailMessage()
        m['From'] = self.from_addr
        m['To'] = addr
        m['Subject'] = 'Confirm your email for Notefix · %s' % self.board
        m['Date'] = formatdate(localtime=True)
        m['Message-ID'] = make_msgid(domain=self.from_addr.rpartition('@')[2].strip('> ') or None)
        m['Auto-Submitted'] = 'auto-generated'
        m.set_content(
            'Somebody, hopefully you, asked for news about their notes on the Notefix '
            'board "%s" to come to this address.\n\n'
            'Confirm, and choose how often:\n%s\n\n'
            'Not you? Ignore this. Nothing else is sent unless the link is used, and the '
            'request lapses in %d days.\n' % (self.board, link, CONFIRM_DAYS))
        esc = html.escape
        m.add_alternative(
            '<div style="font:15px/1.5 system-ui,-apple-system,Segoe UI,sans-serif;'
            'color:#1d1c1a;max-width:560px">'
            '<p>Somebody, hopefully you, asked for news about their notes on the Notefix '
            'board “%s” to come to this address.</p>'
            '<p><a href="%s" style="display:inline-block;padding:10px 18px;border-radius:8px;'
            'background:#1d1c1a;color:#faf9f7;text-decoration:none">Confirm</a></p>'
            '<p style="color:#6b6862;font-size:13px">Not you? Ignore this. Nothing else is '
            'sent unless the link is used, and the request lapses in %d days.</p></div>'
            % (esc(self.board), esc(link), CONFIRM_DAYS), subtype='html')
        return m

    def settings(self, key):
        p = self.people[key]
        c = self.chosen.get(key[len('email:'):]) or {}
        every = c.get('every') if c.get('every') in EVERY else p['every']
        about = c.get('about') if c.get('about') in ABOUT else p['about']
        return every, about

    def targets(self, n, kinds):
        return [k for k in self.people if self.settings(k)[0] != 'off']

    def relevant(self, key, entries, live):
        """Nobody needs an email about the note they just wrote, or the
        sign-off they just gave. "mine" narrows it to their own notes."""
        every, about = self.settings(key)
        if every == 'off':
            return []
        own = set(self.people[key]['names'])
        ids = set(self.people[key].get('rids') or [])
        out = []
        for e in entries:
            n = live[e['id']]
            by = (n.get('by') or '').strip().lower()
            theirs = bool(by and by in own) or bool(ids and n.get('byId') in ids)
            if about == 'mine' and not theirs:
                continue
            kinds = list(e['kinds'])
            # Sign-offs carry the name, and from reviewers who have one, the id.
            mine = {a.get('by') for a in n.get('agreed') or []
                    if isinstance(a, dict) and ids and a.get('id') in ids}
            agreed = [a for a in e.get('agreed') or []
                      if a.strip().lower() not in own and a not in mine]
            if theirs:
                kinds = [k for k in kinds if k not in ('new', 'decision')]
            if 'agreed' in kinds and not agreed:
                kinds.remove('agreed')
            if kinds:
                out.append(dict(e, kinds=kinds, agreed=agreed))
        return out

    def due(self, key, entries, now):
        every, _ = self.settings(key)
        oldest = min(e['at'] for e in entries)
        if every == 'daily':
            return oldest < digest_boundary(now, self.digest_hour)
        return now - oldest >= self.batch

    def settings_link(self, key):
        if not (self.secret and self.public_api):
            return ''
        p = self.people[key]
        every, about = self.settings(key)
        return '%s/%s/email?t=%s' % (self.public_api, urllib.parse.quote(self.board),
                                     settings_token(self.secret, self.board, p['email'], every,
                                                    about, bool(p['names'] or p.get('rids'))))

    def deliver(self, key, board, items, now):
        self.mailer([self.message(key, board, items)])

    def message(self, key, board, items):
        p = self.people[key]
        every, _ = self.settings(key)
        daily = every == 'daily'
        settings = self.settings_link(key)

        m = EmailMessage()
        m['From'] = self.from_addr
        m['To'] = p['email']
        m['Subject'] = ('Notefix · %s: %s summary, %s' if daily else 'Notefix · %s: %s') % (
            (board, 'daily', headline(items)) if daily else (board, headline(items)))
        m['Date'] = formatdate(localtime=True)
        m['Message-ID'] = make_msgid(domain=self.from_addr.rpartition('@')[2].strip('> ') or None)
        m['Auto-Submitted'] = 'auto-generated'
        if settings:
            # RFC 8058. Gmail and Apple Mail show their own Unsubscribe button
            # for this, and it POSTs straight to the store.
            m['List-Unsubscribe'] = '<%s>' % settings
            m['List-Unsubscribe-Post'] = 'List-Unsubscribe=One-Click'
        m.set_content(email_text(board, items, settings, daily))
        m.add_alternative(email_html(board, items, settings, daily), subtype='html')
        return m


def _email_lines(it):
    """(label, where, quote, extra) for one item, unescaped."""
    label = ', '.join(LABEL[k] for k in it['kinds'])
    where = []
    if ('new' in it['kinds'] or 'decision' in it['kinds']) and it['by']:
        where.append('from ' + it['by'])
    if it['screen']:
        where.append('on ' + it['screen'])
    extra = []
    if 'agreed' in it['kinds'] and it['agreed']:
        extra.append('signed off by ' + ' and '.join(it['agreed']))
    if 'done' in it['kinds'] and it['ref']:
        extra.append('filed as ' + it['ref'])
    return label, ' '.join(where), it['text'], extra


def email_text(board, items, settings, daily):
    out = ['Notefix · %s' % board, '', headline(items), '']
    for it in items:
        label, where, quote, extra = _email_lines(it)
        out.append('%s%s' % (label, (' — ' + where) if where else ''))
        out.append('“%s”' % quote if quote else '(%s)' % it['wordless'])
        for x in extra:
            out.append(x[0].upper() + x[1:] + ('  ' + it['ref_url'] if x.startswith('filed') and it['ref_url'] else ''))
        if it['link']:
            out.append('Open: ' + it['link'])
        out.append('')
    out.append('--')
    out.append('You get these emails about the Notefix board "%s", %s.'
               % (board, 'once a day' if daily else 'a few minutes after something changes'))
    if settings:
        out.append('Change how often, or stop: ' + settings)
    return '\n'.join(out) + '\n'


def email_html(board, items, settings, daily):
    esc = html.escape
    rows = []
    for it in items:
        label, where, quote, extra = _email_lines(it)
        bits = ['<p style="margin:0 0 4px"><strong>%s</strong>%s</p>'
                % (esc(label), (' <span style="color:#6b6862">%s</span>' % esc(where)) if where else '')]
        bits.append('<p style="margin:0 0 4px">%s</p>'
                    % ('“%s”' % esc(quote) if quote else '<em>%s</em>' % esc(it['wordless'])))
        for x in extra:
            text = esc(x[0].upper() + x[1:])
            if x.startswith('filed') and it['ref_url']:
                text = 'Filed as <a href="%s">%s</a>' % (esc(it['ref_url']), esc(it['ref']))
            bits.append('<p style="margin:0 0 4px;color:#6b6862">%s</p>' % text)
        if it['link']:
            bits.append('<p style="margin:0"><a href="%s">Open the note</a></p>' % esc(it['link']))
        rows.append('<div style="padding:14px 0;border-top:1px solid #e4e1dc">%s</div>' % ''.join(bits))
    foot = 'You get these emails about the Notefix board “%s”, %s.' % (
        esc(board), 'once a day' if daily else 'a few minutes after something changes')
    if settings:
        foot += ' <a href="%s">Change how often, or stop</a>.' % esc(settings)
    return ('<div style="font:15px/1.5 system-ui,-apple-system,Segoe UI,sans-serif;'
            'color:#1d1c1a;max-width:560px">'
            '<p style="margin:0;color:#6b6862">Notefix · %s</p>'
            '<h1 style="font-size:20px;margin:4px 0 12px">%s</h1>%s'
            '<p style="margin:20px 0 0;padding-top:14px;border-top:1px solid #e4e1dc;'
            'color:#6b6862;font-size:13px">%s</p></div>'
            % (esc(board), esc(headline(items)), ''.join(rows), foot))


def smtp_mailer(host, port, user, password, tls, timeout):
    def send(messages):
        if tls == 'ssl':
            s = smtplib.SMTP_SSL(host, port, timeout=timeout,
                                 context=ssl.create_default_context())
        else:
            s = smtplib.SMTP(host, port, timeout=timeout)
        try:
            if tls == 'starttls':
                s.starttls(context=ssl.create_default_context())
            if user:
                s.login(user, password)
            for m in messages:
                s.send_message(m)
        finally:
            try:
                s.quit()
            except Exception:
                pass
    return send


# ---------------------------------------------------------------------------
# when a connection breaks
# ---------------------------------------------------------------------------

CONN_NAME = {'github': 'GitHub Issues', 'jira': 'Jira', 'trello': 'Trello',
             'slack': 'Slack', 'email': 'Email'}

# The same words as the page's Settings, so the alert and the row agree.
CONN_PROBLEM = {
    'key':     'The key it uses has stopped working, most likely expired or revoked.',
    'missing': 'It cannot find where it sends things. Renamed, deleted, or access taken away?',
    'offline': 'The service is not answering. Nothing is lost, it keeps trying.',
    'setup':   'It could not start: its settings on the server need a look.',
    'other':   'Something went wrong. Its log on the server says what.',
}


class Alerts:
    """Tell the team, once, when a connection on the board breaks, and once when
    it works again. Read from the same `GET /<board>/connections` as the page's
    Settings, so a broken tracker is noticed even though this process is not the
    tracker.

    ONCE, AND NOT FOR A BLIP. A problem has to last `after` seconds before it is
    announced, so a tracker that times out once at 3am does not wake a channel.
    The same problem is never announced twice; a different one is. A connection
    turned off on purpose is not a problem and says nothing.

    WHERE. The Slack channel, unless it is Slack that broke, and `email`, an
    address for whoever runs the server, when there is one. Never the people who
    signed up for news about their notes: a client reviewing a page has no use for
    "the Jira key expired"."""

    def __init__(self, board, slack=None, email=None, after=120):
        self.board = board
        self.slack = slack          # send(text)
        self.email = email          # send(subject, body)
        self.after = after

    def step(self, now, state, conns):
        """`conns` as `GET /<board>/connections` lists them. Returns True if
        `state` changed."""
        seen = state.setdefault('alerts', {})
        live = {c['kind']: c for c in conns if isinstance(c, dict) and c.get('kind')}
        dirty = False
        for kind, c in live.items():
            rec = seen.get(kind)
            if c.get('state') == 'paused':
                continue                        # on hold, not broken and not fixed
            if c.get('state') in ('problem', 'stopped'):
                sig = [c['state'], c.get('problem') or '']
                if not rec or rec.get('sig') != sig:
                    seen[kind] = {'sig': sig, 'since': now, 'told': False,
                                  'owed': bool(rec and (rec.get('told') or rec.get('owed')))}
                    dirty = True
                elif not rec['told'] and now - rec['since'] >= self.after:
                    if self._send(kind, c, broken=True):
                        rec['told'] = True
                        dirty = True
            elif rec:
                if (rec.get('told') or rec.get('owed')) and not self._send(kind, c, broken=False):
                    continue                    # try again next time
                del seen[kind]
                dirty = True
        for gone in [k for k in seen if k not in live]:
            del seen[gone]                      # turned off on purpose
            dirty = True
        return dirty

    def words(self, kind, c, broken):
        name = CONN_NAME.get(kind, kind)
        if not broken:
            return '%s is working again' % name, '%s is working again.' % name
        if c.get('state') == 'stopped':
            head = '%s is not running' % name
            text = '%s is not running: nothing has been heard from it for %s.' % (
                name, _ago(c.get('seenAgo') or 0))
        else:
            head = '%s has stopped working' % name
            text = '%s has stopped working. %s' % (name, CONN_PROBLEM.get(c.get('problem'), CONN_PROBLEM['other']))
        if c.get('role') == 'issues':
            text += ' Notes sent to %s wait on the board until it is fixed.' % name
        return head, text + ' Whoever runs the Notefix server can fix it.'

    def _send(self, kind, c, broken):
        head, text = self.words(kind, c, broken)
        delivered = False
        tried = False
        if self.slack and kind != 'slack':
            tried = True
            try:
                self.slack('%s *Notefix · %s*: %s' % ('⚠️' if broken else '✅', self.board, text))
                delivered = True
            except Exception as e:
                log.warning('could not post the %s alert to Slack (%s)', kind, e)
        if self.email:
            tried = True
            try:
                self.email('Notefix · %s: %s' % (self.board, head), text + '\n')
                delivered = True
            except Exception as e:
                log.warning('could not email the %s alert (%s)', kind, e)
        if delivered or not tried:
            log.info('alert: %s', text)
        return delivered or not tried


def _ago(seconds):
    if seconds < 90:
        return 'a minute'
    if seconds < 3600:
        return '%d minutes' % round(seconds / 60)
    if seconds < 5400:
        return 'an hour'
    return '%d hours' % round(seconds / 3600)


# ---------------------------------------------------------------------------
# the notifier
# ---------------------------------------------------------------------------

class Notifier:
    """One board, any number of destinations. `fetch(rev)` returns the store's
    answer to `GET /<board>?rev=`. Destinations and the clock are passed in so
    the whole thing runs against a fake clock in the tests."""

    def __init__(self, board, fetch, sinks, state_path, settle=30,
                 link_template='', retry_base=60, retry_ceil=3600, health=None, alerts=None,
                 connections=None, watch_every=30):
        self.board = board
        self.health = health
        self.alerts = alerts
        # What is connected, read from the store: which destinations are paused
        # from Settings, and what the alerts watch.
        self.connections = connections
        self.watch_every = watch_every
        self.watched_at = None
        self.paused = set()
        self.fetch = fetch
        self.sinks = {s.name: s for s in sinks}
        self.state_path = state_path
        self.settle = settle
        self.link_template = link_template
        self.retry_base = retry_base
        self.retry_ceil = retry_ceil
        self.rev = None
        self.notes = []
        self.retry = {}          # outbox key -> [failures, not before]
        self.state = self._load()

    def _load(self):
        try:
            with open(self.state_path, encoding='utf-8') as f:
                d = json.load(f)
        except FileNotFoundError:
            return None
        if not isinstance(d, dict) or not isinstance(d.get('announced'), dict):
            # Not ours, or damaged. Refusing is better than starting over, which
            # would quietly swallow everything that changed while it was broken.
            raise SystemExit('%s is not a notifier state file. Move it aside to '
                             'start fresh.' % self.state_path)
        d.setdefault('seen', {})
        d.setdefault('outbox', {})
        d.pop('pendingSince', None)
        return d

    def _save(self):
        """tmp and os.replace, like the store: a crash mid-write leaves the old
        state, never half of one."""
        os.makedirs(os.path.dirname(os.path.abspath(self.state_path)), exist_ok=True)
        tmp = self.state_path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(self.state, f, separators=(',', ':'))
        os.replace(tmp, self.state_path)

    def step(self, now=None):
        """One pass. Returns how many outboxes it delivered."""
        now = time.time() if now is None else now
        try:
            d = self.fetch(self.rev)
        except Exception as e:
            log.warning('could not read the board (%s), will try again', e)
            return 0
        if d.get('changed', True):
            self.notes = [n for n in (d.get('notes') or [])
                          if isinstance(n, dict) and n.get('id')]
        self.rev = d.get('rev')
        live = {str(n['id']): n for n in self.notes}

        if self.state is None:
            self.state = {'v': 2, 'board': self.board, 'seen': {}, 'outbox': {},
                          'announced': {i: facts(n) for i, n in live.items() if has_content(n)}}
            self._save()
            log.info('first run: recorded %d note(s) as already known, nothing sent',
                     len(self.state['announced']))
            self._report()
            return 0

        dirty = False
        for s in self.sinks.values():
            s.refresh()
            dirty = s.tick(now, self.state) or dirty

        if self.connections and (self.watched_at is None or now - self.watched_at >= self.watch_every):
            self.watched_at = now
            try:
                conns = self.connections()
                self.paused = {c.get('kind') for c in conns if isinstance(c, dict) and c.get('paused')}
                if self.alerts:
                    dirty = self.alerts.step(now, self.state, conns) or dirty
            except Exception as e:
                log.debug('could not read connections (%s)', e)

        dirty = self._notice(live, now) or dirty
        sent = 0
        for key in list(self.state['outbox']):
            got = self._flush(key, live, now)
            if got is None:
                continue
            dirty = True
            sent += got
        if dirty:
            self._save()
        self._report()
        return sent

    def _report(self):
        """How each destination is doing, for the page's Settings."""
        if not self.health:
            return
        email = self.sinks.get('email')
        if email is not None:
            n = len(email.people)
            self.health.target('email', '1 person' if n == 1 else '%d people' % n)
        self.health.report()

    def _notice(self, live, now):
        """Half one: settled changes into outboxes."""
        st = self.state
        announced, seen = st['announced'], st['seen']
        dirty = False

        for table in (announced, seen):
            for gone in [i for i in table if i not in live]:
                del table[gone]
                dirty = True

        for nid, n in live.items():
            if not has_content(n):
                continue
            stamp = n.get('updated') or 0
            s = seen.get(nid)
            if not s or s[0] != stamp:
                # Measured by when THIS process saw it change, not by the
                # note's own stamp, which is a reviewer's browser clock.
                seen[nid] = [stamp, now]
                dirty = True
                continue
            if now - s[1] < self.settle:
                continue
            f = facts(n)
            before = announced.get(nid)
            if before == f:
                continue
            what = changes(before, f)
            agreed = [a for a in f['agreed'] if a not in (before or {}).get('agreed', [])]
            announced[nid] = f
            dirty = True
            if not what:
                continue
            for sink in self.sinks.values():
                for key in sink.targets(n, what):
                    enqueue(st['outbox'].setdefault(key, []), nid, what, agreed, now)
        return dirty

    def _flush(self, key, live, now):
        """Half two: one outbox, if it is due. None if nothing moved, else the
        number delivered (0 or 1)."""
        box = self.state['outbox'][key]
        sink = self.sinks.get(key.split(':', 1)[0])
        if sink is not None and sink.name in self.paused:
            # Paused from Settings. Dropped rather than held, so resuming does
            # not empty an hour of backlog into the channel at once.
            del self.state['outbox'][key]
            return 0
        if sink is None or (sink.name == 'email' and key not in sink.people):
            # A destination that has been removed from the config since.
            del self.state['outbox'][key]
            return 0

        entries = sink.relevant(key, [e for e in box if e['id'] in live], live)
        if not entries:
            del self.state['outbox'][key]
            self.retry.pop(key, None)
            return 0
        if len(entries) != len(box):
            self.state['outbox'][key] = box = entries
            moved = 0
        else:
            moved = None

        r = self.retry.get(key)
        if (r and now < r[1]) or not sink.due(key, entries, now):
            return moved

        items = sorted((describe(live[e['id']], e, self.link_template) for e in entries),
                       key=lambda it: it['at'])
        try:
            sink.deliver(key, self.board, items, now)
        except Exception as e:
            r = self.retry.setdefault(key, [0, 0])
            r[0] += 1
            wait = min(self.retry_base * (2 ** (r[0] - 1)), self.retry_ceil)
            r[1] = now + wait
            log.warning('%s: could not deliver %d change(s) (%s), next try in %ds',
                        self._who(key), len(items), e, wait)
            if self.health:
                self.health.trouble(sink.name, e)
            return moved

        del self.state['outbox'][key]
        self.retry.pop(key, None)
        if self.health:
            self.health.fine(sink.name)
        log.info('%s: delivered %d change(s)', self._who(key), len(items))
        return 1

    def _who(self, key):
        sink = self.sinks.get(key.split(':', 1)[0])
        if sink is not None and sink.name == 'email' and key in sink.people:
            return mask(sink.people[key]['email'])
        return key


# ---------------------------------------------------------------------------
# wiring
# ---------------------------------------------------------------------------

def store_fetcher(api, board, timeout):
    def fetch(rev):
        url = '%s/%s' % (api, urllib.parse.quote(board))
        if rev is not None:
            url += '?rev=%d' % rev
        req = urllib.request.Request(url, headers={'Accept': 'application/json'})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            d = json.loads(r.read().decode('utf-8') or '{}')
        if not d.get('ok'):
            raise RuntimeError('the store refused: %s' % d.get('error'))
        return d
    return fetch


def prefs_fetcher(api, board, secret, timeout):
    def fetch():
        req = urllib.request.Request('%s/%s/email-prefs' % (api, urllib.parse.quote(board)),
                                     headers={'Accept': 'application/json',
                                              'Authorization': 'Bearer ' + secret})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            d = json.loads(r.read().decode('utf-8') or '{}')
        if not d.get('ok'):
            raise RuntimeError('the store refused: %s' % d.get('error'))
        return d.get('prefs') or {}
    return fetch


def people_fetcher(api, board, secret, timeout):
    def fetch():
        req = urllib.request.Request('%s/%s/people' % (api, urllib.parse.quote(board)),
                                     headers={'Accept': 'application/json',
                                              'Authorization': 'Bearer ' + secret})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            d = json.loads(r.read().decode('utf-8') or '{}')
        if not d.get('ok'):
            raise RuntimeError('the store refused: %s' % d.get('error'))
        return d.get('people') or {}
    return fetch


def connections_fetcher(api, board, timeout):
    def fetch():
        with urllib.request.urlopen('%s/%s/connections' % (api, urllib.parse.quote(board)),
                                    timeout=timeout) as r:
            return json.loads(r.read().decode('utf-8')).get('connections') or []
    return fetch


def poster(api, path, secret, timeout):
    """POST JSON to the store, with the secret when there is one."""
    def post(body):
        req = urllib.request.Request(api + path, data=json.dumps(body).encode('utf-8'),
                                     method='POST', headers={'Content-Type': 'application/json'})
        if secret:
            req.add_header('Authorization', 'Bearer ' + secret)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            r.read()
    return post


def slack_sender(webhook, timeout):
    def send(text):
        body = json.dumps({'text': text, 'unfurl_links': False,
                           'unfurl_media': False}).encode('utf-8')
        req = urllib.request.Request(webhook, data=body, method='POST',
                                     headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            r.read()
    return send


def main():
    logging.basicConfig(
        level=os.environ.get('NOTEFIX_LOG', 'INFO').upper(),
        format='%(asctime)s %(levelname)s %(name)s %(message)s')
    env = os.environ.get

    api = env('NOTEFIX_API', 'http://127.0.0.1:8097').rstrip('/')
    board = env('NOTEFIX_BOARD', 'staging')
    site = env('NOTEFIX_SITE', '').rstrip('/')
    link = env('NOTEFIX_LINK', '') or (site + '{screen}?note={id}' if site else '')
    poll = int(env('NOTEFIX_POLL', '15'))
    timeout = int(env('NOTEFIX_TIMEOUT', '20'))
    once = env('NOTEFIX_ONCE', '') == '1'
    dry = env('NOTEFIX_DRY_RUN', '') == '1'
    state = env('NOTIFY_STATE', '') or 'notefix-notify-%s.json' % board
    secret = env('NOTEFIX_SECRET', '')
    sinks = []

    webhook = env('NOTIFY_SLACK_WEBHOOK', '').strip()
    if webhook:
        if not webhook.startswith('https://'):
            sys.exit('NOTIFY_SLACK_WEBHOOK must be an https URL.')
        send = (lambda text: log.info('would post to Slack:\n%s', text)) if dry \
            else slack_sender(webhook, timeout)
        sinks.append(SlackSink(send, batch=int(env('NOTIFY_BATCH', '90'))))

    people_path = env('NOTIFY_EMAIL_PEOPLE', '').strip()
    # Email is on with a people file, or with a mail server alone: then the
    # only people are the ones who sign up from the page.
    if people_path or env('NOTIFY_SMTP_HOST', '').strip():
        people = load_people(people_path) if people_path else {}
        public = env('NOTEFIX_PUBLIC_API', '').rstrip('/')
        from_addr = env('NOTIFY_EMAIL_FROM', '').strip()
        host = env('NOTIFY_SMTP_HOST', '').strip()
        # Every email carries a way to stop them. That needs the link, and the
        # link needs both the secret and an address the reader can reach.
        if not dry:
            missing = [k for k, v in (('NOTIFY_EMAIL_FROM', from_addr), ('NOTIFY_SMTP_HOST', host),
                                      ('NOTEFIX_SECRET', secret), ('NOTEFIX_PUBLIC_API', public))
                       if not v]
            if missing:
                sys.exit('Email needs %s. NOTEFIX_SECRET must match NOTES_CONNECTOR_SECRET on '
                         'the store, and NOTEFIX_PUBLIC_API is the store as a reader\'s browser '
                         'reaches it, because every email links to a page where the reader can '
                         'change how often they hear, or stop.' % ', '.join(missing))
            if not public.startswith('https://') and not public.startswith('http://127.') \
                    and not public.startswith('http://localhost'):
                sys.exit('NOTEFIX_PUBLIC_API must be https: it carries the link people use '
                         'to unsubscribe.')
        if dry:
            def mailer(messages):
                for m in messages:
                    log.info('would email %s: %s\n%s', m['To'], m['Subject'],
                             m.get_body(('plain',)).get_content())
        else:
            tls = env('NOTIFY_SMTP_TLS', 'starttls')
            if tls not in ('starttls', 'ssl', 'none'):
                sys.exit('NOTIFY_SMTP_TLS is one of starttls, ssl, none.')
            mailer = smtp_mailer(host, int(env('NOTIFY_SMTP_PORT', '465' if tls == 'ssl' else '587')),
                                 env('NOTIFY_SMTP_USER', ''), env('NOTIFY_SMTP_PASSWORD', ''),
                                 tls, timeout)
        sinks.append(EmailSink(
            people, mailer, board, from_addr or 'notefix@localhost',
            batch=int(env('NOTIFY_EMAIL_BATCH', '600')),
            digest_hour=int(env('NOTIFY_DIGEST_HOUR', '9')),
            secret=secret, public_api=public,
            prefs_fetch=prefs_fetcher(api, board, secret, timeout) if secret else None,
            people_fetch=people_fetcher(api, board, secret, timeout) if secret else None))

    if not sinks:
        sys.exit('Nowhere to send anything. Set NOTIFY_SLACK_WEBHOOK, or the SMTP settings '
                 '(with NOTIFY_EMAIL_PEOPLE if you want a list of your own), or both.')

    fetch = store_fetcher(api, board, timeout)

    # Prove the board now. A notifier pointed at a board that does not exist
    # would otherwise sit there quietly announcing nothing, which looks exactly
    # like a quiet day.
    try:
        fetch(None)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            sys.exit('%s has no board called %r. Check NOTEFIX_BOARD against '
                     'NOTES_BOARDS on the store.' % (api, board))
        log.warning('the store answered %s at startup, carrying on', e.code)
    except Exception as e:
        log.warning('could not reach the store at %s (%s), carrying on', api, e)

    # And the secret, for the same reason: a wrong one means nobody's
    # "stop emailing me" is being read, and nobody's sign-up either. Reading
    # sign-ups is also what switches the sign-up box on in the page.
    email = next((s for s in sinks if s.name == 'email'), None)
    if email and email.people_fetch:
        try:
            email.people_fetch()
        except urllib.error.HTTPError as e:
            if e.code == 403:
                sys.exit('The store refused NOTEFIX_SECRET. It must match '
                         'NOTES_CONNECTOR_SECRET on the store.')
            log.warning('could not read email settings at startup (%s), carrying on', e)
        except Exception as e:
            log.warning('could not read email settings at startup (%s), carrying on', e)

    if not link:
        log.warning('NOTEFIX_SITE is not set, so messages will have no link back '
                    'to the note.')

    # What Settings on the page shows this board is connected to. Not in a dry
    # run, which sends nothing and should not look as if it does.
    health = None
    if not dry:
        health = Health(poster(api, '/%s/connectors' % urllib.parse.quote(board), secret, timeout),
                        every=max(30, poll))
        for s in sinks:
            health.add(s.name, 'messages',
                       env('NOTIFY_SLACK_CHANNEL', '').strip() if s.name == 'slack' else '')

    # When a connection on the board breaks: the channel, and whoever runs this.
    alerts = None
    if env('NOTIFY_ALERTS', 'on').strip().lower() != 'off':
        slack_send = next((s.send for s in sinks if s.name == 'slack'), None)
        alert_to = env('NOTIFY_ALERT_EMAIL', '').strip()
        alert_mail = None
        if alert_to:
            mail_sink = next((s for s in sinks if s.name == 'email'), None)
            if mail_sink is None:
                sys.exit('NOTIFY_ALERT_EMAIL needs the mail settings (NOTIFY_SMTP_HOST and the rest).')

            def alert_mail(subject, body, _sink=mail_sink, _to=alert_to):
                m = EmailMessage()
                m['From'] = _sink.from_addr
                m['To'] = _to
                m['Subject'] = subject
                m['Date'] = formatdate(localtime=True)
                m['Message-ID'] = make_msgid(domain=_sink.from_addr.rpartition('@')[2].strip('> ') or None)
                m['Auto-Submitted'] = 'auto-generated'
                m.set_content(body)
                _sink.mailer([m])
        if slack_send or alert_mail:
            alerts = Alerts(board, slack=slack_send, email=alert_mail,
                            after=int(env('NOTIFY_ALERT_AFTER', '120')))

    n = Notifier(board, fetch, sinks, state,
                 settle=int(env('NOTIFY_SETTLE', '30')), link_template=link, health=health,
                 alerts=alerts, connections=connections_fetcher(api, board, timeout),
                 watch_every=max(15, poll))
    log.info('notifier on board %r via %s to %s, state in %s%s',
             board, api, ' and '.join(s.name for s in sinks),
             os.path.abspath(state), ' (dry run)' if dry else '')

    if once:
        n.step()
        return
    run_until_stopped(n.step, poll, health)


if __name__ == '__main__':
    main()
