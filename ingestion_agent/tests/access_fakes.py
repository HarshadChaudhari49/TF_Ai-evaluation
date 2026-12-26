"""Test-only helpers for Stage 2: a scriptable fake HTTP transport.

Not a test module itself (no test_ prefix) - imported by the real test files.
"""

from __future__ import annotations

from ingestion_agent.access.http_utils import RawResponse


class FakeTransport:
    """A callable matching http_utils.TransportFn, with scripted responses per
    (method, url). `set()` accepts one or more items (RawResponse or an
    Exception instance); when more than one is given, each call pops the next
    one off the front until a single item remains, which then repeats - this
    is what lets a test script 'fail twice, then succeed'.
    """

    def __init__(self) -> None:
        self._queues: dict[tuple[str, str], list] = {}
        self.calls: list[tuple[str, str]] = []

    def set(self, method: str, url: str, *items) -> None:
        self._queues[(method, url)] = list(items)

    def __call__(self, method: str, url: str, timeout: float) -> RawResponse:
        key = (method, url)
        self.calls.append(key)
        queue = self._queues.get(key)
        if not queue:
            raise AssertionError(f"FakeTransport: no scripted response for {key}; scripted keys: {list(self._queues)}")
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(item, Exception):
            raise item
        return item

    def call_count(self, method: str, url: str) -> int:
        return sum(1 for k in self.calls if k == (method, url))


def ok(status: int = 200, headers: dict[str, str] | None = None, location: str | None = None,
       body: bytes = b"") -> RawResponse:
    return RawResponse(status=status, headers=headers or {}, location=location, body_prefix=body)


def redirect(status: int, location: str) -> RawResponse:
    return RawResponse(status=status, headers={"Location": location}, location=location, body_prefix=b"")
