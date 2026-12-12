"""Generate the photos for an observation case with a Gemini image model on Vertex AI (proposal: "selected scenarios include
linked images", each with a capture time and the event it belongs to).

    gcloud auth application-default login        # once; uses the project's Vertex AI
    GCP_PROJECT=ac215-project-509923 uv run --with google-genai --with pillow python tools/generate_photos.py data/observations/case01
    GCP_PROJECT=ac215-project-509923 uv run --with google-genai --with pillow python tools/generate_photos.py data/observations/case* --only ph03 --force

Imagen is no longer offered on the project's Vertex AI (Dec 2026); its successor is Gemini image generation.

Input  photos_spec.jsonl (hand-written, reviewed): one row per photo
         {photo_id, message_id (null = the pet's profile photo), prompt, shows_pet, aspect, captured_offset_min, note}
       pet_profile.json pet.appearance: added to every prompt that shows the pet, so it looks the same in each photo;
         the case's profile photo (message_id null, generated first) is also passed as a reference image
Output photos/<photo_id>.jpg: 1024 px JPEG whose EXIF DateTimeOriginal is the note's time + captured_offset_min
         (negative = taken before the note was sent), so seeding exercises captured_at vs uploaded_at
       photos_manifest.jsonl: sha256, model, final prompt, size, ai_generated: true

Existing photos are kept unless --force: a rerun only generates what is missing. Every image is AI-generated and
must be looked at before it is committed; regenerate a bad one with --only <photo_id> --force.
"""
import argparse
import hashlib
import io
import json
import os
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from PIL import Image

STYLE = ("Candid smartphone photo taken at home by a pet owner, natural indoor light, realistic, slightly imperfect "
         "framing. No human faces, no text, no logos, no watermark.")
MODEL = "gemini-3.1-flash-image"
EDGE = 1024
EXIF_IFD, DATETIME_ORIGINAL = 0x8769, 0x9003


def load_jsonl(p: Path) -> list[dict]:
    return [json.loads(line) for line in p.read_text().splitlines() if line.strip()] if p.exists() else []


def full_prompt(row: dict, pet: dict) -> str:
    who = ""
    if row.get("shows_pet", True):
        who = f" The cat is {pet['name']}: {pet.get('appearance') or pet.get('breed') or 'a cat'}."
    return f"{row['prompt'].strip()}{who} {STYLE}"


def taken_at(row: dict, messages: dict, pet_profile: dict) -> datetime | None:
    """The note's submitted_at + offset; a profile photo is dated one week before the case's first note."""
    if row.get("message_id"):
        base = datetime.fromisoformat(messages[row["message_id"]]["submitted_at"])
    elif messages:
        base = min(datetime.fromisoformat(m["submitted_at"]) for m in messages.values()) - timedelta(days=7)
    else:
        return None
    return base + timedelta(minutes=row.get("captured_offset_min", 0))


def to_jpeg(png_or_jpeg: bytes, when: datetime | None) -> bytes:
    img = Image.open(io.BytesIO(png_or_jpeg)).convert("RGB")
    img.thumbnail((EDGE, EDGE))
    exif = Image.Exif()
    if when:
        exif.get_ifd(EXIF_IFD)[DATETIME_ORIGINAL] = when.strftime("%Y:%m:%d %H:%M:%S")   # camera wall-clock time
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=88, exif=exif)
    return buf.getvalue()


def generate(client, model: str, prompt: str, aspect: str, reference: bytes | None = None) -> bytes | None:
    """One image from a Gemini image model. `reference` (the pet's profile photo) keeps the same cat across photos."""
    from google.genai import errors, types
    contents: list = [prompt]
    if reference:
        contents = [types.Part.from_bytes(data=reference, mime_type="image/jpeg"),
                    f"The cat in this reference photo is the pet. Same cat, new photo: {prompt}"]
    for attempt in range(4):
        try:
            r = client.models.generate_content(model=model, contents=contents, config=types.GenerateContentConfig(
                response_modalities=["IMAGE"], image_config=types.ImageConfig(aspect_ratio=aspect)))
            for cand in r.candidates or []:
                for part in (cand.content.parts if cand.content else None) or []:
                    if part.inline_data and part.inline_data.data:
                        return part.inline_data.data
            reason = r.candidates[0].finish_reason if r.candidates else getattr(r.prompt_feedback, "block_reason", None)
            print(f"    no image returned ({reason})", file=sys.stderr)
            return None
        except (errors.ClientError, errors.ServerError) as e:
            # only quota (429) and server errors are worth waiting for; a 400/403/404 will not change on retry
            if isinstance(e, errors.ClientError) and e.code != 429:
                print(f"    {e.code}: {str(e)[:200]}", file=sys.stderr)
                return None
            wait = 10 * 2 ** attempt
            print(f"    {e.code}: {str(e)[:160]} - retrying in {wait}s", file=sys.stderr)
            time.sleep(wait)
    return None


