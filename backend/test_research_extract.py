import io
import subprocess
import unittest
import zipfile
from importlib.util import find_spec
from unittest.mock import patch

from fastapi import HTTPException

from backend.app.services import research_extract as research


def _archive(document, extra=(), compression=zipfile.ZIP_DEFLATED):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=compression) as archive:
        archive.writestr("word/document.xml", document)
        for name, content in extra:
            archive.writestr(name, content)
    return buffer.getvalue()


def _docx(body, extra=()):
    return _archive(
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body}</w:body></w:document>", extra,
    )


def _paragraph(text):
    return f"<w:p><w:r><w:t>{text}</w:t></w:r></w:p>"


def _pdf(*pages, password=None):
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    for text in pages:
        page = writer.add_blank_page(300, 400)
        if text is None:
            continue
        font = DictionaryObject({
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        })
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
        })
        stream = DecodedStreamObject()
        stream.set_data(text if isinstance(text, bytes) else f"BT /F1 12 Tf 20 50 Td ({text}) Tj ET".encode())
        page.replace_contents(stream.flate_encode())
    if password is not None:
        writer.encrypt(password)
    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


class ResearchExtraction(unittest.TestCase):
    def assert_rejected(self, filename, data, status=422):
        with self.assertRaises(HTTPException) as raised:
            research.extract_research(filename, data)
        self.assertEqual(raised.exception.status_code, status)
        self.assertNotIn("PRIVATE", str(raised.exception))
        self.assertNotIn(filename, str(raised.exception.detail))

    def test_utf8_bom_preserves_markdown_whitespace_and_line_endings(self):
        content = "  # 笔记\r\n\t[来源](https://example.invalid) 🐋  \n"
        self.assertEqual(research.extract_research("简史.Md", content.encode("utf-8-sig")), ("md", content))
        self.assertEqual(research.extract_research("简史.TxT", content.encode()), ("txt", content))

    def test_invalid_inputs_do_not_echo_contents_or_filename(self):
        for filename, data in (
            ("PRIVATE.doc", b"PRIVATE"), ("PRIVATE", b"PRIVATE"), (".txt", b"PRIVATE"),
            ("../PRIVATE.md", b"PRIVATE"), ("PRIVATE.txt.exe", b"PRIVATE"),
            ("PRIVATE.txt", b""), ("PRIVATE.txt", b"\xef\xbb\xbf\n \t"),
            ("PRIVATE.md", b"PRIVATE\xff"), ("PRIVATE.txt", b"PRIVATE\x00"),
            ("PRIVATE.txt", b"%PDF-1.7 PRIVATE"), ("PRIVATE.pdf", b"PRIVATE"),
            ("PRIVATE.docx", b"PRIVATE"), ("PRIVATE.docx", b"PK\x03\x04PRIVATE"),
        ):
            with self.subTest(filename=filename, size=len(data)):
                self.assert_rejected(filename, data)

    def test_character_limit_counts_unicode_and_whitespace_without_truncation(self):
        content = "字" * 200_000
        self.assertEqual(research.extract_research("资料.txt", content.encode("utf-8-sig")), ("txt", content))
        self.assert_rejected("资料.txt", (content + " ").encode(), 413)

    def test_oversized_upload_rejected_before_parsing(self):
        with patch.object(research.subprocess, "run") as run:
            self.assert_rejected("PRIVATE.pdf", b"%PDF-" + bytes(2 * 1024 * 1024 - 9) + b"%%EOF", 413)
            run.assert_not_called()

    def test_timeout_and_worker_resource_failure_are_bounded(self):
        with patch.object(research.subprocess, "run", side_effect=subprocess.TimeoutExpired("PRIVATE", 8)):
            self.assert_rejected("PRIVATE.pdf", b"%PDF-1.6 PRIVATE %%EOF", 413)
        with patch.object(research.subprocess, "run", return_value=subprocess.CompletedProcess([], -9)):
            self.assert_rejected("PRIVATE.pdf", b"%PDF-1.6 PRIVATE %%EOF", 413)

    def test_busy_worker_pool_does_not_queue_forever_or_spawn_more_processes(self):
        with patch.object(research, "_WORKER_SLOTS") as slots, patch.object(research.subprocess, "run") as run:
            slots.acquire.return_value = False
            self.assert_rejected("PRIVATE.pdf", b"%PDF-1.6 PRIVATE %%EOF", 503)
            slots.acquire.assert_called_once_with(timeout=1)
            slots.release.assert_not_called()
            run.assert_not_called()

    @unittest.skipUnless(find_spec("defusedxml"), "DOCX parser not installed")
    def test_docx_reading_order_runs_breaks_and_table_cells(self):
        document = _docx(
            '<w:p><w:r><w:t xml:space="preserve">  前</w:t><w:tab/><w:t>言</w:t></w:r>'
            '<w:hyperlink><w:r><w:t>链接</w:t><w:br/><w:t>次行</w:t></w:r></w:hyperlink></w:p>'
            f'<w:tbl><w:tr><w:tc>{_paragraph("甲")}</w:tc><w:tc>{_paragraph("乙")}</w:tc></w:tr>'
            f'<w:tr><w:tc>{_paragraph("丙")}</w:tc><w:tc>{_paragraph("丁")}</w:tc></w:tr></w:tbl>'
            f'{_paragraph("尾声")}',
            [("word/_rels/document.xml.rels", b'<Relationship Target="https://example.invalid/PRIVATE"/>'),
             ("word/header1.xml", _paragraph("PRIVATE"))],
        )
        self.assertEqual(research.extract_research("样例.DOCX", document),
                         ("docx", "  前\t言链接\n次行\n甲\t乙\n丙\t丁\n尾声"))

    @unittest.skipUnless(find_spec("defusedxml"), "DOCX parser not installed")
    def test_docx_rejects_invalid_xml_doctype_empty_and_wrong_structure(self):
        for content in (
            _archive("<PRIVATE>"), _archive("<document><body>PRIVATE</body></document>"),
            _archive('<!DOCTYPE document><document xmlns="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                     '<body><p><r><t>PRIVATE</t></r></p></body></document>'),
            _archive('<!DOCTYPE document [<!ENTITY secret "PRIVATE">]>'
                     '<document xmlns="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                     '<body><p><r><t>&secret;</t></r></p></body></document>'),
            _docx("<w:p/>"), _docx("<w:t>PRIVATE</w:t>"),
        ):
            with self.subTest(size=len(content)):
                self.assert_rejected("PRIVATE.docx", content)

    def test_docx_rejects_unsafe_names_ambiguous_parts_and_links(self):
        link = zipfile.ZipInfo("word/link")
        link.external_attr = 0o120777 << 16
        for name in ("../PRIVATE", "word/../PRIVATE", "C:/PRIVATE", "word\\PRIVATE", "WORD/document.xml", link):
            with self.subTest(name=name):
                self.assert_rejected("PRIVATE.docx", _docx(_paragraph("text"), [(name, b"PRIVATE")]))

    @unittest.skipUnless(find_spec("defusedxml"), "DOCX parser not installed")
    def test_docx_character_and_exact_upload_limits(self):
        content = "a" * 200_000
        self.assertEqual(research.extract_research("limit.docx", _docx(_paragraph(content))), ("docx", content))
        self.assert_rejected("limit.docx", _docx(_paragraph(content) + _paragraph("")), 413)
        document = _docx(_paragraph("text"))
        with zipfile.ZipFile(io.BytesIO(document)) as archive:
            source = archive.read("word/document.xml")
        overhead = len(_archive(source, [("padding", b"")], zipfile.ZIP_STORED))
        document = _archive(source, [("padding", bytes(2 * 1024 * 1024 - overhead))], zipfile.ZIP_STORED)
        self.assertEqual(len(document), 2 * 1024 * 1024)
        self.assertEqual(research.extract_research("limit.docx", document), ("docx", "text"))

    @unittest.skipUnless(find_spec("defusedxml"), "DOCX parser not installed")
    def test_docx_bounds_expansion_entry_count_and_nesting(self):
        for document in (
            _docx(_paragraph("text"), [("word/media/image.bin", bytes(2 * 1024 * 1024))]),
            _docx(_paragraph("text"), [(f"part{index}", b"") for index in range(512)]),
            _docx("<w:sdt>" * 65 + _paragraph("text") + "</w:sdt>" * 65),
        ):
            with self.subTest(size=len(document)):
                self.assert_rejected("limit.docx", document, 413)

    @unittest.skipUnless(find_spec("pypdf"), "PDF parser not installed")
    def test_pdf_text_in_page_order_and_no_extracted_image_text(self):
        self.assertEqual(research.extract_research("notes.PDF", _pdf("First", "Second")),
                         ("pdf", "First\n\nSecond"))
        self.assert_rejected("scan.pdf", _pdf(None, None))
        self.assert_rejected("scan.pdf", _pdf(b"q 10 0 0 10 10 10 cm BI /W 1 /H 1 /BPC 8 /CS /G ID x EI Q"))

    @unittest.skipUnless(find_spec("pypdf"), "PDF parser not installed")
    def test_pdf_rejects_encryption_even_with_empty_password_and_malformed_data(self):
        for data in (_pdf("PRIVATE", password=""), _pdf("PRIVATE", password="secret"),
                     _pdf("PRIVATE", "more").replace(b"/Count 2", b"/Count 1"),
                     b"%PDF-1.7\nPRIVATE\n%%EOF", _pdf("PRIVATE")[:-12]):
            with self.subTest(size=len(data)):
                self.assert_rejected("PRIVATE.pdf", data)

    @unittest.skipUnless(find_spec("pypdf"), "PDF parser not installed")
    def test_pdf_page_count_expansion_and_combined_text_limits(self):
        boundary = _pdf("a" * 99_999, "b" * 99_999)
        self.assertEqual(len(research.extract_research("limit.pdf", boundary)[1]), 200_000)
        for data in (_pdf(*([None] * 201)), _pdf(b" " * (4 * 1024 * 1024 + 1)),
                     _pdf(*([None] * 201)).replace(b"/Count 201", b"/Count 001"),
                     _pdf("a" * 100_000, "b" * 100_000)):
            with self.subTest(size=len(data)):
                self.assert_rejected("limit.pdf", data, 413)


if __name__ == "__main__":
    unittest.main()
