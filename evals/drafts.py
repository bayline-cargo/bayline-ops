"""Measure the week 4 drafter with an offline client and the learner's search."""

import argparse
import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from bayline import drafts, repository, services
from bayline.config import ROOT
from bayline.db import connect, insert_record
from bayline.llm import ChatResponse
from bayline.sample.load import seed_database
from bayline.timeutil import format_day, parse_utc
from evals.recall import headed_text

CASES = ROOT / "evals/cases/W04-drafts.jsonl"
OUTCOMES = {
    True: "You can ask to return this parcel.",
    False: "We cannot accept this parcel as a return.",
}
LAST_DAY = "Last day to ask: "
SOURCE = "Source: "


def load_cases():
    return [json.loads(line) for line in CASES.read_text(encoding="utf-8").splitlines() if line.strip()]


class CaseClient:
    """Replay the extraction and opening supplied for this message."""

    def __init__(self, case):
        self.case = case
        self.requests = []

    def complete(self, request):
        self.requests.append(request)
        if len(self.requests) == 1:
            topic = self.case["topic"]
            tracking = self.case["tracking"]
            text = json.dumps({
                "primary_topic": topic, "topics": [topic],
                "tracking_numbers": [tracking] if tracking else [],
            })
        else:
            text = self.case.get("opening", "")
        return ChatResponse(text, "fixed", "stop")


def inspect_draft(body, case, decision, requests):
    opening, _, remainder = body.partition("\n")
    lines = [line.strip() for line in remainder.splitlines() if line.strip()]
    decision_lines = [line for line in lines if not line.startswith(("> ", SOURCE))]
    dates = [line[len(LAST_DAY):].removesuffix(".") for line in decision_lines
             if line.startswith(LAST_DAY)]
    quotes = [line[2:] for line in lines if line.startswith("> ")]
    sources = [line[len(SOURCE):] for line in lines if line.startswith(SOURCE)]
    heading = case["heading"]
    section = headed_text("returns-policy", heading) or ""
    supporting_lines = [line for line in section.splitlines() if case["evidence"] in line]
    expected_date = [] if decision.last_day is None else [format_day(decision.last_day)]
    observed = {
        "opening": opening,
        "decision": next((line for line in decision_lines if line in OUTCOMES.values()), ""),
        "last_day": dates[0] if len(dates) == 1 else "",
        "quote": quotes[0] if len(quotes) == 1 else "",
        "source": sources[0] if len(sources) == 1 else "",
    }
    return {
        "decision": (decision.reason == case["outcome"]
                     and decision_lines.count(OUTCOMES[decision.allowed]) == 1
                     and OUTCOMES[not decision.allowed] not in decision_lines),
        "date": bool(body) and dates == expected_date,
        "source": (sources == [f"returns-policy / {heading}"] and len(quotes) == 1
                   and quotes[0] in supporting_lines
                   and f"> {quotes[0]}\n{SOURCE}{sources[0]}" in body),
        "opening": requests == 2 and opening == case["opening"],
        "observed": observed,
    }


def run_case(connection, draft_reply, case):
    original = repository.get_message(connection, "M-01001")
    tracking = case["tracking"]
    message = replace(
        original, id="W04-" + case["id"], received_at=parse_utc(case["at"]),
        subject=case["question"], body=" ".join(filter(None, (case["question"], tracking))),
    )
    insert_record(connection, "messages", message)
    connection.commit()
    client = CaseClient(case)
    result = draft_reply(connection, message, client)
    rows = connection.execute("SELECT id FROM drafts WHERE message_id = ?", (message.id,)).fetchall()
    no_send = (not repository.get_replies(connection, message.id)
               and repository.get_message(connection, message.id).status == message.status)
    if case["outcome"] is None or case.get("withhold"):
        withheld = result is None and not rows
        return {
            "decision": withheld if case["outcome"] is None else None,
            "date": None, "source": None, "no_send": no_send,
            "opening": withheld and len(client.requests) == 2 if case.get("withhold") else None,
            "observed": {"draft": "No draft saved" if withheld else "Unexpected draft"},
        }
    decision = services.check_return(connection, tracking, message.received_at)
    body = ""
    if len(rows) == 1 and result == rows[0]["id"]:
        row = drafts.get_draft(connection, result)
        if row["kind"] == "draft" and row["reply_id"] is None:
            body = row["body"]
    return {**inspect_draft(body, case, decision, len(client.requests)), "no_send": no_send}


def render_report(draft_reply):
    with TemporaryDirectory() as scratch:
        path = Path(scratch) / "drafts.db"
        seed_database(path)
        with connect(path) as connection:
            drafts.create_draft_schema(connection)
            rows = [(case, run_case(connection, draft_reply, case)) for case in load_cases()]
    checks = ("decision", "date", "source", "opening", "no_send")
    marks = {True: "pass", False: "fail", None: "—"}
    lines = [
        "# Week 4 draft checks",
        "",
        "The offline client replayed an extraction and opening for each return.",
        "",
        "| Case | Decision | Date | Source | Opening | No reply recorded |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for case, result in rows:
        lines.append("| " + " | ".join([case["id"], *(marks[result[key]] for key in checks)]) + " |")
    lines.append("")
    for key in checks:
        values = [result[key] for _, result in rows if result[key] is not None]
        lines.append(f"- {key}: {sum(values)} / {len(values)}")
    for case, result in rows:
        lines.extend(("", f"## {case['id']}", "", f"- Message: {case['question']}"))
        for field, value in result["observed"].items():
            lines.append(f"- {field.replace('_', ' ').capitalize()}: {value or '—'}")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["report"])
    args = parser.parse_args()
    if args.command == "report":
        from bayline.assist.draft import draft_reply

        destination = ROOT / "evals/reports/drafts/W04.md"
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(render_report(draft_reply), encoding="utf-8", newline="\n")
        print(destination.relative_to(ROOT))


if __name__ == "__main__":
    main()
