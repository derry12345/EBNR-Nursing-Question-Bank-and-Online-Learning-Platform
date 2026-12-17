
import re
from pathlib import Path

from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from learning.models import Chapter, Question, Answer


QUESTION_TITLE = re.compile(r"^(?:Question\s+)?\d+\s*[-:.)]", re.IGNORECASE)
CASE_TITLE = re.compile(r"^Case Study\s+\d+\s*:", re.IGNORECASE)
ANSWER_KEY = re.compile(r"^Answer Key\s*:", re.IGNORECASE)
OPTION = re.compile(r"^\s*([A-H])\.\s*(.+)$")
NOTE_UPDATE = re.compile(
    r"^Nurses['’]?\s+Note\s+Update\b", re.IGNORECASE
)
LETTER_KEY = re.compile(r"^\s*([A-H](?:\s*,\s*[A-H])*)\s*$")


def read_document_events(document):
    """Read paragraphs and tables in their original document order."""
    events = []

    for element in document.element.body.iterchildren():
        if element.tag.endswith("}p"):
            text = Paragraph(element, document).text.strip()
            if text:
                events.append(("paragraph", text))

        elif element.tag.endswith("}tbl"):
            table = Table(element, document)
            rows = []

            for row in table.rows:
                cells = [
                    cell.text.strip().replace("\n", " / ")
                    for cell in row.cells
                ]
                rows.append(" | ".join(cells))

            if rows:
                events.append(("table", "\n".join(rows)))

    return events


def format_events(events):
    """Turn paragraphs and tables into readable plain text."""
    output = []

    for kind, text in events:
        if kind == "table":
            output.append("[CLINICAL/QUESTION TABLE]\n" + text)
        else:
            output.append(text)

    return "\n\n".join(output).strip()


def parse_questions(events):
    """Separate question content, clinical context, and answer material."""
    questions = []
    pending_context = []
    current = None

    for event in events:
        kind, text = event

        if kind == "paragraph" and QUESTION_TITLE.match(text):
            if current is not None:
                questions.append(current)

            current = {
                "title": text,
                "context": list(pending_context),
                "question_parts": [event],
                "explanation_parts": [],
                "in_explanation": False,
            }
            pending_context = []
            continue

        if kind == "paragraph" and CASE_TITLE.match(text):
            if current is not None:
                questions.append(current)
                current = None

            # Start fresh with this case's own clinical narrative.
            pending_context = [event]
            continue

        if current is not None and kind == "paragraph":
            if NOTE_UPDATE.match(text):
                # This update belongs with the next question.
                questions.append(current)
                current = None
                pending_context = [event]
                continue

            if ANSWER_KEY.match(text):
                current["in_explanation"] = True
                current["explanation_parts"].append(event)
                continue

        if current is not None:
            if current["in_explanation"]:
                current["explanation_parts"].append(event)
            else:
                current["question_parts"].append(event)
        else:
            pending_context.append(event)

    if current is not None:
        questions.append(current)

    return questions


def extract_letter_answers(question):
    """Return letter-labelled options and correct letters when unambiguous."""
    options = {}

    for kind, text in question["question_parts"]:
        if kind != "paragraph":
            continue

        match = OPTION.match(text)
        if match:
            letter, option_text = match.groups()
            options[letter] = option_text.strip()

    answer_key_text = next(
        (
            text.partition(":")[2].strip()
            for kind, text in question["explanation_parts"]
            if kind == "paragraph" and ANSWER_KEY.match(text)
        ),
        "",
    )

    match = LETTER_KEY.fullmatch(answer_key_text)
    if not match or not options:
        return [], False

    correct_letters = {
        letter.strip()
        for letter in match.group(1).split(",")
    }

    # Never create misleading answers if a key refers to a missing option.
    if not correct_letters.issubset(options):
        return [], False

    answers = [
        {
            "text": f"{letter}. {option_text}",
            "is_correct": letter in correct_letters,
        }
        for letter, option_text in options.items()
    ]

    return answers, True


