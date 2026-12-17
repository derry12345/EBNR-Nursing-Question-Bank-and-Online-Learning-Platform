
import re


def extract_matrix(explanation, question_text=""):
    """
    Extract matrix rows and their valid answer options.

    Supports:
    - Two-column tables where each row contains its answer.
    - Multi-column tables where the answer is stored in the answer key.
    """

    source_text = question_text or ""
    marker = "[CLINICAL/QUESTION TABLE]"

    if marker not in source_text and marker in (explanation or ""):
        source_text = explanation or ""

    if marker not in source_text:
        return []

    table_text = source_text.split(marker, 1)[1]

    table_text = re.split(
        r"\n\s*(?:ANSWER KEY|Rationales?\s*[-:])",
        table_text,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]

    lines = [
        line.strip()
        for line in table_text.splitlines()
        if "|" in line
    ]

    if not lines:
        return []

    # Handle two-column tables with explicit answers.
    rows = []

    for line in lines:
        parts = [part.strip() for part in line.split("|")]

        if len(parts) != 2 or not all(parts):
            continue

        label, answer = parts

        if (
            label.casefold() in {
                "intervention", "finding", "assessment finding",
                "parameter", "item", "statement", "action", "condition",
            }
            and answer.casefold() in {
                "answer", "classification", "response",
            }
        ):
            continue

        if answer.casefold() not in {
            "answer", "correct answer", "classification", "response",
        }:
            rows.append({
                "label": label,
                "correct_answer": answer,
            })

    if rows:
        options = list(dict.fromkeys(
            row["correct_answer"] for row in rows
        ))

        for row in rows:
            row["options"] = options

        return rows

    # Handle multi-column tables with answers in the explanation.
    explanation = explanation or ""

    answer_key_match = re.search(
        r"Answer Key\s*:\s*(.*?)(?=\n\s*Rationales?\s*[-:]|\Z)",
        explanation,
        flags=re.IGNORECASE | re.DOTALL,
    )

    if not answer_key_match:
        return []

    answer_key = answer_key_match.group(1)

    row_answers = {
        int(number): answer.strip().rstrip(".").strip()
        for number, answer in re.findall(
            r"Row\s+(\d+)\s*:\s*(.*?)(?=;\s*Row\s+\d+\s*:|$)",
            answer_key,
            flags=re.IGNORECASE,
        )
    }

    headers = [part.strip() for part in lines[0].split("|")]

    if len(headers) < 3:
        return []

    answer_options = headers[1:]
    parsed_rows = []

    for line in lines[1:]:
        parts = [part.strip() for part in line.split("|")]

        if len(parts) < 2:
            continue

        row_match = re.match(r"^\s*(\d+)\.\s*(.*)$", parts[0])

        if not row_match:
            continue

        number = int(row_match.group(1))
        label = row_match.group(2).strip()
        correct_answer = row_answers.get(number)

        if not correct_answer:
            continue

        matching_option = next(
            (
                option for option in answer_options
                if option.casefold() == correct_answer.casefold()
            ),
            None,
        )

        if matching_option:
            parsed_rows.append({
                "label": f"{number}. {label}",
                "correct_answer": matching_option,
                "options": answer_options,
            })

    return parsed_rows
