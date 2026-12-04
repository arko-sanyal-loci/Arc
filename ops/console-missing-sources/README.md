# Console missing-source service protection — 4 December 2026

Read-only investigation found arc-bus and arc-reports repeatedly failing because
configured Python script paths no longer exist (Errno2), with over23,000 restarts
per service. An active Billo private system-view service is separate and is not
modified. Existing environment values and private data are not published.

The console-only script preserves original units in a new private report directory,
adds new drop-ins without replacing any existing different file, requires the known
source file to exist before startup and limits restarts to3 per300 seconds. It
reloads systemd and requests a restart only while both source files remain absent;
conditions then skip startup. This stops useless retries; it does not repair the
missing applications, activate an archive, or demonstrate an operational bus/API.

If reviewed source files later appear, conditions can allow startup under the old
unit configuration. Reconcile that release and existing environment before enabling
or restarting it. No credentials, listener, model, GPU, database or user-auth policy
is installed or changed. Rollback: remove only the added drop-ins and daemon-reload;
restore source configuration through review before restarting either unit. Original
units remain unchanged. This is a local operations artifact, not an Arc/engine release.
