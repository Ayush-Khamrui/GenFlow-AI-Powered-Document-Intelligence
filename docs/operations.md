# Operating GenFlow

## Single-host deployment

Use a trusted host with encrypted local storage. Provision a long, random URL-safe key per workspace. Keep the same key across restarts. A different key opens a different database. The following example creates a new key for an isolated trial. For a persistent service, load it from a secret manager.

```sh
export GENFLOW_KEYS="$(openssl rand -hex 32)"
docker build -t genflow:local .
bash tests/container.sh genflow:local
docker run -d --name genflow --restart unless-stopped \
  --read-only --cap-drop=ALL --security-opt=no-new-privileges \
  -p 127.0.0.1:8765:8000 -v genflow-data:/data \
  -e GENFLOW_KEYS genflow:local
```

The image runs as UID 10001. Use a new named volume or grant that UID write access to a dedicated mount. The container starts in search mode. For model support set GENFLOW_MODEL, GENFLOW_EMBED and OLLAMA_URL to reach an isolated Ollama service from inside the container. The model endpoint receives private text. Never publish it directly. Keep one Uvicorn worker per data directory. Admission control and workspace locks are process-local.

## Release and recovery

- Version 2 replaces the Flask response, hardcoded input and Chroma index. Preserve the original text, reimport it and migrate callers to bearer authentication and the documented response fields. Leave legacy volumes intact until acceptance.
- Monitor /healthz for process health and /readyz for database reads. Neither endpoint checks inference. Probe a dedicated synthetic workspace after deployment, verify vector count, submit a known question and check the citation. Inspect trace for fallback. Logs carry request IDs, HTTP status and elapsed milliseconds. Aggregate 429, 503 and p95 latency at the gateway.
- Set TLS, identity controls, connection and request limits at the gateway before exposing beyond localhost. Disable body, token and query-string logging. The service allows 60 API requests per key per minute and two concurrent searches per process. It has no built-in SSO or distributed rate limiter.
- Use a local disk. Stop writes before taking an encrypted volume snapshot. Back up the corresponding keys separately. Test recovery with a private staging instance. For rollback, stop the new container, restore a matching snapshot and run the previous image. After suspected credential exposure, retire the old key and reimport under a new key. Remove old databases and snapshots following your retention policy.
- An import indexes the first 1,500 characters of each message for vector search and keeps the full parsed message for keyword search. Model timeouts can leave the import keyword-only. Check the vector count and reimport after recovery. The parser recognizes numeric dates in common bracketed iOS and dashed Android exports. Validate counts against your locale before relying on results.
- Store model versions and deployment image digests with release records. Repeat the synthetic benchmark and use a representative evaluation set before adjusting thresholds. No multi-host availability or external security assessment is implied.

## Updating dependencies

Run `uv lock --upgrade`, review the changes and regenerate the container requirements with `uv export --frozen --no-dev --no-emit-project -o requirements.txt`. Run the full CI checks before deployment.
