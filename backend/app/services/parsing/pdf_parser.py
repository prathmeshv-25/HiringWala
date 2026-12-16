import re
from pathlib import Path


def extract_text_from_pdf(file_path: Path, max_pages: int = 15) -> str:
    """Extracts text from a PDF document using pdfplumber with page limits and regex stream fallback.
    Capped at max_pages (default 15) to prevent CPU and memory exhaustion attacks.
    """
    text_parts: list[str] = []

    try:
        import pdfplumber

        with pdfplumber.open(file_path) as pdf:
            for idx, page in enumerate(pdf.pages):
                if idx >= max_pages:
                    break
                extracted = page.extract_text()
                if extracted:
                    text_parts.append(extracted)
    except Exception as err:
        # Fallback to regex stream extraction if pdfplumber encounters an issue (read max 2MB)
        try:
            with open(file_path, "rb") as f:
                content = f.read(2 * 1024 * 1024).decode("latin1", errors="ignore")
                matches = re.findall(r"[A-Za-z0-9\s,.:;\-@()/\+#]{4,}", content)
                return "\n".join(matches)
        except Exception:
            return ""

    full_text = "\n\n".join(text_parts).strip()

    # If extracted text is very short, attempt raw byte stream regex (max 2MB)
    if len(full_text) < 50:
        try:
            with open(file_path, "rb") as f:
                content = f.read(2 * 1024 * 1024).decode("latin1", errors="ignore")
                matches = re.findall(r"[A-Za-z0-9\s,.:;\-@()/\+#]{4,}", content)
                raw_text = "\n".join(matches)
                if len(raw_text) > len(full_text):
                    return raw_text
        except Exception:
            pass

    return full_text
