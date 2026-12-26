"""Tests for the file_read tool."""

from __future__ import annotations

import pytest

from openjarvis.tools.file_read import FileReadTool


class TestFileReadTool:
    def test_spec(self):
        tool = FileReadTool()
        assert tool.spec.name == "file_read"
        assert tool.spec.category == "filesystem"

    def test_no_path(self):
        tool = FileReadTool()
        result = tool.execute(path="")
        assert result.success is False

    def test_file_not_found(self):
        tool = FileReadTool()
        result = tool.execute(path="/nonexistent/file.txt")
        assert result.success is False
        assert "File not found" in result.content

    def test_read_file(self, tmp_path):
        f = tmp_path / "test.txt"
        f.write_text("hello world\nsecond line\n", encoding="utf-8")
        tool = FileReadTool()
        result = tool.execute(path=str(f))
        assert result.success is True
        assert "hello world" in result.content
        assert result.metadata["size_bytes"] > 0

    def test_max_lines(self, tmp_path):
        f = tmp_path / "test.txt"
        f.write_text("line1\nline2\nline3\nline4\n", encoding="utf-8")
        tool = FileReadTool()
        result = tool.execute(path=str(f), max_lines=2)
        assert result.success is True
        assert "line1" in result.content
        assert "line2" in result.content
        assert "line3" not in result.content

    def test_allowed_dirs_blocks(self, tmp_path):
        f = tmp_path / "secret.txt"
        f.write_text("secret data", encoding="utf-8")
        tool = FileReadTool(allowed_dirs=["/some/other/dir"])
        result = tool.execute(path=str(f))
        assert result.success is False
        assert "Access denied" in result.content

    def test_allowed_dirs_permits(self, tmp_path):
        f = tmp_path / "ok.txt"
        f.write_text("ok data", encoding="utf-8")
        tool = FileReadTool(allowed_dirs=[str(tmp_path)])
        result = tool.execute(path=str(f))
        assert result.success is True
        assert "ok data" in result.content

    def test_directory_not_file(self, tmp_path):
        tool = FileReadTool()
        result = tool.execute(path=str(tmp_path))
        assert result.success is False
        assert "Not a file" in result.content

    def test_blocks_env_file(self, tmp_path):
        f = tmp_path / ".env"
        f.write_text("SECRET=foo", encoding="utf-8")
        tool = FileReadTool()
        result = tool.execute(path=str(f))
        assert result.success is False
        assert "sensitive" in result.content.lower()

    def test_blocks_pem_file(self, tmp_path):
        f = tmp_path / "server.pem"
        f.write_text("-----BEGIN CERTIFICATE-----", encoding="utf-8")
        tool = FileReadTool()
        result = tool.execute(path=str(f))
        assert result.success is False
        assert "sensitive" in result.content.lower()

    def test_blocks_credentials_json(self, tmp_path):
        f = tmp_path / "credentials.json"
        f.write_text('{"token": "abc"}', encoding="utf-8")
        tool = FileReadTool()
        result = tool.execute(path=str(f))
        assert result.success is False
        assert "sensitive" in result.content.lower()

    @pytest.mark.parametrize(
        "alias_name,target_name", [("notes.txt", ".env"), (".env", "notes.txt")]
    )
    def test_blocks_symlink_alias_to_sensitive_file(
        self, tmp_path, alias_name, target_name
    ):
        sensitive = tmp_path / target_name
        sensitive.write_text("SECRET=foo", encoding="utf-8")
        alias = tmp_path / alias_name
        try:
            alias.symlink_to(sensitive)
        except OSError:
            pytest.skip("filesystem does not permit creating symlinks")

        result = FileReadTool().execute(path=str(alias))

        assert result.success is False
        assert "sensitive" in result.content.lower()
        assert "SECRET=foo" not in result.content

    def test_allows_normal_py_files(self, tmp_path):
        f = tmp_path / "main.py"
        f.write_text("print('hello')", encoding="utf-8")
        tool = FileReadTool()
        result = tool.execute(path=str(f))
        assert result.success is True


def test_reads_the_words_of_a_document(tmp_path):
    from openjarvis.tools.file_read import FileReadTool
    from tests.memory.test_readers import deck

    file = tmp_path / "lecture.pptx"
    file.write_bytes(deck())
    tool = FileReadTool(allowed_dirs=[str(tmp_path)])
    result = tool.execute(path=str(file))
    assert result.success and "Coreference links mentions" in result.content

    file.write_bytes(b"junk")
    result = tool.execute(path=str(file))
    assert not result.success and "damaged" in result.content


def test_reads_only_the_pages_asked_for(tmp_path):
    pytest.importorskip("pdfplumber")
    from tests.memory.test_readers import pdf

    file = tmp_path / "slides.pdf"
    file.write_bytes(pdf("One", "Two", "Three", "Four"))
    tool = FileReadTool(allowed_dirs=[str(tmp_path)])

    def read(**asked):
        return tool.execute(path=str(file), **asked)

    assert read().content == "One\n\nTwo\n\nThree\n\nFour"
    assert read(pages="3").content == "Page 3\nThree"
    assert read(pages=3).content == "Page 3\nThree"
    assert read(pages="2-3").content == "Page 2\nTwo\n\nPage 3\nThree"
    assert read(pages="1, 4").content == "Page 1\nOne\n\nPage 4\nFour"
    assert read(pages="").content == read().content
    missing = read(pages="9")
    assert not missing.success and "It has 4 pages" in missing.content
    file.write_bytes(pdf("One", "", "Three"))
    assert "no text, maybe a picture" in read(pages="1-2").content
    assert "It has no text" in read(pages="2").content
    unclear = read(pages="the last one")
    assert not unclear.success and "Write it as 3 or 1-5" in unclear.content


def test_a_very_long_pdf_says_which_pages_were_read(tmp_path):
    pytest.importorskip("pdfplumber")
    from tests.memory.test_readers import pdf

    file = tmp_path / "book.pdf"
    file.write_bytes(pdf(*(f"Chapter {n} " + "word " * 4000 for n in range(1, 7))))
    tool = FileReadTool(allowed_dirs=[str(tmp_path)])

    start = tool.execute(path=str(file)).content
    assert "Chapter 3" in start and "Chapter 4" not in start
    assert start.endswith(
        "[This ends with page 3 of 6. The pages after that were not read. "
        "Ask for them by their numbers.]"
    )
    rest = tool.execute(path=str(file), pages="4-6").content
    assert "Page 4" in rest and "Chapter 6" in rest and "not read" not in rest


@pytest.mark.parametrize("pages", ["", "2"])
def test_a_scan_and_a_locked_or_damaged_pdf_say_what_is_wrong(tmp_path, pages):
    pytest.importorskip("pdfplumber")
    from tests.memory.test_readers import locked_pdf, pdf

    file = tmp_path / "scan.pdf"
    tool = FileReadTool(allowed_dirs=[str(tmp_path)])
    file.write_bytes(pdf("", "", ""))
    assert "It may be a scan" in tool.execute(path=str(file), pages=pages).content
    for unreadable in (locked_pdf(), b"%PDF-1.4 junk"):
        file.write_bytes(unreadable)
        result = tool.execute(path=str(file), pages=pages)
        assert not result.success
        assert "damaged or protected with a password" in result.content


def test_page_numbers_of_another_file_are_ignored(tmp_path):
    file = tmp_path / "notes.txt"
    file.write_text("line one\n")
    tool = FileReadTool(allowed_dirs=[str(tmp_path)])
    assert tool.execute(path=str(file), pages="2").content.strip() == "line one"
