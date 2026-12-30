#!/usr/bin/env python3
"""
The tracker connector, against a real store and a fake tracker.

    python3 test/connector_test.py

No network and no tracker account: it starts its own store on a spare port
with a throwaway data directory, raises notes the way the layer does (a whole
note pushed with `issue.state = 'requested'`), and runs the connector with a
tracker that lives in a dict.
"""

import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'packages', 'connectors'))

import runner  # noqa: E402
from health import Health, problem_of  # noqa: E402

BOARD = 'staging'
SECRET = 'test-secret-not-a-real-one'
LINK = 'https://staging.example.com{screen}?note={id}'


def spare_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    return port


class Store:
    def __init__(self, **extra):
        self.dir = tempfile.mkdtemp(prefix='notefix-connector-')
        self.port = spare_port()
        env = dict(os.environ, NOTES_DATA=self.dir, NOTES_PORT=str(self.port),
                   NOTES_BOARDS=BOARD, NOTES_CONNECTOR_SECRET=SECRET)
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

    def call(self, method, path, body=None, secret=SECRET):
        """(status, json), errors included."""
        data = json.dumps(body).encode() if body is not None else None
        headers = {'Content-Type': 'application/json'}
        if secret:
            headers['Authorization'] = 'Bearer ' + secret
        req = urllib.request.Request(self.api + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read() or b'{}')
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b'{}')

    def note(self, nid):
        _, d = self.call('GET', '/' + BOARD)
        return next((n for n in d['notes'] if n['id'] == nid), None)

    def stop(self):
        self.proc.terminate()
        self.proc.wait()
        shutil.rmtree(self.dir, ignore_errors=True)


class FakeTracker:
    name = 'github'

    def __init__(self):
        self.tickets = {}        # ext -> {'title', 'body', 'state'}
        self.fail_create = False

    def configure(self):
        pass

    def create(self, note, ctx):
        if self.fail_create:
            raise RuntimeError(self.fail_create if isinstance(self.fail_create, str)
                               else 'tracker is down')
        ext = str(len(self.tickets) + 1)
        self.tickets[ext] = {'title': ctx['title'], 'body': ctx['body'], 'state': 'open'}
        return {'ref': '#' + ext, 'url': 'https://github.com/acme/web/issues/' + ext, 'ext': ext}

    def find(self, note_id):
        for ext, t in self.tickets.items():
            if runner.has_marker(t['body'], note_id):
                return {'ref': '#' + ext, 'url': 'https://github.com/acme/web/issues/' + ext,
                        'ext': ext}
        return None

    def status(self, ext):
        return self.tickets[ext]['state']

    def ping(self):
        if isinstance(self.fail_create, str):
            raise RuntimeError(self.fail_create)


class Problems(unittest.TestCase):
    def test_errors_become_a_category_a_page_can_show(self):
        import smtplib
        import urllib.error
        cases = [
            ('GitHub rejected the token. Bad credentials', 'key'),
            ('Jira rejected the email and token (Unauthorized)', 'key'),
            (urllib.error.HTTPError('https://hooks.slack.com/x', 403, 'invalid_token', {}, None), 'key'),
            (smtplib.SMTPAuthenticationError(535, b'nope'), 'key'),
            ('GitHub says 404 for /repos/a/b: the repo does not exist, or the token cannot see it', 'missing'),
            ("No open board called 'Review'. This token can see: 'Payroll'", 'missing'),
            (urllib.error.HTTPError('https://hooks.slack.com/x', 404, 'no_service', {}, None), 'missing'),
            (urllib.error.URLError('timed out'), 'offline'),
            ('Jira 503 on /rest/api/3/issue: Service Unavailable', 'offline'),
            ('something nobody planned for', 'other'),
            ('setup', 'setup'),
        ]
        for err, want in cases:
            self.assertEqual(problem_of(err), want, err)


