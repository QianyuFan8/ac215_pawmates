"""OpenAI-compatible chat client. `available()` is False when no key is set,
and every caller then uses its rule-based fallback.

LLM_API_KEY=adc -> no key at all: a short-lived Google OAuth token from Application Default Credentials
(the VM's service account on GCP) is used, for Gemini on Vertex AI's OpenAI-compatible endpoint
(LLM_BASE_URL=https://aiplatform.googleapis.com/v1/projects/<project>/locations/global/endpoints/openapi)."""
import json
import time

from . import config

_client = None
_client_key = None
_creds = None


def available() -> bool:
    return config.LLM_API_KEY not in ("", "none")


def _api_key() -> str:
    """The static key, or (LLM_API_KEY=adc) a Google access token, refreshed before it expires (~1 h)."""
    global _creds
    if config.LLM_API_KEY != "adc":
        return config.LLM_API_KEY
    import google.auth
    import google.auth.transport.requests
    if _creds is None:
        _creds, _ = google.auth.default(scopes=["https://www.googleapis.com/auth/cloud-platform"])
    if not _creds.valid:
        _creds.refresh(google.auth.transport.requests.Request())
    return _creds.token


def _c():
    global _client, _client_key
    key = _api_key()
    if _client is None or key != _client_key:     # new token -> new client
        from openai import OpenAI
        _client, _client_key = OpenAI(base_url=config.LLM_BASE_URL, api_key=key), key
    return _client


def chat_json(system: str, user: str, temperature: float = 0.0, timeout: float | None = None,
              reasoning_effort: str | None = None) -> tuple[dict, dict]:
    """Returns (parsed_json, usage_meta). `timeout` (seconds) bounds this one request and turns off retries;
    `reasoning_effort` is passed through when given (Gemini: "minimal" answers a classification much faster)."""
    t0 = time.time()
    client = _c() if timeout is None else _c().with_options(timeout=timeout, max_retries=0)
    r = client.chat.completions.create(
        model=config.LLM_MODEL, temperature=temperature,
        **({"reasoning_effort": reasoning_effort} if reasoning_effort else {}),
        response_format={"type": "json_object"},
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
    )
    meta = {"model": config.LLM_MODEL, "latency_ms": int((time.time() - t0) * 1000),
            "tokens": getattr(r.usage, "total_tokens", None)}
    return json.loads(r.choices[0].message.content), meta


def chat_text(system: str, user: str, temperature: float = 0.2) -> str:
    r = _c().chat.completions.create(
        model=config.LLM_MODEL, temperature=temperature,
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
    )
    return r.choices[0].message.content
