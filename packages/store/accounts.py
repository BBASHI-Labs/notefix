"""
Accounts: who somebody is, and how they prove it.

NO PASSWORDS. Signing in is an emailed link. There is nothing to reset, nothing
to leak and nothing for anybody to reuse from another site. Google and GitHub
come later (plan, milestone 7) and end in the same place: a session.

WHAT IS STORED. A link and a session are random tokens handed to the person
once; the database keeps only their SHA-256. A stolen copy of notefix.db signs
nobody in.

A LINK WORKS ONCE, FOR FIFTEEN MINUTES, and opening it does nothing by itself:
mail scanners follow every link in a message, so the page it opens has a button,
and only pressing it spends the link. An address becomes an account when a link
sent to it is used, not when somebody types it, so typing a stranger's address
makes nothing.

This file says what happens; db.py is where it is kept, and dashboard.py is the
pages. Nothing here knows about HTTP.
"""

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import unicodedata
import urllib.parse

import db

LINK_TTL_MS = 15 * 60 * 1000
# Signed in for as long as the session is used, and a month after it last was.
SESSION_IDLE_MS = 30 * 24 * 60 * 60 * 1000
# How often `seen` is written. Every request would be a write per page view.
SESSION_TOUCH_MS = 5 * 60 * 1000

LINKS_PER_ADDRESS_PER_HOUR = 5
INVITE_TTL_MS = 14 * 24 * 60 * 60 * 1000
INVITES_PER_PROJECT_PER_DAY = int(os.environ.get('NOTEFIX_INVITES_PER_DAY', '50'))
# And a ceiling on the projects one account may own, because the invitation cap
# above is per project: without this the two multiply out to no limit at all.
# Set well above what any real team needs -- somebody with sixty live projects
# is a conversation to have, not a request to refuse silently.
PROJECTS_PER_ACCOUNT = int(os.environ.get('NOTEFIX_PROJECTS_PER_ACCOUNT', '60'))
LINKS_PER_IP_PER_HOUR = int(os.environ.get('NOTEFIX_LINKS_PER_IP', '20'))

# Who may read the server's own numbers, as addresses, comma separated. EMPTY
# MEANS NOBODY, which is the only safe default: a server nobody configured is a
# server where this page does not exist, rather than one where the first person
# to sign in can read every customer's project list.
#
# This is the SECOND lock, not the only one. In front of it sits a Cloudflare
# Access application on the path itself, and the reason for having both is that
# one of them is a setting in somebody else's dashboard: this week a hostname
# there was found pointing at the wrong container for who knows how long, and
# nothing in this repository could have told you. A check in the process cannot
# be undone by a click somewhere else.
ADMINS = frozenset(e.strip().lower() for e in os.environ.get('NOTEFIX_ADMINS', '').split(',')
                   if e.strip())


def is_admin(email):
    return bool(email) and email.strip().lower() in ADMINS


# WHO MAY MAKE AN ACCOUNT. A server somebody downloads and runs is theirs, not
# a public sign-up form: left open, any stranger who finds it can make
# projects and have it send invitation emails, with words of their choosing,
# through its owner's mail server. So a self-hosted server lets in, by
# default, the people in NOTEFIX_ADMINS (or, while that is unset, whoever
# signs in first: the person who just installed it), and after that only
# people somebody has invited.
#
#   NOTEFIX_SIGNUP=invite             the default, as above
#   NOTEFIX_SIGNUP=open               anybody at all
#   NOTEFIX_SIGNUP=acme.com,acme.ch   addresses at these domains, and invitees
#
# Every server is invite-only until its owner says otherwise.
def _signup_rule():
    raw = os.environ.get('NOTEFIX_SIGNUP', '').strip().lower()
    if not raw:
        return 'invite'
    if raw in ('open', 'invite'):
        return raw
    domains = frozenset(d.strip().lstrip('@') for d in raw.split(',') if d.strip().lstrip('@'))
    if not domains or not all(re.match(r'^[a-z0-9.-]+\.[a-z]{2,}$', d) for d in domains):
        raise SystemExit('NOTEFIX_SIGNUP is open, invite, or a list of email domains '
                         '(acme.com,acme.ch); got %r.' % raw)
    return domains


