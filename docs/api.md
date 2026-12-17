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

## Official OpenAI SDK

Any OpenAI-compatible router (for example a local `freellmapi` instance on
port 3001) can be driven with the official SDK — only `base_url` and
`api_key` change. `model="auto"` lets the router choose the upstream and
report it in the `x-routed-via` response header:

```python
from openai import OpenAI

client = OpenAI(
    base_url="http://localhost:3001/v1",
    api_key="freellmapi-your-unified-key",
)

response = client.chat.completions.with_raw_response.create(
    model="auto",  # or "auto:fast", "auto:smart", a profile, or a model id
    messages=[{"role": "user", "content": "Summarise the fall of Rome in one sentence."}],
)
completion = response.parse()
print(completion.choices[0].message.content)
print("Routed via:", response.headers.get("x-routed-via"))
```

A runnable version with streaming, CLI flags, and `FREELLMAPI_*` environment
overrides lives in `examples/openai_sdk_client.py`:

```bash
pip install openai
python examples/openai_sdk_client.py "Explain FTS5 in one sentence."
python examples/openai_sdk_client.py --model auto:smart --stream "count to five"
```
