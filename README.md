# GenFlow · Local retrieval over chat exports

GenFlow explores how retrieved conversation history influences generated replies. A Flask endpoint loads a WhatsApp export and asks Gemma to draft a response in a participant's style. Use fictional conversations or consented examples.

```mermaid
flowchart LR
    A[POST /api/ask] --> B[WhatsApp loader] --> C[Hugging Face embeddings]
    C --> D[(Chroma)] --> E[Top three documents] --> F[Gemma 2B via Ollama]
```

## Run a local experiment

Start Ollama and prepare a synthetic WhatsApp text export. In [the route](app/routes/api_routes.py), replace the machine-specific argument to `load_documents` with your local path. Run these commands from the repository root in an isolated Python environment.

```sh
pip install -r requirements.txt
ollama pull gemma:2b
python -m flask --app app.main:create_app run
```

From a second terminal, ask about a detail in the export.

```sh
curl http://127.0.0.1:5000/api/ask -H 'Content-Type: application/json' -d '{"question":"What time did we agree to meet?"}'
```

## Where retrieval breaks down

The [query service](app/services/query_service.py) builds the index during each request and skips the splitter. The prompt explicitly permits invention when evidence is missing. A fluent answer can therefore contradict the conversation.

Try one question with a known answer and one about an event absent from the export. Inspect the retrieved text and record unsupported statements separately from retrieval misses. For a shared deployment, move indexing out of the request path, isolate collections by user and require a source or an explicit abstention. Keep the current prototype local.

## License

[MIT](LICENSE)
