"""Account passwords, opaque login tokens and single-worker login limits."""

import hashlib
import hmac
import re
import secrets
import threading
import unicodedata
from time import monotonic

from .session import MultiUserStore


LOGIN_LIFETIME_SECONDS = 24 * 60 * 60
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 32768, 8, 1
_PASSWORD_PREFIX = f"scrypt-v1${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}$"
_PASSWORD_RECORD = re.compile(r"([0-9a-f]{32})\$([0-9a-f]{64})")
_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")


def normalize_login_name(value: str) -> str:
    name = unicodedata.normalize("NFKC", value).strip().casefold()
    if not re.fullmatch(r"[\w.-]{1,64}", name):
        raise ValueError("Login name must contain 1–64 letters, numbers, dots, hyphens or underscores")
    return name


def _derive_password(secret: bytes, salt: bytes) -> bytes:
    return hashlib.scrypt(secret, salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P,
                          maxmem=64 * 1024 * 1024, dklen=32)


def _password_record(password: str) -> str:
    secret = password.encode("utf-8")
    if len(password) < 12 or len(secret) > 1024:
        raise ValueError("Password must contain at least 12 characters and at most 1024 UTF-8 bytes")
    salt = secrets.token_bytes(16)
    return f"{_PASSWORD_PREFIX}{salt.hex()}${_derive_password(secret, salt).hex()}"


def _token_digest(token: str | None) -> str | None:
    if token is None or not _TOKEN.fullmatch(token):
        return None
    return hashlib.sha256(token.encode("ascii")).hexdigest()


class LoginRejected(Exception):
    """Credentials could not be authenticated."""


class LoginRateLimited(Exception):
    """The account-name or address allowance has been exhausted."""


class AccountAuth:
    def __init__(self, store: MultiUserStore, *, clock=monotonic):
        self.store = store
        self._clock = clock
        self._window = None
        self._attempts_by_name: dict[str, int] = {}
        self._attempts_by_address: dict[str, int] = {}
        self._rate_lock = threading.Lock()
        self._hash_slots = threading.BoundedSemaphore(2)

    def create_account(self, login_name: str, password: str):
        return self.store.create_account(normalize_login_name(login_name), _password_record(password))

    def reset_password(self, login_name: str, password: str):
        self.store.update_account_credentials(normalize_login_name(login_name),
                                              password_record=_password_record(password))

    def disable_account(self, login_name: str):
        self.store.update_account_credentials(normalize_login_name(login_name))

    def _record_attempt(self, name: str, address: str):
        with self._rate_lock:
            window = int(self._clock() // 60)
            if self._window != window:
                self._window = window
                self._attempts_by_name.clear()
                self._attempts_by_address.clear()
            names = self._attempts_by_name
            addresses = self._attempts_by_address
            if addresses.get(address, 0) >= 30 or (address not in addresses and len(addresses) >= 4096):
                raise LoginRateLimited
            addresses[address] = addresses.get(address, 0) + 1
            if names.get(name, 0) >= 5 or (name not in names and len(names) >= 4096):
                raise LoginRateLimited
            names[name] = names.get(name, 0) + 1

    def login(self, login_name: str, password: str, address: str, *, previous_token: str | None = None):
        try:
            name = normalize_login_name(login_name)
        except ValueError:
            name = ""
        self._record_attempt(name, address)
        account = self.store.find_account(name)
        record = account[1] if account else ""
        encoded = _PASSWORD_RECORD.fullmatch(record.removeprefix(_PASSWORD_PREFIX)) if record.startswith(_PASSWORD_PREFIX) else None
        salt = bytes.fromhex(encoded[1]) if encoded else bytes(16)
        expected = bytes.fromhex(encoded[2]) if encoded else bytes(32)
        try:
            secret = password.encode("utf-8")
        except UnicodeEncodeError:
            secret = b""
        usable_password = 0 < len(secret) <= 1024
        with self._hash_slots:
            derived = _derive_password(secret if usable_password else b"", salt)
        matches = hmac.compare_digest(derived, expected)
        if not (matches and usable_password and encoded and account and not account[2]):
            raise LoginRejected

        user = account[0]
        token = secrets.token_urlsafe(32)
        if not self.store.save_login_token(user.user_id, record, _token_digest(token), LOGIN_LIFETIME_SECONDS,
                                           replace_digest=_token_digest(previous_token)):
            raise LoginRejected
        return user, token

    def authenticate(self, token: str | None):
        digest = _token_digest(token)
        return self.store.user_for_token(digest) if digest is not None else None

    def logout(self, token: str | None):
        digest = _token_digest(token)
        if digest is not None:
            self.store.revoke_login_token(digest)
