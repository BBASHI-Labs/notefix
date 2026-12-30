#!/usr/bin/env python3
"""
The Jira adapter, against a Jira that lives in a dict.

    python3 test/jira_test.py

The runner's half is in connector_test.py. This is the half that is only
Jira's: the description as Atlassian Document Format rather than Markdown,
closed meaning the done CATEGORY whatever the column is called, and choosing an
issue type the project actually has.
"""

import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'packages', 'connectors'))

from trackers import jira  # noqa: E402

TYPES = [{'name': 'Epic'}, {'name': 'Subtask', 'subtask': True}, {'name': 'Task'}, {'name': 'Story'}]


class FakeJira:
    def __init__(self, types=TYPES):
        self.types = types
        self.issues = {}
        self.calls = []

    def __call__(self, method, path, body=None, raw=None, ctype=None, extra=None):
        self.calls.append((method, path, body, raw, ctype, extra))
        if path in ('/rest/api/3/myself', '/rest/api/3/project/SCRUM'):
            return {'ok': True}
        if path == '/rest/api/3/issue/createmeta/SCRUM/issuetypes':
            return {'issueTypes': self.types}
        if method == 'POST' and path == '/rest/api/3/issue':
            key = 'SCRUM-%d' % (len(self.issues) + 3)
            self.issues[key] = dict(body['fields'], status={'name': 'To Do',
                                                           'statusCategory': {'key': 'new'}})
            return {'key': key, 'id': '100'}
        if path == '/rest/api/3/search/jql':
            return {'issues': [{'key': k, 'fields': {'description': v['description']}}
                               for k, v in self.issues.items()]}
        if path.endswith('?fields=status'):
            return {'fields': {'status': self.issues[path.split('/')[-1].split('?')[0]]['status']}}
        if path.endswith('/attachments'):
            return [{'id': '1'}]
        raise AssertionError('unexpected call %s %s' % (method, path))


def adapter(fake, **env):
    a = jira.Adapter()
    a._call = fake
    base = {'JIRA_SITE': 'https://bbashi.atlassian.net/', 'JIRA_EMAIL': 'me@acme.com',
            'JIRA_TOKEN': 't', 'JIRA_PROJECT': 'scrum'}
    with mock.patch.dict(os.environ, dict(base, **env)):
        for k in ('JIRA_ISSUE_TYPE', 'JIRA_LABELS', 'JIRA_SPRINT'):
            if k not in env:
                os.environ.pop(k, None)
        a.configure()
    return a


NOTE = {'id': 'nabc123', 'text': 'The chart needs a legend\nIt is unreadable\n\nSecond thought'}
CTX = {'title': 'The chart needs a legend', 'link': 'http://127.0.0.1:8820/desktop/?note=nabc123',
       'facts': [('Screen', 'Overview'), ('Element', '')],
       'dev_facts': [('Selector', 'body > main > button')]}


def walk(node):
    yield node
    for child in node.get('content') or []:
        yield from walk(child)


class Jira(unittest.TestCase):
    def test_it_files_a_task_when_the_project_has_no_bug(self):
        self.assertEqual(adapter(FakeJira()).issue_type, 'Task')
        self.assertEqual(adapter(FakeJira(TYPES + [{'name': 'Bug'}])).issue_type, 'Bug')
        with self.assertRaises(SystemExit) as e:
            adapter(FakeJira(), JIRA_ISSUE_TYPE='Defect')
        self.assertIn('Epic, Task, Story', str(e.exception))

    def test_the_description_is_a_document_not_markdown(self):
        fake = FakeJira()
        a = adapter(fake)
        t = a.create(NOTE, CTX)
        self.assertEqual(t, {'ref': 'SCRUM-3', 'url': 'https://bbashi.atlassian.net/browse/SCRUM-3',
                             'ext': 'SCRUM-3'})
        fields = fake.issues['SCRUM-3']
        self.assertEqual((fields['project'], fields['issuetype'], fields['labels']),
                         ({'key': 'SCRUM'}, {'name': 'Task'}, ['notefix']))
        doc = fields['description']
        self.assertEqual((doc['type'], doc['version']), ('doc', 1))
        nodes = list(walk(doc))
        texts = [n for n in nodes if n['type'] == 'text']
        self.assertTrue(all(n['text'] for n in texts), 'ADF refuses empty text nodes')
        self.assertNotIn('**', json.dumps(doc))
        self.assertEqual(sum(1 for n in doc['content'] if n['type'] == 'paragraph'
                             and any(c['type'] == 'hardBreak' for c in n['content'])), 1,
                         'lines in one paragraph break, a blank line starts another')
        links = [m['attrs']['href'] for n in texts for m in n.get('marks', []) if m['type'] == 'link']
        self.assertEqual(links, [CTX['link']])
        self.assertIn('body > main > button',
                      [n['text'] for n in texts if {'type': 'code'} in n.get('marks', [])])
        self.assertNotIn('Element: ', [n['text'] for n in texts], 'an empty fact is left out')
        self.assertEqual(a.find('nabc123'), t)
        self.assertIsNone(a.find('nabc12'))

    def test_closed_is_the_done_category_whatever_the_column_is_called(self):
        fake = FakeJira()
        a = adapter(fake)
        key = a.create(NOTE, CTX)['ext']
        self.assertEqual(a.status(key), 'open')
        fake.issues[key]['status'] = {'name': 'In Review', 'statusCategory': {'key': 'indeterminate'}}
        self.assertEqual(a.status(key), 'open')
        fake.issues[key]['status'] = {'name': "Won't do", 'statusCategory': {'key': 'done'}}
        self.assertEqual(a.status(key), 'closed')

    def test_screenshots_go_up_in_one_call_with_the_header_jira_insists_on(self):
        fake = FakeJira()
        a = adapter(fake)
        t = a.create(NOTE, CTX)
        a.attach(t, ['data:image/jpeg;base64,/9j/4AAQ', 'data:image/png;base64,iVBORw0K'])
        up = [c for c in fake.calls if c[1].endswith('/attachments')]
        self.assertEqual(len(up), 1)
        self.assertEqual(up[0][5], {'X-Atlassian-Token': 'no-check'})
        self.assertIn(b'filename="screenshot-1.jpg"', up[0][3])
        self.assertIn(b'filename="screenshot-2.png"', up[0][3])

    def test_a_site_must_be_https(self):
        with self.assertRaises(SystemExit):
            adapter(FakeJira(), JIRA_SITE='bbashi.atlassian.net')


if __name__ == '__main__':
    unittest.main(verbosity=2)
