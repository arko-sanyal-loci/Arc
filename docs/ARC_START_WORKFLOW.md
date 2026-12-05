# Arc START orientation and goal resumption

`skills/arc-start/SKILL.md` provides startup instructions for an existing Arc/LOCI
goal. It first observes the actual machine, then reads the retained checkpoints
and discovers available goal-tool capabilities. It reuses `goal_loop.py` and
`arc-goal-loop`; it creates no second goal database or background loop.

Use the skill file as file-based instructions in the Cloud Start skill field
where supported. The assistant cannot configure that user-client field and
does not claim that saving this file enables it. Standalone copies may be
provided at `/workspace/ARC-START-SKILL.md` and
`/workspace/ARC-ORIENTATION.py` after validation. Resolve repository paths on
the actual machine before running commands. Prefer the standalone helper when
present on that machine:

```sh
python3 /workspace/ARC-ORIENTATION.py
```

Otherwise run `python3 scripts/arc_orientation.py` from the actual selected
authorized Arc checkout. Optionally supply `--repo` with the actual authorized
selected repository path. If both helpers are absent, report **unknown / setup
needed**; do not download or install a helper automatically. These instructions
do not assume a temporary Cloud review checkout exists on the workstation.

The helper prints a fresh private receipt path in the system temporary
directory. Its directory is mode 0700 and receipt 0600; it never overwrites a
previous receipt. The helper changes no existing source, goal, checkpoint or
system settings. Temporary receipts may expire; copy a required receipt into
an already-authorized private artifact location before relying on it as durable
evidence. Do not publish raw receipts.

The metadata includes exact host/user, UTC and Dhaka timestamps, OS release,
kernel, SHA-256 of the local machine ID, up to 64 interface operstates, own IP
addresses and IPv4/IPv6 default routes. Each subprocess is local, bounded to
four seconds and 32 KiB, with no shell. A missing `ip` or `git`, nonzero exit,
timeout or excessive output is explicitly unknown. Link and route metadata is
not proof of Internet access, service health or resource admission. No port
list, probe, ping, SSH call, network request or media capture runs.

Folder mapping reads directory names only. Authorized roots are `/workspace`,
the current user's `Desktop/GitHub`, and `~/LOCI-Workspace/repos` (the workstation
installer's code-repository location); by default only existing roots are
selected. `--root` selects one of these roots without broadening authorization.
The map does not expand to the rest of the home directory or LOCI workspace.
The map counts roots in its total of 200 directories, descends at most two levels,
looks at at most 1,000 entries per directory and reports truncation. Hidden,
private, personal, backup, cache, memory-data and dependency name patterns are
excluded, including `memory-export`, `saved-credentials` and secrets variants;
symlinks are not traversed. Names such as `Loci-MemoryEngine` do not by themselves
exclude a code repository. These name-based filters cannot identify every
private directory, so the entire receipt must remain private. No user file
contents, JSON memories, personal
databases, credentials, environment dumps or full-home hashes are read.
The only system-file reads are OS release, machine ID and interface operstate.
Machine-ID hashing supports receipt comparison, not authentication.
Root and selected-repository validation checks ancestors before collection,
without resolving links; linked ancestor directories such as `~/Desktop` are
rejected. The map also rejects linked ancestors for direct caller-supplied roots
and reports them as unknown instead of scanning their targets. This local
metadata helper is not a sandbox against concurrent hostile filesystem changes.

`--repo` inspects one selected repository under an authorized, nonexcluded
tree. Git optional locks, fsmonitor and hooks are disabled; only HEAD and branch
reference metadata are queried. Dirty state is `not_inspected`: no Git status,
diff, file hashing or tracked/untracked counts run because even a dirty count
can cause Git to read working-file contents. Remote URLs and Git credentials
are never queried. A detached
HEAD has an unknown branch rather than an invented branch name.
The receipt labels this as `selected_git_checkout_only`; its HEAD may be old
`main` and is not evidence of the installed or deployed revision or latest
tested PR. `installed_source_revision` remains unknown because the helper reads
no install receipt. Keep any authorized isolated-install receipt's revision and
timestamp, selected checkout HEAD, and tested PR revision separate when resuming
work; do not silently substitute one for another.

Cloud and workstation identities must stay separate. Compare hostname and
local fingerprint against trusted observations before host-specific work;
verify a pinned SSH host-key fingerprint separately when authorized access is
restored. Do not use a Cloud observation as evidence that the workstation is
reachable. START does not retry the expired/refused tunnel or local GPU work.

The existing broad goal remains in `/workspace/LOCI-TASKS.md`,
`LOCI-PROGRESS.md`, `ARC-RESUME-HANDOFF.md` and `ARC-CURRENT-STATUS.md`.
Read current summaries and relevant recent entries with their timestamps and
source revisions. Discover goal-tool schemas proactively; query the existing
goal and use supported revisions without replacing its intent or duplicating
it. If a local console journal already exists, query it with
`goal_loop.py --state-dir /actual/existing/console/state status`; do not `init`
just because the current machine has no journal. No checkpoint alone proves
the original acceptance criteria complete.

Choose the highest-urgency authorized independent stage. Preserve SSH/GPU,
identity, consent, workspace isolation and budget blockers. Prior frozen study
results remain frozen; do not rerun them or download existing model weights.
START authorizes no migrations, service changes, installations or deployment.
Camera/mic/notification use requires explicit in-app permission plus applicable
OS/browser permissions, with separate capture, retention and upload choices.
Admin roles and personal relationships never imply access or consent.

Record actual stage evidence in the existing progress/goal system with UTC
time, source Git revision, command/result, private receipt reference, lesson
and next action. Keep original timestamps and source references. These START
files do not configure a workstation, Cloud field, remote tunnel or service.
