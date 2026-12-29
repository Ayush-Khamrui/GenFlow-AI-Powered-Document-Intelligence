# GenFlow · Search a WhatsApp conversation with evidence

[![Checks](https://github.com/Ayush-Khamrui/GenFlow-AI-Powered-Document-Intelligence/actions/workflows/ci.yml/badge.svg)](https://github.com/Ayush-Khamrui/GenFlow-AI-Powered-Document-Intelligence/actions/workflows/ci.yml)

Find the message that settled a decision. Import a text export, ask a question, and check the exact wording, author and timestamp. GenFlow runs on one host with SQLite and optional local models. No cloud key is required.

[Quick start](#quick-start) · [Retrieval design](#retrieval-design) · [Evaluation](#evaluation) · [API and MCP](#api-and-mcp) · [Deployment](docs/operations.md)

![Graph search returning the original message and a linked prototype discussion](docs/example.png)

## Quick start

With Python 3.13 and uv installed, run the following in the repository root.

```sh
uv sync --locked
uv run python -m app.main
```

Open [localhost on port 8765](http://127.0.0.1:8765). Read the key with `cat data/.local-key` in a second terminal. Keep it private. Select **Try sample chat**, choose **Graph**, and ask “Where is the design review?” The linked prototype message shares the #Atlas tag.

The base setup supports full-text search and graph expansion. To enable semantic search, agent planning and quote selection, start Ollama locally, stop the Python process, then run the following.

```sh
ollama pull all-minilm
ollama pull qwen2.5:1.5b
GENFLOW_EMBED=all-minilm GENFLOW_MODEL=qwen2.5:1.5b uv run python -m app.main
```

Reimport after enabling or changing the embedding model. Export a WhatsApp conversation **without media**, extract the UTF-8 text file, and choose **Import text file**. Each key holds one conversation. Import replaces it. Use only data you have permission to process. Locking clears the browser session. Deleting clears active records, without guaranteeing forensic erasure.

## Retrieval design

```mermaid
flowchart LR
    UI[Browser] --> API[FastAPI]
    MCP[Read-only MCP tools] --> API
    API --> DB[(Workspace SQLite)]
    DB --> K[FTS5 BM25]
    DB --> V[Vector cosine]
    K --> R[Reciprocal rank fusion]
    V --> R
    R --> G[Optional graph expansion]
    G --> A[Bounded planner]
    A --> Q[Quote and source checks]
    A -. One optional follow-up .-> R
```

| Mode | What happens | Trade-off |
| --- | --- | --- |
| Keyword | FTS5 ranks up to 12 hits with BM25 and English stemming. | Fast for names and exact terms. Other languages may need different tokenization. |
| Hybrid | Combine keyword ranks with up to 12 normalized vector hits using reciprocal rank fusion with constant 60. | A cosine cutoff of 0.38 is a starting point for MiniLM. Exact scans scale linearly. |
| Graph | Expand the top three seeds through author, @mention and #topic nodes. Return explicit two-hop paths. | This small graph captures explicit links. Shared names can conflate people and shared tags do not prove agreement. |
| Agent | Inspect initial evidence and choose finish, graph or a rewritten search. | One follow-up maximum. The planner cannot execute shell commands, write records or choose endpoints. |

The model selects a source and a literal substring. The service checks both before returning a quote. A conservative term check can reject valid paraphrases. A verified quote proves provenance only. Read the sources to judge relevance. With missing models the service can still return matching excerpts. The trace records retrieval steps and vector outages.

## Evaluation

Run `uv run python -m app.evaluate` with Ollama and all-minilm. The [fixture](app/evaluate.py) has eight fictional messages and twelve queries, including four paraphrases. Each query has one expected message.

| Search | Expected message at rank 1 | In top 3 |
| --- | ---: | ---: |
| Keyword | 9/12 | 9/12 |
| Hybrid | 11/12 | 11/12 |
| Graph | 11/12 | 11/12 |

Graph expansion also found the linked prototype discussion. This is a smoke benchmark. It does not establish production accuracy or measure generated answer quality. Before rollout, evaluate representative consented exports, unanswerable questions, false citations and latency under load.

## API and MCP

All `/api` calls require `Authorization: Bearer <workspace-key>`. Use a fixed Content-Length. For example, from a second terminal after importing the sample, run

```sh
export GENFLOW_KEY="$(cat data/.local-key)"
curl -fsS http://127.0.0.1:8765/api/ask \
  -H "Authorization: Bearer $GENFLOW_KEY" -H 'Content-Type: application/json' \
  -d '{"question":"Where is the design review?","mode":"graph"}'
```

| Endpoint | Contract |
| --- | --- |
| GET /api/chat | Count and configured models |
| POST /api/chat | Raw text/plain UTF-8, up to 5 MiB and 25,000 parsed messages. Compare vectors with total to detect fallback. |
| DELETE /api/chat | Clear messages, edges and vectors |
| POST /api/search | JSON question and optional mode, returns excerpts without a chat model call |
| POST /api/ask | Same body, plus quote selection when configured. Use the mode field to distinguish abstention, no match, search only and verified quotes. |

Run the API first. Configure a trusted MCP client to launch the following command with `GENFLOW_KEY` supplied by its secret manager. Set `GENFLOW_API` only if using a different trusted GenFlow endpoint.

```sh
uv --directory /absolute/path/to/GenFlow-AI-Powered-Document-Intelligence run --frozen python -m app.mcp_server
```

The stdio server exposes **search_chat** and **ask_chat**. Both return private excerpts. The adapter offers no write tools, but the underlying workspace key has write access. Avoid clients that forward chat data to an unapproved provider.

## Development

Run `uv run pytest -q`, `uv run ruff check app tests` and `uv run ruff format --check app tests`. See the [operations guide](docs/operations.md) for container tests, migration and deployment boundaries.

[MIT license](LICENSE)
