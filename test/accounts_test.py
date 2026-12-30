#!/usr/bin/env python3
"""
Accounts and the dashboard, through the pages, the way a person uses them.

    python3 test/accounts_test.py

Starts its own store with no mail server, so every email lands in the outbox
folder, and reads the sign-in links from there like a person reading their mail.
"""

import email
import glob
import html
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from store_test import STORE, spare_port  # noqa: E402

sys.path.insert(0, STORE)
import accounts  # noqa: E402


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


class Server:
    def __init__(self, folder, **env):
        self.dir = folder
        self.port = spare_port()
        self.base = 'http://127.0.0.1:%d' % self.port
        clean = {k: v for k, v in os.environ.items()
                 if not k.startswith(('NOTIFY_SMTP', 'NOTEFIX_SMTP', 'NOTEFIX_PUBLIC', 'NOTEFIX_DEV'))}
        clean.update(dict(dict(NOTEFIX_SIGNUP='open', NOTEFIX_LINKS_PER_IP='1000', NOTES_DATA=folder,
                                NOTES_PORT=str(self.port), NOTES_BOARDS='review'), **env))
        # To a file, not a pipe: nobody reads a pipe while the tests run, and a
        # full one would stop the server mid-test.
        self.log = open(os.path.join(folder, 'server.log'), 'w')
        self.proc = subprocess.Popen([sys.executable, os.path.join(STORE, 'server.py')], env=clean,
                                     stdout=self.log, stderr=subprocess.STDOUT, text=True)
        for _ in range(100):
            if self.proc.poll() is not None:
                raise RuntimeError('store exited: ' + open(os.path.join(folder, 'server.log')).read())
            try:
                urllib.request.urlopen(self.base + '/health', timeout=1)
                return
            except OSError:
                time.sleep(0.05)
        raise RuntimeError('store did not start')

    def stop(self):
        self.proc.terminate()
        self.proc.wait(timeout=5)
        self.log.close()

    def mails(self):
        out = []
        for path in sorted(glob.glob(os.path.join(self.dir, 'outbox', '*.eml'))):
            with open(path, 'rb') as f:
                out.append(email.message_from_bytes(f.read()))
        return out

    def link_for(self, address, before=0):
        """The newest sign-in link mailed to `address`."""
        for _ in range(100):
            got = [m for m in self.mails() if m['To'] == address]
            if len(got) > before:
                text = got[-1].get_payload()[0].get_payload(decode=True).decode()
                return re.search(r'(http://\S+/app/link\?t=\S+)', text).group(1)
            time.sleep(0.03)
        raise AssertionError('no email to ' + address)


class Browser:
    """Cookies, no automatic redirects, and the last page's form key."""

    def __init__(self, server, agent='Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/130.0 Safari/537.36'):
        self.s = server
        self.jar = CookieJar()
        self.agent = agent
        self.open = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar), NoRedirect)
        self.key = ''

    def go(self, method, path, form=None, origin=None, key=True):
        url = path if path.startswith('http') else self.s.base + path
        data = None
        headers = {'User-Agent': self.agent}
        if form is not None:
            form = dict(form)
            if key and self.key and 'k' not in form:
                form['k'] = self.key
            data = urllib.parse.urlencode(form).encode()
            headers['Content-Type'] = 'application/x-www-form-urlencoded'
            headers['Origin'] = origin or self.s.base
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            r = self.open.open(req)
            code, body, loc = r.status, r.read().decode(), r.headers.get('Location')
        except urllib.error.HTTPError as e:
            code, body, loc = e.code, e.read().decode(), e.headers.get('Location')
        m = re.search(r'name="k" value="([0-9a-f]+)"', body)
        if m:
            self.key = m.group(1)
        return code, html.unescape(body), loc

    def get(self, path):
        return self.go('GET', path)

    def new_project(self, name, site=None, slug=None, guests=False):
        """Make a project, and move it to `slug` if given, so a test can name
        its address. `guests` answers the new page's question. Returns the address."""
        self.get('/app/new')
        form = {'step': 'site', 'name': name, 'who': 'anyone' if guests else 'team'}
        form.update({'site': site} if site else {'skip': '1'})
        code, _, loc = self.post('/app/new', form)
        assert code == 303, code
        got = urllib.parse.urlsplit(loc).path.split('/')[3]
        if slug and slug != got:
            self.get('/app/p/%s/settings' % got)
            code, _, _ = self.post('/app/p/%s/settings' % got, {'slug': slug, 'confirm': '1'})
            assert code == 303, code
            got = slug
        return got

    def post(self, path, form, **kw):
        return self.go('POST', path, form, **kw)

    def sign_in(self, address, name=None):
        before = len([m for m in self.s.mails() if m['To'] == address])
        code, _, loc = self.post('/app/signin', {'email': address})
        assert code == 303, code
        link = self.s.link_for(address, before)
        code, body, _ = self.get(link)
        assert 'Sign in' in body, body
        tok = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query)['t'][0]
        code, _, loc = self.post('/app/link', {'t': tok})
        assert code == 303, code
        if name and loc.endswith('/app/welcome'):
            self.get('/app/welcome')
            self.post('/app/welcome', {'name': name})
        return loc


