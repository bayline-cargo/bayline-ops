# Week 4 draft checks

Run `python -m evals.drafts report` from the repository root after adding
`bayline.assist.draft.draft_reply`. The runner uses a temporary sample database,
your search and an offline client. It writes `evals/reports/drafts/W04.md`.

The local desk can open a pending draft with `python -m bayline.drafts preview ID`.
Use `python -m bayline.drafts approve ID --by STAFF --at UTC` to record the checked
reply in the local simulation. Add `--body` to supply edited wording. The drafter
only saves proposed wording through `bayline.drafts.save_draft`.
