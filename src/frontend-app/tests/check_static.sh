#!/usr/bin/env bash
# Static checks for the nginx frontend (no build step, no Python):  bash src/frontend-app/tests/check_static.sh
set -euo pipefail
cd "$(dirname "$0")/.."
grep -q 'src="app.js"' public/index.html
grep -q '<script src="lib.js"></script>' public/index.html   # the shared helpers load before app.js
test "$(grep -n 'src="lib.js"' public/index.html | cut -d: -f1)" -lt "$(grep -n 'src="app.js"' public/index.html | cut -d: -f1)"
grep -q 'href="style.css"' public/index.html
grep -q 'location /api/' default.conf.template
grep -q 'set $upstream ${API_URL}' default.conf.template
grep -q 'proxy_pass $upstream$request_uri' default.conf.template
grep -q 'resolver ${DNS_RESOLVER}' default.conf.template   # upstream must be re-resolved, not cached
# citations open the evidence dialog with the message text
grep -q 'id="evidence"' public/index.html
grep -q 'P(`/messages/${encodeURIComponent(mid)}`)' public/app.js
# every fetch goes through the /api proxy; pet data only through the pet-scoped helper P() -> /api/pets/{id}/...
! grep -nE 'api\("/[^a]' public/app.js
grep -q 'const P = (path = "") => `/api/pets/${encodeURIComponent(PET.pet_id)}${path}`' public/app.js
! grep -nE '"/api/(timeline|pending|messages|observations|reports)' public/app.js
# the demo user switcher sends who is calling as a cookie (so <audio> and PDF links carry it too)
grep -q 'id="usersel"' public/index.html && grep -q 'bp_user=' public/app.js
# real sign-in: a sign-in page, Google's script, the session is a server cookie (the page never stores a token)
grep -q 'id="login"' public/index.html && grep -q 'id="signout"' public/index.html
grep -q 'https://accounts.google.com/gsi/client' public/app.js && grep -q '"/api/auth/google"' public/app.js
# the OAuth consent screen links to these (DEPLOY.md "Sign in with Google")
test -s public/privacy.html && test -s public/terms.html && grep -q 'href="privacy.html"' public/index.html
! grep -nE 'localStorage\.setItem\([^)]*(credential|token)' public/app.js
echo "frontend static checks passed"
