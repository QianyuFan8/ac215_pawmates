"""Speech-to-Text (app/stt.py) with a fake Google client: request config, result packing, long-audio fallback.

The real request types from google-cloud-speech are used, so a wrong field name fails here, not in production.
"""
from types import SimpleNamespace as NS

import pytest
from google.api_core.exceptions import InvalidArgument

from app import config, stt


def _result(text, conf, words):
    return NS(alternatives=[NS(transcript=f" {text} ", confidence=conf,
                               words=[NS(word=w, confidence=c) for w, c in words])])


class FakeSpeech:
    def __init__(self, recognize=None, batch=None):
        self._recognize, self._batch, self.requests = recognize, batch, []

    def recognize(self, request):
        self.requests.append(("recognize", request))
        if isinstance(self._recognize, Exception):
            raise self._recognize
        return NS(results=self._recognize)

    def batch_recognize(self, request):
        self.requests.append(("batch", request))
        return NS(result=lambda timeout: self._batch)


@pytest.fixture
def google_stt(monkeypatch):
    monkeypatch.setattr(config, "STT_BACKEND", "google")
    monkeypatch.setattr(config, "STT_MODEL", "long")
    monkeypatch.setattr(config, "GCP_PROJECT", "proj")
    monkeypatch.setattr(config, "STT_LOCATION", "global")

    def use(fake):
        monkeypatch.setattr(stt, "_client", fake)
        return fake
    return use


def test_disabled_backend_says_to_type_instead(monkeypatch):
    monkeypatch.setattr(config, "STT_BACKEND", "none")
    with pytest.raises(RuntimeError, match="send text notes"):
        stt.transcribe(b"audio")


def test_short_note_is_recognized_inline_and_packed(google_stt):
    fake = google_stt(FakeSpeech(recognize=[
        _result("Mimi vomited", 0.9, [("Mimi", 0.95), ("vomited", 0.5)]),
        NS(alternatives=[]),                                   # an empty result is skipped
        _result("twice", 0.7, [("twice", 0.0)]),               # 0 = no confidence given, not "low"
    ]))
    out = stt.transcribe(b"audio", phrases=["Mimi"])
    assert out["text"] == "Mimi vomited twice"
    assert out["confidence"] == 0.8 and out["model"] == "google-stt-v2:long"
    assert out["low_confidence_words"] == ["vomited"]         # surfaced to the agent
    kind, req = fake.requests[0]
    assert kind == "recognize" and req.recognizer == "projects/proj/locations/global/recognizers/_"
    assert req.content == b"audio" and list(req.config.language_codes) == [config.STT_LANGUAGE]
    assert [p.value for p in req.config.adaptation.phrase_sets[0].inline_phrase_set.phrases] == ["Mimi"]


def test_chirp_models_get_no_phrase_hints(google_stt, monkeypatch):
    monkeypatch.setattr(config, "STT_MODEL", "chirp_2")
    fake = google_stt(FakeSpeech(recognize=[]))
    out = stt.transcribe(b"audio", phrases=["Mimi"])
    assert out["text"] == "" and out["confidence"] is None
    assert not fake.requests[0][1].config.adaptation.phrase_sets


def test_long_audio_falls_back_to_batch_from_cloud_storage(google_stt):
    uri = "gs://bkt/audio/m1.webm"
    batch = NS(results={uri: NS(transcript=NS(results=[_result("long note", 0.8, [("long", 0.9)])]))})
    fake = google_stt(FakeSpeech(recognize=InvalidArgument("Audio duration exceeds 60 seconds"), batch=batch))
    out = stt.transcribe(b"audio", gcs_uri=uri)
    assert out["text"] == "long note"
    assert [k for k, _ in fake.requests] == ["recognize", "batch"]
    assert fake.requests[1][1].files[0].uri == uri


@pytest.mark.parametrize("gcs_uri,message", [(None, "duration too long"), ("gs://b/a.wav", "bad encoding")])
def test_other_recognize_errors_are_raised(google_stt, gcs_uri, message):
    google_stt(FakeSpeech(recognize=InvalidArgument(message)))
    with pytest.raises(InvalidArgument):
        stt.transcribe(b"audio", gcs_uri=gcs_uri)


def test_regional_models_use_the_regional_endpoint(monkeypatch):
    import google.cloud.speech_v2 as speech
    made = []
    monkeypatch.setattr(speech, "SpeechClient", lambda client_options=None: made.append(client_options) or "client")
    monkeypatch.setattr(stt, "_client", None)
    monkeypatch.setattr(config, "STT_LOCATION", "us-central1")
    assert stt._speech() == "client" and stt._speech() == "client"     # built once
    assert len(made) == 1 and made[0].api_endpoint == "us-central1-speech.googleapis.com"
    monkeypatch.setattr(stt, "_client", None)
    monkeypatch.setattr(config, "STT_LOCATION", "global")
    stt._speech()
    assert made[-1] is None                                    # global: the default endpoint
