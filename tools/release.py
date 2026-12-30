#!/usr/bin/env python3
"""
Build the thing behind the "Get Notefix" button.

    python3 tools/release.py            -> dist/notefix-0.1.0.zip
    python3 tools/release.py 0.2.0      -> and stamps that version everywhere

WHY A ZIP AND NOT A PACKAGE MANAGER. The layer has no dependencies and no build
step, and that is not an accident: it is the file people drop into a page they
do not control. A package manager is a toolchain, and the moment this needs one
it stops being droppable. More practically, any site with a Content Security
Policy has to serve these files from its own origin anyway, so the install is
"copy a folder" whatever we ship it as. A zip is the honest shape of that.

An npm package is worth adding later for teams who already have a build. It
would contain the same four files.

WHAT IS IN IT is deliberately small: the four files you copy, the store if you
want shared notes, and two documents. Everything else in this repository is the
harness, the demo apps and the tests, none of which anybody installing this
needs and all of which would invite the question "so which of these do I copy?"
"""

import os
import re
import shutil
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DIST = os.path.join(ROOT, 'dist')

# Where the version lives in the source. The loader is the authority, because
# it is the file that stamps the others, and a version that disagreed with the
# stamp would be worse than no version at all.
LOADER = os.path.join(ROOT, 'packages', 'embed', 'notefix-embed.js')
VERSION_RE = re.compile(r"(var VERSION = ')([0-9]+\.[0-9]+\.[0-9]+)(')")


def current_version():
    with open(LOADER, encoding='utf-8') as f:
        m = VERSION_RE.search(f.read())
    if not m:
        sys.exit('Could not find VERSION in notefix-embed.js')
    return m.group(2)


def set_version(v):
    with open(LOADER, encoding='utf-8') as f:
        src = f.read()
    with open(LOADER, 'w', encoding='utf-8') as f:
        f.write(VERSION_RE.sub(lambda m: m.group(1) + v + m.group(3), src))


# (source, path inside the zip). The four files land in one folder on purpose:
# the loader resolves everything against its own address, so "copy this folder"
# is the whole instruction and there is no path to configure.
FILES = [
    ('packages/embed/notefix-embed.js',  'notefix/notefix-embed.js'),
    ('packages/embed/notefix-embed.css', 'notefix/notefix-embed.css'),
    ('packages/layer/notefix.js',        'notefix/notefix.js'),
    ('packages/layer/notefix.css',       'notefix/notefix.css'),
    ('packages/store/server.py',          'server/server.py'),
    ('packages/store/db.py',              'server/db.py'),
    ('packages/store/accounts.py',        'server/accounts.py'),
    ('packages/store/dashboard.py',       'server/dashboard.py'),
    ('packages/store/mail.py',            'server/mail.py'),
    ('packages/store/mark.png',           'server/mark.png'),
    ('packages/store/projectapi.py',      'server/projectapi.py'),
    # The server hands out the tag and the layer too (/v1/), so the Docker
    # image, built from this folder alone, needs its own copy.
    ('packages/embed/notefix-embed.js',  'server/embed/notefix-embed.js'),
    ('packages/embed/notefix-embed.css', 'server/embed/notefix-embed.css'),
    ('packages/layer/notefix.js',        'server/embed/notefix.js'),
    ('packages/layer/notefix.css',       'server/embed/notefix.css'),
    ('packages/store/legs.py',            'server/legs.py'),
    ('packages/store/vault.py',           'server/vault.py'),
    ('packages/store/oauth.py',           'server/oauth.py'),
    ('packages/store/connections.py',     'server/connections.py'),
    # Trackers connected in the dashboard run inside the server, so the image
    # carries the same adapters the standalone connectors use.
    ('packages/connectors/runner.py',     'server/connectors/runner.py'),
    ('packages/connectors/health.py',     'server/connectors/health.py'),
    ('packages/connectors/notify.py',     'server/connectors/notify.py'),
    ('packages/connectors/trackers/__init__.py', 'server/connectors/trackers/__init__.py'),
    ('packages/connectors/trackers/github.py',   'server/connectors/trackers/github.py'),
    ('packages/connectors/trackers/jira.py',     'server/connectors/trackers/jira.py'),
    ('packages/connectors/trackers/trello.py',   'server/connectors/trackers/trello.py'),
    ('packages/connectors/trackers/agent.py',    'server/connectors/trackers/agent.py'),
    ('packages/store/Dockerfile',         'server/Dockerfile'),
    ('packages/store/README.md',          'server/README.md'),
    ('packages/connectors/runner.py',     'connectors/runner.py'),
    ('packages/connectors/notify.py',     'connectors/notify.py'),
    ('packages/connectors/health.py',     'connectors/health.py'),
    ('packages/connectors/trackers/__init__.py', 'connectors/trackers/__init__.py'),
    ('packages/connectors/trackers/github.py',   'connectors/trackers/github.py'),
    ('packages/connectors/trackers/jira.py',     'connectors/trackers/jira.py'),
    ('packages/connectors/trackers/trello.py',   'connectors/trackers/trello.py'),
    ('packages/connectors/trackers/agent.py',    'connectors/trackers/agent.py'),
    ('packages/connectors/agents/to-worker.py',  'connectors/agents/to-worker.py'),
    ('packages/connectors/agents/worker.py',     'connectors/agents/worker.py'),
    ('packages/connectors/agents/to-webhook.py', 'connectors/agents/to-webhook.py'),
    ('packages/connectors/README.md',     'connectors/README.md'),
]

