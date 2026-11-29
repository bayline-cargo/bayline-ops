import json
import shutil
import sqlite3
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

from bayline import drafts, repository
from bayline.db import connect
from bayline.drafts import main
from bayline.sample.generate import AS_OF
from bayline.sample.load import seed_database
from bayline.timeutil import to_utc_text

MESSAGE = "M-01001"
STAFF = "reem.adel"


class DraftStoreTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = TemporaryDirectory()
        cls.addClassCleanup(root.cleanup)
        cls.seed = Path(root.name) / "seed.db"
        seed_database(cls.seed)

    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / "desk.db"
        shutil.copyfile(self.seed, self.path)
        self.db = connect(self.path)
        self.addCleanup(self.db.close)

    def test_stores_draft_and_handoff_without_answering(self):
        db = self.db
        draft = drafts.get_draft(db, drafts.save_draft(db, MESSAGE, "Draft wording"))
        handoff = drafts.get_draft(db, drafts.save_handoff(db, MESSAGE, "needs_review", STAFF))
        expected_time = to_utc_text(repository.get_message(db, MESSAGE).received_at)
        self.assertEqual((draft["kind"], draft["body"]), ("draft", "Draft wording"))
        self.assertEqual((handoff["kind"], handoff["reason"]), ("hand_off", "needs_review"))
        self.assertEqual(handoff["to_staff"], STAFF)
        self.assertEqual(draft["created_at"], expected_time)
        self.assertEqual(handoff["created_at"], expected_time)
        self.assertIsNone(drafts.get_draft(db, drafts.save_handoff(db, MESSAGE, "desk"))["to_staff"])
        self.assertEqual(repository.get_replies(db, MESSAGE), [])
        self.assertEqual(repository.get_message(db, MESSAGE).status, "new")

    def test_approval_preserves_original_wording(self):
        self.assert_approval_once(None)

    def test_approval_records_edited_wording(self):
        self.assert_approval_once("Edited by the desk.")

    def assert_approval_once(self, edited):
        db = self.db
        draft_id = drafts.save_draft(db, MESSAGE, "Original draft.")
        reply = drafts.approve_draft(db, draft_id, STAFF, AS_OF, edited_body=edited)
        with self.assertRaisesRegex(ValueError, "already been approved"):
            drafts.approve_draft(db, draft_id, STAFF, AS_OF)
        [saved] = repository.get_replies(db, MESSAGE)
        self.assertEqual((saved.id, saved.author, saved.body), (reply, STAFF, edited or "Original draft."))
        self.assertEqual(repository.get_message(db, MESSAGE).status, "answered")
        self.assertEqual(drafts.get_draft(db, draft_id)["reply_id"], reply)

    def test_failed_approval_leaves_a_pending_draft_for_retry(self):
        db = self.db
        draft_id = drafts.save_draft(db, MESSAGE, "Original draft.")
        db.execute(
            "CREATE TRIGGER block_approval BEFORE UPDATE ON drafts "
            "BEGIN SELECT RAISE(ABORT, 'approval blocked'); END"
        )
        with self.assertRaisesRegex(sqlite3.IntegrityError, "approval blocked"):
            drafts.approve_draft(db, draft_id, STAFF, AS_OF)
        self.assertIsNone(drafts.get_draft(db, draft_id)["reply_id"])
        self.assertEqual(repository.get_replies(db, MESSAGE), [])
        self.assertEqual(repository.get_message(db, MESSAGE).status, "new")
        db.execute("DROP TRIGGER block_approval")
        self.assertTrue(drafts.approve_draft(db, draft_id, STAFF, AS_OF))
        self.assertEqual(len(repository.get_replies(db, MESSAGE)), 1)

    def test_handoff_and_invalid_edits_cannot_send(self):
        db = self.db
        handoff = drafts.save_handoff(db, MESSAGE, "needs_review")
        draft = drafts.save_draft(db, MESSAGE, "Pending.")
        with self.assertRaisesRegex(ValueError, "hand-off"):
            drafts.approve_draft(db, handoff, STAFF, AS_OF)
        with self.assertRaisesRegex(ValueError, "empty"):
            drafts.approve_draft(db, draft, STAFF, AS_OF, edited_body="   ")
        with self.assertRaises(repository.NotFoundError):
            drafts.approve_draft(db, draft, "unknown", AS_OF)
        self.assertIsNone(drafts.get_draft(db, draft)["reply_id"])
        self.assertEqual(repository.get_replies(db, MESSAGE), [])

    def test_local_cli_reviews_and_approves_an_edit(self):
        args = ["--db", str(self.path)]
        draft = drafts.save_draft(self.db, MESSAGE, "Pending.")
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(main(["preview", str(draft), *args]), 0)
        self.assertEqual(json.loads(output.getvalue())["body"], "Pending.")
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(main(["approve", str(draft), "--by", STAFF, "--at",
                                   to_utc_text(AS_OF), "--body", "Checked.", *args]), 0)
        [reply] = repository.get_replies(self.db, MESSAGE)
        self.assertEqual(json.loads(output.getvalue())["id"], reply.id)
        self.assertEqual(reply.body, "Checked.")

    def test_create_schema_adds_drafts_to_a_previous_database(self):
        original = repository.get_message(self.db, MESSAGE)
        drafts.create_draft_schema(self.db)
        drafts.create_draft_schema(self.db)
        self.assertGreater(drafts.save_draft(self.db, MESSAGE, "Pending."), 0)
        self.assertEqual(repository.get_message(self.db, MESSAGE), original)
