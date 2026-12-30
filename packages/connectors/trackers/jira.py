"""
Jira Cloud.

    JIRA_SITE=https://acme.atlassian.net  JIRA_EMAIL=you@acme.com  JIRA_TOKEN=...
    JIRA_PROJECT=WEB  python3 runner.py jira

THE TOKEN. id.atlassian.com, Security, Create API token (the plain kind, not
"with scopes"). It acts as the account whose email goes with it, so in real use
make that an account with access to the one project.

What a ticket is here: an issue, `WEB-12`, of JIRA_ISSUE_TYPE (Bug if the
project has it, else Task), labelled `notefix`. Closed means its status is in
the DONE CATEGORY. Every Jira workflow names its columns differently, Done,
Shipped, Closed, Won't do, but each status belongs to one of three categories,
so this needs no configuration. JIRA_SPRINT=active also puts new issues in the
board's current sprint, so they show on a Scrum board rather than only in the
backlog. Screenshots on the note are attached.

SIGNED IN INSTEAD. Connected from the Notefix dashboard with Atlassian's
sign-in, there is no email and API token: the server hands over JIRA_CLOUD_ID
and JIRA_ACCESS (a token it keeps fresh), and calls go through
api.atlassian.com for that site. JIRA_SITE is still the site's own address,
for the links on tickets.

THE DESCRIPTION IS NOT MARKDOWN. Jira's v3 API takes Atlassian Document
Format, a JSON tree; send Markdown and the ticket shows literal asterisks. So
`document()` builds the tree from the same parts the other trackers use.
"""

import base64
import json
import logging
import os
import urllib.error
import urllib.parse
import urllib.request

from runner import has_marker
from trackers.trello import data_url, multipart

LABEL = 'notefix'
log = logging.getLogger('notefix.runner')


# ---- Atlassian Document Format ---------------------------------------------

def text(s, *marks):
    """A text node. ADF refuses an empty one, so callers skip empty strings."""
    node = {'type': 'text', 'text': s}
    if marks:
        node['marks'] = list(marks)
    return node


def para(*content):
    return {'type': 'paragraph', 'content': [c for c in content if c]}


def bullets(items):
    return {'type': 'bulletList',
            'content': [{'type': 'listItem', 'content': [para(*item)]} for item in items]}


def document(note, ctx):
    words = (note.get('text') or '').strip()
    body = []
    if words:
        for block in words.split('\n\n'):
            lines = [l for l in block.split('\n')]
            inline = []
            for i, line in enumerate(lines):
                if i:
                    inline.append({'type': 'hardBreak'})
                if line:
                    inline.append(text(line))
            if any(n['type'] == 'text' for n in inline):
                body.append(para(*inline))
    else:
        body.append(para(text('(No words, see the drawing on the note.)', {'type': 'em'})))

    facts = [(k, str(v)) for k, v in ctx.get('facts') or [] if str(v)]
    if facts:
        body.append(bullets([[text(k + ': ', {'type': 'strong'}), text(v)] for k, v in facts]))
    if ctx.get('link'):
        body.append(para(text('Open this note on the page',
                              {'type': 'link', 'attrs': {'href': ctx['link']}})))
    dev = [(k, str(v)) for k, v in ctx.get('dev_facts') or [] if str(v)]
    if dev:
        body.append({'type': 'rule'})
        body.append(para(text('For developers', {'type': 'strong'})))
        body.append(bullets([[text(k + ': '), text(v, {'type': 'code'})] for k, v in dev]))
    body.append(para(text('notefix:%s' % note.get('id'), {'type': 'textColor',
                                                            'attrs': {'color': '#97a0af'}})))
    return {'type': 'doc', 'version': 1, 'content': body}