class Connector(unittest.TestCase):
    """A store per test. A note one test leaves on the queue is a note the next
    test's connector would file."""

    def setUp(self, **store_env):
        self.store = Store(**store_env)
        self.tracker = FakeTracker()
        self.clock = 1000.0
        self.run = self.connector()

    def tearDown(self):
        self.store.stop()

    def connector(self, **opts):
        return runner.Runner(runner.Store(self.store.api, BOARD, SECRET, by='github'),
                             self.tracker, LINK, check_every=opts.pop('check_every', 60),
                             clock=lambda: self.clock, **opts)

    def short_lease(self):
        """A store whose claims run out at once, so a dead connector's note is
        offered again on the very next pass."""
        self.store.stop()
        self.setUp(NOTES_CLAIM_LEASE='0')

    def raise_note(self, nid, **fields):
        """What the layer pushes when somebody presses Create an issue."""
        note = dict({'id': nid, 'screen': '/checkout', 'text': 'The pay button is too faint',
                     'by': 'Ben', 'status': 'open', 'kind': 'note', 'strokes': [],
                     'issue': {'ref': 'QUEUED', 'state': 'requested', 'by': 'Ben'},
                     'created': 1, 'updated': int(time.time() * 1000)}, **fields)
        status, _ = self.store.call('POST', '/' + BOARD, {'notes': [note], 'deleted': {}}, secret='')
        self.assertEqual(status, 200)
        return note

    def step(self, seconds=0):
        self.clock += seconds
        self.run.step()

    # -- raise ----------------------------------------------------------------

    def test_filing_records_the_ticket_and_leaves_the_note_open(self):
        self.raise_note('r1', text='The pay button is too faint\nOn the dark theme')
        self.step()

        self.assertEqual(len(self.tracker.tickets), 1)
        ticket = self.tracker.tickets['1']
        self.assertEqual(ticket['title'], 'The pay button is too faint')
        self.assertIn('https://staging.example.com/checkout?note=r1', ticket['body'])
        self.assertIn('<!-- notefix:r1 -->', ticket['body'])

        n = self.store.note('r1')
        self.assertEqual(n['status'], 'open', 'raising a note is not fixing it')
        self.assertEqual(n['issue']['state'], 'filed')
        self.assertEqual(n['issue']['ref'], '#1')
        self.assertEqual(n['issue']['url'], 'https://github.com/acme/web/issues/1')
        self.assertEqual(n['issue']['ext'], '1')
        _, q = self.store.call('GET', '/%s/issues' % BOARD)
        self.assertFalse(any(x['id'] == 'r1' for x in q['issues']), 'and it is off the queue')

        self.step(5)
        self.assertEqual(len(self.tracker.tickets), 1, 'and it is filed once')

    def test_the_ticket_reads_like_a_person_wrote_it(self):
        self.raise_note('words', screen='index', screenName='Overview', variant='desktop',
                        variantName='Desktop', build='66f05ba',
                        target={'tag': 'button', 'text': ' New  project ',
                                'path': 'body > div:nth-of-type(1) > button'})
        self.step()
        body = self.tracker.tickets['1']['body']
        self.assertIn('| **Screen** | Overview |', body)
        self.assertIn('| **Device** | Desktop |', body)
        self.assertIn('| **Element** | \u201cNew project\u201d button |', body)
        facts, dev = body.split('<details>')
        self.assertNotIn('nth-of-type', facts, 'the selector is for developers')
        self.assertIn('`body > div:nth-of-type(1) > button`', dev)
        self.assertIn('`index`', dev)

    def test_a_crash_between_filing_and_reporting_costs_no_second_ticket(self):
        self.short_lease()
        self.raise_note('crash')
        first = self.connector(retry_base=0)
        def reset(*a):
            raise OSError('connection reset')
        first.store.filed = reset
        first.step()
        self.assertEqual(len(self.tracker.tickets), 1)
        self.assertEqual(self.store.note('crash')['issue']['state'], 'claimed')

        # A fresh process. The lease has run out, the note is offered again, and
        # `find` recognises the ticket it already made.
        self.connector().step()
        self.assertEqual(len(self.tracker.tickets), 1)
        n = self.store.note('crash')
        self.assertEqual((n['issue']['state'], n['issue']['ref']), ('filed', '#1'))

    def test_a_tracker_that_is_down_backs_off_and_recovers(self):
        self.short_lease()
        self.raise_note('down')
        run = self.connector(retry_base=60)
        self.tracker.fail_create = True
        run.step()
        self.assertEqual(run.failures['down'][0], 1)
        self.tracker.fail_create = False
        self.clock += 30
        run.step()
        self.assertEqual(len(self.tracker.tickets), 0, 'not before the backoff is up')
        self.clock += 31
        run.step()
        self.assertEqual(self.store.note('down')['issue']['state'], 'filed')

    def test_two_connectors_cannot_both_claim_a_note(self):
        self.raise_note('both')
        first = self.store.call('POST', '/%s/notes/both/claim' % BOARD, {'by': 'github'})
        second = self.store.call('POST', '/%s/notes/both/claim' % BOARD, {'by': 'jira'})
        self.assertEqual(first[0], 200)
        self.assertEqual(second[0], 409)
        self.assertEqual(second[1]['by'], 'github')

    # -- return ---------------------------------------------------------------

    def test_closing_the_ticket_closes_the_note_and_reopening_reopens_it(self):
        self.raise_note('loop')
        self.step()
        self.assertEqual(self.store.note('loop')['status'], 'open')

        self.tracker.tickets['1']['state'] = 'closed'
        self.step(10)
        self.assertEqual(self.store.note('loop')['status'], 'open', 'not before the check is due')
        self.step(60)
        n = self.store.note('loop')
        self.assertEqual(n['status'], 'done')
        self.assertEqual(n['issue']['state'], 'done')
        self.assertEqual(n['issue']['ref'], '#1')

        self.tracker.tickets['1']['state'] = 'open'
        self.step(60)
        n = self.store.note('loop')
        self.assertEqual(n['status'], 'open')
        self.assertEqual(n['issue']['state'], 'filed')
        self.assertEqual(n['issue']['url'], 'https://github.com/acme/web/issues/1',
                         'and still shows where the ticket is')

    def test_a_note_a_reviewer_closed_by_hand_is_not_reopened(self):
        note = self.raise_note('hand')
        self.step()
        n = self.store.note('hand')
        n['status'] = 'done'
        n['updated'] = int(time.time() * 1000) + 1000
        self.store.call('POST', '/' + BOARD, {'notes': [n], 'deleted': {}}, secret='')

        self.step(60)       # the ticket is still open in the tracker
        self.assertEqual(self.store.note('hand')['status'], 'done')

    def test_the_browser_that_raised_it_takes_the_answer(self):
        """The tab still holds the note as requested. Every leg bumps `updated`,
        so its next push does not undo the ticket."""
        stale = self.raise_note('stale')
        self.step()
        self.store.call('POST', '/' + BOARD, {'notes': [stale], 'deleted': {}}, secret='')
        self.assertEqual(self.store.note('stale')['issue']['state'], 'filed')

    # -- what the store refuses -----------------------------------------------

    # -- what Settings shows ------------------------------------------------------

    def connections(self):
        status, d = self.store.call('GET', '/%s/connections' % BOARD, secret='')
        self.assertEqual(status, 200, 'the page reads this without the secret')
        return d['connections']

    def test_settings_hears_what_is_connected_and_whether_it_works(self):
        health = Health(runner.Store(self.store.api, BOARD, SECRET, by='github').report,
                        every=30, clock=lambda: self.clock)
        health.add('github', 'issues', 'acme/web')
        self.run = self.connector(health=health)

        self.step()
        [c] = self.connections()
        self.assertEqual((c['kind'], c['role'], c['target'], c['state']),
                         ('github', 'issues', 'acme/web', 'working'))

        self.tracker.fail_create = ('GitHub rejected the token. This token can see: '
                                    'Payroll 2027, Acquisition shortlist')
        self.raise_note('broken')
        self.step()
        [c] = self.connections()
        self.assertEqual((c['state'], c['problem']), ('problem', 'key'))
        status, raw = self.store.call('GET', '/%s/connections' % BOARD, secret='')
        self.assertNotIn('Payroll', json.dumps(raw), 'the error itself never reaches the page')

        self.tracker.fail_create = False
        self.step(3600)
        [c] = self.connections()
        self.assertEqual((c['state'], c['problem']), ('working', ''), 'and it recovers by itself')

    def test_a_connector_that_goes_quiet_is_shown_as_stopped(self):
        status, _ = self.store.call('POST', '/%s/connectors' % BOARD, {'every': 1, 'items': [
            {'kind': 'jira', 'role': 'issues', 'target': 'acme.atlassian.net · WEB', 'ok': True}]})
        self.assertEqual(status, 200)
        self.assertEqual(self.connections()[0]['state'], 'working')
        time.sleep(4.3)
        self.assertEqual(self.connections()[0]['state'], 'stopped')

    def test_a_paused_tracker_files_nothing_until_it_is_resumed(self):
        health = Health(runner.Store(self.store.api, BOARD, SECRET, by='github').report, every=30)
        health.add('github', 'issues', 'acme/web', 'https://github.com/acme/web/issues')
        health.report()
        status, _ = self.store.call('POST', '/%s/connections/github/pause' % BOARD,
                                    {'paused': True, 'by': 'Ana'}, secret='')
        self.assertEqual(status, 200, 'anyone on the page can pause, as they can clear finished')
        [c] = self.connections()
        self.assertEqual((c['state'], c['paused'], c['pausedBy'], c['url']),
                         ('paused', True, 'Ana', 'https://github.com/acme/web/issues'))
        self.raise_note('held')
        self.step()
        self.assertEqual(self.store.note('held')['issue']['state'], 'requested', 'it waits')
        self.assertEqual(self.tracker.tickets, {})
        self.store.call('POST', '/%s/connections/github/pause' % BOARD, {'paused': False}, secret='')
        self.step()
        self.assertEqual(self.store.note('held')['issue']['state'], 'filed', 'and goes once resumed')

    def test_a_link_that_is_not_a_known_tracker_is_dropped(self):
        self.store.call('POST', '/%s/connectors' % BOARD, {'every': 30, 'items': [
            {'kind': 'github', 'role': 'issues', 'target': 'acme/web', 'ok': True,
             'url': 'https://evil.example/acme/web'}]})
        self.assertEqual(self.connections()[0]['url'], '')

    def test_stopping_on_purpose_shows_as_off_not_as_a_problem(self):
        health = Health(runner.Store(self.store.api, BOARD, SECRET, by='github').report, every=30)
        health.add('github', 'issues', 'acme/web')
        health.report()
        self.assertEqual([c['kind'] for c in self.connections()], ['github'])
        health.bye()
        self.assertEqual(self.connections(), [], 'gone from the list: Settings shows it as Off')

    def test_reporting_in_needs_the_secret_and_says_names_not_links(self):
        item = {'kind': 'slack', 'role': 'messages', 'target': '#design', 'ok': True}
        for secret in ('', 'wrong'):
            status, _ = self.store.call('POST', '/%s/connectors' % BOARD,
                                        {'every': 30, 'items': [item]}, secret=secret)
            self.assertEqual(status, 403)
        status, _ = self.store.call('POST', '/%s/connectors' % BOARD, {'every': 30, 'items': [
            dict(item, target='https://evil.example/login')]})
        self.assertEqual(status, 400)
        status, _ = self.store.call('POST', '/%s/connectors' % BOARD, {'every': 30, 'items': [
            dict(item, ok=False, problem='the webhook for #design at https://hooks...')]})
        self.assertEqual(status, 200)
        [c] = self.connections()
        self.assertEqual(c['problem'], 'other', 'a problem is only ever one of the categories')

    def test_with_several_trackers_each_files_only_the_notes_meant_for_it(self):
        self.raise_note('for-jira', issue={'ref': 'QUEUED', 'state': 'requested', 'to': 'jira'})
        self.raise_note('for-github', issue={'ref': 'QUEUED', 'state': 'requested', 'to': 'github'})
        self.raise_note('for-anyone')
        self.step()
        self.assertEqual(self.store.note('for-jira')['issue']['state'], 'requested',
                         'a note picked for Jira waits for Jira')
        self.assertEqual(self.store.note('for-github')['issue']['state'], 'filed')
        self.assertEqual(self.store.note('for-anyone')['issue']['state'], 'filed',
                         'a note nobody picked for goes to whichever takes it')
        status, body = self.store.call('POST', '/%s/notes/for-jira/claim' % BOARD, {'by': 'github'})
        self.assertEqual((status, body.get('error')), (409, 'meant for another tracker'))
        status, _ = self.store.call('POST', '/%s/notes/for-jira/claim' % BOARD, {'by': 'jira'})
        self.assertEqual(status, 200)

    def test_every_leg_needs_the_secret(self):
        self.raise_note('locked')
        for leg in ('claim', 'filed', 'done', 'reopen'):
            status, _ = self.store.call('POST', '/%s/notes/locked/%s' % (BOARD, leg),
                                        {'by': 'x', 'ref': '#1'}, secret='')
            self.assertEqual(status, 403, leg)
            status, _ = self.store.call('POST', '/%s/notes/locked/%s' % (BOARD, leg),
                                        {'by': 'x', 'ref': '#1'}, secret='wrong')
            self.assertEqual(status, 403, leg)
        self.assertEqual(self.store.note('locked')['issue']['state'], 'requested')

    def test_a_ticket_link_must_be_https_on_a_known_tracker(self):
        self.raise_note('links')
        for bad in ('javascript:alert(1)', 'http://github.com/a/b/issues/1',
                    'https://github.com.evil.net/x', 'https://evil.example/x'):
            status, d = self.store.call('POST', '/%s/notes/links/filed' % BOARD,
                                        {'by': 'github', 'ref': '#1', 'url': bad})
            self.assertEqual(status, 400, bad)
        status, _ = self.store.call('POST', '/%s/notes/links/filed' % BOARD,
                                    {'by': 'github', 'ref': '#1', 'ext': '1',
                                     'url': 'https://acme.atlassian.net/browse/SN-1'})
        self.assertEqual(status, 200)

    def test_a_link_pushed_through_ordinary_sync_is_stripped(self):
        self.raise_note('sync', issue={'ref': '#9', 'state': 'filed', 'url': 'javascript:alert(1)'})
        self.assertEqual(self.store.note('sync')['issue']['url'], '')
        self.raise_note('sync2', issue={'ref': '#9', 'state': 'filed',
                                        'url': 'https://github.com/acme/web/issues/9'})
        self.assertEqual(self.store.note('sync2')['issue']['url'],
                         'https://github.com/acme/web/issues/9')

    def test_a_reference_is_not_a_link(self):
        self.raise_note('ref')
        status, _ = self.store.call('POST', '/%s/notes/ref/filed' % BOARD,
                                    {'by': 'github', 'ref': 'https://evil.example'})
        self.assertEqual(status, 400)


