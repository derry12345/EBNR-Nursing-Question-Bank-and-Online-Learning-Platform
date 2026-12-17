"""Safe document import pipeline for Practice, CAT and RAT question sets."""
import hashlib
import re
from pathlib import Path

from django.db import transaction
from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph
from pypdf import PdfReader

from .models import Answer, Question
from .management.commands.import_questions import (
    parse_questions, format_events, extract_letter_answers,
)


def _events_from_docx(file_obj):
    file_obj.seek(0)
    doc = Document(file_obj)
    events = []
    for element in doc.element.body.iterchildren():
        if element.tag.endswith('}p'):
            value = Paragraph(element, doc).text.strip()
            if value:
                events.append(('paragraph', value))
        elif element.tag.endswith('}tbl'):
            table = Table(element, doc)
            rows = []
            for row in table.rows:
                rows.append(' | '.join(c.text.strip().replace('\n', ' / ') for c in row.cells))
            if rows:
                events.append(('table', '\n'.join(rows)))
    return events


def _events_from_pdf(file_obj):
    file_obj.seek(0)
    reader = PdfReader(file_obj)
    events = []
    for page_no, page in enumerate(reader.pages, start=1):
        text = page.extract_text() or ''
        if not text.strip():
            continue
        for line in text.splitlines():
            line = line.strip()
            if not line:
                continue
            # Normalize common PDF answer-key labels for the shared parser.
            line = re.sub(r'^(?:Correct\s+)?Answer\s*:', 'Answer Key:', line, flags=re.IGNORECASE)
            events.append(('paragraph', line))
    if not events:
        raise ValueError('This PDF contains no extractable text. Scanned PDFs require OCR before import.')
    return events


def import_question_document(document_record):
    path = Path(document_record.file.path)
    suffix = path.suffix.lower()
    if suffix == '.docx':
        events = _events_from_docx(document_record.file)
    elif suffix == '.pdf':
        events = _events_from_pdf(document_record.file)
    else:
        raise ValueError('Only .docx and text-based .pdf files are supported.')

    parsed = parse_questions(events)
    if not parsed:
        raise ValueError('No recognizable question headings were found. Use numbered headings such as "Question 1:" or "Question 1 -".')

    ready = []
    for item in parsed:
        question_body = format_events(item['question_parts'])
        context = format_events(item['context'])
        explanation = format_events(item['explanation_parts'])
        if not question_body.strip():
            continue
        if context:
            question_body = 'CASE CONTEXT\n' + context + '\n\nQUESTION\n' + question_body
        answers, validated = extract_letter_answers(item)
        # Preserve matrix/dropdown source structures for the existing practice renderer.
        if not validated and not explanation.strip():
            # Do not silently publish a question with no key or answer structure.
            continue
        ready.append({
            'question_text': question_body,
            'explanation': explanation,
            'answers': answers,
        })

    if not ready:
        raise ValueError('Questions were detected, but none had a usable answer key or answer structure. Nothing was imported.')

    with transaction.atomic():
        for item in ready:
            q = Question.objects.create(
                chapter=document_record.chapter,
                question_text=item['question_text'],
                explanation=item['explanation'],
                difficulty='medium',
                source_document=path.name,
                source_page=None,
                category=document_record.category,
            )
            Answer.objects.bulk_create([
                Answer(question=q, answer_text=a['text'][:500], is_correct=a['is_correct'])
                for a in item['answers']
            ])
    return len(ready)


def file_sha256(uploaded_file):
    digest = hashlib.sha256()
    for chunk in uploaded_file.chunks():
        digest.update(chunk)
    uploaded_file.seek(0)
    return digest.hexdigest()
