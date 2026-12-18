"""Validated execution and multi-user deployment settings."""

import ipaddress
import math
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit


@dataclass(frozen=True)
class MultiUserConfig:
    mode: Literal["local", "cloud"]
    origin: str
    listen_host: str
    listen_port: int
    trusted_proxies: tuple[str, ...]
    db_path: Path
    provider_credential_environment: str | None
    capture_evaluation_facts: bool = False

    @property
    def cookie_name(self):
        return f"travelagent_login_{self.mode}"

    @property
    def secure_cookie(self):
        return self.mode == "cloud"

    @classmethod
    def from_env(cls):
        prefix = "TRAVELAGENT_MULTI_USER_"
        mode = os.environ.get(prefix + "MODE", "local")
        if mode not in {"local", "cloud"}:
            raise RuntimeError("Invalid " + prefix + "MODE")

        listen_host = os.environ.get(prefix + "LISTEN_HOST", "127.0.0.1")
        if listen_host != "127.0.0.1":
            raise RuntimeError("Invalid " + prefix + "LISTEN_HOST: expected 127.0.0.1")
        try:
            listen_port = int(os.environ.get(prefix + "LISTEN_PORT", "8000"))
            if not 1 <= listen_port <= 65535:
                raise ValueError
        except ValueError:
            raise RuntimeError("Invalid " + prefix + "LISTEN_PORT") from None

        local_origin = "http://127.0.0.1" + (f":{listen_port}" if listen_port != 80 else "")
        origin = os.environ.get(prefix + "ORIGIN", local_origin if mode == "local" else "")
        if mode == "local" and origin != local_origin:
            raise RuntimeError("Invalid " + prefix + "ORIGIN: expected the local listener origin")
        if mode == "cloud":
            try:
                parsed = urlsplit(origin)
                hostname = parsed.hostname or ""
                port = parsed.port
                authority = hostname if port in (None, 443) else f"{hostname}:{port}"
                label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
                if (not re.fullmatch(rf"(?:{label}\.)+{label}", hostname)
                        or not re.search(r"[a-z]", hostname.rsplit(".", 1)[-1])
                        or origin != "https://" + authority or port == 0):
                    raise ValueError
            except ValueError:
                raise RuntimeError("Invalid " + prefix + "ORIGIN: expected a public HTTPS origin") from None

        proxies = os.environ.get(prefix + "TRUSTED_PROXIES", "")
        try:
            trusted_proxies = tuple(str(ipaddress.ip_address(item.strip())) for item in proxies.split(",")) if proxies else ()
            if bool(trusted_proxies) != (mode == "cloud"):
                raise ValueError
        except ValueError:
            raise RuntimeError("Invalid " + prefix + "TRUSTED_PROXIES") from None

        db_setting = os.environ.get(prefix + "DB", "travelagent-multi-user.db")
        try:
            if not db_setting.strip() or db_setting == ":memory:":
                raise ValueError
            db_path = Path(db_setting).expanduser().resolve()
            legacy_path = Path(os.environ.get("TRAVELAGENT_DB", "travelagent.db")).expanduser().resolve()
            if db_path == legacy_path or (db_path.exists() and legacy_path.exists() and db_path.samefile(legacy_path)):
                raise ValueError
            if db_path.exists() and not db_path.is_file():
                raise ValueError
        except (ValueError, OSError, RuntimeError):
            raise RuntimeError("Invalid " + prefix + "DB: expected an independent database file") from None

        environment = os.environ.get(prefix + "PROVIDER_CREDENTIAL_ENVIRONMENT")
        if environment is not None and not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", environment):
            raise RuntimeError("Invalid " + prefix + "PROVIDER_CREDENTIAL_ENVIRONMENT")
        capture = os.environ.get("TRAVELAGENT_EVALUATION_CAPTURE", "0")
        if capture not in {"0", "1"}:
            raise RuntimeError("Invalid TRAVELAGENT_EVALUATION_CAPTURE")
        return cls(mode, origin, listen_host, listen_port, trusted_proxies, db_path, environment, capture == "1")


@dataclass(frozen=True)
class HarnessConfig:
    run_timeout: float = 45
    model_timeout: float = 40
    tool_timeout: float = 25
    max_model_calls: int = 12
    max_tool_calls: int = 24
    input_token_limit: int | None = None
    engine: str = 'harness-v1'
    read_note_timeout: float = 36

    @classmethod
    def from_env(cls):
        values = {}
        for name, converter in [('run_timeout', float), ('model_timeout', float), ('tool_timeout', float), ('read_note_timeout', float),
                                ('max_model_calls', int), ('max_tool_calls', int), ('input_token_limit', int)]:
            key = 'TRAVELAGENT_AGENT_' + name.upper()
            if key not in os.environ:
                continue
            try:
                value = converter(os.environ[key])
                if not math.isfinite(value) or value <= 0:
                    raise ValueError
            except (ValueError, OverflowError):
                raise RuntimeError('Invalid ' + key) from None
            values[name] = value
        engine = os.environ.get('TRAVELAGENT_AGENT_ENGINE', 'harness-v1')
        if engine != 'harness-v1':
            raise RuntimeError('Invalid TRAVELAGENT_AGENT_ENGINE')
        return cls(**values, engine=engine)

    def runtime(self, model):
        from .runtime import TravelAgentRuntime
        return TravelAgentRuntime(model, timeout_seconds=self.run_timeout, model_timeout=self.model_timeout,
                                  max_model_calls=self.max_model_calls, input_token_limit=self.input_token_limit,
                                  max_tool_calls=self.max_tool_calls)
