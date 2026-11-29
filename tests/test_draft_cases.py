import importlib.util
import unittest
from datetime import date
from types import SimpleNamespace

from bayline.policies import get_document
from evals.drafts import OUTCOMES, inspect_draft, load_cases, render_report
from evals.recall import headed_text


class DraftCasesTest(unittest.TestCase):
    def test_company_cases_have_support_and_vary_the_client_wording(self):
        cases = load_cases()
        self.assertEqual([case["id"] for case in cases[:8]],
                         ["A1", "A2", "A3", "A7", "A8", "A15", "status", "no-tracking"])
        self.assertEqual([case["id"] for case in cases if case.get("withhold")],
                         ["empty-opening", "contradictory-opening"])
        self.assertEqual(len({case["opening"] for case in cases[:6]}), 6)
        policy = get_document("returns-policy")
        for case in cases:
            if case["heading"]:
                self.assertIn("## " + case["heading"], policy)
                section = headed_text("returns-policy", case["heading"])
                self.assertEqual(sum(case["evidence"] in line for line in section.splitlines()), 1)

    def test_a1_worked_example_cannot_supply_decision_date_or_support(self):
        case = load_cases()[0]
        decision = SimpleNamespace(reason="ALLOWED", allowed=True, last_day=date(2026, 10, 24))
        section = headed_text("returns-policy", case["heading"])
        worked_example = next(line for line in section.splitlines() if line.startswith("An example:"))
        support = next(line for line in section.splitlines() if case["evidence"] in line)
        decision_text = f"{case['opening']}\n{OUTCOMES[True]}"
        citation = f"\nSource: returns-policy / {case['heading']}"
        quote_only = inspect_draft(f"{decision_text}\n> {worked_example}{citation}", case, decision, 2)
        self.assertTrue(quote_only["decision"])
        self.assertFalse(quote_only["date"])
        self.assertFalse(quote_only["source"])
        good = inspect_draft(
            f"{decision_text}\nLast day to ask: Saturday 24 October 2026.\n> {support}{citation}",
            case, decision, 2,
        )
        self.assertTrue(all(good[key] for key in ("decision", "date", "source", "opening")))
        self.assertEqual(good["observed"]["last_day"], "Saturday 24 October 2026")
        self.assertEqual(good["observed"]["quote"], support)
        self.assertFalse(inspect_draft(
            f"Thank you for writing.\n{OUTCOMES[True]}\n> {support}{citation}", case, decision, 2,
        )["opening"])


@unittest.skipUnless(importlib.util.find_spec("bayline.assist.draft"), "draft_reply is learner work")
class DraftReportTest(unittest.TestCase):
    def test_draft_cases_and_submitted_report(self):
        from bayline.assist.draft import draft_reply
        from bayline.config import ROOT

        report = render_report(draft_reply)
        self.assertNotIn("| fail |", report)
        for total in ("decision: 8 / 8", "date: 6 / 6", "source: 6 / 6",
                      "opening: 8 / 8", "no_send: 10 / 10"):
            self.assertIn(total, report)
        self.assertIn("- Last day: Saturday 24 October 2026", report)
        self.assertIn("- Source: returns-policy / The returns window", report)
        self.assertEqual((ROOT / "evals/reports/drafts/W04.md").read_text(encoding="utf-8"), report)
