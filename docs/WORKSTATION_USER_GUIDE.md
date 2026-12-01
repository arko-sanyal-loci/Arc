# Ubuntu workstation handoff

For a dynamic goal, learning checkpoints, and a handoff to local Codex, start
with [the goal workflow guide](GOAL_WORKFLOW.md). The bootstrap creates a
separate review checkout and preserves existing local projects.

The Codex cloud runtime is a separate computer. It cannot see your physical
Desktop, mounted drives, VS Code settings, or the ChatGPT desktop app until
the workstation is explicitly connected. Run the inventory script **on the
installed Ubuntu workstation**, not in a live USB or container:

```sh
mkdir -p "$HOME/Desktop/Codex"
git clone --depth 1 --branch codex/arc-vps-control-provenance \
  https://github.com/arko-sanyal-loci/arc.git "$HOME/Desktop/Codex/arc-review"
bash "$HOME/Desktop/Codex/arc-review/scripts/workstation_audit.sh"
bash "$HOME/Desktop/Codex/arc-review/scripts/workstation_gpu_access.sh"
```

If `arc-review` already exists, update that review checkout deliberately
instead of cloning over it. This separate clone leaves the existing
`Desktop/GitHub/arc` worktree untouched.

It writes a dated report under `Desktop/Codex/reports/`. Share that report in
this chat. It records filesystem capacity, the size and location of snap-named
Desktop folders, Git checkout branches and cleanliness, app status, and Copilot
extension presence. It does not print key values or remote URLs. It does not
move or delete folders. `~/snap` belongs to Ubuntu Snap packages and should
not be moved as if it were a backup folder.

After inspecting the report, run `bash scripts/workstation_audit.sh --sync`
if you want to fast-forward **clean** checkouts already under `Desktop/GitHub`.
Dirty, detached, and no-upstream repositories are skipped. The script does not
clone every accessible GitHub repository or merge divergent branches.

The GPU report checks PCI devices, loaded drivers, device permissions, NVIDIA
status, optional Intel compute discovery, and this Ubuntu user's folder access.
It does not prove that the ChatGPT app itself can open the folder, or that a
model is using either GPU. The current cloud chat cannot directly see your
physical desktop. If the desktop app offers an **Open folder** or workspace
picker, select the Arc checkout there; if it does not, share a screenshot of
the app menu so we can identify the actual control instead of guessing.
The Hostinger connector needs a separate browser sign-in on the machine
running its MCP session; never paste a Hostinger API token into chat.

Use the inventory to decide which drive should hold repositories, model
weights, caches, backups, and snapshots. Keep an index with source path,
destination, size, checksum, ownership, and rollback path for every move.
Measure free space before copying and again after verifying the copy. Do not
remove the original until the new copy and its checksum are verified.
