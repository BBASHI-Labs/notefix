#!/usr/bin/env python3
"""
The operator's own numbers, at /app/admin.

    python3 test/admin_test.py

The page is read-only and says nothing a customer typed except the names of
projects and the addresses of their owners, so most of what is worth testing is
who CANNOT open it. That is checked three ways round: signed out, signed in as
somebody ordinary, and on a server where nobody was named an operator at all.

The last one is the one that matters. `NOTEFIX_ADMINS` unset has to mean NOBODY,
because the alternative failure -- an unconfigured server where the first person
to sign in reads every customer's project list -- is silent, and would stay
silent until somebody noticed.
"""

import json
import os
import re
import shutil
import sys
import tempfile
import unittest
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from accounts_test import Browser, Server  # noqa: E402

BOSS = 'boss@example.com'
SOMEBODY = 'else@example.com'
SITE = 'https://loud.example'


class AdminPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix='notefix-admin-')
        cls.server = Server(cls.dir, NOTEFIX_ADMINS=BOSS)

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def boss(self):
        """ONE session, made once and reused.

        Signing in per test looks tidier and hits the cap on sign-in links per
        address (accounts.LINKS_PER_ADDRESS_PER_HOUR), which fails as a 400 in
        whichever test happens to be sixth. The cap is right; a test that signs
        the same person in six times in one second is not a test of anything."""
        if not getattr(self.__class__, '_boss', None):
            b = Browser(self.server)
            b.sign_in(BOSS, 'The Boss')
            self.__class__._boss = b
        return self.__class__._boss

    # ---- who cannot open it ----------------------------------------------------

    def test_signed_out_is_sent_to_sign_in(self):
        code, _, loc = Browser(self.server).get('/app/admin')
        self.assertEqual(code, 303)
        self.assertTrue(loc.endswith('/app/signin'), loc)

    def test_somebody_ordinary_is_told_the_page_is_not_here(self):
        b = Browser(self.server)
        b.sign_in(SOMEBODY, 'Ordinary')
        code, body, _ = b.get('/app/admin')
        # A 404 and not a 403: a refusal that names the page tells somebody
        # there is something here worth coming back for.
        self.assertEqual(code, 404)
        self.assertIn('<title>This page is not here', body)
        # Assert on RENDERED markup, not on wording. Every page here carries the
        # whole stylesheet inline, so a phrase that also appears in a CSS
        # comment is found on a page that does not contain the thing at all.
        self.assertNotIn('<h1>The numbers</h1>', body)
        self.assertNotIn('Where people stop', body)
        self.assertNotIn('<div class="stat">', body)

    def test_the_operator_gets_in(self):
        code, body, _ = self.boss().get('/app/admin')
        self.assertEqual(code, 200)
        self.assertIn('Where people stop', body)

    def test_only_an_operator_is_shown_the_way_in(self):
        """The nav link is a convenience, not the lock, but it should still not
        be dangled in front of somebody the page would refuse."""
        # /app/account rather than /app: with no projects yet, /app is a 303 to
        # the welcome page and its empty body would pass this either way.
        b = Browser(self.server)
        b.sign_in('nolink@example.com', 'No Link')
        ordinary = b.get('/app/account')
        self.assertEqual(ordinary[0], 200)
        self.assertNotIn('/app/admin', ordinary[1])
        self.assertIn('/app/admin', self.boss().get('/app/account')[1])

    # ---- what it says ----------------------------------------------------------

    def test_the_counts_follow_what_is_really_there(self):
        boss = self.boss()
        before = numbers(boss.get('/app/admin')[1])
        maker = Browser(self.server)
        maker.sign_in('maker@example.com', 'Maker')
        maker.new_project('Harbour Rebuild', site='https://harbour.example')
        after = numbers(boss.get('/app/admin')[1])
        self.assertEqual(after['Projects'], before['Projects'] + 1)
        self.assertEqual(after['Accounts'], before['Accounts'] + 1)
        self.assertIn('Harbour Rebuild', boss.get('/app/admin')[1])

    def test_the_default_project_is_not_counted_as_a_customer(self):
        """A self-hosted install keeps its boards on a `default` project, made
        again at every server start and owned by nobody.

        The first version of this page counted rows in `projects`, so a server
        with no customers at all reported one project beside a funnel saying
        nobody had made one. Both numbers were right and together they were a
        lie, which is the kind a tile tells best."""
        body = self.boss().get('/app/admin')[1]
        owned = count_owners(self.server)
        self.assertEqual(numbers(body)['Projects'], owned)
        # Not hidden, said: the page explains what it left out.
        self.assertIn('belongs to nobody', body)
        # And the row is still in the table, so nothing is out of sight.
        self.assertIn('no owner', body)

    def test_a_project_nobody_has_used_reads_as_never(self):
        boss = self.boss()
        maker = Browser(self.server)
        maker.sign_in('quiet@example.com', 'Quiet')
        maker.new_project('Never Touched')
        body = boss.get('/app/admin')[1]
        row = re.search(r'Never Touched.*?</tr>', body, re.S)
        self.assertTrue(row, 'the project is not on the page')
        # No note has ever arrived, so the tag has never fired. Saying "never"
        # rather than showing a date from somewhere else is the whole point of
        # the column: it is the step where people are lost.
        self.assertIn('never', row.group(0))

    def test_a_note_is_counted_but_never_printed(self):
        """The page counts; it does not read. A note body that turned up here
        would be a customer's words on a screen they never put them on.

        Both halves are asserted against the same note, so neither can pass by
        accident: the count has to move, which proves the note really landed,
        and the text has to be absent, which is then worth something."""
        boss = self.boss()
        writer = Browser(self.server)
        writer.sign_in('writer@example.com', 'Writer')
        slug = writer.new_project('Loud Project', site=SITE)
        token = site_token(writer, slug)
        secret = 'ZZTOPSECRETNOTEBODYZZ'

        before = numbers(boss.get('/app/admin')[1])['Notes']
        code, _ = push_note(self.server, slug, token, {'id': 'n-admin', 'updated': 1,
                                                       'text': secret, 'x': .5, 'y': .5})
        self.assertEqual(code, 200, 'the note did not land, so the rest proves nothing')

        body = boss.get('/app/admin')[1]
        self.assertEqual(numbers(body)['Notes'], before + 1)
        self.assertIn('Loud Project', body)          # the project is counted
        self.assertNotIn(secret, body)               # its contents are not


