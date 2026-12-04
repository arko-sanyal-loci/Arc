# Arc private media and profile relevance stage

This stage is stacked on Arc `codex/arc-vps-control-provenance` at
`89ba520e521cb703152404cb5920b6b0be03e83b`. It is a local CPU path.
It has not been deployed to the Hostinger VPS or tested on the user's laptop GPU.

## Storage and authority

`data/private/` is a separate, git-ignored workspace tree with `documents/`,
`pictures/`, `audio/`, `video/`, and `biometrics/` folders. The store creates
owner-only directories and a 0600 Fernet key and SQLite metadata file. Source
bytes are encrypted at rest. Metadata records the source SHA-256, byte count,
profile scope, kind, parent, source-claimed capture time, server ingest time,
and consent ID. Back up the key separately: losing it loses access to media.

The route requires a 32-character or longer bearer token held in an owner-only
file named by `ARC_MEDIA_ADMIN_TOKEN_FILE`, and a loopback client. Generate a
fresh random token and write it with 0600 permissions; do not commit it.
The optional `ARC_PRIVATE_WORKSPACE_DIR` changes the private tree location.
For a local setup, run `umask 077` and `mkdir -p -m 700 data/private`, then
`python -c 'import secrets; print(secrets.token_urlsafe(48))' > data/private/media-admin.token`,
set `ARC_MEDIA_ADMIN_TOKEN_FILE` to that file's absolute path, and start Arc
from the same environment. Enter the token in `/private-media/record` after
registering a consent record through the authenticated API. The consent API
accepts JSON, for example
`{"profile_id":"owner","purpose":"audio","proof_ref":"review-123","expires_at":<Unix seconds>}`.
The administrator must review the actual consent evidence outside this API.
Profiles remain display labels, not login identities. Public `/api/profiles`
now projects only display fields and explicitly public HTTPS work links.
The rest of Arc's chat, memory, WebSocket, and MCP routes still need a wider
authentication design before any exposure beyond a trusted local network.

An administrator registers a purpose-specific, expiring consent reference at
`POST /api/private-media/consents` with `profile_id`, `purpose`, `proof_ref`,
and `expires_at` (Unix seconds). The response `consent_id` is supplied when
uploading. The API **records an administrator's reviewed reference claim**;
it cannot prove that a person gave consent. Revocation prevents further
uploads and downloads under that ID. It does not delete encrypted stored
bytes. A retention and erasure workflow still needs policy and implementation.

The browser page `/private-media/record` starts after a visible click and
browser microphone/camera permission. It records while the page remains open,
including when the tab is in the background. It stops on a visible click,
capture error, or upload backlog. Each roughly 30-second recording is a
standalone WebM segment uploaded in order and attached to a profile-scoped
root. Restarting the recorder between segments may leave short gaps. Browser
and OS capture indicators should remain visible. This stage does not capture
silently after a reboot, and browser capture should be manually checked on
the target laptop before relying on it.

Pictures receive a 320x180 maximum WebP overview with up to six caller-chosen
native-detail crops. EXIF is stripped from encoded previews. This is a
Pillow implementation measuring **actual encoded bytes**; it is not LOCI
text compression or a trained image codec. It was informed by
`vision-hearing` at `e66a2efdd6f3e902ebad0947e2e1a7c1eecfcae3` and
`mr-calendar` at `b6476b34f7e33e5243c817c6e6ccc763e97fc206`, with no
source copied from those repositories. Their synthetic CER measures
operations, not file byte savings. Install `requirements-media.txt` for
picture encoding. The biometrics upload route is currently closed because
face enrollment, detection model provenance, accuracy by time since capture,
renewal, and human confirmation are not yet built. A face suggestion must
never itself grant workspace access.

## Relevance and database population

`core/profile_relevance.py` ranks **already authorized** candidate records
within a single authenticated profile. It combines 55% cosine similarity,
25% explicit profile topic interest and 20% LOCI decayed heat. It uses
`original_observed_at` for age and never `restored_at`; ranking never
implicitly learns engagement from external social platforms. These weights
are an inspectable initial policy, not a trained recommendation algorithm.
The source database ID and record ID make cross-database references logical.

The two source database paths and claimed five-table session schema have
not been supplied or discovered in this workspace. No database migration,
vector index, or cluster synchronization is claimed here. The console CPU
work item is tracked in private dispatch issue #12. It must inventory the
actual files and schema, preserve original timestamps, stage a dry-run
rename and population, and measure a pinned embedding model before changes
to either source. Do not symlink live SQLite database files: WAL and locking
can be corrupted across writers. Use stable source IDs in a catalog and a
single-writer import if a federated read view is appropriate.

## Checks and next gate

The stage checks encryption, profile and consent scoping, revocation, image
preview bytes, private profile projection, and decay using unit and ASGI
tests. Local checks do not establish detector quality, camera behavior,
hosted security, or GPU performance. Before a production route or private
VPS endpoint is enabled, add authenticated user identity and privileges,
retention/erasure, reviewed face enrollment, deployment secrets and network
controls, and target-device tests. The private console work and laptop
pull/test/repush remain separate handoff gates.
