"""Speech-to-text via Google Cloud Speech-to-Text v2.

Short notes (< ~60 s, the normal case) -> synchronous Recognize with inline bytes.
Longer recordings -> BatchRecognize reading the raw file already stored in Cloud Storage.
Auto-decoding handles WAV from the dataset and WEBM/OGG-Opus from the browser recorder.
"""
import time

from . import config

_client = None


def _speech():
    global _client
    if _client is None:
        from google.api_core.client_options import ClientOptions
        from google.cloud.speech_v2 import SpeechClient
        opts = None if config.STT_LOCATION == "global" else ClientOptions(
            api_endpoint=f"{config.STT_LOCATION}-speech.googleapis.com")
        _client = SpeechClient(client_options=opts)
    return _client


def _recognizer() -> str:
    return f"projects/{config.GCP_PROJECT}/locations/{config.STT_LOCATION}/recognizers/_"


def _config(phrases: list[str] | None = None):
    from google.cloud.speech_v2.types import cloud_speech as cs
    cfg = cs.RecognitionConfig(
        auto_decoding_config=cs.AutoDetectDecodingConfig(),
        language_codes=[config.STT_LANGUAGE],
        model=config.STT_MODEL,
        features=cs.RecognitionFeatures(enable_automatic_punctuation=True, enable_word_confidence=True),
    )
    phrases = phrases if phrases is not None else config.STT_PHRASES
    if phrases and not config.STT_MODEL.startswith("chirp"):
        # inline phrase hints for vet / care vocabulary and the caller's pet names (model adaptation)
        cfg.adaptation = cs.SpeechAdaptation(phrase_sets=[cs.SpeechAdaptation.AdaptationPhraseSet(
            inline_phrase_set=cs.PhraseSet(phrases=[{"value": p, "boost": 10} for p in phrases]))])
    return cfg


def _pack(results, t0) -> dict:
    texts, confs, words = [], [], []
    for r in results:
        if not r.alternatives:
            continue
        a = r.alternatives[0]
        texts.append(a.transcript.strip())
        confs.append(a.confidence)
        words += [{"word": w.word, "confidence": round(w.confidence, 3)} for w in a.words]
    low = [w["word"] for w in words if w["confidence"] and w["confidence"] < 0.6]
    return {
        "text": " ".join(texts).strip(),
        "model": f"google-stt-v2:{config.STT_MODEL}",
        "confidence": round(sum(confs) / len(confs), 3) if confs else None,
        "low_confidence_words": low,      # surfaced to the agent -> may trigger a clarification
        "latency_ms": int((time.time() - t0) * 1000),
    }


def transcribe(data: bytes, gcs_uri: str | None = None, phrases: list[str] | None = None) -> dict:
    if config.STT_BACKEND == "none":
        raise RuntimeError("STT disabled (STT_BACKEND=none); send text notes instead")
    from google.api_core.exceptions import InvalidArgument
    from google.cloud.speech_v2.types import cloud_speech as cs
    t0 = time.time()
    try:
        resp = _speech().recognize(request=cs.RecognizeRequest(recognizer=_recognizer(), config=_config(phrases), content=data))
        return _pack(resp.results, t0)
    except InvalidArgument as e:
        if not gcs_uri or "duration" not in str(e).lower():
            raise
    # long audio: batch from Cloud Storage, results returned inline
    op = _speech().batch_recognize(request=cs.BatchRecognizeRequest(
        recognizer=_recognizer(), config=_config(phrases),
        files=[cs.BatchRecognizeFileMetadata(uri=gcs_uri)],
        recognition_output_config=cs.RecognitionOutputConfig(inline_response_config=cs.InlineOutputConfig()),
    ))
    res = op.result(timeout=600)
    return _pack(res.results[gcs_uri].transcript.results, t0)
