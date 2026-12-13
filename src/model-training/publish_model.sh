#!/usr/bin/env bash
# Store a scope-classifier version in the models bucket and make it the approved one (Milestone 5).
# CI runs this on main after gate.py approved a retrained model; a project owner runs `seed` once.
#
#     bash src/model-training/publish_model.sh publish DIR     DIR holds scope_model.json, results.json, gate.json
#     bash src/model-training/publish_model.sh seed            the committed model (trained/) as the first version
#     bash src/model-training/publish_model.sh current         print approved.json
#     bash src/model-training/publish_model.sh fetch OUT       download the approved scope_model.json to OUT
#
# Layout, in gs://<project>-models (versioned, private; README "Automatic retraining"):
#     models/scope/<version>/scope_model.json results.json gate.json    never overwritten
#     models/scope/approved.json   {version, uri, sha256, commit, approved_at, metrics}, the pointer the
#                                  deployment reads; written LAST, so a half-uploaded version is never approved
# <version> = <UTC date>-<commit>, e.g. 20261213-000fc54. The deployment pins rag to uri + sha256, so a version
# is immutable in practice: rag refuses a file whose checksum differs.
set -Eeuo pipefail

PROJECT_ID="${PROJECT_ID:-ac215-project-509923}"
BUCKET="gs://${PROJECT_ID}-models"
PREFIX="$BUCKET/models/scope"
G="gcloud --project=$PROJECT_ID --quiet"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
say() { printf '\n== %s\n' "$*"; }
trap 'say "FAILED at line $LINENO: $BASH_COMMAND"' ERR

publish() {   # $1 = dir, $2 = version
  local dir="$1" version="$2" commit="${GITHUB_SHA:-$(git -C "$HERE" rev-parse HEAD)}"
  [ -f "$dir/scope_model.json" ] || { echo "no $dir/scope_model.json" >&2; return 1; }
  if $G storage ls "$PREFIX/$version/scope_model.json" >/dev/null 2>&1; then
    echo "version $version already exists; versions are never overwritten" >&2; return 1
  fi
  say "upload $PREFIX/$version/"
  local f
  for f in scope_model.json results.json gate.json; do
    [ -f "$dir/$f" ] && $G storage cp "$dir/$f" "$PREFIX/$version/$f"
  done
  say "approve $version"
  python3 - "$dir" "$version" "$PREFIX/$version/scope_model.json" "$commit" > "$dir/approved.json" <<'PY'
import datetime, hashlib, json, pathlib, sys
d, version, uri, commit = pathlib.Path(sys.argv[1]), *sys.argv[2:]
gate = json.loads((d / "gate.json").read_text()) if (d / "gate.json").exists() else None
print(json.dumps({
    "version": version, "uri": uri, "sha256": hashlib.sha256((d / "scope_model.json").read_bytes()).hexdigest(),
    "commit": commit, "approved_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
    "approved_by": "gate.py" if gate else "seed (Milestone 3 model, evaluated in src/model-training/RESULTS.md)",
    "metrics": gate["new_model"] if gate else None}, indent=2))
PY
  $G storage cp "$dir/approved.json" "$PREFIX/approved.json"
  cat "$dir/approved.json"
}

case "${1:-}" in
  publish) sha="${GITHUB_SHA:-$(git -C "$HERE" rev-parse HEAD)}"
           publish "${2:?publish needs a directory}" "$(date -u +%Y%m%d)-${sha:0:7}" ;;
  seed) d=$(mktemp -d); cp "$HERE/trained/scope_model.json" "$HERE/trained/results.json" "$d/"
        publish "$d" "m3-baseline" ;;
  current) $G storage cat "$PREFIX/approved.json" ;;
  fetch) uri=$($G storage cat "$PREFIX/approved.json" | python3 -c 'import json,sys; print(json.load(sys.stdin)["uri"])')
         $G storage cp "$uri" "${2:?fetch needs an output path}" ;;
  *) sed -n '2,9p' "$0"; exit 1 ;;
esac
