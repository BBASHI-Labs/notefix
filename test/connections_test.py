#!/usr/bin/env python3
"""
Connecting a tracker from the dashboard, and the server filing notes with it.

    python3 test/connections_test.py

Against a fake GitHub (fake_github.py) on this machine: the four-step setup
through the dashboard's pages, the key kept encrypted, a member's note filed
by the server's own worker, the ticket closing the note, pause, and a guest
who cannot send the team's tracker anything.
"""

import json
import os
import re
import shutil
import sqlite3
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from accounts_test import Browser, Server  # noqa: E402
from fake_github import TOKEN, FakeGitHub  # noqa: E402
from store_test import STORE  # noqa: E402

sys.path.insert(0, STORE)
import vault  # noqa: E402

SITE = 'https://staging.acme.test'


class Connections(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.gh = FakeGitHub()
        cls.dir = tempfile.mkdtemp(prefix='notefix-conn-')
        cls.server = Server(cls.dir, GITHUB_API=cls.gh.url, NOTEFIX_WORK_EVERY='1', NOTEFIX_CHECK='1',
                            NOTES_ISSUE_HOSTS='github.com', NOTEFIX_ALERT_AFTER='2',
                            NOTEFIX_ALERT_OFFLINE_AFTER='2')
        cls.owner = Browser(cls.server)
        cls.owner.sign_in('owner@acme.test', 'Olive')
        cls.owner.new_project('Acme', SITE, 'acme', guests=True)

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()
        cls.gh.stop()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def api(self, method, path, body=None, token=None):
        headers = {'Origin': SITE, 'X-Notefix-Reviewer': 'guestBrowserId000001.guestSecretKey000001'}
        if token:
            headers['Authorization'] = 'Bearer ' + token
        data = json.dumps(body).encode() if body is not None else None
        if data:
            headers['Content-Type'] = 'application/json'
        req = urllib.request.Request(self.server.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b'{}')

    def draft(self, body):
        return re.search(r'name="draft" value="([^"]*)"', body).group(1)

    def member_token(self):
        """The owner, signed in on the site through the sign-in window."""
        b = self.owner
        here = '/app/connect?' + urllib.parse.urlencode({'project': 'acme', 'origin': SITE})
        b.get(here)
        _, body, _ = b.post('/app/connect', {'project': 'acme', 'origin': SITE, 'step': 'allow'})
        return re.search(r'data-token="([^"]+)"', body).group(1)

    def wait(self, what, seconds=12):
        end = time.time() + seconds
        while time.time() < end:
            got = what()
            if got:
                return got
            time.sleep(0.2)
        return None

    def test_1_setup_files_a_test_and_saves_the_key_encrypted(self):
        b = self.owner
        code, body, _ = b.get('/app/p/acme')
        self.assertIn('Send notes to where you track work', body)
        code, body, _ = b.get('/app/p/acme/connections')
        self.assertIn('Connect', body)
        code, body, _ = b.get('/app/p/acme/connections/github')
        self.assertIn('Make a key for Notefix', body)

        code, body, _ = b.post('/app/p/acme/connections/github', {'step': 'key', 'token': 'wrong'})
        self.assertEqual(code, 400)
        self.assertIn('GitHub rejected the token', body, 'a wrong key is caught in step one')

        code, body, _ = b.post('/app/p/acme/connections/github', {'step': 'key', 'token': TOKEN})
        self.assertIn('Works, signed in as olive', body)
        self.assertIn('<option value="acme/web"', body, 'pick, never type')
        self.assertNotIn(TOKEN, body, 'the key is never sent back in the clear')
        d = self.draft(body)

        code, body, _ = b.post('/app/p/acme/connections/github', {'step': 'where', 'place': 'acme/old', 'draft': d})
        self.assertEqual(code, 400)
        self.assertIn('Issues are turned off on acme/old', body)
        code, body, _ = b.post('/app/p/acme/connections/github', {'step': 'where', 'place': 'acme/web', 'draft': d})
        self.assertIn('Label new issues', body)
        d = self.draft(body)
        code, body, _ = b.post('/app/p/acme/connections/github', {'step': 'options', 'labels': 'notefix', 'draft': d})
        self.assertIn('Send a test note', body)
        d = self.draft(body)
        code, body, _ = b.post('/app/p/acme/connections/github', {'step': 'test', 'draft': d})
        self.assertIn('Filed as', body)
        self.assertIn('https://github.com/acme/web/issues/1', body)
        self.assertEqual(self.gh.issues[1]['labels'], ['notefix'])
        self.assertIn('staging.acme.test/?note=test', self.gh.issues[1]['body'], 'with a link back to the site')
        d = self.draft(body)
        code, body, _ = b.post('/app/p/acme/connections/github', {'step': 'finish', 'draft': d})
        self.assertIn('GitHub Issues is connected', body)
        self.assertIn('acme/web', body)

        con = sqlite3.connect(os.path.join(self.dir, 'notefix.db'))
        dump = '\n'.join(con.iterdump())
        con.close()
        self.assertNotIn(TOKEN, dump, 'the key is not in the database in the clear')
        with open(os.path.join(self.dir, 'vault.key')) as f:
            key = bytes.fromhex(f.read().strip())
        con = sqlite3.connect(os.path.join(self.dir, 'notefix.db'))
        sealed = con.execute("SELECT settings FROM connections WHERE kind = 'github'").fetchone()[0]
        con.close()
        self.assertEqual(vault.unseal(key, sealed)['GITHUB_TOKEN'], TOKEN)

        code, body, _ = b.get('/app/p/acme')
        self.assertIn('Create issue sends notes to GitHub Issues', body)

        # A draft from another project, or altered, is not accepted.
        code, body, _ = b.post('/app/p/acme/connections/github', {'step': 'finish', 'draft': d[:-4] + 'AAAA'})
        self.assertIn('started again', body)

    def test_2_a_members_note_is_filed_and_closes_with_its_ticket(self):
        tok = self.member_token()
        status = lambda: self.api('GET', '/api/p/acme/home/connections')[1]['connections']
        conn = self.wait(lambda: [c for c in status() if c['kind'] == 'github' and c['state'] == 'working'])
        self.assertTrue(conn, status())
        self.assertEqual(conn[0]['target'], 'acme/web')

        now = int(time.time() * 1000)
        note = {'id': 'n-member', 'updated': now, 'text': 'The price is cut off', 'by': 'Olive',
                'screen': '/pricing', 'status': 'open',
                'issue': {'ref': 'QUEUED', 'state': 'requested', 'to': 'github', 'at': now}}
        code, _ = self.api('POST', '/api/p/acme/home', {'notes': [note]}, token=tok)
        self.assertEqual(code, 200)

        def filed():
            n = [x for x in self.api('GET', '/api/p/acme/home')[1]['notes'] if x['id'] == 'n-member'][0]
            return n if n['issue'].get('state') == 'filed' else None
        n = self.wait(filed)
        self.assertTrue(n, 'the server filed it by itself')
        number = int(n['issue']['ext'])
        self.assertEqual(n['issue']['url'], 'https://github.com/acme/web/issues/%d' % number)
        self.assertIn('staging.acme.test/pricing?note=n-member', self.gh.issues[number]['body'])

        self.gh.issues[number]['state'] = 'closed'

        def done():
            n = [x for x in self.api('GET', '/api/p/acme/home')[1]['notes'] if x['id'] == 'n-member'][0]
            return n if n.get('status') == 'done' else None
        self.assertTrue(self.wait(done), 'closing the issue closes the note')

    def test_3_a_guest_cannot_send_the_team_a_ticket(self):
        now = int(time.time() * 1000)
        note = {'id': 'n-guest', 'updated': now, 'text': 'hi', 'by': 'Gus', 'status': 'open',
                'issue': {'ref': 'QUEUED', 'state': 'requested', 'at': now}}
        code, d = self.api('POST', '/api/p/acme/home', {'notes': [note]})
        self.assertEqual(code, 200)
        n = [x for x in d['notes'] if x['id'] == 'n-guest'][0]
        self.assertNotIn('issue', n)
        code, _ = self.api('POST', '/api/p/acme/home/connections/github/pause', {'paused': True})
        self.assertEqual(code, 403, 'nor pause it')

    def test_4_paused_nothing_new_is_filed(self):
        tok = self.member_token()
        code, _ = self.api('POST', '/api/p/acme/home/connections/github/pause', {'paused': True}, token=tok)
        self.assertEqual(code, 200)
        state = self.api('GET', '/api/p/acme/home/connections')[1]['connections']
        self.assertEqual([c['state'] for c in state if c['kind'] == 'github'], ['paused'])
        before = len(self.gh.issues)
        now = int(time.time() * 1000)
        note = {'id': 'n-paused', 'updated': now, 'text': 'wait', 'by': 'Olive', 'status': 'open',
                'issue': {'ref': 'QUEUED', 'state': 'requested', 'to': 'github', 'at': now}}
        self.api('POST', '/api/p/acme/home', {'notes': [note]}, token=tok)
        time.sleep(3)
        self.assertEqual(len(self.gh.issues), before)
        code, body, _ = self.owner.get('/app/p/acme/connections')
        self.assertIn('Paused', body)
        self.owner.post('/app/p/acme/connections/github', {'step': 'resume'})
        self.assertTrue(self.wait(lambda: len(self.gh.issues) > before), 'resumed, the waiting note goes')

    def mails_to(self, address, subject):
        return [m for m in self.server.mails() if m['To'] == address and subject in str(m['Subject'])]

    def test_4b_a_broken_key_emails_the_owner_once_and_again_when_it_works(self):
        self.gh.revoked = True
        try:
            got = self.wait(lambda: self.mails_to('owner@acme.test', 'GitHub stopped working on Acme'), 20)
            self.assertTrue(got, 'the owner is told')
            text = got[0].get_payload()[0].get_payload(decode=True).decode()
            self.assertIn('stopped working', text)
            self.assertIn('/app/p/acme/connections', text, 'with the way to fix it')
            code, body, _ = self.owner.get('/app/p/acme')
            self.assertIn('Not working', body, 'and the overview says so')
            time.sleep(5)
            self.assertEqual(len(self.mails_to('owner@acme.test', 'stopped working')), 1,
                             'once per problem, not once per check')
        finally:
            self.gh.revoked = False
        self.assertTrue(self.wait(lambda: self.mails_to('owner@acme.test', 'GitHub is working again'), 20))
        code, body, _ = self.owner.get('/app/p/acme')
        self.assertNotIn('Not working', body)

    def test_4c_a_member_asks_the_owner_to_connect_a_tracker(self):
        b = self.owner
        b.get('/app/p/acme/people')
        b.post('/app/p/acme/people', {'invite': 'mo@acme.test'})
        for _ in range(100):
            got = [m for m in self.server.mails() if m['To'] == 'mo@acme.test']
            if got:
                break
            time.sleep(0.03)
        text = got[-1].get_payload()[0].get_payload(decode=True).decode()
        tok = urllib.parse.parse_qs(urllib.parse.urlsplit(
            re.search(r'(http://\S+/app/invite\?t=\S+)', text).group(1)).query)['t'][0]
        mo = Browser(self.server)
        mo.post('/app/invite', {'t': tok})
        mo.get('/app/welcome')
        mo.post('/app/welcome', {'name': 'Mo'})
        mo.get('/app/connect?' + urllib.parse.urlencode({'project': 'acme', 'origin': SITE}))
        _, body, _ = mo.post('/app/connect', {'project': 'acme', 'origin': SITE, 'step': 'allow'})
        self.assertIn('data-owner=""', body)
        mo_tok = re.search(r'data-token="([^"]+)"', body).group(1)

        code, info = self.api('GET', '/api/p/acme', token=mo_tok)
        self.assertEqual((info['you']['member'], info['you']['owner'], info['you']['owners']), (True, False, ['Olive']))
        code, info = self.api('GET', '/api/p/acme')
        self.assertIsNone(info['you'], 'a guest is told nothing about the team')

        code, d = self.api('POST', '/api/p/acme/home/ask', {}, token=mo_tok)
        self.assertEqual((code, d['already']), (200, False))
        got = self.wait(lambda: self.mails_to('owner@acme.test', 'Mo asks you to connect a tracker'))
        self.assertTrue(got)
        self.assertIn('/app/p/acme/connections', got[0].get_payload()[0].get_payload(decode=True).decode())
        code, d = self.api('POST', '/api/p/acme/home/ask', {}, token=mo_tok)
        self.assertTrue(d['already'], 'asked twice, emailed once')
        self.assertEqual(len(self.mails_to('owner@acme.test', 'Mo asks you')), 1)
        code, _ = self.api('POST', '/api/p/acme/home/ask', {})
        self.assertEqual(code, 403, 'a guest cannot make the server email the owner')

    def test_5_disconnecting_deletes_the_key(self):
        b = self.owner
        b.get('/app/p/acme/connections')
        code, body, _ = b.post('/app/p/acme/connections/github', {'step': 'disconnect'})
        self.assertIn('Disconnect GitHub Issues?', body)
        code, body, _ = b.post('/app/p/acme/connections/github', {'step': 'disconnect-yes'})
        self.assertIn('is disconnected', body)
        con = sqlite3.connect(os.path.join(self.dir, 'notefix.db'))
        self.assertIsNone(con.execute("SELECT 1 FROM connections WHERE kind = 'github'").fetchone())
        con.close()

    def test_0_members_see_connections_but_do_not_change_them(self):
        stranger = Browser(self.server)
        stranger.sign_in('nosy@acme.test', 'Nosy')
        code, _, _ = stranger.get('/app/p/acme/connections')
        self.assertEqual(code, 404)


if __name__ == '__main__':
    unittest.main(verbosity=1)
