#!/usr/bin/env bash
# End-to-end smoke test: scaffold both templates, render every format, gate (VDI + two-model transcript + automated
# review), write the release manifest, save in v2 and ship.
#   bash tests/smoke.sh                 (after vdi-studio setup)
#   SMOKE_NO_V2=1 bash tests/smoke.sh   without v2: scaffold, render and gate only
# Uses a throwaway workspace; prints the gate reports and fails on any non-zero step or gate FAIL.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VS="$ROOT/bin/vdi-studio"
export VDI_STUDIO_WORKSPACE="$(mktemp -d)/ws"
nov2=(); [ "${SMOKE_NO_V2:-0}" = 1 ] && nov2=(--no-v2)
step() { printf '\n=== %s\n' "$*"; }

step "static checks"
bash -n "$ROOT"/bin/*.sh "$ROOT"/bin/vdi-studio "$ROOT"/templates/*/scripts/render.sh "$ROOT"/tests/*.sh
"$("$VS" python)" -m py_compile "$ROOT"/bin/*.py "$ROOT"/templates/*/scripts/build.py "$ROOT"/examples/talking-head/make_example.py
for f in "$ROOT"/templates/*/edit-spec.json "$ROOT"/examples/talking-head/words-raw.json; do "$("$VS" python)" -m json.tool "$f" >/dev/null; done
"$VS" doctor || [ "${SMOKE_NO_V2:-0}" = 1 ]

for tpl in talking-head motion-graphics; do
  ex=(); [ "$tpl" = talking-head ] && ex=(--example)
  step "$tpl: new"
  "$VS" new "$tpl" "smoke-$tpl" "Smoke test $tpl" ${ex[@]+"${ex[@]}"} ${nov2[@]+"${nov2[@]}"}
  p=$(ls -d "$VDI_STUDIO_WORKSPACE"/projects/*_smoke-"$tpl")
  step "$tpl: render"
  "$VS" render "$p"
  step "$tpl: typecheck (needs src/timeline.json from the build)"
  (cd "$p" && npx tsc --noEmit -p .)
  step "$tpl: gate"
  rc=0; "$VS" gate "$p" || rc=$?
  cat "$p"/src/gate/*.txt
  [ $rc = 0 ] || { echo "gate failed for $tpl (exit $rc)"; exit 1; }
  step "$tpl: release-gate manifest (written from the project)"
  "$VS" release "$p" --manifest-only
  "$("$VS" python)" -m json.tool "$p"/src/gate/*-manifest.json >/dev/null
  if [ "${SMOKE_NO_V2:-0}" != 1 ]; then
    step "$tpl: v2 save + ship"
    (cd "$p" && v2 save -m "smoke test; gate: pass" --prompt "smoke test" --model ci --change "0:00-0:05 video smoke render")
    "$VS" ship "$p"
  fi
done
[ "${SMOKE_NO_V2:-0}" = 1 ] || ls -la "$VDI_STUDIO_WORKSPACE/finals"
step "all good"