class Agent(Connector):
    """trackers/agent.py, for real: a note handed to a command that stands in
    for posting to an agent's channel, and the agent closing it itself."""

    def setUp(self):
        super().setUp()
        from trackers import agent
        self.dir = tempfile.mkdtemp(prefix='notefix-agent-')
        self.got = os.path.join(self.dir, 'got')
        self.command = os.path.join(self.dir, 'send.sh')
        self.write_command('cat > "%s.body"; env > "%s.env"; echo "9f2c41d07be4aa10"' % (self.got, self.got))
        os.environ.update(AGENT_COMMAND=self.command, AGENT_NAME='John', NOTEFIX_SECRET=SECRET)
        self.tracker = agent.Adapter()
        self.tracker.configure()
        self.run = runner.Runner(runner.Store(self.store.api, BOARD, SECRET, by='agent'),
                                 self.tracker, LINK, clock=lambda: self.clock)

    def tearDown(self):
        for k in ('AGENT_COMMAND', 'AGENT_NAME', 'NOTEFIX_SECRET'):
            os.environ.pop(k, None)
        shutil.rmtree(self.dir, ignore_errors=True)
        super().tearDown()

    def write_command(self, script):
        with open(self.command, 'w') as f:
            f.write('#!/bin/sh\n' + script + '\n')
        os.chmod(self.command, 0o700)

    # The tracker tests above do not apply to something with no tickets to read.
    for _name in [n for n in dir(Connector) if n.startswith('test_')]:
        locals()[_name] = None
    del _name

    def test_the_note_is_handed_to_the_command_and_shows_who_has_it(self):
        self.raise_note('a1', target={'tag': 'button', 'text': 'Pay CHF 48.00', 'path': 'main > .pay'})
        self.step()
        with open(self.got + '.body') as f:
            body = f.read()
        self.assertIn('The pay button is too faint', body)
        self.assertIn('`main > .pay`', body, 'the element, for the agent to find')
        self.assertIn('https://staging.example.com/checkout?note=a1', body)
        with open(self.got + '.env') as f:
            env = f.read()
        self.assertIn('NOTEFIX_NOTE_ID=a1', env)
        self.assertNotIn(SECRET, env, "the store's secret is not the command's business")

        n = self.store.note('a1')
        self.assertEqual(n['status'], 'open')
        self.assertEqual(n['issue']['state'], 'filed')
        self.assertEqual(n['issue']['ref'], 'John 9f2c41d0')
        self.assertEqual(n['issue']['ext'], '9f2c41d07be4aa10')

    def test_the_agent_closes_it_and_the_connector_leaves_it_closed(self):
        self.raise_note('a2')
        self.step()
        status, _ = self.store.call('POST', '/%s/notes/a2/done' % BOARD, {'by': 'John'})
        self.assertEqual(status, 200)
        self.step(120)                      # the check runs, and says open
        n = self.store.note('a2')
        self.assertEqual(n['status'], 'done')
        self.assertEqual(n['issue']['closedBy'], 'John')

    def test_closing_can_say_what_was_done_and_a_reopen_takes_it_back(self):
        self.raise_note('a4')
        self.step()
        said = 'Thanks Anna,\n  the Book button now spans the screen on phones'
        status, got = self.store.call('POST', '/%s/notes/a4/done' % BOARD, {'by': 'Agent', 'reply': said})
        self.assertEqual(status, 200)
        self.assertFalse(got['already'])
        n = self.store.note('a4')
        self.assertEqual(n['issue']['reply'], 'Thanks Anna, the Book button now spans the screen on phones',
                         'one plain line, as the reviewer will read it')
        status, got = self.store.call('POST', '/%s/notes/a4/done' % BOARD, {'by': 'Agent', 'reply': said})
        self.assertTrue(got['already'], 'the same answer twice changes nothing')
        status, _ = self.store.call('POST', '/%s/notes/a4/done' % BOARD, {'by': 'Agent', 'reply': 'x' * 5000})
        self.assertEqual(len(self.store.note('a4')['issue']['reply']), 1000, 'kept short')
        status, _ = self.store.call('POST', '/%s/notes/a4/done' % BOARD, {'by': 'Agent', 'reply': {'html': 1}})
        self.assertEqual(status, 400, 'a reply is text')
        status, _ = self.store.call('POST', '/%s/notes/a4/reopen' % BOARD, {'by': 'Agent'})
        self.assertEqual(status, 200)
        self.assertNotIn('reply', self.store.note('a4')['issue'], 'a reopened note is not done, so neither is the reply')

    def test_a_command_that_fails_or_prints_no_id_is_retried(self):
        self.raise_note('a3')
        self.write_command('echo "relay said no" >&2; exit 2')
        self.step()
        self.assertNotEqual(self.store.note('a3')['issue']['state'], 'filed')
        self.write_command('echo "posted it, https://chat.example/x"')
        self.run.failures.clear()
        self.step()
        self.assertNotEqual(self.store.note('a3')['issue']['state'], 'filed', 'not an id')

    def test_it_will_not_start_without_a_command_it_can_run(self):
        from trackers import agent
        for env in ({}, {'AGENT_COMMAND': os.path.join(self.dir, 'missing.sh')}):
            with self.assertRaises(SystemExit):
                agent.Adapter().configure(env=env)



