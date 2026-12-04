# Arc private first-release preparation

Recorded 2026-12-04. Design source: arko-sanyal-loci/arc PR9 brand/ARC_BRAND_STANDARDS.md and assets/arc-logo.svg. The About/download wording describes beta goals, not certified capabilities. Confirmed host: billo.tech. Confirmed first platform: Ubuntu/Linux desktop. Roza receives the first private-release opportunity.

Roza gets the first private-release opportunity before public release. Do not publish a reusable secret URL or put her account/email in public source. Enforce authenticated invitation in backend, bound to verified issuer/subject after invitation acceptance; an email match alone must not select memory access. Download events are receipts, not proof of successful install. No real release package is linked here.

Security/release gates: correct DNS and HTTPS certificate; repaired unwanted redirect; Google Cloud OAuth project/client and exact HTTPS callback; consent-screen/brand/domain review as required; server-side session and policy wiring; cross-account memory/media isolation; tested rollback/installer uninstall; signed artifact/checksum/source commit/release notes. Avoid secrets/private databases in package. Platform certificates are separate: macOS Developer ID+notarization via Apple developer account; Windows publisher signing via selected CA/service; Linux signed release/checksum trust path. None acquired by this draft.

Google: https://developers.google.com/identity/openid-connect/openid-connect
Apple login: https://developer.apple.com/help/account/capabilities/configure-sign-in-with-apple-for-the-web
macOS distribution: https://developer.apple.com/developer-id/

Preview: serve this directory as static files only; no external fonts, trackers, forms, credential collection or active download. Design review does not perform live deployment. Google provider integration is developed separately in isolated Arc checkout. Apple button should only appear when Apple provider is actually configured/tested.

## Ubuntu first-release checks

Recorded 2026-12-04T09:37:25.661734+00:00. Package architecture must match the target device (not assumed from the build host). Build a versioned .deb in an isolated build environment; inspect control metadata, dependencies, installed paths, desktop launcher, permissions and uninstall behavior. Verify fresh-install/start/upgrade/rollback on a disposable supported Ubuntu target, without copying personal databases, caches, credentials or model weights into the package. Publish SHA256 and a signed release manifest with a documented verification key/fingerprint and exact source commit. A checksum alone is integrity metadata, not publisher authentication. Hardware/model installation remains explicit and separate. Keep download disabled until verification and authenticated first-release invitation are implemented.
