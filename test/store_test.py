#!/usr/bin/env python3
"""
The store on its own: the merge, the database under it, and moving in from the
JSON files it used to keep.

    python3 test/store_test.py

The notifier and connector suites exercise the store's endpoints as their
callers. This is the part only the store owns: the sync rule a browser relies
on ("for each id, the newer wins; a tombstone beats anything not newer"), that
it holds with many writers at once, and that an installation from before the
database comes across whole.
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
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
STORE = os.path.join(ROOT, 'packages', 'store')
sys.path.insert(0, STORE)

import db  # noqa: E402


def spare_port():
    s = socket.socket()
    s.bind(('127.0.0.1', 0))
    port = s.getsockname()[1]
    s.close()
    return port


class Running:
    """A store in its own process, on a spare port, in a folder of its own."""

    def __init__(self, folder, boards='review'):
        self.dir = folder
        self.port = spare_port()
        self.api = 'http://127.0.0.1:%d' % self.port
        self.proc = subprocess.Popen(
            [sys.executable, os.path.join(STORE, 'server.py')],
            env=dict(os.environ, NOTES_DATA=folder, NOTES_PORT=str(self.port), NOTES_BOARDS=boards),
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        for _ in range(100):
            if self.proc.poll() is not None:
                raise RuntimeError('store exited: ' + self.proc.stdout.read())
            try:
                urllib.request.urlopen(self.api + '/health', timeout=1)
                return
            except OSError:
                time.sleep(0.05)
        raise RuntimeError('store did not start')

    def get(self, path):
        with urllib.request.urlopen(self.api + path) as r:
            return json.loads(r.read())

    def post(self, path, body):
        req = urllib.request.Request(self.api + path, data=json.dumps(body).encode(),
                                     method='POST', headers={'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def stop(self):
        self.proc.terminate()
        out = self.proc.communicate()[0]
        return out


# Stamps near now. A tombstone older than six months is pruned on the spot, so
# a test written with `updated: 100` would be testing 1970.
T = int(time.time() * 1000)


def note(nid, updated, **fields):
    return dict({'id': nid, 'updated': T + updated, 'text': nid, 'status': 'open'}, **fields)


class Merge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.mkdtemp(prefix='notefix-store-')
        cls.store = Running(cls.dir, boards='review,other')

    @classmethod
    def tearDownClass(cls):
        cls.store.stop()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def setUp(self):
        # Ids unique to the test, so one test's tombstones never bury another's.
        self.p = self._testMethodName[5:20] + '-'

    def push(self, notes=(), deleted=None, board='review'):
        code, body = self.store.post('/' + board, {'notes': list(notes), 'deleted': deleted or {}})
        self.assertEqual(code, 200)
        return body

    def mine(self, body):
        return [n for n in body['notes'] if n['id'].startswith(self.p)]

    def test_the_newer_copy_wins_and_the_older_changes_nothing(self):
        a = self.p + 'a'
        first = self.push([note(a, 100, text='first')])
        second = self.push([note(a, 200, text='second')])
        self.assertEqual([n['text'] for n in self.mine(second)], ['second'])
        self.assertEqual(second['rev'], first['rev'] + 1)
        stale = self.push([note(a, 150, text='stale')])
        self.assertEqual([n['text'] for n in self.mine(stale)], ['second'])
        self.assertEqual(stale['rev'], second['rev'], 'nothing moved, so the rev does not')

    def test_a_note_keeps_its_place_when_it_is_replaced(self):
        ids = [self.p + x for x in 'abc']
        self.push([note(i, 10) for i in ids])
        body = self.push([note(ids[0], 20, text='edited')])
        self.assertEqual([n['id'] for n in self.mine(body)], ids)

    def test_a_tombstone_buries_what_is_not_newer_and_keeps_out_a_stale_tab(self):
        a, b = self.p + 'a', self.p + 'b'
        self.push([note(a, 100), note(b, 100)])
        body = self.push(deleted={a: T + 100})
        self.assertEqual([n['id'] for n in self.mine(body)], [b])
        self.assertEqual(body['deleted'][a], T + 100)
        # A tab that never saw the delete pushes its whole copy back.
        body = self.push([note(a, 100), note(b, 100)])
        self.assertEqual([n['id'] for n in self.mine(body)], [b])
        # An edit made after the delete is a new decision, and stands.
        body = self.push([note(a, 101, text='brought back')])
        self.assertEqual(sorted(n['id'] for n in self.mine(body)), [a, b])

    def test_a_poll_with_the_current_rev_is_told_nothing_changed(self):
        rev = self.push([note(self.p + 'a', 1)])['rev']
        self.assertEqual(self.store.get('/review?rev=%d' % rev), {'ok': True, 'rev': rev, 'changed': False})
        self.assertTrue(self.store.get('/review?rev=%d' % (rev - 1))['changed'])

    def test_stamps_come_back_exactly_as_sent(self):
        a, b = self.p + 'a', self.p + 'b'
        body = self.push([note(a, 0.5)], deleted={b: T})
        self.assertEqual(self.mine(body)[0]['updated'], T + 0.5)
        raw = self.store.get('/review')['deleted'][b]
        self.assertEqual((raw, type(raw)), (T, int), 'an integer stays an integer')

    def test_boards_do_not_share_notes_and_an_unknown_board_is_refused(self):
        a = self.p + 'a'
        self.push([note(a, 1)], board='other')
        self.assertNotIn(a, [n['id'] for n in self.store.get('/review')['notes']])
        code, _ = self.store.post('/nope', {'notes': [note(a, 1)]})
        self.assertEqual(code, 404)
        self.assertEqual(self.store.get('/health')['boards'], ['review', 'other'])

    def test_many_writers_at_once_lose_nothing(self):
        """Every browser pushes its whole board. Twenty at once, each with its
        own note, must end with twenty notes and a rev that counted each."""
        before = self.store.get('/review')['rev']
        errors = []

        def write(i):
            try:
                code, _ = self.store.post('/review', {'notes': [note('%sw%02d' % (self.p, i), 5)]})
                if code != 200:
                    errors.append(code)
            except Exception as e:  # noqa: BLE001
                errors.append(e)
        threads = [threading.Thread(target=write, args=(i,)) for i in range(20)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        after = self.store.get('/review')
        self.assertEqual(len(self.mine(after)), 20)
        self.assertEqual(after['rev'], before + 20)

    def test_a_note_without_a_usable_id_is_dropped_and_its_text_is_capped(self):
        body = self.push([{'id': 'has space', 'updated': 1}, 'not a note',
                          note(self.p + 'long', 1, text='x' * 30000)])
        self.assertEqual([len(n['text']) for n in self.mine(body)], [20000])
        self.assertNotIn('has space', [n['id'] for n in body['notes']])

    def test_a_picture_on_a_note_is_a_picture_and_not_somewhere_to_go_and_get_one(self):
        """A picture is rendered as <img src> on everybody else's screen, and
        anyone who can open the page can write a note. A URL there is a request
        every teammate's browser makes: their address, and a Referer naming the
        customer's own staging page, handed to whoever asked for it."""
        a = self.p + 'shots'
        tiny = 'data:image/png;base64,iVBORw0KGgo='
        body = self.push([note(a, 100, shots=[
            'https://tracker.example/pixel.gif',        # the beacon
            '//tracker.example/pixel.gif',              # without a scheme
            'data:text/html;base64,PHNjcmlwdD4=',       # not a picture
            'javascript:alert(1)',
            tiny,                                       # the only real one
        ])])
        got = self.mine(body)[0]
        self.assertEqual(got['shots'], [tiny],
                         'only a data: URI for an image survives')

    def test_a_note_too_big_to_be_a_note_is_refused_rather_than_stored(self):
        """MAX_NOTES stops a board GROWING, but only for ids it has not seen:
        replacing a note it already holds had no ceiling at all. Every project
        shares one database on one volume, so this is not one board filling up."""
        # A picture far past what the layer would ever make is dropped on its
        # own, and the note it came on survives: the words somebody wrote are
        # worth more than the attachment, and losing both would punish the
        # author for what the sender did.
        big = self.p + 'big'
        body = self.push([note(big, 100, shots=['data:image/png;base64,' + 'A' * (2 * 1024 * 1024)])])
        got = self.mine(body)
        self.assertEqual(len(got), 1, 'the note itself still lands')
        self.assertEqual(got[0]['shots'], [], 'without the oversized picture')

        # And the cap is on the whole note, not only on the fields anybody
        # thought to name: clean_note deliberately passes unknown fields through.
        odd = self.p + 'odd'
        body = self.push([note(odd, 100, somethingNew='z' * (2 * 1024 * 1024))])
        self.assertNotIn(odd, [n['id'] for n in body['notes']],
                         'an unknown field cannot be unbounded either')


