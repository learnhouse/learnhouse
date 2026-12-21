"""Reading Office documents and zip files somebody uploaded.

The sizes in a zip's directory are whatever its maker wrote, and a few
kilobytes can unpack to gigabytes, or to XML whose tree takes many times its
own size. So everything is counted while it is read: bytes per member and per
file, and elements per XML part.
"""

from __future__ import annotations

import zipfile
from collections.abc import Iterator
from xml.etree.ElementTree import Element, TreeBuilder  # builds only; parsing goes through defusedxml

from defusedxml import ElementTree as SafeET

# Everything read out of one file, and one XML part.
MAX_UNPACKED_BYTES = 80 * 1024 * 1024
MAX_XML_BYTES = 30 * 1024 * 1024
# Elements and attributes of one part kept in memory (up to some 200 bytes each).
MAX_XML_ITEMS = 1_000_000
STEP = 64 * 1024


class Unpacker:
    """Reads the members of one zip, within the limits above."""

    def __init__(self, z: zipfile.ZipFile) -> None:
        self.z = z
        self.left = MAX_UNPACKED_BYTES

    def read(self, member: str | zipfile.ZipInfo, limit: int) -> bytes | None:
        """The member's bytes, or None when missing or too big unpacked."""
        try:
            info = self.z.getinfo(member) if isinstance(member, str) else member
        except KeyError:
            return None
        # The other methods unpack a whole step at once, however big it gets.
        if info.file_size > limit or info.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            return None
        data = bytearray()
        with self.z.open(info) as f:
            while step := f.read(STEP):
                data += step
                self.left -= len(step)
                if len(data) > limit or self.left < 0:
                    return None
        return bytes(data)

    def xml(self, member: str) -> Element | None:
        """The tree of an XML part, or None when it cannot be read."""
        data = self.read(member, MAX_XML_BYTES)
        if not data:
            return None
        parser = SafeET.DefusedXMLParser(target=_FirstItems())
        parser.feed(data)
        return parser.close()


class _FirstItems:
    """Builds the tree of an XML part up to MAX_XML_ITEMS; the rest is checked
    but not kept."""

    def __init__(self) -> None:
        self.tree = TreeBuilder()
        self.left = MAX_XML_ITEMS
        self.skipping = 0

    def start(self, tag: str, attrs: dict[str, str]) -> None:
        self.left -= 1 + len(attrs)
        if self.skipping or self.left < 0:
            self.skipping += 1
        else:
            self.tree.start(tag, attrs)

    def end(self, tag: str) -> None:
        if self.skipping:
            self.skipping -= 1
        else:
            self.tree.end(tag)

    def data(self, text: str) -> None:
        if not self.skipping:
            self.tree.data(text)

    def close(self) -> Element:
        return self.tree.close()


def outermost(root: Element, tag: str) -> Iterator[Element]:
    """The elements with this tag, in order, without those inside another one:
    their text is part of the outer one's, and reading it once per level would
    let a few kilobytes of nested tables take minutes."""
    left = list(root)[::-1]
    while left:
        element = left.pop()
        if element.tag == tag:
            yield element
        else:
            left.extend(reversed(element))
