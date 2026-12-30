"""
Keys for GitHub, Jira, Trello and Slack, kept encrypted in the database.

WHERE THE KEY IS. Not in the database: a copy of notefix.db alone (a backup, a
file sent to support) must not carry anybody's tokens. It is NOTEFIX_VAULT_KEY
if set, otherwise `vault.key` beside the database, made on the first start,
readable only by the server. Back the two up separately.

HOW. The standard library has no cipher, and the store installs nothing, so
this is HMAC-SHA256 in counter mode as the keystream, and HMAC-SHA256 over the
nonce and ciphertext as the seal (encrypt-then-MAC), with separate keys for
the two derived from the one. Both are standard uses of a PRF; the tag is
checked in constant time before anything is decrypted.

Lose the key and the saved connections cannot be read: they have to be
connected again. Nothing else is lost.
"""

import base64
import hashlib
import hmac
import json
import os

VERSION = b'\x01'


class Unreadable(Exception):
    """Sealed with another key, or changed since."""


def load_key(data_dir):
    env = os.environ.get('NOTEFIX_VAULT_KEY', '').strip()
    if env:
        try:
            raw = bytes.fromhex(env)
        except ValueError:
            raw = base64.urlsafe_b64decode(env + '=' * (-len(env) % 4))
        if len(raw) < 32:
            raise SystemExit('NOTEFIX_VAULT_KEY must be at least 32 bytes (64 hex digits).')
        return raw
    path = os.path.join(data_dir, 'vault.key')
    if not os.path.exists(path):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as f:
            f.write(os.urandom(32).hex())
    with open(path) as f:
        return bytes.fromhex(f.read().strip())


def _keys(key):
    return (hmac.new(key, b'notefix vault encrypt', hashlib.sha256).digest(),
            hmac.new(key, b'notefix vault seal', hashlib.sha256).digest())


def _stream(k, nonce, n):
    out = bytearray()
    counter = 0
    while len(out) < n:
        out += hmac.new(k, nonce + counter.to_bytes(8, 'big'), hashlib.sha256).digest()
        counter += 1
    return bytes(out[:n])


def seal(key, obj):
    enc, mac = _keys(key)
    nonce = os.urandom(16)
    plain = json.dumps(obj, separators=(',', ':')).encode('utf-8')
    body = bytes(a ^ b for a, b in zip(plain, _stream(enc, nonce, len(plain))))
    tag = hmac.new(mac, VERSION + nonce + body, hashlib.sha256).digest()
    return base64.urlsafe_b64encode(VERSION + nonce + body + tag).decode('ascii')


def unseal(key, text):
    try:
        raw = base64.urlsafe_b64decode(text)
    except (ValueError, TypeError):
        raise Unreadable()
    if len(raw) < 1 + 16 + 32 or raw[:1] != VERSION:
        raise Unreadable()
    enc, mac = _keys(key)
    nonce, body, tag = raw[1:17], raw[17:-32], raw[-32:]
    if not hmac.compare_digest(tag, hmac.new(mac, raw[:1] + nonce + body, hashlib.sha256).digest()):
        raise Unreadable()
    plain = bytes(a ^ b for a, b in zip(body, _stream(enc, nonce, len(body))))
    return json.loads(plain.decode('utf-8'))
