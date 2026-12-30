#!/usr/bin/env python3
"""
Guests on a project: what they may change, turning them off, the email they
can give to hear back, and keeping their notes after signing up.

    python3 test/guests_test.py

Through the project API the tag uses, as a browser on the customer's site
would call it, and the dashboard's pages. Its own store, no mail server: every
email lands in the outbox.
"""

import email
import email.policy
import glob
import json
import os
import re
import shutil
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

SITE = 'https://staging.acme.test'
ALICE = ('aliceBrowserId0000001', 'aliceSecretKey00000001')
BOB = ('bobBrowserId000000001', 'bobSecretKey0000000001')


def now():
    return int(time.time() * 1000)


class Guests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix='notefix-guests-')
        cls.server = Server(cls.dir, NOTEFIX_WORK_EVERY='1', NOTEFIX_NOTIFY_SETTLE='1', NOTEFIX_EMAIL_BATCH='1')
        cls.owner = Browser(cls.server)
        cls.owner.sign_in('owner@acme.test', 'Olive')
        cls.owner.new_project('Acme', SITE, 'acme', guests=True)
        cls.owner_token = cls.site_token(cls.owner)

    @classmethod
    def tearDownClass(cls):
        cls.server.stop()
        shutil.rmtree(cls.dir, ignore_errors=True)

    @classmethod
    def site_token(cls, b):
        b.get('/app/connect?' + urllib.parse.urlencode({'project': 'acme', 'origin': SITE}))
        _, body, _ = b.post('/app/connect', {'project': 'acme', 'origin': SITE, 'step': 'allow'})
        return re.search(r'data-token="([^"]+)"', body).group(1)

    def api(self, method, path, body=None, token=None, guest=None):
        headers = {'Origin': SITE}
        if token:
            headers['Authorization'] = 'Bearer ' + token
        if guest:
            headers['X-Notefix-Reviewer'] = '%s.%s' % guest
        data = json.dumps(body).encode() if body is not None else None
        if data:
            headers['Content-Type'] = 'application/json'
        req = urllib.request.Request(self.server.base + '/api/p/acme' + path, data=data, method=method,
                                     headers=headers)
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read() or b'{}')

    def push(self, notes, board='home', deleted=None, **who):
        return self.api('POST', '/' + board, {'notes': notes, 'deleted': deleted or {}}, **who)

    def note(self, board, nid):
        _, d = self.api('GET', '/' + board, token=self.owner_token)
        return next((n for n in d.get('notes', []) if n['id'] == nid), None)

    def mails(self, to, subject):
        out = []
        for path in sorted(glob.glob(os.path.join(self.dir, 'outbox', '*.eml'))):
            with open(path, 'rb') as f:
                m = email.message_from_bytes(f.read(), policy=email.policy.default)
            if m['To'] == to and subject in str(m['Subject']):
                out.append((m, m.get_body(('plain',)).get_content()))
        return out

    def wait(self, what, seconds=15):
        end = time.time() + seconds
        while time.time() < end:
            got = what()
            if got:
                return got
            time.sleep(0.2)
        return None

    # -- what a guest may change ------------------------------------------------

    def test_1_a_guest_proves_which_browser_it_is(self):
        n = {'id': 'g-proof', 'updated': now(), 'text': 'no proof', 'by': 'Alice', 'byId': ALICE[0]}
        code, d = self.push([n])
        self.assertEqual(code, 403, 'a guest write without the reviewer key is refused')
        code, d = self.push([n], guest=ALICE)
        self.assertEqual(code, 200)
        code, d = self.push([dict(n, id='g-proof2', updated=now())], guest=(ALICE[0], 'someOtherKey00000000001'))
        self.assertEqual(code, 403, 'the first key for an id keeps it')
        code, d = self.push([dict(n, id='g-bob-as-alice', byId=ALICE[0], updated=now())], guest=BOB)
        self.assertEqual(code, 200)
        self.assertEqual(self.note('home', 'g-bob-as-alice')['byId'], BOB[0], 'a new note is signed by the browser that sent it')

    def test_2_a_guest_changes_only_their_own_notes(self):
        t = now()
        self.push([{'id': 'g-alice', 'updated': t, 'text': 'The logo is blurry', 'by': 'Alice', 'status': 'open',
                    'kind': 'decision', 'agreed': []}], guest=ALICE)
        code, d = self.push([{'id': 'g-alice', 'updated': t + 10, 'text': 'Bob was here', 'by': 'Alice',
                              'status': 'done', 'kind': 'decision',
                              'agreed': [{'by': 'Bob', 'id': BOB[0], 'at': t}, {'by': 'Fake', 'id': 'x' * 20, 'at': t}]}],
                            guest=BOB)
        self.assertEqual(code, 200)
        n = [x for x in d['notes'] if x['id'] == 'g-alice'][0]
        self.assertEqual((n['text'], n['status']), ('The logo is blurry', 'open'), 'not somebody else\'s words')
        self.assertEqual([a['id'] for a in n['agreed']], [BOB[0]], 'but their own agreement, and only theirs')
        self.assertGreater(n['updated'], t + 10, 'stamped newer, so Bob\'s browser takes it back')

        code, d = self.push([], deleted={'g-alice': t + 20}, guest=BOB)
        n = self.note('home', 'g-alice')
        self.assertIsNotNone(n, 'nor delete it')
        self.assertGreater(n['updated'], t + 20)

        code, d = self.push([dict(n, text='Blurry on retina only', updated=n['updated'] + 5)], guest=ALICE)
        self.assertEqual(self.note('home', 'g-alice')['text'], 'Blurry on retina only', 'Alice can')
        code, d = self.push([dict(n, status='done', updated=n['updated'] + 50)], token=self.owner_token)
        self.assertEqual(self.note('home', 'g-alice')['status'], 'done', 'and so can a member')
        self.push([], deleted={'g-alice': now() + 1000}, guest=ALICE)
        self.assertIsNone(self.note('home', 'g-alice'), 'Alice deletes her own')

    def test_3_issues_are_for_members_unless_the_owner_allows_guests(self):
        t = now()
        ask = {'ref': 'QUEUED', 'state': 'requested', 'at': t}
        _, d = self.push([{'id': 'g-issue', 'updated': t, 'text': 'x', 'by': 'Alice', 'issue': ask}], guest=ALICE)
        self.assertNotIn('issue', self.note('home', 'g-issue'))

        self.owner.get('/app/p/acme/people')
        code, body, _ = self.owner.post('/app/p/acme/people', {'guests_form': '1', 'guests': '1', 'guest_issues': '1'})
        self.assertIn('Saved', body)
        self.assertEqual(self.api('GET', '')[1]['guestIssues'], True)
        self.push([{'id': 'g-issue', 'updated': t + 5, 'text': 'x', 'by': 'Alice', 'issue': ask}], guest=ALICE)
        self.assertEqual(self.note('home', 'g-issue')['issue']['state'], 'requested', 'allowed, a guest can ask')
        n = self.note('home', 'g-issue')
        self.push([dict(n, updated=n['updated'] + 5, issue={'state': 'done', 'ref': '#9'})], guest=ALICE)
        self.assertEqual(self.note('home', 'g-issue')['issue']['state'], 'requested', 'but not say it was filed or done')
        self.owner.post('/app/p/acme/people', {'guests_form': '1', 'guests': '1'})

        self.assertEqual(self.api('GET', '')[1]['pictures'], True)
        self.owner.get('/app/p/acme/settings')
        self.owner.post('/app/p/acme/settings', {'section': 'pictures'})
        self.assertEqual(self.api('GET', '')[1]['pictures'], False, 'the tag hears it when the page opens')
        self.owner.post('/app/p/acme/settings', {'section': 'pictures', 'pictures': '1'})

    def test_4_members_only(self):
        member = Browser(self.server)
        member.sign_in('nosy@acme.test', 'Nosy')
        code, body, _ = member.get('/app/p/acme/people')
        self.assertEqual(code, 404)

        self.owner.get('/app/p/acme/people')
        self.owner.post('/app/p/acme/people', {'guests_form': '1'})
        code, info = self.api('GET', '')
        self.assertEqual((code, info['guests']), (200, False))
        code, d = self.api('GET', '/home')
        self.assertEqual((code, d.get('membersOnly')), (401, True), 'a guest sees nothing')
        code, d = self.push([{'id': 'g-off', 'updated': now(), 'text': 'x'}], guest=ALICE)
        self.assertEqual(code, 401, 'and writes nothing')
        stranger = self.site_token(member)
        self.assertEqual(self.api('GET', '/home', token=stranger)[0], 401, 'nor does an account that is not a member')
        self.assertEqual(self.api('GET', '/home', token=self.owner_token)[0], 200)
        self.owner.post('/app/p/acme/people', {'guests_form': '1', 'guests': '1'})
        self.assertEqual(self.api('GET', '/home')[0], 200)

    # -- hearing back ----------------------------------------------------------------

    def test_5_a_guest_gives_an_email_confirms_it_and_hears_about_their_note(self):
        t = now()
        self.push([{'id': 'g-mail', 'updated': t, 'text': 'Where is the pricing?', 'by': 'Alice',
                    'byId': ALICE[0], 'status': 'open', 'screen': '/'}], guest=ALICE)
        code, d = self.api('POST', '/home/signup/status', {'id': ALICE[0], 'key': ALICE[1]})
        self.assertEqual((d['enabled'], d['state']), (True, 'none'))
        code, d = self.api('POST', '/home/signup', {'id': ALICE[0], 'key': BOB[1], 'email': 'alice@client.test'})
        self.assertEqual(code, 403, 'only the browser that holds the key')
        code, d = self.api('POST', '/home/signup', {'id': ALICE[0], 'key': ALICE[1], 'email': 'alice@client.test'})
        self.assertEqual((code, d['state']), (200, 'pending'))
        self.api('POST', '/home/signup', {'id': ALICE[0], 'key': ALICE[1], 'email': 'alice@client.test'})
        got = self.wait(lambda: self.mails('alice@client.test', 'Confirm email about your notes on Acme'))
        self.assertEqual(len(got), 1, 'asked again straight away, one email')
        link = re.search(r'(http://\S+/app/guest\?t=\S+)', got[0][1]).group(1)

        b = Browser(self.server)
        code, body, _ = b.get(link)
        self.assertIn('Confirm', body)
        self.assertEqual(self.api('POST', '/home/signup/status', {'id': ALICE[0], 'key': ALICE[1]})[1]['state'],
                         'pending', 'opening the link changes nothing')
        tok = urllib.parse.parse_qs(urllib.parse.urlsplit(link).query)['t'][0]
        code, body, _ = b.post('/app/guest', {'t': tok, 'every': 'batch', 'about': 'mine'})
        self.assertIn('You are in', body)
        self.assertEqual(self.api('POST', '/home/signup/status', {'id': ALICE[0], 'key': ALICE[1]})[1]['state'],
                         'confirmed')
        time.sleep(2.5)

        n = self.note('home', 'g-mail')
        self.push([dict(n, status='done', updated=now())], token=self.owner_token)
        got = self.wait(lambda: [x for x in self.mails('alice@client.test', 'Notefix · Acme')
                                 if 'Where is the pricing?' in x[1]], 20)
        self.assertTrue(got, 'the guest hears that their note was finished')
        settings = re.search(r'(http://\S+/app/guest/email\?t=\S+)', got[0][1]).group(1)
        code, body, _ = b.get(settings)
        self.assertIn('Email about Acme', body)
        stok = urllib.parse.parse_qs(urllib.parse.urlsplit(settings).query)['t'][0]
        code, body, _ = b.post('/app/guest/email', {'t': stok, 'forget': '1'})
        self.assertIn('Your address is removed', body)
        self.assertEqual(self.api('POST', '/home/signup/status', {'id': ALICE[0], 'key': ALICE[1]})[1]['state'], 'none')
        code, body, _ = b.get(settings)
        self.assertEqual(code, 404, 'and the old links stop working')

    # -- keeping them ----------------------------------------------------------------

    def test_6_signing_up_keeps_the_notes_written_as_a_guest(self):
        carol = ('carolBrowserId0000001', 'carolSecretKey0000001')
        t = now()
        self.push([{'id': 'c-1', 'updated': t, 'text': 'one', 'by': 'Carol', 'byId': carol[0]}], guest=carol)
        self.push([{'id': 'c-2', 'updated': t, 'text': 'two', 'by': 'Carol', 'byId': carol[0]}],
                  board='pricing', guest=carol)

        b = Browser(self.server)
        b.sign_in('carol@client.test', 'Carol Diaz')
        tok = self.site_token(b)
        code, d = self.api('POST', '/home/claim', {'dry': True}, token=tok, guest=carol)
        self.assertEqual((d['count'], d['claimed']), (2, False))
        self.assertIsNone(self.note('home', 'c-1').get('account'), 'counting moves nothing')
        code, d = self.api('POST', '/home/claim', {}, token=tok, guest=(carol[0], 'wrongKey0000000000001'))
        self.assertEqual(d['count'], 0, 'another browser cannot take them')
        code, d = self.api('POST', '/home/claim', {'dry': True}, guest=carol)
        self.assertEqual(code, 401)

        code, d = self.api('POST', '/home/claim', {}, token=tok, guest=carol)
        self.assertEqual((d['count'], d['claimed']), (2, True))
        for board, nid in (('home', 'c-1'), ('pricing', 'c-2')):
            n = self.note(board, nid)
            self.assertEqual((n['by'], n['account']['name']), ('Carol Diaz', 'Carol Diaz'))
        self.assertEqual(self.api('POST', '/home/claim', {'dry': True}, token=tok, guest=carol)[1]['count'], 0)

        other = Browser(self.server)
        other.sign_in('mallory@client.test', 'Mallory')
        self.push([{'id': 'c-3', 'updated': now(), 'text': 'three', 'by': 'Carol', 'byId': carol[0]}], guest=carol)
        mtok = self.site_token(other)
        self.assertEqual(self.api('POST', '/home/claim', {}, token=mtok, guest=carol)[1]['count'], 0,
                         'once kept by one account, not by another')


if __name__ == '__main__':
    unittest.main(verbosity=1)
