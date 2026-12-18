# Package build, dependency and asset provenance

The active package is standard-library-only. The interpreter, operating system and browser are external environment dependencies, not included or redistributed. The retained MIT notice credits the original project. The current viewer templates/styles/scripts are project-authored; historical inherited Signal-inspired icons and obsolete renderer code remain in repository history, not in the current package. The upstream libsignal synthetic golden fixture is fetched only into an isolated test checkout, under its upstream license, and not included in source/wheel artifacts.

The build backend is pinned by version and wheel SHA-256. Browser acceptance uses a separate exact test-only wheel lock; browser engines are test-only binaries obtained by the pinned Playwright release. Dependency review emits a CycloneDX SBOM for the runtime-empty application and locked Python build/test wheels, validates wheel license metadata and exact hashes, and queries OSV for each pinned PyPI version. Missing database results or unreviewed advisories/license metadata block acceptance. The check is not a scan of native browser binaries, external interpreters or application source; their versions and security support must be assessed separately.

The package matrix builds in isolated source trees, verifies the explicit payload allowlist and wheel RECORD, normalizes generated archive metadata (not product source bytes), rebuilds from the normalized sdist, compares digests, and runs the installed CLI without resolving dependencies. A release must identify the exact reference runner, source SHA, application version and artifact hashes. No publishing is performed by these workflows.

## Preview compatibility

Development versions are not production archive formats. A change to the canonical interpretation or wire contract increments the preview application version and invalidates reuse. Prior preview generations are preserved, not overwritten or silently migrated; rebuild from the original verified source to a new archive root. Unknown application/adapter/schema versions are rejected explicitly.
