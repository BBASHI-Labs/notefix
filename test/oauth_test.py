#!/usr/bin/env python3
"""
One-click connecting, and signing in with Google, against stand-ins for GitHub,
Atlassian, Slack and Google.

    python3 test/oauth_test.py

The dashboard sends the owner to the tool, the tool sends them back with a
code, and the rest of the setup is the same four steps. Checked here: the state
that ties the round trip to the session that started it, the GitHub App's
signed JWT (verified by the fake with the app's public key), an installation
that has to be made first, a Jira account with two sites, a Jira sign-in that
the server keeps refreshing, and Add to Slack. Needs `openssl` to make the
GitHub App's key.
"""

import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from accounts_test import Browser, Server  # noqa: E402
from fake_github import INSTALL_TOKEN, USER_TOKEN, FakeGitHub  # noqa: E402
from store_test import STORE  # noqa: E402

sys.path.insert(0, STORE)
import vault  # noqa: E402

SITE = 'https://staging.acme.test'


class FakeAtlassian:
    """auth.atlassian.com and api.atlassian.com, and a Jira site behind it.
    Access tokens last a second, and a refresh token works once."""

    def __init__(self):
        self.access = None
        self.refresh = None
        self.refreshes = 0
        self.issues = {}
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, code, obj):
                body = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def mint(self):
                fake.access = 'at-%d' % time.time_ns()
                fake.refresh = 'rt-%d' % time.time_ns()
                return {'access_token': fake.access, 'refresh_token': fake.refresh, 'expires_in': 1}

            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get('Content-Length') or 0)) or b'{}'
                if self.path == '/oauth/token':
                    body = json.loads(raw)
                    if body.get('client_secret') != 'at-secret':
                        return self.reply(401, {'error': 'access_denied'})
                    if body.get('grant_type') == 'authorization_code' and body.get('code') == 'at-code':
                        return self.reply(200, self.mint())
                    if body.get('grant_type') == 'refresh_token' and body.get('refresh_token') == fake.refresh:
                        fake.refreshes += 1
                        return self.reply(200, self.mint())
                    return self.reply(403, {'error': 'invalid_grant', 'error_description': 'Unknown or invalid refresh token.'})
                if not self.authed():
                    return
                path = self.jira_path()
                if path == '/rest/api/3/issue':
                    body = json.loads(raw)
                    key = 'WEB-%d' % (len(fake.issues) + 1)
                    fake.issues[key] = {'fields': body['fields'], 'done': False}
                    return self.reply(201, {'key': key})
                if path == '/rest/api/3/search/jql':
                    return self.reply(200, {'issues': [{'key': k, 'fields': {'description': i['fields']['description']}}
                                                       for k, i in fake.issues.items()]})
                self.reply(404, {'errorMessages': ['no ' + self.path]})

            def authed(self):
                if self.headers.get('Authorization') != 'Bearer %s' % fake.access:
                    self.reply(401, {'errorMessages': ['Unauthorized']})
                    return False
                return True

            def jira_path(self):
                m = re.match(r'^/ex/jira/(cloud-one|cloud-two)(/[^?]*)', self.path)
                return m.group(2) if m else None

            def do_GET(self):
                if not self.authed():
                    return
                if self.path == '/oauth/token/accessible-resources':
                    return self.reply(200, [{'id': 'cloud-one', 'url': 'https://acme.atlassian.net', 'name': 'acme'},
                                            {'id': 'cloud-two', 'url': 'https://other.atlassian.net', 'name': 'other'}])
                path = self.jira_path()
                if path == '/rest/api/3/myself':
                    return self.reply(200, {'displayName': 'Olive'})
                if path == '/rest/api/3/project/search':
                    return self.reply(200, {'values': [{'key': 'WEB', 'name': 'Website'}]})
                if path == '/rest/api/3/project/WEB':
                    return self.reply(200, {'key': 'WEB'})
                if path == '/rest/api/3/issue/createmeta/WEB/issuetypes':
                    return self.reply(200, {'issueTypes': [{'name': 'Task'}, {'name': 'Bug'}]})
                if path == '/rest/agile/1.0/board':
                    return self.reply(200, {'values': []})
                m = re.match(r'^/rest/api/3/issue/(WEB-\d+)$', path or '')
                if m and m.group(1) in fake.issues:
                    cat = 'done' if fake.issues[m.group(1)]['done'] else 'new'
                    return self.reply(200, {'fields': {'status': {'statusCategory': {'key': cat}}}})
                self.reply(404, {'errorMessages': ['no ' + self.path]})

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), H)
        self.url = 'http://127.0.0.1:%d' % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


