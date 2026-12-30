"""
Telling the store what this process is connected to, and whether it works.

    health = Health(send, every=30)
    health.add('github', 'issues', 'acme/web')
    ...
    health.trouble('github', error)     # the last try failed
    health.fine('github')               # the last try worked
    health.report()                     # every step; sends when due or changed

WHY. The page's Settings used to say "a connector is wired up", which answers
nothing anybody asks: wired to what, is it working, what happens if I want
Slack too. The store is the one thing both the page and every connector can
reach, so each connector says what it is and how it is doing, and the page reads
it back.

WHAT IS SENT, AND WHAT IS NOT. The kind (`github`), the role (`issues` or
`messages`), a target a person recognises (`acme/web`, `#design-review`), and
whether the last try worked. When it did not, a one-word CATEGORY from PROBLEMS,
never the error itself. The page is readable by anyone who can open it, and
tracker errors say things like "this token can see: Payroll 2027, Acquisition
shortlist". The full error stays in this process's log, which is where somebody
fixing it looks anyway.

STOPPED IS NOT SENT AT ALL. A process that has crashed cannot say so. It sends
`every`, and the store calls it stopped when three of those go by in silence.
A process that is stopped ON PURPOSE (Ctrl+C, `systemctl stop`) says goodbye,
and the page shows it as off rather than as something that went wrong.
"""

import logging
import re
import signal
import smtplib
import socket
import sys
import time
import urllib.error

log = logging.getLogger('notefix.health')

# What the page can say about a failure, and nothing more specific.
PROBLEMS = ('key', 'missing', 'offline', 'setup', 'other')


def problem_of(err):
    """The PROBLEMS category of an exception, or of an error message."""
    if isinstance(err, str) and err in PROBLEMS:
        return err
    if isinstance(err, smtplib.SMTPAuthenticationError):
        return 'key'
    if isinstance(err, (socket.timeout, TimeoutError, ConnectionError, smtplib.SMTPConnectError)) or \
            (isinstance(err, urllib.error.URLError) and not isinstance(err, urllib.error.HTTPError)):
        return 'offline'
    code = getattr(err, 'code', None)
    text = str(err).lower()
    if code in (401, 403) or re.search(
            r'\b(401|403)\b|rejected|bad credentials|invalid_token|unauthori[sz]ed|expired|'
            r'no_active_hooks|action_prohibited', text):
        return 'key'
    if code in (404, 410) or re.search(
            r'\b(404|410)\b|no_service|channel_not_found|does not exist|no open board|'
            r'no list called|no such|cannot see|turned off', text):
        return 'missing'
    if (isinstance(code, int) and code >= 500) or re.search(
            r'\b5\d\d\b|timed out|not answering|connection refused|temporary failure|'
            r'name or service not known|nodename nor servname', text):
        return 'offline'
    return 'other'


class Health:
    def __init__(self, send, every=30, clock=time.time):
        self.send = send
        self.every = int(every)
        self.clock = clock
        self.items = {}
        self.sent_at = None
        self.changed = True

    def add(self, kind, role, target='', url=''):
        """`url` is the connection's own board or repository, for a link in
        Settings; the store only keeps it if it is https on a known tracker."""
        self.items[kind] = {'kind': kind, 'role': role, 'target': str(target or '')[:80],
                            'url': str(url or '')[:300], 'ok': True, 'problem': ''}
        self.changed = True

    def target(self, kind, target):
        item = self.items.get(kind)
        if item is not None and item['target'] != str(target or '')[:80]:
            item['target'] = str(target or '')[:80]
            self.changed = True

    def trouble(self, kind, err):
        item = self.items.get(kind)
        if item is None:
            return
        problem = problem_of(err)
        if item['ok'] or item['problem'] != problem:
            item['ok'], item['problem'] = False, problem
            self.changed = True

    def fine(self, kind):
        item = self.items.get(kind)
        if item is not None and not item['ok']:
            item['ok'], item['problem'] = True, ''
            self.changed = True

    def bye(self):
        """Stopping on purpose: take these off the page's list."""
        if not self.items:
            return
        try:
            self.send({'every': self.every, 'items': list(self.items.values()), 'bye': True})
        except Exception as e:
            log.debug('could not say goodbye to the store (%s)', e)

    def report(self, force=False):
        """Send if something changed, or it is time to say "still here". A store
        that cannot be reached is not this process's problem to report: the
        queue read has already said so in the log."""
        if not self.items:
            return False
        now = self.clock()
        due = self.sent_at is None or now - self.sent_at >= self.every
        if not (force or self.changed or due):
            return False
        try:
            self.send({'every': self.every, 'items': list(self.items.values())})
        except Exception as e:
            log.debug('could not report health to the store (%s)', e)
            return False
        self.sent_at = now
        self.changed = False
        return True


def run_until_stopped(step, poll, health):
    """`step()` every `poll` seconds until Ctrl+C or SIGTERM, which is how
    systemd and Docker stop a service, and then say goodbye."""
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        while True:
            step()
            time.sleep(poll)
    except (KeyboardInterrupt, SystemExit):
        if health:
            health.bye()
        log.info('stopped')
