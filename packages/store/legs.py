"""
What happens to a note on its way to a ticket and back, in one place.

    claim    taken off the queue for a lease, before anything is filed
    filed    the ticket exists; the note stays open, raised is not fixed
    done     the ticket was closed, so the note is done
    reopen   the ticket was reopened, so the note is open again

Two callers: the store's HTTP endpoints, for a connector running as its own
process beside a self-hosted store, and the worker inside the server
(connections.py), for connections set up in the dashboard. One copy of the
rules, so the two cannot drift apart.

Each `*_change` returns a function `change(note, issue)` for `apply`, which
returns a reply dict (with `moved`) or a refusal: (http status, error, extra).
"""

import db

ID_OK = None   # set by the server: its note id pattern


def claim_change(by, now, lease_ms):
    def change(note, iss):
        st = iss.get('state')
        if st == 'claimed':
            held = now - (iss.get('claimedAt') or 0)
            if held < lease_ms:
                return (409, 'claimed', {'by': iss.get('claimedBy'),
                                         'expiresIn': (lease_ms - held) // 1000})
        elif st != 'requested':
            return (409, 'not waiting to be filed', {'state': st})
        # Picked for one tracker on the page. With several running on the
        # board, each takes only its own.
        if iss.get('to') and iss.get('to') != by:
            return (409, 'meant for another tracker', {'to': iss.get('to')})
        iss['state'] = 'claimed'
        iss['claimedBy'] = by
        iss['claimedAt'] = now
        return {'leaseSeconds': lease_ms // 1000}
    return change


def filed_change(by, ref, url, ext, now):
    def change(note, iss):
        if iss.get('state') in ('filed', 'done') and iss.get('ref') == ref:
            return {'already': True, 'moved': False}
        iss.update({'state': 'filed', 'ref': ref, 'tracker': by, 'filedAt': now})
        if url:
            iss['url'] = url
        if ext:
            iss['ext'] = ext
        iss.pop('busy', None)
        return {'already': False}
    return change


REPLY_MAX = 1000


def clean_reply(said):
    """What the person who closed the note says to its reviewer: plain text,
    one short paragraph, shown on the note as written (never as HTML). ''
    when there is none."""
    if not isinstance(said, str):
        return ''
    said = ' '.join(said.split())
    return said[:REPLY_MAX]


def done_change(by, ref, url, now, reply=''):
    def change(note, iss):
        already = note.get('status') == 'done' and iss.get('state') == 'done' \
            and (not reply or iss.get('reply') == reply)
        note['status'] = 'done'
        iss['state'] = 'done'
        if ref:
            iss['ref'] = ref
        if url:
            iss['url'] = url
        if reply:
            iss['reply'] = reply
        iss['closedBy'] = by
        iss['closedAt'] = now
        return {'already': already, 'moved': not already}
    return change


def reopen_change(by, now):
    def change(note, iss):
        if iss.get('state') != 'done':
            return {'already': True, 'moved': False}
        note['status'] = 'open'
        iss['state'] = 'filed'
        iss['reopenedBy'] = by
        iss['reopenedAt'] = now
        iss.pop('closedBy', None)
        iss.pop('closedAt', None)
        # It said what was done, and that is no longer true.
        iss.pop('reply', None)
        return {'already': False}
    return change


def apply(c, bid, note_id, change, now):
    """Find the note, change it, save it, inside the caller's write
    transaction. (http status, reply)."""
    hit = db.note(c, bid, note_id) if ID_OK and ID_OK.match(note_id or '') else None
    if hit is None:
        return 404, {'ok': False, 'error': 'no such note'}
    iss = hit.get('issue') if isinstance(hit.get('issue'), dict) else {}
    out = change(hit, iss)
    if isinstance(out, tuple):
        extra = out[2] if len(out) > 2 else {}
        return out[0], dict({'ok': False, 'error': out[1]}, **extra)
    rev = db.board_rev(c, bid)
    if out.pop('moved', True):
        hit['issue'] = iss
        # Bumped so it wins the merge against a tab still holding the note as
        # it was. Ties go to the copy that arrived last.
        hit['updated'] = now
        db.replace_note(c, bid, hit)
        rev = db.bump(c, bid, now)
    return 200, dict({'ok': True, 'id': note_id, 'rev': rev}, **out)
