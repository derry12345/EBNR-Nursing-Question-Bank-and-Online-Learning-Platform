
import re
from pypdf import PdfReader


QUESTION_MARKER = re.compile(
    r"Question\s+(\d+)\s+of\s+100",
    re.IGNORECASE,
)

OPTION_PATTERN = re.compile(
    r"^\s*([A-F]|\d+)\.\s+(.+?)\s*$",
    re.IGNORECASE | re.MULTILINE,
)


def detect_question_type(text):
    lower = text.lower()

    if "bow-tie" in lower or "bow tie" in lower:
        return "bow_tie"

    if "matrix" in lower or "tick one box in each row" in lower:
        return "matrix"

    if "drop-down cloze" in lower or "dropdown" in lower:
        return "dropdown"

    if "drag and drop" in lower or "place the cards in order" in lower:
        return "drag_drop"

    if "select all that apply" in lower:
        return "sata"

    if "options:" in lower:
        return "mcq"

    return "other"


def extract_options(text):
    options = []

    for match in OPTION_PATTERN.finditer(text):
        label = match.group(1).strip()
        value = match.group(2).strip()

        if value:
            options.append({
                "label": label,
                "text": value,
            })

    return options


def extract_matrix_answers(raw, prompt, explanation):
    expected_rows = sorted(set(
        int(number)
        for number in re.findall(r"(?m)^\s*(\d+)\.\s+", prompt)
    ))
    if not expected_rows:
        return None

    heading = re.search(
        r"Rationales\s*[-\u2013\u2014]\s*Why Each Row.s Answer Is Correct",
        explanation,
        re.IGNORECASE
    )
    if not heading:
        return None

    rationale = explanation[heading.end():]
    rationale = re.split(
        r"Rationales\s*[-\u2013\u2014]\s*Why the Other Choice",
        rationale,
        maxsplit=1,
        flags=re.IGNORECASE
    )[0]

    blocks = re.split(
        r"(?=^\s*(?:[^\w\s]+\s*)?Row\s+\d+\s*:)",
        rationale,
        flags=re.IGNORECASE | re.MULTILINE
    )

    row_answers = {}

    for block in blocks:
        match = re.match(
            r"^\s*(?:[^\w\s]+\s*)?Row\s+(\d+)\s*:",
            block,
            re.IGNORECASE
        )
        if not match:
            continue

        row_number = int(match.group(1))
        if row_number not in expected_rows:
            continue

        content = block[match.end():]
        answer_match = re.search(
            r"\s[-\u2013\u2014]\s*(.*?)\s[-\u2013\u2014]\s*",
            content,
            re.DOTALL
        )
        if not answer_match:
            continue

        answer_text = re.sub(
            r"\s+", " ", answer_match.group(1)
        ).strip()

        if answer_text:
            row_answers[row_number] = answer_text

    if sorted(row_answers) != expected_rows:
        return None

    # Numeric column-index answer format.
    if all(re.fullmatch(r"\d+", value) for value in row_answers.values()):
        numeric_rows = {
            row: int(value) for row, value in row_answers.items()
        }

        first_row = re.search(
            r"(?ms)^\s*1\.\s+.*?(?=^\s*2\.\s+|\Z)",
            prompt
        )
        column_count = (
            len(re.findall(
                r"[\u2610\u2611\u2612\u25a1]",
                first_row.group(0)
            ))
            if first_row else 0
        )

        if not column_count:
            column_count = max(numeric_rows.values()) + 1

        if (
            column_count >= 2
            and all(0 <= value < column_count for value in numeric_rows.values())
        ):
            header = re.search(
                r"Finding\s*/\s*Statement\s*(.*)",
                prompt,
                re.IGNORECASE
            )
            return {
                "rows": {
                    str(row): numeric_rows[row]
                    for row in expected_rows
                },
                "columns_header": header.group(1).strip() if header else "",
                "column_count": column_count,
            }

        return None

    # Category matrices, including rows assigned to multiple categories.
    row_values = {}
    category_names = []

    def clean_category(value):
        return re.sub(r"\s+", " ", value.strip()).lower()

    for row, answer_text in row_answers.items():
        categories = [
            clean_category(item)
            for item in re.split(r"\s*\+\s*", answer_text)
            if item.strip()
        ]

        if not categories:
            return None

        row_values[str(row)] = categories

        for category in categories:
            if category not in category_names:
                category_names.append(category)

    if len(category_names) < 2:
        return None

    completed = {category: [] for category in category_names}

    for row, categories in row_values.items():
        for category in categories:
            completed[category].append(int(row))

    return {
        "categories": completed,
        "rows": row_values,
        "columns": category_names,
    }

def extract_bow_tie_answers(explanation):
    text = explanation or ""
    lower = text.lower()

    start = lower.find("why each correct choice applies")
    if start < 0:
        return None

    end = lower.find("why each remaining choice does not apply", start)
    if end < 0:
        return None

    section = text[start:end]

    conditions = re.findall(
        r"Condition\s*:\s*([1-4])\s*[.)]",
        section,
        re.IGNORECASE,
    )
    actions = re.findall(
        r"Action\s*:\s*([A-F])\s*[.)]",
        section,
        re.IGNORECASE,
    )
    parameters = re.findall(
        r"Parameter\s*:\s*([a-e])\s*[.)]",
        section,
        re.IGNORECASE,
    )

    conditions = [x.strip() for x in conditions]
    actions = list(dict.fromkeys(x.upper() for x in actions))
    parameters = list(dict.fromkeys(x.lower() for x in parameters))

    if (
        len(conditions) != 1
        or len(actions) != 2
        or len(parameters) != 2
    ):
        return None

    return {
        "condition": conditions[0],
        "actions": actions,
        "parameters": parameters,
    }