class Accounts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix='notefix-accounts-')
        cls.server = Server(cls.dir)

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def browser(self):
        return Browser(self.server)

    def test_signed_out_you_are_asked_to_sign_in(self):
        code, _, loc = self.browser().get('/app')
        self.assertEqual(code, 303)
        self.assertTrue(loc.endswith('/app/signin'))
        code, body, _ = self.browser().get('/app/signin')
        self.assertIn('Email me a link', body)

    def test_the_first_sign_in_creates_the_account_and_asks_a_name_then_a_project(self):
        b = self.browser()
        code, _, loc = b.post('/app/signin', {'email': 'New.Person@Example.com'})
        self.assertIn('/app/signin/sent', loc)
        code, body, _ = b.get(loc)
        self.assertIn('n•••@example.com', body)
        self.assertIn('outbox', body, 'no mail server, so it says where the email went')
        self.assertNotIn('/app/link?t=', body, 'and never shows the link itself outside dev')

        link = self.server.link_for('new.person@example.com')
        # Opening the link spends nothing: a mail scanner fetching it signs nobody in.
        for _ in range(2):
            code, body, _ = b.get(link)
            self.assertEqual(code, 200)
            self.assertIn('new.person@example.com', body)
        tok = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query)['t'][0]
        code, _, loc = b.post('/app/link', {'t': tok})
        self.assertTrue(loc.endswith('/app/welcome'))
        cookie = [c for c in b.jar if c.name == 'notefix_session'][0]
        self.assertEqual(cookie.path, '/app')

        code, body, _ = b.get('/app/welcome')
        self.assertIn('What should we call you', body)
        code, _, loc = b.post('/app/welcome', {'name': '  Dana   Scully '})
        self.assertTrue(loc.endswith('/app/new'), 'no projects yet, so it goes to making one')
        code, _, loc = b.get('/app')
        self.assertTrue(loc.endswith('/app/new'))

        # A spent link does not work twice.
        other = self.browser()
        code, body, _ = other.post('/app/link', {'t': tok})
        self.assertEqual(code, 404)
        self.assertIn('expired', body)

    def test_links_and_sessions_are_kept_only_as_hashes(self):
        b = self.browser()
        b.sign_in('hashes@example.com', 'Hash')
        link_tok = urllib.parse.parse_qs(urllib.parse.urlsplit(
            self.server.link_for('hashes@example.com')).query)['t'][0]
        session_tok = [c for c in b.jar if c.name == 'notefix_session'][0].value
        con = sqlite3.connect(os.path.join(self.dir, 'notefix.db'))
        dump = '\n'.join(con.iterdump())
        con.close()
        self.assertNotIn(link_tok, dump)
        self.assertNotIn(session_tok, dump)
        self.assertIn(accounts.digest(session_tok), dump)

    def test_an_old_link_has_expired(self):
        b = self.browser()
        b.post('/app/signin', {'email': 'late@example.com'})
        link = self.server.link_for('late@example.com')
        tok = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query)['t'][0]
        con = sqlite3.connect(os.path.join(self.dir, 'notefix.db'))
        con.execute('UPDATE signin_links SET created = created - ? WHERE hash = ?',
                    (accounts.LINK_TTL_MS + 1000, accounts.digest(tok)))
        con.commit()
        con.close()
        code, body, _ = b.get(link)
        self.assertEqual(code, 404)
        code, body, _ = b.post('/app/link', {'t': tok})
        self.assertEqual(code, 404)

    def test_too_many_links_for_one_address_waits(self):
        b = self.browser()
        for _ in range(accounts.LINKS_PER_ADDRESS_PER_HOUR):
            code, _, _ = b.post('/app/signin', {'email': 'eager@example.com'})
            self.assertEqual(code, 303)
        code, body, _ = b.post('/app/signin', {'email': 'eager@example.com'})
        self.assertEqual(code, 400)
        self.assertIn('Too many', body)

    def test_not_an_address_is_said_plainly(self):
        code, body, _ = self.browser().post('/app/signin', {'email': 'priya at example'})
        self.assertEqual(code, 400)
        self.assertIn('does not look like an email address', body)

    def test_a_project_gets_a_site_and_a_tag(self):
        b = self.browser()
        b.sign_in('owner@example.com', 'Olive')
        code, body, _ = b.get('/app/new')
        self.assertIn('Create a project', body)
        self.assertIn('Site address', body, 'both questions on one page')
        self.assertIn('What happens next', body)
        code, body, _ = b.post('/app/new', {'step': 'site', 'name': 'Acme website', 'site': ''})
        self.assertEqual(code, 400, 'no site and no No site yet: asked for one')
        self.assertIn('value="Acme website"', body, 'with the name kept')
        code, body, _ = b.post('/app/new', {'step': 'site', 'name': 'Acme website', 'site': 'http://acme.com'})
        self.assertEqual(code, 400)
        self.assertIn('https', body)
        code, _, loc = b.post('/app/new', {'step': 'site', 'name': 'Acme website',
                                           'site': 'https://staging.acme.com/pricing?x=1'})
        slug = urllib.parse.urlsplit(loc).path.split('/')[-1]
        self.assertRegex(slug, r'^acme-website-[a-z2-9]{6}$', 'the name, and a part nobody can guess')
        code, body, _ = b.get(loc)
        self.assertEqual(code, 200)
        self.assertIn('data-project="%s"' % slug, body)
        self.assertIn('staging.acme.com', body, 'the new project says where it works')
        self.assertIn('0 of 4', body)
        self.assertIn('Acme website is ready', body, 'no notes yet: the tag comes first')
        self.assertLess(body.index('id="tag"'), body.index('Get Acme website going'))

        # The tag and the sites live on Settings, where a project is set up.
        code, body, _ = b.get('/app/p/%s/settings' % slug)
        self.assertIn('data-project="%s"' % slug, body)
        self.assertIn('https://staging.acme.com', body)
        self.assertNotIn('/pricing', body, 'a site is kept as its origin')

        # A second project with the same name gets its own address.
        b.get('/app/new')
        code, _, loc = b.post('/app/new', {'step': 'site', 'name': 'Acme website', 'skip': '1'})
        second = urllib.parse.urlsplit(loc).path.split('/')[-1]
        self.assertRegex(second, r'^acme-website-[a-z2-9]{6}$')
        self.assertNotEqual(second, slug)
        code, body, _ = b.get(loc)
        self.assertIn('will not work anywhere yet', body)
        b.get('/app/p/%s/settings' % second)
        b.post('/app/p/%s/sites' % second, {'site': 'localhost:3000'})
        code, body, _ = b.get('/app/p/%s/settings' % second)
        self.assertIn('http://localhost:3000', body)

        code, body, _ = b.get('/app')
        self.assertIn('Acme website', body)
        self.assertIn('staging.acme.com', body)

    def test_a_project_is_only_seen_by_its_members(self):
        owner, stranger = self.browser(), self.browser()
        owner.sign_in('mine@example.com', 'Mine')
        owner.get('/app/new')
        _, _, loc = owner.post('/app/new', {'step': 'site', 'name': 'Private thing', 'skip': '1'})
        stranger.sign_in('stranger@example.com', 'Stranger')
        code, body, _ = stranger.get(loc)
        self.assertEqual(code, 404)
        code, body, _ = stranger.get('/app/p/no-such-project')
        self.assertEqual(code, 404)
        stranger.get('/app/account')
        code, _, _ = stranger.post(loc + '/sites', {'site': 'evil.example.com'})
        self.assertEqual(code, 404)

    def test_the_mark_is_served_for_the_letters_it_sends(self):
        import urllib.request
        with urllib.request.urlopen(self.server.base + '/app/mark.png') as r:
            data = r.read()
            self.assertEqual(r.headers['Content-Type'], 'image/png')
            self.assertTrue(data.startswith(b'\x89PNG'), 'a real PNG')
            self.assertIn('max-age', r.headers['Cache-Control'])
        b = self.browser()
        b.sign_in('picture@example.com', 'Pic')
        mail = [m for m in self.server.mails() if m['To'] == 'picture@example.com'][-1]
        html = mail.get_payload()[1].get_payload(decode=True).decode()
        self.assertIn('/app/mark.png" width="24"', html, 'the letter points at it')

    def test_a_wrong_address_says_where_to_go(self):
        b = self.browser()
        code, body, _ = b.get('/app/whatever')
        self.assertEqual(code, 404)
        self.assertIn('This page is not here', body)
        self.assertIn('<code>/app/whatever</code>', body)
        self.assertIn('/app/signin', body, 'signed out: a way to sign in')
        b.sign_in('lost@example.com', 'Lost')
        slug = b.new_project('Somewhere')
        code, body, _ = b.get('/app/whatever')
        self.assertIn('Go to your projects', body)
        self.assertIn('/app/p/%s' % slug, body, 'and their projects, to pick from')
        code, body, _ = b.get('/app/p/%s/nonsense' % slug)
        self.assertEqual(code, 404)
        self.assertIn('Back to Somewhere', body)
        # Addresses people type from habit go where they meant.
        for typed, goes in (('/app/projects', '/app'), ('/app/settings', '/app/account'),
                            ('/app/login', '/app/signin'), ('/app/signout', '/app')):
            code, _, loc = b.get(typed)
            self.assertEqual(code, 303, typed)
            self.assertTrue(loc.endswith(goes), (typed, loc))
        self.assertEqual(b.get('/app/account')[0], 200, 'and /app/signout as a link signs nobody out')

    def test_the_code_in_the_email_signs_in_the_browser_that_asked(self):
        """A link only ever signs in the browser that opens it. The code is for
        the other case: mail opened somewhere else, or read on a phone."""
        laptop = self.browser()
        code, _, _ = laptop.post('/app/signin', {'email': 'coded@example.com'})
        self.assertEqual(code, 303)
        for _ in range(100):                       # the email goes out on its own thread
            got = [m for m in self.server.mails() if m['To'] == 'coded@example.com']
            if got:
                break
            time.sleep(0.03)
        mail = got[-1]
        text = mail.get_payload()[0].get_payload(decode=True).decode()
        typed = re.search(r'type this code where you asked to sign in: ([A-Z0-9-]+)', text).group(1)
        # Four and four. It was three and three, until the lookup was noticed to
        # match a code against every live link rather than against one address:
        # a guesser needs any code, not a particular one, so the keyspace had to
        # stop being a billion. Still two groups to read off a phone.
        self.assertRegex(typed, r'^[A-Z2-9]{4}-[A-Z2-9]{4}$', 'written in two halves, and easy to read back')
        html = mail.get_payload()[1].get_payload(decode=True).decode()
        self.assertIn(typed, html, 'and in the html, for people who read that')

        code, body, _ = laptop.get('/app/signin/sent?to=c%E2%80%A2%E2%80%A2%E2%80%A2@example.com')
        self.assertIn('Or type the code from the email', body)

        # A near miss changes nothing, and says so.
        code, body, _ = laptop.post('/app/signin', {'step': 'code', 'code': 'AAAA-BBBB'})
        self.assertEqual(code, 400)
        self.assertIn('does not fit', body)

        # Typed as it was read: spaces, lower case and the dash all forgiven.
        code, _, loc = laptop.post('/app/signin', {'step': 'code', 'code': ' %s ' % typed.lower()})
        self.assertEqual(code, 303)
        self.assertTrue(loc.endswith('/app/welcome'), loc)
        laptop.get('/app/welcome')
        laptop.post('/app/welcome', {'name': 'Coded'})
        self.assertEqual(laptop.get('/app')[0], 303, 'signed in, and on to their projects')

        # Once only: the same code cannot sign in a second browser.
        other = self.browser()
        code, body, _ = other.post('/app/signin', {'step': 'code', 'code': typed})
        self.assertEqual(code, 400)
        self.assertIn('does not fit', body)

    def invite_link_for(self, address):
        """The newest invitation emailed to an address."""
        for _ in range(100):
            got = [m for m in self.server.mails()
                   if m['To'] == address and 'invited you' in str(m['Subject'])]
            if got:
                text = got[-1].get_payload()[0].get_payload(decode=True).decode()
                return got[-1], re.search(r'(http://\S+/app/invite\?t=\S+)', text).group(1)
            time.sleep(0.03)
        raise AssertionError('no invitation to ' + address)

    def test_signing_in_takes_up_an_invitation_without_the_link(self):
        """The invitation proves the owner wanted that address; signing in
        proves the address. Opening the invitation link is then a formality,
        and waiting for it left people invited but locked out."""
        owner = self.browser()
        owner.sign_in('host@example.com', 'Host')
        slug = owner.new_project('Shared thing')
        owner.get('/app/p/%s/people' % slug)
        code, body, _ = owner.post('/app/p/%s/people' % slug, {'invite': 'guest.star@example.com'})
        self.assertIn('Invitation sent', body)

        # They sign in the ordinary way, with no invitation link in sight.
        them = self.browser()
        them.sign_in('guest.star@example.com', 'Star')
        code, body, _ = them.get('/app/p/%s' % slug)
        self.assertEqual(code, 200, 'a member now, without opening the invitation')
        self.assertIn('Shared thing', body)

        # The invitation email is still in their inbox. Its link now says what
        # became of it, rather than calling a spent invitation expired.
        _, link = self.invite_link_for('guest.star@example.com')
        code, _, loc = them.get(link)
        self.assertEqual(code, 303, 'already a member: straight to the project')
        self.assertIn('/app/p/%s' % slug, loc)
        stranger = self.browser()
        code, body, _ = stranger.get(link)
        self.assertIn('This invitation has been used', body)
        self.assertIn('guest.star@example.com', body)
        self.assertNotIn('expired', body)

        # And the owner's People tab no longer shows them as waiting.
        code, body, _ = owner.get('/app/p/%s/people' % slug)
        self.assertIn('guest.star@example.com', body)
        self.assertNotIn('Invited', body, 'nobody is left pending')

    def test_a_member_sees_the_notes_and_not_the_owner_s_setup(self):
        owner = self.browser()
        owner.sign_in('boss@example.com', 'Boss')
        slug = owner.new_project('Quiet thing', 'quiet.example.com')
        owner.get('/app/p/%s/people' % slug)
        owner.post('/app/p/%s/people' % slug, {'invite': 'member@example.com'})
        them = self.browser()
        them.sign_in('member@example.com', 'Mem')

        code, body, _ = them.get('/app/p/%s' % slug)
        self.assertEqual(code, 200)
        self.assertNotIn('Your tag', body, 'the tag is the owner\'s business')
        self.assertNotIn('notefix-embed.js', body)
        self.assertNotIn('Get Quiet thing going', body, 'and so is the checklist')
        self.assertNotIn('Add a site', body)
        self.assertIn('Boss', body, 'it says who to ask')
        self.assertIn('Boards', body)
        self.assertIn('Choose your emails', body)

        # The tabs they cannot use are gone, and going there anyway lands back.
        for section in ('people', 'connections', 'settings'):
            self.assertNotIn('/app/p/%s/%s' % (slug, section), body, section)
            code, _, loc = them.get('/app/p/%s/%s' % (slug, section))
            self.assertEqual(code, 303, section)
            self.assertTrue(loc.endswith('/app/p/%s' % slug), loc)
        code, body, _ = them.get('/app/p/%s/notifications' % slug)
        self.assertEqual(code, 200, 'notifications are theirs to choose')

        # And on the projects page, no setup bar on somebody else's project.
        code, body, _ = them.get('/app')
        self.assertIn('Quiet thing', body)
        self.assertNotIn('of 4 set up', body)

    def test_a_form_from_another_site_or_without_its_key_changes_nothing(self):
        b = self.browser()
        b.sign_in('guarded@example.com', 'Guarded')
        b.get('/app/account')
        code, body, _ = b.post('/app/account', {'name': 'Hijacked'}, origin='https://evil.example')
        self.assertEqual(code, 403)
        code, body, _ = b.post('/app/account', {'name': 'Hijacked', 'k': 'nope'})
        self.assertEqual(code, 403)
        code, body, _ = b.get('/app/account')
        self.assertIn('value="Guarded"', body)
        code, body, _ = b.post('/app/account', {'name': 'Renamed'})
        self.assertIn('Saved', body)

    def test_sign_out_everywhere_else_and_sign_out(self):
        laptop = self.browser()
        phone = Browser(self.server, agent='Mozilla/5.0 (iPhone; CPU iPhone OS 17_0) Safari/604.1')
        laptop.sign_in('two@example.com', 'Two')
        phone.sign_in('two@example.com')
        code, body, _ = laptop.get('/app/account')
        self.assertIn('Chrome on Mac', body)
        self.assertIn('Safari on iPhone', body)
        self.assertIn('Sign out everywhere else (1)', body)
        laptop.post('/app/account', {'action': 'elsewhere'})
        code, _, loc = phone.get('/app')
        self.assertTrue(loc.endswith('/app/signin'), 'the phone is signed out')
        code, _, _ = laptop.get('/app/account')
        self.assertEqual(code, 200, 'the laptop is not')
        laptop.post('/app/signout', {})
        code, _, loc = laptop.get('/app/account')
        self.assertTrue(loc.endswith('/app/signin'))

    def test_deleting_an_account_takes_the_projects_only_it_owns(self):
        b = self.browser()
        b.sign_in('leaving@example.com', 'Leaving')
        b.get('/app/new')
        b.post('/app/new', {'step': 'site', 'name': 'Goes too', 'skip': '1'})
        code, body, _ = b.get('/app/account/delete')
        self.assertIn('Goes too', body)
        self.assertIn('no notes yet', body, 'what is in it, said before it goes')
        self.assertIn('Not deleted', body)
        self.assertIn('Delete my account and 1 project', body)

        # Nothing happens without the address typed, or with somebody else's.
        for typed in ('', 'someone@example.com', 'leaving@example'):
            code, body, _ = b.post('/app/account/delete', {'confirm': typed})
            self.assertEqual(code, 400, typed)
            self.assertIn('Type your email address exactly', body)
        con = sqlite3.connect(os.path.join(self.dir, 'notefix.db'))
        self.assertIsNotNone(con.execute("SELECT 1 FROM accounts WHERE email = 'leaving@example.com'").fetchone())
        con.close()

        code, body, _ = b.post('/app/account/delete', {'confirm': ' Leaving@Example.com '})
        self.assertIn('Your account is deleted', body)
        self.assertIn('Goes too', body, 'and it says which projects went')
        con = sqlite3.connect(os.path.join(self.dir, 'notefix.db'))
        self.assertIsNone(con.execute("SELECT 1 FROM accounts WHERE email = 'leaving@example.com'").fetchone())
        self.assertIsNone(con.execute("SELECT 1 FROM projects WHERE name = 'Goes too'").fetchone())
        con.close()
        code, _, loc = b.get('/app')
        self.assertTrue(loc.endswith('/app/signin'))

    def test_the_old_boards_still_work_beside_it(self):
        req = urllib.request.Request(self.server.base + '/review', method='POST',
                                     data=b'{"notes":[{"id":"n1","updated":1,"text":"hi"}]}',
                                     headers={'Content-Type': 'application/json'})
        with urllib.request.urlopen(req) as r:
            self.assertEqual(r.status, 200)


