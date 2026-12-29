"""One SQLite database per configured workspace. Imports replace the active chat."""

import re
import sqlite3
from contextlib import closing
from pathlib import Path

from app.retrieval import entities

HEADER = re.compile(
    r"^\[?(\d{1,4}[/.-]\d{1,2}[/.-]\d{1,4},?\s+\d{1,2}:\d{2}(?::\d{2})?(?:\s?[ap]\.?m\.?)?)"
    r"(?:\]\s*|\s+[-–]\s+)(.*)$",
    re.IGNORECASE,
)
STOP = {
    "a",
    "an",
    "and",
    "are",
    "at",
    "be",
    "by",
    "can",
    "did",
    "do",
    "does",
    "for",
    "from",
    "had",
    "have",
    "how",
    "i",
    "in",
    "is",
    "it",
    "me",
    "of",
    "on",
    "or",
    "our",
    "please",
    "said",
    "the",
    "that",
    "this",
    "to",
    "was",
    "we",
    "were",
    "what",
    "when",
    "where",
    "which",
    "who",
    "why",
    "will",
    "with",
    "you",
    "tell",
    "about",
    "my",
    "us",
}


def parse(text):
    rows = []
    current = None
    for raw in text.splitlines():
        line = raw.strip().lstrip("\ufeff\u200e\u200f")
        if match := HEADER.match(line):
            current = None
            stamp, rest = match.groups()
            name, sep, body = rest.partition(": ")
            if sep and 0 < len(name.strip()) <= 100 and body.strip():
                current = [stamp, name.strip(), [body.strip()]]
                rows.append(current)
        elif line and current:
            current[2].append(line)
    if not rows:
        raise ValueError(
            "No messages found. Choose a WhatsApp text export without media."
        )
    if len(rows) > 25000:
        raise ValueError("Import up to 25,000 messages at once.")
    return [(stamp, name, "\n".join(lines)) for stamp, name, lines in rows]


def terms(text):
    return list(
        dict.fromkeys(w for w in re.findall(r"[^\W_]+", text.lower()) if w not in STOP)
    )[:16]


class Store:
    def __init__(self, path: Path):
        self.path = path
        with closing(self.connect()) as db:
            db.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS messages USING fts5(stamp UNINDEXED, sender, body, tokenize='porter unicode61')"
            )
            db.execute("CREATE TABLE IF NOT EXISTS info(name TEXT, total INTEGER)")
            db.execute(
                "CREATE TABLE IF NOT EXISTS vectors(id INTEGER PRIMARY KEY, model TEXT, embedding BLOB)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS edges(mid INTEGER,node TEXT,PRIMARY KEY(mid,node))"
            )
            db.execute("CREATE INDEX IF NOT EXISTS by_node ON edges(node,mid)")
            db.commit()

    def connect(self):
        db = sqlite3.connect(self.path, timeout=3)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA secure_delete=ON")
        return db

    def replace(self, name, rows, vectors=(), model=""):
        with closing(self.connect()) as db, db:
            db.execute("DELETE FROM messages")
            db.execute("DELETE FROM info")
            db.execute("DELETE FROM edges")
            db.execute("DELETE FROM vectors")
            if rows:
                db.executemany(
                    "INSERT OR IGNORE INTO edges VALUES (?,?)",
                    (
                        (i, node)
                        for i, (location, author, body) in enumerate(rows, 1)
                        for node in entities(
                            author, body, location if name in ("PDF", "DOCX") else None
                        )
                    ),
                )
                db.executemany(
                    "INSERT INTO vectors VALUES (?,?,?)",
                    ((i, model, v.tobytes()) for i, v in enumerate(vectors, 1)),
                )
                db.executemany("INSERT INTO messages VALUES (?,?,?)", rows)
                db.execute("INSERT INTO info VALUES (?,?)", (name, len(rows)))

    def status(self):
        with closing(self.connect()) as db:
            row = db.execute("SELECT * FROM info").fetchone()
            return dict(row) if row else {"name": None, "total": 0}

    def search(self, question, db):
        words = terms(question)
        if not words:
            return []
        query = " OR ".join(f'"{word}"' for word in words)
        return [
            r[0]
            for r in db.execute(
                """SELECT rowid FROM messages WHERE messages MATCH ?
            ORDER BY bm25(messages,0,0.4,1),rowid DESC LIMIT 12""",
                (query,),
            )
        ]

    def excerpt(self, db, mid, question):
        row = db.execute(
            "SELECT rowid AS id,stamp,sender,body FROM messages WHERE rowid=?", (mid,)
        ).fetchone()
        hit = dict(row)
        body = hit["body"]
        if len(body) > 700:
            pos = min(
                (body.lower().find(w) for w in terms(question) if w in body.lower()),
                default=0,
            )
            start = max(0, pos - 200)
            hit["body"] = body[start : start + 700]
        return hit
