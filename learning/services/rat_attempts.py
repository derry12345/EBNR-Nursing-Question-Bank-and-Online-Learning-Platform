from datetime import timedelta
import random

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from learning.models import (
    QuestionDocument,
    RATQuestion,
    RATAttempt,
    RATResponse,
)
from learning.services.rat_engine import grade_rat_response


RAT_DURATION = timedelta(hours=6)
RAT_COOLDOWN = timedelta(minutes=5)
RAT_PASS_MARK = 50
RAT_QUESTION_COUNT = 100


def list_available_rat_documents():
    documents = QuestionDocument.objects.filter(
        category="rat",
        status="imported",
    ).order_by("uploaded_at")

    available = []

    for document in documents:
        questions = RATQuestion.objects.filter(document=document)
        if questions.count() != RAT_QUESTION_COUNT:
            continue

        if questions.filter(answer_data__grading_ready=False).exists():
            continue

        if any(
            not (question.answer_data or {}).get("grading_ready")
            or (question.answer_data or {}).get("value") is None
            for question in questions.only("answer_data")
        ):
            continue

        available.append(document)

    return available


def _finalize_locked(attempt, expired=False):
    if attempt.status != "in_progress":
        return attempt

    questions = {
        question.id: question
        for question in RATQuestion.objects.filter(
            document=attempt.document
        )
    }

    responses = {
        response.question_id: response.answer_data
        for response in RATResponse.objects.filter(attempt=attempt)
    }

    score = 0

    for question_id in attempt.question_order:
        question = questions.get(int(question_id))
        if question is None:
            continue

        response_data = responses.get(question.id, {})
        result = grade_rat_response(question, response_data)

        if result.get("gradable") and result.get("correct"):
            score += 1

    total = len(attempt.question_order)
    percentage = (score / total * 100) if total else 0
    passed = bool(total and percentage >= RAT_PASS_MARK)

    now = timezone.now()

    attempt.score = score
    attempt.percentage = round(percentage, 2)
    attempt.passed = passed
    attempt.submitted_at = now
    attempt.status = "expired" if expired else "submitted"
    attempt.cooldown_until = (
        None if passed else now + RAT_COOLDOWN
    )
    attempt.save(update_fields=[
        "score",
        "percentage",
        "passed",
        "submitted_at",
        "status",
        "cooldown_until",
    ])

    return attempt


def start_or_resume_rat_attempt(user, document_id):
    now = timezone.now()

    with transaction.atomic():
        document = QuestionDocument.objects.filter(
            id=document_id,
            category="rat",
            status="imported",
        ).first()

        if document is None:
            raise ValidationError("This RAT question bank is unavailable.")

        active = RATAttempt.objects.select_for_update().filter(
            user=user,
            document=document,
            status="in_progress",
        ).first()

        if active:
            if now >= active.deadline_at:
                return _finalize_locked(active, expired=True)
            else:
                return active

        latest = RATAttempt.objects.filter(
            user=user,
            document=document,
        ).order_by("-started_at").first()

        if latest and latest.cooldown_until and now < latest.cooldown_until:
            remaining = int((latest.cooldown_until - now).total_seconds())
            raise ValidationError(
                f"Retake is locked. Please wait {remaining} seconds."
            )

        questions = list(
            RATQuestion.objects.filter(document=document).order_by(
                "question_number"
            )
        )

        if len(questions) != RAT_QUESTION_COUNT:
            raise ValidationError(
                "This RAT must contain exactly 100 questions."
            )

        for question in questions:
            answer_data = question.answer_data or {}
            if (
                not answer_data.get("grading_ready")
                or answer_data.get("value") is None
            ):
                raise ValidationError(
                    f"Question {question.question_number} is not ready "
                    "for automatic grading."
                )

        random.shuffle(questions)

        started_at = now
        return RATAttempt.objects.create(
            user=user,
            document=document,
            started_at=started_at,
            deadline_at=started_at + RAT_DURATION,
            question_order=[question.id for question in questions],
            total_questions=len(questions),
            status="in_progress",
        )