class Command(BaseCommand):
    help = (
        "Import nursing DOCX questions. Preview is the default; "
        "use --commit to write to the database."
    )

    def add_arguments(self, parser):
        parser.add_argument("document", help="Path to the .docx file")
        parser.add_argument(
            "--chapter-id",
            type=int,
            required=True,
            help="Existing chapter ID for the imported questions",
        )
        parser.add_argument(
            "--commit",
            action="store_true",
            help="Save questions to the database; otherwise preview only",
        )

    def handle(self, *args, **options):
        path = Path(options["document"])

        if not path.is_file():
            raise CommandError(f"Document not found: {path}")

        if path.suffix.lower() != ".docx":
            raise CommandError("The source must be a .docx file.")

        try:
            document = Document(str(path))
            events = read_document_events(document)
            parsed = parse_questions(events)
        except Exception as exc:
            raise CommandError(f"Could not parse the Word document: {exc}")

        if len(parsed) != 300:
            raise CommandError(
                f"Expected 300 questions but parsed {len(parsed)}. "
                "Nothing was imported. Review the document structure first."
            )

        chapter = None
        if options["commit"]:
            try:
                chapter = Chapter.objects.get(id=options["chapter_id"])
            except Chapter.DoesNotExist:
                raise CommandError("That chapter ID does not exist.")

            if Question.objects.filter(chapter=chapter).exists():
                raise CommandError(
                    f"Chapter '{chapter}' already has questions. "
                    "Import stopped to avoid duplicates."
                )

        ready = []
        skipped_answer_sets = 0

        for item in parsed:
            context = format_events(item["context"])
            question_body = format_events(item["question_parts"])
            explanation = format_events(item["explanation_parts"])

            if not question_body:
                raise CommandError(
                    f"Question content is empty: {item['title']}"
                )

            full_question = question_body
            if context:
                full_question = (
                    "CASE CONTEXT\n"
                    + context
                    + "\n\nQUESTION\n"
                    + question_body
                )

            answers, has_letter_answers = extract_letter_answers(item)
            if not has_letter_answers:
                skipped_answer_sets += 1

            ready.append({
                "title": item["title"],
                "question_text": full_question,
                "explanation": explanation,
                "answers": answers,
            })

        self.stdout.write(f"Source: {path.resolve()}")
        self.stdout.write(f"Chapter: {options['chapter_id']}")
        self.stdout.write(f"Questions parsed: {len(ready)}")
        self.stdout.write(
            "Questions with validated letter-based answers: "
            f"{len(ready) - skipped_answer_sets}"
        )
        self.stdout.write(
            "Questions needing non-letter answer handling: "
            f"{skipped_answer_sets}"
        )

        self.stdout.write("\nPreview of the first 3 questions:")
        for item in ready[:3]:
            self.stdout.write(f"\n- {item['title']}")
            self.stdout.write(
                "  Question content characters: "
                f"{len(item['question_text'])}"
            )
            self.stdout.write(
                "  Explanation characters: "
                f"{len(item['explanation'])}"
            )
            self.stdout.write(
                f"  Structured answer choices: {len(item['answers'])}"
            )

        if not options["commit"]:
            self.stdout.write(
                self.style.WARNING(
                    "\nPREVIEW ONLY: no database records were created."
                )
            )
            self.stdout.write(
                "Review this report before running with --commit."
            )
            return

        with transaction.atomic():
            for item in ready:
                question = Question.objects.create(
                    chapter=chapter,
                    question_text=item["question_text"],
                    explanation=item["explanation"],
                    difficulty="medium",
                    source_document=path.name,
                    source_page=None,
                )

                for answer in item["answers"]:
                    Answer.objects.create(
                        question=question,
                        answer_text=answer["text"][:500],
                        is_correct=answer["is_correct"],
                    )

        self.stdout.write(
            self.style.SUCCESS(
                f"\nImported {len(ready)} questions into {chapter}."
            )
        )
        self.stdout.write(
            "Questions with matrix/drop-down answer keys still require "
            "dedicated interactive question types in the student interface."
        )
