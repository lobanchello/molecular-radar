"""Local document processing; no PDF download, OCR or untrusted code execution."""

from hashlib import sha256
from pathlib import Path


def pdf_text(path):
    from pypdf import PdfReader

    p = Path(path)
    data = p.read_bytes()
    if len(data) > 30_000_000:
        raise ValueError("PDF size limit exceeded")
    reader = PdfReader(p)
    if reader.is_encrypted or len(reader.pages) > 300:
        raise ValueError("Encrypted or oversized PDF")
    pages = []
    empty = []
    for i, page in enumerate(reader.pages, 1):
        text = page.extract_text() or ""
        if text.strip():
            pages.append(f"[page:{i}]\n{text}")
        else:
            empty.append(i)
    return {
        "content": "\n\n".join(pages),
        "artifact_sha256": sha256(data).hexdigest(),
        "empty_pages": empty,
        "limitations": ["PDF text layer only; OCR not performed"] if empty else [],
    }