SIGNUP = _signup_rule()


class SignInFirst(Exception):
    """The invitation is for an address that already has an account."""


def has_account(store, email):
    with store.tx() as c:
        return bool(db.account_by_email(c, email))


class Closed(Exception):
    """This address may not make an account here: nobody has invited it."""


def describe_signup():
    if SIGNUP == 'open':
        return 'anybody may make an account'
    who = 'NOTEFIX_ADMINS' if ADMINS else 'the first person to sign in'
    if SIGNUP == 'invite':
        return '%s, then invited people only' % who
    return '%s, addresses at %s, and invited people' % (who, ', '.join(sorted(SIGNUP)))


def may_join(c, email, now):
    """Whether `email` may sign in here: it has an account already, or may make
    one. Asked before a sign-in link is sent, so a refused address costs the
    owner's mail server nothing."""
    if db.account_by_email(c, email):
        return True
    if SIGNUP == 'open' or email in ADMINS:
        return True
    if c.execute('SELECT 1 FROM invites WHERE email = ? AND used IS NULL AND created > ? LIMIT 1',
                 (email, now - INVITE_TTL_MS)).fetchone():
        return True
    if not ADMINS and not c.execute('SELECT 1 FROM accounts LIMIT 1').fetchone():
        return True
    return SIGNUP != 'invite' and email.rsplit('@', 1)[-1] in SIGNUP


# WHICH ADDRESS A REQUEST CAME FROM. Behind a proxy every request arrives from
# the proxy, so every limit keyed on the address would be one limit shared by
# everybody; the proxy says who it was in X-Forwarded-For. But that is a header
# anybody can send, so it is believed only when the request really came from a
# proxy: NOTEFIX_TRUST_PROXY=1 believes it from this machine and private
# networks (a proxy beside it, or in the same Docker network), and a list of
# addresses or networks (127.0.0.1,10.0.0.0/8) believes it from those only.
# Reachable directly from the internet, the header is ignored either way.
def _trusted_proxies():
    import ipaddress
    raw = os.environ.get('NOTEFIX_TRUST_PROXY', '').strip()
    if raw in ('', '0'):
        return None
    if raw == '1':
        return 'private'
    try:
        return tuple(ipaddress.ip_network(p.strip(), strict=False) for p in raw.split(',') if p.strip())
    except ValueError:
        raise SystemExit('NOTEFIX_TRUST_PROXY is 1, or a list of proxy addresses '
                         '(127.0.0.1,10.0.0.0/8); got %r.' % raw)


PROXIES = _trusted_proxies()


def from_proxy(h):
    """Whether this request came from a proxy the operator said to trust, so
    its X-Forwarded-* headers may be believed."""
    import ipaddress
    if not PROXIES:
        return False
    try:
        peer = ipaddress.ip_address(h.client_address[0])
    except (ValueError, IndexError, TypeError):
        return False
    if getattr(peer, 'ipv4_mapped', None):
        peer = peer.ipv4_mapped
    if PROXIES == 'private':
        return peer.is_loopback or peer.is_private
    return any(peer in net for net in PROXIES)


_UNTRUSTED_PROXY_SAID = []


def client_ip(h):
    """The address to count a request against."""
    peer = h.client_address[0]
    fwd = (h.headers.get('X-Forwarded-For') or '').split(',')[-1].strip()
    if fwd and from_proxy(h):
        return fwd
    if fwd and not PROXIES and not _UNTRUSTED_PROXY_SAID:
        # Said once: a proxy in front and the setting missing means every
        # visitor shares one sign-in allowance, and one person can use it up.
        _UNTRUSTED_PROXY_SAID.append(1)
        print('warning: requests arrive through a proxy (X-Forwarded-For) but '
              'NOTEFIX_TRUST_PROXY is not set, so every visitor counts as %s. '
              'Set NOTEFIX_TRUST_PROXY=1.' % peer, flush=True)
    return peer

