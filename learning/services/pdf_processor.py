from pypdf import PdfReader


def extract_pdf_text(pdf_file):
    """
    Extract text from a PDF while preserving page numbers.
    Returns a list of dictionaries containing page number and text.
    """

    reader = PdfReader(pdf_file)

    pages = []

    for page_number, page in enumerate(reader.pages, start=1):
        text = page.extract_text() or ""

        pages.append({
            "page": page_number,
            "text": text.strip(),
        })

    return pages