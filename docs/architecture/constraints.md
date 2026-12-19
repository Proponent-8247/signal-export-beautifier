# Engineering and product constraints

v1.0.0 | Adopted design target; conformance pending

MUST is mandatory. SHOULD permits a documented, reviewed exception. Each constraint has a stable identifier for requirements-to-tests traceability.

## Architecture and delivery

| ID | Requirement |
|---|---|
| C01 | Local-first operation. Import, validation, rendering, viewing, search and verification MUST work with network access denied. No telemetry, automatic external asset retrieval, external fonts/CDNs, mandatory server, account or cloud dependency. User-initiated external links MUST be visibly marked and not automatically fetched. |
| C02 | Ship one installable modular monolith with minimal runtime dependencies. No mandatory database service, JS framework or Node runtime. Standard-library SQLite may be used as a derived local index, never as the sole archival record. Optional dependencies MUST be explicitly declared and isolated. |
| C03 | Enforce one-way module dependencies, explicit typed contracts, testable units, no circular imports and no import-time I/O or prompts. Cross-component I/O uses explicit interfaces. No arbitrary executable plugin discovery from input data. |
| C04 | Preserve Windows and Linux support; retain existing CLI flags and root/per-chat HTML entrypoints where compatible with security. Changes to unsafe behavior require explicit documentation; existing destructive behavior is not a compatibility guarantee. Initially target Python 3.11+ (supported versions in CI); retain 3.9 only if separately justified and supported. |
| C05 | Retain the Signal-inspired interface and dark/light appearance, conversation list, calls, search and media views. The browser viewer MUST open offline from file:// in supported Chromium and Firefox variants without a server. Packaging may bundle modular JS into deterministic classic scripts. |
| C06 | Use explicit v-prefixed version identifiers for application, canonical schema, manifest and adapter contract. Declare compatibility and migration policy. Unknown major versions MUST stop or be preserved without interpreted output; no silent coercion. |
| C07 | Package resources with the app; ship reproducible source and wheel artifacts, license/attribution for bundled assets and dependency metadata. Installation and documentation MUST match actual commands. |
| C08 | Preserve original source and behavior characterization fixtures before structural changes. Mechanical moves and semantic fixes SHOULD be independently reviewable; changes MUST be supported by regression tests. |

## Preservation and correctness

| ID | Requirement |
|---|---|
| C09 | NEVER mutate, rename, delete, repair in place or write to original Signal export paths. Source and destination MUST be disjoint, including resolved aliases, symlinks, reparse points and containment in either direction. Reject unsafe overlap before writes. |
| C10 | Preserve byte-for-byte original metadata and JSONL records and source inventory in a private preservation package or verify an immutable external source reference. Include unknown, malformed, duplicate and unsupported records in inventory. No silent loss, truncation or omission. |
| C11 | Preserve exact message text, line endings, whitespace, Unicode and original formatting metadata in canonical data; do not use content heuristics to discard known message bodies. Display normalization MUST be non-destructive and explicit. |
| C12 | Preserve original timestamp value, source unit, precision, field semantics and UTC-normalized exact instant when valid. Use integer arithmetic or exact decimal/string representation, not floats for identity. Distinguish missing/invalid from epoch. Local display MUST include year and configurable IANA zone or UTC; handle DST without changing originals. |
| C13 | Message, recipient, revision, reaction, call, attachment and event identifiers MUST be stable and namespace-scoped; duplicate IDs MUST be detected without silently overwriting. Never merge, join or attribute solely on seconds, name or approximate match. Ambiguous references stay unresolved. |
| C14 | Retain revisions and their media, quote targets, reactions (including author/time if available), calls, group events, system events and source metadata without fixed silent caps. No fabricated actor, direction, delivery status or missing timestamp. Distinguish not exported, unsupported, unresolved and redacted. |
| C15 | Parse with version-aware schema adapters. Validate record envelopes, types, duplicate JSON keys, malformed bytes and version changes. Do not misclassify future data. Every source record MUST have a recorded disposition and provenance mapping; expanded records and collapsed presentation groups retain links. |
| C16 | Default strict mode MUST fail publication when preservation/interpretation cannot satisfy its declared completeness policy. Explicit best-effort mode MAY publish an incomplete derivative only with machine-readable and visible warnings, accurate counts and unresolved items. Raw preservation MUST remain possible without claiming full interpretation. |

## Security, privacy and media

