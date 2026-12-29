"""Bounded read-only retrieval. No model-generated SQL, URLs, or credentials."""

import re
import time
from collections import defaultdict
from contextlib import closing

import httpx
import numpy as np


def entities(author, body, location=None):
    if location:
        yield "section:" + location.split(",")[0]
    else:
        yield "person:" + author.casefold()
    for tag in sorted(set(re.findall(r"(?<!\w)[#@][\w-]{2,50}", body)))[:12]:
        yield ("person:" if tag.startswith("@") else "topic:") + tag[1:].casefold()


def embed(texts, model, url):
    vectors = []
    deadline = time.monotonic() + 90
    with httpx.Client(timeout=httpx.Timeout(15, connect=2), trust_env=False) as client:
        for i in range(0, len(texts), 64):
            if time.monotonic() > deadline:
                raise ValueError("Embedding deadline exceeded")
            batch = texts[i : i + 64]
            r = client.post(
                url.rstrip("/") + "/api/embed",
                json={"model": model, "input": batch, "truncate": True},
            )
            r.raise_for_status()
            matrix = np.asarray(r.json()["embeddings"], dtype="<f4")
            if (
                matrix.ndim != 2
                or len(matrix) != len(batch)
                or not 0 < matrix.shape[1] <= 4096
                or not np.isfinite(matrix).all()
            ):
                raise ValueError("Invalid vector batch")
            vectors.extend(
                matrix / np.maximum(np.linalg.norm(matrix, axis=1, keepdims=True), 1e-9)
            )
    return vectors


def semantic(db, question, model, url):
    stored = db.execute("SELECT model FROM vectors LIMIT 1").fetchone()
    if not stored or stored[0] != model:
        return []
    vec = embed([question], model, url)[0]
    matches = []
    cursor = db.execute("SELECT id,embedding FROM vectors")
    while batch := cursor.fetchmany(512):
        values = np.frombuffer(b"".join(row[1] for row in batch), dtype="<f4").reshape(
            len(batch), -1
        )
        scores = values @ vec
        matches.extend(
            (float(score), row[0]) for row, score in zip(batch, scores) if score >= 0.38
        )
    return [mid for score, mid in sorted(matches, reverse=True)[:12]]


def neighbors(db, seeds):
    """Message -> typed entity -> related message, with explicit edge provenance."""
    paths = {}
    for seed in seeds[:3]:
        for row in db.execute(
            """SELECT e.node,other.mid FROM edges e JOIN edges other
            ON e.node=other.node WHERE e.mid=? AND other.mid!=?
            ORDER BY CASE WHEN e.node LIKE 'topic:%' THEN 0 ELSE 1 END,abs(other.mid-e.mid),other.mid LIMIT 6""",
            (seed, seed),
        ):
            if row[1] not in seeds:
                paths.setdefault(row[1], {"via": row[0], "from_message": seed})
    return paths


def retrieve(store, question, mode, model, url):
    with closing(store.connect()) as db:
        db.execute("BEGIN")
        lexical = store.search(question, db)
        ranks = {"keyword": lexical}
        trace = ["keyword"]
        if mode != "keyword" and model:
            try:
                ranks["vector"] = semantic(db, question, model, url)
                trace.append(
                    "vector"
                    if db.execute(
                        "SELECT 1 FROM vectors WHERE model=? LIMIT 1", (model,)
                    ).fetchone()
                    else "vectors_unavailable"
                )
            except (httpx.HTTPError, KeyError, TypeError, ValueError):
                trace.append("vectors_unavailable")
        elif mode != "keyword":
            trace.append("vectors_disabled")
        scores = defaultdict(float)
        for ids in ranks.values():
            for i, mid in enumerate(ids, 1):
                scores[mid] += 1 / (60 + i)
        ordered = sorted(scores, key=scores.get, reverse=True)
        paths = {}
        if mode == "graph":
            paths = neighbors(db, ordered[:3])
            trace.append("graph")
            ordered = list(dict.fromkeys(ordered[:3] + list(paths)[:3] + ordered))
        hits = []
        for mid in ordered[:6]:
            hit = store.excerpt(db, mid, question)
            hit["matched_by"] = [name for name, ids in ranks.items() if mid in ids]
            hit["ranks"] = {
                name: ids.index(mid) + 1 for name, ids in ranks.items() if mid in ids
            }
            if mid in paths:
                hit["path"] = paths[mid]
                hit["matched_by"].append("graph")
            hits.append(hit)
        return hits, trace
