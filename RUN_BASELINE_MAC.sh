#!/usr/bin/env bash
# FOR OWNER'S MAC: read-only exact current GitHub HEAD / Render health inspection.
# Does not push, deploy, sign, revoke, or overwrite any local project.
set -euo pipefail
REPO=https://github.com/VuBounty/guardian360.git
API=https://guardian360-vubounty-readonly.onrender.com/api/health
ROOT=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
TMP=$(mktemp -d "${TMPDIR:-/tmp/}guardian-v3-baseline.XXXXXXXX")
trap 'rm -rf "$TMP"' EXIT
printf '\nGUARDIAN 360 — READ-ONLY BASELINE RECONCILIATION\n'
command -v git >/dev/null || { echo 'STOP: git is required' >&2; exit 2; }
command -v python3 >/dev/null || { echo 'STOP: python3 is required' >&2; exit 2; }
git clone -q --depth 1 --branch main "$REPO" "$TMP/repo"
HEAD=$(git -C "$TMP/repo" rev-parse HEAD)
printf 'CURRENT GITHUB MAIN SHA: %s\n' "$HEAD"
printf 'REMOTE DATE: '; git -C "$TMP/repo" show -s --format=%cI HEAD
printf '\nRENDER HEALTH (public, secrets excluded):\n'
if command -v curl >/dev/null; then
  if curl -fsS --connect-timeout 10 --max-time 25 "$API" > "$TMP/health.json"; then
    python3 - "$TMP/health.json" <<'PY'
import json,sys
try:
  obj=json.load(open(sys.argv[1]))
  for k in ('ok','version','release_id','mode','scan_enabled','wallet_signing','revoke_endpoints'):
    print(f'{k}: {obj.get(k,"UNAVAILABLE")}')
except Exception as exc:
  print('Health format invalid:',type(exc).__name__)
PY
  else echo 'Render health unavailable: no production inference';fi
fi
printf '\nV3 CANDIDATE PATCH APPLICABILITY (NO CHANGES WRITTEN):\n'
if (cd "$TMP/repo" && git apply --check "$ROOT/V3_DEV1.patch") 2>"$TMP/patch-error"; then
  echo 'CANDIDATE PATCH APPLIES to current HEAD — still needs human review / QA.'
else
  echo 'STOP: candidate patch does not apply cleanly. Production has drifted or is based on a different candidate.'
  sed -n '1,12p' "$TMP/patch-error"
fi
printf '\nFINISHED: no push, deployment, signing, or local source overwrite.\n'
