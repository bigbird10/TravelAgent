"""Local evidence projection for synthetic evaluation runs."""

from hashlib import sha256
import re


SENSITIVE_KEY = re.compile(r'(?:api[_-]?key|authorization|cookie|password|secret|credential|xsec[_-]?token|'
                           r'access[_-]?token|refresh[_-]?token|session[_-]?token|^token$)', re.I)
TOKEN = re.compile(r'fixture-token-[\w-]+|\bsk-[\w-]{12,}|(?i:bearer)\s+[\w.=-]{12,}')
PRIVATE_REFERENCE = re.compile(r'[0-9a-f]{32}')


def redact(value, key=''):
    if SENSITIVE_KEY.search(key):
        return '[redacted]'
    if isinstance(value, dict):
        return {name: redact(item, name) for name, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(item, key) for item in value]
    if isinstance(value, str):
        if 'reference' in key and PRIVATE_REFERENCE.fullmatch(value):
            # The value below can be joined within the trace without retaining the private handle.
            return 'ref-' + sha256(value.encode()).hexdigest()[:16]
        return TOKEN.sub('[redacted]', value)
    return value