class Legal(unittest.TestCase):
    """Signing in says it is agreeing, where the server has terms to point at."""

    def test_the_sign_in_links_the_terms_and_privacy_policy(self):
        folder = tempfile.mkdtemp(prefix='notefix-legal-')
        server = Server(folder, NOTEFIX_LEGAL_URL='https://notefix.app')
        try:
            code, body, _ = Browser(server).get('/app/signin')
            self.assertIn('By continuing, you agree to the', body)
            self.assertIn('href="https://notefix.app/terms.html"', body)
            self.assertIn('href="https://notefix.app/privacy.html"', body)
            b = Browser(server)
            b.sign_in('legal@example.com', 'Lee')
            self.assertIn('https://notefix.app/imprint.html', b.get('/app/account')[1])
        finally:
            server.stop()
            shutil.rmtree(folder, ignore_errors=True)

    def test_a_server_without_terms_shows_no_line(self):
        folder = tempfile.mkdtemp(prefix='notefix-legal-')
        server = Server(folder)
        try:
            self.assertNotIn('you agree to', Browser(server).get('/app/signin')[1])
        finally:
            server.stop()
            shutil.rmtree(folder, ignore_errors=True)


class WhoMayJoin(unittest.TestCase):
    """A server somebody downloads is theirs, not a public sign-up form: the
    first person in (or NOTEFIX_ADMINS), then only people somebody invited."""

    def server(self, **env):
        folder = tempfile.mkdtemp(prefix='notefix-join-')
        self.addCleanup(shutil.rmtree, folder, True)
        srv = Server(folder, **env)
        self.addCleanup(srv.stop)
        return srv

    def ask(self, srv, address):
        before = len(srv.mails())
        code, body, loc = Browser(srv).post('/app/signin', {'email': address})
        time.sleep(0.1)
        return code, body, len(srv.mails()) > before

    def test_the_first_person_in_owns_it_and_strangers_after_are_turned_away_without_mail(self):
        srv = self.server(NOTEFIX_SIGNUP='invite')
        Browser(srv).sign_in('owner@example.com', 'Owner')
        code, body, mailed = self.ask(srv, 'stranger@example.com')
        self.assertEqual(code, 400)
        self.assertIn('for invited people', body)
        self.assertFalse(mailed, 'a refused address must cost the mail server nothing')
        # The owner can still come back.
        Browser(srv).sign_in('owner@example.com')

    def test_an_invited_person_may_sign_in_the_ordinary_way(self):
        srv = self.server(NOTEFIX_SIGNUP='invite')
        owner = Browser(srv)
        owner.sign_in('owner@example.com', 'Owner')
        slug = owner.new_project('Site')
        owner.get('/app/p/%s/people' % slug)
        _, body, _ = owner.post('/app/p/%s/people' % slug, {'invite': 'asked@example.com'})
        self.assertIn('Invitation sent', body)
        Browser(srv).sign_in('asked@example.com', 'Asked')

    def test_with_admins_named_nobody_else_gets_the_first_seat(self):
        srv = self.server(NOTEFIX_SIGNUP='invite', NOTEFIX_ADMINS='boss@example.com')
        code, body, mailed = self.ask(srv, 'early.bird@example.com')
        self.assertIn('for invited people', body)
        self.assertFalse(mailed)
        Browser(srv).sign_in('boss@example.com', 'Boss')

    def test_a_list_of_domains_lets_those_addresses_in(self):
        srv = self.server(NOTEFIX_SIGNUP='acme.com, @acme.ch', NOTEFIX_ADMINS='boss@example.com')
        Browser(srv).sign_in('ann@acme.com', 'Ann')
        Browser(srv).sign_in('ben@acme.ch', 'Ben')
        _, body, mailed = self.ask(srv, 'eve@acme.com.evil.io')
        self.assertIn('for invited people', body)
        self.assertFalse(mailed)

    def test_open_lets_anybody_in(self):
        srv = self.server(NOTEFIX_SIGNUP='open')
        Browser(srv).sign_in('one@example.com', 'One')
        Browser(srv).sign_in('two@example.com', 'Two')

    def test_without_the_setting_every_server_is_invite_only_notefix_app_too(self):
        folder = tempfile.mkdtemp(prefix='notefix-join-')
        self.addCleanup(shutil.rmtree, folder, True)
        env = {k: v for k, v in os.environ.items() if k != 'NOTEFIX_SIGNUP'}
        for url, want in (('https://notes.acme.com', 'invited people only'),
                          ('https://notefix.app', 'invited people only'),
                          ('https://staging.notefix.app', 'invited people only')):
            out = subprocess.run([sys.executable, '-c', 'import accounts; print(accounts.describe_signup())'],
                                 cwd=STORE, env=dict(env, NOTEFIX_PUBLIC_URL=url),
                                 capture_output=True, text=True, timeout=10)
            self.assertIn(want, out.stdout, (url, out.stdout, out.stderr))

    def test_a_setting_that_is_neither_is_refused_at_start(self):
        out = subprocess.run([sys.executable, '-c', 'import accounts'], cwd=STORE,
                             env=dict(os.environ, NOTEFIX_SIGNUP='yes please'),
                             capture_output=True, text=True, timeout=10)
        self.assertNotEqual(out.returncode, 0)
        self.assertIn('NOTEFIX_SIGNUP', out.stderr)


