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


class _FakeOpenAI:
    """Records the requests; answers with `content`."""
    made = []

    def __init__(self, base_url, api_key):
        self.base_url, self.api_key, self.calls = base_url, api_key, []
        _FakeOpenAI.made.append(self)
        self.chat = self
        self.completions = self

    def create(self, **kw):
        self.calls.append(kw)
        content = '{"ok": true}' if kw.get("response_format") else "plain answer"
        return type("R", (), {"usage": type("U", (), {"total_tokens": 42})(),
                              "choices": [type("C", (), {"message": type("M", (), {"content": content})()})()]})()


def _fake_openai(monkeypatch):
    import openai
    _FakeOpenAI.made = []
    monkeypatch.setattr(openai, "OpenAI", _FakeOpenAI)
    monkeypatch.setattr(llm, "_client", None)
    monkeypatch.setattr(llm, "_client_key", None)


def test_chat_json_parses_the_reply_and_reports_usage(monkeypatch):
    _fake_openai(monkeypatch)
    monkeypatch.setattr(config, "LLM_API_KEY", "sk-test")
    monkeypatch.setattr(config, "LLM_MODEL", "gemini-test")
    data, meta = llm.chat_json("system", "user")
    assert data == {"ok": True} and meta["model"] == "gemini-test" and meta["tokens"] == 42
    call = _FakeOpenAI.made[0].calls[0]
    assert call["response_format"] == {"type": "json_object"} and call["temperature"] == 0.0
    assert [m["role"] for m in call["messages"]] == ["system", "user"]


def test_chat_text_reuses_the_client_until_the_key_changes(monkeypatch):
    _fake_openai(monkeypatch)
    monkeypatch.setattr(config, "LLM_API_KEY", "sk-one")
    assert llm.chat_text("s", "u") == "plain answer"
    llm.chat_text("s", "u")
    assert len(_FakeOpenAI.made) == 1                       # same key: same client
    monkeypatch.setattr(config, "LLM_API_KEY", "sk-two")    # e.g. a refreshed ADC token
    llm.chat_text("s", "u")
    assert [c.api_key for c in _FakeOpenAI.made] == ["sk-one", "sk-two"]


def test_adc_token_is_only_refreshed_when_expired(monkeypatch):
    class Creds:
        valid, token, refreshed = True, "ya29.still-valid", 0

        def refresh(self, request):
            Creds.refreshed += 1
    monkeypatch.setattr(config, "LLM_API_KEY", "adc")
    monkeypatch.setattr(llm, "_creds", Creds())
    assert llm._api_key() == "ya29.still-valid" and Creds.refreshed == 0
