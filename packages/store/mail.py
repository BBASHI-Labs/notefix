"""
Sending email from the server: sign-in links, and later invitations.

Two ways, chosen at start:

  SMTP     NOTEFIX_SMTP_HOST and friends. The notifier's NOTIFY_SMTP_* are read
           too, so one set of mail settings serves both.
  outbox   no mail server set. Each message is written to <data>/outbox as a
           .eml file and one line in the log says where, so a self-hosted
           owner can still sign in the very first time, before mail is set up.

Sent on a thread, so a slow mail server never holds a page, and the time a
page takes cannot tell anybody whether an address has an account.
"""

import html
import os
import re
import smtplib
import ssl
import sys
import threading
import time
from email.message import EmailMessage
from email.utils import formataddr, make_msgid, parseaddr


# ---- what a letter looks like ---------------------------------------------------
#
# One shell for every email the server sends, because an email is often the
# first thing somebody sees of Notefix, and because mail clients are not
# browsers: tables rather than flexbox, inline styles rather than a sheet, and
# nothing that has to load. Dark mode is left to the client, which inverts a
# light letter well; `color-scheme` stops the worst of it.
#
# Every button is followed by the same link as plain text, because a mail
# client that strips buttons would otherwise leave somebody stuck.

# The mark, twice over. A picture is what mail clients draw best, so a letter
# asks for mark.png from the very server that sent it: no third party, and
# nothing of anybody else's to load. Where there is no public address to fetch
# it from, or the reader keeps images off, the same shape is drawn out of
# coloured boxes instead, and shows at once.
#
# Padding, never margin: two margins in a row with nothing between them
# collapse into one, which puts the centre of the mark near its top. Each ring
# is 4px of padding around the next, so 4 + 4 + 8 + 4 + 4 = 24 across.
BOXES = ('<td style="background:#e9a13b;border-radius:12px;padding:4px;font-size:0;line-height:0">'
         '<div style="width:8px;height:8px;padding:4px;background:#ffffff;border-radius:8px;'
         'font-size:0;line-height:0">'
         '<div style="width:8px;height:8px;background:#e9a13b;border-radius:4px;'
         'font-size:0;line-height:0">&nbsp;</div></div></td>')

WORDMARK = ('<td style="padding-left:9px;font:600 16px/1.2 -apple-system,BlinkMacSystemFont,'
            "'Segoe UI',Roboto,Helvetica,Arial,sans-serif;color:#1d1c1a;letter-spacing:-.01em\">"
            'Notefix</td>')


def mark_row(url=''):
    """The mark and the name, side by side, at the top of every letter."""
    picture = BOXES if not url else (
        '<td style="font-size:0;line-height:0"><img src="%s" width="24" height="24" alt=""'
        ' style="display:block;width:24px;height:24px;border:0;outline:none"></td>' % url)
    return ('<table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>%s%s</tr></table>'
            % (picture, WORDMARK))


FONT = ("-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif")


def letter(heading, body, action=None, fine='', preheader='', legal='', foot='', mark_url='',
           extra=''):
    """The HTML of one email. `body` is HTML paragraphs; `action` is (label,
    link) for the button; `fine` is the small print under it; `preheader` is
    the line the inbox shows beside the subject."""
    button = ''
    if action:
        label, link = action
        button = ("""
      <tr><td style="padding:26px 0 0">
        <table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>
          <td style="background:#1d1c1a;border-radius:10px">
            <a href="%(link)s" style="display:inline-block;padding:14px 26px;font:600 16px/1 %(font)s;
               color:#ffffff;text-decoration:none">%(label)s</a>
          </td>
        </tr></table>
      </td></tr>
      <tr><td style="padding:18px 0 0;font:400 13px/1.6 %(font)s;color:#8a867f">
        Or paste this into your browser:<br>
        <a href="%(link)s" style="color:#8a867f;word-break:break-all">%(link)s</a>
      </td></tr>""" % {'link': link, 'label': label, 'font': FONT})
    return """<!doctype html>
<html><head><meta charset="utf-8"><meta name="color-scheme" content="light">
<meta name="supported-color-schemes" content="light"></head>
<body style="margin:0;padding:0;background:#f7f6f4">
  <div style="display:none;font-size:1px;color:#f7f6f4;max-height:0;overflow:hidden">%(pre)s</div>
  <table role="presentation" width="100%%" cellpadding="0" cellspacing="0" border="0"
         style="background:#f7f6f4">
    <tr><td align="center" style="padding:28px 16px 40px">
      <table role="presentation" width="100%%" cellpadding="0" cellspacing="0" border="0"
             style="max-width:520px">
        <tr><td style="background:#ffffff;border:1px solid #e4e1dc;border-radius:16px;padding:30px 32px">
          <table role="presentation" width="100%%" cellpadding="0" cellspacing="0" border="0">
            <tr><td style="padding:0">%(mark)s</td></tr>
            <tr><td style="padding:22px 0 0;font:700 21px/1.3 %(font)s;color:#1d1c1a;
                letter-spacing:-.015em">%(heading)s</td></tr>
            <tr><td style="padding:10px 0 0;font:400 16px/1.6 %(font)s;color:#4a4740">%(body)s</td></tr>
            %(button)s
            %(extra)s
            %(fine)s
          </table>
        </td></tr>
        <tr><td style="padding:18px 8px 0;font:400 12px/1.6 %(font)s;color:#9a968f">
          %(foot)s
        </td></tr>
      </table>
    </td></tr>
  </table>
</body></html>""" % {
        'pre': preheader or '', 'mark': mark_row(mark_url), 'font': FONT, 'heading': heading, 'body': body,
        'button': button,
        'extra': ('<tr><td style="padding:22px 0 0">%s</td></tr>' % extra) if extra else '',
        'fine': ('<tr><td style="padding:24px 0 0;border-top:1px solid #eeebe6;margin-top:24px;'
                 'font:400 13px/1.6 %s;color:#8a867f">%s</td></tr>' % (FONT, fine)) if fine else '',
        'foot': foot or _foot(legal)}


