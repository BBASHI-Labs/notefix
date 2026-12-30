"""
One-click connecting: sign in to the tool and allow, instead of making a key.

    GitHub   a GitHub App. The owner installs it on the repositories they pick,
             on GitHub's own page, and Notefix opens issues as the app. No
             personal token exists for anybody to leak.
    Jira     Atlassian's sign-in (OAuth 2.0, three-legged), refreshed by the
             server as it expires.
    Trello   Trello's own "Allow" page, which hands the token back to the
             dashboard instead of showing it to copy.
    Slack    "Add to Slack": the owner picks the channel on Slack's page.

EACH IS ON ONLY WHEN IT IS SET UP, with the app registered with the tool and its
details in the environment (docs: self-hosting, "One-click connecting"). Cloud
has all four. A self-hosted server can register its own, or not: without them
the dashboard offers the guided key setup, as before. Same code either way.

    NOTEFIX_GITHUB_APP_SLUG, NOTEFIX_GITHUB_APP_ID, NOTEFIX_GITHUB_CLIENT_ID,
    NOTEFIX_GITHUB_CLIENT_SECRET, NOTEFIX_GITHUB_APP_KEY (the .pem file's path)
    NOTEFIX_ATLASSIAN_CLIENT_ID, NOTEFIX_ATLASSIAN_CLIENT_SECRET
    NOTEFIX_TRELLO_KEY
    NOTEFIX_SLACK_CLIENT_ID, NOTEFIX_SLACK_CLIENT_SECRET

    NOTEFIX_GOOGLE_CLIENT_ID, NOTEFIX_GOOGLE_CLIENT_SECRET (Sign in with Google)
    (Sign in with GitHub is the GitHub App's, with Email addresses: Read-only.)

Every app's callback is <public address>/app/oauth/<github|jira|trello|slack|google>.

THE STATE. What goes to the tool and comes back is sealed with the vault key
and names the project, the tool, the dashboard session that started it, and
when it lapses. A callback that does not carry one made for this session is
refused, so nobody can finish connecting their own account into somebody
else's project by sending them a link.

THE GITHUB APP'S KEY. GitHub wants a JWT signed with RS256 before it hands out
an installation's token, and the standard library has no RSA. The signature is
written here: PKCS#1 v1.5 over SHA-256, with the private key's CRT parts,
blinded so its timing says nothing about the key, and checked against the
public key before it is used.
"""

import base64
import hashlib
import json
import math
import os
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

import accounts
import vault


def env(name, default=''):
    return os.environ.get(name, default).strip()


GITHUB_WEB = env('NOTEFIX_GITHUB_WEB', 'https://github.com').rstrip('/')
GITHUB_API = env('GITHUB_API', 'https://api.github.com').rstrip('/')
ATLASSIAN_AUTH = env('NOTEFIX_ATLASSIAN_AUTH', 'https://auth.atlassian.com').rstrip('/')
ATLASSIAN_API = env('NOTEFIX_ATLASSIAN_API', 'https://api.atlassian.com').rstrip('/')
SLACK_WEB = env('NOTEFIX_SLACK_WEB', 'https://slack.com').rstrip('/')
SLACK_API = env('NOTEFIX_SLACK_API', 'https://slack.com/api').rstrip('/')
TRELLO_WEB = env('NOTEFIX_TRELLO_WEB', 'https://trello.com').rstrip('/')
GOOGLE_AUTH = env('NOTEFIX_GOOGLE_AUTH', 'https://accounts.google.com').rstrip('/')
GOOGLE_TOKEN = env('NOTEFIX_GOOGLE_TOKEN', 'https://oauth2.googleapis.com').rstrip('/')
GOOGLE_API = env('NOTEFIX_GOOGLE_API', 'https://openidconnect.googleapis.com').rstrip('/')