def get_attempt_questions(attempt):
    if attempt.status != "in_progress":
        return []

    question_map = {
        question.id: question
        for question in RATQuestion.objects.filter(
            document=attempt.document,
            id__in=attempt.question_order,
        )
    }

    return [
        question_map[int(question_id)]
        for question_id in attempt.question_order
        if int(question_id) in question_map
    ]


def get_saved_responses(attempt):
    return {
        response.question_id: response.answer_data
        for response in RATResponse.objects.filter(attempt=attempt)
    }


def save_rat_response(user, attempt_id, question_id, answer_data):
    if not isinstance(answer_data, dict):
        raise ValidationError("Invalid answer format.")

    with transaction.atomic():
        attempt = RATAttempt.objects.select_for_update().filter(
            id=attempt_id,
            user=user,
        ).first()

        if attempt is None:
            raise ValidationError("RAT attempt not found.")

        if attempt.status != "in_progress":
            raise ValidationError("This RAT attempt is already closed.")

        if timezone.now() >= attempt.deadline_at:
            _finalize_locked(attempt, expired=True)
            return {"expired": True, "attempt": attempt}

        if int(question_id) not in {
            int(value) for value in attempt.question_order
        }:
            raise ValidationError("Question does not belong to this attempt.")

        question = RATQuestion.objects.filter(
            id=question_id,
            document=attempt.document,
        ).first()

        if question is None:
            raise ValidationError("Question not found.")

        response, _ = RATResponse.objects.update_or_create(
            attempt=attempt,
            question=question,
            defaults={"answer_data": answer_data},
        )

        return {"expired": False, "response": response}


def submit_rat_attempt(user, attempt_id):
    with transaction.atomic():
        attempt = RATAttempt.objects.select_for_update().filter(
            id=attempt_id,
            user=user,
        ).first()

        if attempt is None:
            raise ValidationError("RAT attempt not found.")

        if attempt.status != "in_progress":
            return attempt

        expired = timezone.now() >= attempt.deadline_at
        return _finalize_locked(attempt, expired=expired)


def expire_overdue_rat_attempts():
    now = timezone.now()
    expired_count = 0

    overdue_ids = list(
        RATAttempt.objects.filter(
            status="in_progress",
            deadline_at__lte=now,
        ).values_list("id", flat=True)
    )

    for attempt_id in overdue_ids:
        with transaction.atomic():
            attempt = RATAttempt.objects.select_for_update().filter(
                id=attempt_id,
                status="in_progress",
                deadline_at__lte=now,
            ).first()

            if attempt:
                _finalize_locked(attempt, expired=True)
                expired_count += 1

    return expired_count


def get_rat_results(user, attempt_id):
    attempt = RATAttempt.objects.filter(
        id=attempt_id,
        user=user,
    ).first()

    if attempt is None:
        raise ValidationError("RAT attempt not found.")

    if attempt.status == "in_progress":
        if timezone.now() >= attempt.deadline_at:
            attempt = submit_rat_attempt(user, attempt_id)
        else:
            raise ValidationError(
                "Results are only available after submission."
            )

    questions = get_attempt_questions_for_review(attempt)
    return {
        "attempt": attempt,
        "questions": questions,
    }


def get_attempt_questions_for_review(attempt):
    question_map = {
        question.id: question
        for question in RATQuestion.objects.filter(
            document=attempt.document,
            id__in=attempt.question_order,
        )
    }

    responses = get_saved_responses(attempt)
    review = []

    for question_id in attempt.question_order:
        question = question_map.get(int(question_id))
        if question is None:
            continue

        submitted = responses.get(question.id, {})
        result = grade_rat_response(question, submitted)

        review.append({
            "question": question,
            "response": submitted,
            "correct": result.get("correct", False),
            "correct_answer": result.get("correct_answer"),
            "explanation": question.explanation,
        })

    return review
