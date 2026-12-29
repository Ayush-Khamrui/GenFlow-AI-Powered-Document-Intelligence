"""Local synthetic retrieval evaluation. Never opens the user's workspace."""

import os
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from app.retrieval import embed, retrieve
from app.store import Store

ROWS = [
    ("09:00", "Mira", "The design review is in Studio B on Friday. #Atlas"),
    ("09:02", "Jay", "I'll bring the prototypes. #Atlas"),
    ("09:05", "Mira", "The launch budget is 8200 rupees."),
    ("09:07", "Ari", "Train tickets are booked for Mumbai."),
    ("09:09", "Dev", "The laptop charger is in the top drawer."),
    ("09:11", "Kai", "We reserved a table at the Italian restaurant."),
    ("09:12", "Kim", "The veterinarian will examine our cat tomorrow."),
    ("09:13", "Jo", "The database backup runs nightly at midnight."),
]
CASES = [
    ("design review", 1),
    ("prototypes", 2),
    ("launch budget", 3),
    ("Mumbai", 4),
    ("laptop charger", 5),
    ("Italian restaurant", 6),
    ("cat", 7),
    ("database backup", 8),
    ("rail journey", 4),
    ("pet doctor", 7),
    ("dinner reservation", 6),
    ("computer power adapter", 5),
]


def run():
    model = os.getenv("GENFLOW_EMBED", "all-minilm")
    url = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
    with TemporaryDirectory() as folder:
        store = Store(Path(folder) / "eval.db")
        store.replace("eval", ROWS, embed([row[2] for row in ROWS], model, url), model)
        for mode in ("keyword", "hybrid", "graph"):
            start = time.perf_counter()
            ranks = []
            for question, wanted in CASES:
                hits, trace = retrieve(store, question, mode, model, url)
                if "vectors_unavailable" in trace:
                    raise RuntimeError("The embedding model must be available")
                ranks.append(
                    next((i for i, h in enumerate(hits, 1) if h["id"] == wanted), None)
                )
            print(
                mode,
                "top1",
                ranks.count(1),
                "top3",
                sum(bool(r and r <= 3) for r in ranks),
                "of",
                len(CASES),
                "seconds",
                round(time.perf_counter() - start, 3),
            )
        hits, _ = retrieve(store, "design review", "graph", model, url)
        print("linked prototype", any(h["id"] == 2 and "path" in h for h in hits))


if __name__ == "__main__":
    run()
