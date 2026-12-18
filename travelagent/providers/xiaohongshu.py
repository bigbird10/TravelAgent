"""Read-only Xiaohongshu MCP connections and short-lived login checks."""

import asyncio
from time import monotonic

from ..telemetry import measured_queue
from .insights import login_ok
from .mcp import McpClient, ProviderError


class XiaohongshuClient:
    LOGIN_TTL_SECONDS = 60
    TOOLS = frozenset({'check_login_status', 'search_feeds', 'get_feed_detail'})

    def __init__(self, url, concurrency):
        self._available = asyncio.Queue(maxsize=concurrency)
        for _ in range(concurrency):
            self._available.put_nowait(McpClient(url, self.TOOLS, timeout=20, provider='xiaohongshu'))
        self._in_flight = set()
        self._login_lock = asyncio.Lock()
        self._login_expires_at = 0.0
        self._authorization_generation = 0

    async def query(self, name, arguments):
        if name not in self.TOOLS:
            raise ProviderError('unauthorized')
        if name != 'check_login_status':
            return await self._query(name, arguments)
        if monotonic() < self._login_expires_at:
            return {'logged_in': True}
        async with self._login_lock:
            if monotonic() < self._login_expires_at:
                return {'logged_in': True}
            generation = self._authorization_generation
            result = await self._query(name, arguments)
            if login_ok(result) and generation == self._authorization_generation:
                self._login_expires_at = monotonic() + self.LOGIN_TTL_SECONDS
            return result

    async def _query(self, name, arguments):
        with measured_queue('xiaohongshu', 'xhs_pool') as acquired:
            client = await self._available.get()
            acquired()

        async def execute():
            try:
                return await client.query(name, arguments)
            except ProviderError as error:
                if error.status == 'unauthorized':
                    self._login_expires_at = 0.0
                    self._authorization_generation += 1
                raise
            finally:
                self._available.put_nowait(client)

        def finished(operation):
            self._in_flight.discard(operation)
            # A cancelled caller has already stopped waiting for this result.
            if not operation.cancelled():
                operation.exception()

        operation = asyncio.create_task(execute())
        self._in_flight.add(operation)
        operation.add_done_callback(finished)
        # The tool deadline can expire while the blocking HTTP call still owns the slot.
        return await asyncio.shield(operation)
