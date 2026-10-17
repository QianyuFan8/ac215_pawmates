"""Service-to-service auth on Cloud Run: private services (rag, chromadb) require a Google ID token
whose audience is the callee URL. Locally (http://...) no token is sent."""
import time

_cache: dict[str, tuple[str, float]] = {}


def id_token_headers(url: str) -> dict:
    if not url.startswith("https://"):
        return {}
    aud = url.rstrip("/")
    tok, exp = _cache.get(aud, ("", 0))
    if time.time() > exp:
        import google.auth.transport.requests
        import google.oauth2.id_token
        tok = google.oauth2.id_token.fetch_id_token(google.auth.transport.requests.Request(), aud)
        _cache[aud] = (tok, time.time() + 50 * 60)   # tokens live 60 min
    return {"Authorization": f"Bearer {tok}"}
