from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, render, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST
import json

from learning.models import RATAttempt
from learning.services.rat_attempts import (
    list_available_rat_documents,
    start_or_resume_rat_attempt,
    get_attempt_questions,
    get_saved_responses,
    save_rat_response,
    submit_rat_attempt,
    get_rat_results,
)


@login_required(login_url="login")
def rat_list(request):
    documents = list_available_rat_documents()
    cards = []

    for document in documents:
        active = RATAttempt.objects.filter(
            user=request.user,
            document=document,
            status="in_progress",
        ).first()

        latest = RATAttempt.objects.filter(
            user=request.user,
            document=document,
        ).order_by("-started_at").first()

        cards.append({
            "document": document,
            "active": active,
            "latest": latest,
            "cooldown_remaining": (
                max(0, int((latest.cooldown_until - timezone.now()).total_seconds()))
                if latest and latest.cooldown_until
                and latest.cooldown_until > timezone.now()
                else 0
            ),
        })

    return render(request, "learning/rat_list.html", {
        "rat_cards": cards,
        "rat_error": request.session.pop("rat_error", None),
    })


@login_required(login_url="login")
@require_POST
def rat_start(request, document_id):
    try:
        attempt = start_or_resume_rat_attempt(request.user, document_id)
    except ValidationError as exc:
        request.session["rat_error"] = " ".join(exc.messages)
        return redirect("learning:rat_list")

    if attempt.status != "in_progress":
        return redirect("learning:rat_results", attempt_id=attempt.id)

    return redirect("learning:rat_attempt", attempt_id=attempt.id)


@login_required(login_url="login")
def rat_attempt(request, attempt_id):
    attempt = get_object_or_404(
        RATAttempt,
        id=attempt_id,
        user=request.user,
    )

    if attempt.status != "in_progress":
        return redirect("learning:rat_results", attempt_id=attempt.id)

    if timezone.now() >= attempt.deadline_at:
        submit_rat_attempt(request.user, attempt.id)
        return redirect("learning:rat_results", attempt_id=attempt.id)

    source_questions = get_attempt_questions(attempt)
    responses = get_saved_responses(attempt)

    # Never expose answer_data or explanations during an active examination.
    questions = []
    for question in source_questions:
        answer_value = (question.answer_data or {}).get("value")

        mcq_parts = list(answer_value.keys()) if (
            question.question_type == "mcq"
            and isinstance(answer_value, dict)
        ) else []

        mcq_multiple = (
            question.question_type == "mcq"
            and isinstance(answer_value, list)
            and len(answer_value) > 1
        )

        matrix_categories = list(
            (answer_value.get("categories") or {}).keys()
        ) if (
            question.question_type == "matrix"
            and isinstance(answer_value, dict)
        ) else []

        questions.append({
            "id": question.id,
            "number": question.question_number,
            "question_type": question.question_type,
            "case_context": question.case_context,
            "prompt": question.prompt,
            "options": question.options or [],
            "saved_answer": responses.get(question.id, {}),
            "mcq_parts": mcq_parts,
            "mcq_multiple": mcq_multiple,
            "matrix_categories": matrix_categories,
        })

    return render(request, "learning/rat_attempt.html", {
        "attempt": attempt,
        "questions": questions,
        "remaining_seconds": max(
            0, int((attempt.deadline_at - timezone.now()).total_seconds())
        ),
    })


@login_required(login_url="login")
@require_POST
def rat_save_answer(request, attempt_id):
    try:
        payload = json.loads(request.body.decode("utf-8"))
        question_id = payload.get("question_id")
        answer_data = payload.get("answer_data")

        if question_id is None or not isinstance(answer_data, dict):
            return JsonResponse(
                {"success": False, "error": "Invalid answer submission."},
                status=400,
            )

        result = save_rat_response(
            request.user,
            attempt_id,
            question_id,
            answer_data,
        )

        if result.get("expired"):
            return JsonResponse({
                "success": False,
                "expired": True,
                "redirect": reverse(
                    "learning:rat_results",
                    args=[attempt_id],
                ),
            }, status=409)

        return JsonResponse({"success": True, "saved": True})

    except (ValueError, TypeError, ValidationError) as exc:
        message = " ".join(exc.messages) if isinstance(exc, ValidationError) else str(exc)
        return JsonResponse(
            {"success": False, "error": message},
            status=400,
        )


@login_required(login_url="login")
@require_POST
def rat_submit(request, attempt_id):
    try:
        attempt = submit_rat_attempt(request.user, attempt_id)
    except ValidationError as exc:
        request.session["rat_error"] = " ".join(exc.messages)
        return redirect("learning:rat_list")

    return redirect("learning:rat_results", attempt_id=attempt.id)


@login_required(login_url="login")
def rat_results(request, attempt_id):
    try:
        result = get_rat_results(request.user, attempt_id)
    except ValidationError as exc:
        request.session["rat_error"] = " ".join(exc.messages)
        return redirect("learning:rat_list")

    for item in result["questions"]:
        response = item.get("response")

        if response is None or response == {} or response == []:
            item["response_display"] = "Not answered"
        elif isinstance(response, (dict, list)):
            item["response_display"] = json.dumps(
                response, ensure_ascii=False, indent=2
            )
        else:
            item["response_display"] = str(response)

        expected = item.get("correct_answer")
        if isinstance(expected, (dict, list)):
            item["correct_answer_display"] = json.dumps(
                expected, ensure_ascii=False, indent=2
            )
        else:
            item["correct_answer_display"] = str(expected)

    return render(request, "learning/rat_results.html", result)


@login_required(login_url="login")
def rat_history(request):
    attempts = RATAttempt.objects.filter(
        user=request.user,
    ).select_related("document").order_by("-started_at")

    return render(request, "learning/rat_history.html", {
        "attempts": attempts,
    })