EMAIL_RE = re.compile(r'^[^@\s<>,;:"\'()\[\]\\]{1,64}@[A-Za-z0-9.-]{1,185}\.[A-Za-z]{2,}$')
NAME_MAX = 60
PROJECT_NAME_MAX = 60
SLUG_RE = re.compile(r'^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$')
# Words a project address must not be, because they are paths or would read as
# something official.
SLUG_RESERVED = {'app', 'api', 'v1', 'embed', 'health', 'admin', 'www', 'notefix', 'default',
                 'signin', 'signout', 'account', 'new', 'help', 'docs', 'support', 'billing'}


class TooMany(Exception):
    """Too many sign-in links asked for. Said to the person as a wait, never as
    a reason, so it cannot be used to learn which addresses have accounts."""


def token():
    return secrets.token_urlsafe(32)


def digest(tok):
    return hashlib.sha256(tok.encode('utf-8')).hexdigest()


def clean_email(address):
    """The address as it is kept, or None if it is not one."""
    a = (address or '').strip()
    if len(a) > 254 or not EMAIL_RE.match(a):
        return None
    local, _, domain = a.rpartition('@')
    # The domain is case-insensitive by definition. The local part is not, in
    # theory; in practice no provider anybody uses treats it so, and two
    # accounts for Priya@ and priya@ would be a support ticket.
    return (local + '@' + domain).lower()


def mask(address):
    local, _, domain = (address or '').partition('@')
    return (local[:1] + '•••@' + domain) if domain else '•••'


def clean_name(name, most=NAME_MAX):
    n = unicodedata.normalize('NFC', ' '.join((name or '').split()))
    n = ''.join(ch for ch in n if unicodedata.category(ch)[0] != 'C')
    return n[:most]


# ---- signing in -----------------------------------------------------------------

class Limiter:
    """In memory, per process. A restart forgets, which errs towards letting
    somebody sign in; the per-address count is also checked in the database."""

    def __init__(self):
        self.hits = {}
        # The store answers on a ThreadingHTTPServer, so `allow` runs in several
        # threads at once and every line of it is read-modify-write. Without the
        # lock, requests arriving together each read the same pre-increment list
        # and each decide they are under the ceiling -- which is precisely the
        # shape of traffic a limiter exists to stop.
        self.lock = threading.Lock()

    def allow(self, key, most, window_ms, now):
        with self.lock:
            recent = [t for t in self.hits.get(key, ()) if now - t < window_ms]
            if len(recent) >= most:
                self.hits[key] = recent
                return False
            recent.append(now)
            self.hits[key] = recent
            if len(self.hits) > 10000:
                self.hits = {k: v for k, v in self.hits.items() if v and now - v[-1] < window_ms}
            return True

    def spend(self, key, units, most, window_ms, now):
        """Like `allow`, but for a caller whose cost is not one. Writing notes
        is limited by SIZE rather than by how often: one request carrying a
        megabyte of pictures is the thing worth slowing down, and a hundred
        small syncs from somebody doing an ordinary review is not.

        Over budget is refused whole. Charging part of a request and then
        refusing it would make the next honest write fail for no reason the
        person could see."""
        units = max(1, int(units))
        with self.lock:
            recent = [t for t in self.hits.get(key, ()) if now - t < window_ms]
            if len(recent) + units > most:
                self.hits[key] = recent
                return False
            recent.extend([now] * units)
            self.hits[key] = recent
            if len(self.hits) > 10000:
                self.hits = {k: v for k, v in self.hits.items() if v and now - v[-1] < window_ms}
            return True


LIMIT = Limiter()


# The code that comes with every link, for the browser the link did not open
# in. No I, O, 0 or 1, because somebody is reading this off a phone and typing
# it on a laptop.
#
# It was six, and the note beside it read "six of them is a billion". That is
# true of one address, and the lookup is not scoped to one address: the code is
# matched against EVERY outstanding link (db.use_signin_code), so a guesser does
# not have to hit the code belonging to somebody in particular, only any code
# that is live anywhere. That is a different and much smaller number, and it
# gets smaller the more people are signing in at once -- the security of the
# thing would quietly decay as the product succeeded, which is the worst shape a
# limit can have.
#
# Eight is a trillion, still two groups of four to read off a phone, and it
# leaves the per-IP ceiling below as the second lock rather than the only one.
CODE_CHARS = 'ABCDEFGHJKLMNPQRSTUVWXYZ23456789'
CODE_LEN = 8
CODES_PER_IP_PER_HOUR = int(os.environ.get('NOTEFIX_CODE_TRIES', '20'))


