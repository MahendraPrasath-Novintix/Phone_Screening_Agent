import io
import re

import pdfplumber

MAX_PDF_BYTES = 10 * 1024 * 1024
MAX_PDF_PAGES = 30

PHONE_RE = re.compile(r"(?<!\d)(?:\+?91[\s().-]*)?(?:0[\s().-]*)?([6-9]\d{4}[\s().-]*\d{5})(?!\d)")
NAME_SKIP = {
    "resume", "curriculum vitae", "cv", "profile", "professional summary",
    "contact", "contact details", "career objective",
}
ROLE_WORDS = {"engineer", "developer", "analyst", "manager", "consultant", "architect", "designer", "executive", "specialist", "intern"}


class ResumeExtractionError(ValueError):
    pass


def extract_resume(pdf_bytes: bytes) -> tuple[str, list[str]]:
    if not pdf_bytes.startswith(b"%PDF-"):
        raise ResumeExtractionError("Upload a valid PDF file")
    if len(pdf_bytes) > MAX_PDF_BYTES:
        raise ResumeExtractionError("PDF exceeds the 10 MB upload limit")
    try:
        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            if len(pdf.pages) > MAX_PDF_PAGES:
                raise ResumeExtractionError(f"PDF exceeds the {MAX_PDF_PAGES}-page limit")
            text = "\n".join(page.extract_text() or "" for page in pdf.pages).strip()
    except ResumeExtractionError:
        raise
    except Exception as exc:
        raise ResumeExtractionError("Could not read this PDF") from exc
    if not text:
        raise ResumeExtractionError("No selectable text found. Scanned/image-only PDFs need OCR before upload")
    phones: set[str] = set()
    for match in PHONE_RE.finditer(text):
        digits = re.sub(r"\D", "", match.group(0))
        if len(digits) >= 10:
            mobile = digits[-10:]
            if mobile[0] in "6789":
                phones.add(f"+91{mobile}")
    return text, sorted(phones)


def suggest_name(text: str) -> str | None:
    for raw_line in text.splitlines()[:20]:
        line = re.sub(r"\s+", " ", raw_line).strip(" \t|,-")
        if not line or len(line) > 70 or "@" in line or any(ch.isdigit() for ch in line):
            continue
        words = line.split()
        if line.casefold() in NAME_SKIP or not 2 <= len(words) <= 5:
            continue
        if any(word.casefold().strip(".,") in ROLE_WORDS for word in words):
            continue
        if all(re.fullmatch(r"[A-Za-z][A-Za-z'.-]*", word) for word in words):
            return line
    return None
