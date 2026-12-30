"""
Where the store keeps things: one SQLite file.

WHY SQLITE. It is in Python's standard library, so the store still has nothing
to install and nothing to patch, and a whole installation is still one file to
back up. What it adds over a JSON file per board is what the store is about to
need: transactions that hold across threads and processes (the connectors and
the notifier are moving inside the server), a note as a row so a push rewrites
the notes that changed rather than the whole board and its screenshots, and
room for accounts and projects without inventing a file layout for each.

WHY EVERY STATEMENT IS HERE. server.py says what should happen; this file is
the only one that knows it happens in SQL. Cloud can move to Postgres later by
replacing this module, not by combing the handlers.

WAL, AND WHY BACKUP IS A COMMAND. Readers never wait for a writer, which is
what a board polled every ten seconds by every open tab wants. The price is
that a live database is three files (`notefix.db`, `-wal`, `-shm`), and
copying them mid-write can give a copy that does not open. `backup()` uses
SQLite's own online backup, which is always consistent.

A NOTE IS STORED AS THE JSON IT ARRIVED AS. The note shape keeps growing and the
store deliberately does not whitelist fields (see clean_note), so the body is
the note. `id` and `updated` are copied into columns only because the merge
compares them.
"""

import json
import os
import sqlite3
import time
from contextlib import contextmanager

SCHEMA_VERSION = 13

# Append only. A database carries the number of the last one applied in
# `PRAGMA user_version`, and every start applies the ones after it. An edited
# migration never runs again on a database that already has it, so fixing a
# mistake means adding another.
MIGRATIONS = {
    1: """
        CREATE TABLE meta (
            key   TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        -- What a customer pays for and invites people to. Until accounts
        -- exist there is one, `default`, holding every board.
        CREATE TABLE projects (
            id      INTEGER PRIMARY KEY,
            slug    TEXT NOT NULL UNIQUE,
            name    TEXT NOT NULL,
            created INTEGER NOT NULL
        );

        -- One round of review: a page or a document. `rev` moves on every
        -- change, and is what lets a poll answer "nothing new" in a few bytes.
        CREATE TABLE boards (
            id         INTEGER PRIMARY KEY,
            project_id INTEGER NOT NULL REFERENCES projects(id),
            name       TEXT NOT NULL,
            rev        INTEGER NOT NULL DEFAULT 0,
            updated    INTEGER NOT NULL DEFAULT 0,
            created    INTEGER NOT NULL,
            UNIQUE (project_id, name)
        );

        -- `seq` is the order notes arrived in, which is the order a board
        -- has always been returned in. Replacing a note keeps its place.
        -- `updated` and `at` have no declared type on purpose, so a stamp
        -- comes back exactly as it was sent, integer or not.
        CREATE TABLE notes (
            seq      INTEGER PRIMARY KEY AUTOINCREMENT,
            board_id INTEGER NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
            id       TEXT NOT NULL,
            updated  NOT NULL,
            body     TEXT NOT NULL,
            UNIQUE (board_id, id)
        );

        CREATE TABLE tombstones (
            board_id INTEGER NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
            id       TEXT NOT NULL,
            at       NOT NULL,
            PRIMARY KEY (board_id, id)
        );
        CREATE INDEX tombstones_by_age ON tombstones (board_id, at);

        -- Small documents that belong to a board but are never on it, so no
        -- browser can read them: who signed up for email (`people`) and how
        -- often they want it (`email`).
        CREATE TABLE board_docs (
            board_id INTEGER NOT NULL REFERENCES boards(id) ON DELETE CASCADE,
            name     TEXT NOT NULL,
            body     TEXT NOT NULL,
            PRIMARY KEY (board_id, name)
        );
    """,

    # Accounts. People sign in with a link sent to their email; there are no
    # passwords. Every token (a sign-in link, a session) is kept only as its
    # SHA-256, so a copy of this file signs nobody in.
    2: """
        CREATE TABLE accounts (
            id      INTEGER PRIMARY KEY,
            email   TEXT NOT NULL UNIQUE,
            name    TEXT NOT NULL DEFAULT '',
            created INTEGER NOT NULL
        );

        -- `seen` moves while the session is used, and a session unused for
        -- long enough stops working (accounts.SESSION_IDLE_MS).
        CREATE TABLE sessions (
            hash       TEXT PRIMARY KEY,
            account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            created    INTEGER NOT NULL,
            seen       INTEGER NOT NULL,
            agent      TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX sessions_by_account ON sessions (account_id);

        -- A link works once, and only for a few minutes. The address it was
        -- sent to becomes an account when the link is used, not before, so
        -- typing somebody else's address creates nothing.
        CREATE TABLE signin_links (
            hash    TEXT PRIMARY KEY,
            email   TEXT NOT NULL,
            created INTEGER NOT NULL,
            used    INTEGER
        );

        CREATE TABLE members (
            project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            role       TEXT NOT NULL,
            added      INTEGER NOT NULL,
            PRIMARY KEY (project_id, account_id)
        );
        CREATE INDEX members_by_account ON members (account_id);

        -- The addresses a project's tag may run on, as origins
        -- (https://staging.acme.com). Anywhere else, a copied tag does nothing.
        CREATE TABLE sites (
            project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            origin     TEXT NOT NULL,
            added      INTEGER NOT NULL,
            PRIMARY KEY (project_id, origin)
        );
    """,

    # Signing in on a customer's site. The dashboard's cookie cannot reach
    # another site's page, so the page is handed a token of its own, good for
    # one project on one site, kept as its hash like everything else.
    3: """
        CREATE TABLE site_tokens (
            hash       TEXT PRIMARY KEY,
            account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            origin     TEXT NOT NULL,
            created    INTEGER NOT NULL,
            seen       INTEGER NOT NULL
        );
        CREATE INDEX site_tokens_by_account ON site_tokens (account_id);

        -- Where to go once a link is used: the sign-in window a site opened,
        -- rather than the dashboard. A path on this server, never an address.
        ALTER TABLE signin_links ADD COLUMN next TEXT NOT NULL DEFAULT ''
    """,

    # Inviting people to a project. The link in the invitation is the proof:
    # whoever opens it can join, the way a shared link to a document works,
    # and it lapses after a fortnight or once used.
    4: """
        CREATE TABLE invites (
            hash       TEXT PRIMARY KEY,
            project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            email      TEXT NOT NULL,
            invited_by INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
            created    INTEGER NOT NULL,
            used       INTEGER
        );
        CREATE INDEX invites_by_project ON invites (project_id)
    """,

    # What a project is connected to, set up in the dashboard and run by the
    # server itself: trackers (role `issues`) and Slack or email (`messages`).
    # `settings` is sealed by vault.py; `state` is draft while the setup is
    # half done, then on or paused. `ok`, `problem` and `error` are how its
    # last try went: the category for anybody's page, the words for the owner.
    5: """
        CREATE TABLE connections (
            project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            kind       TEXT NOT NULL,
            role       TEXT NOT NULL,
            state      TEXT NOT NULL,
            settings   TEXT NOT NULL,
            target     TEXT NOT NULL DEFAULT '',
            url        TEXT NOT NULL DEFAULT '',
            ok         INTEGER NOT NULL DEFAULT 1,
            problem    TEXT NOT NULL DEFAULT '',
            error      TEXT NOT NULL DEFAULT '',
            checked    INTEGER NOT NULL DEFAULT 0,
            paused_by  TEXT NOT NULL DEFAULT '',
            paused_at  INTEGER NOT NULL DEFAULT 0,
            created    INTEGER NOT NULL,
            updated    INTEGER NOT NULL,
            PRIMARY KEY (project_id, kind)
        )
    """,

    # How each member wants to hear about a project by email. Their own
    # choice: nobody else can sign them up. No row means off.
    6: """
        CREATE TABLE notify_prefs (
            project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            account_id INTEGER NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            every      TEXT NOT NULL,
            about      TEXT NOT NULL,
            updated    INTEGER NOT NULL,
            PRIMARY KEY (project_id, account_id)
        )
    """,

    # Telling the owner when a connection breaks, once. `failing_since` is when
    # the current run of failures began (0 while it works); `alerted` is when
    # the owner was emailed about it (0 if not yet), so a key that expired on
    # Friday is one email, not one per note over the weekend.
    7: """
        ALTER TABLE connections ADD COLUMN failing_since INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE connections ADD COLUMN alerted INTEGER NOT NULL DEFAULT 0
    """,

    # Guests. Whether a project lets people who are not members leave notes,
    # and create issues. A guest is a browser: the layer keeps a reviewer id,
    # which goes on every note, and a key, which never does. The first key
    # seen with an id keeps it, so an id read off a note proves nothing, and
    # whoever holds the key can later keep those notes under an account.
    # `guest_emails` is the optional address a guest gives to hear back,
    # confirmed from the inbox before anything else is sent to it.
    8: """
        ALTER TABLE projects ADD COLUMN guests INTEGER NOT NULL DEFAULT 1;
        ALTER TABLE projects ADD COLUMN guest_issues INTEGER NOT NULL DEFAULT 0;

        CREATE TABLE guests (
            project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            rid        TEXT NOT NULL,
            key_hash   TEXT NOT NULL,
            created    INTEGER NOT NULL,
            account_id INTEGER REFERENCES accounts(id) ON DELETE SET NULL,
            PRIMARY KEY (project_id, rid)
        );

        CREATE TABLE guest_emails (
            project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            rid        TEXT NOT NULL,
            email      TEXT NOT NULL,
            confirmed  INTEGER NOT NULL DEFAULT 0,
            every      TEXT NOT NULL DEFAULT 'batch',
            about      TEXT NOT NULL DEFAULT 'mine',
            asked      INTEGER NOT NULL DEFAULT 0,
            asks       INTEGER NOT NULL DEFAULT 0,
            created    INTEGER NOT NULL,
            PRIMARY KEY (project_id, rid)
        )
    """,

    # Addresses a project had before its owner changed it. They stay the
    # project's: nobody else can take one, the owner can go back to one, the
    # dashboard sends old links on, and the tag moves a browser's sign-in and
    # guest key across from one.
    9: """
        CREATE TABLE old_slugs (
            slug       TEXT PRIMARY KEY,
            project_id INTEGER NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
            retired    INTEGER NOT NULL
        )
    """,

    # The same sign-in, typed instead of clicked. A link only signs in the
    # browser that opens it, which is the wrong one whenever mail opens
    # somewhere else, or the email is read on a phone. The code is in the same
    # email, belongs to the same row, and spending either spends both.
    10: """
        ALTER TABLE signin_links ADD COLUMN code TEXT NOT NULL DEFAULT ''
    """,

    # A picture for the project, so a list of fifteen client sites is
    # recognisable at a glance instead of fifteen cards of grey text. The owner
    # chooses it; nothing here goes and fetches it. That is deliberate: a server
    # that fetches a URL somebody typed is a server that can be pointed at the
    # inside of its own network, and half of what Notefix is aimed at is staging
    # that no server could reach anyway.
    #
    # A data URI in a TEXT column, the same shape the layer already uses for the
    # screenshots on a note: the browser downscales it before it is ever sent,
    # so what lands here is tens of kilobytes.
    11: """
        ALTER TABLE projects ADD COLUMN preview TEXT NOT NULL DEFAULT ''
    """,

    # When THIS SERVER first stored a note, by its own clock.
    #
    # `updated` beside it is the note's own stamp, set by the browser that
    # wrote it, and it has to be: it is what the merge compares to decide which
    # of two copies of a note is the newer one. That makes it exactly the wrong
    # column to count by. A reviewer whose laptop clock is a year out moves it a
    # year, a tab that has been open since Tuesday sends Tuesday, and anybody
    # holding a tag can send whatever number they like. "How much was this used
    # last week" must not be answerable by a stranger.
    #
    # Old rows are backfilled from `updated` where it reads as a plausible
    # moment, so the counts do not start at a cliff; anything outside this
    # century is left at 0 and counts as before-we-recorded-this, which is what
    # it is. An edit does not move `at`: it is when the note ARRIVED.
    12: """
        ALTER TABLE notes ADD COLUMN at INTEGER NOT NULL DEFAULT 0;
        UPDATE notes SET at = CAST(updated AS INTEGER)
         WHERE typeof(updated) IN ('integer', 'real')
           AND CAST(updated AS INTEGER) BETWEEN 946684800000 AND 4102444800000
    """,

    # Whether a new note gets a picture of the page by itself. On, as it was
    # before this was a question; off for a site that shows people's details.
    13: """
        ALTER TABLE projects ADD COLUMN pictures INTEGER NOT NULL DEFAULT 1
    """,
}


