"""Recall at three for the policy search.

Each question file holds one JSON object per line:

    {"id": "Q01", "question": "...", "slug": "returns-policy",
     "heading": "Goods we cannot take back", "fact": "..."}

`slug` names a document that `bayline.policies.list_documents` returns. `heading` is one of
that document's headings, written as it appears after the `#` marks. `fact` is a sentence
copied exactly from the text under that heading, before the next heading. The question
must not contain the fact sentence.

The company's questions are Q01 to Q20 in `evals/cases/W03-search.jsonl`. An engineer's own
questions are Q21 to Q30 in `evals/cases/mine/W03-search.jsonl`.

    python -m evals.recall check                checks every question file
    python -m evals.recall report NAME          writes evals/reports/search/NAME.md
    python -m evals.recall report NAME --search bayline.assist.search:other

A question is found when one of the first three results names its document and heading. The
search is `bayline.assist.search:search` unless `--search` names another function in a module
under `bayline.assist`. The report records which one it used, and the tests work every
committed report out again with that function.
"""

import importlib
import json
import re
import sys
from pathlib import Path

from bayline import policies
from bayline.config import ROOT

K = 3
COMPANY = ROOT / "evals/cases/W03-search.jsonl"
OWN = ROOT / "evals/cases/mine/W03-search.jsonl"
REPORTS = ROOT / "evals/reports/search"
FIELDS = ("id", "question", "slug", "heading", "fact")
HEADING = re.compile(r"^#{1,6} (.+?)\s*$")
DEFAULT_SEARCH = "bayline.assist.search:search"
SEARCH_NAME = re.compile(r"bayline\.assist(\.\w+)+:\w+")
SEARCH_LINE = re.compile(r"^Search: `([^`]*)`$", re.MULTILINE)


def question_files():
    return [path for path in (COMPANY, OWN) if path.is_file()]


def load_questions(path):
    path = Path(path)
    rows = []
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        try:
            row = json.loads(line)
        except ValueError:
            raise ValueError(f"{path.name} line {number}: not one JSON object") from None
        if (not isinstance(row, dict) or set(row) != set(FIELDS)
                or not all(isinstance(row[field], str) and row[field].strip() for field in FIELDS)):
            raise ValueError(f"{path.name} line {number}: needs exactly {', '.join(FIELDS)}")
        rows.append(row)
    return rows


def headed_text(slug, heading):
    """The lines under a heading, up to the next heading; None when the heading is not there."""
    found, lines, fence = False, [], False
    for line in policies.get_document(slug).splitlines():
        if line.startswith("```"):
            fence = not fence
        match = None if fence else HEADING.match(line)
        if match and found:
            break
        if match and match.group(1) == heading:
            found = True
        elif found:
            lines.append(line)
    return "\n".join(lines) if found else None


def question_problem(row):
    """Say what is wrong with one question, or return None."""
    if row["slug"] not in {document["slug"] for document in policies.list_documents()}:
        return f"no document {row['slug']}"
    text = headed_text(row["slug"], row["heading"])
    if text is None:
        return f"no heading {row['heading']!r} in {row['slug']}"
    if row["fact"] not in text:
        return f"the fact is not under {row['heading']!r}"
    if row["fact"].lower() in row["question"].lower():
        return "the question contains its fact sentence"
    return None


def cell(text):
    return text.replace("|", "\\|").replace("\n", " ")


def rows_for(search):
    rows = []
    for path in question_files():
        for question in load_questions(path):
            hits = search(question["question"], k=K)
            names = [(hit.slug, hit.heading) for hit in hits[:K]]
            target = (question["slug"], question["heading"])
            rank = names.index(target) + 1 if target in names else None
            rows.append((path, question, rank, names))
    return rows


def render(name, search_name, rows):
    found = sum(rank is not None for _, _, rank, _ in rows)
    files = ["| Questions | Found | Of |", "| --- | ---: | ---: |"]
    for path in question_files():
        mine = [row for row in rows if row[0] == path]
        files.append(f"| `{path.relative_to(ROOT).as_posix()}` | "
                     f"{sum(row[2] is not None for row in mine)} | {len(mine)} |")
    details = ["| Question | Asked | Expected | Rank | Top three |", "| --- | --- | --- | ---: | --- |"]
    for _, question, rank, names in rows:
        top = "; ".join(f"{slug} / {heading}" for slug, heading in names) or "(none)"
        details.append(f"| {question['id']} | {cell(question['question'])} | "
                       f"{question['slug']} / {cell(question['heading'])} | {rank or '-'} | {cell(top)} |")
    return (f"# {name}\n\nSearch: `{search_name}`\n\nRecall at {K}: {found} / {len(rows)}\n\n"
            + "\n".join(files) + "\n\n" + "\n".join(details) + "\n")


def load_search(search_name):
    if not SEARCH_NAME.fullmatch(search_name):
        raise ValueError(f"{search_name!r} is not module:function under bayline.assist")
    module, _, function = search_name.partition(":")
    return getattr(importlib.import_module(module), function)


def check_report(path):
    path = Path(path)
    text = path.read_bytes().decode("utf-8")
    match = SEARCH_LINE.search(text)
    if not match:
        raise ValueError(f"{path.name} does not say which search made it")
    if render(path.stem, match.group(1), rows_for(load_search(match.group(1)))) != text:
        raise ValueError(f"{path.name} differs from what the search gives now")


def check_questions():
    problems = []
    for path in question_files():
        for row in load_questions(path):
            problem = question_problem(row)
            if problem:
                problems.append(f"{path.name} {row['id']}: {problem}")
    if problems:
        raise ValueError("\n".join(problems))


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(prog="python -m evals.recall")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check")
    report = sub.add_parser("report")
    report.add_argument("name")
    report.add_argument("--search", default=DEFAULT_SEARCH)
    args = parser.parse_args(argv)
    try:
        check_questions()
        if args.command == "check":
            print(f"{sum(len(load_questions(p)) for p in question_files())} questions checked.")
            return 0
        if not re.fullmatch(r"[a-z0-9-]+", args.name):
            raise ValueError("Report name must use lowercase letters, digits and dashes")
        text = render(args.name, args.search, rows_for(load_search(args.search)))
        REPORTS.mkdir(parents=True, exist_ok=True)
        with (REPORTS / (args.name + ".md")).open("w", encoding="utf-8", newline="\n") as stream:
            stream.write(text)
        print(text.split("\n\n")[2])
    except (ImportError, AttributeError):
        print(f"{args.search} cannot be imported yet")
        return 1
    except ValueError as exc:
        print(str(exc))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
