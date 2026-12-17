
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from .models import Course, Chapter, Lesson, Question


def course_list(request):
    courses = (
        Course.objects.annotate(
            chapter_count=Count("chapters", distinct=True),
            question_count=Count("chapters__questions", distinct=True),
        ).order_by("id")
    )

    featured_chapters = (
        Chapter.objects.filter(title__icontains="integumentary")
        .select_related("course")
        .annotate(question_count=Count("questions", distinct=True))
        .order_by("id")
    )

    return render(
        request,
        "learning/course_list.html",
        {
            "courses": courses,
            "featured_chapters": featured_chapters,
            "total_chapters": Chapter.objects.count(),
        },
    )


def course_detail(request, course_id):
    course = get_object_or_404(Course, id=course_id)

    return render(
        request,
        "learning/course_detail.html",
        {
            "course": course,
            "chapters": course.chapters.all(),
        },
    )


def lesson_detail(request, lesson_id):
    lesson = get_object_or_404(
        Lesson.objects.select_related("chapter__course"),
        id=lesson_id,
    )

    return render(
        request,
        "learning/lesson_detail.html",
        {"lesson": lesson},
    )


def assessment_list(request, category):
    from django.db.models import Count
    from django.http import Http404

    labels = {'practice': 'Practice Questions', 'cat': 'Continuous Assessment Tests (C.A.T)', 'rat': 'Random Assessment Tests (R.A.T)'}
    if category not in labels:
        raise Http404('Unknown assessment category')
    chapters = (
        Chapter.objects.filter(questions__category=category)
        .annotate(question_count=Count('questions', distinct=True))
        .select_related('course').order_by('course__name', 'order')
    )
    return render(request, 'learning/assessment_list.html', {
        'category': category, 'category_label': labels[category], 'chapters': chapters,
    })


