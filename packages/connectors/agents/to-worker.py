#!/usr/bin/env python3
"""
Hand a note to worker.py: an AGENT_COMMAND that puts it in a folder and returns
at once, because a coding agent takes minutes and the connector does not wait.

    AGENT_COMMAND=/opt/notefix/connectors/agents/to-worker.py
    AGENT_INBOX=/var/lib/notefix-agent

The folder is all the two share. The connector holds the store's secret and
worker.py runs the agent, so they should be two different users.
"""

import json
import os
import re
import sys
import tempfile


def main():
    inbox = os.environ.get('AGENT_INBOX', '/var/lib/notefix-agent')
    note_id = os.environ.get('NOTEFIX_NOTE_ID', '')
    if not re.match(r'^[A-Za-z0-9_.:-]{1,64}$', note_id):
        sys.exit('NOTEFIX_NOTE_ID is missing or not an id')
    note = {'id': note_id, 'title': os.environ.get('NOTEFIX_TITLE', ''),
            'link': os.environ.get('NOTEFIX_LINK', ''), 'body': sys.stdin.read()}
    # Written beside, then renamed, so the worker never reads half a note. The
    # same note handed over twice before it is taken is still one file.
    fd, part = tempfile.mkstemp(dir=inbox, prefix='.', suffix='.part')
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        json.dump(note, f)
    os.chmod(part, 0o640)
    os.replace(part, os.path.join(inbox, re.sub(r'[^A-Za-z0-9_-]', '_', note_id) + '.json'))
    print(note_id)


if __name__ == '__main__':
    main()
