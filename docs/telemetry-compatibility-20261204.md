# FastAPI/OpenTelemetry compatibility — 4 December 2026

Fresh Arc CI run47386120814 failed seven of81 unittest cases on Python3.11/3.12.
The failure occurred before application endpoint execution in FastAPI telemetry:
`TypeError: get_logger() takes 1 positional argument but 3 positional arguments
(and 1 keyword-only argument) were given`.

The fresh unbounded dependency resolution installed FastAPI0.165.1 and
opentelemetry-api1.46.0. An isolated Python3.12 environment reproduced the same
seven errors with this pair. Changing only opentelemetry-api to1.45.3 made all81
unittest cases pass. This is matched local compatibility evidence, not a claim
that unrelated app logic or the operations-only changes caused the failure.

Requirements now pin the tested FastAPI0.165.1/OpenTelemetryAPI1.45.3 pair so a
future FastAPI release is not silently assumed compatible. Other dependencies
are not fully locked by this patch; full deployment locking remains separate.
The exact pair already appears in PR34's scoped-note test dependency snapshot.
The same compatibility patch is retained in PR34 and PR35 so either candidate's
normal unit job can install coherently. No telemetry/auth checks are disabled.
No running host environment, installed models or live service package was changed.

Reproduction: install the unpinned main requirements in an isolated environment,
run `python -m unittest discover -s tests -p 'test_*.py'`, then install
`opentelemetry-api==1.45.3` and repeat the same command with a separate disposable
ARC_OFFLINE_CACHE_DB. Local outcome:81cases/7errors before,81passing after.
The PR34 tree also passes81unittest and18synthetic OIDC/scoped-note checks with
the compatible API. Real Google validation and production availability are not
established by these tests. Do not upgrade existing services merely to reproduce.