def _foot(legal):
    """Who sent this, and where to read the small print. BBASHI only on
    notefix.app, BBASHI's own server: a server somebody else runs is theirs, and mail from it
    naming us would send their people to us. NOTEFIX_MAIL_FOOTER says who they
    are instead (plain words); without it, the line says only Notefix."""
    links = ''
    if legal:
        base = legal.rstrip('/') + '/'
        links = (' &middot; <a href="%sprivacy.html" style="color:#9a968f">Privacy</a>'
                 ' &middot; <a href="%sterms.html" style="color:#9a968f">Terms</a>' % (base, base))
    own = os.environ.get('NOTEFIX_MAIL_FOOTER', '').strip()
    if own:
        return html.escape(own[:300]) + links
    if re.match(r'^https://(www\.)?notefix\.app/', legal or ''):
        return ('Notefix by BBASHI GmbH, Chur, Switzerland &middot; '
                '<a href="mailto:contact@notefix.app" style="color:#9a968f">contact@notefix.app</a>%s' % links)
    return 'Sent by Notefix' + links


def _masked(address):
    local, _, domain = str(address or '').partition('@')
    return (local[:1] + '•••@' + domain) if domain else '•••'


def _env(name, default=''):
    v = os.environ.get('NOTEFIX_' + name)
    if v is None:
        v = os.environ.get('NOTIFY_' + name, default)
    return v.strip()


class Mailer:
    def __init__(self, data_dir):
        self.host = _env('SMTP_HOST')
        self.sender = _env('EMAIL_FROM')
        self.outbox = os.path.join(data_dir, 'outbox')
        if self.host and not self.sender:
            raise SystemExit('NOTEFIX_SMTP_HOST is set but NOTEFIX_EMAIL_FROM is not: '
                             'email needs an address to come from.')
        self.tls = _env('SMTP_TLS', 'starttls')
        if self.tls not in ('starttls', 'ssl', 'none'):
            raise SystemExit('NOTEFIX_SMTP_TLS is one of starttls, ssl, none.')
        self.port = int(_env('SMTP_PORT', '465' if self.tls == 'ssl' else '587'))
        self.user = _env('SMTP_USER')
        self.password = os.environ.get('NOTEFIX_SMTP_PASSWORD',
                                       os.environ.get('NOTIFY_SMTP_PASSWORD', ''))
        self.last = None   # the most recent message, for tests

    @property
    def real(self):
        return bool(self.host)

    def describe(self):
        return ('email through %s' % self.host) if self.real else \
               ('no mail server: email is written to %s' % self.outbox)

    def send(self, to, subject, text, html=None):
        m = EmailMessage()
        # The setting may be a bare address or "Name <address>"; either way the
        # mail says it is from Notefix.
        name, addr = parseaddr(self.sender or 'notefix@localhost')
        m['From'] = formataddr((name or 'Notefix', addr or 'notefix@localhost'))
        m['To'] = to
        m['Subject'] = subject
        m['Message-ID'] = make_msgid(domain=(parseaddr(self.sender)[1].partition('@')[2] or 'notefix.local'))
        m.set_content(text)
        if html:
            m.add_alternative(html, subtype='html')
        self.last = m
        threading.Thread(target=self._deliver, args=(m,), daemon=True).start()

    def _deliver(self, m):
        if not self.real:
            os.makedirs(self.outbox, exist_ok=True)
            path = os.path.join(self.outbox, '%d-%s.eml' % (int(time.time() * 1000), os.urandom(3).hex()))
            # Written aside and moved into place, so nobody reading the folder
            # ever finds half a message. Private, because it holds a sign-in link.
            fd = os.open(path + '.part', os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, 'wb') as f:
                f.write(bytes(m))
            os.replace(path + '.part', path)
            print('email to %s written to %s (no mail server set)' % (_masked(m['To']), path), flush=True)
            return
        try:
            if self.tls == 'ssl':
                s = smtplib.SMTP_SSL(self.host, self.port, timeout=20,
                                     context=ssl.create_default_context())
            else:
                s = smtplib.SMTP(self.host, self.port, timeout=20)
                if self.tls == 'starttls':
                    s.starttls(context=ssl.create_default_context())
            with s:
                if self.user:
                    s.login(self.user, self.password)
                s.send_message(m)
        except (OSError, smtplib.SMTPException) as e:
            # The address is somebody's; the reason is for whoever runs this.
            print('email to %s could not be sent: %s' % (_masked(m['To']), e), file=sys.stderr, flush=True)
