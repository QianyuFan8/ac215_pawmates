"""Aggregate the Record & Reconcile evaluation over every case, dev and test reported apart.

    python tools/evaluate_agent.py                      # all 13 cases
    python tools/evaluate_agent.py --split dev          # development cases only
    python tools/evaluate_agent.py --json out.json      # also write the per-case metrics

Wraps tools/evaluate_case.py; it owns the metric definitions and this owns only the totals. `split` comes
from each case's pet_profile.json, so a case cannot drift between the two groups silently.

Why the split is printed separately and never summed into one headline: case12 and case13 are the held-out
pair. Mixing them into a single number would let a fix aimed at a test case look like a general gain.
"""
import contextlib
import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import evaluate_case  # noqa: E402

KEYS = [("decision", "decisions"), ("extraction", "extraction"), ("assignees", "conflict assignees")]
TKEYS = ["event_type", "day", "version", "uncertain_fields", "evidence", "attribution"]


def pct(ok, n):
    return f"{ok}/{n}" + (f" ({ok / n:.0%})" if n else "")


def run(case_dir: Path) -> dict:
    with contextlib.redirect_stdout(io.StringIO()):          # the per-case report is noise here
        return evaluate_case.main(str(case_dir), as_json=False)


def totals(ms: list[dict]) -> dict:
    t = {k: {"ok": 0, "n": 0} for k, _ in KEYS}
    t["timeline"] = {"ok": 0, "n": 0}
    for k in TKEYS:
        t[k] = {"ok": 0, "n": 0}
    by_dec: dict[str, dict] = {}
    for m in ms:
        for k, _ in KEYS:
            t[k]["ok"] += m[k]["ok"]; t[k]["n"] += m[k]["n"]
        t["timeline"]["ok"] += m["timeline"]["ok"]; t["timeline"]["n"] += m["timeline"]["n"]
        for k in TKEYS:
            t[k]["ok"] += m["timeline"][k]["ok"]; t[k]["n"] += m["timeline"][k]["n"]
        for dec, d in m["by_decision"].items():
            agg = by_dec.setdefault(dec, {"gold": 0, "recalled": 0, "predicted": 0})
            for f in agg:
                agg[f] += d[f]
    t["by_decision"] = by_dec
    return t


def report(name: str, ms: list[dict]) -> None:
    t = totals(ms)
    print(f"\n=== {name}: {len(ms)} case(s) — {', '.join(m['case'] for m in ms)}")
    print(f"{'case':8} {'decisions':>12} {'extraction':>12} {'timeline':>12} {'assignees':>11}")
    for m in ms:
        print(f"{m['case']:8} {pct(m['decision']['ok'], m['decision']['n']):>12} "
              f"{pct(m['extraction']['ok'], m['extraction']['n']):>12} "
              f"{pct(m['timeline']['ok'], m['timeline']['n']):>12} "
              f"{(pct(m['assignees']['ok'], m['assignees']['n']) if m['assignees']['n'] else '-'):>11}")
    print(f"{'TOTAL':8} {pct(t['decision']['ok'], t['decision']['n']):>12} "
          f"{pct(t['extraction']['ok'], t['extraction']['n']):>12} "
          f"{pct(t['timeline']['ok'], t['timeline']['n']):>12} "
          f"{pct(t['assignees']['ok'], t['assignees']['n']):>11}")
    print("\n  per decision type (gold -> recalled | times predicted):")
    for dec in sorted(t["by_decision"]):
        d = t["by_decision"][dec]
        print(f"    {dec:11} {pct(d['recalled'], d['gold']):>12}  | predicted {d['predicted']}")
    print("\n  of the gold events the agent created:")
    for k in TKEYS:
        print(f"    {k:17} {pct(t[k]['ok'], t[k]['n'])}")


def main(argv) -> int:
    want = None
    if "--split" in argv:
        want = argv[argv.index("--split") + 1]
    cases = sorted((ROOT / "data/observations").glob("case*"))
    ms = []
    for c in cases:
        if not (c / "pet_profile.json").exists():
            continue
        m = run(c)
        if want and m["split"] != want:
            continue
        ms.append(m)
    for split in ("dev", "test"):
        group = [m for m in ms if m["split"] == split]
        if group:
            report(f"{split} cases", group)
    multi = [m for m in ms if m["caregivers"] > 1]
    if multi and not want:
        report("multi-caregiver cases (subset of the above)", multi)
    if "--json" in argv:
        out = Path(argv[argv.index("--json") + 1])
        out.write_text(json.dumps(ms, indent=2) + "\n")
        print(f"\nwrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
