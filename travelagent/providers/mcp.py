"""Read-only MCP transports."""

import asyncio
import json
import ssl
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener

from ..telemetry import measured_queue, measured_request


class ProviderError(Exception):
    """A provider failure whose public label contains no raw response."""

    def __init__(self, status):
        super().__init__(status)
        self.status = status


class NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class McpClient:
    def __init__(self, url, allowed_tools, timeout=10, *, bearer_token=None, api_key=None, provider=None):
        self._provider = provider
        self._url = url
        self._allowed = frozenset(allowed_tools)
        self._timeout = timeout
        self._bearer_token = bearer_token
        self._api_key = api_key
        if url.startswith("https://"):
            import truststore

            context = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            self._opener = build_opener(NoRedirects(), HTTPSHandler(context=context))
        else:
            self._opener = build_opener(NoRedirects())
        self._lock = asyncio.Lock()
        self._sequence = 0
        self._session = None
        self._version = "2025-03-26"
        self._ready = False

    def _send(self, method, params=None, notification=False):
        message = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            message["params"] = params
        if not notification:
            self._sequence += 1
            message["id"] = self._sequence
        headers = {
            "Accept": "application/json, text/event-stream",
            "Content-Type": "application/json",
            "MCP-Protocol-Version": self._version,
        }
        if self._bearer_token:
            headers["Authorization"] = f"Bearer {self._bearer_token}"
        if self._api_key:
            headers["X-API-Key"] = self._api_key
        if self._session:
            headers["Mcp-Session-Id"] = self._session
        request = Request(self._url, json.dumps(message).encode(), headers)
        with measured_request(self._provider, method, 'http'):
            try:
                with self._opener.open(request, timeout=self._timeout) as response:
                    self._session = response.headers.get("Mcp-Session-Id", self._session)
                    if notification:
                        return None
                    if response.headers.get_content_type() == "text/event-stream":
                        payload = next(
                            (event for line in response if line.startswith(b"data:")
                             if (event := json.loads(line[5:])).get("id") == self._sequence),
                            {},
                        )
                    else:
                        payload = json.load(response)
            except HTTPError as error:
                status = {401: "unauthorized", 403: "unauthorized", 429: "rate_limited"}.get(
                    error.code, "unavailable"
                )
                if error.code in (401, 403, 404):
                    self._ready = False
                    self._session = None
                raise ProviderError(status) from None
            except URLError as error:
                status = "timeout" if isinstance(error.reason, TimeoutError) else "unavailable"
                raise ProviderError(status) from None
            if "result" not in payload:
                raise ProviderError("unavailable")
            return payload["result"]

    def _query(self, name, arguments):
        try:
            if not self._ready:
                result = self._send("initialize", {
                    "protocolVersion": self._version,
                    "capabilities": {},
                    "clientInfo": {"name": "travelagent", "version": "0.1"},
                })
                self._version = result["protocolVersion"]
                self._send("notifications/initialized", notification=True)
                self._ready = True
            result = self._send("tools/call", {"name": name, "arguments": arguments})
            if result.get("isError"):
                raise ProviderError("unavailable")
            if "structuredContent" in result:
                return result["structuredContent"]
            content = result["content"][0]["text"]
            try:
                return json.loads(content)
            except ValueError:
                return content
        except TimeoutError:
            raise ProviderError("timeout") from None
        except (KeyError, IndexError, TypeError, ValueError, OSError):
            raise ProviderError("unavailable") from None

    async def query(self, name, arguments):
        if name not in self._allowed:
            raise ProviderError("unauthorized")
        with measured_queue(self._provider, 'mcp') as acquired:
            async with self._lock:
                acquired()
                worker = asyncio.create_task(asyncio.to_thread(self._query, name, arguments))
                try:
                    return await asyncio.shield(worker)
                except asyncio.CancelledError:
                    # Preserve the provider's serial limit until the blocking request ends.
                    try:
                        await worker
                    except ProviderError:
                        pass
                    raise


MCP_STREAM_LIMIT = 1024 * 1024


class McpStdio:
    def __init__(self, command, provider, *, env=None):
        self.command = command
        self.provider = provider
        self.env = env

    async def __aenter__(self):
        self.process = await asyncio.create_subprocess_exec(
            *self.command, env=self.env, stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            limit=MCP_STREAM_LIMIT,
        )
        self.sequence = 0
        try:
            await self.call("initialize", {
                "protocolVersion": "2025-11-25", "capabilities": {},
                "clientInfo": {"name": "travelagent", "version": "0.1"},
            })
            await self.call("notifications/initialized", {}, notification=True)
        except BaseException:
            await self.__aexit__(None, None, None)
            raise
        return self

    async def __aexit__(self, *_):
        if self.process.returncode is None:
            try:
                self.process.kill()
            except ProcessLookupError:
                pass
        await self.process.wait()

    async def call(self, method, params, *, notification=False):
        self.sequence += 1
        request = {"jsonrpc": "2.0", "method": method, "params": params}
        if not notification:
            request["id"] = self.sequence
        with measured_request(self.provider, method, 'stdio'):
            self.process.stdin.write(json.dumps(request).encode() + b"\n")
            await self.process.stdin.drain()
            if notification:
                return None
            while line := await self.process.stdout.readline():
                response = json.loads(line)
                if response.get("id") == self.sequence:
                    if "result" not in response:
                        break
                    return response["result"]
            raise ProviderError("unavailable")
