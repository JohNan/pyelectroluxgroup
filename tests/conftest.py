import json
from collections import defaultdict, deque
from dataclasses import dataclass
from typing import Any

from aiohttp import ClientResponseError, RequestInfo
from multidict import CIMultiDict, CIMultiDictProxy
from yarl import URL


class FakeStreamReader:
    """Minimal async stream reader supporting readline() for SSE tests."""

    def __init__(self, data: bytes | str) -> None:
        raw = data.encode("utf-8") if isinstance(data, str) else data
        self._raw = raw
        self._pos = 0
        self._lines: deque[bytes] = deque(raw.splitlines(keepends=True))

    async def readline(self) -> bytes:
        if not self._lines:
            return b""
        line = self._lines.popleft()
        self._pos += len(line)
        return line

    async def read(self, n: int = -1) -> bytes:
        if self._pos >= len(self._raw):
            return b""
        if n < 0:
            chunk = self._raw[self._pos :]
            self._pos = len(self._raw)
            return chunk
        chunk = self._raw[self._pos : self._pos + n]
        self._pos += len(chunk)
        return chunk


class FakeClientResponse:
    """Minimal aiohttp.ClientResponse replacement compatible with all aiohttp versions."""

    def __init__(
        self,
        method: str,
        url: str,
        *,
        status: int = 200,
        body: bytes | str = b"",
        payload: Any = None,
        headers: dict[str, str] | None = None,
        content_type: str | None = None,
        reason: str = "",
    ) -> None:
        self.method = method.upper()
        self.url = URL(url)
        self.status = status
        self._reason = reason
        self.released = False
        self.closed = False

        hdrs = CIMultiDict(headers or {})
        if content_type is not None:
            hdrs["Content-Type"] = content_type
        elif payload is not None and "Content-Type" not in hdrs:
            hdrs["Content-Type"] = "application/json"
        self.headers = CIMultiDictProxy(hdrs)
        raw_ct = hdrs.get("Content-Type", "")
        self.content_type = raw_ct.split(";", 1)[0].strip().lower()

        if payload is not None:
            self._body = json.dumps(payload).encode("utf-8")
        elif isinstance(body, str):
            self._body = body.encode("utf-8")
        else:
            self._body = body

        self.content = FakeStreamReader(self._body)
        self.request_info = RequestInfo(
            url=self.url,
            method=self.method,
            headers=CIMultiDictProxy(CIMultiDict()),
            real_url=self.url,
        )

    async def text(self, encoding: str | None = "utf-8", errors: str = "strict") -> str:
        return self._body.decode(encoding or "utf-8", errors=errors)

    async def json(self) -> Any:
        return json.loads(self._body.decode("utf-8"))

    def raise_for_status(self) -> None:
        if self.status >= 400:
            raise ClientResponseError(
                request_info=self.request_info,
                history=(),
                status=self.status,
                message=self._reason,
                headers=self.headers,
            )

    def release(self) -> None:
        self.released = True

    def close(self) -> None:
        self.closed = True

    async def __aenter__(self) -> "FakeClientResponse":
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.release()


@dataclass
class RecordedRequest:
    method: str
    url: str
    kwargs: dict[str, Any]


class _ResponseContextManager:
    def __init__(self, outcome: FakeClientResponse | BaseException) -> None:
        self._outcome = outcome

    async def __aenter__(self) -> FakeClientResponse:
        if isinstance(self._outcome, BaseException):
            raise self._outcome
        return self._outcome

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        if isinstance(self._outcome, FakeClientResponse):
            self._outcome.release()


class FakeClientSession:
    """In-memory ClientSession stub with queued responses and request recording."""

    def __init__(self) -> None:
        self._queues: dict[
            tuple[str, str], deque[FakeClientResponse | BaseException]
        ] = defaultdict(deque)
        self.requests: dict[tuple[str, str], list[RecordedRequest]] = defaultdict(list)
        self.responses: list[FakeClientResponse] = []

    def add(
        self,
        method: str,
        url: str,
        *,
        status: int = 200,
        body: bytes | str = b"",
        payload: Any = None,
        headers: dict[str, str] | None = None,
        content_type: str | None = None,
        reason: str = "",
        exception: BaseException | None = None,
    ) -> FakeClientResponse | None:
        key = (method.upper(), url)
        if exception is not None:
            self._queues[key].append(exception)
            return None
        resp = FakeClientResponse(
            method,
            url,
            status=status,
            body=body,
            payload=payload,
            headers=headers,
            content_type=content_type,
            reason=reason,
        )
        self._queues[key].append(resp)
        self.responses.append(resp)
        return resp

    def get_stub(self, url: str, **kwargs: Any) -> FakeClientResponse | None:
        return self.add("GET", url, **kwargs)

    def post_stub(self, url: str, **kwargs: Any) -> FakeClientResponse | None:
        return self.add("POST", url, **kwargs)

    def put_stub(self, url: str, **kwargs: Any) -> FakeClientResponse | None:
        return self.add("PUT", url, **kwargs)

    def _pop_outcome(
        self, method: str, url: str, kwargs: dict[str, Any]
    ) -> FakeClientResponse | BaseException:
        norm_method = method.upper()
        self.requests[(norm_method, url)].append(
            RecordedRequest(method=norm_method, url=url, kwargs=kwargs)
        )
        queue = self._queues.get((norm_method, url))
        if not queue:
            raise AssertionError(f"Unexpected HTTP request: {norm_method} {url}")
        return queue.popleft()

    async def request(self, method: str, url: str, **kwargs: Any) -> FakeClientResponse:
        outcome = self._pop_outcome(method, url, kwargs)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    def get(self, url: str, **kwargs: Any) -> _ResponseContextManager:
        outcome = self._pop_outcome("GET", url, kwargs)
        return _ResponseContextManager(outcome)