def run_case(case: Path, client, model: str, only: set[str], force: bool, dry: bool) -> tuple[int, int]:
    spec = load_jsonl(case / "photos_spec.jsonl")
    if not spec:
        return 0, 0
    pet = json.loads((case / "pet_profile.json").read_text())["pet"]
    messages = {m["message_id"]: m for m in load_jsonl(case / "messages.jsonl")}
    out_dir = case / "photos"
    out_dir.mkdir(exist_ok=True)
    manifest = {r["photo_id"]: r for r in load_jsonl(case / "photos_manifest.jsonl")}
    made = failed = 0
    # the profile photo first: every later photo that shows the pet uses it as the reference
    spec = sorted(spec, key=lambda r: r.get("message_id") is not None)
    profile = next((out_dir / f"{r['photo_id']}.jpg" for r in spec if not r.get("message_id")), None)
    for row in spec:
        pid = row["photo_id"]
        if only and pid not in only:
            continue
        path = out_dir / f"{pid}.jpg"
        if path.exists() and not force:
            continue
        prompt = full_prompt(row, pet)
        aspect = row.get("aspect") or ("1:1" if not row.get("message_id") else "4:3")
        print(f"  {case.name}/{pid} ({row.get('message_id') or 'profile'}): {row['prompt'][:70]}")
        if dry:
            continue
        ref = None
        if row.get("message_id") and row.get("shows_pet", True) and profile and profile.exists():
            ref = profile.read_bytes()
        raw = generate(client, model, prompt, aspect, ref)
        if raw is None:
            failed += 1
            continue
        when = taken_at(row, messages, pet)
        data = to_jpeg(raw, when)
        path.write_bytes(data)
        w, h = Image.open(io.BytesIO(data)).size
        manifest[pid] = {"photo_id": pid, "message_id": row.get("message_id"), "file": f"photos/{pid}.jpg",
                         "captured_at": when.isoformat() if when else None, "width": w, "height": h,
                         "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data), "model": model,
                         "prompt": prompt, "aspect": aspect, "reference": bool(ref), "ai_generated": True,
                         "generated_at": datetime.now().astimezone().isoformat(timespec="seconds")}
        made += 1
    order = [r["photo_id"] for r in spec]
    rows = sorted(manifest.values(), key=lambda r: order.index(r["photo_id"]) if r["photo_id"] in order else 1e9)
    if not dry:
        (case / "photos_manifest.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    return made, failed


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("case_dirs", nargs="+")
    ap.add_argument("--model", default=os.getenv("IMAGEN_MODEL", MODEL))
    ap.add_argument("--project", default=os.getenv("GCP_PROJECT") or os.getenv("GOOGLE_CLOUD_PROJECT"))
    ap.add_argument("--location", default=os.getenv("GCP_REGION", "global"))
    ap.add_argument("--only", default="", help="comma-separated photo ids")
    ap.add_argument("--force", action="store_true", help="regenerate photos that already exist")
    ap.add_argument("--dry-run", action="store_true", help="list what would be generated, call nothing")
    args = ap.parse_args()
    client = None
    if not args.dry_run:
        if not args.project:
            sys.exit("set GCP_PROJECT (or --project): Imagen runs on the project's Vertex AI")
        from google import genai
        client = genai.Client(vertexai=True, project=args.project, location=args.location)
    only = {x.strip() for x in args.only.split(",") if x.strip()}
    total = bad = 0
    for d in args.case_dirs:
        made, failed = run_case(Path(d), client, args.model, only, args.force, args.dry_run)
        total, bad = total + made, bad + failed
    print(f"generated {total} photo(s), {bad} failed or filtered")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