# UPSERT arrived in SQLite 3.24 (2018). Python is sometimes built against an
# older system SQLite on long-lived Linux distributions, and failing on the
# first note is a worse way to find that out than failing at start.
OLDEST_SQLITE = (3, 24, 0)


class NewerDatabase(Exception):
    """The file was written by a newer Notefix. Refusing to start is the whole
    point: an older server writing to it could damage what it does not know."""


class Database:
    def __init__(self, path):
        if sqlite3.sqlite_version_info < OLDEST_SQLITE:
            raise SystemExit('Notefix needs SQLite %s or newer; this Python has %s.'
                             % ('.'.join(map(str, OLDEST_SQLITE)), sqlite3.sqlite_version))
        self.path = path
        folder = os.path.dirname(os.path.abspath(path))
        os.makedirs(folder, exist_ok=True)
        c = self._open()
        try:
            # Persistent: set once, every later connection gets it.
            c.execute('PRAGMA journal_mode = WAL')
            self._migrate(c)
        finally:
            c.close()

    def _open(self):
        # Autocommit at the driver, so BEGIN and COMMIT below are the only
        # transactions there are. The driver's own implicit ones differ between
        # Python versions and would be one more thing to reason about.
        c = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        c.execute('PRAGMA busy_timeout = 30000')
        c.execute('PRAGMA foreign_keys = ON')
        return c

    def _migrate(self, c):
        # The version is read under the write lock, so two processes starting
        # on a new database at once do not both try to create it.
        c.execute('BEGIN IMMEDIATE')
        try:
            have = c.execute('PRAGMA user_version').fetchone()[0]
            if have > SCHEMA_VERSION:
                raise NewerDatabase(
                    '%s was written by a newer version of Notefix (schema %d, this one '
                    'knows %d). Upgrade Notefix, or restore a backup made before the '
                    'upgrade.' % (self.path, have, SCHEMA_VERSION))
            for v in range(have + 1, SCHEMA_VERSION + 1):
                for statement in _statements(MIGRATIONS[v]):
                    c.execute(statement)
                c.execute('PRAGMA user_version = %d' % v)
            c.execute('COMMIT')
        except BaseException:
            c.execute('ROLLBACK')
            raise

    @contextmanager
    def tx(self, write=False):
        """One transaction. A write takes the database's write lock at the start,
        so a read-modify-write can never interleave with another; a read sees
        one consistent moment however many writes land meanwhile."""
        c = self._open()
        try:
            c.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            try:
                yield c
            except BaseException:
                c.execute('ROLLBACK')
                raise
            c.execute('COMMIT')
        finally:
            c.close()

    def backup(self, dest):
        """A consistent copy of the whole database, taken while it is in use."""
        if os.path.exists(dest):
            raise FileExistsError('%s already exists; not overwriting it' % dest)
        src = self._open()
        out = sqlite3.connect(dest)
        try:
            src.backup(out)
        finally:
            out.close()
            src.close()