def new_code():
    return ''.join(secrets.choice(CODE_CHARS) for _ in range(CODE_LEN))


def show_code(code):
    """Written in two halves, which is how people read numbers back."""
    half = CODE_LEN // 2
    return code[:half] + '-' + code[half:]


def clean_code(typed):
    """What somebody typed, as the code it means: spaces, dashes and lower case
    all forgiven. '' if it cannot be one."""
    got = re.sub(r'[^A-Za-z0-9]', '', typed or '').upper()
    return got if len(got) == CODE_LEN and all(ch in CODE_CHARS for ch in got) else ''


def ask_for_link(store, email, ip, now, next_path=''):
    """A new sign-in link for `email`, which is already clean. (token for the
    link, code to type); raises TooMany. `next_path` is where using it goes."""
    hour = 60 * 60 * 1000
    if not LIMIT.allow('ip:' + (ip or ''), LINKS_PER_IP_PER_HOUR, hour, now):
        raise TooMany()
    tok = token()
    with store.tx(write=True) as c:
        if not may_join(c, email, now):
            raise Closed()
        if db.links_sent_since(c, email, now - hour) >= LINKS_PER_ADDRESS_PER_HOUR:
            raise TooMany()
        db.prune_signin(c, now - 24 * hour)
        # Two live links must never share a code. The spend is `UPDATE ... WHERE
        # code = ?` with no row limit, so a collision would mark BOTH of them
        # used and then hand back whichever row the database happened to reach
        # first -- which can be the other person's, and signs the typist into an
        # account that is not theirs. Rare is not the same as impossible, and the
        # failure is silent on both sides.
        for _ in range(8):
            code = new_code()
            if not db.signin_code_live(c, digest(code), now - LINK_TTL_MS):
                break
        else:
            raise TooMany()
        db.add_signin_link(c, digest(tok), email, now, safe_next(next_path), digest(code))
    return tok, code


def link_address(store, tok, now):
    """Who an unused link is for, without spending it: for the page that asks
    them to press Sign in."""
    if not isinstance(tok, str) or not 20 <= len(tok) <= 100:
        return None
    with store.tx() as c:
        return db.signin_link(c, digest(tok), now - LINK_TTL_MS)


def safe_next(path):
    """Only a path under /app on this server, so a link can never be made to
    send somebody somewhere else once they are signed in."""
    p = path or ''
    return p if re.match(r'^/app/[A-Za-z0-9/_?=&%.-]*$', p) and '//' not in p and len(p) < 600 else ''


def use_link(store, tok, agent, now):
    """Spend a link. (account, session token, new?, next path) or None."""
    if not isinstance(tok, str) or not 20 <= len(tok) <= 100:
        return None
    session_tok = token()
    with store.tx(write=True) as c:
        got = db.use_signin_link(c, digest(tok), now - LINK_TTL_MS, now)
        if not got:
            return None
        email, next_path = got
        acct = db.account_by_email(c, email)
        new = acct is None
        if new and not may_join(c, email, now):
            return None             # sent before the rule changed, or the first seat went
        if new:
            acct = db.create_account(c, email, now)
        db.prune_sessions(c, now - SESSION_IDLE_MS)
        db.add_session(c, digest(session_tok), acct['id'], (agent or '')[:200], now)
        db.claim_invites(c, acct['id'], email, now - INVITE_TTL_MS, now)
    return acct, session_tok, new, next_path


