# Workstation goal and learning workflow

Goal/learning-loop requirements and agent/Locus scoping: Arko Sanyal.
Bootstrap, journal, bundled skill and tests: Codex, December 2026.

Run `scripts/goal_workspace.sh` on the Ubuntu workstation as your usual user.
It needs Git, GitHub CLI (`gh auth login`) and Python 3. It creates a separate
`Desktop/GitHub/arko-loci-console/repos/arc-review` checkout from Arc PR #22,
then a dedicated local `codex/goal-loop-...` branch. Existing checkouts are
preserved: reruns do not pull, reset, switch or overwrite their files.
Choose `--workspace /path/on/another/drive` to place the workspace elsewhere.
The script prints free space; it does not redistribute existing drives/data.

```sh
bash scripts/goal_workspace.sh --goal 'Stage and test local Arc memory population'
```

The root `HANDOFF.md` tells an existing local Codex session how to read the
goal journal and use `skills/arc-goal-loop/SKILL.md`. Paste the printed handoff
line into that session. Adding `--codex` starts a new interactive Codex CLI
session if it is installed; it does not attach to an existing chat. Existing
Codex sign-in and review settings continue to apply. The script does not grant
the cloud ChatGPT session access to the workstation.

The goal driver is a bundled skill. Codex derives its next small stage from
the goal, acceptance criteria, current evidence and latest learning. There
is no fixed exhaustive task list or background model daemon. In each stage,
observe, claim an agent/Locus lease, choose one acceptance criterion, act,
test, checkpoint the lesson and revise the next stage. Stop when the goal is
met or dependent work is blocked; do not invent tasks to keep a loop running.
Updates to the next action do not silently replace the user's original goal.

```sh
python3 scripts/goal_loop.py --state-dir /path/to/arko-loci-console/state status
python3 scripts/goal_loop.py --state-dir /path/to/arko-loci-console/state claim \
  --agent codex-local --locus cpu-database
python3 scripts/goal_loop.py --state-dir /path/to/arko-loci-console/state checkpoint \
  --agent codex-local --locus cpu-database --status progress \
  --evidence 'Import fixture at revision abc: idempotence test passed; report in local artifacts/' \
  --learning 'Original time and restore time are separate fields' \
  --next-action 'Check schema round-trip on the database snapshot'
```

The journal is owner-only, written atomically under a process lock. A
checkpoint releases the 30-minute lease. Names coordinate agents and Loci;
they do not authenticate them. Multiple agents need separate Git worktrees
and independently scoped stages. The local event hash chain detects
accidental edits; anyone controlling the state file can rebuild the chain.
It is not signed identity or a hardware-key authorization system.

Normal context is a compact projection capped at 8,000 characters, preserving
the goal and newest evidence. Full checkpoints remain in the private journal
outside the Git checkout. Store artifact references and concise observations,
not raw sessions or secrets. This bounds repeated context; token savings have
not been measured. Provider token counts and quality-matched A/B runs are
needed before cost claims. Arc's existing agent/Locus response cache remains
the response cache; it is not duplicated by this journal. VPS synchronization
is not set up by the bootstrap.

After relevant checks and review, explicitly select code/document paths to
commit in the review checkout. Preserve its existing Git signing settings.
Rerun the workspace script with `--push` to push those existing commits; it
requires a clean `codex/*` branch and the canonical Arc origin. It never
stages files or creates a commit. Check the diff for private material before
committing. Link the resulting SHA and evidence to private `loci-dispatch`
issue #12. The local session posts acknowledgement only after actually reading
the handoff. Pull/test on the laptop in a separate checkout, then repush fixes.
For HTTPS pushes it uses the existing GitHub CLI login as a command-scoped
credential helper; it does not change global Git authentication or signing.

The workstation must still discover the actual two source databases and
five-table schema before population. The goal journal is unrelated to that
schema. Database imports use snapshots and stable logical source IDs; live
SQLite/WAL files must not be symlinked together. This workflow installs no
drivers, weights, capture daemon, VPS services or credentials.
