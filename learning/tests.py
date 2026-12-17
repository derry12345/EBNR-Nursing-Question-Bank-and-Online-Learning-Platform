from datetime import timedelta

from io import BytesIO
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.admin.sites import AdminSite
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, override_settings
from docx import Document

from learning.admin import QuestionDocumentAdmin

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from learning.models import (
    Course,
    Chapter,
    Question,
    Answer,
    PracticeAttempt,
    QuestionDocument,
    RATQuestion,
    RATAttempt,
    RATResponse,
)
from learning.services.rat_attempts import (
    RAT_DURATION,
    start_or_resume_rat_attempt,
    save_rat_response,
    submit_rat_attempt,
    expire_overdue_rat_attempts,
    get_rat_results,
)


class RATAttemptServiceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.user = user_model.objects.create_user(
            username="rat_test_user",
            password="test-password-123",
        )

        course = Course.objects.create(name="RAT Test Course")
        chapter = Chapter.objects.create(
            course=course,
            title="RAT Test Chapter",
        )

        cls.document = QuestionDocument.objects.create(
            title="RAT Test Bank",
            chapter=chapter,
            category="rat",
            status="imported",
            imported_count=100,
            file="",
        )

        RATQuestion.objects.bulk_create([
            RATQuestion(
                document=cls.document,
                question_number=number,
                question_type="mcq",
                prompt=f"Test question {number}",
                raw_text=f"Test question {number}",
                options=[
                    {"label": "A", "text": "Correct"},
                    {"label": "B", "text": "Incorrect"},
                ],
                answer_data={
                    "grading_ready": True,
                    "value": "A",
                },
            )
            for number in range(1, 101)
        ])

        cls.questions = list(
            RATQuestion.objects.filter(document=cls.document).order_by(
                "question_number"
            )
        )

    def create_attempt(self, deadline=None):
        now = timezone.now()
        return RATAttempt.objects.create(
            user=self.user,
            document=self.document,
            started_at=now - timedelta(minutes=1),
            deadline_at=deadline or now + RAT_DURATION,
            question_order=[q.id for q in self.questions],
            total_questions=100,
            status="in_progress",
        )

    def add_correct_answers(self, attempt, count):
        RATResponse.objects.bulk_create([
            RATResponse(
                attempt=attempt,
                question=question,
                answer_data={"selected": ["A"]},
            )
            for question in self.questions[:count]
        ])

    def test_start_creates_six_hour_attempt_and_resume_reuses_it(self):
        attempt = start_or_resume_rat_attempt(
            self.user, self.document.id
        )

        self.assertEqual(attempt.status, "in_progress")
        self.assertEqual(
            attempt.deadline_at - attempt.started_at,
            RAT_DURATION,
        )
        self.assertEqual(attempt.total_questions, 100)
        self.assertEqual(len(attempt.question_order), 100)

        resumed = start_or_resume_rat_attempt(
            self.user, self.document.id
        )
        self.assertEqual(resumed.id, attempt.id)

    def test_saving_answer_updates_existing_response(self):
        attempt = self.create_attempt()
        question = self.questions[0]

        save_rat_response(
            self.user,
            attempt.id,
            question.id,
            {"selected": ["A"]},
        )

        save_rat_response(
            self.user,
            attempt.id,
            question.id,
            {"selected": ["B"]},
        )

        self.assertEqual(
            RATResponse.objects.filter(
                attempt=attempt,
                question=question,
            ).count(),
            1,
        )

        response = RATResponse.objects.get(
            attempt=attempt,
            question=question,
        )
        self.assertEqual(response.answer_data, {"selected": ["B"]})

    def test_exactly_fifty_percent_passes(self):
        attempt = self.create_attempt()
        self.add_correct_answers(attempt, 50)

        result = submit_rat_attempt(self.user, attempt.id)

        self.assertEqual(result.score, 50)
        self.assertEqual(float(result.percentage), 50.0)
        self.assertTrue(result.passed)
        self.assertEqual(result.status, "submitted")
        self.assertIsNone(result.cooldown_until)

    def test_below_fifty_percent_fails_and_enforces_cooldown(self):
        attempt = self.create_attempt()
        self.add_correct_answers(attempt, 49)

        result = submit_rat_attempt(self.user, attempt.id)

        self.assertEqual(result.score, 49)
        self.assertFalse(result.passed)
        self.assertIsNotNone(result.cooldown_until)
        self.assertGreater(result.cooldown_until, timezone.now())

        with self.assertRaises(ValidationError):
            start_or_resume_rat_attempt(
                self.user, self.document.id
            )

        result.cooldown_until = timezone.now() - timedelta(seconds=1)
        result.save(update_fields=["cooldown_until"])

        new_attempt = start_or_resume_rat_attempt(
            self.user, self.document.id
        )
        self.assertNotEqual(new_attempt.id, attempt.id)

    def test_overdue_attempt_is_automatically_finalized(self):
        attempt = self.create_attempt(
            deadline=timezone.now() - timedelta(seconds=1)
        )
        self.add_correct_answers(attempt, 50)

        expired_count = expire_overdue_rat_attempts()
        attempt.refresh_from_db()

        self.assertEqual(expired_count, 1)
        self.assertEqual(attempt.status, "expired")
        self.assertEqual(attempt.score, 50)
        self.assertTrue(attempt.passed)
        self.assertIsNotNone(attempt.submitted_at)

    def test_results_are_blocked_until_submission(self):
        attempt = self.create_attempt()

        with self.assertRaises(ValidationError):
            get_rat_results(self.user, attempt.id)

        self.add_correct_answers(attempt, 50)
        submit_rat_attempt(self.user, attempt.id)

        results = get_rat_results(self.user, attempt.id)

        self.assertIn("attempt", results)
        self.assertIn("questions", results)
        self.assertEqual(len(results["questions"]), 100)

    def test_user_cannot_save_an_answer_for_another_question_bank(self):
        attempt = self.create_attempt()

        with self.assertRaises(ValidationError):
            save_rat_response(
                self.user,
                attempt.id,
                self.questions[0].id + 10000,
                {"selected": ["A"]},
            )


class CATPracticeFlowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user_model = get_user_model()
        cls.user = user_model.objects.create_user(
            username="cat_test_user",
            password="test-password-123",
        )

        course = Course.objects.create(name="CAT Test Course")
        cls.chapter = Chapter.objects.create(
            course=course,
            title="CAT Test Chapter",
        )

        cls.cat_question = Question.objects.create(
            chapter=cls.chapter,
            question_text="Which option is correct for this CAT test?",
            category="cat",
        )
        cls.cat_correct = Answer.objects.create(
            question=cls.cat_question,
            answer_text="CAT correct option",
            is_correct=True,
        )
        Answer.objects.create(
            question=cls.cat_question,
            answer_text="CAT incorrect option",
            is_correct=False,
        )

        cls.practice_question = Question.objects.create(
            chapter=cls.chapter,
            question_text="Which option is correct for this Practice test?",
            category="practice",
        )
        cls.practice_correct = Answer.objects.create(
            question=cls.practice_question,
            answer_text="Practice correct option",
            is_correct=True,
        )
        Answer.objects.create(
            question=cls.practice_question,
            answer_text="Practice incorrect option",
            is_correct=False,
        )

    def setUp(self):
        self.client.force_login(self.user)
        self.url = reverse(
            "learning:chapter_practice",
            kwargs={"chapter_id": self.chapter.id},
        )

    def test_cat_submission_shows_feedback_without_creating_practice_history(self):
        response = self.client.get(self.url, {"category": "cat"})

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context["submitted"])
        self.assertEqual(
            response.context["result"]["correct_answers"],
            [],
        )

        response = self.client.post(
            f"{self.url}?category=cat",
            {
                "action": "submit",
                f"question_{self.cat_question.id}": str(self.cat_correct.id),
            },
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["submitted"])
        self.assertTrue(response.context["result"]["is_correct"])
        self.assertEqual(
            response.context["result"]["correct_answers"],
            [self.cat_correct],
        )
        self.assertEqual(
            PracticeAttempt.objects.filter(
                question=self.cat_question,
            ).count(),
            0,
        )

    def test_cat_deadline_automatically_closes_assessment(self):
        self.chapter.cat_duration_minutes = 1
        self.chapter.save(update_fields=["cat_duration_minutes"])

        response = self.client.get(self.url, {"category": "cat"})
        self.assertEqual(response.status_code, 200)
        self.assertIsNotNone(response.context["cat_deadline"])

        session = self.client.session
        state_key = f"ebnr_cat_{self.chapter.id}"
        state = session[state_key]
        state["started_at"] = timezone.now().timestamp() - 61
        session[state_key] = state
        session.save()

        response = self.client.get(self.url, {"category": "cat"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["completed"])
        self.assertTrue(response.context["timed_out"])
        self.assertContains(response, "Time expired")
        self.assertEqual(
            PracticeAttempt.objects.filter(question=self.cat_question).count(),
            0,
        )

    def test_practice_submission_still_creates_practice_history(self):
        response = self.client.post(
            f"{self.url}?category=practice",
            {
                "action": "submit",
                f"question_{self.practice_question.id}": str(
                    self.practice_correct.id
                ),
            },
            follow=True,
        )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["submitted"])
        self.assertTrue(response.context["result"]["is_correct"])

        self.assertEqual(
            PracticeAttempt.objects.filter(
                question=self.practice_question,
                user=self.user,
            ).count(),
            1,
        )


class CATAdminUploadTests(TestCase):
    def test_admin_upload_automatically_imports_questions_into_cat(self):
        doc = Document()
        doc.add_paragraph("Question 1: Which option is correct?")
        doc.add_paragraph("A. Incorrect option")
        doc.add_paragraph("B. Correct option")
        doc.add_paragraph("Answer Key: B")

        content = BytesIO()
        doc.save(content)

        with TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                course = Course.objects.create(name="CAT Upload Test Course")
                chapter = Chapter.objects.create(
                    course=course,
                    title="CAT Upload Test Chapter",
                )

                uploaded_file = SimpleUploadedFile(
                    "cat_upload_test.docx",
                    content.getvalue(),
                    content_type=(
                        "application/vnd.openxmlformats-officedocument."
                        "wordprocessingml.document"
                    ),
                )

                document_record = QuestionDocument(
                    title="CAT Upload Test",
                    chapter=chapter,
                    category="cat",
                    file=uploaded_file,
                )

                model_admin = QuestionDocumentAdmin(
                    QuestionDocument,
                    AdminSite(),
                )
                request = RequestFactory().post("/admin/")
                form = SimpleNamespace(cleaned_data={"checksum": ""})

                with patch.object(model_admin, "message_user"):
                    model_admin.save_model(
                        request,
                        document_record,
                        form,
                        change=False,
                    )

                document_record.refresh_from_db()

                self.assertEqual(document_record.status, "imported")
                self.assertEqual(document_record.imported_count, 1)

                imported = Question.objects.filter(
                    chapter=chapter,
                    category="cat",
                )
                self.assertEqual(imported.count(), 1)

                question = imported.get()
                self.assertEqual(question.answers.count(), 2)
                self.assertEqual(
                    question.answers.get(is_correct=True).answer_text,
                    "B. Correct option",
                )