def use_code(store, typed, agent, ip, now):
    """Spend a link by its code, from whichever browser types it.
    (account, session token, new?, next path), or None if it does not fit.
    Guessing is limited per address: six characters are only safe while
    nobody can try them all."""
    code = clean_code(typed)
    if not code or not LIMIT.allow('code:' + (ip or ''), CODES_PER_IP_PER_HOUR, 60 * 60 * 1000, now):
        return None
    session_tok = token()
    with store.tx(write=True) as c:
        got = db.use_signin_code(c, digest(code), now - LINK_TTL_MS, now)
        if not got:
            return None
        email, next_path = got
        acct = db.account_by_email(c, email)
        new = acct is None
        if new and not may_join(c, email, now):
            return None             # sent before the rule changed, or the first seat went
        if new:
            acct = db.create_account(c, email, now)
        db.prune_sessions(c, now - SESSION_IDLE_MS)
        db.add_session(c, digest(session_tok), acct['id'], (agent or '')[:200], now)
        db.claim_invites(c, acct['id'], email, now - INVITE_TTL_MS, now)
    return acct, session_tok, new, next_path


def sign_in_confirmed(store, email, name, agent, now):
    """Somebody another service vouches for (Google, with a confirmed address):
    the same account an emailed link to that address reaches, so signing in
    either way lands in one place. Their name is taken only if the account has
    none. (account, session token, new?)"""
    session_tok = token()
    with store.tx(write=True) as c:
        acct = db.account_by_email(c, email)
        new = acct is None
        if new and not may_join(c, email, now):
            raise Closed()
        if new:
            acct = db.create_account(c, email, now)
        if name and not acct['name']:
            db.set_account_name(c, acct['id'], name)
            acct = db.account(c, acct['id'])
        db.prune_sessions(c, now - SESSION_IDLE_MS)
        db.add_session(c, digest(session_tok), acct['id'], (agent or '')[:200], now)
        db.claim_invites(c, acct['id'], email, now - INVITE_TTL_MS, now)
    return acct, session_tok, new


def signed_in(store, session_tok, now):
    """The account behind a session token, or None. Keeps a used session alive."""
    if not isinstance(session_tok, str) or not 20 <= len(session_tok) <= 100:
        return None
    h = digest(session_tok)
    with store.tx() as c:
        s = db.session(c, h)
        if not s or now - s['seen'] > SESSION_IDLE_MS:
            return None
        acct = db.account(c, s['account_id'])
    if acct and now - s['seen'] > SESSION_TOUCH_MS:
        with store.tx(write=True) as c:
            db.touch_session(c, h, now)
    return acct


def sign_out(store, session_tok):
    if isinstance(session_tok, str):
        with store.tx(write=True) as c:
            db.drop_session(c, digest(session_tok))


def sign_out_elsewhere(store, account_id, session_tok):
    """Every other browser, and every site the account is signed in on."""
    with store.tx(write=True) as c:
        db.drop_sessions(c, account_id, keep=digest(session_tok or ''))
        db.drop_site_tokens(c, account_id)


# ---- signed in on a customer's site ------------------------------------------------

def issue_site_token(store, account_id, project_id, origin, now):
    tok = token()
    with store.tx(write=True) as c:
        db.add_site_token(c, digest(tok), account_id, project_id, origin, now)
    return tok


def site_account(store, tok, project_id, origin, now):
    """The account a site token belongs to, if it is for this project on this
    site and still in use; otherwise None, and the page carries on as a guest."""
    if not isinstance(tok, str) or not 20 <= len(tok) <= 100:
        return None
    h = digest(tok)
    with store.tx() as c:
        t = db.site_token(c, h)
        if not t or t['project_id'] != project_id or t['origin'] != origin \
                or now - t['seen'] > SESSION_IDLE_MS:
            return None
        acct = db.account(c, t['account_id'])
    if acct and now - t['seen'] > SESSION_TOUCH_MS:
        with store.tx(write=True) as c:
            db.touch_site_token(c, h, now)
    return acct


def drop_site_token(store, tok):
    if isinstance(tok, str):
        with store.tx(write=True) as c:
            db.drop_site_token(c, digest(tok))


def form_key(server_key, session_tok):
    """What a signed-in form carries, so a page on another site cannot post one
    on somebody's behalf. Tied to the session, so it dies with it."""
    return hmac.new(server_key, ('form:' + (session_tok or '')).encode('utf-8'),
                    hashlib.sha256).hexdigest()[:32]


# ---- projects ---------------------------------------------------------------------