# What Notefix asks Jira for: to read and write issues, who is signed in, to
# keep working after an hour, and the boards and sprints for "put new issues in
# the current sprint". The app in Atlassian's console needs the same.
ATLASSIAN_SCOPES = env('NOTEFIX_ATLASSIAN_SCOPES', ' '.join([
    'read:jira-work', 'write:jira-work', 'read:jira-user', 'offline_access',
    'read:board-scope:jira-software', 'read:sprint:jira-software', 'write:sprint:jira-software',
    'read:project:jira']))

STATE_TTL_MS = 30 * 60 * 1000
TIMEOUT = 20


class Failed(Exception):
    """Said to the owner as it is."""


def enabled(kind):
    if kind == 'github':
        return all(env(n) for n in ('NOTEFIX_GITHUB_APP_SLUG', 'NOTEFIX_GITHUB_APP_ID', 'NOTEFIX_GITHUB_CLIENT_ID',
                                    'NOTEFIX_GITHUB_CLIENT_SECRET', 'NOTEFIX_GITHUB_APP_KEY'))
    if kind == 'jira':
        return bool(env('NOTEFIX_ATLASSIAN_CLIENT_ID') and env('NOTEFIX_ATLASSIAN_CLIENT_SECRET'))
    if kind == 'trello':
        return bool(env('NOTEFIX_TRELLO_KEY'))
    if kind == 'slack':
        return bool(env('NOTEFIX_SLACK_CLIENT_ID') and env('NOTEFIX_SLACK_CLIENT_SECRET'))
    if kind == 'google':
        return bool(env('NOTEFIX_GOOGLE_CLIENT_ID') and env('NOTEFIX_GOOGLE_CLIENT_SECRET'))
    return False


def now_ms():
    return int(time.time() * 1000)


# ---- the state ----------------------------------------------------------------------

def make_state(key, project_id, kind, session_tok):
    return vault.seal(key, {'p': project_id, 'k': kind, 's': accounts.digest(session_tok)[:32],
                            'x': now_ms() + STATE_TTL_MS, 'n': secrets.token_hex(8)})


def read_state(key, text, kind, session_tok):
    """The project id the state was made for, or None."""
    try:
        d = vault.unseal(key, text or '')
    except (vault.Unreadable, ValueError):
        return None
    if not isinstance(d, dict) or d.get('k') != kind or d.get('x', 0) < now_ms() or \
            d.get('s') != accounts.digest(session_tok or '')[:32]:
        return None
    return d.get('p')


# ---- talking to the tools --------------------------------------------------------------

def call(method, url, data=None, form=None, token=None, headers=None, what='the service'):
    body = None
    h = {'Accept': 'application/json', 'User-Agent': 'notefix'}
    if form is not None:
        body = urllib.parse.urlencode(form).encode('utf-8')
        h['Content-Type'] = 'application/x-www-form-urlencoded'
    elif data is not None:
        body = json.dumps(data).encode('utf-8')
        h['Content-Type'] = 'application/json'
    if token:
        h['Authorization'] = 'Bearer ' + token
    h.update(headers or {})
    req = urllib.request.Request(url, data=body, method=method, headers=h)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            raw = r.read().decode('utf-8')
    except urllib.error.HTTPError as e:
        detail = e.read().decode('utf-8', 'replace')[:300]
        try:
            j = json.loads(detail)
            detail = j.get('error_description') or j.get('message') or j.get('error') or detail
        except ValueError:
            pass
        raise Failed('%s said %s: %s' % (what, e.code, detail))
    except OSError as e:
        raise Failed('Could not reach %s (%s). Try again.' % (what, e))
    try:
        return json.loads(raw) if raw.strip() else {}
    except ValueError:
        raise Failed('%s answered with something that is not JSON.' % what)


def callback_url(public, kind):
    return '%s/app/oauth/%s' % (public, kind)


