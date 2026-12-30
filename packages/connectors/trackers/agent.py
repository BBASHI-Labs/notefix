"""
An agent: a note raised is handed to a program you choose, which passes it on
to wherever your agent works (its chat channel, its inbox, its queue).

    AGENT_COMMAND=/opt/notefix/connectors/agents/to-worker.py  AGENT_NAME=Claude  python3 runner.py agent

Two such programs come with it, in ../agents: to-worker.py, for Claude Code, Codex
or any agent started with a command, and to-webhook.py, for a web address.

THE COMMAND gets the ticket body on stdin (the same Markdown GitHub gets: the
note's words, where it was said, the element, the link back, the marker) and
the note in NOTEFIX_NOTE_ID, NOTEFIX_TITLE and NOTEFIX_LINK. It prints one id
for what it made, a message or an issue in the agent's own system, and exits 0.
Anything else is a failure, retried like a tracker that is down.

It runs with this connector's environment, minus NOTEFIX_SECRET: the key it
needs to reach the agent belongs in the same settings file; the store's secret
is not its business.

CLOSING. Unlike a tracker, there is nothing here to look at again, so `status`
always says open and the agent closes the note itself when the work is merged:

    POST <store>/<board>/notes/<id>/done   {"by": "Claude"}   (with the secret)

Closed under the agent's own name, which is not this connector's, so the check
leaves it closed rather than reopening it.

NO `find`. An agent's inbox cannot be searched for the marker, so a connector
killed between handing a note over and reporting back hands it over again on
restart. The agent sees the same note id twice, and its instructions say so.
"""

import os
import re
import subprocess

ID_RE = re.compile(r'^[A-Za-z0-9_.:#-]{1,64}$')


class Adapter:
    name = 'agent'

    def configure(self, env=None):
        get = (env if env is not None else os.environ).get
        self.command = get('AGENT_COMMAND', '').strip()
        # What Settings on the page shows this is connected to.
        self.target = get('AGENT_NAME', '').strip()[:40] or 'an agent'
        self.timeout = int(get('AGENT_TIMEOUT', '120'))
        if not self.command:
            raise SystemExit('AGENT_COMMAND is not set.')
        if not (os.path.isfile(self.command) and os.access(self.command, os.X_OK)):
            raise SystemExit('AGENT_COMMAND %r is not a program this user can run.' % self.command)

    def create(self, note, ctx):
        env = {k: v for k, v in os.environ.items() if k != 'NOTEFIX_SECRET'}
        env.update(NOTEFIX_NOTE_ID=str(note.get('id') or ''), NOTEFIX_TITLE=ctx['title'],
                   NOTEFIX_LINK=ctx['link'])
        try:
            run = subprocess.run([self.command], input=ctx['body'], env=env, capture_output=True,
                                 text=True, timeout=self.timeout)
        except subprocess.TimeoutExpired:
            raise RuntimeError('AGENT_COMMAND took longer than %ds' % self.timeout)
        if run.returncode != 0:
            raise RuntimeError('AGENT_COMMAND exited %d: %s'
                               % (run.returncode, (run.stderr or run.stdout).strip()[-300:]))
        out = run.stdout.strip().splitlines()
        made = out[-1].strip() if out else ''
        if not ID_RE.match(made):
            raise RuntimeError('AGENT_COMMAND should print one id (letters, digits, - _ . : #), '
                               'got %r' % made[:80])
        # What the note shows: who has it, and a short form of the id.
        return {'ref': '%s %s' % (self.target, made[:8]), 'ext': made}

    def status(self, ext):
        return 'open'