def _statements(script):
    """Split a migration on semicolons. Migrations are ours and contain no
    semicolons inside strings, which is what makes this enough; executescript
    would do it too, but commits on its own and so cannot sit in BEGIN."""
    lines = [l for l in script.splitlines() if not l.strip().startswith('--')]
    return [s.strip() for s in '\n'.join(lines).split(';') if s.strip()]


# ---- meta -------------------------------------------------------------------

def meta_get(c, key):
    row = c.execute('SELECT value FROM meta WHERE key = ?', (key,)).fetchone()
    return row[0] if row else None


def meta_set(c, key, value):
    c.execute('INSERT INTO meta (key, value) VALUES (?, ?) '
              'ON CONFLICT (key) DO UPDATE SET value = excluded.value', (key, str(value)))


# ---- projects and boards ----------------------------------------------------

def ensure_project(c, slug, name, now):
    row = c.execute('SELECT id FROM projects WHERE slug = ?', (slug,)).fetchone()
    if row:
        return row[0]
    return c.execute('INSERT INTO projects (slug, name, created) VALUES (?, ?, ?)',
                     (slug, name, now)).lastrowid


def ensure_board(c, project_id, name, now):
    """The board's id, and whether it was made just now."""
    row = c.execute('SELECT id FROM boards WHERE project_id = ? AND name = ?',
                    (project_id, name)).fetchone()
    if row:
        return row[0], False
    bid = c.execute('INSERT INTO boards (project_id, name, created) VALUES (?, ?, ?)',
                    (project_id, name, now)).lastrowid
    return bid, True


def boards(c, project_slug='default'):
    """{name: id} for one project's boards, oldest first. Names are unique
    within a project, not across them."""
    return {name: bid for bid, name in
            c.execute('SELECT b.id, b.name FROM boards b JOIN projects p ON p.id = b.project_id '
                      'WHERE p.slug = ? ORDER BY b.id', (project_slug,))}


def board_rev(c, board_id):
    return c.execute('SELECT rev FROM boards WHERE id = ?', (board_id,)).fetchone()[0]


def bump(c, board_id, now):
    """Something on the board changed. The new rev."""
    c.execute('UPDATE boards SET rev = rev + 1, updated = ? WHERE id = ?', (now, board_id))
    return board_rev(c, board_id)


def set_board_stamp(c, board_id, rev, updated):
    c.execute('UPDATE boards SET rev = ?, updated = ? WHERE id = ?', (rev, updated, board_id))


# ---- notes --------------------------------------------------------------------

def notes(c, board_id):
    return [json.loads(body) for (body,) in
            c.execute('SELECT body FROM notes WHERE board_id = ? ORDER BY seq', (board_id,))]


def note(c, board_id, note_id):
    row = c.execute('SELECT body FROM notes WHERE board_id = ? AND id = ?',
                    (board_id, note_id)).fetchone()
    return json.loads(row[0]) if row else None


def note_stamps(c, board_id):
    """{id: updated} for every note on the board, without reading a body."""
    return dict(c.execute('SELECT id, updated FROM notes WHERE board_id = ?', (board_id,)))


def insert_note(c, board_id, n):
    """`at` is read from THIS server's clock rather than passed in, because a
    stamp that can be handed to it is a stamp that can be handed the wrong
    value, and the whole reason this column exists is that `updated` could
    be. See migration 12."""
    c.execute('INSERT INTO notes (board_id, id, updated, at, body) VALUES (?, ?, ?, ?, ?)',
              (board_id, n['id'], n['updated'], int(time.time() * 1000), _dump(n)))


def replace_note(c, board_id, n):
    """In place, so the note keeps its position on the board."""
    c.execute('UPDATE notes SET updated = ?, body = ? WHERE board_id = ? AND id = ?',
              (n['updated'], _dump(n), board_id, n['id']))


def tombstones(c, board_id):
    return dict(c.execute('SELECT id, at FROM tombstones WHERE board_id = ?', (board_id,)))


def set_tombstone(c, board_id, note_id, at):
    c.execute('INSERT INTO tombstones (board_id, id, at) VALUES (?, ?, ?) '
              'ON CONFLICT (board_id, id) DO UPDATE SET at = excluded.at',
              (board_id, note_id, at))


def bury(c, board_id):
    """Remove every note stamped at or before its own tombstone. How many."""
    return c.execute(
        'DELETE FROM notes WHERE board_id = ? AND EXISTS ('
        '  SELECT 1 FROM tombstones t WHERE t.board_id = notes.board_id'
        '  AND t.id = notes.id AND notes.updated <= t.at)', (board_id,)).rowcount


def prune_tombstones(c, board_id, older_than, keep_at_most):
    c.execute('DELETE FROM tombstones WHERE board_id = ? AND at < ?', (board_id, older_than))
    c.execute(
        'DELETE FROM tombstones WHERE board_id = ? AND id IN ('
        '  SELECT id FROM tombstones WHERE board_id = ? ORDER BY at DESC LIMIT -1 OFFSET ?)',
        (board_id, board_id, keep_at_most))


# ---- accounts and sessions ------------------------------------------------------

def _account(row):
    return {'id': row[0], 'email': row[1], 'name': row[2], 'created': row[3]} if row else None


def account(c, account_id):
    return _account(c.execute('SELECT id, email, name, created FROM accounts WHERE id = ?',
                              (account_id,)).fetchone())


def account_by_email(c, email):
    return _account(c.execute('SELECT id, email, name, created FROM accounts WHERE email = ?',
                              (email,)).fetchone())


def create_account(c, email, now):
    c.execute('INSERT INTO accounts (email, created) VALUES (?, ?)', (email, now))
    return account_by_email(c, email)


def set_account_name(c, account_id, name):
    c.execute('UPDATE accounts SET name = ? WHERE id = ?', (name, account_id))


def delete_account(c, account_id):
    """The account, its sessions and memberships. Projects it owns alone go
    too, boards, notes and all; the caller lists them first (owned_alone)."""
    for (pid,) in c.execute('SELECT project_id FROM members WHERE account_id = ? AND role = ?',
                            (account_id, 'owner')).fetchall():
        others = c.execute('SELECT COUNT(*) FROM members WHERE project_id = ? AND role = ? '
                           'AND account_id != ?', (pid, 'owner', account_id)).fetchone()[0]
        if not others:
            delete_project(c, pid)
    row = c.execute('SELECT email FROM accounts WHERE id = ?', (account_id,)).fetchone()
    if row:
        c.execute('DELETE FROM signin_links WHERE email = ?', (row[0],))
    c.execute('DELETE FROM accounts WHERE id = ?', (account_id,))


def add_signin_link(c, token_hash, email, now, next_path='', code_hash=''):
    c.execute('INSERT INTO signin_links (hash, email, created, next, code) VALUES (?, ?, ?, ?, ?)',
              (token_hash, email, now, next_path, code_hash))


def signin_link(c, token_hash, fresh_after):
    """The address an unused, unexpired link was sent to, or None."""
    row = c.execute('SELECT email FROM signin_links WHERE hash = ? AND used IS NULL AND created > ?',
                    (token_hash, fresh_after)).fetchone()
    return row[0] if row else None