class NobodyNamed(unittest.TestCase):
    """A server where NOTEFIX_ADMINS was never set has no operator, not every
    operator. This is the test that would catch the dangerous mistake."""

    def test_unset_means_nobody_not_everybody(self):
        folder = tempfile.mkdtemp(prefix='notefix-noadmin-')
        server = Server(folder)                      # no NOTEFIX_ADMINS at all
        try:
            b = Browser(server)
            b.sign_in(BOSS, 'The Boss')
            code, body, _ = b.get('/app/admin')
            self.assertEqual(code, 404)
            self.assertNotIn('Where people stop', body)
        finally:
            server.stop()
            shutil.rmtree(folder, ignore_errors=True)

    def test_the_list_ignores_case_and_spaces(self):
        folder = tempfile.mkdtemp(prefix='notefix-admincase-')
        server = Server(folder, NOTEFIX_ADMINS=' Someone@Example.COM , other@example.com ')
        try:
            b = Browser(server)
            b.sign_in('someone@example.com', 'Someone')
            self.assertEqual(b.get('/app/admin')[0], 200)
        finally:
            server.stop()
            shutil.rmtree(folder, ignore_errors=True)


def count_owners(server):
    """Projects with an owner, read straight out of the database, so the test
    does not check the page against the same query that drew it."""
    import sqlite3
    con = sqlite3.connect('file:%s?mode=ro' % os.path.join(server.dir, 'notefix.db'), uri=True)
    try:
        return con.execute("SELECT COUNT(DISTINCT project_id) FROM members "
                           "WHERE role = 'owner'").fetchone()[0]
    finally:
        con.close()


def numbers(body):
    """The headline tiles, as {label: count}."""
    out = {}
    for n, label in re.findall(r'<div class="stat"><b>([\d,]+)</b><span>([^<]+)</span>', body):
        out[label] = int(n.replace(',', ''))
    return out


def site_token(b, slug, origin=SITE):
    """The token the tag on a customer's own page is handed, so a note can be
    written the way a real one is rather than poked into the database."""
    b.get('/app/connect?' + urllib.parse.urlencode({'project': slug, 'origin': origin}))
    _, body, _ = b.post('/app/connect', {'project': slug, 'origin': origin, 'step': 'allow'})
    return re.search(r'data-token="([^"]+)"', body).group(1)


def push_note(server, slug, token, note, board='home', origin=SITE):
    data = json.dumps({'notes': [note], 'deleted': {}}).encode()
    req = urllib.request.Request('%s/api/p/%s/%s' % (server.base, slug, board), data=data,
                                 method='POST',
                                 headers={'Content-Type': 'application/json', 'Origin': origin,
                                          'Authorization': 'Bearer ' + token})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read() or b'{}')


if __name__ == '__main__':
    unittest.main(verbosity=1)