| ID | Requirement |
|---|---|
| C17 | Treat every source field, filename, record and attachment as untrusted. Only regular files within an explicitly allowed source root may be read; reject traversal, absolute external paths, UNC/device paths, symlinks/reparse points, nonregular files and races. Fail closed if safe containment cannot be established on a platform. |
| C18 | Prefer verified explicit identifiers and SHA-256 with documented encoding. Verify expected hash/size against the actual file read. A mismatch MUST NOT fall back to weaker matching. Filename-only, size-only, and ambiguous matches MUST NOT auto-attach. No trust in unverified MIME or file extension. |
| C19 | Copy to digest-addressed storage from a verified read; verify copied bytes, do not overwrite conflicting objects, and detect input changes during build. Use a single copy per unique blob within a package; separate portable exports may need their own copies. |
| C20 | Separate private preservation packages from sharing derivatives physically and logically. Share only requested records, required scoped metadata, allowed media and viewer assets. No unrelated chat/settings data, raw source, diagnostic excerpts, private keys or hidden records in shareable assets. Default share policy is fail-closed. |
| C21 | Redaction MUST be policy-driven, apply to all serializations and derivative assets, and distinguish owner hiding from anonymization. Never promise anonymity. Sensitive diagnostics are opt-in and private; default logs MUST avoid raw content, secret values and unnecessary identity/path exposure. |
| C22 | New private outputs MUST default to restrictive permissions (POSIX 0700/0600 or private Windows ACLs). Existing explicitly selected directories and files MAY retain ordinary OS permissions (including inherited ACLs); warn that they can expose sensitive data. Never silently alter existing permissions. Preserve trusted mutation-parent and session-cleanup safeguards against destructive races. No plaintext secrets in temporary/global directories. Document encrypted-at-rest storage; no custom cryptography. |
| C23 | Browser rendering MUST escape text in the correct context, validate URLs, reject active remote loads and use an enforceable restrictive Content Security Policy. No eval, dynamic untrusted markup execution or unsafe inline event handlers. Attachments MUST NOT execute in the viewer origin; untrusted active types are inert downloads or excluded. Test offline file:// and HTTP localhost origins. |
| C24 | Use safe portable names, fixed layout and no external symlink dependencies. Guard Windows reserved names/case collisions, path lengths, Unicode normalization and URL encoding. Do not log or serialize external absolute attachment paths in derivatives. |

## Integrity, reliability, scale

| ID | Requirement |
|---|---|
| C25 | Generate a versioned manifest covering source inventory, exact source digests, canonical and output file hashes, size, schema/adapter/application versions, source-to-output mapping, selection policy identifier, completeness and unresolved counts. Use full SHA-256. An independent verifier MUST detect missing, added (where strict), altered or mismatched files and report nonzero status. |
| C26 | Stage on the destination filesystem, independently validate, then publish through an explicit recoverable transaction. A previous verified generation MUST remain usable until the replacement is committed. Marker files alone MUST NOT authorize recursive deletion. No unsafe removal or mutation of arbitrary directories. |
| C27 | Handle cancellation, disk exhaustion, write failure, interruption, concurrency and stale staging safely. Recovery MUST be idempotent and distinguish incomplete from committed output. Failures return nonzero and cannot leave a misleading successful archive. |
| C28 | Stream large source and media files; bound working sets and UI DOM. Use indexes for stable search and paging; avoid duplicating all message bodies in root and every chat by default when package layout can avoid it. No silent size/record caps; explicit resource exhaustion must be reported. |
| C29 | Deterministic ordering, field precedence, identifiers, content addressing and stable serialization MUST hold across runs and supported platforms. Isolate variable build time/path metadata. Incremental cache keys include source content, schema/adapter, app, policy and exporter versions. Changed/deleted data invalidates dependent outputs; unverified cache entries are never trusted. |
| C30 | Portable single-chat exports MUST open and function when moved alone to a clean directory, without parent assets, other conversation data or network access. Verify dependency closure and sharing policy against every generated file. |
| C31 | Search MUST find all matching supported messages in a selected archive, including earlier pages, with date/sender filters and clear result counts. Keep stable jumps and date boundaries; expose edits/reactions/events as distinct supported scopes or clearly document limits. |
| C32 | Preserve testable exit-code contract, noninteractive mode without prompting, deterministic selection by stable ID, actionable diagnostics and progress. No unexpected success with incomplete output. |

## Quality and release

| ID | Requirement |
|---|---|
| C33 | CI MUST test supported OS/Python and browser combinations, with unit, contract, integration, regression, security, packaging, fault and performance tests as appropriate. Synthetic fixtures MUST be free of real private Signal data. |
| C34 | Pin build/test dependencies with reviewed updates; inspect runtime/transitive dependencies, generate SBOM and scan vulnerability/license data for release candidates. Verify packaged assets and artifact provenance. CI tokens use least privilege and actions are pinned to reviewed immutable commits. |
| C35 | Require independent review of high-risk changes and verification from the exact candidate SHA. Do not close findings on implementation alone. Reproducers, tests and evidence MUST be retained, including negative results. No release or integration approval based only on green unit tests. |
| C36 | Keep user-facing package and generated archives free of development coordination logs, recovery instructions, test data, secrets and unrelated materials. Product architecture docs are distinct from implementation coordination. |

## Compatibility and privacy decisions

Private preservation mode and sharing mode are distinct. Do not offer raw-inclusive sharing as the default; require explicit selection of sensitive metadata in private workflows. Preserve the original export even if the app cannot interpret it. Filesystem and permission protections are not equivalent to encryption; use encrypted storage and keep original exports secured. If portable encryption is later added, select a reviewed standard format/library with explicit key management, not bespoke algorithms.

An archive manifest is not a signature of message authenticity. Signing may be a future optional extension with separate trust/key policy; hashes without an independently trusted copy cannot establish authorship.
