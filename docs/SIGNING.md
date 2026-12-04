# Signing Arc (free)

## Releases: Sigstore cosign (keyless)
Pushing a `v*` tag runs `.github/workflows/sign-release.yml`, which signs the source archive with GitHub's OIDC identity. No keys or cost. Verify:

    cosign verify-blob --bundle arc-vX.Y.Z.tar.gz.sigstore.json \
      --certificate-identity-regexp 'https://github.com/arko-sanyal-loci/arc/' \
      --certificate-oidc-issuer https://token.actions.githubusercontent.com \
      arc-vX.Y.Z.tar.gz

## Commits and tags: GPG (or SSH signing)
    gpg --quick-generate-key "Arc <arc@billo.tech>" ed25519 sign 2y
    git config user.signingkey <KEYID> && git config commit.gpgsign true
Then add the public key (`gpg --armor --export <KEYID>`) in GitHub Settings > SSH and GPG keys. Keep the private key off the repo.

## Not covered
Windows/macOS OS-level code signing (SignPath, Apple Developer ID) needs a public repo or paid identity; decide when ports exist.
No license file is set; choosing one is the owner's call.