def slug_for(name):
    s = unicodedata.normalize('NFKD', name).encode('ascii', 'ignore').decode('ascii').lower()
    s = re.sub(r'[^a-z0-9]+', '-', s).strip('-')[:40].strip('-')
    return s if len(s) >= 3 else ('project-' + s).strip('-')


# Letters and digits nobody misreads when copying one off a screen: no 0 or o,
# no 1, l or i. Six of them are about 900 million addresses per name.
SLUG_TAIL = 'abcdefghjkmnpqrstuvwxyz23456789'


def random_slug(name):
    """The name, then six random letters and digits: `acme-website-k7f2q9`.
    Readable, and a project cannot be found by trying names. Always at least
    one digit, so an address with none is a word somebody chose, which is what
    the warning about guessable addresses goes by."""
    base = slug_for(name)[:33].strip('-')
    tail = [secrets.choice(SLUG_TAIL) for _ in range(5)] + [secrets.choice('23456789')]
    secrets.SystemRandom().shuffle(tail)
    return '%s-%s' % (base, ''.join(tail))


def create_project(store, account_id, name, now, guests=False):
    """The new project's address (slug). The name is already clean.
    Raises TooMany past PROJECTS_PER_ACCOUNT."""
    with store.tx(write=True) as c:
        # Invitations are capped per PROJECT, and projects were free and
        # unlimited, so the ceiling on outbound mail from one account was the
        # product of a limit and infinity. An invitation carries 120 characters
        # the sender chose, in the subject line, sent from our own domain -- so
        # what is at stake is the sending reputation the whole product runs on.
        if db.project_count(c, account_id) >= PROJECTS_PER_ACCOUNT:
            raise TooMany()
        slug = random_slug(name)
        while not SLUG_RE.match(slug) or db.slug_taken(c, slug):
            slug = random_slug(name)
        db.create_project(c, slug, name, account_id, now, guests)
    return slug


def clean_slug(text):
    """An address from what an owner typed, and a problem in words if there is
    one. Forgiving about case, spaces and accents: "Acme Staging" is acme-staging."""
    t = unicodedata.normalize('NFKD', (text or '').strip()).encode('ascii', 'ignore').decode('ascii').lower()
    s = re.sub(r'[^a-z0-9]+', '-', t).strip('-')
    if not s:
        return None, 'Type an address: letters, digits and dashes.'
    if len(s) < 3:
        return None, 'An address needs at least 3 letters or digits.'
    if len(s) > 40:
        return None, 'An address can be at most 40 characters.'
    if s in SLUG_RESERVED:
        return None, '"%s" is kept for Notefix itself. Try another.' % s
    return s, ''


def change_slug(store, project_id, slug, now):
    """'' once the project is at `slug`, or why it cannot be. Its own old
    addresses are free for it to go back to; anybody else's never are."""
    with store.tx(write=True) as c:
        holder = db.slug_holder(c, slug)
        if holder == project_id and db.project(c, project_id)['slug'] == slug:
            return ''
        if holder is not None and holder != project_id:
            return '%s is taken. Try another, or keep a random part in it.' % slug
        db.change_slug(c, project_id, slug, now)
    return ''


def clean_site(text):
    """An origin from what somebody typed ("staging.acme.com", or a whole
    address copied from the browser), and a problem in words if there is one."""
    t = (text or '').strip()
    if not t:
        return None, 'Type the address of the site, like staging.acme.com.'
    if '://' not in t:
        local = re.match(r'^(localhost|127\.0\.0\.1|\[::1\])(:\d+)?(/|$)', t)
        t = ('http://' if local else 'https://') + t
    try:
        u = urllib.parse.urlsplit(t)
        port = u.port
    except ValueError:
        return None, 'That does not look like a web address.'
    host = (u.hostname or '').lower()
    if u.scheme not in ('http', 'https') or not host or ' ' in host:
        return None, 'That does not look like a web address.'
    local = host in ('localhost', '127.0.0.1', '::1')
    if not local and not re.match(r'^[a-z0-9.-]+\.[a-z]{2,}$', host):
        return None, 'That does not look like a web address.'
    if u.scheme == 'http' and not local:
        return None, ('Notefix only runs on https sites, apart from your own computer '
                      '(localhost).')
    shown = ('[%s]' % host) if ':' in host else host
    return '%s://%s%s' % (u.scheme, shown, (':%d' % port) if port else ''), None