def chapter_practice(request, chapter_id):
    from .services.matrix_processor import extract_matrix
    from .services.dropdown_processor import extract_dropdowns

    chapter = get_object_or_404(
        Chapter.objects.select_related("course"),
        id=chapter_id,
    )

    category = request.GET.get('category', 'practice').lower()
    if category not in {'practice', 'cat', 'rat'}:
        category = 'practice'

    questions = list(
        Question.objects.filter(chapter=chapter, category=category)
        .prefetch_related("answers")
        .order_by("id")
    )

    session_key = f"ebnr_{category}_{chapter.id}"
    question_ids = [question.id for question in questions]

    if not questions:
        request.session.pop(session_key, None)

        return render(
            request,
            "learning/chapter_practice.html",
            {
                "chapter": chapter,
                "category": category,
                "total_questions": 0,
                "completed": False,
                "paused": False,
                "suspended": False,
            },
        )

    state = request.session.get(session_key)

    # Start a new session if none exists or the question list changed.
    if (
        not isinstance(state, dict)
        or state.get("question_ids") != question_ids
    ):
        state = {
            "question_ids": question_ids,
            "index": 0,
            "submitted": False,
            "paused": False,
            "suspended": False,
            "score": 0,
            "total_marked": 0,
            "responses": {},
            "started_at": timezone.now().timestamp() if category == "cat" and chapter.cat_duration_minutes else None,
            "timed_out": False,
        }
        request.session[session_key] = state
        request.session.modified = True

    # Backward compatibility with sessions created by the earlier version.
    state.setdefault("paused", False)
    state.setdefault("suspended", False)
    state.setdefault("score", 0)
    state.setdefault("total_marked", 0)
    state.setdefault("responses", {})
    state.setdefault("index", 0)
    state.setdefault("submitted", False)
    state.setdefault("started_at", None)
    state.setdefault("timed_out", False)
    if category == "cat" and chapter.cat_duration_minutes and not state["started_at"]:
        state["started_at"] = timezone.now().timestamp()

    def save_state():
        request.session[session_key] = state
        request.session.modified = True

    def expire_cat_if_needed():
        if category != "cat" or not chapter.cat_duration_minutes or not state.get("started_at"):
            return False
        deadline = state["started_at"] + chapter.cat_duration_minutes * 60
        if timezone.now().timestamp() < deadline:
            return False
        state["index"] = len(questions)
        state["submitted"] = False
        state["timed_out"] = True
        save_state()
        return True

    def restart_practice():
        state.clear()
        state.update(
            {
                "question_ids": question_ids,
                "index": 0,
                "submitted": False,
                "paused": False,
                "suspended": False,
                "score": 0,
                "total_marked": 0,
                "responses": {},
                "started_at": timezone.now().timestamp() if category == "cat" and chapter.cat_duration_minutes else None,
                "timed_out": False,
            }
        )
        save_state()

    if request.method == "POST":
        action = request.POST.get("action", "")

        if action == "restart":
            restart_practice()
            return redirect(request.get_full_path())

        if expire_cat_if_needed():
            return redirect(request.get_full_path())

        if action == "pause":
            state["paused"] = True
            state["suspended"] = False
            save_state()
            return redirect(request.get_full_path())

        if action == "resume":
            state["paused"] = False
            state["suspended"] = False
            save_state()
            return redirect(request.get_full_path())

        if action == "suspend":
            # Keep answers, score, and current question in the session.
            state["paused"] = False
            state["suspended"] = True
            save_state()
            return redirect(
                "learning:course_detail",
                course_id=chapter.course_id,
            )

        # A paused or suspended session cannot accept answers or advance.
        if state["paused"] or state["suspended"]:
            return redirect(request.get_full_path())

        index = state["index"]

        if index >= len(questions):
            return redirect(request.get_full_path())

        if action == "next" and state["submitted"]:
            state["index"] = index + 1
            state["submitted"] = False
            save_state()
            return redirect(request.get_full_path())

        if action == "submit" and not state["submitted"]:
            question = questions[index]
            answers = list(question.answers.all())

            matrix_rows = extract_matrix(
                question.explanation,
                question.question_text,
            )
            dropdown_fields = extract_dropdowns(
                question.question_text,
                question.explanation,
            )

            response = {
                "selected_ids": [],
                "matrix_results": [],
                "dropdown_results": [],
                "dropdown_selected": [],
                "is_correct": False,
                "is_markable": False,
            }

            if answers:
                valid_ids = {str(answer.id) for answer in answers}

                selected_ids = [
                    value
                    for value in request.POST.getlist(
                        f"question_{question.id}"
                    )
                    if value in valid_ids
                ]

                correct_ids = {
                    str(answer.id)
                    for answer in answers
                    if answer.is_correct
                }

                response["selected_ids"] = selected_ids
                response["is_markable"] = bool(correct_ids)
                response["is_correct"] = (
                    bool(correct_ids)
                    and set(selected_ids) == correct_ids
                )

            elif matrix_rows:
                row_results = []

                for i, row in enumerate(matrix_rows):
                    selected = request.POST.get(
                        f"matrix_{question.id}_{i}",
                        "",
                    ).strip()

                    correct = row["correct_answer"]

                    row_results.append(
                        {
                            "label": row["label"],
                            "selected": selected,
                            "correct_answer": correct,
                            "is_correct": (
                                bool(selected)
                                and selected.casefold()
                                == correct.casefold()
                            ),
                        }
                    )

                response["matrix_results"] = row_results
                response["is_markable"] = bool(row_results)
                response["is_correct"] = (
                    bool(row_results)
                    and all(item["is_correct"] for item in row_results)
                )

            elif dropdown_fields:
                field_results = []

                for i, field in enumerate(dropdown_fields):
                    selected = request.POST.get(
                        f"dropdown_{question.id}_{i}",
                        "",
                    ).strip()

                    correct = field["correct_answer"]

                    field_results.append(
                        {
                            "label": field["label"],
                            "selected": selected,
                            "correct_answer": correct,
                            "is_correct": (
                                bool(selected)
                                and selected.casefold()
                                == correct.casefold()
                            ),
                        }
                    )

                response["dropdown_results"] = field_results
                response["dropdown_selected"] = [
                    item["selected"] for item in field_results
                ]
                response["is_markable"] = bool(field_results)
                response["is_correct"] = (
                    bool(field_results)
                    and all(item["is_correct"] for item in field_results)
                )

            from .models import PracticeAttempt

            if request.user.is_authenticated and category == "practice":
                PracticeAttempt.objects.create(
                    user=request.user,
                    question=question,
                    is_correct=response["is_correct"],
                    is_markable=response["is_markable"],
                )

            state["responses"][str(question.id)] = response
            state["submitted"] = True

            if response["is_markable"]:
                state["total_marked"] += 1

                if response["is_correct"]:
                    state["score"] += 1

            save_state()
            return redirect(request.get_full_path())
        return redirect(request.get_full_path())

    # CAT time continues during pauses, suspensions and page refreshes.
    expire_cat_if_needed()

    # Show the pause screen without losing the current question.
    if state["paused"]:
        return render(
            request,
            "learning/chapter_practice.html",
            {
                "chapter": chapter,
                "category": category,
                "total_questions": len(questions),
                "question_number": min(
                    state["index"] + 1,
                    len(questions),
                ),
                "paused": True,
                "suspended": False,
                "completed": False,
                "score": state["score"],
                "total_marked": state["total_marked"],
            },
        )

    # A suspended session stays saved until the student resumes or restarts.
    if state["suspended"]:
        return render(
            request,
            "learning/chapter_practice.html",
            {
                "chapter": chapter,
                "category": category,
                "total_questions": len(questions),
                "question_number": min(
                    state["index"] + 1,
                    len(questions),
                ),
                "paused": False,
                "suspended": True,
                "completed": False,
                "score": state["score"],
                "total_marked": state["total_marked"],
            },
        )

    index = state["index"]

    if index >= len(questions):
        return render(
            request,
            "learning/chapter_practice.html",
            {
                "chapter": chapter,
                "category": category,
                "completed": True,
                "paused": False,
                "suspended": False,
                "total_questions": len(questions),
                "score": state["score"],
                "total_marked": state["total_marked"],
                "timed_out": state.get("timed_out", False),
            },
        )

    question = questions[index]
    answers = list(question.answers.all())

    matrix_rows = extract_matrix(
        question.explanation,
        question.question_text,
    )
    dropdown_fields = extract_dropdowns(
        question.question_text,
        question.explanation,
    )

    response = state["responses"].get(str(question.id), {})
    submitted = state["submitted"]

    selected_ids = response.get("selected_ids", [])

    for i, field in enumerate(dropdown_fields):
        selected_values = response.get("dropdown_selected", [])
        field["selected"] = (
            selected_values[i]
            if submitted and i < len(selected_values)
            else ""
        )

    result = {
        "question": question,
        "answers": answers,
        "matrix_rows": matrix_rows,
        "dropdown_fields": dropdown_fields,
        "selected_ids": selected_ids,
        "matrix_results": response.get("matrix_results", []),
        "dropdown_results": response.get("dropdown_results", []),
        "is_correct": response.get("is_correct", False),
        "is_markable": response.get("is_markable", False),
        "correct_answers": (
            [answer for answer in answers if answer.is_correct]
            if submitted
            else []
        ),
        # This lets the template handle questions with multiple correct
        # choices without revealing which choices are correct.
        "multiple_correct": sum(
            1 for answer in answers if answer.is_correct
        ) > 1,
    }

    return render(
        request,
        "learning/chapter_practice.html",
        {
            "chapter": chapter,
            "category": category,
            "result": result,
            "question_number": index + 1,
            "total_questions": len(questions),
            "submitted": submitted,
            "completed": False,
            "paused": False,
            "suspended": False,
            "score": state["score"],
            "total_marked": state["total_marked"],
            "cat_deadline": (
                state["started_at"] + chapter.cat_duration_minutes * 60
                if category == "cat" and chapter.cat_duration_minutes and state.get("started_at")
                else None
            ),
        },
    )
