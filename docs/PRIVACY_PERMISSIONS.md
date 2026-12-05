# Arc privacy and permission practices

Operational beta draft · 5 December 2026. This document describes this repository's private recording UI and shared permission helper. It is not a legal compliance certification or a complete policy for every deployment. The operator must review deployment-specific purposes, people, retention and contact arrangements before recording.

## Before using a device

Camera, microphone and notification choices start off. Every capture request first shows an in-app modal card. Microphone-only recording requires separate microphone and upload/save checkboxes; video requires separate camera, microphone and upload/save checkboxes before either device is acquired. This feature records and saves: without explicit agreement to upload and save, no device is opened. Each recording request requires a fresh card; notification approval lasts only during the page session. Cancel, Escape, closing the card, stopping a pending request, or navigating away cancels that request. No in-app grant is stored in localStorage or remembered forever. The browser/OS permission system is a separate gate: an existing browser grant may mean it shows no new prompt. Browser permission alone does not bypass the card.

The UI uses the browser's default devices or browser chooser/settings; it does not turn on media to discover device names. The card's initial focus is Cancel; keyboard navigation remains inside the native modal. Browsers without modal dialog support fail closed. Check browser site settings for camera and microphone selection or revocation. Watch browser/OS capture indicators and do not record bystanders without their agreement.

## What recording sends and stores

Starting recording uses MediaRecorder to collect WebM audio, or camera video with audio. Complete 30-second segments and a final segment are uploaded while recording to `/api/private-media/assets` on the same Arc server. This is not browser-only storage. Uploads include profile ID, media kind, consent reference, claimed capture time and segment linkage, with the administrator credential in the authorization header. The UI clears its token field when recording starts; the credential remains in page memory until the session and queued uploads end. Avoid leaving an administrator credential on shared devices.

The current private-media routes require a loopback client and administrator authorization. The default store is `data/private`, configurable by `ARC_PRIVATE_WORKSPACE_DIR`, on the Arc server. Media bytes are encrypted with a key stored on that server. Metadata, consent references, hashes, timing and profile linkage are kept in its SQLite database; selected provenance metadata is also written to the work ledger. Metadata is not all encrypted. Encryption does not prevent the server operator, a person with its key/credential, or someone who compromises that server from accessing media. Source filenames are not retained by this endpoint. This recording path does not itself send recordings to a model provider or train a model; provider use and private history access require separate review and controls.

A profile label is an ownership scope, not authenticated identity. A server consent reference is an administrator-reviewed record, not proof that all people in a recording agreed. The card does not register or revoke that server record. The server checks an active consent reference for the selected profile and media kind on upload and retrieval. An administrator credential does not confer permission to record other people.

## Stop, revoke and delete

Recording may continue while this page is open in a background tab. Stop / cancel access releases device tracks immediately and prevents a late browser grant from starting recording. Already captured segments may still finish uploading. Wait for the saved status before leaving; abrupt navigation, browser termination, upload failure or unsupported media can lose the final segment. A reload never resumes recording automatically. Revoking one device stops the remaining tracks in that capture session. A Stop action does not clear a browser's remembered permission; revoke that separately in browser/OS site settings.

Server consent revocation is separately available to an authorized administrator at `POST /api/private-media/consents/{consent_id}/revoke?profile_id=…`. Revoked or expired consent blocks subsequent uploads and retrieval under the current store checks. It does not erase stored bytes, metadata, audit records, backups or already downloaded copies. There is currently no automatic retention expiry deletion or media deletion UI/API. The operator must establish a retention period and a reviewed manual deletion/backup procedure; this draft promises no deletion deadline. Stop capture first if withdrawing consent during a recording session.

## Notifications

No recording or task publisher is currently connected to browser notifications. The shared helper is available for future explicit integrations. It shows a fresh card before `Notification.requestPermission`, even if the browser previously granted permission. Its optional notification method is guarded by this page-session choice and current browser permission, and uses a fixed generic title/body without profiles, chat text, recording details or private history. Notifications may appear on a desktop or lock screen. They do not enable background sync or delivery after the page closes. Cancel/navigation clears the in-app choice and closes notifications created through the helper; revoke persistent permission in browser/OS settings.

## Operator contact and scope

No verified privacy contact or legal entity has been configured in this repository. Contact the administrator of your own Arc deployment before recording to learn the operator's identity, actual storage location, access policy, retention and deletion arrangements. Do not insert an invented contact or assume this draft covers external providers, browser telemetry, deployment backups, legal bases or other Arc features. Review this document when those systems change.
