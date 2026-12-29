#!/usr/bin/env bash
# Run against an already-started, preferably isolated, Factory deployment.
# Only --live calls the configured provider. Nothing is published to the showcase.
set -euo pipefail
umask 077
root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$root"
python_bin="${FACTORY_PYTHON:-$root/backend/.venv/bin/python}"
export FACTORY_ORIGIN="${FACTORY_ORIGIN:-http://127.0.0.1:3210}"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 IGL_NUM_THREADS=1
live=0
slice=0
profile=0
strict=0
samples=""
while (($#)); do
  case "$1" in
    --live) live=1 ;;
    --profile) profile=1 ;;
    --strict-60hz) strict=1; profile=1 ;;
    --slice) slice=1 ;;
    --samples) shift; samples="$(cd "${1:?Use --samples DIR}" && pwd)" ;;
    -h|--help)
      echo 'Usage: tools/quality_gate.sh [--live] [--samples DIR] [--slice] [--profile|--strict-60hz]'
      echo 'Run Docker Compose first. --live performs actual model calls including browser inference.'
      echo 'Use --samples with at least two real .json/.py/.stl/.step generations for the showcase tests.'
      echo '--slice runs PrusaSlicer on both formats using parametric3d-slicer:local or FACTORY_PRUSA_EXE (trusted files only).'
      echo 'Set FACTORY_ORIGIN, FACTORY_PASSWORD, FACTORY_OUTPUT, FACTORY_PYTHON or FACTORY_PROFILE_PROGRAM as needed.'
      exit 0 ;;
    *) echo "Unknown option $1" >&2; exit 2 ;;
  esac
  shift
done
if [[ ! -x "$python_bin" ]]; then echo 'Install backend/dev.txt in backend/.venv or set FACTORY_PYTHON.' >&2; exit 2; fi
if [[ ! -x frontend/node_modules/.bin/playwright ]]; then echo 'Run npm ci and npx playwright install chromium in frontend.' >&2; exit 2; fi
if [[ "$slice" == 1 && "$live" == 0 && -z "$samples" ]]; then echo 'Choose --live or --samples DIR to supply actual slice inputs.' >&2; exit 2; fi
python_bin="$(cd "$(dirname "$python_bin")" && pwd)/$(basename "$python_bin")"
result_root="${FACTORY_OUTPUT:-$root/.work/quality}"
mkdir -p "$result_root"
output="$(mktemp -d "$(cd "$result_root" && pwd)/run-XXXXXXXX")"
echo "Evidence directory $output"
exec > >(tee "$output/quality.log") 2>&1
trap 'rc=$?; if ((rc)); then echo "Stopped with status $rc. See $output/quality.log" >&2; fi' EXIT
# An inherited shell variable must not silently turn on inference or profiling.
prompt="${FACTORY_LIVE_PROMPT:-做一个同心平垫圈，外径 32 mm，内径 14 mm，厚度 4 mm。}"
unset FACTORY_QUALITY_LIVE FACTORY_REFERENCE_LIVE FACTORY_LIVE_PROMPT FACTORY_PROFILE_SLIDER FACTORY_PROFILE_ORBIT FACTORY_REQUIRE_60HZ FACTORY_VERIFIED_DIR FACTORY_LOAD_PROGRAM
if [[ -n "$samples" ]]; then export FACTORY_VERIFIED_DIR="$samples"; fi
if ((live)); then
  export FACTORY_QUALITY_LIVE=1 FACTORY_LIVE_PROMPT="$prompt"
  echo 'Real provider inference enabled. Verify the configured model and its usage charges.'
fi
if ((profile)); then export FACTORY_PROFILE_SLIDER=1; fi
if ((strict)); then export FACTORY_REQUIRE_60HZ=1; fi
if [[ -n "${FACTORY_PROFILE_PROGRAM:-}" ]]; then
  export FACTORY_PROFILE_PROGRAM="$(realpath "$FACTORY_PROFILE_PROGRAM")" FACTORY_PROFILE_ORBIT=1
fi
export FACTORY_EVIDENCE_DIR="$output/parts" FACTORY_LOAD_EVIDENCE="$output/beam.json"
mkdir -p "$FACTORY_EVIDENCE_DIR"
"$python_bin" - <<'PY'
import json,os
from urllib.request import urlopen
with urlopen(os.environ["FACTORY_ORIGIN"].rstrip("/") + "/api/health",timeout=30) as response:
    status=json.load(response)
if status.get("ready") is not True: raise SystemExit("CAD service is unavailable")
if os.environ.get("FACTORY_QUALITY_LIVE") and status.get("llm_configured") is not True:
    raise SystemExit("Configure a real model first")
