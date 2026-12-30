#!/usr/bin/env python3
"""
Run the whole thing locally: both harness frames, both demo prototypes, the
layer, and the note store.

    python3 dev.py            # http://127.0.0.1:8820
    python3 dev.py 9000

    /mobile/            the phone frame    -> examples/mobile-app in a phone
    /desktop/           the device frame   -> examples/desktop-app in a phone,
                                              a tablet or a browser
    /apps/mobile/…      the mobile prototype, as the iframe asks for it
    /apps/desktop/…     the desktop prototype
    /notefix/…         the layer
    /shells/…           the device shells, shared by both frames
    /api/<board>        the note store, one board per frame
    /site/              the explainer site, for somebody who has not seen it
    /download/          the release zip, once tools/release.py has built one
    /embed/             the in-page build: Notefix ON a page, with no frame

SAME ORIGIN IS NOT OPTIONAL. The layer reads the prototype's scroll position out
of the iframe to anchor a mark to the content it was drawn over; across origins
that read throws and every mark silently falls back to being fixed. So one
server holds all of it, which is also how it deploys.

The store runs as a real separate service on a loopback port and everything
under /api is proxied to it, the same shape nginx has in production, rather
than being imported and called in-process, which would work here and hide the
one thing a deployment has to get right.

NO CACHING, ANYWHERE. A stale layer served against a fresh page looks exactly
like a bug in the prototype, and a dev server is where that is most confusing.
Production gives content-hashed assets `immutable` and everything else
`no-cache`; see the playbook.
"""
import http.server
import json
import os
import socketserver
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8820
STORE_PORT = int(os.environ.get('NOTEFIX_STORE_PORT', '8821'))

# WHICH BUILD is being reviewed. Every note is stamped with this, so a note that
# comes back marked done can be checked against the code that was actually
# running when somebody objected to it. A deploy id from CI in production; the
# working tree's commit here, with `-dirty` when it has been edited, because a
# note taken against uncommitted work is exactly the one nobody can reproduce.
_BUILD_CACHE = [0.0, 'unknown']


def _build_id():
    """Asked on every page load, not once at startup.

    Computing this once is what a real deploy does and it is wrong here: the
    tree changes under a dev server that is still running, so a note taken after
    a commit would wear the id of the code from before it. That is the exact
    failure this field exists to prevent, and a stamp that is confidently wrong
    is worse than no stamp at all.

    Cached for a couple of seconds so a page with a few requests on it does not
    shell out to git for each one."""
    now = time.time()
    if now - _BUILD_CACHE[0] < 2.0:
        return _BUILD_CACHE[1]
    val = 'unknown'
    try:
        out = subprocess.run(['git', 'describe', '--always', '--dirty', '--abbrev=7'],
                             cwd=HERE, capture_output=True, text=True, timeout=5)
        if out.returncode == 0 and out.stdout.strip():
            val = out.stdout.strip()
    except Exception:
        pass
    _BUILD_CACHE[0], _BUILD_CACHE[1] = now, val
    return val

# URL prefix -> directory on disk. Longest prefix wins, so /apps/mobile beats
# nothing else by accident.
MOUNTS = [
    ('/notefix/',     os.path.join(HERE, 'packages', 'layer')),
    ('/shells/',       os.path.join(HERE, 'packages', 'harness', 'shells')),
    ('/apps/mobile/',  os.path.join(HERE, 'examples', 'mobile-app')),
    ('/apps/desktop/', os.path.join(HERE, 'examples', 'desktop-app')),
    ('/mobile/',       os.path.join(HERE, 'packages', 'harness', 'frames', 'mobile')),
    ('/desktop/',      os.path.join(HERE, 'packages', 'harness', 'frames', 'desktop')),
    ('/site/',         os.path.join(HERE, 'site')),
    # What the "Get Notefix" button hands over. Built by tools/release.py.
    ('/download/',     os.path.join(HERE, 'dist')),
    # The embed pretends to be what a self-hosted install actually is: all four
    # files sitting in ONE directory on the host's own origin. They live in two
    # directories here, so this mount tries both and the loader's "resolve
    # everything against my own src" stays true.
    ('/embed/',        (os.path.join(HERE, 'packages', 'embed'),
                        os.path.join(HERE, 'packages', 'layer'))),
]

