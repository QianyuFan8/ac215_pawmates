#!/usr/bin/env bash
# Static checks for the nginx frontend (no build step, no Python):  bash src/frontend-app/tests/check_static.sh
set -euo pipefail
cd "$(dirname "$0")/.."
grep -q 'src="app.js"' public/index.html
grep -q 'href="style.css"' public/index.html
grep -q 'location /api/' default.conf.template
grep -q 'set $upstream ${API_URL}' default.conf.template
grep -q 'proxy_pass $upstream$request_uri' default.conf.template
grep -q 'resolver ${DNS_RESOLVER}' default.conf.template   # upstream must be re-resolved, not cached
# citations open the evidence dialog with the message text
grep -q 'id="evidence"' public/index.html
grep -q '/api/messages/${encodeURIComponent(mid)}`' public/app.js
# every fetch goes through the /api proxy
! grep -nE 'api\("/[^a]' public/app.js
echo "frontend static checks passed"