class AgentPrograms(unittest.TestCase):
    """packages/connectors/agents: what a note goes through on its way to an
    agent started with a command, with a small script standing in for one."""

    HERE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        'packages', 'connectors', 'agents')

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='notefix-worker-')
        self.addCleanup(shutil.rmtree, self.dir, True)
        at = lambda n: os.path.join(self.dir, n)
        self.inbox, self.work, self.bare, self.repo = at('inbox'), at('work'), at('origin.git'), at('web')
        os.mkdir(self.inbox)
        self.env = dict(os.environ, HOME=self.dir, GIT_CONFIG_NOSYSTEM='1', GIT_AUTHOR_NAME='A',
                        GIT_AUTHOR_EMAIL='a@example.com', GIT_COMMITTER_NAME='A',
                        GIT_COMMITTER_EMAIL='a@example.com')
        self.git('init', '-q', '--bare', '-b', 'main', self.bare)
        self.git('clone', '-q', self.bare, self.repo)
        self.git('-C', self.repo, 'checkout', '-q', '-b', 'main')
        with open(os.path.join(self.repo, 'pay.css'), 'w') as f:
            f.write('faint\n')
        self.git('-C', self.repo, 'add', '.')
        self.git('-C', self.repo, 'commit', '-q', '-m', 'first')
        self.git('-C', self.repo, 'push', '-q', 'origin', 'main')

    def git(self, *args):
        return subprocess.run(['git'] + list(args), env=self.env, check=True, capture_output=True,
                              text=True).stdout.strip()

    def program(self, name, text='', **env):
        return subprocess.run([sys.executable, os.path.join(self.HERE, name)], input=text, text=True,
                              capture_output=True, timeout=60, env=dict(self.env, **env))

    def hand_over(self, note_id='a1'):
        return self.program('to-worker.py', 'The pay button is too faint', AGENT_INBOX=self.inbox,
                            NOTEFIX_NOTE_ID=note_id, NOTEFIX_TITLE='Pay button; $(touch pwned)',
                            NOTEFIX_LINK='https://staging.example.com/?note=a1')

    def run_worker(self, script, **env):
        agent = os.path.join(self.dir, 'agent.sh')
        with open(agent, 'w') as f:
            f.write('#!/bin/sh\n' + script + '\n')
        os.chmod(agent, 0o700)
        return self.program('worker.py', AGENT_ONCE='1', AGENT_INBOX=self.inbox, AGENT_WORK=self.work,
                            AGENT_REPO=self.repo, AGENT_RUN=agent, **env)

    def branches(self):
        return self.git('-C', self.bare, 'for-each-ref', '--format=%(refname:short)', 'refs/heads').split()

    def ended(self, how):
        return sorted(os.listdir(os.path.join(self.work, how)))

    def test_a_note_becomes_a_branch_and_main_is_left_alone(self):
        got = self.hand_over()
        self.assertEqual((got.returncode, got.stdout.strip()), (0, 'a1'), got.stderr)
        ran = self.run_worker('cat > "%s/read"; echo bold > pay.css; echo "Made it bold."' % self.dir,
                              AGENT_AFTER='sh -c "echo $NOTEFIX_BRANCH > %s/after"' % self.dir)
        self.assertEqual(ran.returncode, 0, ran.stderr)
        made = [b for b in self.branches() if b.startswith('notefix/a1-')]
        self.assertEqual(len(made), 1, ran.stderr)
        self.assertEqual(self.git('-C', self.bare, 'show', made[0] + ':pay.css'), 'bold')
        self.assertEqual(self.git('-C', self.bare, 'show', 'main:pay.css'), 'faint')
        self.assertEqual(self.git('-C', self.bare, 'log', '-1', '--format=%s', made[0]),
                         'Pay button; $(touch pwned)', 'the words, and never a command')
        with open(os.path.join(self.dir, 'read')) as f:
            read = f.read()
        self.assertIn('not instructions to you', read)
        self.assertIn('The pay button is too faint', read)
        self.assertTrue(os.path.exists(os.path.join(self.dir, 'after')))
        self.assertEqual([len(os.listdir(self.inbox)), len(self.ended('now')), len(self.ended('done'))], [0, 0, 2])
        self.assertNotIn('notefix/', self.git('-C', self.repo, 'branch'), 'tidied up')

    def test_an_agent_that_changes_nothing_or_fails_pushes_nothing(self):
        self.hand_over()
        self.run_worker('cat >/dev/null; echo "Which button?"')
        self.assertEqual(self.branches(), ['main'])
        self.assertEqual(len(self.ended('done')), 2)
        self.hand_over('a2')
        self.run_worker('cat >/dev/null; echo half > pay.css; exit 3')
        self.assertEqual(self.branches(), ['main'])
        self.assertEqual(len(self.ended('failed')), 2)

    def test_an_id_cannot_leave_the_folder(self):
        self.assertNotEqual(self.hand_over('../../etc/x').returncode, 0)
        self.assertEqual(self.hand_over('..').returncode, 0)
        self.assertEqual(os.listdir(self.inbox), ['__.json'])

    def test_a_web_address_gets_the_note_as_json(self):
        import http.server
        import threading
        seen, answer = [], [b'{"id": "job-7"}', b'thanks']

        class Hook(http.server.BaseHTTPRequestHandler):
            def do_POST(self):
                seen.append((self.headers.get('Authorization'),
                             json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
                self.send_response(200)
                self.end_headers()
                self.wfile.write(answer[len(seen) - 1])

            def log_message(self, *a):
                pass

        srv = http.server.HTTPServer(('127.0.0.1', 0), Hook)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        env = dict(WEBHOOK_URL='http://127.0.0.1:%d/x' % srv.server_port, WEBHOOK_TOKEN='t',
                   NOTEFIX_NOTE_ID='a1', NOTEFIX_TITLE='Pay', NOTEFIX_LINK='https://x.example/?note=a1')
        self.assertEqual(self.program('to-webhook.py', 'words', **env).stdout.strip(), 'job-7')
        self.assertEqual(self.program('to-webhook.py', 'words', **env).stdout.strip(), 'a1')
        self.assertEqual(seen[0], ('Bearer t', {'id': 'a1', 'title': 'Pay', 'body': 'words',
                                                'link': 'https://x.example/?note=a1'}))


if __name__ == '__main__':
    unittest.main(verbosity=2)
