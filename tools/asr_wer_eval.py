"""Compare speech-to-text engines on a case's voice notes (WER vs gold transcripts + latency).

Google Speech-to-Text v2 is the production engine; Whisper is an offline baseline only (not deployed).

    pip install jiwer google-cloud-speech faster-whisper
    gcloud auth application-default login
    GOOGLE_CLOUD_PROJECT=<id> python tools/asr_wer_eval.py data/observations/fckd_case01 --engines google whisper
"""
import argparse
import json
import re
import sys
import time
from pathlib import Path

import jiwer

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src/api-service"))

NUM = {"one hundred": "100", "nine point one": "9.1", "nine point six": "9.6"}


def norm(t: str) -> str:
    t = t.lower()
    for k, v in NUM.items():
        t = t.replace(k, v)
    t = re.sub(r"[^a-z0-9.' ]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def google_engine():
    from app import stt
    return lambda wav: stt.transcribe(wav.read_bytes())["text"]


def whisper_engine(size="base.en"):
    from faster_whisper import WhisperModel
    m = WhisperModel(size, device="cpu", compute_type="int8")
    return lambda wav: " ".join(s.text.strip() for s in m.transcribe(str(wav), language="en", beam_size=5)[0])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("case_dir")
    ap.add_argument("--engines", nargs="+", default=["google"])
    args = ap.parse_args()
    case = Path(args.case_dir)
    msgs = [json.loads(l) for l in open(case / "messages.jsonl")]
    engines = {"google": google_engine, "whisper": whisper_engine}
    rows = []
    for name in args.engines:
        run = engines[name]()
        refs, hyps, lat = [], [], []
        for m in msgs:
            t0 = time.time()
            hyp = run(case / m["audio_file"])
            lat.append(time.time() - t0)
            refs.append(norm(m["transcript"])); hyps.append(norm(hyp))
            print(f"[{name}] {m['message_id']}: {hyp}")
        rows.append((name, jiwer.wer(refs, hyps), sum(lat) / len(lat)))
    print("\nengine   WER     mean latency (s)")
    for n, w, l in rows:
        print(f"{n:8} {w:6.3f}  {l:6.2f}")


if __name__ == "__main__":
    main()