def use_signin_link(c, token_hash, fresh_after, now):
    """Spend a link. (address, next) or None if it was already spent or
    expired; in one statement, so two tabs using one link cannot both sign in."""
    if not c.execute('UPDATE signin_links SET used = ? WHERE hash = ? AND used IS NULL AND created > ?',
                     (now, token_hash, fresh_after)).rowcount:
        return None
    return c.execute('SELECT email, next FROM signin_links WHERE hash = ?', (token_hash,)).fetchone()


def signin_code_live(c, code_hash, fresh_after):
    """Whether an unspent, unexpired link already carries this code. Asked
    before minting one, so that two live links can never collide."""
    return c.execute('SELECT 1 FROM signin_links WHERE code = ? AND used IS NULL AND created > ?',
                     (code_hash, fresh_after)).fetchone() is not None


def use_signin_code(c, code_hash, fresh_after, now):
    """Spend a link by the code that came with it. (address, next) or None."""
    if not code_hash or not c.execute(
            'UPDATE signin_links SET used = ? WHERE code = ? AND used IS NULL AND created > ?',
            (now, code_hash, fresh_after)).rowcount:
        return None
    return c.execute('SELECT email, next FROM signin_links WHERE code = ?', (code_hash,)).fetchone()


def links_sent_since(c, email, since):
    return c.execute('SELECT COUNT(*) FROM signin_links WHERE email = ? AND created > ?',
                     (email, since)).fetchone()[0]


def prune_signin(c, older_than):
    c.execute('DELETE FROM signin_links WHERE created < ?', (older_than,))


def add_session(c, token_hash, account_id, agent, now):
    c.execute('INSERT INTO sessions (hash, account_id, created, seen, agent) VALUES (?, ?, ?, ?, ?)',
              (token_hash, account_id, now, now, agent))


def session(c, token_hash):
    row = c.execute('SELECT account_id, created, seen FROM sessions WHERE hash = ?',
                    (token_hash,)).fetchone()
    return {'account_id': row[0], 'created': row[1], 'seen': row[2]} if row else None


def touch_session(c, token_hash, now):
    c.execute('UPDATE sessions SET seen = ? WHERE hash = ?', (now, token_hash))


def sessions_of(c, account_id):
    return [{'hash': h, 'created': cr, 'seen': se, 'agent': ag} for h, cr, se, ag in
            c.execute('SELECT hash, created, seen, agent FROM sessions WHERE account_id = ? '
                      'ORDER BY seen DESC', (account_id,))]


def drop_session(c, token_hash):
    c.execute('DELETE FROM sessions WHERE hash = ?', (token_hash,))


def drop_sessions(c, account_id, keep=None):
    c.execute('DELETE FROM sessions WHERE account_id = ? AND hash != ?', (account_id, keep or ''))


def prune_sessions(c, idle_before):
    c.execute('DELETE FROM sessions WHERE seen < ?', (idle_before,))
    c.execute('DELETE FROM site_tokens WHERE seen < ?', (idle_before,))


def add_site_token(c, token_hash, account_id, project_id, origin, now):
    c.execute('INSERT INTO site_tokens (hash, account_id, project_id, origin, created, seen) '
              'VALUES (?, ?, ?, ?, ?, ?)', (token_hash, account_id, project_id, origin, now, now))


def site_token(c, token_hash):
    row = c.execute('SELECT account_id, project_id, origin, seen FROM site_tokens WHERE hash = ?',
                    (token_hash,)).fetchone()
    return {'account_id': row[0], 'project_id': row[1], 'origin': row[2], 'seen': row[3]} if row else None


def touch_site_token(c, token_hash, now):
    c.execute('UPDATE site_tokens SET seen = ? WHERE hash = ?', (now, token_hash))


def drop_site_token(c, token_hash):
    c.execute('DELETE FROM site_tokens WHERE hash = ?', (token_hash,))


def site_tokens_of(c, account_id):
    return [{'hash': h, 'origin': o, 'project': n, 'seen': se} for h, o, n, se in c.execute(
        'SELECT t.hash, t.origin, p.name, t.seen FROM site_tokens t JOIN projects p ON p.id = t.project_id '
        'WHERE t.account_id = ? ORDER BY t.seen DESC', (account_id,))]


def drop_site_tokens(c, account_id):
    c.execute('DELETE FROM site_tokens WHERE account_id = ?', (account_id,))


# ---- projects people own --------------------------------------------------------

def slug_taken(c, slug):
    return slug_holder(c, slug) is not None


def slug_holder(c, slug):
    """The id of the project with this address, now or before it changed."""
    row = c.execute('SELECT id FROM projects WHERE slug = ? UNION ALL '
                    'SELECT project_id FROM old_slugs WHERE slug = ?', (slug, slug)).fetchone()
    return row[0] if row else None


def old_slugs_of(c, project_id):
    """The addresses a project had, the latest change first."""
    return [s for s, in c.execute('SELECT slug FROM old_slugs WHERE project_id = ? '
                                  'ORDER BY retired DESC', (project_id,))]


def project_by_old_slug(c, slug):
    row = c.execute('SELECT project_id FROM old_slugs WHERE slug = ?', (slug,)).fetchone()
    return project(c, row[0]) if row else None


def change_slug(c, project_id, slug, now):
    """Move the project to a new address, keeping the one it had."""
    was = project(c, project_id)['slug']
    c.execute('DELETE FROM old_slugs WHERE slug = ? AND project_id = ?', (slug, project_id))
    c.execute('INSERT OR REPLACE INTO old_slugs (slug, project_id, retired) VALUES (?, ?, ?)',
              (was, project_id, now))
    c.execute('UPDATE projects SET slug = ? WHERE id = ?', (slug, project_id))


def rename_project(c, project_id, name):
    c.execute('UPDATE projects SET name = ? WHERE id = ?', (name, project_id))


def create_project(c, slug, name, owner_id, now, guests=False):
    """A project is for its members unless it is asked for otherwise: the
    column's own default is on, for the projects made before this was a
    question, but a new one is told what it is."""
    # Never the number of a project that was deleted, which SQLite would hand out
    # again: a ticket being filed, or a link in an old email, still carries it.
    pid = 1 + max(c.execute('SELECT COALESCE(MAX(id), 0) FROM projects').fetchone()[0],
                  int(meta_get(c, 'last_project_id') or 0))
    c.execute('INSERT INTO projects (id, slug, name, created, guests) VALUES (?, ?, ?, ?, ?)',
              (pid, slug, name, now, 1 if guests else 0))
    c.execute('INSERT INTO members (project_id, account_id, role, added) VALUES (?, ?, ?, ?)',
              (pid, owner_id, 'owner', now))
    return pid


PROJECT_FIELDS = 'id, slug, name, created, guests, guest_issues, preview, pictures'


def _project(row):
    return {'id': row[0], 'slug': row[1], 'name': row[2], 'created': row[3],
            'guests': bool(row[4]), 'guest_issues': bool(row[5]),
            'preview': row[6] or '', 'pictures': bool(row[7])} if row else None


def project_by_slug(c, slug):
    return _project(c.execute('SELECT %s FROM projects WHERE slug = ?' % PROJECT_FIELDS, (slug,)).fetchone())


def set_guest_rules(c, project_id, guests, guest_issues):
    c.execute('UPDATE projects SET guests = ?, guest_issues = ? WHERE id = ?',
              (1 if guests else 0, 1 if guests and guest_issues else 0, project_id))


def set_pictures(c, project_id, on):
    c.execute('UPDATE projects SET pictures = ? WHERE id = ?', (1 if on else 0, project_id))


