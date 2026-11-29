"""Local staff draft storage and approval."""

import argparse
import json
import sqlite3
from pathlib import Path

from . import repository as repo
from .config import database_path
from .db import connect, insert_record, transaction
from .models import Reply
from .services import _next_id, _staff
from .timeutil import parse_utc, to_utc_text


def create_draft_schema(connection):
    connection.execute("""
    CREATE TABLE IF NOT EXISTS drafts (
    id INTEGER PRIMARY KEY,
    message_id TEXT NOT NULL REFERENCES messages(id),
    created_at TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('draft','hand_off')),
    body TEXT,
    reason TEXT,
    to_staff TEXT REFERENCES staff(id),
    reply_id TEXT UNIQUE REFERENCES replies(id),
    CHECK (
        (kind = 'draft' AND body IS NOT NULL AND length(trim(body)) > 0
            AND reason IS NULL AND to_staff IS NULL)
        OR (kind = 'hand_off' AND body IS NULL AND reason IS NOT NULL
            AND length(trim(reason)) > 0 AND reply_id IS NULL)
    )
);
    """)


def _write_reply(connection, message_id, author, body, at):
    if not body.strip():
        raise ValueError("Reply cannot be empty")
    _staff(connection, author)
    message = repo.get_message(connection, message_id)
    if at < message.received_at:
        raise ValueError("Reply precedes the message")
    reply_id = _next_id(connection, "replies", "REP")
    insert_record(connection, "replies", Reply(reply_id, message_id, at, author, body))
    connection.execute("UPDATE messages SET status = 'answered' WHERE id = ?", (message_id,))
    return reply_id


def save_draft(connection, message_id, body):
    if not body.strip():
        raise ValueError("Draft cannot be empty")
    with transaction(connection):
        create_draft_schema(connection)
        message = repo.get_message(connection, message_id)
        return connection.execute(
            "INSERT INTO drafts (message_id, created_at, kind, body) VALUES (?, ?, 'draft', ?)",
            (message.id, to_utc_text(message.received_at), body),
        ).lastrowid


def save_handoff(connection, message_id, reason, to_staff=None):
    if not reason.strip():
        raise ValueError("Hand-off needs a reason")
    with transaction(connection):
        create_draft_schema(connection)
        message = repo.get_message(connection, message_id)
        if to_staff is not None:
            _staff(connection, to_staff)
        return connection.execute(
            "INSERT INTO drafts (message_id, created_at, kind, reason, to_staff) "
            "VALUES (?, ?, 'hand_off', ?, ?)",
            (message.id, to_utc_text(message.received_at), reason, to_staff),
        ).lastrowid


def get_draft(connection, draft_id):
    create_draft_schema(connection)
    row = connection.execute("SELECT * FROM drafts WHERE id = ?", (draft_id,)).fetchone()
    if row is None:
        raise repo.NotFoundError("Draft not found")
    return dict(row)


def approve_draft(connection, draft_id, author, at, *, edited_body=None):
    """Record a staff-approved reply in the local simulation."""
    with transaction(connection):
        draft = get_draft(connection, draft_id)
        if draft["kind"] != "draft":
            raise ValueError("A hand-off cannot be approved as a reply")
        if draft["reply_id"] is not None:
            raise ValueError("This draft has already been approved")
        body = draft["body"] if edited_body is None else edited_body
        reply_id = _write_reply(connection, draft["message_id"], author, body, at)
        connection.execute("UPDATE drafts SET reply_id = ? WHERE id = ?", (reply_id, draft_id))
        return reply_id


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    preview = commands.add_parser("preview")
    approve = commands.add_parser("approve")
    for command in (preview, approve):
        command.add_argument("draft_id", type=int)
        command.add_argument("--db", type=Path)
    approve.add_argument("--by", required=True)
    approve.add_argument("--at", required=True)
    approve.add_argument("--body")
    args = parser.parse_args(argv)
    path = args.db or database_path()
    if not path.is_file():
        parser.exit(2, "Database missing. Seed it first.\n")
    try:
        with connect(path) as connection:
            if args.command == "preview":
                result = get_draft(connection, args.draft_id)
            else:
                reply = approve_draft(connection, args.draft_id, args.by,
                                      parse_utc(args.at), edited_body=args.body)
                result = {"id": reply}
    except (ValueError, sqlite3.DatabaseError, repo.NotFoundError) as error:
        parser.exit(2, f"{error}\n")
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
