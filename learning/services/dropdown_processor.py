
import re


def extract_dropdowns(question_text, explanation):
    """
    Extract dropdown labels and options from question_text,
    and match each field to its stored answer key in explanation.

    Returns [] if the question does not have a complete,
    reliably parsed dropdown structure.
    """
    if not question_text or not explanation:
        return []

    if "Drop-Down Cloze" not in question_text:
        return []

    # Locate the options table in the question text.
    marker = "[CLINICAL/QUESTION TABLE]"
    if marker not in question_text:
        return []

    table_text = question_text.split(marker, 1)[1]
    lines = table_text.splitlines()

    header_index = None
    headers = []

    for index, line in enumerate(lines):
        if "|" not in line:
            continue

        parts = [part.strip() for part in line.split("|")]
        if parts and all(
            re.fullmatch(r"Drop-down\s+\d+", part, re.IGNORECASE)
            for part in parts
        ):
            header_index = index
            headers = parts
            break

    if header_index is None:
        return []

    options_by_field = {header: [] for header in headers}

    for line in lines[header_index + 1:]:
        if "|" not in line:
            break

        values = [part.strip() for part in line.split("|")]

        if len(values) != len(headers):
            break

        if not all(values):
            break

        for header, value in zip(headers, values):
            options_by_field[header].append(value)

    if any(not values for values in options_by_field.values()):
        return []

    # Read the answer-key line, not the rationale paragraphs.
    answer_key_line = next(
        (
            line.strip()
            for line in explanation.splitlines()
            if re.match(r"\s*Answer Key\s*:", line, re.IGNORECASE)
        ),
        "",
    )

    if not answer_key_line:
        return []

    result = []

    for header, options in options_by_field.items():
        match = re.search(
            rf"{re.escape(header)}\s*:\s*(.*?)(?=\.\s*Drop-down\s+\d+\s*:|$)",
            answer_key_line,
            re.IGNORECASE,
        )

        if not match:
            return []

        key_text = match.group(1).strip().rstrip(".").strip()

        # Match the key to an actual option; never invent an option.
        correct_option = next(
            (
                option for option in options
                if option.casefold() == key_text.casefold()
            ),
            None,
        )

        if correct_option is None:
            return []

        result.append({
            "label": header,
            "options": options,
            "correct_answer": correct_option,
        })

    return result
