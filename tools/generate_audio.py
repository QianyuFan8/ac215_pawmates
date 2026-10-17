"""Generate the voice notes for an observation case with an offline TTS (Kokoro-82M, ONNX).

    pip install kokoro-onnx soundfile numpy
    # model files (Apache-2.0), ~120 MB:
    curl -LO https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.int8.onnx
    curl -LO https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin
    python tools/generate_audio.py data/observations/fckd_case01 --model-dir .

Writes 16 kHz mono 16-bit WAV (what Whisper expects) and audio_manifest.jsonl.
"""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np
import soundfile as sf
from kokoro_onnx import Kokoro

TARGET_SR = 16000


def resample(x: np.ndarray, sr: int, target: int) -> np.ndarray:
    if sr == target:
        return x
    n = int(round(len(x) * target / sr))
    return np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("case_dir")
    ap.add_argument("--model-dir", default=".")
    ap.add_argument("--voice", default="af_heart", help="single user -> one voice")
    ap.add_argument("--speed", type=float, default=0.95)
    ap.add_argument("--noise-db", type=float, default=-45.0, help="room-noise floor added to each clip; set 0 to disable")
    args = ap.parse_args()

    case = Path(args.case_dir)
    md = Path(args.model_dir)
    tts = Kokoro(str(md / "kokoro-v1.0.int8.onnx"), str(md / "voices-v1.0.bin"))
    rng = np.random.default_rng(7)
    manifest = []
    for line in open(case / "messages.jsonl"):
        m = json.loads(line)
        if m.get("modality") != "audio":
            continue
        samples, sr = tts.create(m["transcript"], voice=args.voice, speed=args.speed, lang="en-us")
        x = resample(np.asarray(samples, dtype=np.float32), sr, TARGET_SR)
        pad = np.zeros(int(0.35 * TARGET_SR), dtype=np.float32)  # breath before / after
        x = np.concatenate([pad, x, pad])
        if args.noise_db:
            x = x + rng.normal(0, 10 ** (args.noise_db / 20), len(x)).astype(np.float32)
        x = np.clip(x / max(1e-6, np.abs(x).max()) * 0.89, -1, 1)
        out = case / m["audio_file"]
        out.parent.mkdir(parents=True, exist_ok=True)
        sf.write(out, x, TARGET_SR, subtype="PCM_16")
        manifest.append({
            "message_id": m["message_id"], "audio_file": m["audio_file"], "sample_rate": TARGET_SR, "channels": 1,
            "duration_s": round(len(x) / TARGET_SR, 2), "sha256": hashlib.sha256(out.read_bytes()).hexdigest(),
            "tts_engine": "kokoro-v1.0-int8", "voice": args.voice, "speed": args.speed, "noise_db": args.noise_db,
        })
        print(m["message_id"], manifest[-1]["duration_s"], "s")
    with open(case / "audio_manifest.jsonl", "w") as f:
        for r in manifest:
            f.write(json.dumps(r) + "\n")


if __name__ == "__main__":
    main()
