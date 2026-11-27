"""Public contract for searching the policy and handbook sections."""

import ast
import importlib.util

import pytest

from bayline import policies
from bayline.config import ROOT
from evals import recall

if importlib.util.find_spec("bayline.assist.search") is None:
    pytest.skip("bayline.assist.search is not written yet", allow_module_level=True)

from bayline.assist.search import search  # noqa: E402

QUESTIONS = recall.load_questions(recall.COMPANY)
FACT_IDS = {"Q01", "Q05", "Q09", "Q14", "Q18"}


def test_default_is_three():
    assert len(search("returns")) == 3


@pytest.mark.parametrize("k", [1, 5])
def test_k_is_respected(k):
    assert len(search("returns", k=k)) == k


def test_top_three_do_not_depend_on_k():
    default = [(hit.slug, hit.heading) for hit in search("returns")]
    expanded = [(hit.slug, hit.heading) for hit in search("returns", k=5)]
    assert expanded[:3] == default


def test_best_first():
    for row in QUESTIONS:
        scores = [hit.score for hit in search(row["question"])]
        assert all(isinstance(score, (int, float)) for score in scores), row["id"]
        assert scores == sorted(scores, reverse=True), row["id"]


def test_same_results_every_time():
    for row in QUESTIONS:
        assert search(row["question"]) == search(row["question"]), row["id"]


@pytest.mark.parametrize("row", QUESTIONS, ids=[row["id"] for row in QUESTIONS])
def test_hits_are_whole_sections(row):
    slugs = {document["slug"] for document in policies.list_documents()}
    for hit in search(row["question"]):
        assert hit.slug in slugs
        body = recall.headed_text(hit.slug, hit.heading)
        assert body is not None, (hit.slug, hit.heading)
        for line in body.splitlines():
            if line.strip():
                assert line in hit.text

        in_fence = False
        for index, line in enumerate(hit.text.splitlines()):
            if line.startswith("```"):
                in_fence = not in_fence
            heading = None if in_fence else recall.HEADING.match(line)
            if heading:
                assert index == 0 and heading.group(1) == hit.heading


FACTS = [row for row in QUESTIONS if row["id"] in FACT_IDS]


@pytest.mark.parametrize("row", FACTS, ids=[row["id"] for row in FACTS])
def test_a_fact_finds_its_section(row):
    names = [(hit.slug, hit.heading) for hit in search(row["fact"])[:3]]
    assert (row["slug"], row["heading"]) in names


def test_search_uses_policy_sources():
    path = ROOT / "src/bayline/assist/search.py"
    tree = ast.parse(path.read_bytes(), filename=str(path))
    blocked_modules = ("evals", "bayline.sample")
    blocked_names = {"message_labels", "get_labels", "MessageLabel", "TABLE_MODELS"}
    for node in ast.walk(tree):
        imports = []
        if isinstance(node, ast.Import):
            imports = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if node.level:
                module = importlib.util.resolve_name("." * node.level + module, "bayline.assist")
            imports = [module, *(f"{module}.{alias.name}" for alias in node.names)]
        for name in imports:
            assert all(
                name != blocked and not name.startswith(blocked + ".")
                for blocked in blocked_modules
            ), name

        if isinstance(node, ast.Name):
            assert node.id not in blocked_names
        elif isinstance(node, ast.Attribute):
            assert node.attr not in blocked_names | {"stats"}
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            assert "evals/" not in node.value and "data/authored" not in node.value