def hand_over(c, project_id, from_id, to_id):
    """The project changes owner: one steps up, the other stays as a member.
    False, and nothing changes, unless it is the owner's to give and the other
    is in the project. Run inside the caller's write transaction."""
    if role_in(c, project_id, from_id) != 'owner' or role_in(c, project_id, to_id) != 'member':
        return False
    c.execute("UPDATE members SET role = 'owner' WHERE project_id = ? AND account_id = ?", (project_id, to_id))
    c.execute("UPDATE members SET role = 'member' WHERE project_id = ? AND account_id = ?", (project_id, from_id))
    return True


def set_preview(c, project_id, data):
    c.execute('UPDATE projects SET preview = ? WHERE id = ?', (data or '', project_id))


def projects_of(c, account_id):
    """Every project the account is in, with its role, newest first."""
    return [{'id': i, 'slug': s, 'name': n, 'created': cr, 'role': r, 'preview': pv or ''}
            for i, s, n, cr, r, pv in
            c.execute('SELECT p.id, p.slug, p.name, p.created, m.role, p.preview FROM projects p '
                      'JOIN members m ON m.project_id = p.id WHERE m.account_id = ? '
                      'ORDER BY p.created DESC, p.id DESC', (account_id,))]


def project_count(c, account_id):
    """How many projects this account OWNS. Owning is what carries the right to
    invite, which is what the count is for; being a member of somebody else's
    fifty projects costs nobody anything."""
    return c.execute("SELECT COUNT(*) FROM members WHERE account_id = ? AND role = 'owner'",
                     (account_id,)).fetchone()[0]


def role_in(c, project_id, account_id):
    row = c.execute('SELECT role FROM members WHERE project_id = ? AND account_id = ?',
                    (project_id, account_id)).fetchone()
    return row[0] if row else None


def owned_alone(c, account_id):
    """Projects that would be deleted with this account: it is their only owner."""
    return [{'slug': s, 'name': n} for s, n in c.execute(
        'SELECT p.slug, p.name FROM projects p JOIN members m ON m.project_id = p.id '
        'WHERE m.account_id = ? AND m.role = ? AND NOT EXISTS ('
        '  SELECT 1 FROM members o WHERE o.project_id = p.id AND o.role = ? AND o.account_id != ?) '
        'ORDER BY p.name', (account_id, 'owner', 'owner', account_id))]


def leaving(c, account_id):
    """What deleting this account would do, project by project: (going, staying).
    Going are the projects it owns alone, with what is in them; staying are the
    ones it only leaves."""
    going, staying = [], []
    alone = {p['slug'] for p in owned_alone(c, account_id)}
    for p in projects_of(c, account_id):
        if p['slug'] not in alone:
            staying.append({'name': p['name'], 'role': p['role']})
            continue
        boards = project_boards(c, p['id'])
        going.append({'name': p['name'], 'boards': len(boards), 'notes': sum(b['notes'] for b in boards),
                      'others': len([m for m in members_of(c, p['id']) if m['id'] != account_id]),
                      'sites': [s for s in sites_of(c, p['id'])],
                      'connections': [x['kind'] for x in connections_of(c, p['id'])]})
    return going, staying


def delete_project(c, project_id):
    if project_id > int(meta_get(c, 'last_project_id') or 0):
        meta_set(c, 'last_project_id', str(project_id))
    c.execute('DELETE FROM boards WHERE project_id = ?', (project_id,))
    c.execute('DELETE FROM projects WHERE id = ?', (project_id,))


def project_boards(c, project_id):
    """Each board with how many notes are open on it and when it last changed."""
    out = []
    for bid, name, updated in c.execute('SELECT id, name, updated FROM boards WHERE project_id = ? '
                                        'ORDER BY updated DESC, id', (project_id,)).fetchall():
        total = c.execute('SELECT COUNT(*) FROM notes WHERE board_id = ?', (bid,)).fetchone()[0]
        opened = c.execute("SELECT COUNT(*) FROM notes WHERE board_id = ? AND "
                           "COALESCE(json_extract(body, '$.status'), 'open') = 'open' AND "
                           "COALESCE(json_extract(body, '$.kind'), 'note') != 'decision'",
                           (bid,)).fetchone()[0]
        out.append({'id': bid, 'name': name, 'updated': updated, 'notes': total, 'open': opened})
    return out


def board_of(c, project_id, name):
    row = c.execute('SELECT id FROM boards WHERE project_id = ? AND name = ?',
                    (project_id, name)).fetchone()
    return row[0] if row else None


def board_count(c, project_id):
    return c.execute('SELECT COUNT(*) FROM boards WHERE project_id = ?', (project_id,)).fetchone()[0]


def site_allowed(c, project_id, origin):
    return c.execute('SELECT 1 FROM sites WHERE project_id = ? AND origin = ?',
                     (project_id, origin)).fetchone() is not None


def members_of(c, project_id):
    return [{'id': i, 'email': e, 'name': n, 'role': r, 'added': a} for i, e, n, r, a in c.execute(
        'SELECT a.id, a.email, a.name, m.role, m.added FROM members m JOIN accounts a ON a.id = m.account_id '
        "WHERE m.project_id = ? ORDER BY m.role = 'owner' DESC, m.added", (project_id,))]


def add_member(c, project_id, account_id, role, now):
    """Adds, or leaves an existing membership as it is (an owner stays owner)."""
    c.execute('INSERT INTO members (project_id, account_id, role, added) VALUES (?, ?, ?, ?) '
              'ON CONFLICT (project_id, account_id) DO NOTHING', (project_id, account_id, role, now))


def remove_member(c, project_id, account_id):
    c.execute('DELETE FROM members WHERE project_id = ? AND account_id = ?', (project_id, account_id))
    c.execute('DELETE FROM site_tokens WHERE project_id = ? AND account_id = ?', (project_id, account_id))


def owner_count(c, project_id):
    return c.execute("SELECT COUNT(*) FROM members WHERE project_id = ? AND role = 'owner'",
                     (project_id,)).fetchone()[0]


def add_invite(c, token_hash, project_id, email, invited_by, now):
    """One open invitation per address per project: a new one replaces it."""
    c.execute('DELETE FROM invites WHERE project_id = ? AND email = ? AND used IS NULL', (project_id, email))
    c.execute('INSERT INTO invites (hash, project_id, email, invited_by, created) VALUES (?, ?, ?, ?, ?)',
              (token_hash, project_id, email, invited_by, now))


def invite(c, token_hash, fresh_after):
    row = c.execute(
        'SELECT i.project_id, i.email, i.created, p.slug, p.name, COALESCE(a.name, a.email, \'\') '
        'FROM invites i JOIN projects p ON p.id = i.project_id LEFT JOIN accounts a ON a.id = i.invited_by '
        'WHERE i.hash = ? AND i.used IS NULL AND i.created > ?', (token_hash, fresh_after)).fetchone()
    if not row:
        return None
    return {'project_id': row[0], 'email': row[1], 'created': row[2], 'slug': row[3],
            'project': row[4], 'by': row[5]}


def invite_spent(c, token_hash):
    """An invitation whatever state it is in, for telling somebody what became
    of it rather than calling every dead link expired."""
    row = c.execute('SELECT i.project_id, i.email, i.used, p.slug, p.name FROM invites i '
                    'JOIN projects p ON p.id = i.project_id WHERE i.hash = ?', (token_hash,)).fetchone()
    return {'project_id': row[0], 'email': row[1], 'used': row[2], 'slug': row[3],
            'project': row[4]} if row else None


