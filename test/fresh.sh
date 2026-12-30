#!/bin/bash
# Deterministic reset: BURY every note on every board, and UNREGISTER every
# connector, and verify both took.
#
# Not `rm -rf .dev-notes`, which is what this used to be and which is a trap.
# Deleting the files deletes the TOMBSTONES with them, and a tombstone is the
# only thing that tells a browser still holding those notes in localStorage that
# they are gone. The next poll from any tab left open on the harness, a
# reviewer's, another window of your own, pushes its whole copy back into the
# board this script just told you was empty, and the run that follows lands on
# two hundred stale markers. (It also had to restart the server, because the
# files it wanted to delete were being rewritten underneath it.)
#
# Deleting through the API instead leaves the store knowing those ids are dead,
# so the stale tab drops them rather than restoring them, and nothing has to be
# restarted at all.
#
# A headless browser left over from a timed-out run is the other half of the
# same problem: it is still syncing, so it is killed first.
#
# Notes were the only thing this reset, and notes were not the only thing that
# outlives a run. A connector REGISTERS itself on a board and is remembered for
# a week after its last heartbeat (CONNECTOR_FORGET_MS), so an afternoon spent
# testing the real Jira sandbox leaves that board looking connected for the next
# seven days. The suite has a check that only means anything on a board with
# nothing connected -- Create issue must say so rather than queue for ever --
# and that check failed for days on end while the summary line still read like a
# pass. A suite whose result depends on what you did on Tuesday teaches you to
# read past its failures, which is worse than having no check at all.
pkill -f "ms-playwright" 2>/dev/null
sleep 0.3

cd "$(dirname "$0")/.." || exit 1

if ! curl -s -o /dev/null http://127.0.0.1:8820/api/health; then
  ( python3 dev.py 8820 > /dev/null 2>&1 & )
  for i in $(seq 1 40); do
    curl -s -o /dev/null http://127.0.0.1:8820/api/health && break
    sleep 0.25
  done
fi

python3 - <<'PY'
import json, os, time, urllib.request
base = 'http://127.0.0.1:8820/api/'
secret = os.environ.get('NOTES_CONNECTOR_SECRET', '')
boards = json.load(urllib.request.urlopen(base + 'health'))['boards']
for b in boards:
    cur = json.load(urllib.request.urlopen(base + b))
    ids = [n['id'] for n in cur['notes']]
    if ids:
        # A note loses to a tombstone stamped at or after its own `updated`, and
        # the copy in somebody's browser may be a second newer than the copy
        # here. Stamp them ahead.
        when = int(time.time() * 1000) + 1000
        body = json.dumps({'notes': [], 'deleted': {i: when for i in ids}}).encode()
        urllib.request.urlopen(urllib.request.Request(
            base + b, data=body, method='POST',
            headers={'Content-Type': 'application/json'}))
    left = len(json.load(urllib.request.urlopen(base + b))['notes'])

    # Say goodbye the way a connector shutting down does, rather than reaching
    # into the database: `bye` is the store's own word for stopped on purpose,
    # so the board forgets it instead of showing it as broken.
    live = json.load(urllib.request.urlopen(base + b + '/connections'))['connections']
    if live:
        items = [{'kind': c['kind'], 'role': c['role'], 'target': ''} for c in live]
        body = json.dumps({'bye': True, 'every': 30, 'items': items}).encode()
        head = {'Content-Type': 'application/json'}
        if secret:
            head['Authorization'] = 'Bearer ' + secret
        urllib.request.urlopen(urllib.request.Request(
            base + b + '/connectors', data=body, method='POST', headers=head))
    still = len(json.load(urllib.request.urlopen(base + b + '/connections'))['connections'])

    print('  %-8s %d notes -> %d, %d connectors -> %d'
          % (b, len(ids), left, len(live), still))
    if left or still:
        raise SystemExit('  !! %s NOT EMPTY' % b)
PY
