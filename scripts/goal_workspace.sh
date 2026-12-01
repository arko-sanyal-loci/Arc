#!/usr/bin/env bash
# Local workstation bootstrap and handoff. Run as your ordinary Ubuntu user.
set -euo pipefail
umask 077

usage() {
  cat <<'HELP'
Usage: bash goal_workspace.sh [--workspace PATH] [--goal TEXT] [--codex] [--push]
Creates/reuses a separate Arc review checkout, private goal journal and handoff.
--codex starts a new interactive local Codex session; existing sessions can read
HANDOFF.md. --push pushes already committed Arc branch changes, never git add.
Requires git, gh and Python 3. GitHub login: gh auth login
HELP
}
workspace="${HOME}/Desktop/GitHub/arko-loci-console"
goal="Make Arc and LOCI usable locally with tested memory population, explicit provenance and a laptop pull/test/repush cycle. Adapt each stage from evidence; use local CPU for database work."
launch=0
push=0
while (($#)); do
  case "$1" in
    --workspace) [[ $# -ge 2 ]] || { usage; exit 2; }; workspace="$2"; shift 2 ;;
    --goal) [[ $# -ge 2 ]] || { usage; exit 2; }; goal="$2"; shift 2 ;;
    --codex) launch=1; shift ;;
    --push) push=1; shift ;;
    --help|-h) usage; exit 0 ;;
    *) usage; exit 2 ;;
  esac
done
[[ $(id -u) != 0 ]] || { echo 'Run as your usual Ubuntu user, without sudo.' >&2; exit 1; }
for tool in git gh python3; do
  command -v "$tool" >/dev/null || { echo "Install $tool, then rerun." >&2; exit 1; }
done
[[ $launch == 0 ]] || command -v codex >/dev/null || {
  echo 'Codex CLI is missing. Run without --codex to prepare a handoff for your existing session.' >&2
  exit 1
}
gh auth status >/dev/null 2>&1 || { echo 'Complete gh auth login, then rerun.' >&2; exit 1; }
workspace=$(python3 -c 'import pathlib,sys; print(pathlib.Path(sys.argv[1]).expanduser().absolute())' "$workspace")
mkdir -p "$workspace/repos"
[[ ! -L "$workspace/state" ]] || { echo 'State path must not be a symlink.' >&2; exit 1; }
mkdir -p -m 700 "$workspace/state"
repo="$workspace/repos/arc-review"
if [[ ! -e "$repo" ]]; then
  ref=$(gh pr view 22 --repo arko-sanyal-loci/arc --json headRefName --jq .headRefName)
  git clone --no-tags --branch "$ref" https://github.com/arko-sanyal-loci/arc.git "$repo"
  git -C "$repo" switch -c "codex/goal-loop-$(date -u +%Y%m%d-%H%M%S)"
else
  [[ $(git -C "$repo" rev-parse --show-toplevel) == "$repo" ]] || {
    echo 'Existing review path is not the expected checkout; choose another --workspace.' >&2; exit 1;
  }
fi
origin=$(git -C "$repo" remote get-url origin)
case "$origin" in
  https://github.com/arko-sanyal-loci/arc.git|https://github.com/arko-sanyal-loci/arc|git@github.com:arko-sanyal-loci/arc.git) ;;
  *) echo 'Review checkout origin is not the canonical Arc repository.' >&2; exit 1 ;;
esac
[[ -f "$repo/scripts/goal_loop.py" && -f "$repo/skills/arc-goal-loop/SKILL.md" ]] || {
  echo 'Review checkout lacks the goal-loop stage. Preserve existing work and use a new --workspace path.' >&2
  exit 1
}
python3 "$repo/scripts/goal_loop.py" --state-dir "$workspace/state" init --goal "$goal" \
  --acceptance 'Each completed stage has a pinned revision and reproducible evidence.' \
  --acceptance 'Original private databases and timestamps survive staged population and rollback tests.' \
  --acceptance 'Reviewed code is pushed to a draft branch and tested in a separate laptop checkout.'

# Keep exact source references outside Git. Do not silently replace the prompt
# in an existing console; that session may have revised its plan.
if [[ ! -e "$workspace/HANDOFF.md" ]]; then
  python3 - "$workspace" "$repo" <<'PY'
import pathlib, shlex, sys
root, repo = map(pathlib.Path, sys.argv[1:])
loop = f"python3 {shlex.quote(str(repo / 'scripts/goal_loop.py'))} --state-dir {shlex.quote(str(root / 'state'))}"
text = f"""# Arc/LOCI workstation goal handoff

Work in `{repo}`. Read `{repo / 'skills/arc-goal-loop/SKILL.md'}` first.
Read AGENTS.md instructions in each repository you touch and use
coordinate-arc-loci when available. The private coordination source is
https://github.com/arko-sanyal-loci/loci-dispatch/issues/12 .

Start with `{loop} status`. Choose one next step from live evidence, rather
than loading every old session. The goal and compact learning checkpoints
are in `{root / 'state'}`. Claim a stage with:
`{loop} claim --agent codex-local --locus workstation`.
Checkpoint the observed result and next action using the CLI's `checkpoint
--help`; then claim the next stage only if it is useful and authorized.

Inspect the real workstation and discover the actual two database paths and
schema before population. Preserve originals, keep original and restored
timestamps distinct, and work on snapshots. Push only reviewed code/docs on
a dedicated branch. Do not commit raw sessions, databases, keys or biometric
data. Existing signing configuration stays in force. No merge or deployment
is requested here. Post an acknowledgement and evidence on issue #12 when
this local Codex session has actually read it. That issue does not start a
session by itself.

Keep context compact, use precise file slices and local artifacts, measure
provider tokens before claiming savings, and record a lesson after each
stage. The next stage can change as evidence changes. CPU is the default
for inventory and database work. Test GPU readiness before GPU-specific work.

This handoff can be read by an existing Codex session; launching the CLI
starts a new interactive session and does not inject into an existing chat.
"""
with (root / 'HANDOFF.md').open('x') as handle:
    handle.write(text)
PY
fi
git -C "$repo" rev-parse HEAD > "$workspace/state/arc-head.txt"
df -h "$workspace"
printf '\nWorkspace: %s\nReview checkout: %s\nHandoff: %s\n' "$workspace" "$repo" "$workspace/HANDOFF.md"

if [[ $push == 1 ]]; then
  branch=$(git -C "$repo" symbolic-ref --quiet --short HEAD) || { echo 'Detached HEAD; select a review branch.' >&2; exit 1; }
  [[ $branch == codex/* ]] || { echo 'Push expects a dedicated codex/* review branch.' >&2; exit 1; }
  [[ -z $(git -C "$repo" status --porcelain) ]] || { echo 'Review and commit selected files before --push.' >&2; exit 1; }
  git -C "$repo" -c credential.helper= -c 'credential.helper=!gh auth git-credential' \
    push -u origin "HEAD:refs/heads/$branch"
fi
if [[ $launch == 1 ]]; then
  cd "$repo"
  exec codex "Read $workspace/HANDOFF.md and follow the arc-goal-loop skill. Use the live goal and learning checkpoints to choose, test, and checkpoint the next bounded stage."
fi
printf '\nPaste into the active local Codex session:\nRead %s/HANDOFF.md and follow its goal and learning loop.\n' "$workspace"
