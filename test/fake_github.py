"""A stand-in for api.github.com, enough for the GitHub adapter: a user, the
repositories a token can see, and issues. For tests; nothing leaves the machine."""
import base64
import hashlib
import json
import re
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = 'github_pat_good'
USER_TOKEN = 'ghu_signed_in_person'
INSTALL_TOKEN = 'ghs_installation'


class FakeGitHub:
    def __init__(self):
        self.issues = {}          # number -> {title, body, state, labels}
        self.revoked = False      # the token stops working, the way an expired one does
        # The GitHub App side: the app's public key checks its JWTs, the way
        # GitHub does, and the installations the signed-in person can reach.
        self.app_public = None    # (n, e)
        self.installs = []
        self.jwts = 0
        # Sign in with GitHub: the person's name and their addresses.
        self.person = {'login': 'olive'}
        self.emails = [{'email': 'olive@github.test', 'primary': True, 'verified': True}]
        self.lock = threading.Lock()
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def reply(self, code, obj):
                body = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def authed(self):
                if fake.revoked or self.headers.get('Authorization') not in (
                        'Bearer ' + TOKEN, 'Bearer ' + INSTALL_TOKEN, 'Bearer ' + USER_TOKEN):
                    self.reply(401, {'message': 'Bad credentials'})
                    return False
                return True

            def do_GET(self):
                if not self.authed():
                    return
                path, _, q = self.path.partition('?')
                if path == '/user':
                    return self.reply(200, fake.person)
                if path == '/user/emails':
                    return self.reply(200, fake.emails)
                if path == '/user/installations':
                    return self.reply(200, {'installations': fake.installs})
                if path == '/user/installations/42/repositories' and fake.installs:
                    return self.reply(200, {'repositories': [{'full_name': 'acme/web', 'has_issues': True}]})
                if path == '/user/repos':
                    return self.reply(200, [{'full_name': 'acme/web', 'has_issues': True},
                                            {'full_name': 'acme/old', 'has_issues': False}])
                if path == '/repos/acme/old':
                    return self.reply(200, {'full_name': 'acme/old', 'has_issues': False,
                                            'html_url': 'https://github.com/acme/old'})
                if path == '/repos/acme/web':
                    return self.reply(200, {'full_name': 'acme/web', 'has_issues': True,
                                            'html_url': 'https://github.com/acme/web'})
                m = re.match(r'^/repos/acme/web/issues/(\d+)$', path)
                if m and int(m.group(1)) in fake.issues:
                    i = fake.issues[int(m.group(1))]
                    return self.reply(200, dict(i, number=int(m.group(1))))
                if path == '/search/issues':
                    want = urllib.parse.parse_qs(q).get('q', [''])[0]
                    mk = re.search(r'"(notefix:[^"]+)"', want)
                    items = [dict(i, number=n, html_url='https://github.com/acme/web/issues/%d' % n)
                             for n, i in fake.issues.items() if mk and mk.group(1) in i['body']]
                    return self.reply(200, {'items': items})
                self.reply(404, {'message': 'Not Found'})

            def do_POST(self):
                length = int(self.headers.get('Content-Length') or 0)
                raw = self.rfile.read(length) or b'{}'
                if self.path == '/login/oauth/access_token':
                    form = urllib.parse.parse_qs(raw.decode())
                    if form.get('code') == ['gh-code'] and form.get('client_secret') == ['gh-secret']:
                        return self.reply(200, {'access_token': USER_TOKEN})
                    return self.reply(200, {'error': 'bad_verification_code'})
                if self.path == '/app/installations/42/access_tokens':
                    if not fake.good_jwt(self.headers.get('Authorization', '')[7:]):
                        return self.reply(401, {'message': 'A JSON web token could not be decoded'})
                    fake.jwts += 1
                    return self.reply(201, {'token': INSTALL_TOKEN, 'expires_at': '2099-01-01T00:00:00Z'})
                body = json.loads(raw)
                if not self.authed():
                    return
                if self.path == '/repos/acme/web/issues':
                    with fake.lock:
                        n = len(fake.issues) + 1
                        fake.issues[n] = {'title': body.get('title'), 'body': body.get('body', ''),
                                          'labels': body.get('labels', []), 'state': 'open',
                                          'html_url': 'https://github.com/acme/web/issues/%d' % n}
                    return self.reply(201, dict(fake.issues[n], number=n))
                self.reply(404, {'message': 'Not Found'})

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), H)
        self.url = 'http://127.0.0.1:%d' % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def good_jwt(self, jwt):
        """RS256 over header.body, checked with the app's public key."""
        if not self.app_public or jwt.count('.') != 2:
            return False
        head, body, sig = jwt.split('.')
        pad = lambda x: x + '=' * (-len(x) % 4)
        n, e = self.app_public
        size = (n.bit_length() + 7) // 8
        em = pow(int.from_bytes(base64.urlsafe_b64decode(pad(sig)), 'big'), e, n).to_bytes(size, 'big')
        want = bytes.fromhex('3031300d060960864801650304020105000420') + \
            hashlib.sha256((head + '.' + body).encode()).digest()
        claims = json.loads(base64.urlsafe_b64decode(pad(body)))
        return em.endswith(want) and em.startswith(b'\x00\x01\xff') and claims.get('iss') == '1234' and \
            claims['exp'] > time.time()

    def stop(self):
        self.server.shutdown()
