"""Extract untrusted research material without persisting the upload."""

import io
import os
import re
import stat
import subprocess
import sys
import threading
import zipfile


MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_TEXT_CHARS = 200_000
MAX_DOCX_ENTRIES = 512
MAX_DOCUMENT_BYTES = 4 * 1024 * 1024
MAX_EXPANDED_BYTES = 16 * 1024 * 1024
MAX_PDF_PAGES = 200
MAX_WORKER_BYTES = 256 * 1024 * 1024
_WORKER_SLOTS = threading.BoundedSemaphore(2)
_INVALID = 2
_LIMIT = 3
_UNAVAILABLE = 4
_WORD_NAMESPACES = (
    "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}",
    "{http://purl.oclc.org/ooxml/wordprocessingml/main}",
)
_BINARY_CONTROLS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]")


class _LimitExceeded(Exception):
    pass


def _join_text(parts):
    result = io.StringIO()
    for part in parts:
        if result.tell() + len(part) > MAX_TEXT_CHARS:
            raise _LimitExceeded
        result.write(part)
    return result.getvalue()


def _check_archive(archive):
    entries = archive.infolist()
    if len(entries) > MAX_DOCX_ENTRIES:
        raise _LimitExceeded
    names = set()
    expanded = 0
    for entry in entries:
        name = entry.filename
        if (name != entry.orig_filename or "\\" in name or ":" in name
                or any(part in ("", ".", "..") for part in name.removesuffix("/").split("/"))
                or name.casefold() in names or entry.flag_bits & 0x41
                or stat.S_ISLNK(entry.external_attr >> 16)
                or entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED)
                or entry.compress_size > MAX_FILE_BYTES
                or (entry.compress_type == zipfile.ZIP_STORED and entry.file_size != entry.compress_size)
                or (entry.file_size and not entry.compress_size)):
            raise ValueError
        names.add(name.casefold())
        expanded += entry.file_size
        if (expanded > MAX_EXPANDED_BYTES
                or entry.file_size > max(1024 * 1024, 200 * entry.compress_size)):
            raise _LimitExceeded
    document = archive.getinfo("word/document.xml")
    if document.file_size > MAX_DOCUMENT_BYTES:
        raise _LimitExceeded
    return document


def _word_parts(source):
    from defusedxml.ElementTree import iterparse

    stack: list[str] = []
    word = None
    nodes = 0
    seen_body = False
    separator = ""
    for event, element in iterparse(source, events=("start", "end"), forbid_dtd=True):
        tag = element.tag
        if event == "start":
            nodes += 1
            if nodes > 100_000 or len(stack) >= 64:
                raise _LimitExceeded
            if word is None:
                word = next((prefix for prefix in _WORD_NAMESPACES if tag == prefix + "document"), None)
                if word is None:
                    raise ValueError
            if tag == word + "body":
                if seen_body or len(stack) != 1:
                    raise ValueError
                seen_body = True
            if tag == word + "p" and word + "body" in stack:
                yield separator
                separator = "\n"
            stack.append(tag)
        else:
            if word is None or not stack:
                raise ValueError
            if word + "body" in stack:
                if tag == word + "tc":
                    separator = "\t"
                elif tag == word + "tr":
                    separator = "\n"
                elif word + "p" in stack:
                    if tag == word + "t":
                        yield element.text or ""
                    elif tag == word + "tab":
                        yield "\t"
                    elif tag in (word + "br", word + "cr"):
                        yield "\n"
            stack.pop()
            element.clear()
    if not seen_body:
        raise ValueError