# ---- inviting people ---------------------------------------------------------------

def invite(store, project_id, email, invited_by, now):
    """A new invitation's token, to put in the email; raises TooMany."""
    tok = token()
    with store.tx(write=True) as c:
        if db.invites_sent_since(c, project_id, now - 24 * 60 * 60 * 1000) >= INVITES_PER_PROJECT_PER_DAY:
            raise TooMany()
        db.add_invite(c, digest(tok), project_id, email, invited_by, now)
    return tok


def invite_for(store, tok, now):
    if not isinstance(tok, str) or not 20 <= len(tok) <= 100:
        return None
    with store.tx() as c:
        return db.invite(c, digest(tok), now - INVITE_TTL_MS)


def invite_spent(store, tok):
    """What became of an invitation whose link no longer works."""
    if not isinstance(tok, str) or not 20 <= len(tok) <= 100:
        return None
    with store.tx() as c:
        return db.invite_spent(c, digest(tok))


def accept_invite(store, tok, account, agent, now):
    """Join the project. With `account` None, the invitation is also the proof
    of the address it was sent to, so it signs that address in -- but only
    into an account it makes. An address that already has an account signs in
    the ordinary way (SignInFirst): an invitation is forwarded, pasted into
    chats and left in inboxes for two weeks, and as a key to somebody's whole
    account, every other project included, that is too long and too loose.
    (invite, account, session token or None) or None."""
    if not isinstance(tok, str) or not 20 <= len(tok) <= 100:
        return None
    h = digest(tok)
    session_tok = None
    with store.tx(write=True) as c:
        inv = db.invite(c, h, now - INVITE_TTL_MS)
        if not inv:
            return None
        if account is None and db.account_by_email(c, inv['email']):
            raise SignInFirst()
        if not db.use_invite(c, h, now - INVITE_TTL_MS, now):
            return None
        if account is None:
            account = db.create_account(c, inv['email'], now)
            session_tok = token()
            db.add_session(c, digest(session_tok), account['id'], (agent or '')[:200], now)
        db.add_member(c, inv['project_id'], account['id'], 'member', now)
    return inv, account, session_tok


# ---- signed links -----------------------------------------------------------------
#
# Links in the emails a guest gets: confirm an address, change how often, stop.
# Nothing about them is stored; the signature is the proof, made with the
# server's own key, and `k` keeps one kind of link from working as another.

def _b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode('ascii')


def sign(server_key, payload):
    body = _b64(json.dumps(payload, separators=(',', ':'), sort_keys=True).encode('utf-8'))
    sig = _b64(hmac.new(server_key, ('link:' + body).encode('ascii'), hashlib.sha256).digest())
    return body + '.' + sig


def unsign(server_key, tok, kind, now):
    """The payload of a link of this kind that is intact and unexpired, or None."""
    if not isinstance(tok, str) or len(tok) > 2000 or tok.count('.') != 1:
        return None
    body, sig = tok.split('.')
    want = _b64(hmac.new(server_key, ('link:' + body).encode('ascii', 'replace'), hashlib.sha256).digest())
    if not hmac.compare_digest(want, sig):
        return None
    try:
        d = json.loads(base64.urlsafe_b64decode(body + '=' * (-len(body) % 4)))
    except (ValueError, TypeError):
        return None
    if not isinstance(d, dict) or d.get('k') != kind:
        return None
    if 'x' in d and (not isinstance(d['x'], (int, float)) or d['x'] < now):
        return None
    return d


# ---- guests ------------------------------------------------------------------------

REVIEWER_RE = re.compile(r'^[A-Za-z0-9_-]{16,64}$')


def reviewer_key_hash(key):
    return hashlib.sha256(('notefix-reviewer:' + key).encode('utf-8')).hexdigest()


def email_hash(address):
    return hashlib.sha256(('notefix-email:' + address).encode('utf-8')).hexdigest()[:32]