# Served from the root here because they are served from the root in
# production. See the note where these are looked up.
ROOT_FILES = {
    '/favicon.svg':          os.path.join(HERE, 'site', 'favicon.svg'),
    '/favicon-32.png':       os.path.join(HERE, 'site', 'favicon-32.png'),
    '/apple-touch-icon.png': os.path.join(HERE, 'site', 'apple-touch-icon.png'),
}

INDEX = '''<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<title>Notefix, demos</title>
<style>
 body{background:#14171B;color:#C9CDD2;font:400 15px/1.6 Inter,system-ui,sans-serif;
      display:grid;place-items:center;height:100vh;margin:0}
 .box{max-width:520px;padding:0 24px}
 h1{color:#fff;font-size:22px;letter-spacing:-.4px;margin:0 0 6px}
 p{color:#8B9096;font-size:13.5px;margin:0 0 22px}
 a{display:block;padding:15px 18px;margin-bottom:10px;border-radius:12px;
   background:#1D2126;border:1.5px solid #2C3238;color:#fff;text-decoration:none}
 a:hover{border-color:#3a424a}
 a span{display:block;color:#8B9096;font-size:12.5px;font-weight:400;margin-top:3px}
 b{font-weight:600;font-size:14px}
</style></head><body><div class="box">
<h1>Notefix</h1>
<p>A review layer you drop on top of a page. Two demos, two frames, one layer.</p>
<a href="/site/"><b>What this is</b><span>The explainer, for somebody who has not seen it before.</span></a>
<a href="/mobile/"><b>Kite, phone</b><span>A phone app in a phone. Pins, ink, cards, the drawer.</span></a>
<a href="/desktop/"><b>Atlas, any device</b><span>A responsive app in a phone, a tablet or a browser.</span></a>
</div></body></html>
'''