def _docx_text(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        document = _check_archive(archive)
        with archive.open(document) as source:
            return _join_text(_word_parts(source))


def _pdf_parts(reader):
    if reader.is_encrypted:
        raise ValueError
    declared = reader.root_object["/Pages"]["/Count"]
    if declared > MAX_PDF_PAGES:
        raise _LimitExceeded
    pages = reader.pages
    if len(pages) > MAX_PDF_PAGES:
        raise _LimitExceeded
    if not declared or declared != len(pages):
        raise ValueError
    expanded = 0
    for index, page in enumerate(pages):
        contents = page.get_contents()
        if contents is not None:
            size = len(contents.get_data())
            expanded += size
            if size > MAX_DOCUMENT_BYTES or expanded > MAX_EXPANDED_BYTES:
                raise _LimitExceeded
        if index:
            yield "\n\n"
        yield page.extract_text() or ""


def _pdf_text(data):
    from pypdf import PdfReader, apply_configuration
    from pypdf.errors import LimitReachedError

    try:
        with apply_configuration(
            jbig2dec_binary=None,
            maximum_declared_stream_length=MAX_FILE_BYTES,
            array_based_stream_maximum_output_length=MAX_DOCUMENT_BYTES,
            zlib_maximum_output_length=MAX_DOCUMENT_BYTES,
            brotli_maximum_output_length=MAX_DOCUMENT_BYTES,
            lzw_maximum_output_length=MAX_DOCUMENT_BYTES,
            run_length_maximum_output_length=MAX_DOCUMENT_BYTES,
            image_maximum_buffer_size=MAX_DOCUMENT_BYTES,
            stream_decoding_work_maximum_length=MAX_EXPANDED_BYTES,
            stream_parsing_work_maximum_count=250_000,
            page_tree_maximum_entries=MAX_PDF_PAGES * 4,
            page_tree_maximum_depth=32,
            page_tree_maximum_page_entries=50_000,
            xform_maximum_invocations_per_extraction=500,
        ):
            reader = PdfReader(io.BytesIO(data), strict=True, xref_stream_maximum_entries=50_000)
            return _join_text(_pdf_parts(reader))
    except LimitReachedError:
        raise _LimitExceeded from None


def _limit_worker():
    if os.name != "posix":
        return
    import resource

    def restrict(kind, limit):
        current, hard = resource.getrlimit(kind)
        cap = min(value for value in (current, hard, limit) if value != resource.RLIM_INFINITY)
        resource.setrlimit(kind, (cap, cap))

    restrict(resource.RLIMIT_CORE, 0)
    restrict(resource.RLIMIT_FSIZE, 0)
    restrict(resource.RLIMIT_CPU, 5)
    if sys.platform != "darwin":
        restrict(resource.RLIMIT_AS, MAX_WORKER_BYTES)
        return

    def watch_rss():
        import time

        while True:
            if resource.getrusage(resource.RUSAGE_SELF).ru_maxrss > MAX_WORKER_BYTES:
                os._exit(_LIMIT)
            time.sleep(0.025)

    threading.Thread(target=watch_rss, daemon=True).start()


def _worker():
    try:
        _limit_worker()
        data = sys.stdin.buffer.read(MAX_FILE_BYTES + 1)
        if len(data) > MAX_FILE_BYTES:
            return _LIMIT
        extract = {"docx": _docx_text, "pdf": _pdf_text}[sys.argv[1]]
        sys.stdout.buffer.write(extract(data).encode("utf-8"))
        return 0
    except (_LimitExceeded, MemoryError, RecursionError):
        return _LIMIT
    except ImportError:
        return _UNAVAILABLE
    except Exception:
        return _INVALID


def _isolated_text(file_format, data):
    if not _WORKER_SLOTS.acquire(timeout=1):
        raise TimeoutError
    try:
        result = subprocess.run(
            [sys.executable, "-I", "-B", __file__, file_format],
            input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env={"PATH": ""}, timeout=8, check=False,
        )
    finally:
        _WORKER_SLOTS.release()
    if result.returncode == _LIMIT or result.returncode < 0:
        raise _LimitExceeded
    if result.returncode == _UNAVAILABLE:
        raise ImportError
    if result.returncode:
        raise ValueError
    return result.stdout.decode("utf-8")


def extract_research(filename: str, data: bytes) -> tuple[str, str]:
    """Return the normalized file format and untrusted, unrendered source text."""
    from fastapi import HTTPException

    if not isinstance(filename, str) or not isinstance(data, bytes) or not data:
        raise HTTPException(422, "研究文件无效或为空。")
    if len(data) > MAX_FILE_BYTES:
        raise HTTPException(413, "研究文件不能超过 2 MiB。")
    stem, _, suffix = filename.rpartition(".")
    file_format = suffix.lower()
    if (not stem.strip(". ") or re.search(r"[\\/:\x00-\x1f\x7f]", filename)
            or file_format not in ("md", "txt", "docx", "pdf")):
        raise HTTPException(422, "仅支持 MD、TXT、DOCX 和 PDF 研究文件。")
    try:
        if file_format in ("md", "txt"):
            text = data.decode("utf-8-sig")
            if text.startswith("%PDF-"):
                raise ValueError
        else:
            if file_format == "pdf" and not (data.startswith(b"%PDF-") and data.rstrip().endswith(b"%%EOF")):
                raise ValueError
            if file_format == "docx" and not data.startswith(b"PK\x03\x04"):
                raise ValueError
            text = _isolated_text(file_format, data)
        if len(text) > MAX_TEXT_CHARS:
            raise _LimitExceeded
        if not text.strip() or _BINARY_CONTROLS.search(text):
            raise ValueError
    except (_LimitExceeded, subprocess.TimeoutExpired):
        raise HTTPException(413, "研究正文超过 200000 字符或文件解析超过资源限制。") from None
    except (ImportError, OSError):
        raise HTTPException(503, "研究文件解析器暂不可用。") from None
    except ValueError:
        raise HTTPException(422, "研究文件格式无效、已加密或没有可提取的正文。") from None
    return file_format, text


if __name__ == "__main__":
    sys.exit(_worker())
