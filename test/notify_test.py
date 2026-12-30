#!/usr/bin/env python3
"""
The notifier, against a real store and a fake clock.

    python3 test/notify_test.py

No browser and no dev server: it starts its own store on a spare port with a
throwaway data directory, writes notes the way the layer does (whole notes,
merged by `updated`), and steps the notifier with a clock it controls, so
settling and batching are tested without sleeping through them.
"""

import json
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'packages', 'connectors'))

import notify  # noqa: E402

BOARD = 'staging'
SECRET = 'test-secret-not-a-real-one'


def spare_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    return port


class Store:
    def __init__(self, **extra):
        self.dir = tempfile.mkdtemp(prefix='notefix-notify-')
        self.port = spare_port()
        env = dict(os.environ, NOTES_DATA=self.dir, NOTES_PORT=str(self.port),
                   NOTES_BOARDS=BOARD, NOTES_CONNECTOR_SECRET=SECRET,
                   NOTES_SIGNUPS_PER_HOUR='1000')
        env.update(extra)
        self.proc = subprocess.Popen(
            [sys.executable, os.path.join(ROOT, 'packages', 'store', 'server.py')],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.api = 'http://127.0.0.1:%d' % self.port
        for _ in range(80):
            try:
                urllib.request.urlopen(self.api + '/health', timeout=1)
                return
            except OSError:
                time.sleep(0.05)
        raise RuntimeError('store did not start')

    def post(self, path, body):
        # With the secret, which only the connector endpoints ask for.
        req = urllib.request.Request(self.api + path, data=json.dumps(body).encode(),
                                     method='POST', headers={'Content-Type': 'application/json',
                                                             'Authorization': 'Bearer ' + SECRET})
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read())

    def raw(self, method, path, form=None, headers=None):
        """(status, content type, body text), errors included."""
        data = urllib.parse.urlencode(form).encode() if form is not None else None
        req = urllib.request.Request(self.api + path, data=data, method=method,
                                     headers=dict({'Content-Type': 'application/x-www-form-urlencoded'},
                                                  **(headers or {})))
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, r.headers.get('Content-Type'), r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.headers.get('Content-Type'), e.read().decode()

    def stop(self):
        self.proc.terminate()
        self.proc.wait()
        shutil.rmtree(self.dir, ignore_errors=True)


class FakeSMTP(threading.Thread):
    """Just enough of a mail server to take one connection and keep the DATA.
    smtpd is gone from the standard library, and this is shorter than a
    dependency."""

    def __init__(self):
        super().__init__(daemon=True)
        self.sock = socket.socket()
        self.sock.bind(('127.0.0.1', 0))
        self.sock.listen(1)
        self.port = self.sock.getsockname()[1]
        self.data = []

    def run(self):
        conn, _ = self.sock.accept()
        f = conn.makefile('rwb')

        def say(line):
            f.write(line.encode() + b'\r\n')
            f.flush()

        say('220 fake')
        while True:
            line = f.readline().decode().strip()
            if not line:
                break
            cmd = line.split()[0].upper()
            if cmd in ('EHLO', 'HELO'):
                say('250 fake')
            elif cmd in ('MAIL', 'RCPT', 'RSET', 'NOOP'):
                say('250 ok')
            elif cmd == 'DATA':
                say('354 go ahead')
                buf = []
                while True:
                    raw = f.readline()
                    if raw in (b'.\r\n', b''):
                        break
                    buf.append(raw)
                self.data.append(b''.join(buf).decode())
                say('250 queued')
            elif cmd == 'QUIT':
                say('221 bye')
                break
            else:
                say('502 not here')
        conn.close()
        self.sock.close()