def extract_answer_data(answer_text, question_type, prompt="", explanation=""):
    raw = answer_text.strip()

    result = {
        "type": question_type,
        "raw": raw,
        "value": None,
        "grading_ready": False,
    }

    if question_type == "matrix":
        matrix_value = extract_matrix_answers(
            raw,
            prompt,
            explanation
        )

        if matrix_value is not None:
            result["value"] = matrix_value
            result["grading_ready"] = True

        return result

    if not raw:
        return result

    # Drag-and-drop ordered answers.
    if question_type == "drag_drop":
        first_line = raw.splitlines()[0].strip()

        sequence_match = re.match(
            r"([A-F](?:\s*(?:→|->|>)\s*[A-F])+)",
            first_line,
            re.IGNORECASE
        )

        if sequence_match:
            sequence = re.findall(
                r"[A-F]",
                sequence_match.group(1),
                re.IGNORECASE
            )

            result["value"] = [
                item.upper() for item in sequence
            ]
            result["grading_ready"] = True

        return result

    # Dropdown answers.
    if question_type == "dropdown":
        pairs = re.findall(
            r"(\d+)\s*:\s*([A-F])",
            raw,
            re.IGNORECASE
        )

        if pairs:
            result["value"] = {
                int(number): letter.upper()
                for number, letter in pairs
            }
            result["grading_ready"] = True

        return result

    # Bow-tie answers are extracted from explicitly labelled correct rationales.
    if question_type == "bow_tie":
        bow_tie_value = extract_bow_tie_answers(explanation)

        result["value"] = {
            "raw_answer_table": raw,
            **(bow_tie_value or {}),
        }

        result["grading_ready"] = bow_tie_value is not None
        return result

    # Some multi-part dropdown questions were previously classified as MCQs.
    if question_type == "mcq":
        pairs = re.findall(
            r"(?<![A-Za-z])(\d+)\s*:\s*([A-F])\b",
            raw,
            re.IGNORECASE,
        )

        if pairs:
            numbered = {}
            for number, letter in pairs:
                key = str(int(number))
                if key in numbered:
                    return result
                numbered[key] = letter.upper()

            if numbered and sorted(numbered, key=int) == [
                str(i) for i in range(1, len(numbered) + 1)
            ]:
                result["type"] = "dropdown"
                result["value"] = numbered
                result["grading_ready"] = True
                return result

    # Standard MCQ and SATA answers.
    if question_type in ("mcq", "sata"):
        first_line = raw.splitlines()[0].strip()

        key_match = re.match(
            r"([A-F](?:\s*,\s*[A-F])*)\b",
            first_line,
            re.IGNORECASE
        )

        if key_match:
            letters = [
                item.strip().upper()
                for item in key_match.group(1).split(",")
            ]

            result["value"] = letters
            result["grading_ready"] = True

        return result

    return result


def parse_question_block(number, block, source_page):
    answer_match = re.search(
        r"Answer\s*Key\s*:",
        block,
        re.IGNORECASE
    )

    if not answer_match:
        raise ValueError(
            f"Question {number}: Answer Key marker is missing."
        )

    topic_match = re.search(
        r"Topic\s+Overview",
        block[answer_match.end():],
        re.IGNORECASE
    )

    if not topic_match:
        raise ValueError(
            f"Question {number}: Topic Overview marker is missing."
        )

    answer_start = answer_match.end()
    topic_start = answer_start + topic_match.start()
    topic_end = answer_start + topic_match.end()

    prompt = block[:answer_match.start()].strip()
    answer_text = block[answer_start:topic_start].strip()
    explanation = block[topic_end:].strip()

    prompt = re.sub(
        r"^Question\s+\d+\s+of\s+100\s*",
        "",
        prompt,
        flags=re.IGNORECASE
    ).strip()

    prompt = re.sub(
        rf"^Question\s+{number}\s*",
        "",
        prompt,
        flags=re.IGNORECASE
    ).strip()

    if not prompt:
        raise ValueError(f"Question {number}: Empty prompt.")

    question_type = detect_question_type(prompt)

    return {
        "question_number": number,
        "question_type": question_type,
        "case_context": "",
        "prompt": prompt,
        "options": extract_options(prompt),
        "answer_data": extract_answer_data(
            answer_text,
            question_type,
            prompt,
            explanation if question_type != "bow_tie" else explanation + "\n" + block,
        ),
        "explanation": explanation,
        "raw_text": block.strip(),
        "source_page": source_page,
    }


def parse_rat_pdf(file_path):
    reader = PdfReader(file_path)

    pages = []
    offsets = []
    position = 0

    for page_number, page in enumerate(reader.pages, start=1):
        text = page.extract_text() or ""

        offsets.append((position, page_number))
        pages.append(text)
        position += len(text) + 1

    full_text = "\n".join(pages)

    matches = list(QUESTION_MARKER.finditer(full_text))

    numbers = [
        int(match.group(1))
        for match in matches
    ]

    if len(matches) != 100:
        raise ValueError(
            f"Expected 100 question markers; found {len(matches)}."
        )

    if sorted(numbers) != list(range(1, 101)):
        raise ValueError(
            "Question markers are missing, duplicated or out of sequence."
        )

    questions = []

    for index, match in enumerate(matches):
        end = (
            matches[index + 1].start()
            if index + 1 < len(matches)
            else len(full_text)
        )

        block = full_text[match.start():end].strip()

        page_number = 1

        for offset, page in offsets:
            if offset <= match.start():
                page_number = page
            else:
                break

        question = parse_question_block(
            int(match.group(1)),
            block,
            page_number
        )

        questions.append(question)

    return {
        "page_count": len(reader.pages),
        "question_count": len(questions),
        "questions": questions,
    }