print("Health",status,flush=True)
PY
(
  cd backend
  "$python_bin" -m ruff check app tests ../tools
  "$python_bin" -m ruff format --check app tests ../tools
  "$python_bin" -m pytest -q -m 'not live' --junitxml="$output/kernel.xml"
)
(
  cd frontend
  npm run typecheck
  npm run lint
  node ../tools/verify_types.cjs > "$output/typescript.json" || {
    cat "$output/typescript.json"
    exit 1
  }
  cat "$output/typescript.json"
)
if ((live)); then
  (cd backend && "$python_bin" -m pytest -q -m live --junitxml="$output/inference.xml")
  # Only reuse the measured, saved program from this run's provider request.
  FACTORY_LOAD_PROGRAM=$("$python_bin" - <<'PY'
import json,os
from pathlib import Path
for path in sorted(Path(os.environ["FACTORY_EVIDENCE_DIR"]).glob("*.json")):
    data=json.loads(path.read_bytes())
    if (data.get("kind")=="generate" and data["dfm"].get("inspection",{}).get("hook_sections")==3
        and data["dfm"]["strength"]["reinforcement_requested"] and data["llm_calls"]>0):
        program=path.with_suffix(".py")
        if program.read_text(encoding="utf-8")!=data["code"]: raise SystemExit("Source mismatch")
        print(program)
        break
else: raise SystemExit("No verified hook available for the paired simulation.")
PY
)
  export FACTORY_LOAD_PROGRAM
fi
(
  cd frontend
  export PLAYWRIGHT_JSON_OUTPUT_FILE="$output/browser.json"
  npm run test:e2e -- --output="$output/playwright" --reporter=list,json
)
shopt -s nullglob
bundles=()
for folder in "$samples" "$FACTORY_EVIDENCE_DIR"; do
  [[ -n "$folder" ]] || continue
  # An orphan file must fail the run even if all the other revisions pass.
  for path in "$folder"/*.{json,stl,step,py}; do
    if [[ -L "$path" || ! -s "$path" || ! -f "${path%.*}.json" ]]; then
      echo "Orphan, empty or linked bundle member $path" >&2; exit 1
    fi
    [[ "$path" == *.json ]] || continue
    for ext in py stl step; do
      if [[ ! -f "${path%.json}.$ext" ]]; then echo "Incomplete bundle $path" >&2; exit 1; fi
    done
    bundles+=("$path")
  done
done
if ((live)) && [[ -z "$(find "$FACTORY_EVIDENCE_DIR" -maxdepth 1 -name '*.stl' -print -quit)" ]]; then
  echo 'Real inference did not export a bundle.' >&2
  exit 1
fi
if ((${#bundles[@]})); then
  "$python_bin" tools/verify_step.py --out "$output/occt" "${bundles[@]}"
  options=(--strict-stl --origin "$FACTORY_ORIGIN" --out "$output/recompile.json")
  if [[ -n "${FACTORY_PASSWORD:-}" ]]; then options+=(--password-stdin); fi
  "$python_bin" tools/verify_recompile.py "${options[@]}" "${bundles[@]}" <<<"${FACTORY_PASSWORD:-}"
fi
if ((slice)); then
  mkdir "$output/slices"
  for path in "${bundles[@]}"; do
    flags=()
    if [[ -n "${FACTORY_PRUSA_EXE:-}" ]]; then flags+=(--exe "$FACTORY_PRUSA_EXE"); fi
    if "$python_bin" -c 'import json,sys;sys.exit(0 if json.load(open(sys.argv[1]))["dfm"]["overhang"]["severe"] else 1)' "$path"; then
      flags+=(--support)
    fi
    "$python_bin" tools/verify_slice.py "$path" "${flags[@]}" --report "$output/slices/$(basename "$path")"
  done
fi
checks=()
if ((${#bundles[@]})); then checks+=(--occt); fi
if ((live && profile)) && [[ -n "$samples" && -n "${FACTORY_PROFILE_PROGRAM:-}" ]]; then
  checks+=(--no-skips)
fi
if ((live)); then checks+=(--live); fi
if ((profile)); then checks+=(--profile); fi
if ((strict)); then checks+=(--strict-60hz); fi
if ((slice)); then checks+=(--slice); fi
"$python_bin" tools/quality_summary.py "$output" "${checks[@]}"
echo "Completed selected checks. Live=$live, slider profile=$profile, 60 Hz required=$strict, PrusaSlicer=$slice, recompiled=${#bundles[@]}."
echo "Evidence directory $output"
