"""Extract bounded, source-labeled passages in a short-lived subprocess."""

import io
import json
import subprocess
import sys
from pathlib import Path
from zipfile import ZipFile

PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class InvalidDocument(ValueError):
    pass


def pdf_sections(raw):
    from pypdf import PdfReader

    if not raw.startswith(b"%PDF-"):
        raise InvalidDocument("Choose a valid PDF.")
    reader = PdfReader(io.BytesIO(raw))
    if reader.is_encrypted:
        raise InvalidDocument("Provide an unlocked PDF.")
    if len(reader.pages) > 500:
        raise InvalidDocument("Split the PDF into files of at most 500 pages.")
    for i, page in enumerate(reader.pages, 1):
        yield f"Page {i}", page.extract_text()


def word_sections(raw):
    from defusedxml.ElementTree import fromstring

    with ZipFile(io.BytesIO(raw)) as archive:
        if (
            len(archive.infolist()) > 3000
            or archive.getinfo("word/document.xml").file_size > 16 * 1024**2
        ):
            raise InvalidDocument("This DOCX is too large to unpack.")
        root = fromstring(archive.read("word/document.xml"), forbid_dtd=True)
    ns = root.tag.split("}")[0] + "}"
    body = root.find(ns + "body")
    if body is None:
        raise InvalidDocument("Missing Word document body.")

    def text(node):
        return "".join(
            (e.text or "")
            if e.tag == ns + "t"
            else " "
            if e.tag in (ns + "br", ns + "tab")
            else ""
            for e in node.iter()
        )

    paragraph = table = 0
    for block in body:
        if block.tag == ns + "p":
            paragraph += 1
            yield f"Paragraph {paragraph}", text(block)
        elif block.tag == ns + "tbl":
            table += 1
            for n, row in enumerate(block.findall(ns + "tr"), 1):
                yield (
                    f"Table {table}, row {n}",
                    " | ".join(
                        " ".join(text(p) for p in cell.iter(ns + "p"))
                        for cell in row.findall(ns + "tc")
                    ).strip(" |"),
                )


def extract(raw, kind):
    rows = []
    size = 0
    sections = pdf_sections if kind == "PDF" else word_sections
    for label, text in sections(raw):
        text = " ".join(text.replace("\x00", " ").split())
        size += len(text)
        if size > 2_000_000:
            raise InvalidDocument("Split the document into smaller files.")
        start = 0
        while start < len(text):
            end = min(start + 680, len(text))
            if end < len(text):
                split = text.rfind(" ", start + 400, end)
                if split != -1:
                    end = split
            rows.append((label, kind, text[start:end].strip()))
            if len(rows) > 25000:
                raise InvalidDocument("Too many passages. Split the document.")
            if end == len(text):
                break
            start = end - 80
    if not rows:
        raise InvalidDocument("No searchable text found. For scans, run OCR first.")
    return rows


def read_document(raw, kind):
    try:
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(Path(__file__).resolve()), kind],
            env={},
            input=raw,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=20,
            check=True,
        )
        data = json.loads(result.stdout)
    except subprocess.SubprocessError:
        raise InvalidDocument(
            "Unable to read this file. Check the format or split it into smaller files."
        ) from None
    if "error" in data:
        raise InvalidDocument(data["error"])
    return data["rows"]


if __name__ == "__main__":
    if sys.platform == "linux":
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024**2,) * 2)
    try:
        payload = {"rows": extract(sys.stdin.buffer.read(), sys.argv[1])}
    except InvalidDocument as error:
        payload = {"error": str(error)}
    sys.stdout.buffer.write(json.dumps(payload, ensure_ascii=False).encode())
