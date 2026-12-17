import re


def normalize(value):
    """Normalize option IDs and text for consistent comparisons."""
    if value is None:
        return ""
    value = str(value).strip().lower()
    return re.sub(r"\s+", " ", value)


def normalize_list(values):
    """Normalize a list while preserving duplicates for strict comparison."""
    if not isinstance(values, (list, tuple)):
        return []
    return [normalize(value) for value in values]


def _matrix_value(value):
    """Normalize either a single matrix selection or multiple categories."""
    if isinstance(value, (list, tuple)):
        return sorted(normalize_list(value))
    return normalize(value)


def _selection_matches(submitted, expected):
    """Compare unordered selections without accepting missing or extra choices."""
    if not isinstance(submitted, (list, tuple)):
        return False
    if not isinstance(expected, (list, tuple)) or not expected:
        return False
    return sorted(normalize_list(submitted)) == sorted(normalize_list(expected))


def grade_rat_response(question, response_data):
    """
    Grade one RAT response using its verified answer key.

    Supported types:
      mcq, sata, drag_drop, matrix, bow_tie

    Matrix rows support category lists and numeric column indexes.
    Bow-tie requires one condition, the exact actions, and exact parameters.
    """
    answer_data = question.answer_data or {}
    expected = answer_data.get("value")
    question_type = question.question_type

    if not answer_data.get("grading_ready") or expected is None:
        return {
            "gradable": False,
            "correct": False,
            "correct_answer": None,
            "message": "This question does not yet have a verified grading key.",
        }

    submitted = response_data if isinstance(response_data, dict) else {}

    if question_type == "mcq":
        if isinstance(expected, dict):
            # Multi-part MCQ: each numbered part must be answered correctly.
            selected_parts = submitted.get("parts", submitted.get("selected", {}))

            if not isinstance(selected_parts, dict):
                selected_parts = {}

            normalized_expected = {
                str(key): normalize(value)
                for key, value in expected.items()
            }
            normalized_selected = {
                str(key): normalize(value)
                for key, value in selected_parts.items()
            }

            is_correct = (
                bool(normalized_expected)
                and set(normalized_selected) == set(normalized_expected)
                and all(
                    normalized_selected[key] == value
                    for key, value in normalized_expected.items()
                )
            )
        else:
            selected = normalize_list(submitted.get("selected", []))
            correct = normalize_list(
                expected if isinstance(expected, list) else [expected]
            )
            # Support both single-answer and multiple-answer MCQs.
            # Every correct option must be selected, with no extra options.
            is_correct = (
                bool(correct)
                and sorted(selected) == sorted(correct)
            )

    elif question_type == "sata":
        is_correct = _selection_matches(
            submitted.get("selected", []),
            expected if isinstance(expected, list) else [],
        )

    elif question_type == "drag_drop":
        selected = normalize_list(submitted.get("order", []))
        correct = normalize_list(expected if isinstance(expected, list) else [])
        is_correct = bool(correct) and selected == correct

    elif question_type == "matrix":
        expected_rows = expected.get("rows") if isinstance(expected, dict) else None
        selected_rows = submitted.get("rows")

        if not isinstance(expected_rows, dict) or not expected_rows:
            return {
                "gradable": False,
                "correct": False,
                "correct_answer": expected,
                "message": "Matrix answer key has no supported row mapping.",
            }

        if not isinstance(selected_rows, dict):
            selected_rows = {}

        normalized_expected = {
            str(key): _matrix_value(value)
            for key, value in expected_rows.items()
        }
        normalized_selected = {
            str(key): _matrix_value(value)
            for key, value in selected_rows.items()
        }

        is_correct = (
            set(normalized_selected) == set(normalized_expected)
            and all(
                normalized_selected[row] == correct_value
                for row, correct_value in normalized_expected.items()
            )
        )

    elif question_type == "bow_tie":
        required_keys = ("condition", "actions", "parameters")

        if (
            not isinstance(expected, dict)
            or any(key not in expected for key in required_keys)
            or not expected.get("condition")
            or not isinstance(expected.get("actions"), list)
            or not expected["actions"]
            or not isinstance(expected.get("parameters"), list)
            or not expected["parameters"]
        ):
            return {
                "gradable": False,
                "correct": False,
                "correct_answer": expected,
                "message": "Bow-tie answer key is incomplete.",
            }

        condition_correct = (
            normalize(submitted.get("condition"))
            == normalize(expected["condition"])
        )
        actions_correct = _selection_matches(
            submitted.get("actions", []), expected["actions"]
        )
        parameters_correct = _selection_matches(
            submitted.get("parameters", []), expected["parameters"]
        )

        is_correct = (
            condition_correct and actions_correct and parameters_correct
        )

    else:
        return {
            "gradable": False,
            "correct": False,
            "correct_answer": expected,
            "message": "This question type does not yet have a verified grading implementation.",
        }

    return {
        "gradable": True,
        "correct": is_correct,
        "correct_answer": expected,
        "message": "Correct." if is_correct else "Incorrect.",
    }


def calculate_rat_result(questions, responses):
    """
    Calculate a RAT result.

    Unanswerable questions remain in the total denominator and prevent a pass.
    Unanswered gradable questions count as incorrect.
    """
    score = 0
    marked = 0
    unmarked = 0
    unanswered = 0
    details = []

    for question in questions:
        response = responses.get(question.id, {})
        result = grade_rat_response(question, response)

        if not result["gradable"]:
            unmarked += 1
        else:
            marked += 1
            if not response:
                unanswered += 1
            if result["correct"]:
                score += 1

        details.append({
            "question_id": question.id,
            "question_number": question.question_number,
            **result,
        })

    total = len(details)
    percentage = round((score / total) * 100, 2) if total else 0

    return {
        "score": score,
        "total_questions": total,
        "marked_questions": marked,
        "unmarked_questions": unmarked,
        "unanswered_questions": unanswered,
        "percentage": percentage,
        "passed": (
            total > 0
            and unmarked == 0
            and percentage >= 50
        ),
        "details": details,
    }
