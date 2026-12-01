#!/usr/bin/env bash
set -euo pipefail
candidate=$(cd -- "${1:?Usage: run-candidate-gates.sh CANDIDATE PINNED_LOCI}" && pwd -P)
loci=$(cd -- "${2:?Provide pinned LOCI checkout}" && pwd -P)
[[ -d "$candidate/app" && -d "$loci/loci_engine" ]]
cd -- "$candidate"
export PYTHONPATH="$loci"
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
python3 -m compileall -q app core scripts tests
bash -n scripts/goal_workspace.sh
node --check app/static/private_record.js
python3 -m unittest tests.test_agent_chat_route tests.test_agent_response_cache \
 tests.test_project_memory_route tests.test_legacy_loci_route_boundary tests.test_heat_alignment \
 tests.test_materialized_runtime_contract tests.test_staged_project_runtime tests.gui.test_arc_xi_branding tests.gui.test_text_draft
python3 tests/gui/arc_gui_round_trip.py "$tmp"
node tests/gui/arc_gui_dom.test.js "$tmp"
PYTHON=python3 node tests/gui/project_review_dom.test.js
node tests/gui/test_gui_draft.js app/static/index.html
echo 'Focused candidate gates passed; full pytest, real browser/GPU and live target excluded.'
