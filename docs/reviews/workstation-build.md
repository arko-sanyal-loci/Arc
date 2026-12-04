# Workstation compile/test checkpoint

Source69818e8d956ed8aaf8ea856b78c038efa4b24344; recorded2026-12-04. Host arko-loci-workstation, isolated clone under LOCI-Archive/incoming/arc-build-WtvmYuIw/source. Existing checkout unchanged.

python3 -m compileall -q app core loci succeeded. This checks Python bytecode compilation, not runtime completeness or an installable desktop build. Python3.14.4. Initial venv attempt failed because ensurepip is unavailable; a build-local uv binary and separate testenv-uv environment resolved test setup without system Python changes. Minimal test dependencies resolved into that isolated environment; resolution is not a production lock.

pytest tests/test_oidc_login.py -q:8 passed,2 dependency deprecation warnings. Relative environment invocation also emitted sys.prefix normalization warnings. Provider boundary mocked; no live Google account/token validation. No app install/server start/camera/microphone capture. Both loci-ollama user services active, but these compile/auth tests are CPU work and make no GPU-allocation claim. No model weights downloaded.

Deb verification tooling separately passed3 disposable fixture tests; no real Arc .deb or signing key exists. Live user-scoped chat and hosted identity/policy remain release gates. Hostinger hosting operations not callable in this session; OAuth authorization pending despite plugin skill attachment. No website/DNS change.
