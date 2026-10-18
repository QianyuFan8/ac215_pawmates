"""LLM client key handling: static key, or LLM_API_KEY=adc -> Google access token (no key)."""
from app import config, llm


def test_adc_mode_uses_google_token(monkeypatch):
    class Creds:
        valid, token = False, "ya29.test-token"

        def refresh(self, request):
            self.valid = True
    import google.auth
    monkeypatch.setattr(config, "LLM_API_KEY", "adc")
    monkeypatch.setattr(llm, "_creds", None)
    monkeypatch.setattr(google.auth, "default", lambda scopes: (Creds(), "ac215-project"))
    assert llm.available() and llm._api_key() == "ya29.test-token"


def test_no_key_means_rule_based(monkeypatch):
    monkeypatch.setattr(config, "LLM_API_KEY", "")
    assert not llm.available()
