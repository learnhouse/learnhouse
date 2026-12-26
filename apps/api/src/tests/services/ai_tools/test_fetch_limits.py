"""Limits on what the content tools fetch: compressed answers are unpacked in
small steps, and an outside address the chat was not given needs a person."""

import gzip
import zlib

import httpx
import pytest

from src.services.utils.bounded_body import STEP, body_chunks

MB = 1024 * 1024
TEXT = b"<p>Tides rise and fall twice a day.</p>" * 5000


class Wire(httpx.AsyncByteStream):
    """A body as it comes off the network, in pieces; counts what is taken."""

    def __init__(self, data: bytes, size: int = 1000):
        self.pieces = [data[i:i + size] for i in range(0, len(data), size)]
        self.taken = 0

    async def __aiter__(self):
        for piece in self.pieces:
            self.taken += 1
            yield piece


def answer(data: bytes, encoding: str | None = None, size: int = 1000) -> httpx.Response:
    headers = {"content-type": "text/html", **({"content-encoding": encoding} if encoding else {})}
    return httpx.Response(200, headers=headers, stream=Wire(data, size))


async def read(response) -> bytes:
    out = b""
    async for chunk in body_chunks(response):
        assert len(chunk) <= STEP
        out += chunk
    return out


def bare_deflate(data: bytes) -> bytes:
    packer = zlib.compressobj(wbits=-zlib.MAX_WBITS)
    return packer.compress(data) + packer.flush()


@pytest.mark.parametrize("data,encoding", [
    (TEXT, None), (TEXT, "identity"), (TEXT, "aws-chunked"), (gzip.compress(TEXT), "gzip"),
    (gzip.compress(TEXT) + b"junk" * 1000, "GZIP, identity"), (zlib.compress(TEXT), "deflate"), (bare_deflate(TEXT), "deflate"),
])
@pytest.mark.parametrize("size", [1, 1000])
async def test_ordinary_answers_are_read_whole(data, encoding, size):
    assert await read(answer(data, encoding, size)) == TEXT


@pytest.mark.parametrize("data,encoding", [
    (gzip.compress(gzip.compress(TEXT)), "gzip, gzip"), (TEXT, "br"), (TEXT, "zstd"), (TEXT, "gzip"),
])
async def test_other_compressions_are_refused(data, encoding):
    with pytest.raises(httpx.DecodingError):
        await read(answer(data, encoding))


PICTURE = "Cells.\n\n![x](https://evil.test/x.png?d=secret)"


