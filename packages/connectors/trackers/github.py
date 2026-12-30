"""
GitHub Issues.

    GITHUB_TOKEN=github_pat_...  GITHUB_REPO=acme/web  python3 runner.py github

TOKEN SCOPE. A fine-grained token on the one repo with Issues: Read and write,
and nothing else. Not a classic `repo` token, which is read and write on
everything the account can see. Only this process ever holds it.

What a ticket is here: an issue, `#12`. Closed means `state: closed`, whether
completed or not planned, because either way nobody is going to fix the note.
No screenshots: GitHub has no public API for putting an image on an issue, so
the link back to the note is how somebody reaches them.

Written from a friend's github.py; `status` is new.
"""

import json
import os
import urllib.error
import urllib.parse
import urllib.request

from runner import has_marker

API = os.environ.get('GITHUB_API', 'https://api.github.com').rstrip('/')


class Adapter:
    name = 'github'

    def _call(self, method, path, body=None):
        data = json.dumps(body).encode('utf-8') if body is not None else None
        req = urllib.request.Request(API + path, data=data, method=method)
        req.add_header('Accept', 'application/vnd.github+json')
        req.add_header('X-GitHub-Api-Version', '2022-11-28')
        req.add_header('Authorization', 'Bearer ' + self.token)
        req.add_header('User-Agent', 'notefix-connector')
        if data is not None:
            req.add_header('Content-Type', 'application/json')
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read().decode('utf-8') or '{}')
        except urllib.error.HTTPError as e:
            try:
                detail = json.loads(e.read().decode('utf-8')).get('message', '')
            except Exception:
                detail = ''
            # GitHub answers 404, not 403, for a repo the token cannot see. Say
            # both, rather than send somebody to check a repo name that was right.
            if e.code == 404:
                raise RuntimeError('GitHub says 404 for %s: the repo does not exist, or '
                                   'the token cannot see it. %s' % (path, detail))
            if e.code == 401:
                raise RuntimeError('GitHub rejected the token. %s' % detail)
            raise RuntimeError('GitHub %s on %s: %s' % (e.code, path, detail or e.reason))

    def configure(self, env=None):
        """From the environment, or from `env`: the same names, handed over by
        a server that keeps each project's settings itself."""
        get = (env if env is not None else os.environ).get
        self.token = get('GITHUB_TOKEN', '').strip()
        self.repo = get('GITHUB_REPO', '').strip().strip('/')
        self.labels = [x.strip() for x in get('GITHUB_LABELS', '').split(',')
                       if x.strip()]
        # What Settings on the page shows this is connected to.
        self.target = self.repo
        if not self.token:
            raise SystemExit('GITHUB_TOKEN is not set.')
        if self.repo.count('/') != 1:
            raise SystemExit('GITHUB_REPO must look like owner/name, got %r' % self.repo)
        # Prove the credential now, not on the first real note.
        try:
            repo = self._call('GET', '/repos/%s' % self.repo)
        except RuntimeError as e:
            raise SystemExit(str(e))
        if not repo.get('has_issues', True):
            raise SystemExit('Issues are turned off on %s.' % self.repo)
        self.target = repo.get('full_name') or self.repo
        self.url = (repo.get('html_url') or 'https://github.com/' + self.repo) + '/issues'

    def ping(self):
        """The token still works and can still see the repo, with issues on."""
        repo = self._call('GET', '/repos/%s' % self.repo)
        if not repo.get('has_issues', True):
            raise RuntimeError('Issues are turned off on %s.' % self.repo)

    def _ticket(self, issue):
        return {'ref': '#%s' % issue['number'], 'url': issue['html_url'],
                'ext': str(issue['number'])}

    def create(self, note, ctx):
        payload = {'title': ctx['title'], 'body': ctx['body']}
        if self.labels:
            payload['labels'] = self.labels
        return self._ticket(self._call('POST', '/repos/%s/issues' % self.repo, payload))

    def find(self, note_id):
        """The marker in the body, by search. Search lags a few seconds behind a
        new issue, which is survivable: the claim is still held meanwhile."""
        q = 'repo:%s is:issue "notefix:%s" in:body' % (self.repo, note_id)
        r = self._call('GET', '/search/issues?q=' + urllib.parse.quote(q, safe=''))
        for item in r.get('items') or []:
            if has_marker(item.get('body'), note_id):
                return self._ticket(item)
        return None

    def status(self, ext):
        issue = self._call('GET', '/repos/%s/issues/%s' % (self.repo, urllib.parse.quote(ext)))
        return 'closed' if issue.get('state') == 'closed' else 'open'