class Alerts(unittest.TestCase):
    """Telling the team when a connection breaks, against a fake list of
    connections and a fake clock."""

    def setUp(self):
        self.conns = []
        self.posted, self.mailed = [], []
        self.state = {}
        self.alerts = notify.Alerts('staging', slack=self.posted.append,
                                    email=lambda subject, body: self.mailed.append(subject),
                                    after=120)
        self.now = 1000

    def tick(self, seconds):
        end = self.now + seconds
        while self.now < end:
            self.alerts.step(self.now, self.state, self.conns)
            self.now += 30

    def jira(self, state, problem=''):
        self.conns = [{'kind': 'jira', 'role': 'issues', 'target': 'acme.atlassian.net · WEB',
                       'state': state, 'problem': problem, 'seenAgo': 10}]

    def test_a_broken_connection_is_announced_once_and_its_recovery_once(self):
        self.jira('working')
        self.tick(300)
        self.jira('problem', 'key')
        self.tick(90)
        self.assertEqual(self.posted, [], 'not for the first two minutes')
        self.tick(600)
        self.assertEqual(len(self.posted), 1, 'once, not every check')
        self.assertIn('Jira has stopped working. The key it uses has stopped working', self.posted[0])
        self.assertIn('Notes sent to Jira wait on the board', self.posted[0])
        self.assertEqual(self.mailed, ['Notefix · staging: Jira has stopped working'])
        self.jira('working')
        self.tick(60)
        self.assertEqual(len(self.posted), 2)
        self.assertIn('Jira is working again', self.posted[1])
        self.tick(600)
        self.assertEqual(len(self.posted), 2)

    def test_a_blip_says_nothing(self):
        self.jira('problem', 'offline')
        self.tick(60)
        self.jira('working')
        self.tick(600)
        self.assertEqual((self.posted, self.mailed), ([], []))

    def test_slack_breaking_is_not_announced_to_slack(self):
        self.conns = [{'kind': 'slack', 'role': 'messages', 'target': '#design',
                       'state': 'problem', 'problem': 'missing', 'seenAgo': 5}]
        self.tick(300)
        self.assertEqual(self.posted, [])
        self.assertEqual(self.mailed, ['Notefix · staging: Slack has stopped working'])

    def test_turning_one_off_on_purpose_is_not_a_problem(self):
        self.jira('problem', 'key')
        self.tick(300)
        self.assertEqual(len(self.posted), 1)
        self.conns = []
        self.tick(600)
        self.assertEqual(len(self.posted), 1, 'gone from the list is off, not broken or fixed')

    def test_pausing_a_broken_one_is_neither_broken_nor_fixed(self):
        self.jira('problem', 'key')
        self.tick(300)
        self.jira('paused', 'key')
        self.tick(600)
        self.assertEqual(len(self.posted), 1, 'no "working again" for a pause')
        self.jira('problem', 'key')
        self.tick(600)
        self.assertEqual(len(self.posted), 1, 'and no second alert when it is resumed still broken')

    def test_a_crash_is_announced_as_not_running(self):
        self.jira('stopped')
        self.tick(300)
        self.assertIn('Jira is not running', self.posted[0])


