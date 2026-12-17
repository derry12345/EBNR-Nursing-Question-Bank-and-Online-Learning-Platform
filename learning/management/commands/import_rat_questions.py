from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from learning.models import QuestionDocument, RATQuestion
from learning.services.rat_pdf_importer import parse_rat_pdf


class Command(BaseCommand):
    help = "Validate and import the six dedicated RAT PDF question banks."

    def add_arguments(self, parser):
        parser.add_argument(
            "--commit",
            action="store_true",
            help="Save validated RAT questions to the database.",
        )

    def handle(self, *args, **options):
        documents = list(
            QuestionDocument.objects.filter(
                category="rat",
                status="imported",
            ).order_by("id")
        )

        if len(documents) != 6:
            raise CommandError(
                f"Expected exactly 6 imported RAT documents; found {len(documents)}."
            )

        parsed_documents = []
        errors = []

        total_questions = 0
        total_options = 0
        type_totals = {}

        for document in documents:
            self.stdout.write(
                f"\nInspecting: {document.title}"
            )

            try:
                result = parse_rat_pdf(document.file.path)

                parsed_documents.append((document, result))
                total_questions += result["question_count"]

                for question in result["questions"]:
                    question_type = question["question_type"]
                    type_totals[question_type] = (
                        type_totals.get(question_type, 0) + 1
                    )
                    total_options += len(question["options"])

                grading_ready = sum(
                    1 for q in result["questions"]
                    if q["answer_data"]["grading_ready"]
                )

                self.stdout.write(
                    self.style.SUCCESS(
                        f"  VALID: {result['question_count']} questions | "
                        f"{result['page_count']} pages | "
                        f"{grading_ready} answer keys structurally parsed"
                    )
                )

            except Exception as exc:
                errors.append(f"{document.title}: {exc}")
                self.stdout.write(
                    self.style.ERROR(f"  FAILED: {exc}")
                )

        self.stdout.write("\n" + "=" * 65)
        self.stdout.write(f"Documents: {len(parsed_documents)}/6")
        self.stdout.write(f"Questions: {total_questions}/600")
        self.stdout.write(f"Extracted options: {total_options}")
        self.stdout.write("\nQuestion types:")

        for question_type, count in sorted(type_totals.items()):
            self.stdout.write(f"  {question_type}: {count}")

        if errors or total_questions != 600:
            raise CommandError(
                "Validation failed. No RAT questions were written."
            )

        existing = RATQuestion.objects.filter(
            document__in=documents
        ).count()

        self.stdout.write(
            f"\nExisting dedicated RAT questions: {existing}"
        )

        if not options["commit"]:
            self.stdout.write(
                self.style.WARNING(
                    "\nDRY RUN ONLY. Nothing was saved. "
                    "Use --commit after reviewing the results."
                )
            )
            return

        with transaction.atomic():
            for document, result in parsed_documents:
                for item in result["questions"]:
                    RATQuestion.objects.update_or_create(
                        document=document,
                        question_number=item["question_number"],
                        defaults={
                            "question_type": item["question_type"],
                            "case_context": item["case_context"],
                            "prompt": item["prompt"],
                            "options": item["options"],
                            "answer_data": item["answer_data"],
                            "explanation": item["explanation"],
                            "raw_text": item["raw_text"],
                            "source_page": item["source_page"],
                        },
                    )

        saved = RATQuestion.objects.filter(
            document__in=documents
        ).count()

        if saved != 600:
            raise CommandError(
                f"Expected 600 saved questions; database reports {saved}."
            )

        self.stdout.write(
            self.style.SUCCESS(
                "\nSUCCESS: All 600 RAT questions have been imported."
            )
        )