def use_invite(c, token_hash, fresh_after, now):
    return c.execute('UPDATE invites SET used = ? WHERE hash = ? AND used IS NULL AND created > ?',
                     (now, token_hash, fresh_after)).rowcount == 1


def claim_invites(c, account_id, email, fresh_after, now):
    """Every unused invitation waiting for this address becomes a membership.
    Returns what was joined, newest first: [(slug, name), ...]."""
    rows = c.execute('SELECT i.project_id, p.slug, p.name FROM invites i JOIN projects p ON p.id = i.project_id '
                     'WHERE i.email = ? AND i.used IS NULL AND i.created > ? ORDER BY i.created DESC',
                     (email, fresh_after)).fetchall()
    for project_id, _, _ in rows:
        add_member(c, project_id, account_id, 'member', now)
    if rows:
        c.execute('UPDATE invites SET used = ? WHERE email = ? AND used IS NULL AND created > ?',
                  (now, email, fresh_after))
    return [(slug, name) for _, slug, name in rows]


def invites_of(c, project_id, fresh_after):
    return [{'email': e, 'created': cr} for e, cr in c.execute(
        'SELECT email, created FROM invites WHERE project_id = ? AND used IS NULL AND created > ? '
        'ORDER BY created DESC', (project_id, fresh_after))]


def cancel_invite(c, project_id, email):
    c.execute('DELETE FROM invites WHERE project_id = ? AND email = ? AND used IS NULL', (project_id, email))


def invites_sent_since(c, project_id, since):
    return c.execute('SELECT COUNT(*) FROM invites WHERE project_id = ? AND created > ?',
                     (project_id, since)).fetchone()[0]


def add_site(c, project_id, origin, now):
    c.execute('INSERT INTO sites (project_id, origin, added) VALUES (?, ?, ?) '
              'ON CONFLICT (project_id, origin) DO NOTHING', (project_id, origin, now))


def remove_site(c, project_id, origin):
    """And everybody signed in on it: a site taken off a project keeps nothing."""
    c.execute('DELETE FROM sites WHERE project_id = ? AND origin = ?', (project_id, origin))
    c.execute('DELETE FROM site_tokens WHERE project_id = ? AND origin = ?', (project_id, origin))


def sites_of(c, project_id):
    return [o for (o,) in c.execute('SELECT origin FROM sites WHERE project_id = ? ORDER BY added',
                                    (project_id,))]


# ---- connections ----------------------------------------------------------------

CONNECTION_FIELDS = ('project_id', 'kind', 'role', 'state', 'settings', 'target', 'url', 'ok',
                     'problem', 'error', 'checked', 'paused_by', 'paused_at', 'created', 'updated',
                     'failing_since', 'alerted')


def _connection(row):
    return dict(zip(CONNECTION_FIELDS, row)) if row else None


def connection(c, project_id, kind):
    return _connection(c.execute('SELECT %s FROM connections WHERE project_id = ? AND kind = ?'
                                 % ', '.join(CONNECTION_FIELDS), (project_id, kind)).fetchone())


def connections_of(c, project_id):
    return [_connection(r) for r in c.execute('SELECT %s FROM connections WHERE project_id = ? '
                                              'ORDER BY role, kind' % ', '.join(CONNECTION_FIELDS),
                                              (project_id,))]


def live_connections(c, role):
    """Every connection the worker should run: on or paused, of this role, in any project."""
    return [_connection(r) for r in c.execute("SELECT %s FROM connections WHERE role = ? AND state IN ('on', 'paused')"
                                              % ', '.join(CONNECTION_FIELDS), (role,))]


def save_connection(c, project_id, kind, role, state, settings, now, target='', url=''):
    c.execute('INSERT INTO connections (project_id, kind, role, state, settings, target, url, created, updated) '
              'VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (project_id, kind) DO UPDATE SET '
              'role = excluded.role, state = excluded.state, settings = excluded.settings, '
              'target = excluded.target, url = excluded.url, updated = excluded.updated, '
              "ok = 1, problem = '', error = '', failing_since = 0, alerted = 0",
              (project_id, kind, role, state, settings, target, url, now, now))


def set_connection_settings(c, project_id, kind, settings):
    """New sealed settings for a connection that is running, such as a
    refreshed sign-in, without `updated` moving: the worker would take a new
    stamp to mean the connection was changed and start it again."""
    c.execute('UPDATE connections SET settings = ? WHERE project_id = ? AND kind = ?',
              (settings, project_id, kind))


def set_connection_state(c, project_id, kind, state, by='', now=0):
    c.execute('UPDATE connections SET state = ?, paused_by = ?, paused_at = ? WHERE project_id = ? AND kind = ?',
              (state, by if state == 'paused' else '', now if state == 'paused' else 0, project_id, kind))


def connection_health(c, project_id, kind, ok, problem, error, now, target=None, url=None):
    c.execute('UPDATE connections SET ok = ?, problem = ?, error = ?, checked = ?, '
              'target = COALESCE(?, target), url = COALESCE(?, url), '
              'failing_since = CASE WHEN ? THEN 0 WHEN failing_since = 0 THEN ? ELSE failing_since END '
              'WHERE project_id = ? AND kind = ?',
              (1 if ok else 0, problem, (error or '')[:400], now, target, url, 1 if ok else 0, now,
               project_id, kind))


def connections_to_alert(c):
    """Connections whose owners may need telling: failing and not yet told,
    or told and working again. The worker decides which, by how long."""
    return [_connection(r) for r in c.execute(
        "SELECT %s FROM connections WHERE state = 'on' AND ((ok = 0 AND alerted = 0 AND failing_since > 0) "
        "OR (ok = 1 AND alerted > 0))" % ', '.join(CONNECTION_FIELDS))]


def set_alerted(c, project_id, kind, at):
    c.execute('UPDATE connections SET alerted = ? WHERE project_id = ? AND kind = ?', (at, project_id, kind))


def owners_of(c, project_id):
    return [m for m in members_of(c, project_id) if m['role'] == 'owner']


def delete_connection(c, project_id, kind):
    c.execute('DELETE FROM connections WHERE project_id = ? AND kind = ?', (project_id, kind))


def set_notify_pref(c, project_id, account_id, every, about, now):
    c.execute('INSERT INTO notify_prefs (project_id, account_id, every, about, updated) VALUES (?, ?, ?, ?, ?) '
              'ON CONFLICT (project_id, account_id) DO UPDATE SET every = excluded.every, '
              'about = excluded.about, updated = excluded.updated', (project_id, account_id, every, about, now))


def notify_pref(c, project_id, account_id):
    row = c.execute('SELECT every, about FROM notify_prefs WHERE project_id = ? AND account_id = ?',
                    (project_id, account_id)).fetchone()
    return {'every': row[0], 'about': row[1]} if row else {'every': 'off', 'about': 'all'}


def email_subscribers(c, project_id):
    """Members who asked for email, with where to send it. A former member's
    choice stays in the table but is not read: they are joined to members."""
    return [{'id': i, 'email': e, 'name': n, 'every': ev, 'about': ab} for i, e, n, ev, ab in c.execute(
        'SELECT a.id, a.email, a.name, p.every, p.about FROM notify_prefs p '
        'JOIN members m ON m.project_id = p.project_id AND m.account_id = p.account_id '
        "JOIN accounts a ON a.id = p.account_id WHERE p.project_id = ? AND p.every != 'off'", (project_id,))]