class TrustedProxy(unittest.TestCase):
    """X-Forwarded-For is believed only from a proxy the operator named."""

    def run_with(self, setting, peer, fwd):
        code = ('import accounts\n'
                'class H:\n'
                '    client_address = (%r, 1)\n'
                '    headers = {"X-Forwarded-For": %r}\n'
                'print(accounts.client_ip(H))\n' % (peer, fwd))
        out = subprocess.run([sys.executable, '-c', code], cwd=STORE,
                             env=dict(os.environ, NOTEFIX_TRUST_PROXY=setting),
                             capture_output=True, text=True, timeout=10)
        return out.stdout.strip().splitlines()[-1]

    def test_believed_from_this_machine_and_private_networks(self):
        self.assertEqual(self.run_with('1', '127.0.0.1', '203.0.113.9'), '203.0.113.9')
        self.assertEqual(self.run_with('1', '172.18.0.4', '203.0.113.9'), '203.0.113.9')

    def test_ignored_from_the_internet_even_when_trusted(self):
        self.assertEqual(self.run_with('1', '8.8.4.4', '203.0.113.9'), '8.8.4.4')

    def test_a_list_names_exactly_which_proxies(self):
        self.assertEqual(self.run_with('10.1.2.3', '10.1.2.3', '203.0.113.9'), '203.0.113.9')
        self.assertEqual(self.run_with('10.1.2.3', '10.1.2.4', '203.0.113.9'), '10.1.2.4')

    def test_not_set_means_never(self):
        self.assertEqual(self.run_with('', '127.0.0.1', '203.0.113.9'), '127.0.0.1')