# ---- signing in with Google or GitHub ------------------------------------------------------
#
# Not connecting a tool: somebody who is not signed in yet proves who they are.
# So the state cannot name a session. It names this browser instead, by a
# random value in a short-lived cookie set when the round trip starts, and a
# return that does not carry the state made for that cookie is refused. That
# is what stops somebody signing you in to THEIR account by sending you the
# end of their own round trip.
#
# Either way the answer is a name and an address the service says is confirmed.
# An unconfirmed one signs nobody in, since the address is what picks the
# account. Google: openid email profile. GitHub: the same GitHub App that opens
# issues, with the account permission to read email addresses, and the same
# callback address, told apart by the state.

def signin_state(key, kind, browser, next_path):
    return vault.seal(key, {'k': 'signin:' + kind, 'b': accounts.digest(browser)[:32],
                            'x': now_ms() + STATE_TTL_MS, 'next': next_path, 'n': secrets.token_hex(8)})


def is_signin_state(key, text):
    """Whether a state is for signing in rather than connecting a tool, so one
    callback address can serve GitHub both ways. Says nothing about whether
    it is still good: read_signin_state does that."""
    try:
        d = vault.unseal(key, text or '')
    except (vault.Unreadable, ValueError):
        return False
    return isinstance(d, dict) and str(d.get('k', '')).startswith('signin:')


def read_signin_state(key, text, kind, browser):
    """Where to go once signed in ('' for the usual place), or None."""
    if not browser:
        return None
    try:
        d = vault.unseal(key, text or '')
    except (vault.Unreadable, ValueError):
        return None
    if not isinstance(d, dict) or d.get('k') != 'signin:' + kind or d.get('x', 0) < now_ms() or \
            d.get('b') != accounts.digest(browser)[:32]:
        return None
    return accounts.safe_next(d.get('next') or '')


def google_authorize(public, state):
    return '%s/o/oauth2/v2/auth?%s' % (GOOGLE_AUTH, urllib.parse.urlencode({
        'client_id': env('NOTEFIX_GOOGLE_CLIENT_ID'), 'redirect_uri': callback_url(public, 'google'),
        'response_type': 'code', 'scope': 'openid email profile', 'state': state,
        'prompt': 'select_account'}))


def google_identity(code, public):
    """(confirmed email, name) for the Google account that signed in."""
    got = call('POST', GOOGLE_TOKEN + '/token', form={
        'client_id': env('NOTEFIX_GOOGLE_CLIENT_ID'), 'client_secret': env('NOTEFIX_GOOGLE_CLIENT_SECRET'),
        'code': code, 'grant_type': 'authorization_code', 'redirect_uri': callback_url(public, 'google')},
        what='Google')
    if not got.get('access_token'):
        raise Failed('Google did not sign you in. Try again.')
    me = call('GET', GOOGLE_API + '/v1/userinfo', token=got['access_token'], what='Google')
    email = accounts.clean_email(me.get('email') or '')
    if not email or me.get('email_verified') not in (True, 'true'):
        raise Failed('Google has no confirmed email address for that account, so it cannot be used to sign '
                     'in. Use the emailed link instead.')
    return email, accounts.clean_name(me.get('name') or '')


def github_said(got):
    """Why GitHub gave no token, in words: a wrong client secret is the server's to fix,
    an old code is the person's to retry."""
    err = got.get('error') or ''
    if err == 'incorrect_client_credentials':
        return ('GitHub refused this server\'s app details: NOTEFIX_GITHUB_CLIENT_ID or NOTEFIX_GITHUB_CLIENT_SECRET '
                'is wrong. Whoever runs Notefix needs to fix it.')
    if err == 'redirect_uri_mismatch':
        return ('GitHub does not know this server\'s address. Whoever runs Notefix needs to add its '
                '/app/oauth/github address to the GitHub App\'s callback URLs.')
    return 'GitHub did not sign you in (%s). Try again.' % (got.get('error_description') or err or 'no reason given')


def github_signin_authorize(public, state):
    return github_authorize(public, state)


