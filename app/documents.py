"""Extract bounded, source-labeled passages in a short-lived subprocess."""

import io
import json
import re
import shutil
import subprocess
import sys
import unicodedata
from pathlib import Path
from zipfile import ZipFile

PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


class InvalidDocument(ValueError):
    pass


def normalize(text):
    text = unicodedata.normalize("NFC", text.replace("\x00", " ").replace("\u00ad", ""))
    text = re.sub(r"(?<=[a-z])-\s*\n\s*(?=[a-z])", "", text)
    text = re.sub(r"(?<=[A-Za-z])([,;])(?=[A-Za-z])", r"\1 ", text)
    return " ".join(text.split())


def bad_spacing(text):
    words = re.findall(r"[A-Za-z]+", text)
    long = [word for word in words if len(word) >= 24]
    return any(len(word) >= 36 for word in long) or len(long) >= 2


def layout(page):
    import pymupdf as pdf

    flags = (
        pdf.TEXTFLAGS_DICT & ~pdf.TEXT_PRESERVE_IMAGES & ~pdf.TEXT_PRESERVE_LIGATURES
    )
    for block in page.get_text("dict", flags=flags, sort=True)["blocks"]:
        lines = block.get("lines", [])
        if not lines:
            continue
        text = normalize(
            "\n".join("".join(s["text"] for s in line["spans"]) for line in lines)
        )
        if text:
            heading = (
                len(text) < 140
                and len(lines) == 1
                and bool(lines[0]["spans"][0]["flags"] & pdf.TEXT_FONT_BOLD)
            )
            yield heading, text


def ocr(page):
    import pymupdf as pdf

    scale = min(3, 3000 / max(page.rect.width, page.rect.height, 1))
    image = page.get_pixmap(
        matrix=pdf.Matrix(scale, scale), colorspace=pdf.csGRAY, alpha=False
    )
    if min(image.samples, default=255) > 245:
        return []
    binary = shutil.which(
        "tesseract", path="/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
    )
    if not binary:
        raise InvalidDocument("OCR requires Tesseract with English language data.")
    try:
        result = subprocess.run(
            [binary, "stdin", "stdout", "-l", "eng"],
            input=image.tobytes("png"),
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env={"OMP_THREAD_LIMIT": "1"},
            timeout=12,
            check=True,
        )
    except subprocess.SubprocessError:
        raise InvalidDocument(
            f"OCR failed on page {page.number + 1}. Check Tesseract or upload a searchable PDF."
        ) from None
    return [
        (False, normalize(part))
        for part in re.split(r"\n\s*\n", result.stdout.decode())
        if part.strip()
    ]


def pdf_sections(raw):
    import pymupdf as pdf

    if not raw.startswith(b"%PDF-"):
        raise InvalidDocument("Choose a valid PDF.")
    with pdf.open(stream=raw, filetype="pdf") as reader:
        if reader.needs_pass:
            raise InvalidDocument("Provide an unlocked PDF.")
        if len(reader) > 500:
            raise InvalidDocument("Split the PDF into files of at most 500 pages.")
        for i, page in enumerate(reader, 1):
            blocks = list(layout(page))
            text = " ".join(t for _, t in blocks)
            suspicious = bad_spacing(text) or "\ufffd" in text
            if suspicious or not text or (len(text) < 35 and page.get_images()):
                alternate = ocr(page)
                recovered = " ".join(t for _, t in alternate)
                if (
                    recovered
                    and not bad_spacing(recovered)
                    and len(recovered) >= len(text) * 0.6
                ):
                    blocks = alternate
                elif suspicious or (not text and page.get_images()):
                    raise InvalidDocument(
                        f"Page {i} has unreadable text after OCR. Check the original PDF."
                    )
            group = []
            for heading, part in blocks:
                if group and (
                    heading or sum(map(len, group)) + len(group) + len(part) > 680
                ):
                    yield f"Page {i}", "\n\n".join(group)
                    group = []
                group.append(part)
            if group:
                yield f"Page {i}", "\n\n".join(group)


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
        if kind != "PDF":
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
            boundary = text.find(" ", end - 80, end)
            start = boundary + 1 if boundary >= 0 else end - 80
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
            timeout=75 if kind == "PDF" else 20,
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