class FakeSlack:
    def __init__(self):
        self.posts = []
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                raw = self.rfile.read(int(self.headers.get('Content-Length') or 0))
                if self.path == '/api/oauth.v2.access':
                    form = urllib.parse.parse_qs(raw.decode())
                    ok = form.get('code') == ['sl-code'] and form.get('client_secret') == ['sl-secret']
                    body = {'ok': True, 'team': {'name': 'Acme'},
                            'incoming_webhook': {'url': fake.url + '/services/T1/B1/x', 'channel': '#design'}} \
                        if ok else {'ok': False, 'error': 'invalid_code'}
                    out = json.dumps(body).encode()
                else:
                    fake.posts.append(json.loads(raw).get('text', ''))
                    out = b'ok'
                self.send_response(200)
                self.send_header('Content-Length', str(len(out)))
                self.end_headers()
                self.wfile.write(out)

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), H)
        self.url = 'http://127.0.0.1:%d' % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


class FakeGoogle:
    """oauth2.googleapis.com/token and the userinfo endpoint. Each code is a
    different Google account."""

    PEOPLE = {'g-new': {'email': 'Nia@Gmail.test', 'email_verified': True, 'name': 'Nia New'},
              'g-olive': {'email': 'owner@acme.test', 'email_verified': True, 'name': 'Somebody Else'},
              'g-unconfirmed': {'email': 'maybe@acme.test', 'email_verified': False, 'name': 'Maybe'}}

    def __init__(self):
        self.redirects = []
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, code, obj):
                body = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_POST(self):
                form = urllib.parse.parse_qs(self.rfile.read(int(self.headers.get('Content-Length') or 0)).decode())
                fake.redirects.append(form.get('redirect_uri', [''])[0])
                code = form.get('code', [''])[0]
                if self.path != '/token' or form.get('client_secret') != ['g-secret'] or code not in fake.PEOPLE \
                        or form.get('grant_type') != ['authorization_code']:
                    return self.reply(400, {'error': 'invalid_grant', 'error_description': 'Bad Request'})
                self.reply(200, {'access_token': 'ya29.' + code, 'token_type': 'Bearer', 'expires_in': 3599})

            def do_GET(self):
                who = (self.headers.get('Authorization') or '')[len('Bearer ya29.'):]
                if self.path != '/v1/userinfo' or who not in fake.PEOPLE:
                    return self.reply(401, {'error': 'invalid_token'})
                self.reply(200, dict(fake.PEOPLE[who], sub='1' + who))

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), H)
        self.url = 'http://127.0.0.1:%d' % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


def rsa_public(pem_path):
    """(n, e) from the key, with openssl, which the store itself never needs."""
    text = subprocess.run(['openssl', 'rsa', '-in', pem_path, '-noout', '-text'], capture_output=True,
                          text=True, check=True).stdout
    m = re.search(r'modulus:\s*((?:\s*[0-9a-f:]+)+)', text)
    n = int(re.sub(r'[\s:]', '', m.group(1)), 16)
    e = int(re.search(r'publicExponent: (\d+)', text).group(1))
    return n, e