def github_identity(code, public):
    """(confirmed primary email, name) for the GitHub account that signed in."""
    got = call('POST', GITHUB_WEB + '/login/oauth/access_token', form={
        'client_id': env('NOTEFIX_GITHUB_CLIENT_ID'), 'client_secret': env('NOTEFIX_GITHUB_CLIENT_SECRET'),
        'code': code, 'redirect_uri': callback_url(public, 'github')}, what='GitHub')
    if not got.get('access_token'):
        raise Failed(github_said(got))
    me = call('GET', GITHUB_API + '/user', token=got['access_token'], what='GitHub')
    try:
        found = call('GET', GITHUB_API + '/user/emails', token=got['access_token'], what='GitHub')
    except Failed:
        found = []
    chosen = [e for e in (found if isinstance(found, list) else []) if e.get('primary') and e.get('verified')]
    email = accounts.clean_email(chosen[0].get('email') or '') if chosen else None
    if not email:
        raise Failed('GitHub has no confirmed primary email address for that account, so it cannot be used to '
                     'sign in. Confirm one on GitHub, or use the emailed link instead.')
    return email, accounts.clean_name(me.get('name') or me.get('login') or '')


def signin_authorize(kind, public, state):
    return {'google': google_authorize, 'github': github_signin_authorize}[kind](public, state)


def signin_identity(kind, code, public):
    return {'google': google_identity, 'github': github_identity}[kind](code, public)


# ---- GitHub ---------------------------------------------------------------------------------

def github_authorize(public, state):
    return '%s/login/oauth/authorize?%s' % (GITHUB_WEB, urllib.parse.urlencode({
        'client_id': env('NOTEFIX_GITHUB_CLIENT_ID'), 'state': state,
        'redirect_uri': callback_url(public, 'github')}))


def github_install(state):
    return '%s/apps/%s/installations/new?%s' % (GITHUB_WEB, urllib.parse.quote(env('NOTEFIX_GITHUB_APP_SLUG')),
                                                urllib.parse.urlencode({'state': state}))


def github_user(code, public):
    """The person's own token, only to ask GitHub which installations and
    repositories they can reach. Not kept after the setup."""
    got = call('POST', GITHUB_WEB + '/login/oauth/access_token', form={
        'client_id': env('NOTEFIX_GITHUB_CLIENT_ID'), 'client_secret': env('NOTEFIX_GITHUB_CLIENT_SECRET'),
        'code': code, 'redirect_uri': callback_url(public, 'github')}, what='GitHub')
    if not got.get('access_token'):
        raise Failed(github_said(got))
    user = call('GET', GITHUB_API + '/user', token=got['access_token'], what='GitHub')
    found = call('GET', GITHUB_API + '/user/installations?per_page=100', token=got['access_token'], what='GitHub')
    installs = [{'id': i['id'], 'account': (i.get('account') or {}).get('login', '')}
                for i in found.get('installations') or []]
    return got['access_token'], user.get('login', ''), installs


def github_repos(user_token, installs):
    """[(installation:owner/name, owner/name)] the person can reach through the app."""
    out = []
    for inst in installs[:20]:
        page = call('GET', GITHUB_API + '/user/installations/%d/repositories?per_page=100' % int(inst['id']),
                    token=user_token, what='GitHub')
        for repo in page.get('repositories') or []:
            label = repo['full_name'] + ('' if repo.get('has_issues', True) else ' (issues are off)')
            out.append(('%d:%s' % (int(inst['id']), repo['full_name']), label))
    return out


_PEM = {}
_TOKENS = {}
_LOCK = threading.Lock()


def _der(data, i):
    tag = data[i]
    size = data[i + 1]
    i += 2
    if size & 0x80:
        n = size & 0x7f
        size = int.from_bytes(data[i:i + n], 'big')
        i += n
    return tag, data[i:i + size], i + size


def _items(value):
    out, i = [], 0
    while i < len(value):
        tag, v, i = _der(value, i)
        out.append((tag, v))
    return out


