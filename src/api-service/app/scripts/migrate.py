"""Apply database migrations. Nothing else: no demo data, no reports, no Cloud Storage writes.

Separate from `app.scripts.seed` on purpose. Seeding a case writes pets, notes and a visit report; a
production database needs the schema brought up to date and nothing touched. Keeping them apart means a
schema fix never has to risk demo data, and demo data never has to wait on a migration decision.

    python -m app.scripts.migrate --check     report what is applied and what is missing; exit 1 if behind
    python -m app.scripts.migrate             apply the missing migrations, then report

The application does NOT call this. It is run deliberately, as a Cloud Run job
(`src/deployment/deploy_cloudrun.sh migrate`) or locally against docker compose.
"""
import argparse
import json
import sys

from .. import schema
from ..db import pool


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true", help="report only; do not apply anything")
    args = ap.parse_args()

    with pool().connection() as conn:
        st = schema.status(conn)
        print(json.dumps({"fresh": st["fresh"], "applied": st["applied"],
                          "missing": st["missing"], "changed": st["changed"]}, indent=2))
        if st["changed"]:
            # the file on disk no longer matches what was applied: a migration was edited after release
            print(f"WARNING: already-applied files differ from this code: {', '.join(st['changed'])}", file=sys.stderr)
        if args.check:
            if st["missing"]:
                print(f"BEHIND: {len(st['missing'])} migration(s) not applied: {', '.join(st['missing'])}", file=sys.stderr)
                return 1
            print("up to date")
            return 0
        done = schema.apply_pending(conn)
        print(json.dumps({"applied_now": done}, indent=2))
        after = schema.status(conn)
        if after["missing"]:
            print(f"STILL BEHIND: {', '.join(after['missing'])}", file=sys.stderr)
            return 1
        print("up to date")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