class OneClick(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not shutil.which('openssl'):
            raise unittest.SkipTest('openssl is needed to make a GitHub App key')
        cls.dir = tempfile.mkdtemp(prefix='notefix-oauth-')
        key = os.path.join(cls.dir, 'app.pem')
        subprocess.run(['openssl', 'genrsa', '-out', key, '2048'], capture_output=True, check=True)
        cls.gh = FakeGitHub()
        cls.gh.app_public = rsa_public(key)
        cls.at = FakeAtlassian()
        cls.sl = FakeSlack()
        cls.go = FakeGoogle()
        cls.server = Server(
            cls.dir, NOTEFIX_WORK_EVERY='1', NOTEFIX_CHECK='1', NOTES_ISSUE_HOSTS='github.com,acme.atlassian.net',
            GITHUB_API=cls.gh.url, NOTEFIX_GITHUB_WEB=cls.gh.url, NOTEFIX_GITHUB_APP_SLUG='notefix-test',
            NOTEFIX_GITHUB_APP_ID='1234', NOTEFIX_GITHUB_CLIENT_ID='gh-client', NOTEFIX_GITHUB_CLIENT_SECRET='gh-secret',
            NOTEFIX_GITHUB_APP_KEY=key,
            NOTEFIX_ATLASSIAN_CLIENT_ID='at-client', NOTEFIX_ATLASSIAN_CLIENT_SECRET='at-secret',
            NOTEFIX_ATLASSIAN_AUTH=cls.at.url, NOTEFIX_ATLASSIAN_API=cls.at.url,
            NOTEFIX_SLACK_CLIENT_ID='sl-client', NOTEFIX_SLACK_CLIENT_SECRET='sl-secret',
            NOTEFIX_SLACK_WEB=cls.sl.url, NOTEFIX_SLACK_API=cls.sl.url + '/api',
            NOTEFIX_SLACK_HOSTS='127.0.0.1,localhost', NOTEFIX_TRELLO_KEY='trello-key',
            NOTEFIX_GOOGLE_CLIENT_ID='g-client.apps.googleusercontent.com', NOTEFIX_GOOGLE_CLIENT_SECRET='g-secret',
            NOTEFIX_GOOGLE_AUTH=cls.go.url, NOTEFIX_GOOGLE_TOKEN=cls.go.url, NOTEFIX_GOOGLE_API=cls.go.url)
        cls.owner = Browser(cls.server)
        cls.owner.sign_in('owner@acme.test', 'Olive')
        cls.owner.new_project('Acme', SITE, 'acme', guests=True)

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()
        for fake in (cls.gh, cls.at, cls.sl, cls.go):
            fake.server.shutdown()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def start(self, path, b=None):
        code, _, loc = (b or self.owner).get(path)
        self.assertEqual(code, 303)
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(loc).query)
        return loc, q

    def draft(self, body):
        return re.search(r'name="draft" value="([^"]*)"', body).group(1)

    def settings(self, kind):
        with open(os.path.join(self.dir, 'vault.key')) as f:
            key = bytes.fromhex(f.read().strip())
        con = sqlite3.connect(os.path.join(self.dir, 'notefix.db'))
        row = con.execute('SELECT settings FROM connections WHERE kind = ?', (kind,)).fetchone()
        con.close()
        return vault.unseal(key, row[0]) if row else None

    def wait(self, what, seconds=15):
        end = time.time() + seconds
        while time.time() < end:
            got = what()
            if got:
                return got
            time.sleep(0.25)
        return None

    def request_issue(self, nid, to):
        b = self.owner
        b.get('/app/connect?' + urllib.parse.urlencode({'project': 'acme', 'origin': SITE}))
        _, body, _ = b.post('/app/connect', {'project': 'acme', 'origin': SITE, 'step': 'allow'})
        tok = re.search(r'data-token="([^"]+)"', body).group(1)
        now = int(time.time() * 1000)
        note = {'id': nid, 'updated': now, 'text': 'Filed by one click', 'by': 'Olive', 'status': 'open',
                'issue': {'ref': 'QUEUED', 'state': 'requested', 'to': to, 'at': now}}
        req = urllib.request.Request(self.server.base + '/api/p/acme/home', data=json.dumps({'notes': [note]}).encode(),
                                     method='POST', headers={'Origin': SITE, 'Authorization': 'Bearer ' + tok,
                                                             'Content-Type': 'application/json'})
        urllib.request.urlopen(req).read()

        def filed():
            req = urllib.request.Request(self.server.base + '/api/p/acme/home', headers={'Origin': SITE})
            notes = json.loads(urllib.request.urlopen(req).read())['notes']
            n = [x for x in notes if x['id'] == nid][0]
            return n if n['issue'].get('state') == 'filed' else None
        return self.wait(filed, 20)

    def test_1_github_app(self):
        b = self.owner
        code, body, _ = b.get('/app/p/acme/connections/github')
        self.assertIn('Continue with GitHub', body)
        self.assertIn('Use a key instead', body, 'the key is still there for whoever wants it')

        loc, q = self.start('/app/p/acme/connections/github/start')
        self.assertTrue(loc.startswith(self.gh.url + '/login/oauth/authorize?'))
        self.assertEqual(q['redirect_uri'], ['%s/app/oauth/github' % self.server.base])
        state = q['state'][0]

        stranger = Browser(self.server)
        stranger.sign_in('mallory@evil.test', 'Mallory')
        code, body, _ = stranger.get('/app/oauth/github?code=gh-code&state=' + urllib.parse.quote(state))
        self.assertEqual(code, 400, 'a state made for somebody else\'s session is refused')
        code, body, _ = b.get('/app/oauth/github?code=gh-code&state=nonsense')
        self.assertEqual(code, 400)

        code, body, _ = b.get('/app/oauth/github?code=gh-code&state=' + urllib.parse.quote(state))
        self.assertIn('Install on GitHub', body, 'not installed anywhere yet: install first')
        install = re.search(r'href="([^"]+/apps/notefix-test/installations/new\?state=[^"]+)"', body).group(1)
        state2 = urllib.parse.parse_qs(urllib.parse.urlsplit(install).query)['state'][0]

        self.gh.installs = [{'id': 42, 'account': {'login': 'acme'}}]
        code, body, _ = b.get('/app/oauth/github?code=gh-code&installation_id=42&setup_action=install&state='
                              + urllib.parse.quote(state2))
        self.assertIn('Signed in to GitHub as olive', body)
        self.assertIn('value="42:acme/web"', body)
        self.assertNotIn(USER_TOKEN, body, 'the person\'s token stays sealed in the draft')
        d = self.draft(body)
        code, body, _ = b.post('/app/p/acme/connections/github', {'step': 'where', 'place': '99:acme/web', 'draft': d})
        self.assertEqual(code, 400, 'only an installation the person can reach')
        code, body, _ = b.post('/app/p/acme/connections/github', {'step': 'where', 'place': '42:acme/web', 'draft': d})
        self.assertIn('Label new issues', body)
        code, body, _ = b.post('/app/p/acme/connections/github', {'step': 'options', 'labels': '', 'draft': self.draft(body)})
        code, body, _ = b.post('/app/p/acme/connections/github', {'step': 'test', 'draft': self.draft(body)})
        self.assertIn('Filed as', body)
        self.assertGreater(self.gh.jwts, 0, 'as the app, with a JWT GitHub accepted')
        code, body, _ = b.post('/app/p/acme/connections/github', {'step': 'finish', 'draft': self.draft(body)})
        self.assertIn('GitHub Issues is connected', body)
        s = self.settings('github')
        self.assertEqual((s.get('GITHUB_INSTALLATION'), s.get('GITHUB_REPO')), ('42', 'acme/web'))
        self.assertFalse([k for k in s if k.startswith('_') or k == 'GITHUB_TOKEN'], 'no token is kept: %s' % list(s))
        self.assertNotIn(INSTALL_TOKEN, json.dumps(s))

        n = self.request_issue('n-gh', 'github')
        self.assertTrue(n, 'the worker files notes as the app')

    def test_2_jira_with_two_sites_and_a_sign_in_that_keeps_itself_fresh(self):
        b = self.owner
        code, body, _ = b.get('/app/p/acme/connections/jira')
        self.assertIn('Continue with Jira', body)
        loc, q = self.start('/app/p/acme/connections/jira/start')
        self.assertTrue(loc.startswith(self.at.url + '/authorize?'))
        self.assertIn('offline_access', q['scope'][0])
        state = q['state'][0]
        code, body, _ = b.get('/app/oauth/jira?error=access_denied&state=' + urllib.parse.quote(state))
        self.assertIn('was not allowed', body)
        code, body, _ = b.get('/app/oauth/jira?code=at-code&state=' + urllib.parse.quote(state))
        self.assertIn('Signed in to Atlassian', body)
        self.assertIn('value="site:cloud-one"', body, 'two sites: which one first')
        code, body, _ = b.post('/app/p/acme/connections/jira', {'step': 'where', 'place': 'site:cloud-one',
                                                                 'draft': self.draft(body)})
        self.assertIn('value="WEB"', body)
        code, body, _ = b.post('/app/p/acme/connections/jira', {'step': 'where', 'place': 'WEB', 'draft': self.draft(body)})
        self.assertIn('<option selected>Bug</option>', body)
        code, body, _ = b.post('/app/p/acme/connections/jira', {'step': 'options', 'type': 'Bug', 'draft': self.draft(body)})
        time.sleep(1.2)   # the access token from the sign-in has run out by now
        code, body, _ = b.post('/app/p/acme/connections/jira', {'step': 'finish', 'draft': self.draft(body)})
        self.assertIn('Jira is connected', body, body[:2000])
        first = self.settings('jira')
        self.assertEqual(first['JIRA_CLOUD_ID'], 'cloud-one')
        self.assertEqual(first['JIRA_SITE'], 'https://acme.atlassian.net')

        n = self.request_issue('n-jira', 'jira')
        self.assertTrue(n, 'filed with a refreshed sign-in')
        self.assertEqual(n['issue']['url'], 'https://acme.atlassian.net/browse/%s' % n['issue']['ref'])
        self.assertGreater(self.at.refreshes, 0)
        self.assertTrue(self.wait(lambda: self.settings('jira')['JIRA_REFRESH'] == self.at.refresh),
                        'the new refresh token is kept, since the old one no longer works')

    def test_3_add_to_slack(self):
        b = self.owner
        code, body, _ = b.get('/app/p/acme/notifications/slack')
        self.assertIn('Add to Slack', body)
        loc, q = self.start('/app/p/acme/notifications/slack/start')
        self.assertEqual(q['scope'], ['incoming-webhook'])
        code, body, _ = b.get('/app/oauth/slack?code=wrong&state=' + urllib.parse.quote(q['state'][0]))
        self.assertIn('Slack did not add Notefix', body)
        loc, q = self.start('/app/p/acme/notifications/slack/start')
        code, body, _ = b.get('/app/oauth/slack?code=sl-code&state=' + urllib.parse.quote(q['state'][0]))
        self.assertIn('Slack is connected', body)
        self.assertIn('#design', body)
        self.assertTrue(any('is connected' in p for p in self.sl.posts), 'with a real test message')

    def test_4_trello_comes_back_to_the_dashboard(self):
        loc, q = self.start('/app/p/acme/connections/trello/start')
        self.assertTrue(loc.startswith('https://trello.com/1/authorize?'))
        self.assertEqual(q['key'], ['trello-key'])
        back = urllib.parse.urlsplit(q['return_url'][0])
        self.assertEqual(back.path, '/app/oauth/trello')
        code, body, _ = self.owner.get(back.path + '?' + back.query)
        self.assertIn('id="trello-return"', body, 'a page that carries the token from the address on to step one')
        self.assertIn('name="k"', body)
        code, body, _ = self.owner.get('/app/oauth/trello?state=forged')
        self.assertEqual(code, 400)

    def google(self, b, code, path='/app/signin/google'):
        """Off to Google and back, as account `code`. (status, body, location)"""
        loc, q = self.start(path, b)
        return b.get('/app/oauth/google?code=%s&state=%s' % (code, urllib.parse.quote(q['state'][0])))

    def test_5_sign_in_with_google(self):
        b = Browser(self.server)
        code, body, _ = b.get('/app/signin')
        self.assertIn('Continue with Google', body)
        self.assertIn('or use your email', body, 'the emailed link is still there')

        loc, q = self.start('/app/signin/google', b)
        self.assertTrue(loc.startswith(self.go.url + '/o/oauth2/v2/auth?'))
        self.assertEqual(q['redirect_uri'], ['%s/app/oauth/google' % self.server.base])
        self.assertEqual(q['scope'], ['openid email profile'])
        self.assertEqual(q['client_id'], ['g-client.apps.googleusercontent.com'])
        state = urllib.parse.quote(q['state'][0])

        # The end of somebody's round trip, opened in another browser: refused,
        # or anyone could sign you in to their account by sending you a link.
        victim = Browser(self.server)
        code, body, _ = victim.get('/app/oauth/google?code=g-new&state=' + state)
        self.assertEqual(code, 400)
        self.assertEqual(victim.get('/app')[2], self.server.base + '/app/signin', 'and nobody is signed in there')

        code, _, loc = b.get('/app/oauth/google?code=g-new&state=' + state)
        self.assertEqual((code, loc), (303, self.server.base + '/app'), 'the name came from Google: no welcome step')
        self.assertEqual(b.get('/app')[2], self.server.base + '/app/new', 'signed in, as a new account')
        code, body, _ = b.get('/app/account')
        self.assertIn('nia@gmail.test', body)
        self.assertIn('Nia New', body)
        self.assertIn(self.server.base + '/app/oauth/google', self.go.redirects)
        code, _, _ = b.get('/app/oauth/google?code=g-new&state=' + state)
        self.assertEqual(code, 400, 'a round trip is used once')

        # The address an emailed link already signed in: the same account, and
        # its own name is kept.
        olive = Browser(self.server)
        code, _, loc = self.google(olive, 'g-olive')
        self.assertEqual(code, 303)
        code, body, _ = olive.get('/app')
        self.assertIn('Acme', body, 'the owner, with their project')
        self.assertIn('Olive', body)
        self.assertNotIn('Somebody Else', body)

        code, body, _ = self.google(Browser(self.server), 'g-unconfirmed')
        self.assertEqual(code, 400)
        self.assertIn('no confirmed email address', body)

        loc, q = self.start('/app/signin/google', b)
        code, body, _ = b.get('/app/oauth/google?error=access_denied&state=' + urllib.parse.quote(q['state'][0]))
        self.assertIn('did not finish', body)

        # Only somewhere on this server, afterwards.
        loc, q = self.start('/app/signin/google?next=' + urllib.parse.quote('https://evil.test/'), Browser(self.server))
        self.assertEqual(vault.unseal(self.vault_key(), q['state'][0])['next'], '')

    def test_6_the_window_a_site_opens_signs_in_with_google_too(self):
        b = Browser(self.server)
        there = '/app/connect?' + urllib.parse.urlencode({'project': 'acme', 'origin': SITE})
        code, body, _ = b.get(there)
        self.assertIn('Continue with Google', body)
        start = re.search(r'href="([^"]*/app/signin/google\?next=[^"]+)"', body).group(1)
        code, _, loc = self.google(b, 'g-new', start.replace(self.server.base, ''))
        self.assertEqual(loc, self.server.base + there, 'back to the same window, to say yes to the site')
        code, body, _ = b.get(there)
        self.assertIn('Continue as Nia New', body)

    def test_7_sign_in_with_github_shares_the_app_and_its_callback(self):
        b = Browser(self.server)
        code, body, _ = b.get('/app/signin')
        self.assertIn('Continue with GitHub', body)
        loc, q = self.start('/app/signin/github', b)
        self.assertTrue(loc.startswith(self.gh.url + '/login/oauth/authorize?'))
        self.assertEqual(q['redirect_uri'], ['%s/app/oauth/github' % self.server.base],
                         'the same callback the app already has for connecting')
        state = urllib.parse.quote(q['state'][0])

        code, _, _ = Browser(self.server).get('/app/oauth/github?code=gh-code&state=' + state)
        self.assertEqual(code, 400, 'not from another browser')

        self.gh.person = {'login': 'olive', 'name': 'Olive Oak'}
        code, _, loc = b.get('/app/oauth/github?code=gh-code&state=' + state)
        self.assertEqual(code, 303)
        code, body, _ = b.get('/app/account')
        self.assertIn('olive@github.test', body, 'the primary, confirmed address')
        self.assertIn('Olive Oak', body)
        self.assertIn('aria-label="Sign out"', body, 'on every page, not only at the bottom of this one')
        code, body, _ = b.post('/app/signout', {})
        self.assertIn('You are signed out', body)
        self.assertEqual(b.get('/app')[2], self.server.base + '/app/signin')

        self.gh.emails = [{'email': 'olive@github.test', 'primary': True, 'verified': False},
                          {'email': 'other@github.test', 'primary': False, 'verified': True}]
        c = Browser(self.server)
        loc, q = self.start('/app/signin/github', c)
        code, body, _ = c.get('/app/oauth/github?code=gh-code&state=' + urllib.parse.quote(q['state'][0]))
        self.assertEqual(code, 400)
        self.assertIn('no confirmed primary email', body)
        self.gh.emails = [{'email': 'olive@github.test', 'primary': True, 'verified': True}]

    def vault_key(self):
        with open(os.path.join(self.dir, 'vault.key')) as f:
            return bytes.fromhex(f.read().strip())


if __name__ == '__main__':
    unittest.main(verbosity=1)
