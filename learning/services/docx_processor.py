
from docx import Document


def extract_docx_text(file_path):
    """
    Extract text from a Word document.
    Accepts a file path or a file-like object.
    """
    document = Document(file_path)

    paragraphs = [
        paragraph.text.strip()
        for paragraph in document.paragraphs
        if paragraph.text.strip()
    ]

    return "\n".join(paragraphs)
