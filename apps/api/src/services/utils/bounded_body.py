"""Reading a response body from an address someone else chose.

httpx unpacks a compressed chunk whole before handing it over, so a few
kilobytes on the wire can become gigabytes in memory before any size cap is
looked at (and `Content-Encoding: gzip, gzip` multiplies that). `body_chunks`
unpacks in small steps instead: the caller counts what it gets, and stops at
its own cap.
"""

from __future__ import annotations

import zlib
from collections.abc import AsyncIterator, Iterator

import httpx

STEP = 64 * 1024
# What requests ask for: the encodings read here, one layer of either.
ACCEPT_ENCODING = "gzip, deflate"
_READABLE = {"gzip", "x-gzip", "deflate"}
_REFUSED = {"br", "zstd", "compress", "x-compress"}


def _encodings(response: httpx.Response) -> list[str]:
    """The compressions of the body. Other names (`identity`, `utf-8`, the
    `aws-chunked` some file stores leave behind) change nothing in it."""
    named = response.headers.get_list("content-encoding", split_commas=True)
    return [e for n in named if (e := n.strip().lower()) in _READABLE | _REFUSED]


class _Unpacker:
    def __init__(self, encoding: str) -> None:
        self._deflate = encoding == "deflate"
        self._zlib = zlib.decompressobj(zlib.MAX_WBITS if self._deflate else zlib.MAX_WBITS | 16)
        self._head = b""

    def feed(self, data: bytes) -> Iterator[bytes]:
        """What `data` unpacks to, at most STEP bytes at a time."""
        if self._deflate:
            # "deflate" should carry a zlib header; some servers send it bare.
            self._head += data
            if len(self._head) < 2:
                return
            data, self._deflate = self._head, False
            if data[0] & 0x0F != 8 or int.from_bytes(data[:2]) % 31:
                self._zlib = zlib.decompressobj(-zlib.MAX_WBITS)
        while True:
            out = self._zlib.decompress(data, STEP)
            if out:
                yield out
            data = self._zlib.unconsumed_tail
            if self.done or (not data and len(out) < STEP):
                return

    @property
    def done(self) -> bool:
        return self._zlib.eof


async def body_chunks(response: httpx.Response) -> AsyncIterator[bytes]:
    """The unpacked body of a streamed response in small pieces. Raises
    httpx.DecodingError for a compression that is not read here."""
    encodings = _encodings(response)
    if len(encodings) > 1 or _REFUSED.intersection(encodings):
        raise httpx.DecodingError("The answer uses a compression that is not accepted.")
    unpacker = _Unpacker(encodings[0]) if encodings else None
    async for raw in response.stream:  # type: ignore[union-attr]  # as sent: aiter_bytes would unpack it
        if unpacker is None:
            yield raw
            continue
        try:
            for piece in unpacker.feed(raw):
                yield piece
        except zlib.error as e:
            raise httpx.DecodingError("The answer is not compressed the way it says.") from e
        if unpacker.done:
            return
