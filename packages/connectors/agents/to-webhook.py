#!/usr/bin/env python3
"""
Hand a note to anything with a web address: an AGENT_COMMAND that posts it as
JSON, to an automation (n8n, Zapier, Make) or a service of your own.

    AGENT_COMMAND=/opt/notefix/connectors/agents/to-webhook.py
    WEBHOOK_URL=https://automation.example.com/hooks/notefix
    WEBHOOK_TOKEN=...        optional, sent as Authorization: Bearer ...

What arrives: {"id": "k3x9", "title": "...", "link": "https://...", "body": "..."}
Any 2xx answer means it was taken. If the answer is JSON with an "id", the note
shows that one; otherwise its own.
"""

import json
import os
import re
import sys
import urllib.request

ID_RE = re.compile(r'^[A-Za-z0-9_.:#-]{1,64}$')


def main():
    url = os.environ.get('WEBHOOK_URL', '')
    if not url.startswith(('https://', 'http://')):
        sys.exit('WEBHOOK_URL is not set')
    note_id = os.environ.get('NOTEFIX_NOTE_ID', '')
    req = urllib.request.Request(url, method='POST', data=json.dumps({
        'id': note_id, 'title': os.environ.get('NOTEFIX_TITLE', ''),
        'link': os.environ.get('NOTEFIX_LINK', ''), 'body': sys.stdin.read()}).encode('utf-8'))
    req.add_header('Content-Type', 'application/json')
    req.add_header('User-Agent', 'notefix')
    if os.environ.get('WEBHOOK_TOKEN'):
        req.add_header('Authorization', 'Bearer ' + os.environ['WEBHOOK_TOKEN'])
    with urllib.request.urlopen(req, timeout=30) as r:
        answer = r.read(65536)
    made = None
    try:
        made = json.loads(answer.decode('utf-8')).get('id')
    except (ValueError, AttributeError):
        pass
    print(made if isinstance(made, (str, int)) and ID_RE.match(str(made)) else note_id)


if __name__ == '__main__':
    main()
