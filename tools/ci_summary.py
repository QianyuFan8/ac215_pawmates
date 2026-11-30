"""Test results and coverage as a Markdown table, for the GitHub Actions run page (CI: every job's last step).

    python tools/ci_summary.py --title "Unit tests" --junit reports/*.xml --coverage src/api-service/coverage.xml

Reads JUnit XML (pytest --junitxml, Playwright's junit reporter) and Cobertura XML (pytest-cov --cov-report=xml).
Prints the table and, on GitHub Actions, appends it to $GITHUB_STEP_SUMMARY. Missing files are listed as missing,
not skipped silently: a job that crashed before writing its report should show up as such.
Exit code is always 0; the test steps themselves fail the job."""
import argparse
import os
import sys
import xml.etree.ElementTree as ET
from pathlib import Path


def junit_counts(path: Path) -> dict:
    root = ET.parse(path).getroot()
    suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
    n = {"tests": 0, "failures": 0, "errors": 0, "skipped": 0, "time": 0.0}
    for s in suites:
        for k in ("tests", "failures", "errors", "skipped"):
            n[k] += int(s.get(k, 0) or 0)
        n["time"] += float(s.get("time", 0) or 0)
    n["passed"] = n["tests"] - n["failures"] - n["errors"] - n["skipped"]
    return n


def coverage_percent(path: Path) -> float:
    return round(float(ET.parse(path).getroot().get("line-rate", 0)) * 100, 1)


def label(path: Path) -> str:
    """reports/api-service.xml -> api-service; src/rag-service/coverage.xml -> rag-service."""
    return path.parent.name if path.stem == "coverage" else path.stem


def render(title: str, junit: list[Path], coverage: list[Path], gate: float) -> str:
    out = [f"### {title}", ""]
    if junit:
        out += ["| Suite | Passed | Failed | Skipped | Time |", "|---|---:|---:|---:|---:|"]
        tot = {"passed": 0, "failed": 0, "skipped": 0, "time": 0.0}
        for p in junit:
            if not p.exists():
                out.append(f"| {label(p)} | report missing | | | |")
                continue
            n = junit_counts(p)
            failed = n["failures"] + n["errors"]
            mark = "❌ " if failed else "✅ "
            out.append(f"| {mark}{label(p)} | {n['passed']} | {failed} | {n['skipped']} | {n['time']:.1f}s |")
            tot["passed"] += n["passed"]; tot["failed"] += failed
            tot["skipped"] += n["skipped"]; tot["time"] += n["time"]
        if len(junit) > 1:
            out.append(f"| **Total** | **{tot['passed']}** | **{tot['failed']}** | **{tot['skipped']}** | {tot['time']:.1f}s |")
        out.append("")
    if coverage:
        out += [f"| Coverage (gate {gate:g}%) | Lines |", "|---|---:|"]
        for p in coverage:
            if not p.exists():
                out.append(f"| {label(p)} | report missing |")
                continue
            pct = coverage_percent(p)
            out.append(f"| {'✅' if pct >= gate else '❌'} {label(p)} | {pct}% |")
        out.append("")
    return "\n".join(out) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--title", default="Test results")
    ap.add_argument("--junit", nargs="*", default=[], type=Path)
    ap.add_argument("--coverage", nargs="*", default=[], type=Path)
    ap.add_argument("--gate", type=float, default=50.0)
    a = ap.parse_args(argv)
    md = render(a.title, a.junit, a.coverage, a.gate)
    print(md)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
            f.write(md)
    return 0


if __name__ == "__main__":
    sys.exit(main())
