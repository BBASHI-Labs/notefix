#!/usr/bin/env python3
"""
Being told: Slack and email for a project, set up in the dashboard and sent by
the server.

    python3 test/notifications_test.py

Against a fake Slack webhook on this machine, and the store's outbox for email.
"""

import email
import email.policy
import glob
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from accounts_test import Browser, Server  # noqa: E402

SITE = 'https://staging.acme.test'


class FakeSlack:
    def __init__(self):
        self.posts = []
        self.refuse = False
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get('Content-Length') or 0))
                if fake.refuse or self.path != '/services/T0/B0/good':
                    self.send_response(404)
                    self.end_headers()
                    self.wfile.write(b'no_service')
                    return
                fake.posts.append(json.loads(body)['text'])
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'ok')

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), H)
        self.hook = 'http://127.0.0.1:%d/services/T0/B0/good' % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


class Notifications(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.slack = FakeSlack()
        cls.dir = tempfile.mkdtemp(prefix='notefix-notify-')
        cls.server = Server(cls.dir, NOTEFIX_SLACK_HOSTS='127.0.0.1,localhost', NOTEFIX_WORK_EVERY='1',
                            NOTEFIX_NOTIFY_SETTLE='1', NOTEFIX_SLACK_BATCH='1', NOTEFIX_EMAIL_BATCH='1')
        cls.owner = Browser(cls.server)
        cls.owner.sign_in('owner@acme.test', 'Olive')
        cls.owner.new_project('Acme', SITE, 'acme', guests=True)

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()
        cls.slack.server.shutdown()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def note(self, nid, text, by='Gus', **extra):
        body = {'notes': [dict({'id': nid, 'updated': int(time.time() * 1000), 'text': text, 'by': by,
                                'screen': '/pricing', 'status': 'open'}, **extra)]}
        req = urllib.request.Request(self.server.base + '/api/p/acme/home', data=json.dumps(body).encode(),
                                     method='POST', headers={'Origin': SITE, 'Content-Type': 'application/json',
                                                                'X-Notefix-Reviewer': 'guestBrowserId000001.guestSecretKey000001'})
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read())

    def wait(self, what, seconds=15):
        end = time.time() + seconds
        while time.time() < end:
            got = what()
            if got:
                return got
            time.sleep(0.25)
        return None

    def test_1_slack_is_connected_with_a_real_test_message(self):
        b = self.owner
        code, body, _ = b.get('/app/p/acme')
        self.assertIn('Get told when notes arrive', body)
        code, body, _ = b.get('/app/p/acme/notifications')
        self.assertIn('Connect Slack', body)
        code, body, _ = b.get('/app/p/acme/notifications/slack')
        code, body, _ = b.post('/app/p/acme/notifications/slack',
                               {'step': 'test', 'webhook': 'https://example.com/hook', 'channel': 'x'})
        self.assertEqual(code, 400)
        self.assertIn('not a Slack webhook', body)
        code, body, _ = b.post('/app/p/acme/notifications/slack',
                               {'step': 'test', 'webhook': self.slack.hook.replace('good', 'gone'), 'channel': 'x'})
        self.assertEqual(code, 400)
        self.assertIn('Slack refused the webhook', body)
        code, body, _ = b.post('/app/p/acme/notifications/slack',
                               {'step': 'test', 'webhook': self.slack.hook, 'channel': 'design-review'})
        self.assertIn('Slack is connected', body)
        self.assertIn('#design-review', body)
        self.assertIn('is connected', self.slack.posts[-1])
        code, body, _ = b.get('/app/p/acme')
        self.assertIn('Notes reach people in Slack or by email', body)
        self.assertIn('1 of 4', body)

    def test_2_a_new_note_reaches_the_channel(self):
        # The first note on a page is news too: it is what makes the board.
        before = len(self.slack.posts)
        self.note('s1', 'The price is cut off on a phone')
        got = self.wait(lambda: [p for p in self.slack.posts[before:] if 'The price is cut off' in p])
        self.assertTrue(got, self.slack.posts)
        self.assertIn('Acme', got[0])
        self.assertIn('https://staging.acme.test/pricing?note=s1', got[0])

    def test_3_email_is_each_members_own_choice(self):
        b = self.owner
        code, body, _ = b.get('/app/p/acme/notifications')
        self.assertIn('Nobody in this project gets email', body)
        code, body, _ = b.post('/app/p/acme/notifications', {'every': 'batch', 'about': 'all'})
        self.assertIn('Saved', body)
        self.assertIn('1 person in this project gets email', body)
        time.sleep(2.5)
        self.note('e1', 'Contact form does nothing')

        def mail():
            for path in glob.glob(os.path.join(self.dir, 'outbox', '*.eml')):
                with open(path, 'rb') as f:
                    m = email.message_from_bytes(f.read(), policy=email.policy.default)
                if m['To'] == 'owner@acme.test' and 'Notefix · Acme' in str(m['Subject'] or ''):
                    text = m.get_body(('plain',)).get_content()
                    if 'Contact form does nothing' in text:
                        return m, text
            return None
        got = self.wait(mail)
        self.assertTrue(got, 'the owner is emailed about a guest\'s note')
        self.assertIn('/app/p/acme/notifications', got[1], 'with a way to change it')

        status = json.loads(urllib.request.urlopen(urllib.request.Request(
            self.server.base + '/api/p/acme/home/connections', headers={'Origin': SITE})).read())
        kinds = {c['kind']: c for c in status['connections']}
        self.assertEqual(kinds['slack']['target'], '#design-review')
        self.assertEqual(kinds['email']['target'], '1 person')

    def test_4_paused_slack_hears_nothing(self):
        self.owner.get('/app/p/acme/notifications')
        self.owner.post('/app/p/acme/notifications/slack', {'step': 'pause'})
        time.sleep(2)
        before = len(self.slack.posts)
        self.note('p1', 'Quiet please')
        time.sleep(5)
        self.assertEqual([p for p in self.slack.posts[before:] if 'Quiet please' in p], [])
        self.owner.get('/app/p/acme/notifications')
        self.owner.post('/app/p/acme/notifications/slack', {'step': 'resume'})

    def test_5_a_broken_webhook_shows_on_the_page(self):
        self.slack.refuse = True
        try:
            time.sleep(1.5)
            self.note('b1', 'Will not arrive')

            def broken():
                _, body, _ = self.owner.get('/app/p/acme/notifications')
                return 'Not working' in body
            self.assertTrue(self.wait(broken, 20))
        finally:
            self.slack.refuse = False


if __name__ == '__main__':
    unittest.main(verbosity=1)
