# Legacy import and documentation PR reconciliation — 5 December 2026

Arc's passing endpoint suite did not exercise its bundled legacy loci package.
All eight affected modules failed package imports at canonical candidate a27eadb4:
`ModuleNotFoundError: No module named 'slp_encoding'`. The fix proposed in
[PR6](https://github.com/arko-sanyal-loci/Arc/pull/6), head
`4c747afda84082516b6bad331d073243f1c693e6`, remained on an unmerged divergent branch.

This port applies the eight modules' relative sibling imports to the current
canonical review candidate. The original codec checks are adapted to the existing
unittest CI instead of adding a duplicate pytest workflow. Four focused cases
exercise every discovered loci package module, foreign top-level sibling shadowing
in a fresh interpreter, heat quantization and register/cache-line round trips.
No model, provider, private data or live service is used. Importing a legacy module
does not authorize its memory/export APIs or make it a production adapter.

All eight original failing imports now pass. Full-runtime isolated unittest checks
pass85cases (81existing+4focused);72 OIDC/scoped-note checks pass against the exact
enginee96ce454. Independent review reran the four package/codec cases and confirmed
unchanged LICENSE/runtime boundaries. One initial broader run in the minimal
scoped-note environment failed12imports because aiohttp/psutil/Pillow were absent;
that log is retained. Using the existing full-runtime environment passes without
installing or changing packages. This was a test-environment mismatch, not a reason
to suppress runtime dependency checks or claim the minimal environment is complete.

The README reference/license footer also reconciles
[PR5](https://github.com/arko-sanyal-loci/Arc/pull/5), head
`32c16d4d0ddf3e326454d5f54c489dbc254b7a02`. It points to the verified canonical
engine, combined coordination bus, actual CARD papers repository and existing
workstation guide. The old proposed engine docs/USER_GUIDE.md target is404 and is
not copied. Current LICENSE bytes and terms remain unchanged; its existing
copyright holder is used in the footer. No unverified organization ownership link
or new license file is introduced.

PR6's older README threshold0.80 is not copied: current core/heat.py defines0.70.
Its duplicate LICENSE.md and CI workflow are not added because this candidate
already has the canonical LICENSE and isolated Python3.11/3.12 unit/scoped-note
jobs. Its broad app/core import walk is narrowed to the loci package to avoid
treating optional runtime/media imports or initialization side effects as required
for this package repair. Existing endpoint/scoped-note checks remain required.

This is source reconciliation into PR34, not a main merge, live installation,
driver fix, memory migration or GPU-quality admission. Original PR heads and
branches are preserved. Licensing proposals ArcPR12/enginePR11 remain separate;
no AGPL/commercial-license decision is inferred from the current MIT footer.

Open-PR inventory also shows divergent router/media/workbench/profile candidates.
Divergence alone does not establish duplication or loss. They remain retained for
per-file compatibility, privacy and quality review rather than bulk merging stale
chat/server implementations. PR35's operational guards remain separate; its
FastAPI/OpenTelemetry compatibility pin already exists in PR34. The latest engine
pin stays e96ce454; this repair changes no engine API or privacy boundary.
