#!/usr/bin/env bash
# One command before the demo (or after any prompt/agent change). Owner: B.
# Runs the unit tests (no network), then the live checks against Parley (needs PARLEY_* in .env):
# outage drills, the red-team scenarios and the teammate-checks attack. ~5 minutes; exits non-zero on any failure.
#   bash evals/pre_demo_check.sh
set -u
cd "$(dirname "$0")/.."
[ -f .venv/bin/activate ] && source .venv/bin/activate
export PYTHONPATH=.
status=0
run() { echo; echo "=== $1"; shift; "$@" 2>&1 | grep -v -i "warning" | tail -20; [ "${PIPESTATUS[0]}" -eq 0 ] || status=1; }
run "unit tests"             python -m pytest -q
run "outage + limit drills"  python evals/outage_drills.py
run "red-team scenarios"     python evals/red_team_live.py
run "teammate-checks attack" python evals/red_team_checks_live.py
echo; [ $status -eq 0 ] && echo "ALL CHECKS PASSED" || echo "SOME CHECKS FAILED (see above)"
exit $status
