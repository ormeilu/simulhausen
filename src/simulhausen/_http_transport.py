"""Transport wrapper loaded only when the optional HTTP adapters are used."""

import httpx


class BorrowedTransport(httpx.AsyncBaseTransport):
    """Delegate requests and leave closing the transport to the caller.

    The adapter's per-call client closes its transport on exit. An injected
    transport must survive that and serve the next call.
    """

    def __init__(self, inner: httpx.AsyncBaseTransport) -> None:
        self._inner = inner

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        return await self._inner.handle_async_request(request)