class Team(unittest.TestCase):
    """Inviting people to a project, and what being a member means."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix='notefix-team-')
        cls.server = Server(cls.dir)

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def project(self, owner_email, name):
        b = Browser(self.server)
        b.sign_in(owner_email, owner_email.split('@')[0].title())
        b.get('/app/new')
        _, _, loc = b.post('/app/new', {'step': 'site', 'name': name, 'skip': '1'})
        return b, urllib.parse.urlsplit(loc).path

    def invite_link(self, address, before=0):
        for _ in range(100):
            got = [m for m in self.server.mails() if m['To'] == address]
            if len(got) > before:
                text = got[-1].get_payload()[0].get_payload(decode=True).decode()
                return got[-1], re.search(r'(http://\S+/app/invite\?t=\S+)', text).group(1)
            time.sleep(0.03)
        raise AssertionError('no invitation to ' + address)

    def test_an_invitation_never_signs_into_an_account_that_already_exists(self):
        """A forwarded invitation is not a key to somebody's whole account."""
        owner, here = self.project('pia@team.test', 'Team forwarded')
        Browser(self.server).sign_in('has.one@team.test', 'Has One')
        owner.get(here + '/people')
        owner.post(here + '/people', {'invite': 'has.one@team.test'})
        _, link = self.invite_link('has.one@team.test')
        tok = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query)['t'][0]

        stranger = Browser(self.server)
        code, body, _ = stranger.get(link)
        self.assertIn('already', body)
        self.assertIn('Sign in', body)
        code, body, loc = stranger.post('/app/invite', {'t': tok})
        self.assertEqual(code, 200)
        self.assertIn('already', body)
        code, _, loc = stranger.get('/app')
        self.assertEqual(code, 303, 'still signed out')
        self.assertTrue(loc.endswith('/app/signin'))

        # The owner of the address signs in the ordinary way and is in.
        them = Browser(self.server)
        them.sign_in('has.one@team.test')
        code, body, _ = them.get(here)
        self.assertEqual(code, 200)
        self.assertIn('Team forwarded', body)

    def test_an_invited_person_without_an_account_joins_from_the_link(self):
        owner, here = self.project('olga@team.test', 'Team one')
        code, body, _ = owner.get(here)
        self.assertIn('Invite your team', body)
        self.assertIn('0 of 4', body)
        owner.get(here + '/people')
        code, body, _ = owner.post(here + '/people', {'invite': 'New.Hire@Team.test'})
        self.assertIn('Invitation sent to new.hire@team.test', body)
        mail, link = self.invite_link('new.hire@team.test')
        self.assertIn('Olga invited you to Team one', mail['Subject'])
        code, body, _ = owner.get(here)
        self.assertIn('1 of 4', body, 'an invitation sent ticks the step')

        guest = Browser(self.server)
        code, body, _ = guest.get(link)
        self.assertIn('Join Team one', body)
        self.assertIn('new.hire@team.test', body)
        code, body, _ = guest.get(link)
        self.assertEqual(code, 200, 'opening it twice spends nothing')
        tok = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query)['t'][0]
        code, _, loc = guest.post('/app/invite', {'t': tok})
        self.assertIn('/app/welcome?next=', loc, 'a new account is asked its name first')
        guest.get(loc)
        code, _, loc = guest.post('/app/welcome', {'name': 'Nina', 'next': here})
        self.assertTrue(loc.endswith(here), loc)
        code, body, _ = guest.get(here)
        self.assertEqual(code, 200)
        self.assertIn('Team one', body)
        self.assertIn('Boards', body, 'a member lands on the notes, not the setup')
        code, _, loc = guest.get(here + '/people')
        self.assertEqual(code, 303, 'people are the owner\'s to change')
        code, _, _ = guest.post(here + '/people', {'invite': 'x@team.test'})
        self.assertEqual(code, 403)
        code, _, loc = guest.post('/app/invite', {'t': tok})
        self.assertEqual(code, 303, 'a used invitation does not join twice; it just goes there')
        self.assertIn(here, loc)

    def test_someone_signed_in_joins_with_the_account_they_have(self):
        owner, here = self.project('omar@team.test', 'Team two')
        owner.get(here + '/people')
        owner.post(here + '/people', {'invite': 'work@team.test'})
        _, link = self.invite_link('work@team.test')
        me = Browser(self.server)
        me.sign_in('personal@elsewhere.test', 'Pat')
        code, body, _ = me.get(link)
        self.assertIn('sent to <strong>work@team.test</strong>', body)
        self.assertIn('Join as Pat', body)
        tok = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query)['t'][0]
        code, _, loc = me.post('/app/invite', {'t': tok})
        self.assertTrue(loc.endswith(here))
        code, body, _ = me.get('/app/account')
        self.assertIn('personal@elsewhere.test', body, 'still the same account')
        code, body, _ = owner.get(here + '/people')
        self.assertIn('personal@elsewhere.test', body)
        self.assertNotIn('Invited', body.split('In this project')[1].split('People who')[0])

    def test_an_owner_cancels_removes_and_cannot_leave_alone(self):
        owner, here = self.project('ola@team.test', 'Team three')
        owner.get(here + '/people')
        owner.post(here + '/people', {'invite': 'maybe@team.test'})
        _, link = self.invite_link('maybe@team.test')
        owner.get(here + '/people')
        owner.post(here + '/people', {'cancel': 'maybe@team.test'})
        code, body, _ = Browser(self.server).get(link)
        self.assertEqual(code, 404, 'a cancelled invitation does not work')

        owner.get(here + '/people')
        owner.post(here + '/people', {'invite': 'member@team.test'})
        _, link = self.invite_link('member@team.test')
        m = Browser(self.server)
        tok = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query)['t'][0]
        m.post('/app/invite', {'t': tok})
        code, body, _ = owner.get(here + '/people')
        member_id = re.search(r'name="remove" value="(\d+)"', body).group(1)
        owner.post(here + '/people', {'remove': member_id})
        code, _, _ = m.get(here)
        self.assertEqual(code, 404, 'removed, the project is gone from them')

        owner.get(here + '/people')
        code, body, _ = owner.post(here + '/people', {'leave': '1'})
        self.assertEqual(code, 409)
        self.assertIn('needs an owner', body)

    def joined(self, owner, here, address):
        """Somebody invited, who took it up: their browser."""
        owner.get(here + '/people')
        owner.post(here + '/people', {'invite': address})
        _, link = self.invite_link(address)
        m = Browser(self.server)
        m.post('/app/invite', {'t': urllib.parse.parse_qs(urllib.parse.urlsplit(link).query)['t'][0]})
        return m

    def test_an_owner_hands_the_project_over(self):
        owner, here = self.project('hanna@team.test', 'Handed on')
        m = self.joined(owner, here, 'next@team.test')
        _, body, _ = owner.get(here + '/people')
        to = re.search(r'name="owner" value="(\d+)"', body).group(1)

        code, _, _ = m.post(here + '/people', {'owner': to, 'confirm': '1'})
        self.assertEqual(code, 403, 'a member cannot take it')
        owner.get(here + '/people')
        code, body, _ = owner.post(here + '/people', {'owner': to})
        self.assertIn('cannot take it back', body)
        self.assertEqual(owner.get(here + '/settings')[0], 200, 'asked first: nothing has changed')

        owner.get(here + '/people')
        owner.post(here + '/people', {'owner': '999999', 'confirm': '1'})
        self.assertEqual(owner.get(here + '/settings')[0], 200, 'nobody who is not in it')

        owner.get(here + '/people')
        code, body, _ = owner.post(here + '/people', {'owner': to, 'confirm': '1'})
        self.assertEqual(code, 200)
        self.assertIn('is now the owner', body)
        code, _, loc = owner.get(here + '/settings')
        self.assertNotIn('Delete this project', owner.get(here)[1])
        self.assertIn('You are a member of this project', owner.get(here)[1], 'and stays in it')
        self.assertIn('Delete this project', m.get(here + '/settings')[1])
        for _ in range(100):
            told = [x for x in self.server.mails() if x['To'] == 'next@team.test' and 'the owner of' in str(x['Subject'])]
            if told:
                break
            time.sleep(0.03)
        self.assertTrue(told, 'the new owner hears about it')
        owner.get(here)
        code, _, _ = owner.post(here + '/people', {'leave': '1'})
        self.assertEqual(code, 200, 'and the old one may now leave')

    def test_an_owner_deletes_one_project(self):
        owner, here = self.project('della@team.test', 'Short lived')
        _, other, = self.project('della@team.test', 'Stays here')
        m = self.joined(owner, here, 'guesty@team.test')
        path = os.path.join(self.dir, 'notefix.db')
        slug = here.rsplit('/', 1)[1]

        def rows():
            con = sqlite3.connect(path)
            con.execute('PRAGMA foreign_keys = ON')
            try:
                pid = con.execute('SELECT id FROM projects WHERE slug = ?', (slug,)).fetchone()
                pid = pid[0] if pid else rows.pid
                rows.pid = pid
                tables = [t for t, in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")]
                return {t: con.execute('SELECT COUNT(*) FROM %s WHERE project_id = ?' % t, (pid,)).fetchone()[0]
                        for t in tables
                        if 'project_id' in [x[1] for x in con.execute('PRAGMA table_info(%s)' % t)]}
            finally:
                con.close()
        self.assertGreater(rows()['members'], 0)
        m.get(here)
        self.assertEqual(m.post(here + '/settings', {'section': 'delete', 'confirm': 'Short lived'})[0], 403)

        owner.get(here + '/settings')
        code, body, _ = owner.post(here + '/settings', {'section': 'delete'})
        self.assertIn('Delete Short lived?', body)
        self.assertIn('1 other person', body)
        code, body, _ = owner.post(here + '/settings', {'section': 'delete', 'confirm': 'Stays here'})
        self.assertEqual(code, 400, 'the wrong name deletes nothing')
        self.assertEqual(owner.get(here)[0], 200)
        owner.get(here + '/settings')
        code, body, _ = owner.post(here + '/settings', {'section': 'delete', 'confirm': ' short  lived '})
        self.assertEqual(code, 200)
        self.assertIn('is deleted', body)
        self.assertEqual(owner.get(here)[0], 404)
        self.assertEqual(m.get(here)[0], 404)
        self.assertEqual(owner.get(other)[0], 200, 'and only that one')
        self.assertEqual({t: n for t, n in rows().items() if n}, {}, 'nothing of it is left')

        _, newer = self.project('della@team.test', 'Newer')
        con = sqlite3.connect(path)
        pid = con.execute('SELECT id FROM projects WHERE slug = ?', (newer.rsplit('/', 1)[1],)).fetchone()[0]
        con.close()
        self.assertGreater(pid, rows.pid, 'a deleted project\'s number is never used again')

    def test_an_owner_turns_pictures_off(self):
        owner, here = self.project('pictor@team.test', 'Private pages')
        _, body, _ = owner.get(here + '/settings')
        self.assertRegex(body, r'name="pictures" value="1" role="switch" checked', 'on until asked otherwise')
        code, body, _ = owner.post(here + '/settings', {'section': 'pictures'})
        self.assertIn('Off. Notes carry only', body)
        code, body, _ = owner.post(here + '/settings', {'section': 'pictures', 'pictures': '1'})
        self.assertNotIn('Off. Notes carry only', body)

    def test_an_old_invitation_has_expired(self):
        owner, here = self.project('oscar@team.test', 'Team four')
        owner.get(here + '/people')
        owner.post(here + '/people', {'invite': 'slow@team.test'})
        _, link = self.invite_link('slow@team.test')
        tok = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query)['t'][0]
        con = sqlite3.connect(os.path.join(self.dir, 'notefix.db'))
        con.execute('UPDATE invites SET created = created - ? WHERE hash = ?',
                    (accounts.INVITE_TTL_MS + 1000, accounts.digest(tok)))
        con.commit()
        con.close()
        code, body, _ = Browser(self.server).get(link)
        self.assertEqual(code, 404)
        self.assertIn('expired', body)


