"""OpenAI-compatible chat client. `available()` is False when no key is set,
and every caller then uses its rule-based fallback."""
import json
import time

from . import config

_client = None


def available() -> bool:
    return config.LLM_API_KEY not in ("", "none")


def _c():
    global _client
    if _client is None:
        from openai import OpenAI
        _client = OpenAI(base_url=config.LLM_BASE_URL, api_key=config.LLM_API_KEY)
    return _client


def chat_json(system: str, user: str, temperature: float = 0.0) -> tuple[dict, dict]:
    """Returns (parsed_json, usage_meta)."""
    t0 = time.time()
    r = _c().chat.completions.create(
        model=config.LLM_MODEL, temperature=temperature,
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