class Notify(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.store = Store()

    @classmethod
    def tearDownClass(cls):
        cls.store.stop()

    def setUp(self):
        # A fresh board per test, buried through the API like fresh.sh does.
        cur = json.load(urllib.request.urlopen('%s/%s' % (self.store.api, BOARD)))
        ids = [n['id'] for n in cur['notes']]
        if ids:
            when = int(time.time() * 1000) + 10 ** 9
            self.store.post('/' + BOARD, {'notes': [], 'deleted': {i: when for i in ids}})
        # Email settings and sign-ups from an earlier test. The store reads
        # both on every request, so removing them is a clean slate.
        c = sqlite3.connect(os.path.join(self.store.dir, 'notefix.db'), timeout=30)
        c.execute('DELETE FROM board_docs')
        c.commit()
        c.close()
        self.tmp = tempfile.mkdtemp(prefix='notefix-notify-state-')
        self.state = os.path.join(self.tmp, 'state.json')
        self.sent = []
        self.mail = []
        self.down = False
        self.clock = 1000.0
        self.stamp = int(time.time() * 1000)
        self.seq = 0

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    # -- helpers ------------------------------------------------------------

    def notifier(self):
        def send(text):
            if self.down:
                raise RuntimeError('slack is down')
            self.sent.append(text)
        return notify.Notifier(BOARD, notify.store_fetcher(self.store.api, BOARD, 5),
                               [notify.SlackSink(send, batch=90)], self.state, settle=30,
                               link_template='https://staging.example.com{screen}?note={id}',
                               retry_base=60)

    def write(self, nid, **fields):
        """A note as the layer would push it: whole, with a newer stamp. Ids get
        a per-test suffix, because a tombstone from an earlier test would
        otherwise bury a note that reuses the name."""
        self.seq += 1
        n = {'id': '%s-%s' % (nid, self._testMethodName[-12:]), 'screen': '/checkout',
             'kind': 'note', 'status': 'open', 'by': 'Ben', 'agreed': [],
             'text': '', 'created': self.stamp, 'updated': self.stamp + self.seq}
        n.update(fields)
        self.store.post('/' + BOARD, {'notes': [n]})
        return n

    def run_for(self, n, seconds, step=15):
        """Step the notifier across `seconds` of fake time, return what it sent."""
        before = len(self.sent)
        end = self.clock + seconds
        while self.clock < end:
            n.step(self.clock)
            self.clock += step
        return self.sent[before:]

    # -- tests --------------------------------------------------------------

    def test_first_run_records_history_and_sends_nothing(self):
        self.write('old', text='Already here before the notifier started')
        n = self.notifier()
        self.assertEqual(self.run_for(n, 600), [])
        self.assertTrue(os.path.exists(self.state))

    def test_an_empty_pin_waits_for_its_words(self):
        n = self.notifier()
        n.step(self.clock)
        pin = self.write('pin')
        self.assertEqual(self.run_for(n, 300), [], 'an empty pin was announced')
        self.write('pin', text='The pay button is too faint', created=pin['created'])
        out = self.run_for(n, 300)
        self.assertEqual(len(out), 1)
        self.assertIn('1 new', out[0])
        self.assertIn('“The pay button is too faint”', out[0])
        self.assertIn('from *Ben*', out[0])
        self.assertIn('<https://staging.example.com/checkout?note=pin-', out[0])

    def test_a_sentence_still_being_typed_is_not_sent_half_done(self):
        n = self.notifier()
        n.step(self.clock)
        words = ['The', 'The pay', 'The pay button', 'The pay button is too faint']
        for w in words:
            self.write('typing', text=w)
            n.step(self.clock)
            self.clock += 10
        out = self.run_for(n, 300)
        self.assertEqual(len(out), 1)
        self.assertIn('“The pay button is too faint”', out[0])

    def test_a_pause_mid_sentence_does_not_ride_out_on_someone_elses_batch(self):
        # Ana's note is about to go out. Ben stops typing for twenty seconds,
        # long enough to look finished to a single poll, just as it does.
        n = self.notifier()
        n.step(self.clock)
        self.write('ana', text='Logo is blurry', by='Ana')
        self.run_for(n, 90)
        self.write('ben', text='The pay')
        out = self.run_for(n, 30)
        self.write('ben', text='The pay button is too faint')
        out += self.run_for(n, 300)
        self.assertTrue(out, 'nothing was sent')
        self.assertFalse(any('“The pay”' in m for m in out), out)
        self.assertTrue(any('“The pay button is too faint”' in m for m in out), out)

    def test_a_burst_becomes_one_message(self):
        n = self.notifier()
        n.step(self.clock)
        for i in range(4):
            self.write('burst%d' % i, text='Note number %d' % i)
            self.run_for(n, 20)
        out = self.run_for(n, 300)
        self.assertEqual(len(out), 1, out)
        self.assertIn('4 new', out[0])
        self.assertEqual(out[0].count('• '), 4)

    def test_a_pin_deleted_before_the_batch_goes_out_is_never_mentioned(self):
        n = self.notifier()
        n.step(self.clock)
        gone = self.write('gone', text='Oops, wrong spot')
        self.run_for(n, 60)
        self.store.post('/' + BOARD, {'notes': [], 'deleted': {gone['id']: gone['updated'] + 1}})
        self.assertEqual(self.run_for(n, 300), [])

    def test_filed_through_the_return_leg_says_where(self):
        n = self.notifier()
        note = self.write('filed', text='Header is too tight')
        n.step(self.clock)
        self.store.post('/%s/notes/%s/done' % (BOARD, note['id']),
                        {'by': 'github', 'ref': '#12'})
        out = self.run_for(n, 300)
        self.assertEqual(len(out), 1)
        self.assertIn('1 done', out[0])
        self.assertIn('filed as #12', out[0])
        self.assertNotIn('New', out[0])

    def test_decisions_sign_offs_and_reopening(self):
        n = self.notifier()
        note = self.write('d', text='Keep the green')
        n.step(self.clock)
        self.write('d', text='Keep the green', kind='decision',
                   agreed=[{'by': 'Ana', 'at': 1}, {'by': 'Ben', 'at': 2}])
        out = self.run_for(n, 300)
        self.assertEqual(len(out), 1)
        self.assertIn('*Decision, Signed off*', out[0])
        self.assertIn('Ana and Ben', out[0])

        self.write('x', text='Spacing', status='done')
        self.run_for(n, 300)
        self.write('x', text='Spacing', status='open')
        out = self.run_for(n, 300)
        self.assertEqual(len(out), 1)
        self.assertIn('*Reopened*', out[0])

    def test_quiet_changes_stay_quiet(self):
        n = self.notifier()
        self.write('q', text='Something')
        n.step(self.clock)
        self.write('q', text='Something, reworded', pos={'dx': 40, 'dy': 0})
        self.write('q', text='Something, reworded', status='archived')
        self.assertEqual(self.run_for(n, 600), [])

    def test_a_channel_that_is_down_delays_and_never_loses_or_repeats(self):
        n = self.notifier()
        n.step(self.clock)
        self.write('late', text='Arrives while Slack is down')
        self.down = True
        self.assertEqual(self.run_for(n, 300), [])
        self.down = False
        out = self.run_for(n, 600)
        self.assertEqual(len(out), 1)
        self.assertEqual(self.run_for(n, 600), [])

    def test_a_paused_channel_is_not_sent_anything_and_catches_up_on_nothing(self):
        paused = [{'kind': 'slack', 'role': 'messages', 'state': 'paused', 'paused': True}]
        n = self.notifier()
        n.connections, n.watch_every = (lambda: paused), 0
        n.step(self.clock)
        self.write('quiet', text='Written while Slack is paused')
        self.assertEqual(self.run_for(n, 600), [])
        paused[:] = []
        self.assertEqual(self.run_for(n, 600), [], 'resuming does not replay what was dropped')
        self.write('loud', text='Written after it is resumed')
        self.assertEqual(len(self.run_for(n, 600)), 1)

    def test_settings_hears_when_the_channel_stops_working_and_recovers(self):
        sent = []
        health = notify.Health(sent.append, every=3600, clock=lambda: self.clock)
        health.add('slack', 'messages', '#design-review')
        n = self.notifier()
        n.health = health
        n.step(self.clock)
        self.assertEqual(sent[-1]['items'][0], {'kind': 'slack', 'role': 'messages',
                                                'target': '#design-review', 'url': '', 'ok': True,
                                                'problem': ''})
        self.write('hush', text='Arrives while Slack is down')
        self.down = True
        self.run_for(n, 300)
        self.assertEqual((sent[-1]['items'][0]['ok'], sent[-1]['items'][0]['problem']), (False, 'other'))
        self.down = False
        self.run_for(n, 600)
        self.assertEqual((sent[-1]['items'][0]['ok'], sent[-1]['items'][0]['problem']), (True, ''))

    def test_a_restart_does_not_replay(self):
        n = self.notifier()
        n.step(self.clock)
        self.write('once', text='Say this once')
        self.assertEqual(len(self.run_for(n, 300)), 1)
        again = self.notifier()
        self.assertEqual(self.run_for(again, 600), [])

    def test_a_restart_mid_batch_still_delivers(self):
        n = self.notifier()
        n.step(self.clock)
        self.write('mid', text='Pending when the process died')
        self.run_for(n, 60)
        again = self.notifier()
        out = self.run_for(again, 300)
        self.assertEqual(len(out), 1)

    def test_note_text_cannot_ping_the_channel_or_forge_a_link(self):
        n = self.notifier()
        n.step(self.clock)
        self.write('evil', text='<!channel> see <https://evil.net|this> & that',
                   by='<!here>')
        self.write('ticket', text='Has a bad link', status='done',
                   issue={'state': 'done', 'ref': '#9', 'url': 'javascript:alert(1)'})
        out = self.run_for(n, 300)
        self.assertEqual(len(out), 1)
        self.assertNotIn('<!channel>', out[0])
        self.assertNotIn('<!here>', out[0])
        self.assertNotIn('<https://evil.net', out[0])
        self.assertIn('&lt;!channel&gt;', out[0])
        self.assertNotIn('javascript:', out[0])

    # -- email --------------------------------------------------------------

    def emailer(self, people, slack=False):
        path = os.path.join(self.tmp, 'people.json')
        with open(path, 'w') as f:
            json.dump(people, f)

        def mailer(msgs):
            if self.down:
                raise RuntimeError('mail server is down')
            self.mail.extend(msgs)

        self.sink = notify.EmailSink(
            notify.load_people(path), mailer, BOARD, 'Notefix <notefix@acme.com>',
            batch=600, digest_hour=9, secret=SECRET, public_api=self.store.api,
            prefs_fetch=notify.prefs_fetcher(self.store.api, BOARD, SECRET, 5),
            people_fetch=notify.people_fetcher(self.store.api, BOARD, SECRET, 5))
        sinks = [self.sink]
        if slack:
            sinks.append(notify.SlackSink(self.sent.append, batch=90))
        return notify.Notifier(BOARD, notify.store_fetcher(self.store.api, BOARD, 5), sinks,
                               self.state, settle=30,
                               link_template='https://staging.example.com{screen}?note={id}')

    def mail_for(self, n, seconds, step=60):
        before = len(self.mail)
        end = self.clock + seconds
        while self.clock < end:
            n.step(self.clock)
            self.clock += step
        return self.mail[before:]

    def at_local(self, day, hour, minute=0):
        return time.mktime((2026, 9, day, hour, minute, 0, 0, 0, -1))

    def page_path(self, msg):
        url = msg['List-Unsubscribe'].strip('<>')
        self.assertTrue(url.startswith(self.store.api + '/%s/email?t=' % BOARD), url)
        return url[len(self.store.api):]

    def test_email_goes_out_on_its_own_schedule_with_a_way_to_stop(self):
        n = self.emailer([{'email': 'ana@acme.com', 'names': ['Ana']}], slack=True)
        n.step(self.clock)
        self.write('mail', text='The <b>pay</b> button is too faint')

        out = self.mail_for(n, 300)
        self.assertEqual(out, [], 'email ignored its own ten-minute window')
        self.assertEqual(len(self.sent), 1, 'Slack should not wait for email')

        out = self.mail_for(n, 600)
        self.assertEqual(len(out), 1)
        m = out[0]
        self.assertEqual(m['To'], 'ana@acme.com')
        self.assertEqual(m['Subject'], 'Notefix · staging: 1 new')
        self.assertEqual(m['List-Unsubscribe-Post'], 'List-Unsubscribe=One-Click')
        text = m.get_body(('plain',)).get_content()
        page = m.get_body(('html',)).get_content()
        self.assertIn('“The <b>pay</b> button is too faint”', text)
        self.assertIn('Open: https://staging.example.com/checkout?note=mail-', text)
        self.assertIn('Change how often, or stop: ', text)
        self.assertIn('The &lt;b&gt;pay&lt;/b&gt; button', page)
        self.assertNotIn('<b>pay</b>', page)

        path = self.page_path(m)
        status, ctype, body = self.store.raw('GET', path)
        self.assertEqual(status, 200)
        self.assertIn('text/html', ctype)
        self.assertIn('a•••@acme.com', body)
        self.assertIn('value="batch" checked', body)
        self.assertIn('Only notes I wrote', body, 'Ana has names, so "mine" means something')
        self.assertNotIn('ana@acme.com', body)

        # What Gmail's own Unsubscribe button sends.
        status, _, _ = self.store.raw('POST', path, {'List-Unsubscribe': 'One-Click'})
        self.assertEqual(status, 200)
        self.write('after', text='Written after Ana unsubscribed')
        self.assertEqual(self.mail_for(n, 3600), [])
        self.assertEqual(len(self.sent), 2, 'Slack should carry on regardless')

    def test_a_daily_summary_waits_for_the_morning(self):
        self.clock = self.at_local(14, 10)
        n = self.emailer([{'email': 'client@bigco.com', 'every': 'daily'}])
        n.step(self.clock)
        self.write('d1', text='Logo is blurry')
        self.mail_for(n, 3600)
        self.write('d2', text='Footer overlaps on mobile')
        self.assertEqual(self.mail_for(n, self.at_local(15, 8, 58) - self.clock), [])
        out = self.mail_for(n, 300)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]['Subject'], 'Notefix · staging: daily summary, 2 new')
        body = out[0].get_body(('plain',)).get_content()
        self.assertIn('Logo is blurry', body)
        self.assertIn('Footer overlaps', body)
        self.assertIn('once a day', body)

    def test_the_reader_can_switch_to_daily_from_the_link(self):
        self.clock = self.at_local(14, 10)
        n = self.emailer([{'email': 'ana@acme.com'}])
        n.step(self.clock)
        path = self.sink.settings_link('email:' + notify.email_hash('ana@acme.com'))
        path = path[len(self.store.api):]
        status, _, body = self.store.raw('POST', path, {'every': 'daily', 'about': 'all'})
        self.assertEqual(status, 200)
        self.assertIn('Saved. One summary a day.', body)
        self.assertNotIn('Only notes I wrote', body, 'no names, so "mine" would silence them')

        self.write('switch', text='Should wait for the morning')
        self.assertEqual(self.mail_for(n, 7200), [])
        self.clock = self.at_local(15, 9, 5)
        out = self.mail_for(n, 120)
        self.assertEqual(len(out), 1)
        self.assertIn('daily summary', out[0]['Subject'])

    def test_stop_means_stop_even_for_what_was_already_waiting(self):
        self.clock = self.at_local(14, 10)
        n = self.emailer([{'email': 'client@bigco.com', 'every': 'daily'}])
        n.step(self.clock)
        self.write('queued', text='Waiting for tomorrow morning')
        self.mail_for(n, 3600)
        self.assertTrue(n.state['outbox'], 'nothing was waiting, so this proves nothing')

        path = self.sink.settings_link('email:' + notify.email_hash('client@bigco.com'))
        self.store.raw('POST', path[len(self.store.api):], {'every': 'off'})
        self.clock = self.at_local(15, 9, 5)
        self.assertEqual(self.mail_for(n, 3600), [])
        self.assertEqual(n.state['outbox'], {})

    def test_only_my_notes_means_news_about_mine_and_not_what_i_did_myself(self):
        n = self.emailer([{'email': 'sam@bigco.com', 'names': ['Sam'], 'about': 'mine'}])
        n.step(self.clock)
        self.write('sams', text='Sam wrote this', by='Sam')
        self.write('bens', text='Ben wrote this', by='Ben')
        self.assertEqual(self.mail_for(n, 1800), [], 'Sam was told about their own note, '
                                                     'or somebody else\'s')

        self.write('sams', text='Sam wrote this', by='Sam', agreed=[{'by': 'Sam'}])
        self.assertEqual(self.mail_for(n, 1800), [], 'Sam was told about their own sign-off')

        self.write('sams', text='Sam wrote this', by='Sam', status='done',
                   agreed=[{'by': 'Sam'}, {'by': 'Ana'}])
        self.write('bens', text='Ben wrote this', by='Ben', status='done')
        out = self.mail_for(n, 1800)
        self.assertEqual(len(out), 1)
        body = out[0].get_body(('plain',)).get_content()
        self.assertIn('Done, Signed off', body)
        self.assertIn('Signed off by Ana', body)
        self.assertNotIn('Ben wrote this', body)

    def test_a_mail_server_that_is_down_delays_and_never_loses(self):
        n = self.emailer([{'email': 'ana@acme.com'}])
        n.step(self.clock)
        self.write('smtp', text='Sent while the mail server was down')
        self.down = True
        self.assertEqual(self.mail_for(n, 1800), [])
        self.down = False
        self.assertEqual(len(self.mail_for(n, 3600)), 1)
        self.assertEqual(self.mail_for(n, 3600), [])

    def test_the_store_only_honours_links_it_can_verify(self):
        good = notify.settings_token(SECRET, BOARD, 'ana@acme.com', 'batch', 'all')
        wrong_key = notify.settings_token('guessed', BOARD, 'ana@acme.com', 'batch', 'all')
        other_board = notify.settings_token(SECRET, 'elsewhere', 'ana@acme.com', 'batch', 'all')
        payload, sig = good.split('.')
        tampered = notify.settings_token(SECRET, BOARD, 'eve@evil.net', 'batch', 'all').split('.')[0] + '.' + sig

        for bad in (wrong_key, other_board, tampered, 'nonsense', ''):
            status, _, _ = self.store.raw('GET', '/%s/email?t=%s' % (BOARD, bad))
            self.assertEqual(status, 404, bad)
            status, _, _ = self.store.raw('POST', '/%s/email?t=%s' % (BOARD, bad),
                                          {'List-Unsubscribe': 'One-Click'})
            self.assertEqual(status, 404, bad)

        status, _, _ = self.store.raw('GET', '/%s/email-prefs' % BOARD)
        self.assertEqual(status, 403)
        status, _, _ = self.store.raw('GET', '/%s/email-prefs' % BOARD,
                                      headers={'Authorization': 'Bearer guessed'})
        self.assertEqual(status, 403)

        # Opening the page, as a mail scanner would, changes nothing.
        h = notify.email_hash('ana@acme.com')
        self.store.raw('GET', '/%s/email?t=%s' % (BOARD, good))
        prefs = notify.prefs_fetcher(self.store.api, BOARD, SECRET, 5)()
        self.assertNotIn(h, prefs)

        # And the board itself never carries anything about email.
        board = json.load(urllib.request.urlopen('%s/%s' % (self.store.api, BOARD)))
        self.store.raw('POST', '/%s/email?t=%s' % (BOARD, good), {'List-Unsubscribe': 'One-Click'})
        board = json.dumps(json.load(urllib.request.urlopen('%s/%s' % (self.store.api, BOARD))))
        self.assertNotIn('acme.com', board)
        self.assertNotIn(h, board)

    def test_the_people_file_says_what_is_wrong(self):
        path = os.path.join(self.tmp, 'people.json')
        for bad in ([{'email': 'not-an-address'}], [{'email': 'a@b.c', 'every': 'hourly'}],
                    [{'email': 'a@b.c\r\nBcc: everyone@b.c'}], {'nope': 1}):
            with open(path, 'w') as f:
                json.dump(bad, f)
            with self.assertRaises(SystemExit):
                notify.load_people(path)

    def test_smtp_on_the_wire(self):
        srv = FakeSMTP()
        srv.start()
        n = self.emailer([{'email': 'ana@acme.com'}])
        n.step(self.clock)
        self.write('wire', text='Over a real socket')
        self.mail_for(n, 1200)
        self.assertEqual(len(self.mail), 1)
        notify.smtp_mailer('127.0.0.1', srv.port, '', '', 'none', 5)(self.mail)
        srv.join(5)
        self.assertEqual(len(srv.data), 1)
        self.assertIn('List-Unsubscribe-Post: List-Unsubscribe=One-Click', srv.data[0])
        self.assertIn('To: ana@acme.com', srv.data[0])

    # -- signing up from the page -------------------------------------------

    def browser(self, n):
        """A reviewer's browser: the two ids the layer keeps."""
        tail = self._testMethodName[-12:].replace('_', 'x')
        return {'id': 'id-%s-%s' % (tail, n), 'key': 'key-%s-%s-private' % (tail, n)}

    def page_call(self, path, body):
        req = urllib.request.Request('%s/%s/signup%s' % (self.store.api, BOARD, path),
                                     data=json.dumps(body).encode(), method='POST',
                                     headers={'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def confirm_path(self, msg):
        text = msg.get_body(('plain',)).get_content()
        url = next(w for w in text.split() if '/confirm?t=' in w)
        self.assertTrue(url.startswith(self.store.api), url)
        return url[len(self.store.api):]

    def test_sign_up_confirm_and_hear_about_my_own_notes(self):
        me = self.browser('me')
        n = self.emailer([])
        n.step(self.clock)
        n.step(self.clock)
        self.assertEqual(self.page_call('/status', me)[1],
                         {'ok': True, 'enabled': True, 'state': 'none', 'to': ''})

        status, d = self.page_call('', dict(me, email='me@bigco.com'))
        self.assertEqual((status, d['state'], d['to']), (200, 'pending', 'm•••@bigco.com'))
        self.assertEqual(self.page_call('/status', me)[1]['state'], 'pending')

        out = self.mail_for(n, 60)
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0]['To'], 'me@bigco.com')
        self.assertEqual(out[0]['Subject'], 'Confirm your email for Notefix · staging')
        self.assertIsNone(out[0]['List-Unsubscribe'], 'nobody is on a list yet')
        path = self.confirm_path(out[0])

        self.page_call('', dict(me, email='me@bigco.com'))
        self.assertEqual(self.mail_for(n, 600), [], 'asked again at once and got a second email')

        # Opening it, as a mail scanner would, confirms nothing.
        status, _, body = self.store.raw('GET', path)
        self.assertEqual(status, 200)
        self.assertIn('Confirm email for staging', body)
        self.assertEqual(self.page_call('/status', me)[1]['state'], 'pending')

        status, _, body = self.store.raw('POST', path, {'every': 'batch', 'about': 'mine'})
        self.assertEqual(status, 200)
        self.assertIn('You are in', body)
        self.assertEqual(self.page_call('/status', me)[1]['state'], 'confirmed')
        status, _, body = self.store.raw('GET', path)
        self.assertIn('Already confirmed', body)

        # Mine by reviewer id, not by name: somebody else called Ben is not me.
        self.write('mine', text='My note', by='Ben', byId=me['id'])
        self.write('theirs', text='Another Ben', by='Ben', byId='someoneelsesidxx')
        self.assertEqual(self.mail_for(n, 1800), [], 'told about my own new note, or theirs')

        self.write('mine', text='My note', by='Ben', byId=me['id'], status='done',
                   agreed=[{'by': 'Ben', 'id': me['id']}, {'by': 'Ana', 'id': 'anasidxxxxxxxxxxx'}])
        self.write('theirs', text='Another Ben', by='Ben', byId='someoneelsesidxx', status='done')
        out = self.mail_for(n, 1800)
        self.assertEqual(len(out), 1)
        body = out[0].get_body(('plain',)).get_content()
        self.assertIn('My note', body)
        self.assertIn('Signed off by Ana\n', body, 'my own sign-off was reported to me')
        self.assertNotIn('Another Ben', body)

        status, _, page = self.store.raw('GET', self.page_path(out[0]))
        self.assertIn('Only notes I wrote', page)
        self.assertIn('Remove my address', page)

        # The page's Notifications section: shows what was chosen, changes it,
        # and the email link then shows the same thing.
        d = self.page_call('/status', me)[1]
        self.assertEqual((d['every'], d['about']), ('batch', 'mine'))
        self.assertEqual(self.page_call('/prefs', dict(me, every='daily', about='all')),
                         (200, {'ok': True, 'every': 'daily', 'about': 'all'}))
        d = self.page_call('/status', me)[1]
        self.assertEqual((d['every'], d['about']), ('daily', 'all'))
        status, _, page = self.store.raw('GET', self.page_path(out[0]))
        self.assertIn('value="daily" checked', page)
        self.assertEqual(self.page_call('/prefs', dict(me, every='hourly', about='all'))[0], 400)
        stranger = self.browser('stranger')
        self.assertEqual(self.page_call('/prefs', dict(stranger, every='off', about='all'))[0], 404)
        self.assertEqual(self.page_call('/prefs', {'id': me['id'], 'key': stranger['key'],
                                                   'every': 'off', 'about': 'all'})[0], 403)
        self.page_call('/prefs', dict(me, every='off', about='all'))
        self.write('mine', text='My note', by='Ben', byId=me['id'], status='open')
        self.assertEqual(self.mail_for(n, 1800), [], 'Paused from the page, still emailed')

    def test_stop_from_the_page_removes_the_address(self):
        me = self.browser('me')
        n = self.emailer([])
        n.step(self.clock)
        n.step(self.clock)
        self.page_call('', dict(me, email='gone@bigco.com'))
        confirm = self.confirm_path(self.mail_for(n, 60)[0])
        self.store.raw('POST', confirm, {'every': 'batch', 'about': 'all'})
        n.step(self.clock)

        self.assertEqual(self.page_call('/forget', me), (200, {'ok': True}))
        self.assertEqual(self.page_call('/status', me)[1]['state'], 'none')
        self.assertEqual(notify.people_fetcher(self.store.api, BOARD, SECRET, 5)(), {})
        self.assertEqual(notify.prefs_fetcher(self.store.api, BOARD, SECRET, 5)(), {})

        self.write('after', text='Written after they stopped')
        self.assertEqual(self.mail_for(n, 3600), [])
        status, _, body = self.store.raw('GET', confirm)
        self.assertIn('withdrawn', body)

    def test_remove_my_address_from_an_email(self):
        me = self.browser('me')
        n = self.emailer([])
        n.step(self.clock)
        n.step(self.clock)
        self.page_call('', dict(me, email='link@bigco.com'))
        self.store.raw('POST', self.confirm_path(self.mail_for(n, 60)[0]), {'about': 'all'})
        n.step(self.clock)
        self.write('x', text='Something to be told about')
        mail = self.mail_for(n, 1800)
        self.assertEqual(len(mail), 1)
        status, _, body = self.store.raw('POST', self.page_path(mail[0]), {'action': 'forget'})
        self.assertIn('Your address is removed', body)
        self.assertEqual(self.page_call('/status', me)[1]['state'], 'none')

    def test_a_new_address_withdraws_the_one_before(self):
        me = self.browser('me')
        n = self.emailer([])
        n.step(self.clock)
        n.step(self.clock)
        self.page_call('', dict(me, email='typo@bigco.con'))
        first = self.mail_for(n, 60)
        self.page_call('', dict(me, email='right@bigco.com'))
        second = self.mail_for(n, 60)
        self.assertEqual([m['To'] for m in first + second], ['typo@bigco.con', 'right@bigco.com'])
        status, _, body = self.store.raw('POST', self.confirm_path(first[0]), {})
        self.assertIn('withdrawn', body)
        self.assertEqual(self.page_call('/status', me)[1]['to'], 'r•••@bigco.com')

    def test_confirmation_that_fails_to_send_is_sent_later_once(self):
        me = self.browser('me')
        n = self.emailer([])
        n.step(self.clock)
        n.step(self.clock)
        self.page_call('', dict(me, email='later@bigco.com'))
        self.down = True
        self.assertEqual(self.mail_for(n, 120), [])
        self.down = False
        self.assertEqual(len(self.mail_for(n, 600)), 1)
        self.assertEqual(self.mail_for(n, 600), [])

    def test_sign_up_guards(self):
        n = self.emailer([])
        n.step(self.clock)
        n.step(self.clock)
        me, other = self.browser('me'), self.browser('other')

        for bad in ('not an address', 'a@b', 'x@y.com\r\nBcc: z@y.com', 'a' * 250 + '@b.com'):
            self.assertEqual(self.page_call('', dict(me, email=bad))[0], 400, bad)
        self.assertEqual(self.page_call('', {'id': 'short', 'key': 'short', 'email': 'a@b.co'})[0], 403)

        self.assertEqual(self.page_call('', dict(me, email='me@bigco.com'))[0], 200)
        stolen = {'id': me['id'], 'key': other['key']}
        self.assertEqual(self.page_call('', dict(stolen, email='thief@evil.net'))[0], 403,
                         'an id copied off a note signed somebody up')
        self.assertEqual(self.page_call('/forget', stolen)[0], 403)
        self.assertEqual(self.page_call('/status', stolen)[1]['state'], 'none')

        h = notify.email_hash('me@bigco.com')
        settings = notify.settings_token(SECRET, BOARD, 'me@bigco.com', 'batch', 'all')
        expired = notify.confirm_token(SECRET, BOARD, 'me@bigco.com', me['id'],
                                       (time.time() - 8 * 86400) * 1000)
        forged = notify.confirm_token('guessed', BOARD, 'me@bigco.com', me['id'], time.time() * 1000)
        good = notify.confirm_token(SECRET, BOARD, 'me@bigco.com', me['id'], time.time() * 1000)
        for bad in (settings, expired, forged):
            self.assertEqual(self.store.raw('POST', '/%s/confirm?t=%s' % (BOARD, bad), {})[0], 404)
        self.assertEqual(self.store.raw('POST', '/%s/email?t=%s' % (BOARD, good),
                                        {'every': 'off'})[0], 404,
                         'a confirmation link worked as a settings link')

        self.assertEqual(self.store.raw('GET', '/%s/people' % BOARD)[0], 403)
        board = json.dumps(json.load(urllib.request.urlopen('%s/%s' % (self.store.api, BOARD))))
        self.assertNotIn('bigco.com', board)
        self.assertNotIn(h, board)

    def test_sign_ups_are_rate_limited_and_off_until_a_notifier_reads_them(self):
        small = Store(NOTES_SIGNUPS_PER_HOUR='2')
        try:
            me = self.browser('me')

            def call(path, body):
                req = urllib.request.Request('%s/%s/signup%s' % (small.api, BOARD, path),
                                             data=json.dumps(body).encode(), method='POST',
                                             headers={'Content-Type': 'application/json'})
                try:
                    with urllib.request.urlopen(req) as r:
                        return r.status, json.loads(r.read())
                except urllib.error.HTTPError as e:
                    return e.code, json.loads(e.read())

            self.assertEqual(call('/status', me)[1], {'ok': True, 'enabled': False},
                             'offered before any notifier was reading sign-ups')
            self.assertEqual(call('', dict(me, email='early@bigco.com'))[0], 503)

            notify.people_fetcher(small.api, BOARD, SECRET, 5)()
            codes = []
            for i in range(3):
                req = urllib.request.Request(
                    '%s/%s/signup' % (small.api, BOARD), method='POST',
                    data=json.dumps({'id': me['id'] + str(i), 'key': me['key'],
                                     'email': 'person%d@bigco.com' % i}).encode(),
                    headers={'Content-Type': 'application/json'})
                try:
                    codes.append(urllib.request.urlopen(req).status)
                except urllib.error.HTTPError as e:
                    codes.append(e.code)
            self.assertEqual(codes, [200, 200, 429])
        finally:
            small.stop()

    def test_render_cuts_long_text_on_a_word(self):
        s = notify.first_line({'text': 'word ' * 60})
        self.assertTrue(s.endswith('…'))
        self.assertLessEqual(len(s), notify.SNIPPET_MAX + 1)
        self.assertIsNone(notify.first_line({'strokes': [{}]}))
        self.assertEqual(notify.wordless({'strokes': [{}]}), 'a drawing')


if __name__ == '__main__':
    unittest.main(verbosity=2)
