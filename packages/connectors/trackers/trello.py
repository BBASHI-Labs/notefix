"""
Trello.

    TRELLO_KEY=...  TRELLO_TOKEN=...  TRELLO_BOARD="Notefix sandbox"  python3 runner.py trello

THE KEY AND TOKEN. The key is from trello.com/power-ups/admin; the token from
https://trello.com/1/authorize?expiration=never&name=Notefix&scope=read,write&response_type=token&key=<key>
(`30days` for a trial). The API secret is not needed. A Trello token cannot be
narrowed to one board: it can do what its account can. So in real use, give it
an account that is a member of the review board and nothing else.

What a ticket is here: a card, in TRELLO_LIST (the board's first list if
unset). TRELLO HAS NO STATUS. A card is not open or closed, it is in a list, so
which lists mean finished is configuration: TRELLO_DONE_LISTS, `Done` by
default. A card moved into one of them, or archived, is closed; moved back out,
it is open again. Screenshots on the note are attached to the card.
"""

import base64
import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid

from runner import has_marker

API = os.environ.get('TRELLO_API', 'https://api.trello.com/1').rstrip('/')


def plain(name):
    """`To-do`, `To do` and `todo` are the same list to a person."""
    return re.sub(r'[^a-z0-9]', '', (name or '').lower())


def multipart(fields, files):
    """A multipart/form-data body, because the standard library has none.
    `files` is [(field, filename, content type, bytes)]."""
    boundary = uuid.uuid4().hex
    out = []
    for k, v in fields.items():
        out.append(('--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n'
                    % (boundary, k, v)).encode('utf-8'))
    for field, filename, ctype, data in files:
        out.append(('--%s\r\nContent-Disposition: form-data; name="%s"; filename="%s"\r\n'
                    'Content-Type: %s\r\n\r\n' % (boundary, field, filename, ctype)).encode('utf-8'))
        out.append(data + b'\r\n')
    out.append(('--%s--\r\n' % boundary).encode('utf-8'))
    return b''.join(out), 'multipart/form-data; boundary=' + boundary


def data_url(u):
    """(content type, bytes) from a `data:image/...;base64,` screenshot, or None."""
    m = re.match(r'^data:([\w/+.-]+);base64,(.*)$', u or '', re.S)
    if not m:
        return None
    try:
        return m.group(1), base64.b64decode(m.group(2))
    except ValueError:
        return None