class Starting(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='notefix-start-')

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def write(self, name, obj):
        with open(os.path.join(self.dir, name), 'w') as f:
            json.dump(obj, f)

    def test_boards_kept_as_json_come_across_whole_once(self):
        notes = [note('n1', 5, issue={'state': 'filed', 'ref': '#1'}), note('n2', 6)]
        self.write('review.json', {'v': 1, 'rev': 41, 'updated': 99, 'notes': notes,
                                   'deleted': {'gone': T}})
        self.write('review.email.json', {'abc': {'every': 'daily'}})
        self.write('review.people.json', {'people': {}, 'ids': {}})

        s = Running(self.dir)
        board = s.get('/review')
        said = s.stop()
        self.assertIn('imported review.json: 2 notes, 1 deleted', said)
        self.assertEqual(board['notes'], notes)
        self.assertEqual(board['deleted'], {'gone': T})
        self.assertEqual(board['rev'], 42, 'one past the old rev, so every tab refetches')
        self.assertTrue(os.path.exists(os.path.join(self.dir, 'review.json')), 'the file is left')

        c = sqlite3.connect(os.path.join(self.dir, 'notefix.db'))
        docs = dict(c.execute('SELECT name, body FROM board_docs'))
        c.close()
        self.assertEqual(json.loads(docs['email']), {'abc': {'every': 'daily'}})

        # A second start does not import again, even with the file changed.
        self.write('review.json', {'rev': 1, 'notes': [note('other', 1)], 'deleted': {}})
        s = Running(self.dir)
        board = s.get('/review')
        said = s.stop()
        self.assertNotIn('imported', said)
        self.assertEqual([n['id'] for n in board['notes']], ['n1', 'n2'])

    def test_an_unreadable_board_file_stops_the_import_loudly_and_is_tried_again(self):
        with open(os.path.join(self.dir, 'review.json'), 'w') as f:
            f.write('{"notes": [')
        s = Running(self.dir)
        said = s.stop()
        self.assertIn('NOT imported review', said)
        self.write('review.json', {'rev': 2, 'notes': [note('fixed', 1)], 'deleted': {}})
        s = Running(self.dir)
        board = s.get('/review')
        s.stop()
        self.assertEqual([n['id'] for n in board['notes']], ['fixed'])

    def test_several_starting_at_once_on_a_new_database_all_succeed(self):
        path = os.path.join(self.dir, 'notefix.db')
        errors = []

        def start():
            try:
                db.Database(path)
            except Exception as e:  # noqa: BLE001
                errors.append(e)
        threads = [threading.Thread(target=start) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        c = sqlite3.connect(path)
        self.assertEqual(c.execute('PRAGMA user_version').fetchone()[0], db.SCHEMA_VERSION)
        c.close()

    def test_a_database_from_a_newer_notefix_is_refused(self):
        path = os.path.join(self.dir, 'notefix.db')
        db.Database(path)
        c = sqlite3.connect(path)
        c.execute('PRAGMA user_version = %d' % (db.SCHEMA_VERSION + 1))
        c.close()
        proc = subprocess.run([sys.executable, os.path.join(STORE, 'server.py')],
                              env=dict(os.environ, NOTES_DATA=self.dir, NOTES_PORT=str(spare_port())),
                              capture_output=True, text=True, timeout=20)
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn('newer version of Notefix', proc.stderr)

    def test_a_board_name_that_is_not_one_is_refused_at_start(self):
        for bad in ('health', '../etc', 'has space'):
            proc = subprocess.run([sys.executable, os.path.join(STORE, 'server.py')],
                                  env=dict(os.environ, NOTES_DATA=self.dir, NOTES_BOARDS=bad,
                                           NOTES_PORT=str(spare_port())),
                                  capture_output=True, text=True, timeout=20)
            self.assertIn('is not a board name', proc.stderr, bad)

    def test_backup_is_a_consistent_copy_taken_while_it_runs(self):
        s = Running(self.dir)
        s.post('/review', {'notes': [note('kept', 1)]})
        copy = os.path.join(self.dir, 'copy.db')
        run = subprocess.run([sys.executable, os.path.join(STORE, 'server.py'), 'backup', copy],
                             env=dict(os.environ, NOTES_DATA=self.dir), capture_output=True,
                             text=True, timeout=20)
        s.stop()
        self.assertEqual(run.returncode, 0, run.stderr)
        c = sqlite3.connect(copy)
        self.assertEqual(c.execute('PRAGMA integrity_check').fetchone()[0], 'ok')
        self.assertEqual([r[0] for r in c.execute('SELECT id FROM notes')], ['kept'])
        c.close()
        again = subprocess.run([sys.executable, os.path.join(STORE, 'server.py'), 'backup', copy],
                               env=dict(os.environ, NOTES_DATA=self.dir), capture_output=True,
                               text=True, timeout=20)
        self.assertIn('not overwriting', again.stderr)


class SafeByDefault(unittest.TestCase):
    """What a server somebody has just downloaded does before anybody has
    read a word of the settings."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='notefix-safe-')

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_no_board_is_open_unless_one_is_named(self):
        s = Running(self.dir, boards='')
        try:
            self.assertEqual(s.get('/health')['boards'], [])
            code, _ = s.post('/staging', {'notes': [note('n1', 1)]})
            self.assertEqual(code, 404)
        finally:
            s.stop()

    def test_it_listens_on_this_machine_only_and_says_so(self):
        port = spare_port()
        env = {k: v for k, v in os.environ.items() if k != 'NOTES_HOST'}
        proc = subprocess.Popen([sys.executable, os.path.join(STORE, 'server.py')],
                                env=dict(env, NOTES_DATA=self.dir, NOTES_PORT=str(port)),
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            for _ in range(100):
                try:
                    urllib.request.urlopen('http://127.0.0.1:%d/health' % port, timeout=1)
                    break
                except OSError:
                    time.sleep(0.05)
        finally:
            proc.terminate()
            out = proc.communicate(timeout=5)[0]
        if not os.path.exists('/.dockerenv'):
            self.assertIn('listening on 127.0.0.1:%d' % port, out)
        self.assertIn('sign-up:', out)

    def test_named_boards_without_a_connector_secret_are_warned_about(self):
        out = Running(self.dir, boards='review').stop()
        self.assertIn('open to anybody', out)

    def test_a_note_whose_words_are_not_words_loses_them(self):
        sys.path.insert(0, STORE)
        import server
        n = server.clean_note({'id': 'n1', 'updated': 1, 'by': {}, 'text': 7, 'screen': ['/'],
                               'status': None, 'label': 'ok'})
        self.assertNotIn('by', n)
        self.assertNotIn('text', n)
        self.assertNotIn('screen', n)
        self.assertEqual(n['label'], 'ok')


if __name__ == '__main__':
    unittest.main(verbosity=2)