class OnTheSite(unittest.TestCase):
    """The tag on a customer's site: the project's notes, guests, and people
    who signed in through the window the site opens."""

    SITE = 'https://staging.acme.test'

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix='notefix-site-')
        cls.server = Server(cls.dir)
        cls.owner = Browser(cls.server)
        cls.owner.sign_in('owner@acme.test', 'Olive')
        cls.owner.new_project('Acme', cls.SITE, 'acme', guests=True)

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def api(self, method, path, body=None, origin=SITE, token=None, reviewer='guestBrowserId000001.guestSecretKey000001'):
        headers = {}
        if origin:
            headers['Origin'] = origin
        if token:
            headers['Authorization'] = 'Bearer ' + token
        if reviewer:
            # The browser's reviewer id and key, which the layer sends with every write.
            headers['X-Notefix-Reviewer'] = reviewer
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers['Content-Type'] = 'application/json'
        req = urllib.request.Request(self.server.base + path, data=data, method=method, headers=headers)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read() or b'{}'), dict(r.headers)
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b'{}'), dict(e.headers)

    def test_the_notes_can_be_read_from_the_dashboard(self):
        """The dashboard used to say how many notes there were. This reads
        them, and every one links to where it is pinned on the page."""
        # The test before this one removes the site; the link needs one.
        self.owner.get('/app/p/acme')
        self.owner.post('/app/p/acme/sites', {'site': self.SITE})
        code, got, _ = self.api('POST', '/api/p/acme/checkout', {'deleted': {}, 'notes': [
            {'id': 'n-read-1', 'updated': 1, 'text': 'The total wraps under the button',
             'by': 'Gus', 'screen': '/checkout', 'status': 'open'},
            {'id': 'n-read-2', 'updated': 2, 'text': 'Old one, already handled',
             'by': 'Gus', 'screen': '/checkout', 'status': 'done'}]})
        self.assertEqual(code, 200, got)
        code, body, _ = self.owner.get('/app/p/acme/notes')
        self.assertEqual(code, 200)
        self.assertIn('The total wraps under the button', body)
        self.assertIn('guest', body, 'a note with no account says so')
        self.assertNotIn('Old one, already handled', body, 'open notes by default')
        self.assertIn('/checkout?note=n-read-1', body, 'and it opens where it is pinned')
        self.assertRegex(body, r'href="https://[a-z.]*acme\.test/checkout\?note=n-read-1"',
                         'on one of the project\'s own addresses')

        code, body, _ = self.owner.get('/app/p/acme/notes?show=all')
        self.assertIn('Old one, already handled', body)
        code, body, _ = self.owner.get('/app/p/acme/notes?who=mine&show=all')
        self.assertNotIn('The total wraps under the button', body, "a guest's note is not mine")
        code, body, _ = self.owner.get('/app/p/acme/notes?board=nosuch&show=all')
        self.assertIn('The total wraps under the button', body, 'an unknown board is ignored')

    def test_the_owner_renames_a_project_and_changes_its_address(self):
        site = 'https://moving.acme.test'
        o = self.owner
        slug = o.new_project('Moving house', site)
        here = '/app/p/%s/settings' % slug
        code, body, _ = o.get(here)
        self.assertIn('Make a new random address', body)

        code, body, _ = o.post(here, {'name': 'Moving home'})
        self.assertIn('Saved.', body)
        self.assertIn('<h1>Moving home</h1>', body)
        self.assertEqual(self.api('GET', '/api/p/%s' % slug, origin=site)[1]['project'], 'Moving home',
                         'the site shows the new name; the address stays')

        # What an owner may not have, said plainly, and nothing changes.
        self.owner.new_project('Taken', None, 'taken-one')
        o.get(here)
        for typed, said in (('ab', 'at least 3'), ('api', 'kept for Notefix'), ('Taken One', 'taken-one is taken'),
                            (slug, 'already its address')):
            code, body, _ = o.post(here, {'slug': typed})
            self.assertEqual(code, 400, typed)
            self.assertIn(said, body)

        # Typed forgivingly, and asked about before anything happens.
        code, body, _ = o.post(here, {'slug': ' Moving Staging '})
        self.assertEqual(code, 200)
        self.assertIn('Change the address to <code>moving-staging</code>?', body)
        self.assertIn('data-project="moving-staging"', body, 'with the new tag')
        self.assertIn('moving.acme.test', body, 'naming the sites where the old tag stops')
        self.assertIn('moving-staging is easy to guess', body, 'words only: said, and left to the owner')
        self.assertEqual(self.api('GET', '/api/p/%s' % slug, origin=site)[0], 200, 'not changed yet')

        code, _, loc = o.post(here, {'slug': 'moving-staging', 'confirm': '1'})
        self.assertTrue(loc.endswith('/app/p/moving-staging/settings?changed=1'), loc)
        code, body, _ = o.get(loc)
        self.assertIn('The address is now <code>moving-staging</code>', body)
        self.assertIn('Earlier: <code>%s</code>' % slug, body)

        # The old tag stops; the new one works, and names the old address so a
        # browser can carry its sign-in and guest key across.
        self.assertEqual(self.api('GET', '/api/p/%s' % slug, origin=site)[0], 403)
        code, got, _ = self.api('GET', '/api/p/moving-staging', origin=site)
        self.assertEqual(code, 200)
        self.assertEqual(got['was'], [slug])

        # Old dashboard links find it, for members only.
        code, _, loc = o.get('/app/p/%s/people?x=1' % slug)
        self.assertEqual(code, 303)
        self.assertTrue(loc.endswith('/app/p/moving-staging/people?x=1'), loc)
        stranger = Browser(self.server)
        stranger.sign_in('nosy@example.com', 'Nosy')
        self.assertEqual(stranger.get('/app/p/%s' % slug)[0], 404)

        # Nobody else can take the old address, and the owner can go back to it.
        stranger.new_project('Mine now')
        mine = [p for p in re.findall(r'/app/p/([a-z0-9-]+)', stranger.get('/app')[1]) if p.startswith('mine-now')][0]
        stranger.get('/app/p/%s/settings' % mine)
        code, body, _ = stranger.post('/app/p/%s/settings' % mine, {'slug': slug, 'confirm': '1'})
        self.assertIn('is taken', body)
        o.get('/app/p/moving-staging/settings')
        code, _, loc = o.post('/app/p/moving-staging/settings', {'slug': slug, 'confirm': '1'})
        self.assertEqual(code, 303)
        self.assertEqual(self.api('GET', '/api/p/%s' % slug, origin=site)[1]['was'], ['moving-staging'])

        # A new random one, from the name.
        o.get('/app/p/%s/settings' % slug)
        code, body, _ = o.post('/app/p/%s/settings' % slug, {'random': '1'})
        self.assertRegex(body, r'Change the address to <code>moving-home-[a-z2-9]{6}</code>\?')
        self.assertNotIn('easy to guess', body)

        # A member has no business on the settings, and cannot change them.
        member = Browser(self.server)
        member.sign_in('member@acme.test', 'Mem')
        con = sqlite3.connect(os.path.join(self.dir, 'notefix.db'))
        con.execute("INSERT INTO members (project_id, account_id, role, added) SELECT p.id, a.id, 'member', 0 "
                    "FROM projects p, accounts a WHERE p.slug = ? AND a.email = 'member@acme.test'", (slug,))
        con.commit()
        con.close()
        code, _, loc = member.get('/app/p/%s/settings' % slug)
        self.assertEqual(code, 303)
        self.assertTrue(loc.endswith('/app/p/%s' % slug), loc)
        code, _, _ = member.post('/app/p/%s/settings' % slug, {'slug': 'grabbed', 'confirm': '1'})
        self.assertEqual(code, 403)

    def site_token(self, address, name):
        """Sign in through the window a site opens, as far as the token it hands over."""
        b = Browser(self.server)
        here = '/app/connect?' + urllib.parse.urlencode({'project': 'acme', 'origin': self.SITE})
        code, body, _ = b.get(here)
        self.assertIn('Sign in with Notefix', body)
        before = len([m for m in self.server.mails() if m['To'] == address])
        code, _, loc = b.post('/app/connect', {'project': 'acme', 'origin': self.SITE, 'step': 'email',
                                               'email': address})
        self.assertEqual(code, 303, 'a redirect, so the waiting page can reload without sending again')
        code, body, _ = b.get(loc)
        self.assertIn('Check your email', body)
        link = self.server.link_for(address, before)
        tok = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query)['t'][0]
        code, body, _ = b.post('/app/link', {'t': tok})
        self.assertIn('Go back to the window', body)
        code, body, _ = b.get('/app/connect/status')
        self.assertIn('true', body)
        code, body, _ = b.get(here)
        if 'What should we call you' in body:
            b.post('/app/connect', {'project': 'acme', 'origin': self.SITE, 'step': 'name', 'name': name})
            code, body, _ = b.get(here)
        self.assertIn('Continue as', body)
        code, body, _ = b.post('/app/connect', {'project': 'acme', 'origin': self.SITE, 'step': 'allow'})
        m = re.search(r'id="handoff" data-origin="([^"]+)" data-project="acme" data-token="([^"]+)"', body)
        self.assertIsNotNone(m, body)
        self.assertEqual(m.group(1), self.SITE, 'handed only to the site that asked')
        return m.group(2), b

    def test_the_tag_and_the_layer_are_served(self):
        for name in ('notefix-embed.js', 'notefix-embed.css', 'notefix.js', 'notefix.css'):
            with urllib.request.urlopen(self.server.base + '/v1/' + name) as r:
                self.assertEqual(r.status, 200)
                self.assertEqual(r.headers.get('Access-Control-Allow-Origin'), '*',
                                 'the layer reads its stylesheet back for the picture on a note')
        try:
            urllib.request.urlopen(self.server.base + '/v1/server.py')
            self.fail('only the four files')
        except urllib.error.HTTPError as e:
            self.assertEqual(e.code, 404)

    def test_only_the_projects_own_sites_get_an_answer(self):
        code, d, headers = self.api('GET', '/api/p/acme')
        self.assertEqual(code, 200)
        self.assertEqual(d['project'], 'Acme')
        self.assertIsNone(d['you'])
        self.assertEqual(headers.get('Access-Control-Allow-Origin'), self.SITE)
        for origin in ('https://evil.test', None):
            code, d, _ = self.api('GET', '/api/p/acme/home', origin=origin)
            self.assertEqual(code, 403)
            code, d, _ = self.api('POST', '/api/p/acme/home', {'notes': [{'id': 'x1', 'updated': 1}]},
                                  origin=origin)
            self.assertEqual(code, 403)
        code, d, _ = self.api('GET', '/api/p/no-such/home')
        self.assertEqual(code, 403, 'the same answer as a site that is not allowed')
        code, _, headers = self.api('OPTIONS', '/api/p/acme/home')
        self.assertIn('Authorization', headers.get('Access-Control-Allow-Headers', ''))

    def test_a_guest_leaves_a_note_and_the_board_appears(self):
        code, d, _ = self.api('GET', '/api/p/acme/pricing')
        self.assertEqual((code, d['notes']), (200, []))
        code, _, _ = self.owner.get('/app/p/acme')
        con = sqlite3.connect(os.path.join(self.dir, 'notefix.db'))
        self.assertIsNone(con.execute("SELECT 1 FROM boards WHERE name = 'pricing'").fetchone(),
                          'reading a page makes no board')
        con.close()
        note = {'id': 'g1', 'updated': int(time.time() * 1000), 'text': 'Price is cut off', 'by': 'Gus',
                'account': {'id': 1, 'name': 'Olive'}}
        code, d, _ = self.api('POST', '/api/p/acme/pricing', {'notes': [note], 'deleted': {}})
        self.assertEqual(code, 200)
        self.assertEqual(d['notes'][0]['by'], 'Gus')
        self.assertNotIn('account', d['notes'][0], 'a guest cannot say a note is from an account')
        code, body, _ = self.owner.get('/app/p/acme')
        self.assertIn('pricing', body)
        self.assertIn('A note has arrived', body)

    def test_signed_in_notes_carry_the_account_and_nobody_else_can_change_it(self):
        tok, _ = self.site_token('mia@acme.test', 'Mia')
        code, d, _ = self.api('GET', '/api/p/acme', token=tok)
        self.assertEqual(d['you']['name'], 'Mia')
        mia_id = d['you']['id']
        now = int(time.time() * 1000)
        code, d, _ = self.api('POST', '/api/p/acme/about',
                              {'notes': [{'id': 'm1', 'updated': now, 'text': 'Hi', 'by': 'Mia',
                                          'account': {'id': mia_id}}]}, token=tok)
        self.assertEqual(d['notes'][0]['account'], {'id': mia_id, 'name': 'Mia'})

        # Somebody else's token, or none, cannot take the note over or strip it,
        # and a guest cannot change somebody else's note (guests_test.py).
        code, d, _ = self.api('POST', '/api/p/acme/about',
                              {'notes': [{'id': 'm1', 'updated': now + 5, 'text': 'Hi, edited', 'by': 'Eve',
                                          'status': 'done'}]}, reviewer='eveBrowserId00000001.eveSecretKey00000001')
        self.assertEqual(d['notes'][0]['account'], {'id': mia_id, 'name': 'Mia'})
        self.assertEqual((d['notes'][0]['text'], d['notes'][0].get('status')), ('Hi', None))

        # Another account cannot claim a note as its own either.
        code, d, _ = self.api('POST', '/api/p/acme/about',
                              {'notes': [{'id': 'm2', 'updated': now, 'text': 'x', 'account': {'id': mia_id}}]})
        self.assertNotIn('account', [n for n in d['notes'] if n['id'] == 'm2'][0])

    def test_a_token_is_for_one_site_and_ends_with_sign_out(self):
        tok, b = self.site_token('sam@acme.test', 'Sam')
        code, d, _ = self.api('GET', '/api/p/acme', token=tok)
        self.assertEqual(d['you']['name'], 'Sam')
        # The same project on another of its sites: not signed in there.
        self.owner.get('/app/p/acme')
        self.owner.post('/app/p/acme/sites', {'site': 'https://www.acme.test'})
        code, d, _ = self.api('GET', '/api/p/acme', origin='https://www.acme.test', token=tok)
        self.assertIsNone(d['you'])
        # Sign out on the page.
        self.api('POST', '/api/p/acme/signout', {}, token=tok)
        code, d, _ = self.api('GET', '/api/p/acme', token=tok)
        self.assertIsNone(d['you'])

    def test_signing_out_everywhere_and_removing_a_site_end_site_sign_ins(self):
        tok, b = self.site_token('lee@acme.test', 'Lee')
        code, body, _ = b.get('/app/account')
        self.assertIn('staging.acme.test', body)
        b.post('/app/account', {'action': 'elsewhere'})
        code, d, _ = self.api('GET', '/api/p/acme', token=tok)
        self.assertIsNone(d['you'])

        tok, b = self.site_token('lee@acme.test', 'Lee')
        self.owner.get('/app/p/acme')
        self.owner.post('/app/p/acme/sites', {'site': 'https://temp.acme.test'})
        self.owner.get('/app/p/acme')
        self.owner.post('/app/p/acme/sites', {'remove': self.SITE})
        try:
            code, d, _ = self.api('GET', '/api/p/acme', token=tok)
            self.assertEqual(code, 403)
        finally:
            self.owner.get('/app/p/acme')
            self.owner.post('/app/p/acme/sites', {'site': self.SITE})
        code, d, _ = self.api('GET', '/api/p/acme', token=tok)
        self.assertIsNone(d['you'], 'added back, the old sign-in does not come back with it')

    def test_the_sign_in_window_only_opens_for_a_projects_site(self):
        b = Browser(self.server)
        code, body, _ = b.get('/app/connect?' + urllib.parse.urlencode(
            {'project': 'acme', 'origin': 'https://evil.test'}))
        self.assertEqual(code, 403)
        code, body, _ = b.post('/app/connect', {'project': 'acme', 'origin': 'https://evil.test',
                                                'step': 'email', 'email': 'x@acme.test'})
        self.assertEqual(code, 403)

    def test_a_refused_post_does_not_break_the_next_request_on_the_connection(self):
        import http.client
        conn = http.client.HTTPConnection('127.0.0.1', self.server.port)
        body = json.dumps({'email': 'x@acme.test', 'id': 'r' * 20})
        conn.request('POST', '/api/p/acme/home/nothing-here', body,
                     {'Origin': self.SITE, 'Content-Type': 'application/json'})
        r = conn.getresponse()
        r.read()
        self.assertEqual(r.status, 404)
        conn.request('GET', '/api/p/acme', headers={'Origin': self.SITE})
        r = conn.getresponse()
        self.assertEqual(r.status, 200)
        self.assertEqual(json.loads(r.read())['project'], 'Acme')
        conn.close()


