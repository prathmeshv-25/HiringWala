import re
from pathlib import Path
from dataclasses import dataclass

from app.services.parsing.pdf_parser import extract_text_from_pdf
from app.services.parsing.docx_parser import extract_text_from_docx
from app.services.parsing.ocr_service import ocr_pdf


@dataclass
class ExtractionResult:
    text: str
    method: str
    confidence: float
    status: str
    error_message: str | None = None


def clean_text(raw: str) -> str:
    # Normalize whitespaces, tabs, newlines
    text = re.sub(r"\r\n", "\n", raw)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def calculate_extraction_confidence(text: str) -> float:
    """Calculates extraction confidence based on typical resume structural markers:
    - Text length
    - Email presence
    - Phone number presence
    - Section headers (Education, Experience, Skills)
    """
    if not text or len(text) < 30:
        return 0.1

    score = 0.4  # base score for successful text extraction

    # Length test
    if len(text) > 200:
        score += 0.2
    elif len(text) > 100:
        score += 0.1

    # Contact markers
    has_email = bool(re.search(r"[\w\.-]+@[\w\.-]+\.\w+", text))
    has_phone = bool(re.search(r"(\+?\d{1,3}[-.\s]?)?\(?\d{3}\)?[-.\s]?\d{3}[-.\s]?\d{4}", text))

    if has_email:
        score += 0.15
    if has_phone:
        score += 0.1

    # Section markers
    sections = ["experience", "education", "skills", "projects", "summary", "work history"]
    lowered = text.lower()
    found_sections = sum(1 for s in sections if s in lowered)

    score += min(0.15, found_sections * 0.05)

    return round(min(1.0, score), 2)


def extract_resume_text(file_path: Path, file_type: str) -> ExtractionResult:
    """Orchestrates multi-format extraction (PDF, DOCX, OCR fallback)."""
    text = ""
    method = file_type.lower()

    if file_type.lower() == "pdf":
        text = extract_text_from_pdf(file_path)
        method = "pdfplumber"

        if len(text) < 50:
            ocr_text = ocr_pdf(file_path)
            if len(ocr_text) > len(text):
                text = ocr_text
                method = "ocr"

    elif file_type.lower() in ("docx", "doc"):
        text = extract_text_from_docx(file_path)
        method = "docx"

    else:
        try:
            with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                text = f.read()
            method = "plain_text"
        except Exception as e:
            return ExtractionResult(
                text="",
                method="unknown",
                confidence=0.0,
                status="failed",
                error_message=str(e),
            )

    cleaned = clean_text(text)
    confidence = calculate_extraction_confidence(cleaned)
    status = "completed" if len(cleaned) >= 30 else "failed"
    error = None if status == "completed" else "Insufficient readable text extracted from document."

    return ExtractionResult(
        text=cleaned,
        method=method,
        confidence=confidence,
        status=status,
        error_message=error,
    )