# Rendered with {{VERSION}} filled in.
TEMPLATED = [
    ('packages/release/README.md',  'README.md'),
    ('packages/release/INSTALL.md', 'INSTALL.md'),
]

# The licence lives in LICENSE at the top of the repository, and is read at
# build time. See the note where it is written into the archive.


def main():
    version = sys.argv[1] if len(sys.argv) > 1 else current_version()
    if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version):
        sys.exit('Version must look like 1.2.3, got %r' % version)

    if version != current_version():
        set_version(version)
        print('  stamped notefix-embed.js at %s' % version)

    stage = os.path.join(DIST, 'notefix-%s' % version)
    if os.path.exists(stage):
        shutil.rmtree(stage)
    os.makedirs(stage)

    for src, dest in FILES:
        full = os.path.join(ROOT, src)
        if not os.path.exists(full):
            sys.exit('Missing %s' % src)
        out = os.path.join(stage, dest)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        shutil.copy2(full, out)

    for src, dest in TEMPLATED:
        with open(os.path.join(ROOT, src), encoding='utf-8') as f:
            text = f.read().replace('{{VERSION}}', version)
        with open(os.path.join(stage, dest), 'w', encoding='utf-8') as f:
            f.write(text)

    # The licence is a file in the repository now, not a string in here. It was
    # generated, and what it generated was a placeholder saying that nobody
    # receiving the archive had permission to use it -- which is a sentence that
    # ships, quietly, in every build made before somebody remembers. A real file
    # that has to be edited on purpose cannot be forgotten in the same way, and
    # the version line is stamped in rather than the whole document being made
    # up from a template.
    with open(os.path.join(ROOT, 'LICENSE'), encoding='utf-8') as f:
        licence = f.read()
    if 'PLACEHOLDER' in licence:
        raise SystemExit('LICENSE is still a placeholder; a release cannot ship without one.')
    with open(os.path.join(stage, 'LICENSE'), 'w', encoding='utf-8') as f:
        f.write(licence.replace('Notefix\n', 'Notefix %s\n' % version, 1))

    with open(os.path.join(stage, 'VERSION'), 'w', encoding='utf-8') as f:
        f.write(version + '\n')

    # Zipped with the version folder at the top, so unzipping into Downloads
    # does not scatter eight files across it.
    zip_path = os.path.join(DIST, 'notefix-%s.zip' % version)
    if os.path.exists(zip_path):
        os.remove(zip_path)
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as z:
        for folder, _, names in os.walk(stage):
            for name in sorted(names):
                full = os.path.join(folder, name)
                z.write(full, os.path.relpath(full, DIST))

    # A stable name for the website to link to, so the download URL does not
    # have to change on every release.
    latest = os.path.join(DIST, 'notefix-latest.zip')
    shutil.copy2(zip_path, latest)

    size = os.path.getsize(zip_path)
    print('\n  dist/notefix-%s.zip   %.0f KB' % (version, size / 1024.0))
    print('  dist/notefix-latest.zip   (same file, stable name)\n')
    with zipfile.ZipFile(zip_path) as z:
        for n in sorted(z.namelist()):
            print('    %-46s %6d' % (n, z.getinfo(n).file_size))
    print()


if __name__ == '__main__':
    main()
