---
name: arc-start
description: Orient to the actual host with bounded local metadata, then resume the existing Arc/LOCI goal and checkpoints without duplicating them.
---

# Arc START

This file is suitable as file-based instructions in a Cloud Start skill field.
Providing it does not configure the user's client or that field. Cloud and the
workstation console are separate machines; never transfer observations between
them as though they describe the same host.

## 1. Orient before acting

Read applicable AGENTS.md instructions. Prefer the provided standalone helper
if it exists on this machine:

```sh
python3 /workspace/ARC-ORIENTATION.py
```

Otherwise, from the actual selected authorized Arc checkout, run
`python3 scripts/arc_orientation.py`. If neither helper is present, report
orientation as **unknown / setup needed**; do not auto-download or install it.
Optionally pass `--repo` with the actual selected authorized repository path;
omit it when no checkout has been selected. Do not assume a temporary review
checkout path exists on another machine.

Omit `--root` to use available authorized roots: `/workspace`, the current
user's `Desktop/GitHub` (including the existing LOCI console workspace there),
and `~/LOCI-Workspace/repos` for the workstation installer's code repositories.
Do not expand discovery to the entire home directory or arbitrary disks. A
different workspace requires explicit authorization before a separate bounded
map. Never run a Cloud-specific path blindly on the workstation.

The helper returns a unique private receipt path. Read this receipt locally;
do not publish its host/user/IP/folder names. It records exact hostname/user,
UTC and Dhaka timestamps, OS/kernel, a local machine-id digest, interface
operstates, own IP addresses and default routes. The directory-name map is
at most depth 2 and 200 directories total, excludes symlinks and private,
personal, backup, cache and dependency trees, and never reads their contents.
Explicit roots and selected repository paths reject symlinks at every ancestor
before collection; a linked `Desktop` is not permission to scan its target.
Only a selected repository's HEAD and branch metadata are inspected; dirty
state is `not_inspected`. Never run Git status/diff or hash working files during
orientation: even a dirty count can cause Git to read private tracked contents.
No Git remote URLs or credentials are queried. Exclusions use directory-name
patterns (including memory exports, secrets and saved credentials), not content
classification; an innocuously named directory may still be private. Keep the
entire receipt private. Code names such as `Loci-MemoryEngine` remain eligible.
The selected checkout's HEAD is only that checkout's reference, possibly old
`main`. It does not identify an isolated installed source, deployed code, or
the latest tested PR. Keep installed-source receipt revision/timestamp and
tested PR revision as separate evidence; do not infer either from this HEAD.
The helper reports installed source revision as unknown and reads no install
receipt contents.

Missing tools, permissions and unavailable metadata are **unknown**, not healthy.
Link/up state and default routes do not establish Internet connectivity.
Listening ports are neither identity nor health/admission evidence. Do not
scan ports, ping, connect to SSH, retry broken tunnels, invoke models, download,
install, migrate, start services, or capture media as part of orientation.
Do not read JSON memory stores, secrets or environment dumps. The receipt is
metadata evidence only, never a permission grant or goal completion.

Before any later host-specific task, compare hostname and local fingerprint
with a trusted receipt for that machine. When remote access becomes authorized
and available, verify the already-pinned SSH host-key fingerprint independently;
the machine-id digest is not SSH identity proof. A Cloud receipt does not
restore or verify workstation access. A mismatch or missing trusted baseline
blocks dependent actions until identity is established.

## 2. Recover the existing goal

Read `/workspace/ARC-CURRENT-STATUS.md`, then relevant recent sections of
`ARC-RESUME-HANDOFF.md`, `LOCI-PROGRESS.md`, and `LOCI-TASKS.md` in that same
directory. They retain the broad goal and accumulated queue. Read timestamps
and superseding entries; reconcile conflicts rather than blindly trusting an
older summary. On the workstation, also read the existing console `HANDOFF.md`
and its explicitly referenced state location. Do not search personal files for
an alternative goal or create a new journal/database/daemon.

Proactively discover available goal-tool capabilities by name and description.
Use supported **status/read** operations to identify this thread's existing
active goal, original intent, urgency, blockers and next action. Use supported
start/revise operations only when the user's current instruction and actual
tool schema justify them: resume/revise an existing goal instead of starting a
duplicate. If no tool is available, say so and retain the checkpoint goal.
Do not invent an API, assume a tool has status, or claim activation from a
Markdown file. A revision must preserve the broad original intent and queue.

For a **known existing** local `state/goal.json`, use the existing local CLI:

```sh
python3 scripts/goal_loop.py --state-dir /actual/existing/console/state status
```

Check that this state file exists first: the CLI may create its state directory
and lock. Do not run `init`, overwrite the journal, or treat a missing local
journal as permission to replace the broader checkpoint goal. Follow
`skills/arc-goal-loop/SKILL.md` for bounded stages and existing leases.

## 3. Choose the next authorized stage

Report briefly: observed machine and receipt reference; existing active goal;
highest-urgency unresolved item; blockers; and the next independent tasks with
acceptance evidence. Keep the full queue in its existing files. Choose useful
independent work when a dependency is blocked; avoid repeated retries without
new evidence and authorization. A checkpoint records progress, not completion.

Current retained constraints include expired/refused workstation SSH and local
GPU access until freshly verified through an authorized recovery step. Do not
retry prior frozen studies, pull already-installed models, rerun completed
microgates, migrate real databases, or change network/services during START.
Preserve frozen scores, original failure receipts and source timestamps.

Carry forward authenticated user/workspace isolation, actual consent, private
dispatch boundaries, and per-user/per-lane resource and budget gates. Admin
status, personal relationships, a listening port, cached output or a local artifact
does not bypass any gate. No permission may be inferred from identity labels.
Every camera, microphone and notification request needs its own explicit
in-app popup **and** applicable OS/browser permission; START performs none.
Capture, retention and cloud upload remain separate choices.

When an authorized stage finishes, update the **existing** goal/progress system
with UTC timestamp, selected source repository and exact Git revision,
command/check result, private artifact reference, lesson, blocker and next
action. Retain prior evidence and timestamps. Mark the goal complete only when
its actual acceptance criteria are met. Do not create commits, pushes,
deployment or external messages merely because START ran.
