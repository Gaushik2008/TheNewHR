"""Safe parsing of untrusted resume uploads (PDF, DOCX, TXT) and ZIP archives."""
from __future__ import annotations

import io
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from .config import settings
from .utils import sha256_hex

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}
ZIP_LIMITS = {"max_entries": 200, "max_total_uncompressed": 50 * 1024 * 1024, "max_entry_size": 5 * 1024 * 1024}
PDF_MAGIC = b"%PDF-"
ZIP_MAGIC = b"PK\x03\x04"


@dataclass
class ParsedDocument:
    filename: str
    content_type: str
    kind: str
    ok: bool
    error: str = ""
    text: str = ""
    pages: list[dict] = field(default_factory=list)
    sha256: str = ""
    size_bytes: int = 0

    def page_for_line(self, line_no: int) -> int | None:
        """Map a 1-based line number to the source page when page data exists."""
        if not self.pages:
            return None
        cursor = 0
        for page in self.pages:
            count = page.get("lines", 0)
            if line_no <= cursor + count:
                return int(page.get("page", 1))
            cursor += count
        return int(self.pages[-1].get("page", len(self.pages)))


def _safe_name(filename: str) -> str:
    name = Path(filename or "resume.txt").name
    name = re.sub(r"[\x00-\x1f]", "", name)[:180]
    return name or "resume.txt"


def _count_lines(text: str) -> int:
    return len(text.splitlines()) if text else 0


def parse_document(filename: str, data: bytes, content_type: str = "") -> ParsedDocument:
    """Parse one uploaded document. Untrusted bytes are never executed."""
    name = _safe_name(filename)
    ext = Path(name).suffix.lower()
    doc = ParsedDocument(
        filename=name,
        content_type=content_type or "application/octet-stream",
        kind=ext.lstrip(".") or "unknown",
        ok=False,
        sha256=sha256_hex(data),
        size_bytes=len(data),
    )
    if len(data) == 0:
        doc.error = "The file is empty."
        return doc
    if len(data) > settings.max_upload_bytes:
        doc.error = "The file is larger than the upload limit."
        return doc
    if ext not in ALLOWED_EXTENSIONS and not (
        data.startswith(PDF_MAGIC) or data.startswith(ZIP_MAGIC)
    ):
        doc.error = "Unsupported file type. Use PDF, DOCX or TXT."
        return doc
    try:
        if ext == ".pdf" or data.startswith(PDF_MAGIC):
            doc.kind = "pdf"
            doc.content_type = "application/pdf"
            # pdfminer.six only: text extraction needs no image library (pdfplumber pulled in Pillow for rendering).
            from pdfminer.high_level import extract_pages  # lazy import
            from pdfminer.layout import LTTextContainer

            pages: list[dict] = []
            chunks: list[str] = []
            layouts = list(extract_pages(io.BytesIO(data), maxpages=41))
            if len(layouts) > 40:
                doc.error = "The PDF has too many pages (limit 40)."
                return doc
            for i, layout in enumerate(layouts, start=1):
                raw = "".join(el.get_text() for el in layout if isinstance(el, LTTextContainer))
                page_text = "\n".join(line.rstrip() for line in raw.splitlines() if line.strip())
                pages.append({"page": i, "text": page_text, "lines": _count_lines(page_text)})
                chunks.append(page_text)
            doc.pages = pages
            doc.text = "\n".join(chunks).strip()
        elif ext == ".docx" or data.startswith(ZIP_MAGIC):
            doc.kind = "docx"
            doc.content_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
            import docx  # python-docx

            document = docx.Document(io.BytesIO(data))
            lines = [p.text for p in document.paragraphs]
            for table in document.tables:
                for row in table.rows:
                    lines.append(" | ".join(cell.text for cell in row.cells))
            text = "\n".join(lines).strip()
            doc.pages = [{"page": 1, "text": text, "lines": _count_lines(text)}]
            doc.text = text
        else:
            doc.kind = "txt"
            doc.content_type = "text/plain"
            decoded = data.decode("utf-8", errors="replace")
            doc.text = decoded.strip()
            doc.pages = [{"page": 1, "text": doc.text, "lines": _count_lines(doc.text)}]
    except Exception:
        doc.error = "The document could not be read. Check that it is valid and not password-protected."
        return doc
    if not doc.text.strip():
        doc.error = "No readable text was found in the document."
        return doc
    if len(doc.text) > settings.max_resume_chars:
        doc.text = doc.text[: settings.max_resume_chars]
    doc.ok = True
    return doc


def safe_extract_zip(data: bytes) -> tuple[list[tuple[str, bytes]], str]:
    """Extract supported files from a ZIP with strict anti-bomb and traversal limits."""
    if len(data) > settings.max_upload_bytes * 4:
        return [], "The archive is larger than the limit."
    try:
        archive = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        return [], "The archive is not a valid ZIP file."
    files: list[tuple[str, bytes]] = []
    total = 0
    with archive:
        infos = archive.infolist()
        if len(infos) > ZIP_LIMITS["max_entries"]:
            return [], "The archive contains too many files."
        for info in infos:
            if info.is_dir():
                continue
            raw_name = info.filename.replace("\\", "/")
            if raw_name.startswith("/") or ".." in raw_name.split("/"):
                return [], "The archive contains an unsafe path."
            if info.file_size > ZIP_LIMITS["max_entry_size"]:
                return [], "An archive entry is too large."
            total += info.file_size
            if total > ZIP_LIMITS["max_total_uncompressed"]:
                return [], "The archive expands beyond the safety limit."
            ext = Path(raw_name).suffix.lower()
            if ext not in ALLOWED_EXTENSIONS:
                continue
            with archive.open(info) as handle:
                content = handle.read(ZIP_LIMITS["max_entry_size"] + 1)
            if len(content) > ZIP_LIMITS["max_entry_size"]:
                return [], "An archive entry is too large."
            files.append((_safe_name(raw_name), content))
    if not files:
        return [], "No supported resume files were found in the archive."
    return files, ""
