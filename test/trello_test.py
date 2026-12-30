#!/usr/bin/env python3
"""
The Trello adapter, against a Trello that lives in a dict.

    python3 test/trello_test.py

The runner's half (claiming, filing once, closing and reopening) is in
connector_test.py and is the same for every tracker. This is the half that is
only Trello's: finding the board and its lists by the names people gave them,
what "done" means on a board with no status, and a card description Trello's
Markdown can render.
"""

import base64
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'packages', 'connectors'))

from trackers import trello  # noqa: E402

LISTS = [{'id': 'L1', 'name': 'To-do'}, {'id': 'L2', 'name': 'Doing'}, {'id': 'L3', 'name': 'Done'}]


class FakeTrello:
    def __init__(self, lists=LISTS):
        self.lists = lists
        self.cards = {}
        self.calls = []

    def __call__(self, method, path, query=None, body=None, ctype=None):
        self.calls.append((method, path, query, body, ctype))
        if path == '/members/me/boards':
            return [{'id': 'B0', 'name': 'Canvas Swap'}, {'id': 'B1', 'name': 'Notefix sandbox'}]
        if path == '/boards/B1/lists':
            return self.lists
        if method == 'POST' and path == '/cards':
            cid = 'c%024d' % (len(self.cards) + 1)
            self.cards[cid] = dict(query, id=cid, idShort=len(self.cards) + 1,
                                   shortUrl='https://trello.com/c/x%d' % len(self.cards), closed=False)
            return self.cards[cid]
        if path == '/boards/B1/cards/all':
            return list(self.cards.values())
        if path.startswith('/cards/') and path.endswith('/attachments'):
            return {'id': 'a1'}
        if path.startswith('/cards/'):
            return self.cards[path.split('/')[2]]
        raise AssertionError('unexpected call %s %s' % (method, path))


def adapter(fake, **env):
    a = trello.Adapter()
    a._call = fake
    base = {'TRELLO_KEY': 'k', 'TRELLO_TOKEN': 't', 'TRELLO_BOARD': 'notefix sandbox'}
    with mock.patch.dict(os.environ, dict(base, **env), clear=False):
        for k in ('TRELLO_LIST', 'TRELLO_DONE_LISTS'):
            if k not in env:
                os.environ.pop(k, None)
        a.configure()
    return a


NOTE = {'id': 'nabc123', 'text': 'The chart needs a legend\nIt is unreadable', 'screen': 'index'}
CTX = {'title': 'The chart needs a legend', 'link': 'http://127.0.0.1:8820/desktop/?note=nabc123',
       'facts': [('Screen', 'Overview'), ('Element', '“Export” button')],
       'dev_facts': [('Selector', 'body > main > button')]}


class Trello(unittest.TestCase):
    def test_board_and_lists_are_found_by_the_names_people_gave_them(self):
        a = adapter(FakeTrello(), TRELLO_LIST='to do')
        self.assertEqual((a.board, a.list, a.done), ('B1', 'L1', {'L3'}))

    def test_new_cards_go_in_the_first_list_unless_told(self):
        self.assertEqual(adapter(FakeTrello()).list, 'L1')

    def test_a_board_with_no_done_list_is_refused_at_start(self):
        with self.assertRaises(SystemExit) as e:
            adapter(FakeTrello(lists=LISTS[:2]))
        self.assertIn("'To-do', 'Doing'", str(e.exception))

    def test_cards_may_not_start_life_done(self):
        with self.assertRaises(SystemExit):
            adapter(FakeTrello(), TRELLO_LIST='Done')

    def test_a_board_it_cannot_see_says_which_it_can(self):
        with self.assertRaises(SystemExit) as e:
            adapter(FakeTrello(), TRELLO_BOARD='Elsewhere')
        self.assertIn("'Canvas Swap'", str(e.exception))

    def test_the_card_is_readable_and_findable(self):
        fake = FakeTrello()
        a = adapter(fake)
        t = a.create(NOTE, CTX)
        card = fake.cards[t['ext']]
        self.assertEqual((card['idList'], card['name']), ('L1', 'The chart needs a legend'))
        self.assertNotIn('| --- |', card['desc'], 'Trello renders no tables')
        self.assertNotIn('<!--', card['desc'], 'and shows HTML comments as text')
        self.assertIn('- **Screen:** Overview', card['desc'])
        self.assertIn('[Open this note on the page](http://127.0.0.1:8820/desktop/?note=nabc123)',
                      card['desc'])
        self.assertTrue(card['desc'].endswith('notefix:nabc123'))
        self.assertEqual(t['ref'], 'Card #1')
        self.assertTrue(t['url'].startswith('https://trello.com/'))
        self.assertEqual(a.find('nabc123'), t)
        self.assertIsNone(a.find('nabc12'), 'a prefix of another id is not a match')

    def test_done_is_a_done_list_or_the_archive(self):
        fake = FakeTrello()
        a = adapter(fake, TRELLO_DONE_LISTS='Done, Shipped')
        ext = a.create(NOTE, CTX)['ext']
        self.assertEqual(a.status(ext), 'open')
        fake.cards[ext]['idList'] = 'L2'
        self.assertEqual(a.status(ext), 'open', 'Doing is not done')
        fake.cards[ext]['idList'] = 'L3'
        self.assertEqual(a.status(ext), 'closed')
        fake.cards[ext].update(idList='L1', closed=True)
        self.assertEqual(a.status(ext), 'closed', 'archived counts as done')

    def test_screenshots_are_uploaded_as_files(self):
        fake = FakeTrello()
        a = adapter(fake)
        t = a.create(NOTE, CTX)
        png = b'\x89PNG\r\n\x1a\nnot really'
        a.attach(t, ['data:image/png;base64,' + base64.b64encode(png).decode(), 'not a picture'])
        ups = [c for c in fake.calls if c[1].endswith('/attachments')]
        self.assertEqual(len(ups), 1)
        body, ctype = ups[0][3], ups[0][4]
        self.assertTrue(ctype.startswith('multipart/form-data; boundary='))
        self.assertIn(png, body)
        self.assertIn(b'filename="screenshot-1.png"', body)


if __name__ == '__main__':
    unittest.main(verbosity=2)