class PublicAddress(unittest.TestCase):
    def test_links_are_never_built_from_a_host_the_request_claims(self):
        folder = tempfile.mkdtemp(prefix='notefix-accounts-')
        s = Server(folder)
        try:
            # Origin is sent, and matches the Host being claimed, because that is
            # the harder case: a POST with no Origin at all is now refused before
            # it gets this far (every browser sends one, so only something that
            # is not a browser omits it), and refusing it would prove nothing
            # about what this test is for -- which is that a claimed Host is
            # never used to BUILD a link, however convincingly it is claimed.
            req = urllib.request.Request(
                s.base + '/app/signin', method='POST', data=b'email=victim%40example.com',
                headers={'Host': 'evil.example', 'Origin': 'http://evil.example',
                         'Content-Type': 'application/x-www-form-urlencoded'})
            try:
                urllib.request.urlopen(req)
                code = 200
            except urllib.error.HTTPError as e:
                code = e.code
            self.assertEqual(code, 503)
            time.sleep(0.2)
            self.assertEqual(s.mails(), [])
        finally:
            s.stop()
            shutil.rmtree(folder, ignore_errors=True)

    def test_with_a_public_address_set_links_use_it(self):
        folder = tempfile.mkdtemp(prefix='notefix-accounts-')
        s = Server(folder, NOTEFIX_PUBLIC_URL='https://notes.acme.test/notefix')
        try:
            b = Browser(s)
            code, _, loc = b.post('/app/signin', {'email': 'a@example.com'},
                                  origin='https://notes.acme.test')
            self.assertEqual(code, 303)
            self.assertTrue(loc.startswith('https://notes.acme.test/notefix/app/signin/sent'))
            for _ in range(100):
                if s.mails():
                    break
                time.sleep(0.03)
            text = s.mails()[0].get_payload()[0].get_payload(decode=True).decode()
            self.assertIn('https://notes.acme.test/notefix/app/link?t=', text)
        finally:
            s.stop()
            shutil.rmtree(folder, ignore_errors=True)