class Adapter:
    name = 'jira'

    def _call(self, method, path, body=None, raw=None, ctype=None, extra=None):
        data = raw if raw is not None else (json.dumps(body).encode('utf-8') if body is not None else None)
        req = urllib.request.Request((getattr(self, 'base', '') or self.site) + path, data=data, method=method)
        if getattr(self, 'bearer', ''):
            req.add_header('Authorization', 'Bearer ' + self.bearer)
        else:
            req.add_header('Authorization', 'Basic ' + base64.b64encode(
                ('%s:%s' % (self.email, self.token)).encode('utf-8')).decode('ascii'))
        req.add_header('Accept', 'application/json')
        if data is not None:
            req.add_header('Content-Type', ctype or 'application/json')
        for k, v in (extra or {}).items():
            req.add_header(k, v)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                raw_out = r.read().decode('utf-8')
                return json.loads(raw_out) if raw_out.strip() else {}
        except urllib.error.HTTPError as e:
            detail = e.read().decode('utf-8', 'replace')
            try:
                j = json.loads(detail)
                detail = '; '.join(j.get('errorMessages') or []) or json.dumps(j.get('errors') or j)
            except ValueError:
                detail = detail[:200]
            if e.code == 401:
                if getattr(self, 'bearer', ''):
                    raise RuntimeError('Jira rejected the sign-in (%s). Reconnect Jira.' % detail)
                raise RuntimeError('Jira rejected the email and token (%s). A token '
                                   'with an expiry stops working when it expires.' % detail)
            raise RuntimeError('Jira %s on %s: %s' % (e.code, path, detail))

    def configure(self, env=None):
        """From the environment, or from `env` (the same names, from a server)."""
        env = (env if env is not None else os.environ).get
        self.site = env('JIRA_SITE', '').strip().rstrip('/')
        self.email = env('JIRA_EMAIL', '').strip()
        self.token = env('JIRA_TOKEN', '').strip()
        cloud = env('JIRA_CLOUD_ID', '').strip()
        self.bearer = env('JIRA_ACCESS', '').strip() if cloud else ''
        self.base = ('%s/ex/jira/%s' % (env('JIRA_API_ROOT', 'https://api.atlassian.com').rstrip('/'),
                                        urllib.parse.quote(cloud))) if cloud else ''
        self.project = env('JIRA_PROJECT', '').strip().upper()
        self.labels = [LABEL] + [x.strip().replace(' ', '-') for x in
                                 env('JIRA_LABELS', '').split(',') if x.strip()]
        self.sprint = env('JIRA_SPRINT', '').strip().lower()
        self.target = '%s · %s' % (urllib.parse.urlsplit(self.site).hostname or self.site, self.project)
        self.url = '%s/browse/%s' % (self.site, self.project)
        if not self.site.startswith('https://'):
            raise SystemExit('JIRA_SITE must be the https address, like https://acme.atlassian.net')
        if not self.project or not (self.bearer or (self.email and self.token)):
            raise SystemExit('JIRA_EMAIL, JIRA_TOKEN and JIRA_PROJECT are all needed.')
        try:
            self._call('GET', '/rest/api/3/myself')
            self._call('GET', '/rest/api/3/project/%s' % urllib.parse.quote(self.project))
            meta = self._call('GET', '/rest/api/3/issue/createmeta/%s/issuetypes'
                              % urllib.parse.quote(self.project))
        except RuntimeError as e:
            raise SystemExit(str(e))
        names = [t['name'] for t in meta.get('issueTypes', meta.get('values', []))
                 if not t.get('subtask')]
        want = env('JIRA_ISSUE_TYPE', '').strip()
        if want:
            found = [n for n in names if n.lower() == want.lower()]
            if not found:
                raise SystemExit('No issue type %r in %s. It has: %s'
                                 % (want, self.project, ', '.join(names)))
            self.issue_type = found[0]
        else:
            self.issue_type = next((n for n in names if n.lower() == 'bug'),
                                   next((n for n in names if n.lower() == 'task'), names[0] if names else 'Task'))

    def ping(self):
        """The token still works and the project is still there."""
        self._call('GET', '/rest/api/3/project/%s' % urllib.parse.quote(self.project))

    def _ticket(self, key):
        return {'ref': key, 'url': '%s/browse/%s' % (self.site, key), 'ext': key}

    def create(self, note, ctx):
        issue = self._call('POST', '/rest/api/3/issue', {'fields': {
            'project': {'key': self.project},
            'issuetype': {'name': self.issue_type},
            'summary': ctx['title'],
            'description': document(note, ctx),
            'labels': self.labels}})
        if self.sprint == 'active':
            self._into_sprint(issue['key'])
        return self._ticket(issue['key'])

    def _into_sprint(self, key):
        """Best effort. A Kanban board has no sprint, and an issue in the backlog
        is still filed; say so and carry on."""
        try:
            boards = self._call('GET', '/rest/agile/1.0/board?projectKeyOrId=%s'
                                % urllib.parse.quote(self.project)).get('values') or []
            for board in boards:
                sprints = self._call('GET', '/rest/agile/1.0/board/%s/sprint?state=active'
                                     % board['id']).get('values') or []
                if sprints:
                    self._call('POST', '/rest/agile/1.0/sprint/%s/issue' % sprints[0]['id'],
                               {'issues': [key]})
                    return
            log.info('%s is in the backlog: %s has no active sprint', key, self.project)
        except RuntimeError as e:
            log.warning('%s is in the backlog: could not add it to the sprint (%s)', key, e)

    def find(self, note_id):
        """Recent `notefix` issues in the project, and the marker in their
        description. Search can lag a new issue by a few seconds; the claim is
        still held meanwhile."""
        r = self._call('POST', '/rest/api/3/search/jql', {
            'jql': 'project = "%s" AND labels = %s AND created >= -3d ORDER BY created DESC'
                   % (self.project, LABEL),
            'fields': ['description'], 'maxResults': 100})
        for issue in r.get('issues') or []:
            desc = (issue.get('fields') or {}).get('description')
            if has_marker(json.dumps(desc), note_id):
                return self._ticket(issue['key'])
        return None

    def status(self, ext):
        issue = self._call('GET', '/rest/api/3/issue/%s?fields=status' % urllib.parse.quote(ext))
        cat = (((issue.get('fields') or {}).get('status') or {}).get('statusCategory') or {}).get('key')
        return 'closed' if cat == 'done' else 'open'

    def attach(self, ticket, shots):
        files = []
        for i, shot in enumerate(shots, 1):
            got = data_url(shot)
            if got:
                ctype, data = got
                ext = {'image/jpeg': 'jpg', 'image/png': 'png', 'image/webp': 'webp'}.get(ctype, 'img')
                files.append(('file', 'screenshot-%d.%s' % (i, ext), ctype, data))
        if files:
            body, form = multipart({}, files)
            self._call('POST', '/rest/api/3/issue/%s/attachments' % urllib.parse.quote(ticket['ext']),
                       raw=body, ctype=form, extra={'X-Atlassian-Token': 'no-check'})
