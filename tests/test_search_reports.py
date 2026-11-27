"""Check the search questions and reproduce committed reports."""

import pytest

from evals import recall

QUESTION_FILES = [recall.COMPANY]
if recall.OWN.is_file():
    QUESTION_FILES.append(recall.OWN)


@pytest.mark.parametrize("path", QUESTION_FILES, ids=[path.relative_to(recall.ROOT).as_posix()
                                                     for path in QUESTION_FILES])
def test_question_file(path):
    rows = recall.load_questions(path)
    for row in rows:
        problem = recall.question_problem(row)
        assert problem is None, f"{row['id']}: {problem}"

    ids = [row["id"] for row in rows]
    if path == recall.COMPANY:
        assert ids == [f"Q{number:02}" for number in range(1, 21)]
    else:
        assert sorted(ids) == [f"Q{number:02}" for number in range(21, 31)]

    all_ids = [row["id"] for file in QUESTION_FILES for row in recall.load_questions(file)]
    assert len(all_ids) == len(set(all_ids))


REPORTS = sorted(recall.REPORTS.glob("*.md"))


@pytest.mark.parametrize("path", REPORTS, ids=[path.stem for path in REPORTS])
def test_report_reproduces(path):
    recall.check_report(path)
