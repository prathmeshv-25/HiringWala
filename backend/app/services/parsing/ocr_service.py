from pathlib import Path


def ocr_pdf(file_path: Path) -> str:
    """Performs OCR on scanned PDFs using pdf2image and pytesseract if available."""
    try:
        from pdf2image import convert_from_path
        import pytesseract

        images = convert_from_path(str(file_path), first_page=1, last_page=5)
        text_pages: list[str] = []
        for img in images:
            extracted = pytesseract.image_to_string(img)
            if extracted.strip():
                text_pages.append(extracted)
        return "\n\n".join(text_pages).strip()
    except Exception:
        # Gracefully handle when tesseract executable is not on system path
        return ""
