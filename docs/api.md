# HTTP API (`ai_server.py`)

Start the server:

```bash
ai serve            # default port from config
ai serve --port 8080
```

Auth: set `AI_SERVER_TOKEN` to require `Authorization: Bearer <token>`.
Rate limiting: `AI_RATE_LIMIT_ENABLED`, `AI_RATE_LIMIT_WINDOW` (s),
`AI_RATE_LIMIT_MAX_REQUESTS` per IP per window.

## Endpoints

| Method | Path | Body / notes |
|---|---|---|
| GET | `/health` | `{status, model_loaded, ...}` |
| POST | `/generate` | `{messages: [{role, content}], model?, temperature?, top_p?, max_tokens?, stream?}` → `{reply, ...}` |
| POST | `/generate/stream` | Same payload; NDJSON token stream when `stream: true` |
| POST | `/embeddings` | `{texts: ["..."]}` → `{embeddings: [[...]]}` |

Errors are JSON: `{"error": "..."}` with a matching HTTP status
(400 invalid payload, 401 bad/missing token, 429 rate limited,
503 model not loaded yet).

## Python client (`ai_client.py`)

```python
from ai_client import generate, health

print(health())
reply = generate({"messages": [{"role": "user", "content": "hi"}]})
print(reply["reply"])
```

`generate_stream(payload)` yields tokens incrementally;
`embeddings(texts)` returns vectors for a list of strings.
Server URL resolution: `AI_SERVER_URL` env or the default
`http://127.0.0.1:8080`.