class Handler(http.server.SimpleHTTPRequestHandler):
    # Quieter: one line per request is enough, and the favicon 404s are noise.
    def log_message(self, fmt, *args):
        if '/favicon.ico' not in self.path:
            sys.stderr.write('%s\n' % (fmt % args))

    def do_GET(self):
        if self.path.split('?')[0] in ('/', '/index.html'):
            body = INDEX.encode('utf-8')
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(body)
            return
        if self.path.startswith('/api/'):
            self._proxy('GET')
            return
        if self.path.split('?')[0] == '/build.json':
            self._json({'build': _build_id()})
            return
        super().do_GET()

    def do_POST(self):
        if self.path.startswith('/api/'):
            self._proxy('POST')
            return
        self.send_error(405)

    def do_OPTIONS(self):
        if self.path.startswith('/api/'):
            self._proxy('OPTIONS')
            return
        self.send_error(405)

    def _json(self, obj):
        body = json.dumps(obj).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def _proxy(self, method):
        """Strip /api and hand it to the store, the same rewrite nginx does."""
        target = 'http://127.0.0.1:%d%s' % (STORE_PORT, self.path[4:] or '/')
        data = None
        if method == 'POST':
            try:
                n = int(self.headers.get('Content-Length') or 0)
            except ValueError:
                n = 0
            data = self.rfile.read(n) if n > 0 else b''
        req = urllib.request.Request(target, data=data, method=method)
        if self.headers.get('Content-Type'):
            req.add_header('Content-Type', self.headers['Content-Type'])
        # The connector endpoints check it, as they would behind nginx.
        if self.headers.get('Authorization'):
            req.add_header('Authorization', self.headers['Authorization'])
        try:
            with urllib.request.urlopen(req, timeout=10) as r:
                body, status, ctype = r.read(), r.status, r.headers.get('Content-Type', 'application/json')
        except urllib.error.HTTPError as e:
            body, status, ctype = e.read(), e.code, e.headers.get('Content-Type', 'application/json')
        except Exception as e:
            body = ('{"ok":false,"error":"store unreachable: %s"}' % e).encode('utf-8')
            status, ctype = 502, 'application/json'
        self.send_response(status)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def translate_path(self, path):
        path = path.split('?')[0].split('#')[0]
        # The mark, at the ROOT, the way nginx serves it in production, where
        # the site IS the root rather than a folder under it. The demo pages
        # ask for /favicon.svg because that is where it lives once deployed;
        # without this the same markup is right in production and a 404 here,
        # and the only place you would see it is a grey letter in the tab on
        # your own machine. Mirroring production costs three lines and saves
        # remembering a difference. Not a MOUNTS entry: those name directories
        # and treat an empty remainder as index.html.
        if path in ROOT_FILES:
            return ROOT_FILES[path]

        for prefix, root in MOUNTS:
            if path.startswith(prefix):
                rest = path[len(prefix):]
                if rest in ('', '/'):
                    rest = 'index.html'
                # No climbing out of the mount.
                parts = [p for p in rest.split('/') if p not in ('', '.', '..')]
                # A mount may name more than one directory, first hit wins.
                roots = root if isinstance(root, tuple) else (root,)
                for r in roots:
                    cand = os.path.join(r, *parts)
                    if os.path.exists(cand):
                        return cand
                return os.path.join(roots[0], *parts)
        return os.path.join(HERE, '_nothing_here')

    def end_headers(self):
        # See the module docstring: a stale layer against a fresh page is the
        # single most misleading failure this project has.
        if 'Cache-Control' not in self._headers_buffer_names():
            self.send_header('Cache-Control', 'no-store')
        super().end_headers()

    def _headers_buffer_names(self):
        out = []
        for raw in getattr(self, '_headers_buffer', []) or []:
            line = raw.decode('latin-1', 'replace')
            if ':' in line:
                out.append(line.split(':', 1)[0])
        return out


def start_store():
    data = os.path.join(HERE, '.dev-notes')
    os.makedirs(data, exist_ok=True)
    os.environ.setdefault('NOTES_DATA', data)
    os.environ.setdefault('NOTES_PORT', str(STORE_PORT))
    os.environ.setdefault('NOTES_BOARDS', 'mobile,desktop,embed')
    os.environ.setdefault('NOTEFIX_SIGNUP', 'open')        # this machine only
    sys.path.insert(0, os.path.join(HERE, 'packages', 'store'))
    import server                                    # noqa: E402
    def run():
        # A thread that raises SystemExit dies without a word, and the page
        # then shows "store unreachable" with nothing to say why.
        try:
            server.main()
        except SystemExit as e:
            print('\n  THE STORE DID NOT START: %s\n' % e, flush=True)
    t = threading.Thread(target=run, daemon=True)
    t.start()
    return data


class Server(socketserver.ThreadingTCPServer):
    # Threaded on purpose. One in-flight request against /api blocks every
    # other on a single-threaded server, and the symptom is a second browser
    # that never finishes loading the page.
    allow_reuse_address = True
    daemon_threads = True


if __name__ == '__main__':
    data = start_store()
    print('\n  Notefix dev server')
    print('  ───────────────────')
    print('  http://127.0.0.1:%d/           both demos' % PORT)
    print('  http://127.0.0.1:%d/mobile/    Kite in a phone' % PORT)
    print('  http://127.0.0.1:%d/desktop/   Atlas in a browser' % PORT)
    print('  notes in %s' % data)
    print('  build    %s\n' % _build_id())
    Server(('127.0.0.1', PORT), Handler).serve_forever()
