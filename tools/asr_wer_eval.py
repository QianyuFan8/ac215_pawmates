"""Speech-to-text accuracy on the observation cases: word error rate (WER) and key-term recall vs the gold
transcripts, per case and per TTS voice, plus latency.

Google Speech-to-Text v2 is the production engine (app/stt.py, the same code the Record tab and case-ingest use).
Standard library only for the scoring, so it runs inside the api image. On the team VM (STT_BACKEND=google in .env):

    docker compose run --rm --no-deps -v "$PWD":/repo --entrypoint python api \\
        /repo/tools/asr_wer_eval.py --all --out /repo/artifacts/asr

    --engines google whisper   also run the offline Whisper baseline (needs: pip install faster-whisper)
    --engines reference        no speech engine: returns the gold text (checks the tool itself; WER 0)

Scoring: both texts are lower-cased, punctuation is dropped and spoken numbers become digits
("nine point eight" -> 9.8, "twenty minutes" -> 20 minutes), so "9.8" vs "nine point eight" is not an error.
Key terms = the pet's name + drug, test and care words in the note (TERMS); recall = how many come out right.
"""
import argparse
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src/api-service"))
CASES = ROOT / "data/observations"

UNITS = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                    "fourteen fifteen sixteen seventeen eighteen nineteen".split())}
TENS = {w: 10 * i for i, w in enumerate("_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()) if w != "_"}
# words that matter more than the rest: drugs, tests, procedures, care terms used in the cases
TERMS = {"methimazole", "amlodipine", "solensia", "lactulose", "buprenorphine", "gabapentin", "mirtazapine",
         "subcutaneous", "fluids", "ultrasound", "urinalysis", "creatinine", "sdma", "pcv", "t4", "hydrolyzed",
         "iron", "kibble", "litter", "clumps", "hairball", "bile", "pupils", "blood", "pressure", "gums", "toothpaste",
         "renal", "pill", "gel", "drool", "straining", "fountain"}


def _number(words: list[str], i: int):
    """Parse a spoken number starting at words[i]; returns (text, next index) or (None, i)."""
    j, val, seen = i, 0, False
    while j < len(words):
        w = words[j]
        if w in TENS:
            val += TENS[w]; seen = True; j += 1
            if j < len(words) and words[j] in UNITS and UNITS[words[j]] < 10:
                val += UNITS[words[j]]; j += 1
        elif w in UNITS:
            val += UNITS[w]; seen = True; j += 1
        elif w == "hundred" and seen:
            val *= 100; j += 1
        elif w == "and" and seen and j + 1 < len(words) and (words[j + 1] in UNITS or words[j + 1] in TENS):
            j += 1
        else:
            break
    if not seen:
        return None, i
    text = str(val)
    if j + 1 < len(words) and words[j] == "point" and words[j + 1] in UNITS and UNITS[words[j + 1]] < 10:
        text += "." + str(UNITS[words[j + 1]]); j += 2
    return text, j


def norm(t: str) -> list[str]:
    t = t.lower().replace("%", " percent").replace("-", " ")
    t = re.sub(r"(\d),(\d)", r"\1\2", t)
    t = re.sub(r"\b([ap])\.?m\.?\b", r"\1m", t)
    words = re.sub(r"[^a-z0-9. ]+", " ", t).replace(". ", " ").strip(" .").split()
    out, i = [], 0
    while i < len(words):
        num, j = _number(words, i)
        if num is not None:
            out.append(num); i = j
        else:
            out.append(words[i].strip(".")); i += 1
    return [w for w in out if w]


def edits(ref: list[str], hyp: list[str]) -> int:
    """Word-level Levenshtein distance (substitutions + deletions + insertions)."""
    prev = list(range(len(hyp) + 1))
    for i, r in enumerate(ref, 1):
        cur = [i]
        for j, h in enumerate(hyp, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (r != h)))
        prev = cur
    return prev[-1]


def key_terms(ref: list[str], pet_name: str) -> list[str]:
    return [w for w in ref if w in TERMS or w == pet_name.lower()]


def engine(name: str):
    if name == "google":
        from app import config, stt
        if config.STT_BACKEND != "google":
            sys.exit("STT_BACKEND is not 'google': set it in .env on the VM (SETUP.md section 6)")
        return lambda wav, ref: stt.transcribe(wav.read_bytes())["text"]
    if name == "whisper":
        from faster_whisper import WhisperModel
        m = WhisperModel("base.en", device="cpu", compute_type="int8")
        return lambda wav, ref: " ".join(s.text.strip() for s in m.transcribe(str(wav), language="en", beam_size=5)[0])
    if name == "reference":
        return lambda wav, ref: ref
    sys.exit(f"unknown engine {name}")


def evaluate(cases: list[Path], engines: list[str]) -> dict:
    results = {}
    for name in engines:
        run, per_case = engine(name), []
        for case in cases:
            prof = json.loads((case / "pet_profile.json").read_text())
            pet = prof["pet"]["name"]
            voice = json.loads((case / "audio_manifest.jsonl").read_text().splitlines()[0])["voice"]
            msgs = [json.loads(line) for line in (case / "messages.jsonl").read_text().splitlines() if line.strip()]
            errs = words = hits = terms = 0
            lat, notes = [], []
            for m in msgs:
                t0 = time.time()
                hyp_text = run(case / m["audio_file"], m["transcript"])
                lat.append(time.time() - t0)
                ref, hyp = norm(m["transcript"]), norm(hyp_text)
                e = edits(ref, hyp)
                kt = key_terms(ref, pet)
                missed = [w for w in kt if w not in hyp]
                errs += e; words += len(ref); terms += len(kt); hits += len(kt) - len(missed)
                notes.append({"message_id": m["message_id"], "wer": round(e / max(1, len(ref)), 3), "missed_terms": missed,
                              "reference": m["transcript"], "hypothesis": hyp_text})
                print(f"[{name}] {case.name} {m['message_id']} WER {e / max(1, len(ref)):.2f}  {hyp_text[:90]}", flush=True)
            per_case.append({"case": case.name, "pet": pet, "condition": ", ".join(c["code"] for c in prof["pet"]["conditions"]),
                             "voice": voice, "notes": len(msgs), "words": words, "errors": errs, "term_hits": hits,
                             "wer": round(errs / max(1, words), 3),
                             "term_recall": round(hits / terms, 3) if terms else None, "terms": terms,
                             "mean_latency_s": round(sum(lat) / len(lat), 2), "messages": notes})
        tot_w = sum(c["words"] for c in per_case)
        tot_e = sum(c["errors"] for c in per_case)
        tot_t = sum(c["terms"] for c in per_case)
        tot_h = sum(c["term_hits"] for c in per_case)
        results[name] = {"cases": per_case, "overall": {"wer": round(tot_e / max(1, tot_w), 3),
                         "term_recall": round(tot_h / tot_t, 3) if tot_t else None, "words": tot_w,
                         "notes": sum(c["notes"] for c in per_case)}}
    return results


def markdown(results: dict) -> str:
    out = ["# Speech-to-text evaluation", "",
           "Gold transcripts vs engine output on the synthetic voice notes (Kokoro TTS, one voice per owner). "
           "Spoken numbers are normalized to digits before scoring. Term recall = pet name + drug/test/care words.", ""]
    for name, r in results.items():
        o = r["overall"]
        out += [f"## {name}: WER {o['wer']:.3f}, key-term recall {o['term_recall']}, {o['notes']} notes, {o['words']} words", "",
                "| case | pet | condition | voice | notes | WER | key-term recall | latency (s) | missed terms |",
                "|---|---|---|---|---|---|---|---|---|"]
        for c in r["cases"]:
            missed = sorted({t for m in c["messages"] for t in m["missed_terms"]})
            out.append(f"| {c['case']} | {c['pet']} | {c['condition']} | {c['voice']} | {c['notes']} | {c['wer']:.3f} | "
                       f"{c['term_recall']} | {c['mean_latency_s']} | {', '.join(missed) or '-'} |")
        worst = sorted((m for c in r["cases"] for m in c["messages"]), key=lambda m: -m["wer"])[:5]
        out += ["", "Worst notes:", ""] + [f"- {m['message_id']} (WER {m['wer']}): heard \"{m['hypothesis']}\" "
                                          f"for \"{m['reference']}\"" for m in worst] + [""]
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cases", nargs="*", help="case folders (default with --all: every case with audio)")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--engines", nargs="+", default=["google"])
    ap.add_argument("--out", help="folder for asr_eval.json + asr_eval.md")
    args = ap.parse_args()
    cases = sorted(p for p in CASES.iterdir() if (p / "audio_manifest.jsonl").exists()) if args.all else [Path(c) for c in args.cases]
    if not cases:
        sys.exit(__doc__)
    results = evaluate(cases, args.engines)
    md = markdown(results)
    print("\n" + md)
    if args.out:
        out = Path(args.out); out.mkdir(parents=True, exist_ok=True)
        (out / "asr_eval.json").write_text(json.dumps(results, indent=1))
        (out / "asr_eval.md").write_text(md)
        print(f"wrote {out / 'asr_eval.md'}")


if __name__ == "__main__":
    main()