def rsa_key(pem):
    """The parts of an RSA private key in PEM, PKCS#1 or PKCS#8."""
    lines = [l.strip() for l in pem.strip().splitlines() if l.strip() and not l.startswith('-----')]
    der = base64.b64decode(''.join(lines))
    items = _items(_der(der, 0)[1])
    if len(items) >= 3 and items[1][0] == 0x30 and items[2][0] == 0x04:
        items = _items(_der(items[2][1], 0)[1])
    ints = [int.from_bytes(v, 'big') for tag, v in items if tag == 0x02]
    if len(ints) < 9:
        raise Failed('NOTEFIX_GITHUB_APP_KEY is not an RSA private key.')
    names = ('version', 'n', 'e', 'd', 'p', 'q', 'dp', 'dq', 'qi')
    return dict(zip(names, ints[:9]))


DIGEST_INFO = bytes.fromhex('3031300d060960864801650304020105000420')


def rs256(k, message):
    n, e = k['n'], k['e']
    size = (n.bit_length() + 7) // 8
    t = DIGEST_INFO + hashlib.sha256(message).digest()
    m = int.from_bytes(b'\x00\x01' + b'\xff' * (size - len(t) - 3) + b'\x00' + t, 'big')
    while True:
        r = secrets.randbelow(n - 3) + 2
        if math.gcd(r, n) == 1:
            break
    blinded = (m * pow(r, e, n)) % n
    s1 = pow(blinded % k['p'], k['dp'], k['p'])
    s2 = pow(blinded % k['q'], k['dq'], k['q'])
    s = s2 + ((k['qi'] * (s1 - s2)) % k['p']) * k['q']
    s = (s * pow(r, -1, n)) % n
    if pow(s, e, n) != m:
        raise Failed('Signing for GitHub went wrong. Check NOTEFIX_GITHUB_APP_KEY.')
    return s.to_bytes(size, 'big')


def _b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode('ascii')


def app_jwt(now=None):
    path = env('NOTEFIX_GITHUB_APP_KEY')
    if path not in _PEM:
        try:
            with open(path) as f:
                _PEM[path] = rsa_key(f.read())
        except OSError as e:
            raise Failed('Cannot read the GitHub App key at NOTEFIX_GITHUB_APP_KEY (%s).' % e)
    now = int(now or time.time())
    head = _b64(json.dumps({'alg': 'RS256', 'typ': 'JWT'}, separators=(',', ':')).encode())
    body = _b64(json.dumps({'iat': now - 60, 'exp': now + 540, 'iss': env('NOTEFIX_GITHUB_APP_ID')},
                           separators=(',', ':')).encode())
    signing = (head + '.' + body).encode('ascii')
    return head + '.' + body + '.' + _b64(rs256(_PEM[path], signing))


def installation_token(installation):
    """A token for one installation, good for an hour, kept until five minutes
    before it runs out."""
    installation = int(installation)
    with _LOCK:
        have = _TOKENS.get(installation)
        if have and have[1] - time.time() > 300:
            return have[0]
    got = call('POST', GITHUB_API + '/app/installations/%d/access_tokens' % installation, data={},
               token=app_jwt(), what='GitHub')
    if not got.get('token'):
        raise Failed('GitHub gave no token for the installation. Was the app uninstalled?')
    try:
        until = datetime.strptime(got.get('expires_at', ''), '%Y-%m-%dT%H:%M:%SZ') \
            .replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        until = time.time() + 3000
    with _LOCK:
        _TOKENS[installation] = (got['token'], until)
    return got['token']


# ---- Jira -------------------------------------------------------------------------------------

def jira_authorize(public, state):
    return '%s/authorize?%s' % (ATLASSIAN_AUTH, urllib.parse.urlencode({
        'audience': 'api.atlassian.com', 'client_id': env('NOTEFIX_ATLASSIAN_CLIENT_ID'),
        'scope': ATLASSIAN_SCOPES, 'redirect_uri': callback_url(public, 'jira'), 'state': state,
        'response_type': 'code', 'prompt': 'consent'}))