def projects_with_messages(c):
    """Every project that has somebody to tell: Slack on or paused, a member
    who asked for email, or a guest who confirmed an address."""
    return [pid for (pid,) in c.execute(
        "SELECT project_id FROM connections WHERE role = 'messages' AND state IN ('on', 'paused') "
        "UNION SELECT p.project_id FROM notify_prefs p JOIN members m ON m.project_id = p.project_id "
        "AND m.account_id = p.account_id WHERE p.every != 'off' "
        "UNION SELECT project_id FROM guest_emails WHERE confirmed = 1 AND every != 'off'")]


def messages_since(c, project_id):
    """When this project first had somebody to tell (ms): notes older than
    that are history, not news."""
    got = [x for (x,) in c.execute(
        "SELECT MIN(created) FROM connections WHERE project_id = ? AND role = 'messages' "
        "UNION ALL SELECT MIN(updated) FROM notify_prefs WHERE project_id = ? AND every != 'off' "
        "UNION ALL SELECT MIN(created) FROM guest_emails WHERE project_id = ? AND confirmed = 1",
        (project_id, project_id, project_id)) if x]
    return min(got) if got else 0


def project(c, project_id):
    return _project(c.execute('SELECT %s FROM projects WHERE id = ?' % PROJECT_FIELDS, (project_id,)).fetchone())


# ---- guests --------------------------------------------------------------------

def guest(c, project_id, rid):
    row = c.execute('SELECT key_hash, account_id FROM guests WHERE project_id = ? AND rid = ?',
                    (project_id, rid)).fetchone()
    return {'key_hash': row[0], 'account_id': row[1]} if row else None


def add_guest(c, project_id, rid, key_hash, now):
    """The first key for an id keeps it: a second is ignored, not an error."""
    c.execute('INSERT INTO guests (project_id, rid, key_hash, created) VALUES (?, ?, ?, ?) '
              'ON CONFLICT (project_id, rid) DO NOTHING', (project_id, rid, key_hash, now))


def guest_count(c, project_id):
    return c.execute('SELECT COUNT(*) FROM guests WHERE project_id = ?', (project_id,)).fetchone()[0]


def set_guest_account(c, project_id, rid, account_id):
    c.execute('UPDATE guests SET account_id = ? WHERE project_id = ? AND rid = ?', (account_id, project_id, rid))


def guest_email(c, project_id, rid):
    row = c.execute('SELECT email, confirmed, every, about, asked, asks, created FROM guest_emails '
                    'WHERE project_id = ? AND rid = ?', (project_id, rid)).fetchone()
    return dict(zip(('email', 'confirmed', 'every', 'about', 'asked', 'asks', 'created'), row)) if row else None


def set_guest_email(c, project_id, rid, email, now):
    """A new address for this browser, unconfirmed. The same address again
    keeps its confirmation and choices."""
    c.execute('INSERT INTO guest_emails (project_id, rid, email, created) VALUES (?, ?, ?, ?) '
              'ON CONFLICT (project_id, rid) DO UPDATE SET '
              'confirmed = CASE WHEN guest_emails.email = excluded.email THEN guest_emails.confirmed ELSE 0 END, '
              'asks = CASE WHEN guest_emails.email = excluded.email THEN guest_emails.asks ELSE 0 END, '
              'email = excluded.email', (project_id, rid, email, now))


def guest_email_asked(c, project_id, rid, now, asks):
    c.execute('UPDATE guest_emails SET asked = ?, asks = ? WHERE project_id = ? AND rid = ?',
              (now, asks, project_id, rid))


def confirm_guest_email(c, project_id, rid, email, every, about):
    return c.execute('UPDATE guest_emails SET confirmed = 1, every = ?, about = ? '
                     'WHERE project_id = ? AND rid = ? AND email = ?',
                     (every, about, project_id, rid, email)).rowcount == 1


def set_guest_email_prefs(c, project_id, rid, every, about):
    c.execute('UPDATE guest_emails SET every = ?, about = ? WHERE project_id = ? AND rid = ? AND confirmed = 1',
              (every, about, project_id, rid))


def forget_guest_email(c, project_id, rid):
    c.execute('DELETE FROM guest_emails WHERE project_id = ? AND rid = ?', (project_id, rid))


def guest_emails_since(c, project_id, since):
    return c.execute('SELECT COUNT(*) FROM guest_emails WHERE project_id = ? AND created > ?',
                     (project_id, since)).fetchone()[0]


def guest_subscribers(c, project_id):
    """Guests who confirmed an address and have not paused it."""
    return [{'rid': r, 'email': e, 'every': ev, 'about': ab} for r, e, ev, ab in c.execute(
        "SELECT rid, email, every, about FROM guest_emails WHERE project_id = ? AND confirmed = 1 "
        "AND every != 'off'", (project_id,))]


def guest_notes(c, project_id, rid):
    """[(board id, note)] written by this reviewer id and not yet under an account."""
    out = []
    for bid, body in c.execute(
            "SELECT n.board_id, n.body FROM notes n JOIN boards b ON b.id = n.board_id WHERE b.project_id = ? "
            "AND json_extract(n.body, '$.byId') = ? AND json_extract(n.body, '$.account') IS NULL",
            (project_id, rid)).fetchall():
        out.append((bid, json.loads(body)))
    return out


def _note_where(project_id, board, mine, open_only, look):
    where, args = ['b.project_id = ?'], [project_id]
    if board:
        where.append('b.name = ?')
        args.append(board)
    if mine is not None:
        where.append("json_extract(n.body, '$.account.id') = ?")
        args.append(mine)
    if open_only:
        where.append("COALESCE(json_extract(n.body, '$.status'), 'open') = 'open'")
    if look:
        # The words, and who wrote them: the two things somebody remembers.
        where.append("(LOWER(COALESCE(json_extract(n.body, '$.text'), '')) LIKE ? "
                     "OR LOWER(COALESCE(json_extract(n.body, '$.by'), '')) LIKE ? "
                     "OR LOWER(COALESCE(json_extract(n.body, '$.account.name'), '')) LIKE ?)")
        like = '%' + look.lower() + '%'
        args += [like, like, like]
    return ' AND '.join(where), args


def project_notes(c, project_id, limit=200, offset=0, board=None, mine=None, open_only=False, look=''):
    """Every note in a project, newest change first, for reading away from the
    site. `mine` is an account id; `board` a board name. (board name, note)."""
    where, args = _note_where(project_id, board, mine, open_only, look)
    rows = c.execute(
        'SELECT b.name, n.body FROM notes n JOIN boards b ON b.id = n.board_id '
        'WHERE %s ORDER BY n.updated DESC, n.seq DESC LIMIT ? OFFSET ?' % where,
        args + [limit, offset]).fetchall()
    return [(name, json.loads(body)) for name, body in rows]


def project_note_count(c, project_id, board=None, mine=None, open_only=False, look=''):
    where, args = _note_where(project_id, board, mine, open_only, look)
    return c.execute('SELECT COUNT(*) FROM notes n JOIN boards b ON b.id = n.board_id WHERE %s'
                     % where, args).fetchone()[0]


def board_names(c, project_id):
    return c.execute('SELECT id, name FROM boards WHERE project_id = ? ORDER BY id', (project_id,)).fetchall()


def requested_notes(c, board_id):
    """Notes waiting to be filed, or claimed so long ago the claim has lapsed:
    the queue. Read from the bodies, since `issue` is not a column."""
    out = []
    for n in notes(c, board_id):
        iss = n.get('issue')
        if isinstance(iss, dict) and iss.get('state') in ('requested', 'claimed'):
            out.append(n)
    return out


# ---- documents ----------------------------------------------------------------

def get_doc(c, board_id, name):
    row = c.execute('SELECT body FROM board_docs WHERE board_id = ? AND name = ?',
                    (board_id, name)).fetchone()
    if not row:
        return {}
    try:
        d = json.loads(row[0])
    except ValueError:
        return {}
    return d if isinstance(d, dict) else {}