class Pieces(unittest.TestCase):
    def test_sites(self):
        self.assertEqual(accounts.clean_site('staging.acme.com'), ('https://staging.acme.com', None))
        self.assertEqual(accounts.clean_site('https://Acme.com:8443/x'), ('https://acme.com:8443', None))
        self.assertEqual(accounts.clean_site('localhost:3000')[0], 'http://localhost:3000')
        self.assertIsNotNone(accounts.clean_site('http://acme.com')[1])
        self.assertIsNotNone(accounts.clean_site('not a site')[1])
        self.assertIsNotNone(accounts.clean_site('javascript:alert(1)')[1])

    def test_preview_is_a_picture_or_nothing(self):
        """The one field on a project that carries bytes rather than words."""
        import dashboard
        jpeg = 'data:image/jpeg;base64,/9j/4AAQSkZJRg=='
        self.assertEqual(dashboard.clean_preview(jpeg), (jpeg, ''))
        self.assertEqual(dashboard.clean_preview('data:image/png;base64,iVBORw0KGgo='),
                         ('data:image/png;base64,iVBORw0KGgo=', ''))

        # SVG CARRIES SCRIPT. An <img> will not run it, but this string is
        # stored and could later be put somewhere that would, so it never
        # becomes a stored value in the first place.
        # Every refusal SAYS SO. Answering '' for all of them is what made a
        # photo over the cap look like a button that did nothing.
        for bad in ('data:image/svg+xml;base64,PHN2ZyBvbmxvYWQ9ImFsZXJ0KDEpIi8+',
                    'javascript:alert(1)',
                    'https://example.com/x.png',
                    'data:text/html;base64,PHNjcmlwdD4=',
                    'data:image/jpeg;base64,not base64!'):
            data, problem = dashboard.clean_preview(bad)
            self.assertEqual(data, '')
            self.assertTrue(problem, bad)

        data, problem = dashboard.clean_preview(
            'data:image/jpeg;base64,' + 'A' * (dashboard.PREVIEW_MAX + 1))
        self.assertEqual(data, '')
        self.assertIn('too big', problem)

        # Nothing at all is "take it off", which is not a refusal.
        self.assertEqual(dashboard.clean_preview(''), ('', ''))
        self.assertEqual(dashboard.clean_preview(None), ('', ''))

    def test_slugs(self):
        self.assertEqual(accounts.slug_for('Acme Website'), 'acme-website')
        self.assertEqual(accounts.slug_for('Zürich Café'), 'zurich-cafe')
        self.assertEqual(accounts.slug_for('!!'), 'project')


if __name__ == '__main__':
    unittest.main(verbosity=1)
