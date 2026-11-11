"""Disease config packs: which observation types a pet can have, and how to show them.

One JSON file per condition in this folder, plus common.json for the types every pet has. A pet's
types = common + the packs whose `code` matches one of its conditions (pets.conditions[].code), so a
cat with hypertension and CKD gets both packs. Adding a disease = adding a JSON file; the extractor's
prompt and keyword fallback, the report's labels and the summary counts all read from here.

Pure standard library on purpose: tools/evaluate_case.py imports the agent with plain `python` in CI.
"""
import json
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent


@lru_cache(maxsize=1)
def packs() -> dict[str, dict]:
    """code -> pack (common.json is keyed COMMON)."""
    out = {}
    for p in sorted(HERE.glob("*.json")):
        pack = json.loads(p.read_text())
        out[pack["code"]] = {**pack, "file": p.name}
    return out


def codes_of(conditions) -> list[str]:
    """Condition codes from a pet's `conditions` (list of dicts with `code`, or plain codes)."""
    out = []
    for c in conditions or []:
        code = c.get("code") if isinstance(c, dict) else c
        if code and code not in out:
            out.append(code)
    return out


def event_types(conditions=None) -> list[dict]:
    """The pet's observation types, common first, ordered by `priority` (the keyword fallback's order).
    No conditions -> common only. A pack listed twice, or an unknown code, is ignored."""
    by_code = packs()
    types: dict[str, dict] = {t["type"]: t for t in by_code["COMMON"]["event_types"]}
    for code in codes_of(conditions):
        for t in by_code.get(code, {}).get("event_types", []):
            types.setdefault(t["type"], t)
    return sorted(types.values(), key=lambda t: t["priority"])


@lru_cache(maxsize=1)
def _all_types() -> dict[str, dict]:
    out = {}
    for pack in packs().values():
        for t in pack["event_types"]:
            out.setdefault(t["type"], t)
    return out


def label(event_type: str, n: int) -> str:
    """'2 vomiting episodes', '1 sub-Q fluid session'; a type no pack knows: '1 seizure note'."""
    t = _all_types().get(event_type)
    singular, plural = t["label"] if t else (f"{event_type.replace('_', ' ')} note", f"{event_type.replace('_', ' ')} notes")
    return f"{n} {singular if n == 1 else plural}"


def section(event_type: str) -> str:
    """Heading for the report's list of observations, e.g. 'Sub-Q fluids'."""
    t = _all_types().get(event_type)
    return t["section"] if t else event_type.replace("_", " ").capitalize()


def prompt_types(conditions=None) -> str:
    """The type list + attribute keys for the extraction prompt, built from the pet's packs."""
    lines = []
    for t in event_types(conditions):
        attrs = ", ".join(f"{k} ({v})" for k, v in t["attributes"].items())
        lines.append(f"- {t['type']}: {attrs}")
    return "\n".join(lines)


def group_tags(conditions) -> set[str]:
    """Support-group tags for a pet's conditions (each pack's `group_tags`); any condition adds `caregiver`."""
    by_code = packs()
    out = {"caregiver"} if codes_of(conditions) else set()
    for code in codes_of(conditions):
        out |= set(by_code.get(code, {}).get("group_tags", []))
    return out
