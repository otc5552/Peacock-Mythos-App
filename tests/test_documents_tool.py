"""Peacock Mythos documents tool: office files, Arabic RTL, archives."""

import pytest

from peacock_mythos.tools.documents import Documents, is_arabic


@pytest.fixture()
def docs(tmp_path):
    return Documents(workspace=tmp_path)


def test_is_arabic():
    assert is_arabic("مرحبا")
    assert not is_arabic("hello")


@pytest.mark.asyncio
async def test_docx_roundtrip_arabic(docs):
    pytest.importorskip("docx")
    await docs.execute(action="create_docx", path="تقرير.docx", title="تقرير",
                       paragraphs=["مرحبا بالعالم", "Hello"])
    await docs.execute(action="replace_docx", path="تقرير.docx",
                       find="العالم", replace="مصطفى")
    result = await docs.execute(action="read", path="تقرير.docx")
    assert "مرحبا بمصطفى" in result.output


@pytest.mark.asyncio
async def test_zip_roundtrip(docs, tmp_path):
    (tmp_path / "a.txt").write_text("أهلا", encoding="utf-8")
    await docs.execute(action="zip", path="all.zip", sources=["a.txt"])
    listing = await docs.execute(action="read", path="all.zip")
    assert "a.txt" in listing.output
    await docs.execute(action="unzip", path="all.zip", dest="out")
    assert (tmp_path / "out" / "a.txt").read_text(encoding="utf-8") == "أهلا"
