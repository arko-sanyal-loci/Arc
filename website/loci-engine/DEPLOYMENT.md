# Billo Tech LOCI Engine catalogue

Intended route: **https://billo.tech/loci-engine/**. A request for `/loci-engine`
should resolve to the same directory through a normal same-domain slash redirect.
This directory is a source-ready static page, **not an observed live deployment**.

## Content and provenance

- Nine supplied papers: eight primary TDCommons listings and one local manuscript
  whose TDCommons publication is unverified. Existing titles, authors, dates and
  discrepancies are retained. Defensive publication is not independent validation.
- 81 tracked module/header/SQL files across `loci_engine`, `rag`, `coordination_bus`
  and `loci_proxy`, plus thirteen research areas and five integration components.
- Engine snapshot: `1c87c36b883278e2e5f7d4c6a128abd6120544a0`, tree
  `2e4e32e24ea856d5e5e52e97e02a6da2f1e26752` (engine PR38, not merged).
- Arc memento: “Evil Eye, Zero Eye, Not See I.” — Arc, 5 December 2026,
  using Asia/Dhaka. Original papers are not rewritten to contain a later quote.

The catalogue covers this declared snapshot, not every historical branch or
repository. Private databases, email, session JSONs, Dropbox art, device receipts
and unpublished personal histories are excluded. Private-source links remain
access-controlled on GitHub. No model or media permission is requested by the page.

## Hosting installation

Identify the current Billo document root and preserve its configuration first.
Upload `index.html`, `style.css`, `catalogue.js` and `catalogue.json` to a **new**
`loci-engine` staging directory. `papers.json` is optional public provenance input;
the page uses only `catalogue.json`. Do not replace the site's root, an existing
application or redirect configuration with this folder. Publish the reviewed
folder at `/loci-engine/` only after verifying its exact host mapping.

Use `text/html`, `text/css`, `text/javascript` and `application/json` content types.
Serve HTTPS with a valid certificate. Recommended headers for this static route:

```text
Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self'; base-uri 'none'; object-src 'none'; frame-ancestors 'none'; form-action 'none'
X-Content-Type-Options: nosniff
Referrer-Policy: strict-origin-when-cross-origin
Permissions-Policy: camera=(), microphone=(), geolocation=()
```

Merge these route-specific headers carefully with existing hosting policy; do not
paste a replacement global server configuration. The main application may need
different permissions. Check existing cache rules; update the HTML, CSS, script
and JSON together so a stale schema is not mixed with a newer renderer.

After upload: check `/loci-engine` and `/loci-engine/` return the intended content,
verify same-domain redirects, certificate and the four resource content types,
exercise search/filter with keyboard and on mobile, check CSP errors, confirm
source links and metadata, then add the route to the live navigation and sitemap.
Retain the previous route/artifact so rollback restores this route alone.

No Hostinger hosting-write capability is currently exposed by the connected tools.
Plugin discovery returned Hostinger Mail rather than hosting deployment. Direct
HTTP/HTTPS checks from this environment could not reach the route; its present
origin, TLS and redirect behavior are therefore unverified. Earlier redirect
observations remain historical evidence, not a diagnosis of today's configuration.
Do not describe the catalogue as live until the post-deployment checks succeed.

## Refreshing the catalogue

`scripts/build_loci_catalogue.py --help` describes explicit reviewed inputs.
Generate from an immutable engine tree with a separately verified published
commit/tree binding. It reads Git objects and parses Python ASTs without importing
modules or reading runtime databases. `papers.json` contains sanitized paper
metadata and text-extract hashes, not the full papers or local filesystem paths.
Review new claims and credit before replacing the data file. A source module's
description documents its intent; it does not certify live behavior.

## Review validation — 5 December 2026

The generated data exactly matches 81 tracked module/header/SQL files in the
reviewed engine tree. All 108 record IDs are unique; links use HTTPS GitHub or
TDCommons hosts, and private host paths, account emails and device IDs are absent.
Regeneration reproduced `catalogue.json` byte for byte. Node syntax check and
`git diff --check` passed.

Headless Chromium checked the actual static page at desktop 1440×1000 and mobile
390×844 under the recommended CSP: all 108 records, full official titles, exact
memento, search/type filters/reset/empty state, no horizontal overflow, no external
requests and no observed CSP errors. Additional checks verified the memento with
JavaScript disabled, retained content on a failed data load, and literal rendering
of injected markup with an unsafe source URL rejected. These are local browser
checks, not a claim that the Billo domain is deployed or its TLS verified.

The first test harness used a string predicate that CSP blocked as unsafe eval;
the corrected harness uses function predicates. The policy was not weakened and
the initial failure log remains in the private checkpoint. Screenshots and the
full harness are preserved as local review artifacts. `validation.json` contains
the sanitized outcome summary.

The component register now includes Arc PR37’s optional OptiX A/V stage, reviewed
at head 376dc855274ffb0f3569f0fb653ef3d919f6381d. Its prototype status and measured
render limit are explicit. This refresh adds one component to the previous
100-record snapshot; it does not change the engine/paper source inventory or
publish the site.