def _jira_tokens(form):
    got = call('POST', ATLASSIAN_AUTH + '/oauth/token', data=dict(form, **{
        'client_id': env('NOTEFIX_ATLASSIAN_CLIENT_ID'),
        'client_secret': env('NOTEFIX_ATLASSIAN_CLIENT_SECRET')}), what='Atlassian')
    if not got.get('access_token'):
        raise Failed('Atlassian did not sign you in. Try again.')
    return {'JIRA_ACCESS': got['access_token'],
            'JIRA_ACCESS_UNTIL': str(now_ms() + int(got.get('expires_in') or 3600) * 1000),
            'JIRA_REFRESH': got.get('refresh_token') or form.get('refresh_token', '')}


def jira_signed_in(code, public):
    """(settings so far, the sites the person can reach [(cloud id, url, name)])."""
    tokens = _jira_tokens({'grant_type': 'authorization_code', 'code': code,
                           'redirect_uri': callback_url(public, 'jira')})
    sites = call('GET', ATLASSIAN_API + '/oauth/token/accessible-resources', token=tokens['JIRA_ACCESS'],
                 what='Atlassian')
    found = [(s['id'], s.get('url', ''), s.get('name', '')) for s in sites if s.get('id')]
    if not found:
        raise Failed('That Atlassian account cannot reach any Jira site.')
    return tokens, found


def jira_fresh(settings):
    """The settings with an access token that works for a while yet: the same
    settings, or new ones to keep (Atlassian changes the refresh token each
    time it is used). (settings, changed)."""
    if not settings.get('JIRA_REFRESH'):
        return settings, False
    try:
        until = int(settings.get('JIRA_ACCESS_UNTIL') or 0)
    except ValueError:
        until = 0
    if settings.get('JIRA_ACCESS') and until - now_ms() > 5 * 60 * 1000:
        return settings, False
    try:
        tokens = _jira_tokens({'grant_type': 'refresh_token', 'refresh_token': settings['JIRA_REFRESH']})
    except Failed as e:
        raise Failed('The Jira sign-in stopped working, so Notefix is signed out of Jira: %s. '
                     'Reconnect to sign in again.' % e)
    return dict(settings, **tokens), True


def jira_api(cloud_id):
    return '%s/ex/jira/%s' % (ATLASSIAN_API, urllib.parse.quote(cloud_id))


# ---- Trello -------------------------------------------------------------------------------------

def trello_authorize(public, state):
    back = '%s?%s' % (callback_url(public, 'trello'), urllib.parse.urlencode({'state': state}))
    return '%s/1/authorize?%s' % (TRELLO_WEB, urllib.parse.urlencode({
        'expiration': 'never', 'name': 'Notefix', 'scope': 'read,write', 'response_type': 'token',
        'key': env('NOTEFIX_TRELLO_KEY'), 'callback_method': 'fragment', 'return_url': back}))


# ---- Slack ----------------------------------------------------------------------------------------

def slack_authorize(public, state):
    return '%s/oauth/v2/authorize?%s' % (SLACK_WEB, urllib.parse.urlencode({
        'client_id': env('NOTEFIX_SLACK_CLIENT_ID'), 'scope': 'incoming-webhook',
        'redirect_uri': callback_url(public, 'slack'), 'state': state}))


def slack_webhook(code, public):
    """(webhook address, channel name, workspace name)."""
    got = call('POST', SLACK_API + '/oauth.v2.access', form={
        'client_id': env('NOTEFIX_SLACK_CLIENT_ID'), 'client_secret': env('NOTEFIX_SLACK_CLIENT_SECRET'),
        'code': code, 'redirect_uri': callback_url(public, 'slack')}, what='Slack')
    hook = got.get('incoming_webhook') or {}
    if not got.get('ok') or not hook.get('url'):
        raise Failed('Slack did not add Notefix (%s). Try again.' % (got.get('error') or 'no webhook'))
    return hook['url'], hook.get('channel', ''), (got.get('team') or {}).get('name', '')
