# GenFlow · Search PDFs, Word documents and WhatsApp chats

[![Checks](https://github.com/Ayush-Khamrui/GenFlow-AI-Powered-Document-Intelligence/actions/workflows/ci.yml/badge.svg)](https://github.com/Ayush-Khamrui/GenFlow-AI-Powered-Document-Intelligence/actions/workflows/ci.yml)

Ask a question and trace the exact wording to a page, paragraph, table row or timestamped message. GenFlow runs on one host with SQLite and optional local models. No cloud key is required.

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

Reimport after enabling or changing the embedding model. Choose **Import file** to index one source per workspace, up to 5 MiB. A successful import replaces the previous source. Failed parsing preserves it.

| File | Searchable content | Citation |
| --- | --- | --- |
| PDF | Layout-aware text extraction for unlocked PDFs up to 500 pages. Local English OCR for scanned pages and suspicious spacing. | Physical page number starting at 1 |
| DOCX | Main body paragraphs and top-level tables. Headers, footers and images are excluded. | Paragraph number or table and row |
| WhatsApp TXT | UTF-8 export without media | Author, date and time |

PDF extraction uses PyMuPDF. It groups text around short bold headings, preserves paragraph breaks and joins lowercase words split by line-end hyphens. Install Tesseract with English language data for local OCR (on macOS, run `brew install tesseract`). The Docker image includes it. Unreadable pages can cause the import to fail. Split long scans into smaller files to stay within the 75-second PDF parsing budget. Check OCR quotes against the original page. Reimport older PDFs to rebuild their indexes.

Long passages overlap within each section. The service caps extracted text at two million characters and 25,000 passages. It stores extracted text and indexes locally and discards the original upload. Use only data you have permission to process. Locking clears the browser session. Deleting clears active records, without guaranteeing forensic erasure.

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
| Graph | Expand the top three seeds through shared sections, authors, @mentions and #topics. Return explicit two-hop paths. | This small graph captures explicit links. Shared names can conflate people and shared tags do not prove agreement. |
| Agent | Inspect initial evidence and choose finish, graph or a rewritten search. | One follow-up maximum. The planner cannot execute shell commands, write records or choose endpoints. |

Changing the mode after a search reruns the current question. Keyword mode returns ranked passages with literal highlights and skips the model. Hybrid shows individual keyword and vector ranks. Graph shows the paths to linked excerpts. Agent reports its action and can return up to three cited sentences. A shared top result can be correct across modes.

For hybrid and graph answers the model selects a source and a literal substring. The service checks both before returning a quote. A conservative term check can reject valid paraphrases. A verified quote proves provenance only. Read the sources to judge relevance. With missing models the service can still return matching excerpts. The trace records retrieval steps and vector outages.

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
| POST /api/chat | Raw body with Content-Type `text/plain`, `application/pdf` or `application/vnd.openxmlformats-officedocument.wordprocessingml.document`. Compare vectors with total to detect fallback. |
| DELETE /api/chat | Clear passages, edges and vectors |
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