def put_doc(c, board_id, name, obj):
    c.execute('INSERT INTO board_docs (board_id, name, body) VALUES (?, ?, ?) '
              'ON CONFLICT (board_id, name) DO UPDATE SET body = excluded.body',
              (board_id, name, _dump(obj)))


def _dump(obj):
    return json.dumps(obj, separators=(',', ':'), ensure_ascii=False)


# ---- the numbers, for whoever runs the server ------------------------------------
#
# READ ONLY, and counts rather than contents. Nothing here selects a note body,
# an email subject, a screenshot or a connector's settings: the page these feed
# answers "how many, and are they using it", which needs no customer's words to
# answer. Keeping that line in the queries rather than in the template means a
# later edit to the page cannot quietly widen it.
#
# No new tracking anywhere. Every figure below is read off rows the product
# already writes because it needs them to work, which is why turning this on
# changes nothing about what is stored or what the privacy policy has to say.

def _stamps(c, sql, args=()):
    """Timestamps from a column with no declared type.

    `notes.updated` and `tombstones.at` are deliberately typeless, so a stamp
    comes back exactly as it was sent, integer or not. A stray string would
    make a chart raise halfway through rendering a page that is otherwise
    fine, so anything that is not a number is dropped instead."""
    out = []
    for (v,) in c.execute(sql, args).fetchall():
        try:
            out.append(int(v))
        except (TypeError, ValueError):
            continue
    return out


# A PROJECT SOMEBODY OWNS, which is the only kind worth counting as one.
#
# `default` is made again at every server start (server.py), because a
# self-hosted install serves boards with no accounts anywhere near them and
# they have to hang off something. It has no owner and no customer behind it,
# so counting rows in `projects` reports one project on a server that has no
# customers at all, which is exactly the number an operator would act on.
#
# Owned, rather than "not named default": a project whose owner closed their
# account is equally nobody's, and a customer is free to call theirs Default.
OWNED = "SELECT project_id FROM members WHERE role = 'owner'"


def totals(c):
    """One row of every table worth counting."""
    n = lambda sql: c.execute(sql).fetchone()[0]
    return {
        'accounts':    n('SELECT COUNT(*) FROM accounts'),
        'projects':    n('SELECT COUNT(DISTINCT project_id) FROM (%s)' % OWNED),
        'unowned':     n('SELECT COUNT(*) FROM projects WHERE id NOT IN (%s)' % OWNED),
        'boards':      n('SELECT COUNT(*) FROM boards'),
        'notes':       n('SELECT COUNT(*) FROM notes'),
        'members':     n('SELECT COUNT(*) FROM members'),
        'guests':      n('SELECT COUNT(*) FROM guests'),
        'sites':       n('SELECT COUNT(*) FROM sites'),
        'connections': n('SELECT COUNT(*) FROM connections'),
    }


def funnel(c):
    """Where people stop.

    Each step counts the ones that GOT there, so the drop between two rows is
    the number that matters. The step nobody watches is the tag: a project with
    a site named but no note on it is somebody who signed up, filled the form
    and then never managed to get the tag onto their page.

    Every step past the first counts OWNED projects only. Without that the
    `default` row a self-hosted install keeps its boards on walks up the funnel
    on its own and reports a customer who does not exist."""
    n = lambda sql: c.execute(sql).fetchone()[0]
    mine = 'project_id IN (%s)' % OWNED
    return [
        ('Signed up', n('SELECT COUNT(*) FROM accounts')),
        ('Made a project', n("SELECT COUNT(DISTINCT account_id) FROM members WHERE role = 'owner'")),
        ('Named a site', n('SELECT COUNT(DISTINCT project_id) FROM sites WHERE %s' % mine)),
        ('Tag on the page', n('SELECT COUNT(DISTINCT b.project_id) FROM boards b '
                              'JOIN notes n ON n.board_id = b.id '
                              'WHERE b.project_id IN (%s)' % OWNED)),
        ('Wired a tracker', n("SELECT COUNT(DISTINCT project_id) FROM connections "
                              "WHERE role = 'issues' AND %s" % mine)),
        ('Tracker working', n("SELECT COUNT(DISTINCT project_id) FROM connections "
                              "WHERE role = 'issues' AND ok = 1 AND state = 'on' AND %s" % mine)),
    ]


def since_counts(c, cutoffs):
    """New accounts, projects and notes after each of several moments.

    One pass per table rather than one per bucket: the tables are small now and
    this keeps it that way when they are not."""
    acc = _stamps(c, 'SELECT created FROM accounts')
    pro = _stamps(c, 'SELECT created FROM projects WHERE id IN (%s)' % OWNED)
    nte = _stamps(c, 'SELECT at FROM notes WHERE at > 0')
    return [{'since': t,
             'accounts': sum(1 for x in acc if x >= t),
             'projects': sum(1 for x in pro if x >= t),
             'notes':    sum(1 for x in nte if x >= t)} for t in cutoffs]


def active_sessions(c, cutoffs):
    """Accounts whose session has been used since each moment: who is still here."""
    return [c.execute('SELECT COUNT(DISTINCT account_id) FROM sessions WHERE seen >= ?',
                      (t,)).fetchone()[0] for t in cutoffs]


def signin_use(c, since):
    """Links sent against links used. A gap is mail not arriving, which looks
    like nobody wanting to sign up and is the opposite of it."""
    row = c.execute('SELECT COUNT(*), COUNT(used) FROM signin_links WHERE created >= ?',
                    (since,)).fetchone()
    return {'sent': row[0], 'used': row[1]}


def connector_kinds(c):
    """Which trackers are actually wired, and how many of each are working."""
    return c.execute("SELECT kind, COUNT(*), SUM(CASE WHEN ok = 1 AND state = 'on' THEN 1 ELSE 0 END) "
                     "FROM connections GROUP BY kind ORDER BY COUNT(*) DESC").fetchall()


def project_rollup(c, limit=200):
    """One line per project: size, whether the tag ever fired, and how recently.

    `name` and `slug` are the owner's own words for their own project and are
    the only text here. Everything else is a count or a stamp."""
    rows = c.execute("""
        SELECT p.id, p.slug, p.name, p.created,
               (SELECT COUNT(*) FROM boards  b WHERE b.project_id = p.id),
               (SELECT COUNT(*) FROM notes   n JOIN boards b2 ON b2.id = n.board_id
                 WHERE b2.project_id = p.id),
               (SELECT COUNT(*) FROM members m WHERE m.project_id = p.id),
               (SELECT COUNT(*) FROM guests  g WHERE g.project_id = p.id),
               (SELECT COUNT(*) FROM sites   s WHERE s.project_id = p.id),
               (SELECT GROUP_CONCAT(x.kind) FROM connections x WHERE x.project_id = p.id),
               (SELECT MAX(b3.updated) FROM boards b3 WHERE b3.project_id = p.id),
               (SELECT a.email FROM members m2 JOIN accounts a ON a.id = m2.account_id
                 WHERE m2.project_id = p.id AND m2.role = 'owner'
                 ORDER BY m2.added LIMIT 1)
        FROM projects p ORDER BY p.created DESC LIMIT ?""", (limit,)).fetchall()
    return [{'id': r[0], 'slug': r[1], 'name': r[2], 'created': r[3], 'boards': r[4],
             'notes': r[5], 'members': r[6], 'guests': r[7], 'sites': r[8],
             'connectors': [k for k in (r[9] or '').split(',') if k], 'last': r[10] or 0,
             'owner': r[11] or ''} for r in rows]