class Adapter:
    name = 'trello'

    def _call(self, method, path, query=None, body=None, ctype=None):
        q = dict(query or {}, key=self.key, token=self.token)
        req = urllib.request.Request(API + path + '?' + urllib.parse.urlencode(q),
                                     data=body, method=method)
        req.add_header('Accept', 'application/json')
        if ctype:
            req.add_header('Content-Type', ctype)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode('utf-8') or '{}')
        except urllib.error.HTTPError as e:
            detail = e.read().decode('utf-8', 'replace')[:200].strip()
            if e.code == 401:
                raise RuntimeError('Trello rejected the key or token (%s). Tokens made '
                                   'with expiration=30days stop working after 30 days.' % detail)
            raise RuntimeError('Trello %s on %s: %s' % (e.code, path, detail or e.reason))

    def configure(self, env=None):
        """From the environment, or from `env` (the same names, from a server)."""
        get = (env if env is not None else os.environ).get
        self.key = get('TRELLO_KEY', '').strip()
        self.token = get('TRELLO_TOKEN', '').strip()
        want = get('TRELLO_BOARD', '').strip()
        self.target = want
        if not self.key or not self.token:
            raise SystemExit('TRELLO_KEY and TRELLO_TOKEN are both needed.')
        if not want:
            raise SystemExit('TRELLO_BOARD is not set: the board name, or its id.')
        try:
            boards = self._call('GET', '/members/me/boards', {'fields': 'name,url', 'filter': 'open'})
        except RuntimeError as e:
            raise SystemExit(str(e))
        hit = [b for b in boards if b['id'] == want or plain(b['name']) == plain(want)]
        if not hit:
            raise SystemExit('No open board called %r. This token can see: %s'
                             % (want, ', '.join(repr(b['name']) for b in boards) or 'none'))
        self.board = hit[0]['id']
        self.target = hit[0]['name']
        self.url = hit[0].get('url') or ''

        lists = self._call('GET', '/boards/%s/lists' % self.board,
                           {'fields': 'name', 'filter': 'open'})
        if not lists:
            raise SystemExit('The board %r has no lists to put cards in.' % want)
        names = ', '.join(repr(l['name']) for l in lists)

        into = get('TRELLO_LIST', '').strip()
        found = [l for l in lists if plain(l['name']) == plain(into)] if into else lists[:1]
        if not found:
            raise SystemExit('No list called %r on the board. It has: %s' % (into, names))
        self.list = found[0]['id']

        done = [plain(x) for x in get('TRELLO_DONE_LISTS', 'Done').split(',') if x.strip()]
        self.done = {l['id'] for l in lists if plain(l['name']) in done}
        if not self.done:
            # Refusing is kinder than a connector whose notes never close.
            raise SystemExit('None of the lists %r is on the board, so no card could ever '
                             'count as done. It has: %s. Set TRELLO_DONE_LISTS.'
                             % (get('TRELLO_DONE_LISTS', 'Done'), names))
        if self.list in self.done:
            raise SystemExit('New cards would go straight into a Done list. Set TRELLO_LIST.')

    def ping(self):
        """The token still works and the board is still open."""
        board = self._call('GET', '/boards/%s' % self.board, {'fields': 'name,closed'})
        if board.get('closed'):
            raise RuntimeError('No open board called %r: it was closed.' % board.get('name'))
        self.target = board.get('name') or self.target

    @staticmethod
    def description(note, ctx):
        """Trello's Markdown has no tables and shows HTML comments as text, so
        its own shape: the words, a list of facts, the link, and the marker as
        a plain last line."""
        out = [(note.get('text') or '').strip() or '_(No words, see the drawing on the note.)_', '']
        out += ['- **%s:** %s' % (k, v) for k, v in ctx.get('facts') or []]
        if ctx.get('link'):
            out += ['', '[Open this note on the page](%s)' % ctx['link']]
        dev = ctx.get('dev_facts') or []
        if dev:
            out += ['', '---', '**For developers**', '']
            out += ['- %s: `%s`' % (k, str(v).replace('`', "'")) for k, v in dev]
        out += ['', 'notefix:%s' % note.get('id')]
        return '\n'.join(out)

    def _ticket(self, card):
        return {'ref': 'Card #%s' % card['idShort'], 'url': card['shortUrl'], 'ext': card['id']}

    def create(self, note, ctx):
        card = self._call('POST', '/cards', {
            'idList': self.list, 'pos': 'top', 'name': ctx['title'],
            'desc': self.description(note, ctx)})
        return self._ticket(card)

    def find(self, note_id):
        """The marker in a card's description. Read off the board's cards rather
        than Trello's search, which lags behind a card made a moment ago."""
        for card in self._call('GET', '/boards/%s/cards/all' % self.board,
                               {'fields': 'desc,idShort,shortUrl'}):
            if has_marker(card.get('desc'), note_id):
                return self._ticket(card)
        return None

    def status(self, ext):
        card = self._call('GET', '/cards/%s' % urllib.parse.quote(ext), {'fields': 'idList,closed'})
        return 'closed' if card.get('closed') or card.get('idList') in self.done else 'open'

    def attach(self, ticket, shots):
        for i, shot in enumerate(shots, 1):
            got = data_url(shot)
            if not got:
                continue
            ctype, data = got
            ext = {'image/jpeg': 'jpg', 'image/png': 'png', 'image/webp': 'webp'}.get(ctype, 'img')
            body, form = multipart({'name': 'Screenshot %d' % i},
                                   [('file', 'screenshot-%d.%s' % (i, ext), ctype, data)])
            self._call('POST', '/cards/%s/attachments' % ticket['ext'], body=body, ctype=form)
