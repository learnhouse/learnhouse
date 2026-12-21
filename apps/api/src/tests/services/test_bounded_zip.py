"""Reading uploaded Office and zip files within limits (src/services/utils/bounded_zip.py)."""

import io
import zipfile

import pytest
from defusedxml.common import EntitiesForbidden

from src.services.utils import bounded_zip
from src.services.utils.bounded_zip import Unpacker, outermost


def _open(members: dict, compression: int = zipfile.ZIP_DEFLATED) -> Unpacker:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression) as z:
        for name, data in members.items():
            z.writestr(name, data)
    return Unpacker(zipfile.ZipFile(buf))


def test_a_member_is_read_up_to_its_limit():
    z = _open({"a.txt": b"a" * 100_000})
    assert z.read("a.txt", 100_000) == b"a" * 100_000
    assert z.read(z.z.getinfo("a.txt"), 99_999) is None
    assert z.read("missing.txt", 100) is None


def test_the_declared_size_is_not_trusted():
    z = _open({"a.txt": b"a" * 100_000})
    z.z.getinfo("a.txt").file_size = 10
    # The zip reader stops at the declared size, and the check of the whole fails.
    with pytest.raises(zipfile.BadZipFile):
        z.read("a.txt", 50_000)


def test_one_file_unpacks_to_a_limit_in_all(monkeypatch):
    monkeypatch.setattr(bounded_zip, "MAX_UNPACKED_BYTES", 12_000)
    z = _open({f"{n}.txt": b"a" * 5000 for n in range(3)})
    assert [z.read(f"{n}.txt", 5000) is not None for n in range(3)] == [True, True, False]


def test_only_ordinary_compression_is_unpacked():
    assert _open({"a.txt": "hello"}, zipfile.ZIP_BZIP2).read("a.txt", 100) is None
    assert _open({"a.txt": "hello"}, zipfile.ZIP_STORED).read("a.txt", 100) == b"hello"


def test_xml_keeps_the_first_elements(monkeypatch):
    assert _open({}).xml("a.xml") is None
    assert _open({"a.xml": ""}).xml("a.xml") is None

    wide = _open({"a.xml": "<a>" + "<b x='1'>t<c/></b>" * 10 + "</a>"})
    assert len(wide.xml("a.xml")) == 10
    monkeypatch.setattr(bounded_zip, "MAX_XML_ITEMS", 8)
    kept = wide.xml("a.xml")
    assert [b.text for b in kept] == ["t", "t"] and [len(b) for b in kept] == [1, 1]


def test_xml_entities_are_refused():
    with pytest.raises(EntitiesForbidden):
        _open({"a.xml": '<!DOCTYPE a [<!ENTITY x "y">]><a>&x;</a>'}).xml("a.xml")


def test_outermost_skips_what_is_inside_a_match():
    root = _open({"a.xml": "<a><x><r n='1'><r n='2'/></r></x><r n='3'/><y/></a>"}).xml("a.xml")
    assert [r.get("n") for r in outermost(root, "r")] == ["1", "3"]
